// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.Axi4LiteIO
import org.scalatest.flatspec.AnyFlatSpec
import java.nio.file.{Files,Paths}

/** Synthetic Lite master and CPU readback port. mtime can be held between ticks. */
class QosRegsHarness extends Module {
  val io = IO(new Bundle {
    val bus = Flipped(new Axi4LiteIO)
    val mtime = Input(UInt(64.W))
    val load = Input(Bool())
    val addr = Input(UInt(32.W))
    val data = Input(UInt(32.W))
    val read = Input(Bool())
    val accepted = Output(Bool())
    val returned = Output(Bool())
    val value = Output(UInt(32.W))
    val busy = Output(Bool())
    val done = Output(Bool())
    val err = Output(Bool())
    val irq = Output(Bool())
    val arFire = Output(Bool())
    val awFire = Output(Bool())
    val bFire = Output(Bool())
    val active = Output(new PortSettings)
    val pending = Output(Bool())
    val cfgErr = Output(Bool())
    val inWindow = Output(Bool())
    val limit = Output(UInt(4.W))
  })
  private val r = Module(new QosRegs(0x80000000L,16384,2,1)).io
  private val p = Module(new QosPort("v1")).io
  private val ram = Module(new QosRam(4096,true,2,1)).io
  r.bus <> io.bus
  r.mtime := io.mtime
  p.inWindow := r.inWindow
  p.dma <> r.dma
  ram.d <> p.mem
  ram.i := DontCare
  ram.i.ar.valid := false.B
  ram.i.aw.valid := false.B
  ram.i.w.valid := false.B
  ram.i.r.ready := true.B
  ram.i.b.ready := true.B
  ram.load.valid := io.load
  ram.load.bits.addr := io.addr
  ram.load.bits.data := io.data
  p.cpu := DontCare
  p.cpu.aw.valid := false.B
  p.cpu.w.valid := false.B
  p.cpu.b.ready := true.B
  p.cpu.r.ready := true.B
  p.cpu.ar.valid := io.read
  p.cpu.ar.bits := 0.U.asTypeOf(new Axi4Addr)
  p.cpu.ar.bits.addr := io.addr
  p.cpu.ar.bits.size := 2.U
  p.cpu.ar.bits.burst := 1.U
  io.accepted := p.cpu.ar.fire
  io.returned := p.cpu.r.fire
  io.value := p.cpu.r.bits.data
  when(p.cpu.r.fire) { assert(p.cpu.r.bits.resp === 0.U && p.cpu.r.bits.last) }
  io.arFire := r.dma.ar.fire
  io.awFire := r.dma.aw.fire
  io.bFire := r.dma.b.fire
  io.busy := r.busy
  io.done := r.done
  io.err := r.err
  io.irq := r.irq
  io.active := r.active
  io.pending := r.pending
  io.cfgErr := r.configError
  io.inWindow := r.inWindow
  io.limit := r.lenLimit
}

