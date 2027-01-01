// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.BudgetGate
import org.scalatest.flatspec.AnyFlatSpec

class BudgetGateSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(dut: BudgetGate) {
    val i = dut.io
    val a = i.active
    val u = i.up
    val d = i.down
    def step(n: Int = 1): Unit = dut.clock.step(n)
    a.readEnable.poke(true.B)
    a.writeEnable.poke(true.B)
    a.period.poke(8.U)
    a.budgetR.poke(16.U)
    a.budgetW.poke(8.U)
    a.enable.poke(false.B)
    a.start.poke(0.U)
    a.length.poke(0.U)
    a.guard.poke(0.U)
    a.latMax.poke(0.U)
    i.mtime.poke(0.U)
    i.lenLimit.poke(3.U)
    u.ar.valid.poke(false.B)
    u.aw.valid.poke(false.B)
    u.w.valid.poke(false.B)
    u.r.ready.poke(true.B)
    u.b.ready.poke(true.B)
    d.ar.ready.poke(true.B)
    d.aw.ready.poke(true.B)
    d.w.ready.poke(true.B)
    d.b.valid.poke(false.B)
    d.b.bits.id.poke(0.U)
    d.b.bits.resp.poke(0.U)
    d.r.valid.poke(false.B)
    d.r.bits.id.poke(0.U)
    d.r.bits.data.poke(42.U)
    d.r.bits.resp.poke(0.U)
    d.r.bits.last.poke(false.B)

