// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.FragSeq
import org.scalatest.flatspec.AnyFlatSpec

class FragSeqWriteSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(dut: FragSeq) {
    val i = dut.io
    val u = i.up
    val d = i.down
    def step(): Unit = dut.clock.step()
    i.admit.poke(true.B)
    i.lenLimit.poke(0.U)
    u.ar.valid.poke(false.B)
    u.aw.valid.poke(false.B)
    u.w.valid.poke(false.B)
    u.r.ready.poke(true.B)
    u.b.ready.poke(true.B)
    d.aw.ready.poke(true.B)
    d.ar.ready.poke(true.B)
    d.w.ready.poke(true.B)
    d.r.valid.poke(false.B)
    d.b.valid.poke(false.B)
    d.b.bits.id.poke(0.U)
    d.b.bits.resp.poke(0.U)

    def address(a: Axi4Addr, base: Long, n: Int, cache: Int): Unit = {
      a.id.poke(0.U)
      a.size.poke(Axi4.Word.U)
      a.burst.poke(Axi4.Incr.U)
      a.cache.poke(cache.U)
      a.addr.poke(base.U)
      a.len.poke((n-1).U)
    }
    def request(base: Long, n: Int, cap: Int, cache: Int = 2): Unit = {
      address(u.aw.bits, base, n, cache)
      u.aw.valid.poke(true.B)
      i.lenLimit.poke((cap-1).U)
      u.aw.ready.expect(true.B)
    }
    def offer(base: Long, beats: Int, ready: Boolean = true, cache: Int = 2): Unit = {
      d.aw.ready.poke(ready.B)
      d.aw.valid.expect(true.B)
      d.aw.bits.addr.expect(base.U)
      d.aw.bits.len.expect((beats-1).U)
      d.aw.bits.id.expect(0.U)
      d.aw.bits.size.expect(Axi4.Word.U)
      d.aw.bits.burst.expect(Axi4.Incr.U)
      d.aw.bits.cache.expect(cache.U)
      i.candidateValid.expect(true.B)
      i.candidateWrite.expect(true.B)
      i.candidateBeats.expect(beats.U)
      i.writeCharge.expect(ready.B)
      i.chargeBytes.expect((if (ready) 4*beats else 0).U)
    }
    def noAw(): Unit = {
      d.aw.valid.expect(false.B)
      i.writeCharge.expect(false.B)
    }
    def data(k: Int, n: Int): Unit = {
      u.w.valid.poke(true.B)
      u.w.bits.data.poke((0xab000000L+k).U)
      u.w.bits.strb.poke((k%16).U)
      u.w.bits.last.poke((k == n).B)
    }
    def beat(k: Int, n: Int, last: Boolean, ready: Boolean = true): Unit = {
      data(k, n)
      d.w.ready.poke(ready.B)
      u.w.ready.expect(ready.B)
      d.w.valid.expect(true.B)
      d.w.bits.data.expect((0xab000000L+k).U)
      d.w.bits.strb.expect((k%16).U)
      d.w.bits.last.expect(last.B)
    }
    def blocked(): Unit = {
      d.w.valid.expect(false.B)
      u.w.ready.expect(false.B)
    }
    def response(code: Int, merged: Option[Int], ready: Boolean = true): Unit = {
      d.b.valid.poke(true.B)
      d.b.bits.resp.poke(code.U)
      u.b.ready.poke(ready.B)
      d.b.ready.expect((merged.isEmpty || ready).B)
      u.b.valid.expect(merged.isDefined.B)
      merged.foreach { status =>
        u.b.bits.id.expect(0.U)
        u.b.bits.resp.expect(status.U)
      }
      i.done.expect((merged.isDefined && ready).B)
    }