class QosRegsSpec extends AnyFlatSpec with ChiselSim {
  private val base = 0x10002000L
  private val src = 0x80000100L
  private val dst = 0x80000200L
  private class Driver(c: QosRegsHarness) {
    val i = c.io
    val a = i.bus
    i.mtime.poke(0.U)
    i.load.poke(false.B)
    i.read.poke(false.B)
    i.addr.poke(0.U)
    i.data.poke(0.U)
    a.aw.valid.poke(false.B)
    a.w.valid.poke(false.B)
    a.b.ready.poke(false.B)
    a.ar.valid.poke(false.B)
    a.r.ready.poke(false.B)
    def step(): Unit = c.clock.step()
    def waitFor(flag: Bool, level: Boolean = true): Unit = {
      var n = 0
      while (flag.peek().litToBoolean != level && n < 200) { step(); n += 1 }
      flag.expect(level.B)
    }
    // order < 0 sends W first, order > 0 sends AW first.
    def wr(off: Int, data: Long, mask: Int = 15, order: Int = 0,
           stall: Int = 0, resp: Int = 0): Unit = {
      a.aw.bits.addr.poke((base+off).U)
      a.w.bits.data.poke(data.U)
      a.w.bits.strb.poke(mask.U)
      a.aw.valid.poke((order >= 0).B)
      a.w.valid.poke((order <= 0).B)
      a.aw.ready.expect(true.B)
      a.w.ready.expect(true.B)
      if (order != 0) {
        step()
        a.b.valid.expect(false.B)
        a.aw.valid.poke((order < 0).B)
        a.w.valid.poke((order > 0).B)
        if (order > 0) a.aw.bits.addr.poke(0.U) else a.w.bits.data.poke(0.U)
      }
      step()
      a.aw.valid.poke(false.B)
      a.w.valid.poke(false.B)
      for (k <- 0 to stall) {
        a.b.valid.expect(true.B)
        a.b.bits.resp.expect(resp.U)
        a.b.ready.poke((k == stall).B)
        step()
      }
      a.b.ready.poke(false.B)
      a.b.valid.expect(false.B)
    }
    def beginRead(off: Int): Unit = {
      a.ar.bits.addr.poke((base+off).U)
      a.ar.valid.poke(true.B)
      a.ar.ready.expect(true.B)
      step()
      a.ar.valid.poke(false.B)
    }
    def answer(value: Long, resp: Int = 0): Unit = {
      a.r.valid.expect(true.B)
      a.r.bits.data.expect(value.U)
      a.r.bits.resp.expect(resp.U)
      a.r.ready.poke(true.B)
      step()
      a.r.ready.poke(false.B)
    }
    def rd(off: Int, value: Long, resp: Int = 0): Unit = {
      beginRead(off)
      answer(value,resp)
    }
    def program(): Unit = {
      wr(8,src)
      wr(12,dst)
      wr(16,1)
      wr(20,4)
    }
    def tick(time: Long): Unit = { i.mtime.poke(time.U); step() }
  }

  "QosRegs" should "match the runtime C header" in {
    val root = Paths.get(sys.props.getOrElse("mycpu.root","."))
    val header = Files.readString(root.resolve("software/runtime/include/qos.h"))
    val defs = """#define QOS_([A-Z_]+) 0x([0-9a-fA-F]+)u""".r.findAllMatchIn(header)
      .map(m => m.group(1) -> java.lang.Long.parseLong(m.group(2),16)).toMap
    assert(defs("BASE") == base && QosMap.Base == base)
    for ((key,off) <- QosMap.names.zip(QosMap.offsets)) assert(defs("REG_"+key) == off)
    for ((key,mask) <- QosMap.bits) assert(defs(key) == mask)
  }

  it should "decode addresses byte lanes and independent AXI channels" in {
    simulate(new QosRegsHarness) { c =>
      val t = new Driver(c)
      import t._
      for (off <- QosMap.offsets) {
        val reset = Map(0x108 -> 4096,0x110 -> 2048,0x114 -> 6,0x124 -> 15)
        rd(off,reset.getOrElse(off,0).toLong)
      }
      wr(8,0x12345678L,order=1,stall=3)
      beginRead(8)
      wr(8,0xaabbccddL,mask=5,order= -1)
      answer(0x12345678L)
      rd(8,0x12bb56ddL)
      wr(8,0,mask=0)
      for (bad <- Seq(9,0x24,0x1008)) {
        wr(bad,0,resp=2)
        rd(bad,0,resp=2)
      }
      rd(8,0x12bb56ddL)
      wr(0,0xffffffffL,mask=14)
      rd(0,0)
      rd(4,0)
      wr(0x124,0xfffffff4L)
      i.limit.expect(4.U)
      rd(0x124,4)
    }
  }

