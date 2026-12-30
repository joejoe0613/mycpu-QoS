// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.util._
import mycpu.soc.{Axi4Lite, Axi4LiteIO}

object QosMap {
  val Base = 0x10002000L
  val names = Seq("CTRL","STATUS","SRC","DST","ROWS","COLS","SRC_STRIDE","DST_STRIDE","GAP",
    "QOS_CTRL","QOS_STATUS","WIN_PERIOD","WIN_START","WIN_LEN","LAT_MAX","GUARD",
    "BUDGET_R","BUDGET_W","LEN_LIMIT")
  val offsets = (0 to 0x20 by 4) ++ (0x100 to 0x124 by 4)
  val bits = Seq("START" -> 1, "STOP" -> 2, "REPEAT" -> 4, "IRQ_ENABLE" -> 8,
    "BUSY" -> 1, "DONE" -> 2, "ERR" -> 4, "WIN_ENABLE" -> 1, "APPLY" -> 2,
    "READ_ENABLE" -> 4, "WRITE_ENABLE" -> 8, "ACTIVE" -> 1, "CFG_ERR" -> 2, "PENDING" -> 4)
}

class PortSettings extends Bundle {
  val enable = Bool()
  val readEnable = Bool()
  val writeEnable = Bool()
  val period = UInt(17.W)
  val start = UInt(16.W)
  val length = UInt(17.W)
  val latMax = UInt(32.W)
  val guard = UInt(32.W)
  val budgetR = UInt(32.W)
  val budgetW = UInt(32.W)
}

/** AXI4-Lite slave at the full physical address. The DMA master connects to
  * QosPort separately. Only inWindow affects V1 arbitration.
  */
class QosRegs(ramBase: BigInt, ramBytes: BigInt, h: Int = 0, w: Int = 0, calibration: Boolean = false) extends Module {
  require(h >= 0 && h <= 15 && w >= 0 && w <= 255)
  val io = IO(new Bundle {
    val bus = Flipped(new Axi4LiteIO)
    val dma = new Axi4IO
    val mtime = Input(UInt(64.W))
    val irq = Output(Bool())
    val inWindow = Output(Bool())
    val active = Output(new PortSettings)
    val lenLimit = Output(UInt(4.W))
    val pending = Output(Bool())
    val configError = Output(Bool())
    val busy = Output(Bool())
    val done = Output(Bool())
    val err = Output(Bool())
  })
  private val bus = io.bus
  private val ctrl = Module(new DmaControl(ramBase,ramBytes)).io
  io.dma <> ctrl.axi
  io.irq := ctrl.irq
  io.busy := ctrl.busy
  io.done := ctrl.done
  io.err := ctrl.err

  // One write in flight. Save whichever of AW/W is accepted first.
  private val haveA = RegInit(false.B)
  private val haveW = RegInit(false.B)
  private val bValid = RegInit(false.B)
  private val savedA = RegEnable(bus.aw.bits.addr,bus.aw.fire)
  private val savedW = RegEnable(bus.w.bits,bus.w.fire)
  bus.aw.ready := !haveA && !bValid
  bus.w.ready := !haveW && !bValid
  private val addr = Mux(haveA,savedA,bus.aw.bits.addr)
  private val payload = Mux(haveW,savedW,bus.w.bits)
  private val write = (haveA || bus.aw.fire) && (haveW || bus.w.fire)
  haveA := (haveA || bus.aw.fire) && !write
  haveW := (haveW || bus.w.fire) && !write
  bValid := write || (bValid && !bus.b.ready)
  bus.b.valid := bValid
  private def absolute(off: Int): UInt = (QosMap.Base + off).U(32.W)
  private def hit(off: Int): Bool = write && addr === absolute(off)
  private val mask = FillInterleaved(8,payload.strb)
  private val written = payload.data & mask
  private def field(off: Int, resetValue: Int = 0, allowed: Long = 0xffffffffL): UInt = {
    val reg = RegInit(resetValue.U(32.W))
    when(hit(off)) { reg := ((reg & ~mask) | written) & allowed.U(32.W) }
    reg
  }
  private val control = field(0,0,12)
  private val launch = hit(0) && written(0)
  ctrl.start := launch
  if (calibration) {
    // Simulation stimulus only. Schedule the actual engine START, never
    // gate AXI VALID or READY. Firmware holds the descriptor until STOP.
    val at = field(0x128)
    val armed = RegInit(false.B)
    val fire = armed && io.mtime(31,0) === at && !ctrl.stop
    when(launch) {
      assert(!armed && !ctrl.busy && at > io.mtime(31,0))
      armed := true.B
    }.elsewhen(fire || ctrl.stop) { armed := false.B }
    ctrl.start := fire
    val first = RegInit(false.B)
    when(fire) {
      first := true.B
      printf(p"PHASE start ${io.mtime}\n")
    }
    val d = io.dma
    when(d.ar.fire || d.aw.fire) {
      first := false.B
      when(first || io.mtime(11,0).andR) {
        val a = Mux(d.ar.fire, d.ar.bits, d.aw.bits)
        printf(p"PHASE addr ${io.mtime} ${d.ar.fire} ${a.addr} ${a.len}\n")
      }
    }
    when(hit(0x124) && payload.strb(0)) {
      printf(p"PHASE store ${io.mtime} ${written(3,0)}\n")
    }
  }
  ctrl.stop := hit(0) && written(1)
  ctrl.repeatCopy := control(2)
  ctrl.irqEnable := control(3)
  ctrl.clearDone := hit(4) && written(1)
  ctrl.clearErr := hit(4) && written(2)
  private val descriptor = Seq(ctrl.descriptor.src,ctrl.descriptor.dst,ctrl.descriptor.rows,
    ctrl.descriptor.cols,ctrl.descriptor.srcStride,ctrl.descriptor.dstStride,ctrl.descriptor.gap)
  private val descRegs = descriptor.zipWithIndex.map { case (pin,n) =>
    val r = field(8+4*n)
    pin := r
    r
  }