    def request(n: Int, write: Boolean = false, cache: Int = 2): Unit = {
      val ax = if (write) u.aw else u.ar
      ax.bits.addr.poke(0x1000.U)
      ax.bits.len.poke((n-1).U)
      ax.bits.id.poke(0.U)
      ax.bits.size.poke(2.U)
      ax.bits.burst.poke(1.U)
      ax.bits.cache.poke(cache.U)
      ax.valid.poke(true.B)
    }
    def launch(n: Int, paid: Boolean = true): Unit = {
      d.ar.valid.expect(true.B)
      d.ar.bits.len.expect((n-1).U)
      i.acceptedR.expect(true.B)
      i.debitR.expect(paid.B)
      i.bytes.expect((4*n).U)
      step()
      u.ar.valid.poke(false.B)
    }
    def read(n: Int, end: Boolean = true): Unit = {
      d.r.valid.poke(true.B)
      for (k <- 1 to n) {
        d.r.bits.last.poke((k == n).B)
        u.r.valid.expect(true.B)
        u.r.bits.last.expect((end && k == n).B)
        i.done.expect((end && k == n).B)
        step()
      }
      d.r.valid.poke(false.B)
    }
    def waitCredit(): Unit = {
      i.blocked.expect(true.B)
      d.ar.valid.expect(false.B)
      d.aw.valid.expect(false.B)
      d.w.valid.expect(false.B)
      i.bytes.expect(0.U)
      step()
    }
  }

  "BudgetGate" should "pause a read at exhaustion and resume after raw reload" in {
    simulate(new BudgetGate(4)) { dut =>
      val x = new Driver(dut)
      import x._
      i.lenLimit.poke(0.U)
      step()
      request(6)
      launch(4)
      i.leftR.expect(0.U)
      i.spentR.expect(true.B)
      i.leftW.expect(8.U)
      read(4, end = false)
      i.need.expect(8.U)
      for (_ <- 1 to 3) waitCredit()
      i.leftR.expect(16.U)
      d.ar.bits.addr.expect(0x1010.U)
      launch(2)
      read(2)
      i.leftR.expect(8.U)
      i.leftW.expect(8.U)
    }
  }

  it should "allow raw borrow and distinguish acceptance from debit on expiry" in {
    simulate(new BudgetGate(4)) { dut =>
      val x = new Driver(dut)
      import x._
      a.budgetR.poke(8.U)
      step()
      request(4)
      launch(4)
      i.leftR.expect(0xfffffff8L.U)
      i.spentR.expect(true.B)
      read(4)
      step(3)
      i.ticksR.expect(7.U)
      step(7)
      i.ticksR.expect(0.U)
      request(1)
      launch(1, paid = false)
      i.leftR.expect(8.U)
      read(1)
    }
  }

  it should "keep zero quota separate from bypass and encode the longest period" in {
    simulate(new BudgetGate(1)) { dut =>
      val x = new Driver(dut)
      import x._
      a.budgetR.poke(0.U)
      a.period.poke(65536.U)
      step()
      i.ticksR.expect(65535.U)
      request(1)
      u.ar.ready.expect(true.B)
      waitCredit()
      u.ar.valid.poke(false.B)
      waitCredit()
      a.readEnable.poke(false.B)
      launch(1, paid = false)
      read(1)
      a.readEnable.poke(true.B)
      step()
      i.spentR.expect(true.B)
      i.leftW.expect(8.U)
    }
  }

  it should "retain the V2s limit of an original offered behind a stalled read" in {
    simulate(new BudgetGate()) { dut =>
      val x = new Driver(dut)
      import x._
      a.readEnable.poke(false.B)
      request(1)
      launch(1, paid = false)
      i.lenLimit.poke(1.U)
      request(4)
      u.ar.ready.expect(false.B)
      step()
      i.lenLimit.poke(15.U)
      d.r.valid.poke(true.B)
      d.r.bits.last.poke(true.B)
      u.ar.ready.expect(true.B)
      launch(2, paid = false)
      d.r.valid.poke(false.B)
      read(2, end = false)
      read(2)
    }
  }

  it should "wait for full strict credit and debit once on held phase zero" in {
    simulate(new BudgetGate(4, strict = true)) { dut =>
      val x = new Driver(dut)
      import x._
      a.period.poke(256.U)
      a.budgetR.poke(24.U)
      i.mtime.poke(254.U)
      request(8)
      launch(4)
      i.mtime.poke(255.U)
      read(4, end = false)
      i.leftR.expect(8.U)
      i.need.expect(16.U)
      waitCredit()
      waitCredit()
      i.mtime.poke(256.U)
      i.leftR.expect(24.U)
      d.ar.bits.addr.expect(0x1010.U)
      launch(4)
      i.leftR.expect(8.U)
      read(4)
      i.leftR.expect(8.U)
      i.leftW.expect(8.U)
      request(8, cache = 0)
      i.need.expect(32.U)
      waitCredit()
      u.ar.valid.poke(false.B)
      i.mtime.poke(257.U)
      waitCredit()
      i.mtime.poke(512.U)
      waitCredit()
      a.readEnable.poke(false.B)
      launch(8, paid = false)
      read(8)
    }
  }

  it should "reserve before W and drain a promised AW across a strict reload" in {
    simulate(new BudgetGate(2, strict = true)) { dut =>
      val x = new Driver(dut)
      import x._
      a.period.poke(256.U)
      a.budgetW.poke(4.U)
      i.mtime.poke(255.U)
      request(2, write = true)
      u.w.valid.poke(true.B)
      u.w.bits.data.poke(42.U)
      u.w.bits.strb.poke(15.U)
      u.w.bits.last.poke(false.B)
      waitCredit()
      u.aw.valid.poke(false.B)
      a.budgetW.poke(8.U)
      i.mtime.poke(256.U)
      d.aw.ready.poke(false.B)
      d.aw.valid.expect(true.B)
      u.w.ready.expect(true.B)
      i.debitW.expect(false.B)
      step()
      i.mtime.poke(511.U)
      u.w.bits.last.poke(true.B)
      d.w.bits.last.expect(true.B)
      step()
      u.w.valid.poke(false.B)
      i.mtime.poke(512.U)
      a.budgetW.poke(0.U)
      d.aw.valid.expect(true.B)
      d.aw.bits.addr.expect(0x1000.U)
      i.blocked.expect(false.B)
      step()
      d.aw.ready.poke(true.B)
      i.acceptedW.expect(true.B)
      i.debitW.expect(false.B)
      i.bytes.expect(8.U)
      step()
      i.leftW.expect(0.U)
      d.b.valid.poke(true.B)
      u.b.ready.poke(false.B)
      u.b.valid.expect(true.B)
      i.done.expect(false.B)
      step(2)
      u.b.ready.poke(true.B)
      i.done.expect(true.B)
      step()
      d.b.valid.poke(false.B)
      i.leftR.expect(16.U)
    }
  }

  it should "block a second raw write while draining the first B" in {
    simulate(new BudgetGate(1)) { dut =>
      val x = new Driver(dut)
      import x._
      a.budgetW.poke(4.U)
      step()
      request(2, write = true)
      u.w.valid.poke(true.B)
      u.w.bits.strb.poke(15.U)
      u.w.bits.data.poke(10.U)
      u.w.bits.last.poke(false.B)
      i.debitW.expect(true.B)
      d.w.bits.last.expect(true.B)
      step()
      u.aw.valid.poke(false.B)
      u.w.bits.data.poke(20.U)
      u.w.bits.last.poke(true.B)
      d.b.valid.poke(true.B)
      d.b.ready.expect(true.B)
      u.b.valid.expect(false.B)
      i.spentW.expect(true.B)
      waitCredit()
      d.b.valid.poke(false.B)
      for (_ <- 1 to 6) waitCredit()
      i.leftW.expect(4.U)
      i.leftR.expect(16.U)
      d.aw.bits.addr.expect(0x1004.U)
      i.debitW.expect(true.B)
      u.w.ready.expect(true.B)
      step()
      u.w.valid.poke(false.B)
      d.b.valid.poke(true.B)
      i.done.expect(true.B)
      step()
    }
  }
}
