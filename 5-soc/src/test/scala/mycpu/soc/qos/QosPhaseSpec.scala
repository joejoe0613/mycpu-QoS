// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

class QosPhaseSpec extends AnyFlatSpec with ChiselSim {
  "Calibration mode" should "schedule START and distinguish offered and accepted AR" in {
    simulate(new QosRegs(0x80000000L, 0x40000, calibration = true)) { c =>
      val i = c.io
      val b = i.bus
      val d = i.dma
      b.b.ready.poke(true.B)
      b.ar.valid.poke(false.B)
      b.r.ready.poke(true.B)
      d.ar.ready.poke(false.B)
      d.aw.ready.poke(false.B)
      d.w.ready.poke(false.B)
      d.b.valid.poke(false.B)
      d.r.valid.poke(false.B)
      var time = 4000
      def tick(): Unit = {
        i.mtime.poke(time.U)
        c.clock.step()
        time += 1
      }
      def write(off: Int, data: Long): Unit = {
        b.aw.valid.poke(true.B)
        b.aw.bits.addr.poke((QosMap.Base + off).U)
        b.w.valid.poke(true.B)
        b.w.bits.strb.poke(15.U)
        b.w.bits.data.poke(data.U)
        b.aw.ready.expect(true.B)
        b.w.ready.expect(true.B)
        tick()
        b.aw.valid.poke(false.B)
        b.w.valid.poke(false.B)
        b.b.valid.expect(true.B)
        b.b.bits.resp.expect(0.U)
        tick()
      }
      write(8, 0x80000040L)
      write(12, 0x80012040L)
      write(16, 1)
      write(20, 16384)
      write(0x124, 1)
      i.lenLimit.expect(1.U)
      write(0x128, 4080)
      write(0, 5)
      while (time <= 4080) {
        i.busy.expect(false.B)
        d.ar.valid.expect(false.B)
        tick()
      }
      i.busy.expect(true.B)
      while (time < 4095) { tick() }
      d.ar.valid.expect(true.B)
      d.ar.bits.len.expect(15.U)
      d.ar.bits.addr.expect(0x80000040L.U)
      d.ar.ready.poke(true.B)
      tick()
      d.ar.valid.expect(false.B)
    }
  }
}
