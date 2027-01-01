// Copyright 2023 ETH Zurich and University of Bologna.
// Solderpad Hardware License, Version 0.51, see LICENSE for details.
// SPDX-License-Identifier: SHL-0.51
// Original authors: Wolfgang Roenninger, Andreas Kurth and Thomas Benz.
// Modified for MyCPU from pulp-platform/axi_rt v0.0.0-alpha.10,
// src/axi_gran_burst_splitter.sv. One serialized fragment, fixed burst
// limit and original-length RLAST reconstruction. Read path only in 4C-2.
package mycpu.soc.qos.axirt

import chisel3._
import mycpu.soc.qos.{Axi4, Axi4Checker, Axi4IO}

/** One original DMA transaction at a time. Keep writes disabled until 4C-3. */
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

  // The sequencer can hold one original AR before the port accepts it.
  c.request.valid := u.ar.valid
  c.request.bits.ax := u.ar.bits
  c.request.bits.write := false.B
  u.ar.ready := c.request.ready
  d.ar.valid := c.issue.valid
  d.ar.bits := c.issue.bits.ax
  c.issue.ready := d.ar.ready

  // RRESP belongs to its beat. An error neither ends nor suppresses the burst.
  private val reading = c.active.valid && !c.active.bits.write
  private val remaining = RegInit(0.U(5.W))
  u.r.valid := reading && d.r.valid
  d.r.ready := reading && u.r.ready
  u.r.bits := d.r.bits
  u.r.bits.last := remaining === 1.U
  c.retire := d.r.fire && d.r.bits.last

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
  assert(c.done === (u.r.fire && u.r.bits.last), "read completion mismatch")

  u.aw.ready := false.B
  u.w.ready := false.B
  u.b.valid := false.B
  u.b.bits := 0.U.asTypeOf(u.b.bits)
  d.aw.valid := false.B
  d.aw.bits := 0.U.asTypeOf(d.aw.bits)
  d.w.valid := false.B
  d.w.bits := 0.U.asTypeOf(d.w.bits)
  d.b.ready := false.B

  Axi4Checker(u, dma = true)
  Axi4Checker(d, dma = true)
}
