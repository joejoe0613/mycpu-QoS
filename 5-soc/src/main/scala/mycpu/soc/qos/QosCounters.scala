// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util.PopCount

class QosTotals extends Bundle {
  val cycles, cpuStarts, dmaStarts, forced, cpuWait, dmaWait = UInt(64.W)
  val readBeats, writeBeats, writeBytes, responses = UInt(64.W)
}

/** The opening MARK clears history. The closing MARK includes this edge's
  * transfers. A burst can cross either boundary, so count handshakes directly.
  */
class QosCounters(freeRunning: Boolean = false) extends Module {
  val io = IO(new Bundle {
    val mark, cpuStart, dmaStart, forced, cpuWait, dmaWait = Input(Bool())
    val rFire, wFire, bFire = Input(Bool())
    val strb = Input(UInt(4.W))
    val valid = Output(Bool())
    val totals = Output(new QosTotals)
  })
  private val active = RegInit(false.B)
  private val totals = RegInit(0.U.asTypeOf(new QosTotals))
  private val next = Wire(new QosTotals)
  next.cycles := totals.cycles + 1.U
  next.cpuStarts := totals.cpuStarts + io.cpuStart
  next.dmaStarts := totals.dmaStarts + io.dmaStart
  next.forced := totals.forced + io.forced
  next.cpuWait := totals.cpuWait + io.cpuWait
  next.dmaWait := totals.dmaWait + io.dmaWait
  next.readBeats := totals.readBeats + io.rFire
  next.writeBeats := totals.writeBeats + io.wFire
  next.writeBytes := totals.writeBytes + Mux(io.wFire, PopCount(io.strb), 0.U)
  next.responses := totals.responses + io.bFire
  // A cumulative snapshot includes the current edge. Subtracting two
  // snapshots therefore measures exactly (opening MARK, closing MARK].
  if (freeRunning) {
    totals := next
    io.valid := io.mark
    io.totals := next
  } else {
    when(io.mark) { active := !active }
    when(active) {
      totals := next
    }.elsewhen(io.mark) {
      totals := 0.U.asTypeOf(new QosTotals)
    }
    io.valid := active && io.mark
    io.totals := Mux(io.valid, next, totals)
  }
}

object QosCounters {
  /** Passive taps only. A write may have skewed AW and W acceptance. */
  def attach(port: QosPort, mark: Bool, cumulative: Boolean = false): QosCounters = {
    val mon = Module(new QosCounters(cumulative))
    val p = port.io
    val c = p.cpu
    val d = p.dma
    mon.io.mark := mark
    mon.io.cpuStart := p.cpuStart
    mon.io.dmaStart := p.dmaStart
    mon.io.forced := p.forced
    mon.io.cpuWait := (c.ar.valid && !c.ar.ready) || (c.aw.valid && !c.aw.ready) ||
      (c.w.valid && !c.w.ready)
    mon.io.dmaWait := p.dmaWait
    mon.io.rFire := d.r.fire
    mon.io.wFire := d.w.fire
    mon.io.strb := d.w.bits.strb
    mon.io.bFire := d.b.fire
    mon
  }

  def report(port: QosPort, mark: Bool): QosCounters = {
    val counters = attach(port, mark)
    val m = counters.io
    val t = m.totals
    when(m.valid) {
      printf(p"QOS_COUNTS cycles=${t.cycles} cpu_starts=${t.cpuStarts} dma_starts=${t.dmaStarts} " +
        p"forced=${t.forced} cpu_wait=${t.cpuWait} dma_wait=${t.dmaWait} " +
        p"r_beats=${t.readBeats} w_beats=${t.writeBeats} w_bytes=${t.writeBytes} b=${t.responses}\n")
    }
    counters
  }
}
