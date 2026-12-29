// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

/** Tie the V1 cap to one so the second competing grant is forced. */
class CounterPortHarness extends Module {
  val io = IO(new Bundle {
    val mark, cpu, aw, w, last, ready, r, b = Input(Bool())
    val totals = Output(new QosTotals)
    val valid = Output(Bool())
  })
  private val port = Module(new QosPort("v1", 1))
  private val p = port.io
  p.inWindow := false.B
  for (x <- Seq(p.cpu, p.dma)) {
    for (a <- Seq(x.ar, x.aw)) {
      a.valid := false.B
      a.bits := 0.U.asTypeOf(new Axi4Addr)
      a.bits.size := 2.U
      a.bits.burst := 1.U
    }
    x.w.valid := false.B
    x.w.bits := 0.U.asTypeOf(new Axi4Write)
    x.r.ready := true.B
    x.b.ready := true.B
  }
  p.cpu.ar.valid := io.cpu
  p.dma.aw.valid := io.aw
  p.dma.aw.bits.len := 1.U
  p.dma.w.valid := io.w
  p.dma.w.bits.strb := 15.U
  p.dma.w.bits.last := io.last
  p.mem.ar.ready := true.B
  p.mem.aw.ready := io.ready
  p.mem.w.ready := io.ready
  p.mem.r.valid := io.r
  p.mem.r.bits := 0.U.asTypeOf(new Axi4Read)
  p.mem.r.bits.last := true.B
  p.mem.b.valid := io.b
  p.mem.b.bits := 0.U.asTypeOf(new Axi4WriteResp)
  private val m = QosCounters.report(port, io.mark).io
  io.totals := m.totals
  io.valid := m.valid
}

class QosCountersSpec extends AnyFlatSpec with ChiselSim {
  "QoS counters" should "exclude open, include close, freeze and restart" in {
    simulate(new QosCounters) { c =>
      val i = c.io
      val t = i.totals
      i.cpuStart.poke(false.B)
      i.dmaStart.poke(false.B)
      i.forced.poke(false.B)
      i.cpuWait.poke(false.B)
      i.dmaWait.poke(false.B)
      i.strb.poke(15.U)
      i.wFire.poke(true.B)
      i.rFire.poke(false.B)
      i.bFire.poke(false.B)
      i.mark.poke(true.B)
      i.valid.expect(false.B)
      c.clock.step()
      i.mark.poke(false.B)
      i.strb.poke(5.U)
      c.clock.step()
      i.wFire.poke(false.B)
      i.rFire.poke(true.B)
      i.mark.poke(true.B)
      i.valid.expect(true.B)
      t.cycles.expect(2.U)
      t.readBeats.expect(1.U)
      t.writeBeats.expect(1.U)
      t.writeBytes.expect(2.U)
      c.clock.step()
      i.mark.poke(false.B)
      c.clock.step(3)
      t.cycles.expect(2.U)
      t.readBeats.expect(1.U)
      i.mark.poke(true.B)
      c.clock.step()
      i.rFire.poke(false.B)
      i.valid.expect(true.B)
      t.cycles.expect(1.U)
      t.readBeats.expect(0.U)
      t.writeBytes.expect(0.U)
      c.clock.step()
    }
  }

  it should "count forced starts once through stalls and same-edge handoffs" in {
    simulate(new CounterPortHarness) { c =>
      val i = c.io
      val t = i.totals
      i.mark.poke(true.B)
      i.cpu.poke(false.B)
      i.aw.poke(false.B)
      i.w.poke(false.B)
      i.last.poke(false.B)
      i.ready.poke(false.B)
      i.r.poke(false.B)
      i.b.poke(false.B)
      c.clock.step()
      i.mark.poke(false.B)
      i.cpu.poke(true.B)
      i.aw.poke(true.B)
      i.w.poke(true.B)
      c.clock.step() // CPU wins, DMA waits
      i.r.poke(true.B)
      c.clock.step() // CPU retires, forced DMA reserved but stalled
      i.r.poke(false.B)
      i.ready.poke(true.B)
      c.clock.step() // first W and AW
      i.aw.poke(false.B)
      i.last.poke(true.B)
      i.ready.poke(false.B)
      c.clock.step() // continuation stall is not a grant wait
      i.ready.poke(true.B)
      c.clock.step()
      i.w.poke(false.B)
      i.b.poke(true.B)
      i.mark.poke(true.B)
      i.valid.expect(true.B)
      t.cycles.expect(6.U)
      t.cpuStarts.expect(2.U)
      t.dmaStarts.expect(1.U)
      t.forced.expect(1.U)
      t.cpuWait.expect(4.U)
      t.dmaWait.expect(2.U)
      t.writeBeats.expect(2.U)
      t.writeBytes.expect(8.U)
      t.responses.expect(1.U)
      c.clock.step()
    }
  }
}
