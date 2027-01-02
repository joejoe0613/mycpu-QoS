// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util._

/** One descriptor at a time. Completion and failure are one-cycle notifications.
  * The control wrapper owns sticky status and the software interface.
  */
class DmaEngine(ramBase: BigInt, ramBytes: BigInt) extends Module {
  val io = IO(new Bundle {
    val cmd = Flipped(Decoupled(new DmaDescriptor))
    val axi = new Axi4IO
    val busy = Output(Bool())
    val done = Output(Bool())
    val error = Output(Bool())
  })

  private val core = Module(new DmaEngineCore(ramBase, ramBytes))
  core.io.cmd <> io.cmd
  io.axi <> core.io.axi
  core.io.stop := false.B
  core.io.repeatCopy := false.B
  io.busy := core.io.busy
  io.done := RegNext(core.io.completed, false.B)
  io.error := RegNext(core.io.failed, false.B)
}

/** Events are sampled on the same clock edge as the final B or failure. */
private[qos] class DmaEngineCore(ramBase: BigInt, ramBytes: BigInt) extends Module {
  val io = IO(new Bundle {
    val cmd = Flipped(Decoupled(new DmaDescriptor))
    val axi = new Axi4IO
    val stop = Input(Bool())
    val repeatCopy = Input(Bool())
    val busy = Output(Bool())
    val completed = Output(Bool())
    val failed = Output(Bool())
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
  // Once ARVALID has been offered it may not be withdrawn, even on stop.
  private val heldAr = RegNext(a.ar.valid && !a.ar.ready, false.B)
  private val pendingStop = RegInit(false.B)
  private val stopping = pendingStop || io.stop
  private val cancel = io.stop && (phase === Phase.gap ||
    (phase === Phase.issue && !heldAr))
  private val release = a.b.fire && (stopping || (pair.last && !io.repeatCopy))
  when(!io.busy || cancel || release || fail) {
    pendingStop := false.B
  }.elsewhen(io.stop) {
    pendingStop := true.B
  }
  io.failed := fail || planner.io.rejected
  io.completed := complete
  // Speculatively rewind on final AR. Only the successful B can authorize
  // another copy. This keeps repeat live and avoids a validation bubble.
  planner.io.repeatCopy := true.B
  planner.io.clear := fail || cancel || release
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

  // The registered phase still owns the retiring response. Offer the
  // successor independently of its READY, including under arbitration stalls.
  a.r.ready := phase === Phase.read
  a.b.ready := phase === Phase.response
  private val badR = badRead || a.r.bits.resp =/= Axi4.Okay.U || a.r.bits.id.orR
  private val badB = a.b.bits.resp =/= Axi4.Okay.U || a.b.bits.id.orR
  private val earlyW = !gapCycles.orR && a.r.fire && a.r.bits.last && finalBeat && !badR
  private val earlyAr = !gapCycles.orR && a.b.fire && !badB && !release
  private val offerAr = phase === Phase.issue || earlyAr
  a.ar.valid := offerAr && plan.valid
  plan.ready := offerAr && a.ar.ready
  address(a.ar.bits, plan.bits.src, plan.bits.beats)
  a.aw.valid := earlyW || (phase === Phase.write && !awDone)
  address(a.aw.bits, pair.dst, pair.beats)
  a.w.valid := earlyW || (phase === Phase.write && !wDone)
  // A one-word burst has not reached words(0) yet on the RLAST edge.
  private val single = pair.beats === 1.U
  a.w.bits.data := Mux(earlyW, Mux(single, a.r.bits.data, words(0)), words(index))
  a.w.bits.strb := 15.U
  a.w.bits.last := Mux(earlyW, single, finalBeat)

  private def acceptRead(): Unit = {
    pair := plan.bits
    index := 0.U
    badRead := false.B
    phase := Phase.read
  }

  switch(phase) {
    is(Phase.idle) {
      when(io.cmd.fire) { phase := Phase.issue }
    }
    is(Phase.issue) {
      when(planner.io.rejected) {
        phase := Phase.idle
      }.elsewhen(a.ar.fire) {
        acceptRead()
      }
    }
    is(Phase.read) {
      // Drain the burst through RLAST even on an earlier RRESP failure.
      when(a.r.fire) {
        words(index) := a.r.bits.data
        when(a.r.bits.last) {
          when(badR || !finalBeat) {
            fail := true.B
          }.otherwise {
            index := Mux(a.w.fire && !single, 1.U, 0.U)
            awDone := a.aw.fire
            wDone := a.w.fire && single
            phase := Mux(a.aw.fire && a.w.fire && single, Phase.response, Phase.write)
          }
        }.otherwise {
          badRead := badR || finalBeat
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
        when(badB) {
          fail := true.B
        }.otherwise {
          complete := pair.last
          when(release) {
            phase := Phase.idle
          }.elsewhen(gapCycles.orR) {
            remaining := gapCycles
            phase := Phase.gap
          }.elsewhen(a.ar.fire) {
            acceptRead()
          }.otherwise {
            phase := Phase.issue
          }
        }
      }
    }
    is(Phase.gap) {
      remaining := remaining - 1.U
      when(remaining === 1.U) { phase := Phase.issue }
    }
  }
  when(fail || cancel) { phase := Phase.idle }
  Axi4Checker(a, dma = true)
}
