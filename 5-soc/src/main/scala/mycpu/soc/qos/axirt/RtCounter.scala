// Copyright 2023 ETH Zurich and University of Bologna.
// Solderpad Hardware License, Version 0.51, see LICENSE for details.
// SPDX-License-Identifier: SHL-0.51
// Original author: Thomas Benz <tbenz@ethz.ch>
// Modified for MyCPU: Chisel translation of pulp-platform/axi_rt
// v0.0.0-alpha.10 src/axi_rt_unit_counter.sv (ax_rt_unit_counter).
// Uses a 7-bit byte charge and an explicit borrow register for the AXI subset.
package mycpu.soc.qos.axirt

import chisel3._

/** One direction. The period input is P-1. Admission belongs to the caller. */
class RtCounter(val periodWidth: Int = 16, val budgetWidth: Int = 32) extends Module {
  require(periodWidth > 0 && budgetWidth >= 7)
  val io = IO(new Bundle {
    val enable = Input(Bool())
    val periodAbort = Input(Bool())
    val axHappening = Input(Bool())
    val axBytes = Input(UInt(7.W))
    val budget = Input(UInt(budgetWidth.W))
    val period = Input(UInt(periodWidth.W))
    val budgetLeft = Output(UInt(budgetWidth.W))
    val periodLeft = Output(UInt(periodWidth.W))
    val spent = Output(Bool())
  })

  private val ticks = RegInit(0.U(periodWidth.W))
  private val left = RegInit(0.U(budgetWidth.W))
  private val borrowed = RegInit(false.B)
  private val expired = ticks === 0.U
  private val spent = borrowed || left === 0.U

  // Load has priority over enable. An abort alone does not refill credit.
  when(expired || io.periodAbort) {
    ticks := io.period
  }.elsewhen(io.enable) {
    ticks := ticks - 1.U
  }

  when(expired) {
    left := io.budget
    borrowed := false.B
  }.elsewhen(io.enable && io.axHappening && !spent) {
    // Preserve the raw wrapped value for comparison with delta_counter.
    left := left - io.axBytes
    borrowed := left < io.axBytes
  }

  io.budgetLeft := left
  io.periodLeft := ticks
  io.spent := spent
}
