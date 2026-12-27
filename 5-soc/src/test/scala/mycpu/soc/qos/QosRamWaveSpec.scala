// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

/** Short deterministic trace. Enable tracing with the ScalaTest option -DemitVcd=1. */
class QosRamWaveSpec extends AnyFlatSpec with ChiselSim {
  "QosRam" should "show burst timing handoffs and backpressure" in {
    simulate(new QosRam(2048, syncRead = true, h = 2, waitCycles = 0)) { c =>
      val d = c.io.d
      val i = c.io.i
      val base = BigInt("80001000", 16)
      val tag = BigInt("abcd0000", 16)
      def step(): Unit = c.clock.step()
      c.io.load.valid.poke(false.B)
      c.io.load.bits.addr.poke(0.U)
      c.io.load.bits.data.poke(0.U)
      i.ar.valid.poke(false.B)
      i.ar.bits.addr.poke(0.U)
      i.aw.valid.poke(false.B)
      i.aw.bits.addr.poke(0.U)
      i.w.valid.poke(false.B)
      i.w.bits.data.poke(0.U)
      i.w.bits.strb.poke(0.U)
      i.r.ready.poke(true.B)
      i.b.ready.poke(true.B)
      for (ch <- Seq(d.ar, d.aw)) {
        ch.valid.poke(false.B)
        ch.bits.addr.poke(base.U)
        ch.bits.len.poke(3.U)
        ch.bits.id.poke(0.U)
        ch.bits.cache.poke(2.U)
        ch.bits.size.poke(2.U)
        ch.bits.burst.poke(1.U)
      }
      d.w.valid.poke(false.B)
      d.w.bits.strb.poke(15.U)
      d.w.bits.data.poke(0.U)
      d.w.bits.last.poke(false.B)
      d.r.ready.poke(true.B)
      d.b.ready.poke(true.B)
      c.clock.step(3)

      // t=0 through 5. Beat 2 is held until t=3.
      for (t <- 0 until 6) {
        val beat = if (t == 0) 1 else math.max(2, t - 1)
        d.aw.valid.poke((t == 0).B)
        d.w.valid.poke(true.B)
        d.w.bits.data.poke((tag + beat).U)
        d.w.bits.last.poke((beat == 4).B)
        if (t == 0) d.aw.ready.expect(true.B)
        d.w.ready.expect((t == 0 || t >= 3).B)
        d.b.valid.expect(false.B)
        step()
      }
      d.w.valid.poke(false.B)
      d.w.bits.last.poke(false.B)
      // t=6. B and AR transfer on the same rising edge.
      d.b.valid.expect(true.B)
      d.b.bits.resp.expect(0.U)
      d.ar.valid.poke(true.B)
      d.ar.ready.expect(true.B)
      step()
      d.ar.valid.poke(false.B)
      for (_ <- 1 to 2) { d.r.valid.expect(false.B); step() }
      for (k <- 1 to 4) {
        d.r.valid.expect(true.B)
        d.r.bits.data.expect((tag + k).U)
        d.r.bits.last.expect((k == 4).B)
        d.r.bits.resp.expect(0.U)
        if (k == 4) {
          // t=12. Start a one-beat write on the RLAST edge.
          d.aw.valid.poke(true.B)
          d.aw.bits.addr.poke((base + 16).U)
          d.aw.bits.len.poke(0.U)
          d.w.valid.poke(true.B)
          d.w.bits.data.poke("h1234abcd".U)
          d.w.bits.last.poke(true.B)
          d.aw.ready.expect(true.B)
          d.w.ready.expect(true.B)
        }
        step()
      }
      d.aw.valid.poke(false.B)
      d.w.valid.poke(false.B)
      d.w.bits.last.poke(false.B)
      d.b.ready.poke(false.B)
      for (_ <- 1 to 2) { d.b.valid.expect(false.B); step() }
      for (_ <- 1 to 3) { d.b.valid.expect(true.B); d.b.bits.resp.expect(0.U); step() }
      d.b.ready.poke(true.B)
      d.b.valid.expect(true.B)
      step()
      d.b.valid.expect(false.B)
      // t=19. Read the word just written, then stall its final response.
      d.ar.valid.poke(true.B)
      d.ar.bits.addr.poke((base + 16).U)
      d.ar.bits.len.poke(0.U)
      d.ar.ready.expect(true.B)
      step()
      d.ar.valid.poke(false.B)
      d.r.ready.poke(false.B)
      for (_ <- 1 to 2) { d.r.valid.expect(false.B); step() }
      for (k <- 0 to 3) {
        d.r.ready.poke((k == 3).B)
        d.r.valid.expect(true.B)
        d.r.bits.data.expect("h1234abcd".U)
        d.r.bits.last.expect(true.B)
        d.r.bits.resp.expect(0.U)
        step()
      }
      d.r.valid.expect(false.B)
      c.clock.step(3)
    }
  }
}