  it should "copy through MMIO and clear the completion interrupt" in {
    simulate(new QosRegsHarness) { c =>
      val t = new Driver(c)
      import t._
      i.load.poke(true.B)
      for (k <- 0 until 4) {
        i.addr.poke((src+4*k).U)
        i.data.poke((0xabcd0000L+k).U)
        step()
      }
      i.load.poke(false.B)
      program()
      wr(0,9,order= -1,stall=2)
      rd(4,1)
      rd(0,8)
      waitFor(i.done)
      i.irq.expect(true.B)
      rd(4,2)
      wr(4,2,mask=2)
      i.irq.expect(true.B)
      wr(4,2,mask=1)
      i.irq.expect(false.B)
      rd(4,0)
      for (k <- 0 until 4) {
        i.addr.poke((dst+4*k).U)
        i.read.poke(true.B)
        waitFor(i.accepted)
        step()
        i.read.poke(false.B)
        waitFor(i.returned)
        i.value.expect((0xabcd0000L+k).U)
        step()
      }
    }
  }

  it should "report invalid and busy starts and stop repeat safely" in {
    simulate(new QosRegsHarness) { c =>
      val t = new Driver(c)
      import t._
      wr(0,1)
      waitFor(i.err)
      rd(4,4)
      wr(4,4)
      program()
      wr(0,5)
      wr(0,5)
      rd(4,5)
      wr(4,4)
      waitFor(i.done)
      i.busy.expect(true.B)
      wr(0,7)
      waitFor(i.busy,false)
      rd(4,2)
      wr(4,6)
      rd(4,0)
    }
  }

  it should "apply shadow settings at a strictly future period boundary" in {
    simulate(new QosRegsHarness) { c =>
      val t = new Driver(c)
      import t._
      wr(0x108,256)
      wr(0x110,4)
      wr(0x11c,64)
      wr(0x120,128)
      wr(0x100,15)
      rd(0x100,13)
      rd(0x104,4)
      wr(0x110,12)
      rd(0x110,12)
      i.inWindow.expect(false.B)
      tick(254)
      tick(255)
      i.mtime.poke(256.U)
      i.inWindow.expect(true.B)
      step()
      i.active.budgetR.expect(64.U)
      i.active.budgetW.expect(128.U)
      i.active.readEnable.expect(true.B)
      i.active.writeEnable.expect(true.B)
      rd(0x104,1)
      tick(259)
      i.inWindow.expect(true.B)
      tick(260)
      i.inWindow.expect(false.B)
      wr(0x100,3)
      wr(0x108,512)
      wr(0x10c,2)
      wr(0x100,3)
      tick(512)
      i.active.period.expect(512.U)
      i.inWindow.expect(false.B)
      tick(514)
      i.inWindow.expect(true.B)
      tick(526)
      i.inWindow.expect(false.B)
      wr(0x108,65536)
      wr(0x100,3)
      tick(65535)
      i.pending.expect(true.B)
      tick(65536)
      i.active.period.expect(65536.U)
      i.pending.expect(false.B)
    }
  }

  it should "cancel pending updates on invalid windows and widened guard sums" in {
    simulate(new QosRegsHarness) { c =>
      val t = new Driver(c)
      import t._
      wr(0x108,256)
      wr(0x110,252)
      wr(0x100,3)
      tick(256)
      rd(0x104,1)
      wr(0x100,3)
      i.pending.expect(true.B)
      for ((p,s,n,g) <- Seq((256,0,252,1L),(256,0,1,0xffffffffL),
          (128,0,1,0L),(300,0,1,0L),(65537,0,1,0L),(256,256,0,0L),(256,250,7,0L))) {
        wr(0x108,p)
        wr(0x10c,s)
        wr(0x110,n)
        wr(0x118,g)
        wr(0x100,3)
        rd(0x104,2)
        i.inWindow.expect(false.B)
        wr(0x104,2)
        rd(0x104,0)
      }
      tick(512)
      rd(0x104,0)
    }
  }
}