    // The next fragment may accept AW and its first W on the previous B edge.
    def burst(base: Long, n: Int, cap: Int, cache: Int, bad: Set[Int]): Int = {
      val stride = if (cache == 0) n else cap
      var fragments = 0
      request(base, n, cap, cache)
      for (k <- 1 to n) {
        val start = (k-1) % stride == 0
        if (start && k > 1) response(if (bad(fragments)) 2 else 0, None)
        else {
          d.b.valid.poke(false.B)
          u.b.valid.expect(false.B)
          i.done.expect(false.B)
        }
        if (start) {
          offer(base+4*(k-1), math.min(stride, n-k+1), cache = cache)
          fragments += 1
        } else noAw()
        beat(k, n, k == n || k % stride == 0)
        step()
        u.aw.valid.poke(false.B)
        i.lenLimit.poke(0.U)
      }
      u.w.valid.poke(false.B)
      response(if (bad(fragments)) 2 else 0, Some(if (bad.nonEmpty) 2 else 0))
      noAw()
      blocked()
      step()
      d.b.valid.poke(false.B)
      u.b.valid.expect(false.B)
      i.done.expect(false.B)
      fragments
    }
  }

  "FragSeq" should "split a 4 4 2 write and return one B" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      assert(x.burst(0x2000, 10, 4, 2, Set.empty) == 3)
    }
  }

  it should "hold WLAST and merge errors with W before AW" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      import x._
      data(1, 4)
      blocked()
      step()
      i.admit.poke(false.B)
      request(0x2ff0, 4, 2)
      noAw()
      blocked()
      step()
      u.aw.valid.poke(false.B)
      i.admit.poke(true.B)
      offer(0x2ff0, 2, ready = false)
      beat(1, 4, false)
      step()
      i.admit.poke(false.B)
      i.lenLimit.poke(15.U)
      for (ready <- Seq(false, false, true)) {
        offer(0x2ff0, 2, ready = false)
        beat(2, 4, true, ready)
        step()
      }
      data(3, 4)
      offer(0x2ff0, 2)
      blocked()
      step()
      noAw()
      blocked()
      step()
      response(2, None, ready = false)
      noAw()
      blocked()
      step()
      d.b.valid.poke(false.B)
      i.admit.poke(true.B)
      offer(0x2ff8, 2)
      beat(3, 4, false, ready = false)
      step()
      noAw()
      beat(3, 4, false)
      step()
      for (ready <- Seq(false, true)) {
        beat(4, 4, true, ready)
        step()
      }
      u.w.valid.poke(false.B)
      for (ready <- Seq(false, false, true)) {
        response(0, Some(2), ready)
        noAw()
        blocked()
        step()
      }
      d.b.valid.poke(false.B)
      u.b.valid.expect(false.B)
      i.done.expect(false.B)
    }
  }

  it should "include final errors and clear merged status between originals" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      for (bad <- Seq(Set(1), Set(2), Set(3), Set(1, 3), Set.empty[Int])) {
        assert(x.burst(0x3000, 5, 2, 2, bad) == 3)
      }
    }
  }

  it should "hand off write to write to read to write on response edges" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      import x._
      request(0x1000, 1, 1)
      offer(0x1000, 1)
      beat(1, 1, true)
      step()
      response(2, Some(2))
      request(0x2000, 1, 1)
      offer(0x2000, 1)
      beat(1, 1, true)
      step()
      u.aw.valid.poke(false.B)
      u.w.valid.poke(false.B)
      address(u.ar.bits, 0x3000, 1, 2)
      u.ar.valid.poke(true.B)
      response(0, Some(0))
      u.ar.ready.expect(true.B)
      d.ar.valid.expect(true.B)
      d.ar.bits.addr.expect(0x3000.U)
      i.readCharge.expect(true.B)
      step()
      d.b.valid.poke(false.B)
      u.ar.valid.poke(false.B)
      d.r.valid.poke(true.B)
      d.r.bits.id.poke(0.U)
      d.r.bits.data.poke(42.U)
      d.r.bits.resp.poke(0.U)
      d.r.bits.last.poke(true.B)
      u.r.valid.expect(true.B)
      u.r.bits.last.expect(true.B)
      i.done.expect(true.B)
      request(0x4000, 1, 1)
      offer(0x4000, 1)
      beat(1, 1, true)
      step()
      d.r.valid.poke(false.B)
      u.aw.valid.poke(false.B)
      u.w.valid.poke(false.B)
      response(0, Some(0))
      step()
    }
  }

  it should "check every write length limit and cache choice at a page end" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      var bursts, fragments, beats = 0
      for (cache <- Seq(2, 0); n <- 1 to 16; cap <- 1 to 16) {
        fragments += x.burst(0x100000000L-4*n, n, cap, cache, Set.empty)
        bursts += 1
        beats += n
      }
      assert(bursts == 512 && fragments == 826 && beats == 4352)
      info(s"PASS $bursts write bursts, $fragments AW fragments, $beats W beats")
    }
  }
}
