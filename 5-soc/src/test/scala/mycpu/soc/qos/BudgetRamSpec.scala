// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.BudgetGate
import org.scalatest.flatspec.AnyFlatSpec

/** Hold a four-word request continuously. Count real RAM address transfers. */
class BudgetRamHarness extends Module {
  val io = IO(new Bundle {
    val init = Input(Bool())
    val tick = Input(UInt(16.W))
    val enabled = Input(Bool())
    val accepted, blocked, beat, last = Output(Bool())
    val data = Output(UInt(32.W))
  })
  private val g = Module(new BudgetGate(4, strict = true)).io
  private val ram = Module(new QosRam(64, true)).io
  ram.i.ar.valid := false.B
  ram.i.aw.valid := false.B
  ram.i.w.valid := false.B
  ram.i.ar.bits := 0.U.asTypeOf(ram.i.ar.bits)
  ram.i.aw.bits := 0.U.asTypeOf(ram.i.aw.bits)
  ram.i.w.bits := 0.U.asTypeOf(ram.i.w.bits)
  ram.i.r.ready := true.B
  ram.i.b.ready := true.B
  ram.load.valid := io.init
  ram.load.bits.addr := io.tick << 2
  ram.load.bits.data := 100.U + io.tick
  ram.d <> g.down
  g.active := 0.U.asTypeOf(g.active)
  g.active.readEnable := io.enabled
  g.active.period := 256.U
  g.active.budgetR := 32.U
  g.mtime := io.tick
  g.lenLimit := 15.U
  g.up.ar.valid := !io.init
  g.up.ar.bits := 0.U.asTypeOf(g.up.ar.bits)
  g.up.ar.bits.size := 2.U
  g.up.ar.bits.burst := 1.U
  g.up.ar.bits.len := 3.U
  g.up.ar.bits.cache := 2.U
  g.up.r.ready := true.B
  g.up.aw.valid := false.B
  g.up.aw.bits := 0.U.asTypeOf(g.up.aw.bits)
  g.up.w.valid := false.B
  g.up.w.bits := 0.U.asTypeOf(g.up.w.bits)
  g.up.b.ready := true.B
  io.accepted := ram.d.ar.fire
  io.blocked := g.blocked
  io.beat := g.up.r.fire
  io.last := g.up.r.bits.last
  io.data := g.up.r.bits.data
  when(g.up.r.valid) { assert(g.up.r.bits.resp === 0.U) }
}

class BudgetRamSpec extends AnyFlatSpec with ChiselSim {
  "BudgetRam" should "limit sustained RAM reads and release the cap on disable" in {
    simulate(new BudgetRamHarness) { dut =>
      val i = dut.io
      i.init.poke(true.B)
      i.enabled.poke(false.B)
      for (j <- 0 until 4) {
        i.tick.poke(j.U)
        dut.clock.step()
      }
      i.init.poke(false.B)
      var beats = 0
      for (period <- 0 until 4) {
        val limited = period < 3
        i.enabled.poke(limited.B)
        var accepted, blocked = 0
        for (phase <- 0 until 256) {
          i.tick.poke((period*256+phase).U)
          if (i.accepted.peek().litToBoolean) {
            assert(phase == 4*accepted)
            accepted += 1
          }
          if (i.blocked.peek().litToBoolean) blocked += 1
          if (i.beat.peek().litToBoolean) {
            i.data.expect((100+beats%4).U)
            i.last.expect((beats%4 == 3).B)
            beats += 1
          }
          dut.clock.step()
        }
        assert(accepted == (if (limited) 2 else 64))
        assert(blocked == (if (limited) 248 else 0))
        info(s"BUDGET_RAM $period,$limited,256,$accepted,${accepted*16},$blocked")
      }
      // The final accepted burst has one remaining beat at the measurement boundary.
      i.beat.expect(true.B)
      i.last.expect(true.B)
      i.data.expect(103.U)
      assert(beats == 279)
    }
  }
}
