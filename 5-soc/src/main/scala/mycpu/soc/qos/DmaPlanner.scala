// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util._

/** A copy rectangle. Addresses and strides are bytes. Only cols counts words. */
class DmaDescriptor extends Bundle {
  val src = UInt(32.W)
  val dst = UInt(32.W)
  val rows = UInt(32.W)
  val cols = UInt(32.W)
  val srcStride = UInt(32.W)
  val dstStride = UInt(32.W)
  val gap = UInt(32.W)
}

class DmaBurstPlan extends Bundle {
  val src = UInt(32.W)
  val dst = UInt(32.W)
  val beats = UInt(5.W)
  val last = Bool() // final read/write pair in this copy, not AXI LAST
}

/** Internal descriptor checker and address generator for DmaEngine.
  * Consume a plan on AR.fire and retain its fields in the engine through B.
  * A completed plan stream does not mean that the copy has completed.
  * The engine handles command errors, stop, GAP, sticky status and IRQ.
  */
class DmaPlanner(ramBase: BigInt, ramBytes: BigInt) extends Module {
  private val top = ramBase + ramBytes
  require(ramBase >= 0 && ramBytes > 0 && top <= (BigInt(1) << 32))
  require(ramBase % 4 == 0 && ramBytes % 4 == 0)
  val io = IO(new Bundle {
    val cmd = Flipped(Decoupled(new DmaDescriptor))
    val plan = Decoupled(new DmaBurstPlan)
    val rejected = Output(Bool())
    val repeatCopy = Input(Bool())
    val clear = Input(Bool()) // discard internal plans after a safe stop or bus error
  })

  private val idle = 0.U(2.W)
  private val check = 1.U(2.W)
  private val emit = 2.U(2.W)
  private val state = RegInit(idle)
  private val desc = RegEnable(io.cmd.bits, io.cmd.fire)
  private val srcRow = Reg(UInt(33.W))
  private val dstRow = Reg(UInt(33.W))
  private val srcLeft = Reg(UInt(32.W))
  private val dstLeft = Reg(UInt(32.W))
  private val col = Reg(UInt(32.W))

  io.cmd.ready := state === idle && !io.clear
  io.plan.valid := state === emit && !io.clear
  io.rejected := false.B

  // Merge two lists of half-open row intervals. Unsigned strides keep the
  // starts sorted. Discard the earlier disjoint interval, then check again.
  // Continuing after one list ends also checks the other list's RAM bounds.
  private val rowBytes = desc.cols << 2
  private val srcEnd = srcRow +& rowBytes
  private val dstEnd = dstRow +& rowBytes
  private val hasS = srcLeft.orR
  private val hasD = dstLeft.orR
  private val overlap = hasS && hasD && (srcRow < dstEnd) && (dstRow < srcEnd)
  private val badS = hasS && ((srcRow < ramBase.U) || (srcEnd > top.U))
  private val badD = hasD && ((dstRow < ramBase.U) || (dstEnd > top.U))
  private val misaligned = (desc.src | desc.dst | desc.srcStride | desc.dstStride)(1, 0).orR
  private val advanceS = hasS && (!hasD || (srcEnd <= dstRow))

  // Both sides transfer the same number of words. Keep 11 bits for a
  // page-aligned address, for which 1024 words remain in the page.
  private def pageWords(addr: UInt): UInt = 1024.U(11.W) - addr(11, 2)
  private def smaller(x: UInt, y: UInt): UInt = Mux(x < y, x, y)
  private val src = (srcRow + (col << 2))(31, 0)
  private val dst = (dstRow + (col << 2))(31, 0)
  private val left = desc.cols - col
  private val beats = smaller(smaller(Axi4.MaxBeats.U, left),
    smaller(pageWords(src), pageWords(dst)))(4, 0)
  private val endRow = beats === left
  io.plan.bits.src := src
  io.plan.bits.dst := dst
  io.plan.bits.beats := beats
  io.plan.bits.last := endRow && (srcLeft === 1.U)

  private def rewind(): Unit = {
    srcRow := desc.src
    dstRow := desc.dst
    srcLeft := desc.rows
    col := 0.U
  }

  when(io.clear) {
    state := idle
  }.elsewhen(io.cmd.fire) {
    val cmd = io.cmd.bits
    srcRow := cmd.src
    dstRow := cmd.dst
    // A zero stride repeats exactly the same interval during validation.
    srcLeft := Mux(cmd.srcStride === 0.U && cmd.rows.orR, 1.U, cmd.rows)
    dstLeft := Mux(cmd.dstStride === 0.U && cmd.rows.orR, 1.U, cmd.rows)
    state := check
  }.elsewhen(state === check) {
    when(!desc.rows.orR || !desc.cols.orR || misaligned || badS || badD || overlap) {
      io.rejected := true.B
      state := idle
    }.elsewhen(!hasS && !hasD) {
      rewind()
      state := emit
    }.elsewhen(advanceS) {
      srcLeft := srcLeft - 1.U
      srcRow := srcRow + desc.srcStride
    }.otherwise {
      dstLeft := dstLeft - 1.U
      dstRow := dstRow + desc.dstStride
    }
  }.elsewhen(io.plan.fire) {
    assert(beats.orR && (beats <= Axi4.MaxBeats.U))
    when(io.plan.bits.last) {
      when(io.repeatCopy) { rewind() }.otherwise { state := idle }
    }.elsewhen(endRow) {
      srcRow := srcRow + desc.srcStride
      dstRow := dstRow + desc.dstStride
      srcLeft := srcLeft - 1.U
      col := 0.U
    }.otherwise {
      col := col + beats
    }
  }
}
