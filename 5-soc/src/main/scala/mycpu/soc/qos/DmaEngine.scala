// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util._

/** One descriptor at a time. Completion and failure are one-cycle notifications.
  * The control wrapper will own sticky status and the software interface.
  */
class DmaEngine(ramBase: BigInt, ramBytes: BigInt) extends Module {
  val io = IO(new Bundle {
    val cmd = Flipped(Decoupled(new DmaDescriptor))
    val axi = new Axi4IO
    val busy = Output(Bool())
    val done = Output(Bool())
    val error = Output(Bool())
  })

  private object Phase extends ChiselEnum {
    val idle, issue, read, write, response, gap = Value
  }
  private val phase = RegInit(Phase.idle)
  private val planner = Module(new DmaPlanner(ramBase, ramBytes))
  private val plan = planner.io.plan
  private val a = io.axi
  private val pair = Reg(new DmaBurstPlan)
  private val words = Reg(Vec(Axi4.MaxBeats, UInt(32.W)))
  private val index = RegInit(0.U(log2Ceil(Axi4.MaxBeats).W))
  private val finalBeat = (index +& 1.U) === pair.beats
  private val gapCycles = RegEnable(io.cmd.bits.gap, io.cmd.fire)
  private val remaining = Reg(UInt(32.W))
  private val badRead = RegInit(false.B)
  private val awDone = RegInit(false.B)
  private val wDone = RegInit(false.B)
  private val fail = WireDefault(false.B)
  private val complete = WireDefault(false.B)

  io.busy := phase =/= Phase.idle
  io.error := RegNext(fail || planner.io.rejected, false.B)
  io.done := RegNext(complete, false.B)
  planner.io.repeatCopy := false.B
  // Keep clear independent of AR.ready and of the planner's own rejection.
  planner.io.clear := fail
  planner.io.cmd.valid := io.cmd.valid && !io.busy
  planner.io.cmd.bits := io.cmd.bits
  io.cmd.ready := !io.busy && planner.io.cmd.ready

  private def address(x: Axi4Addr, addr: UInt, beats: UInt): Unit = {
    x.addr := addr
    x.len := beats - 1.U
    x.size := Axi4.Word.U
    x.burst := Axi4.Incr.U
    x.cache := 2.U
    x.id := 0.U
  }

  a.ar.valid := phase === Phase.issue && plan.valid
  plan.ready := phase === Phase.issue && a.ar.ready
  address(a.ar.bits, plan.bits.src, plan.bits.beats)
  a.r.ready := phase === Phase.read
  a.aw.valid := phase === Phase.write && !awDone
  address(a.aw.bits, pair.dst, pair.beats)
  a.w.valid := phase === Phase.write && !wDone
  a.w.bits.data := words(index)
  a.w.bits.strb := 15.U
  a.w.bits.last := finalBeat
  a.b.ready := phase === Phase.response

  switch(phase) {
    is(Phase.idle) {
      when(io.cmd.fire) { phase := Phase.issue }
    }
    is(Phase.issue) {
      when(planner.io.rejected) {
        phase := Phase.idle
      }.elsewhen(a.ar.fire) {
        pair := plan.bits
        index := 0.U
        badRead := false.B
        phase := Phase.read
      }
    }
    is(Phase.read) {
      // Drain the burst through RLAST even on an earlier RRESP failure.
      when(a.r.fire) {
        val bad = badRead || a.r.bits.resp =/= Axi4.Okay.U || a.r.bits.id.orR
        words(index) := a.r.bits.data
        when(a.r.bits.last) {
          when(bad || !finalBeat) {
            fail := true.B
          }.otherwise {
            index := 0.U
            awDone := false.B
            wDone := false.B
            phase := Phase.write
          }
        }.otherwise {
          badRead := bad || finalBeat
          when(!finalBeat) { index := index + 1.U }
        }
      }
    }
    is(Phase.write) {
      // AW and W may finish in either order. Never resend an accepted AW.
      when(a.aw.fire) { awDone := true.B }
      when(a.w.fire) {
        when(finalBeat) { wDone := true.B }
          .otherwise { index := index + 1.U }
      }
      when((awDone || a.aw.fire) && (wDone || (a.w.fire && finalBeat))) {
        phase := Phase.response
      }
    }
    is(Phase.response) {
      when(a.b.fire) {
        when(a.b.bits.resp =/= Axi4.Okay.U || a.b.bits.id.orR) {
          fail := true.B
        }.elsewhen(pair.last) {
          complete := true.B
          phase := Phase.idle
        }.elsewhen(gapCycles.orR) {
          remaining := gapCycles
          phase := Phase.gap
        }.otherwise {
          phase := Phase.issue
        }
      }
    }
    is(Phase.gap) {
      remaining := remaining - 1.U
      when(remaining === 1.U) { phase := Phase.issue }
    }
  }
  when(fail) { phase := Phase.idle }
  Axi4Checker(a, dma = true)
}
