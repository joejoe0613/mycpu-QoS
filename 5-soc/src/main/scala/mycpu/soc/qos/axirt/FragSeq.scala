// Copyright 2023 ETH Zurich and University of Bologna.
// Solderpad Hardware License, Version 0.51, see LICENSE for details.
// SPDX-License-Identifier: SHL-0.51
// Original authors: Wolfgang Roenninger, Andreas Kurth and Thomas Benz.
// Modified for MyCPU from pulp-platform/axi_rt v0.0.0-alpha.10,
// src/axi_gran_burst_splitter.sv. One serialized fragment, fixed burst
// limit and original-length RLAST, fragment WLAST and merged B.
package mycpu.soc.qos.axirt

import chisel3._
import mycpu.soc.qos.{Axi4, Axi4Checker, Axi4IO}

/** One original DMA transaction at a time. */
class FragSeq extends Module {
  val io = IO(new Bundle {
    val up = Flipped(new Axi4IO)
    val down = new Axi4IO
    val lenLimit = Input(UInt(4.W))
    val admit = Input(Bool())
    val candidateValid = Output(Bool())
    val candidateWrite = Output(Bool())
    val candidateBeats = Output(UInt(5.W))
    val readCharge = Output(Bool())
    val writeCharge = Output(Bool())
    val chargeBytes = Output(UInt(7.W))
    val done = Output(Bool())
  })

  private val u = io.up
  private val d = io.down
  private val c = Module(new FragSeqCtrl).io
  c.lenLimit := io.lenLimit
  c.admit := io.admit
  io.candidateValid := c.candidate.valid
  io.candidateWrite := c.candidate.valid && c.candidate.bits.write
  io.candidateBeats := c.candidate.bits.beats
  io.readCharge := c.readCharge
  io.writeCharge := c.writeCharge
  io.chargeBytes := c.chargeBytes
  io.done := c.done

  // One original transaction at a time. AW wins a simultaneous offer.
  c.request.valid := u.aw.valid || u.ar.valid
  c.request.bits.ax := Mux(u.aw.valid, u.aw.bits, u.ar.bits)
  c.request.bits.write := u.aw.valid
  u.aw.ready := c.request.ready
  u.ar.ready := c.request.ready && !u.aw.valid
  private val issueWrite = c.issue.bits.info.write
  d.ar.valid := c.issue.valid && !issueWrite
  d.aw.valid := c.issue.valid && issueWrite
  d.ar.bits := c.issue.bits.ax
  d.aw.bits := c.issue.bits.ax
  c.issue.ready := Mux(issueWrite, d.aw.ready, d.ar.ready)

  // RRESP belongs to its beat. An error neither ends nor suppresses the burst.
  private val reading = c.active.valid && !c.active.bits.write
  private val remaining = RegInit(0.U(5.W))
  u.r.valid := reading && d.r.valid
  d.r.ready := reading && u.r.ready
  u.r.bits := d.r.bits
  u.r.bits.last := remaining === 1.U

  // The old beat uses the pre-edge count. A simultaneous new AR wins the update.
  when(u.ar.fire) {
    remaining := Axi4.beats(u.ar.bits)(4, 0)
  }.elsewhen(u.r.fire) {
    remaining := remaining - 1.U
  }
  when(u.r.valid) {
    assert(remaining.orR, "read beat without original request")
    assert(u.r.bits.last === (d.r.bits.last && c.active.bits.isFinal),
      "original and fragment boundaries disagree")
  }

  // Drain intermediate responses locally. Hold the final B at the target
  // until the DMA accepts it, including any error on this very response.
  private val writing = c.active.valid && c.active.bits.write
  private val finalB = writing && c.active.bits.isFinal
  private val failed = RegInit(false.B)
  u.b.valid := finalB && d.b.valid
  u.b.bits := d.b.bits
  u.b.bits.resp := Mux(failed, Axi4.SlvErr.U, d.b.bits.resp)
  d.b.ready := writing && (!finalB || u.b.ready)
  when(d.b.fire) {
    failed := !finalB && (failed || (d.b.bits.resp === Axi4.SlvErr.U))
  }
  c.retire := (d.r.fire && d.r.bits.last) || d.b.fire

  // A promised AW supplies the fragment size even before AWREADY.
  // Once AW fires, use its saved metadata. On a B handoff the new
  // fragment starts at beat zero, even if its first W fires immediately.
  private val sent = RegInit(0.U(5.W))
  private val oldWrite = writing && !d.b.fire
  private val prior = Mux(d.b.fire, 0.U, sent)
  private val size = Mux(oldWrite, c.active.bits.beats, c.issue.bits.info.beats)
  private val canSend = (oldWrite || d.aw.valid) && (prior < size)
  d.w.valid := canSend && u.w.valid
  u.w.ready := canSend && d.w.ready
  d.w.bits := u.w.bits
  d.w.bits.last := (prior +& 1.U) === size
  when(d.w.fire) {
    sent := prior + 1.U
  }.elsewhen(d.b.fire) {
    sent := 0.U
  }
  when(d.b.valid) {
    assert(writing && sent === c.active.bits.beats, "early fragment response")
  }
  assert(c.done === ((u.r.fire && u.r.bits.last) || u.b.fire), "completion mismatch")

  // Separate monitors check original WLAST and regenerated fragment WLAST.
  Axi4Checker(u, dma = true)
  Axi4Checker(d, dma = true)
}
