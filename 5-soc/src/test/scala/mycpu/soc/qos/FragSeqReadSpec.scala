// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.FragSeq
import org.scalatest.flatspec.AnyFlatSpec

class FragSeqReadSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(dut: FragSeq) {
    val i = dut.io
    val u = i.up
    val d = i.down
    def step(): Unit = {
      i.writeCharge.expect(false.B)
      d.aw.valid.expect(false.B)
      d.w.valid.expect(false.B)
      u.b.valid.expect(false.B)
      dut.clock.step()
    }
    def request(addr: Long, n: Int, cap: Int, cache: Int = 2): Unit = {
      val a = u.ar.bits
      a.id.poke(0.U)
      a.addr.poke(addr.U)
      a.size.poke(Axi4.Word.U)
      a.burst.poke(Axi4.Incr.U)
      a.len.poke((n-1).U)
      a.cache.poke(cache.U)
      i.lenLimit.poke((cap-1).U)
      u.ar.valid.poke(true.B)
    }
    def offer(addr: Long, beats: Int, cache: Int = 2, stall: Boolean = false): Unit = {
      d.ar.valid.expect(true.B)
      d.ar.bits.addr.expect(addr.U)
      d.ar.bits.len.expect((beats-1).U)
      d.ar.bits.id.expect(0.U)
      d.ar.bits.size.expect(Axi4.Word.U)
      d.ar.bits.burst.expect(Axi4.Incr.U)
      d.ar.bits.cache.expect(cache.U)
      i.candidateBeats.expect(beats.U)
      i.readCharge.expect((!stall).B)
      i.chargeBytes.expect((if (stall) 0 else 4*beats).U)
    }
    def quiet(): Unit = {
      d.ar.valid.expect(false.B)
      i.readCharge.expect(false.B)
      i.chargeBytes.expect(0.U)
    }
    def beat(data: Long, fragmentLast: Boolean, originalLast: Boolean,
             ready: Boolean = true, resp: Int = Axi4.Okay): Unit = {
      u.r.ready.poke(ready.B)
      d.r.valid.poke(true.B)
      d.r.bits.id.poke(0.U)
      d.r.bits.data.poke(data.U)
      d.r.bits.resp.poke(resp.U)
      d.r.bits.last.poke(fragmentLast.B)
      d.r.ready.expect(ready.B)
      u.r.valid.expect(true.B)
      u.r.bits.id.expect(0.U)
      u.r.bits.data.expect(data.U)
      u.r.bits.resp.expect(resp.U)
      u.r.bits.last.expect(originalLast.B)
      i.done.expect((ready && originalLast).B)
    }
    def idle(): Unit = {
      d.r.valid.poke(false.B)
      u.r.valid.expect(false.B)
      u.ar.ready.expect(true.B)
      i.done.expect(false.B)
      quiet()
    }
    u.aw.valid.poke(false.B)
    u.w.valid.poke(false.B)
    u.b.ready.poke(true.B)
    d.aw.ready.poke(true.B)
    d.w.ready.poke(true.B)
    d.b.valid.poke(false.B)
    i.admit.poke(true.B)
    d.ar.ready.poke(true.B)
    u.r.ready.poke(true.B)
    d.r.valid.poke(false.B)
    u.ar.valid.poke(false.B)
  }

  "FragSeq" should "rebuild one RLAST for a 4 4 2 read" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      x.request(0x1000, 10, 4)
      x.u.ar.ready.expect(true.B)
      x.offer(0x1000, 4)
      x.step()
      x.u.ar.valid.poke(false.B)
      x.i.lenLimit.poke(0.U)
      for (k <- 1 to 10) {
        x.beat(0xabc00000L+k, k == 4 || k == 8 || k == 10, k == 10)
        if (k == 4) x.offer(0x1010, 4)
        else if (k == 8) x.offer(0x1020, 2)
        else x.quiet()
        x.step()
      }
      x.idle()
      x.step()
    }
  }

  it should "stall addresses and responses and drain errors across fragments" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      x.request(0x1ff0, 4, 2)
      x.i.admit.poke(false.B)
      x.u.ar.ready.expect(true.B)
      x.i.candidateValid.expect(true.B)
      x.i.candidateBeats.expect(2.U)
      x.quiet()
      x.step()
      x.u.ar.valid.poke(false.B)
      x.i.lenLimit.poke(15.U)
      x.i.admit.poke(true.B)
      x.d.ar.ready.poke(false.B)
      x.offer(0x1ff0, 2, stall = true)
      x.step()
      x.i.admit.poke(false.B)
      x.offer(0x1ff0, 2, stall = true)
      x.step()
      x.d.ar.ready.poke(true.B)
      x.offer(0x1ff0, 2)
      x.step()
      x.i.admit.poke(true.B)
      x.beat(1, false, false, resp = Axi4.SlvErr)
      x.quiet()
      x.step()
      x.d.r.valid.poke(false.B)
      x.u.r.valid.expect(false.B)
      x.quiet()
      x.step()
      for (_ <- 0 until 3) {
        x.beat(2, true, false, ready = false)
        x.quiet()
        x.step()
      }
      x.d.ar.ready.poke(false.B)
      x.beat(2, true, false)
      x.offer(0x1ff8, 2, stall = true)
      x.step()
      x.d.r.valid.poke(false.B)
      x.d.ar.ready.poke(true.B)
      x.offer(0x1ff8, 2)
      x.step()
      x.beat(3, false, false)
      x.quiet()
      x.step()
      for (ready <- Seq(false, false, true)) {
        x.beat(4, true, true, ready, Axi4.SlvErr)
        x.quiet()
        x.step()
      }
      x.idle()
    }
  }

  it should "accept a new original AR on the final R transfer" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      x.request(0x1000, 1, 1)
      x.offer(0x1000, 1)
      x.step()
      x.request(0x2000, 3, 2)
      x.beat(1, true, true, ready = false)
      x.u.ar.ready.expect(false.B)
      x.quiet()
      x.step()
      x.beat(1, true, true)
      x.u.ar.ready.expect(true.B)
      x.offer(0x2000, 2)
      x.step()
      x.u.ar.valid.poke(false.B)
      for (k <- 1 to 3) {
        x.beat(16+k, k >= 2, k == 3)
        if (k == 2) x.offer(0x2008, 1) else x.quiet()
        x.step()
      }
      x.idle()
    }
  }

  it should "check every read length limit and cache choice at a page end" in {
    simulate(new FragSeq) { dut =>
      val x = new Driver(dut)
      var bursts, fragments, transfers = 0
      for (cache <- Seq(2, 0); n <- 1 to 16; cap <- 1 to 16) {
        val base = 0x100000000L-4*n
        val stride = if (cache == 0) n else cap
        x.request(base, n, cap, cache)
        x.u.ar.ready.expect(true.B)
        x.offer(base, math.min(n, stride), cache)
        x.step()
        x.u.ar.valid.poke(false.B)
        bursts += 1
        for (k <- 1 to n) {
          val last = k == n
          val boundary = last || k % stride == 0
          x.beat(base+4*(k-1), boundary, last)
          if (boundary) fragments += 1
          if (boundary && !last) x.offer(base+4*k, math.min(n-k, stride), cache)
          else x.quiet()
          x.step()
          transfers += 1
        }
        x.idle()
      }
      assert(bursts == 512 && fragments == 826 && transfers == 4352)
      info(s"PASS $bursts read bursts, $fragments AR fragments, $transfers R beats")
    }
  }
}
