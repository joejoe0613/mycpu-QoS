// Copyright 2023 ETH Zurich and University of Bologna.
// Solderpad Hardware License, Version 0.51, see LICENSE for details.
// SPDX-License-Identifier: SHL-0.51
// Original authors: Wolfgang Roenninger, Andreas Kurth and Thomas Benz.
// Modified for MyCPU from pulp-platform/axi_rt v0.0.0-alpha.10,
// src/axi_gran_burst_splitter.sv. Serialized control, latched limit,
// stable offers and whole non-modifiable bursts for the MyCPU subset.
package mycpu.soc.qos.axirt

import chisel3._
import chisel3.util.{Decoupled, Valid}
import mycpu.soc.qos.{Axi4, Axi4Addr}

class BurstRequest extends Bundle {
  val write = Bool()
  val ax = new Axi4Addr
}

class FragmentInfo extends Bundle {
  val write = Bool()
  val beats = UInt(5.W)
  val isFinal = Bool()
}

class FragmentOffer extends Bundle {
  val ax = new Axi4Addr
  val info = new FragmentInfo
}

/** Shared V2 address sequencer. Only one fragment can own the port.
  * The data path retires a fragment on accepted downstream RLAST or B.
  */
class FragSeqCtrl extends Module {
  val io = IO(new Bundle {
    val request = Flipped(Decoupled(new BurstRequest))
    val lenLimit = Input(UInt(4.W))
    val admit = Input(Bool())
    val candidate = Valid(new FragmentInfo)
    val issue = Decoupled(new FragmentOffer)
    val active = Valid(new FragmentInfo)
    val retire = Input(Bool())
    val done = Output(Bool())
    val readCharge = Output(Bool())
    val writeCharge = Output(Bool())
    val chargeBytes = Output(UInt(7.W))
  })

  private object State extends ChiselEnum {
    val idle, pending, inflight = Value
  }
  private val state = RegInit(State.idle)
  private val saved = Reg(new BurstRequest)
  private val limit = Reg(UInt(5.W))
  private val left = RegInit(0.U(5.W)) // unissued beats, excluding active
  private val promised = RegInit(false.B)
  private val current = Reg(new FragmentInfo)

  io.active.valid := state === State.inflight
  io.active.bits := current
  io.done := io.active.valid && io.retire && current.isFinal
  io.request.ready := state === State.idle || io.done

  // Retiring an intermediate fragment opens a slot for its successor.
  // Retiring the final fragment opens a slot for a different original burst.
  private val fresh = io.request.fire
  private val slot = !io.active.valid || io.retire
  private val valid = slot && (fresh || left.orR)
  private val req = Mux(fresh, io.request.bits, saved)
  private val remaining = Mux(fresh, Axi4.beats(req.ax)(4, 0), left)
  private val cap = Mux(fresh, io.lenLimit +& 1.U, limit)
  private val split = req.ax.cache(1) && remaining > cap
  private val beats = Mux(split, cap, remaining)

  io.candidate.valid := valid
  io.candidate.bits.write := req.write
  io.candidate.bits.beats := Mux(valid, beats, 0.U)
  io.candidate.bits.isFinal := valid && !split

  // Admission can stall a new offer but must never retract an existing one.
  io.issue.valid := valid && (promised || io.admit)
  io.issue.bits.ax := req.ax
  io.issue.bits.ax.len := beats - 1.U
  io.issue.bits.info := io.candidate.bits
  io.readCharge := io.issue.fire && !req.write
  io.writeCharge := io.issue.fire && req.write
  io.chargeBytes := Mux(io.issue.fire, beats << 2, 0.U)

  when(fresh) {
    assert(Axi4.supported(req.ax) && req.ax.addr(1, 0) === 0.U, "unsupported DMA burst")
    limit := cap
  }
  when(slot) {
    promised := io.issue.valid && !io.issue.ready
    when(io.issue.fire) {
      state := State.inflight
      current := io.issue.bits.info
      saved := req
      saved.ax.addr := req.ax.addr + (beats << 2)
      left := remaining - beats
    }.elsewhen(valid) {
      state := State.pending
      saved := req
      left := remaining
    }.otherwise {
      state := State.idle
    }
  }

  assert(!io.retire || io.active.valid, "retire without an outstanding fragment")
  when(valid) {
    assert(beats >= 1.U && beats <= remaining && remaining <= Axi4.MaxBeats.U)
  }
  when(promised) { assert(io.issue.valid, "lost a stalled offer") }
}
