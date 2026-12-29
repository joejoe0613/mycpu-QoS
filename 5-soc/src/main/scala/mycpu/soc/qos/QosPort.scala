// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util.log2Ceil

/** One serialized data port. The DMA input carries whole bursts for V0/V1.
  * inWindow is the current phase decision from the common mtime domain.
  * An owner is reserved as soon as VALID is offered, even before READY.
  * The registered owner always receives the old response on a handoff.
  */
class QosPort(policy: String, cpuRunMax: Int = 8) extends Module {
  require(policy == "v0" || policy == "v1")
  require(cpuRunMax >= 1)
  val io = IO(new Bundle {
    val cpu = Flipped(new Axi4IO)
    val dma = Flipped(new Axi4IO)
    val mem = new Axi4IO
    val inWindow = Input(Bool())
    // Start pulses refer to the first accepted channel of a transaction.
    val cpuStart = Output(Bool())
    val dmaStart = Output(Bool())
    val dmaWait = Output(Bool())
    val forced = Output(Bool())
    val cpuRun = Output(UInt(log2Ceil(cpuRunMax + 1).W))
  })

  private val c = io.cpu
  private val d = io.dma
  private val m = io.mem
  Axi4Checker(c)
  Axi4Checker(d, dma = true)
  Axi4Checker(m)

  private val busy = RegInit(false.B)
  private val ownerDma = RegInit(false.B)
  private val writing = RegInit(false.B)
  private val arSeen = RegInit(false.B)
  private val awSeen = RegInit(false.B)
  private val wLastSeen = RegInit(false.B)
  private val started = RegInit(false.B)
  private val preferDma = RegInit(false.B)
  private val run = RegInit(0.U(log2Ceil(cpuRunMax + 1).W))
  io.cpuRun := run

  // Never route an old response using the next arbitration decision.
  private def respond(x: Axi4IO, owns: Bool): Unit = {
    x.r.bits := m.r.bits
    x.b.bits := m.b.bits
    x.r.valid := owns && !writing && m.r.valid
    x.b.valid := owns && writing && m.b.valid
  }
  respond(c, busy && !ownerDma)
  respond(d, busy && ownerDma)
  m.r.ready := busy && !writing && Mux(ownerDma, d.r.ready, c.r.ready)
  m.b.ready := busy && writing && Mux(ownerDma, d.b.ready, c.b.ready)
  private val retiring = (m.r.fire && m.r.bits.last) || m.b.fire
  private val free = !busy || retiring

  private def wants(x: Axi4IO): Bool = x.ar.valid || x.aw.valid || x.w.valid
  private val cpuReq = wants(c)
  private val dmaReq = wants(d)
  private val atCap = run === cpuRunMax.U
  private val dmaWinsTie = if (policy == "v0") preferDma else !io.inWindow && atCap
  private val pickDma = dmaReq && (!cpuReq || dmaWinsTie)
  private val useDma = Mux(free, pickDma, ownerDma)
  private val active = !free || cpuReq || dmaReq
  private val isWrite = Mux(free, !Mux(useDma, d.ar.valid, c.ar.valid), writing)
  private val allowAr = active && !isWrite && (free || !arSeen)
  private val allowAw = active && isWrite && (free || !awSeen)
  private val allowW = active && isWrite && (free || !wLastSeen)

  m.ar.valid := allowAr && Mux(useDma, d.ar.valid, c.ar.valid)
  m.aw.valid := allowAw && Mux(useDma, d.aw.valid, c.aw.valid)
  m.w.valid := allowW && Mux(useDma, d.w.valid, c.w.valid)
  m.ar.bits := Mux(useDma, d.ar.bits, c.ar.bits)
  m.aw.bits := Mux(useDma, d.aw.bits, c.aw.bits)
  m.w.bits := Mux(useDma, d.w.bits, c.w.bits)
  private def accept(x: Axi4IO, selected: Bool): Unit = {
    x.ar.ready := selected && allowAr && m.ar.ready
    x.aw.ready := selected && allowAw && m.aw.ready
    x.w.ready := selected && allowW && m.w.ready
  }
  accept(c, !useDma)
  accept(d, useDma)

  // A stalled request fixes the direction and owner. AW and W may arrive
  // independently. Count the first beat only once, even if W precedes AW.
  private val first = (free || !started) && (m.ar.fire || m.aw.fire || m.w.fire)
  private val forceNow = if (policy == "v1") cpuReq && dmaReq && dmaWinsTie else false.B
  private val pendingForce = RegInit(false.B)
  io.cpuStart := first && !useDma
  io.dmaStart := first && useDma
  // Exclude continuation W beats of an already granted DMA transaction.
  io.dmaWait := dmaReq && (free || !ownerDma || !started) && !io.dmaStart
  io.forced := io.dmaStart && Mux(free, forceNow, pendingForce)
  when(free) {
    busy := active
    ownerDma := pickDma
    writing := active && isWrite
    pendingForce := forceNow
  }
  started := (!free && started) || first
  arSeen := (!free && arSeen) || m.ar.fire
  awSeen := (!free && awSeen) || m.aw.fire
  wLastSeen := (!free && wLastSeen) || (m.w.fire && m.w.bits.last)

  if (policy == "v0") {
    when(first) { preferDma := !useDma }
  } else {
    // Match the Python fixture. Only competing, outside-window CPU starts
    // count. Entering a window alone does not create a new grant.
    when(io.dmaStart || !dmaReq || (io.cpuStart && io.inWindow)) {
      run := 0.U
    }.elsewhen(io.cpuStart && !atCap) {
      run := run + 1.U
    }
  }
  assert(!(c.r.valid && d.r.valid) && !(c.b.valid && d.b.valid), "response broadcast")
  assert(!(io.cpuStart && io.dmaStart), "double grant")
}