  private val flags = field(0x100,0,13)
  private val period = field(0x108,4096,0x1ffff)
  private val start = field(0x10c,0,0xffff)
  private val length = field(0x110,2048,0x1ffff)
  private val lat = field(0x114,6)
  private val guard = field(0x118)
  private val qr = field(0x11c)
  private val qw = field(0x120)
  private val limit = field(0x124,15,15)
  io.lenLimit := limit(3,0)

  // Apply captures the enable bits of this write, not the old shadow flags.
  private val request = hit(0x100) && written(1)
  private val candidate = Wire(new PortSettings)
  candidate.enable := written(0)
  candidate.readEnable := written(2)
  candidate.writeEnable := written(3)
  candidate.period := period(16,0)
  candidate.start := start(15,0)
  candidate.length := length(16,0)
  candidate.latMax := lat
  candidate.guard := guard
  candidate.budgetR := qr
  candidate.budgetW := qw
  private val validPeriod = period >= 256.U && period <= 65536.U && (period & (period-1.U)) === 0.U
  private val fits = (start +& length) <= period && start < period &&
    (length +& guard +& (h+1+w).U) <= period
  private val legal = validPeriod && fits
  private val cfgErr = RegInit(false.B)
  cfgErr := (request && !legal) || (cfgErr && !(hit(0x104) && written(1)))
  io.configError := cfgErr

  private val defaults = WireDefault(0.U.asTypeOf(new PortSettings))
  defaults.period := 4096.U
  defaults.length := 2048.U
  defaults.latMax := 6.U
  private val current = RegInit(defaults)
  private val queued = RegInit(defaults)
  private val pending = RegInit(false.B)
  private val tick = io.mtime(15,0)
  private def phase(p: UInt): UInt = tick & (p-1.U)(15,0)
  // If CLINT holds phase zero for several cycles, wait for a new tick.
  private val previous = RegNext(tick)
  private val boundary = pending && tick =/= previous && phase(queued.period) === 0.U
  private val activate = boundary && !request
  when(request) {
    pending := legal
    when(legal) { queued := candidate }
      .otherwise { current.enable := false.B }
  }.elsewhen(activate) {
    current := queued
    pending := false.B
  }
  // The port uses the new settings for the phase-zero arbitration itself.
  private val effective = Mux(activate,queued,current)
  io.active := effective
  io.pending := pending && !activate
  private val now = phase(effective.period)
  io.inWindow := effective.enable && now >= effective.start &&
    now < (effective.start +& effective.length)

  private val status = Cat(ctrl.err,ctrl.done,ctrl.busy)
  private val qosStatus = Cat(io.pending,cfgErr,effective.enable)
  private val table = QosMap.offsets.zip(Seq(control,status) ++ descRegs ++
    Seq(flags,qosStatus,period,start,length,lat,guard,qr,qw,limit))
  private def mapped(a: UInt): Bool = table.map(x => a === absolute(x._1)).reduce(_ || _)
  private def writable(a: UInt): Bool =
    if (calibration) mapped(a) || a === absolute(0x128) else mapped(a)
  bus.b.bits.resp := RegEnable(Axi4Lite.resp(!writable(addr)),write)

  // Snapshot both RDATA and RRESP at AR.fire, including live status fields.
  private val rValid = RegInit(false.B)
  bus.ar.ready := !rValid
  rValid := bus.ar.fire || (rValid && !bus.r.ready)
  bus.r.valid := rValid
  private val ra = bus.ar.bits.addr
  private val readData = MuxCase(0.U(32.W),table.map { case (o,v) => (ra === absolute(o)) -> v })
  bus.r.bits.data := RegEnable(readData,bus.ar.fire)
  bus.r.bits.resp := RegEnable(Axi4Lite.resp(!mapped(ra)),bus.ar.fire)
}
