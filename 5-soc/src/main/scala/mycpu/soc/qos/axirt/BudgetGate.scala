// SPDX-License-Identifier: MIT
package mycpu.soc.qos.axirt

import chisel3._
import mycpu.soc.qos.{Axi4IO, PortSettings}

/** Serialized DMA admission. cap=0 selects V2s, otherwise V2-b or V2q-b.
  * The settings input is the effective (active) configuration from QosRegs.
  */
class BudgetGate(cap: Int = 0, strict: Boolean = false) extends Module {
  require(Set(0, 1, 2, 4, 8, 16)(cap) && (!strict || cap != 0))
  val io = IO(new Bundle {
    val up = Flipped(new Axi4IO)
    val down = new Axi4IO
    val active = Input(new PortSettings)
    val mtime = Input(UInt(64.W))
    val lenLimit = Input(UInt(4.W))
    val leftR, leftW = Output(UInt(32.W))
    val ticksR, ticksW = Output(UInt(16.W))
    val spentR, spentW, debitR, debitW = Output(Bool())
    val acceptedR, acceptedW, blocked, done = Output(Bool())
    val bytes, need = Output(UInt(7.W))
  })

  private val f = Module(new FragSeq).io
  private val a = io.active
  f.up <> io.up
  io.down <> f.down
  io.done := f.done
  io.acceptedR := f.readCharge
  io.acceptedW := f.writeCharge
  io.bytes := f.chargeBytes
  io.need := f.candidateBeats << 2

  // Snapshot each original offer, including one stalled behind a response.
  private def snapshot(valid: Bool, ready: Bool): UInt = {
    val held = RegInit(false.B)
    val limit = Reg(UInt(4.W))
    when(valid && !held) { limit := io.lenLimit }
    held := valid && !ready
    Mux(held, limit, io.lenLimit)
  }
  if (cap == 0) {
    val aw = snapshot(io.up.aw.valid, io.up.aw.ready)
    val ar = snapshot(io.up.ar.valid, io.up.ar.ready)
    f.lenLimit := Mux(io.up.aw.valid, aw, ar)
  } else f.lenLimit := (cap-1).U

  private val reload = (a.period - 1.U(17.W))(15,0)
  private val tick = io.mtime(15,0)
  private val phase = tick & reload
  private val first = RegNext(false.B, true.B)
  private val prev = RegNext(tick)
  private val boundary = phase === 0.U && (first || tick =/= prev)

  private def direction(en: Bool, budget: UInt, fire: Bool, left: UInt,
                        ticks: UInt, spent: Bool, debit: Bool): Bool = {
    if (strict) {
      // A single pending offer owns the only slot until acceptance. Thus
      // no other request can consume its reservation, even with W first.
      val bank = RegInit(0.U(32.W))
      val wasEnabled = RegNext(en, false.B)
      val available = Mux(boundary || !wasEnabled, budget, bank)
      left := available
      ticks := reload - phase
      spent := available === 0.U
      debit := en && fire && available.orR
      when(en) {
        // A promised address cannot be withdrawn if a later apply cuts
        // the budget below its size. Drain it and prevent unsigned wrap.
        bank := Mux(fire, Mux(available >= f.chargeBytes,
          available - f.chargeBytes, 0.U), available)
      }
      !en || (available >= io.need && budget =/= 0.U)
    } else {
      // Start a disabled direction afresh on re-enable. The first enabled
      // edge loads the raw counter. On expiry the load wins over a debit.
      val c = withReset(reset.asBool || !en) { Module(new RtCounter) }.io
      c.enable := en
      c.periodAbort := false.B
      c.period := reload
      c.budget := budget
      c.axHappening := fire
      c.axBytes := f.chargeBytes
      left := c.budgetLeft
      ticks := c.periodLeft
      spent := c.spent
      debit := en && fire && !c.spent && c.periodLeft =/= 0.U
      !en || (!c.spent && budget =/= 0.U)
    }
  }
  private val allowR = direction(a.readEnable, a.budgetR, f.readCharge,
    io.leftR, io.ticksR, io.spentR, io.debitR)
  private val allowW = direction(a.writeEnable, a.budgetW, f.writeCharge,
    io.leftW, io.ticksW, io.spentW, io.debitW)
  f.admit := Mux(f.candidateWrite, allowW, allowR)
  io.blocked := f.candidateValid && !f.down.aw.valid && !f.down.ar.valid
}
