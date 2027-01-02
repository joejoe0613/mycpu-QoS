// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

/** Test-only shared port. The CPU input is a synthetic AXI master.
  * The loader is only used before traffic. All checks read via the CPU port.
  */
class DmaIntegrationHarness(policy: String, h: Int, w: Int) extends Module {
  val io = IO(new Bundle {
    val cpu = Flipped(new Axi4IO)
    val init = Input(Bool())
    val addr = Input(UInt(32.W))
    val data = Input(UInt(32.W))
    val desc = Input(new DmaDescriptor)
    val start = Input(Bool())
    val stop = Input(Bool())
    val repeatCopy = Input(Bool())
    val clear = Input(Bool())
    val inWindow = Input(Bool())
    val busy = Output(Bool())
    val done = Output(Bool())
    val err = Output(Bool())
    val irq = Output(Bool())
    val cpuStart = Output(Bool())
    val dmaStart = Output(Bool())
    val forced = Output(Bool())
    val cpuRun = Output(UInt(4.W))
    val arValid = Output(Bool())
    val arFire = Output(Bool())
    val arAddr = Output(UInt(32.W))
    val arLen = Output(UInt(8.W))
    val awValid = Output(Bool())
    val awFire = Output(Bool())
    val awAddr = Output(UInt(32.W))
    val awLen = Output(UInt(8.W))
    val rFire = Output(Bool())
    val wFire = Output(Bool())
    val wStall = Output(Bool())
    val bFire = Output(Bool())
  })
  private val c = Module(new DmaControl(0x80000000L, 16384)).io
  private val p = Module(new QosPort(policy)).io
  private val ram = Module(new QosRam(4096, true, h, w)).io
  p.cpu <> io.cpu
  p.dma <> c.axi
  ram.d <> p.mem
  ram.i := DontCare
  ram.i.ar.valid := false.B
  ram.i.aw.valid := false.B
  ram.i.w.valid := false.B
  ram.i.r.ready := true.B
  ram.i.b.ready := true.B
  ram.load.valid := io.init
  ram.load.bits.addr := io.addr
  ram.load.bits.data := io.data
  assert(!io.init || (!c.busy && !io.start && !p.cpuStart))
  p.inWindow := io.inWindow
  c.descriptor := io.desc
  c.start := io.start
  c.stop := io.stop
  c.repeatCopy := io.repeatCopy
  c.irqEnable := true.B
  c.clearDone := io.clear
  c.clearErr := io.clear
  io.busy := c.busy
  io.done := c.done
  io.err := c.err
  io.irq := c.irq
  io.cpuStart := p.cpuStart
  io.dmaStart := p.dmaStart
  io.forced := p.forced
  io.cpuRun := p.cpuRun
  io.arValid := c.axi.ar.valid
  io.arFire := c.axi.ar.fire
  io.arAddr := c.axi.ar.bits.addr
  io.arLen := c.axi.ar.bits.len
  io.awValid := c.axi.aw.valid
  io.awFire := c.axi.aw.fire
  io.awAddr := c.axi.aw.bits.addr
  io.awLen := c.axi.aw.bits.len
  io.rFire := c.axi.r.fire
  io.wFire := c.axi.w.fire
  io.wStall := c.axi.w.valid && !c.axi.w.ready
  io.bFire := c.axi.b.fire
}

class DmaIntegrationSpec extends AnyFlatSpec with ChiselSim {
  private val base = 0x80000000L
  private val s = base + 0xff0
  private val d = base + 0x2ff8
  private val probe = base + 0x80
  private def pattern(x: Long): Long = (0x5a123456L ^ ((x-base)*0x10203L)) & 0xffffffffL
  private def high(b: Bool): Boolean = b.peek().litToBoolean

  private class Driver(c: DmaIntegrationHarness) {
    val i = c.io
    val cpu = i.cpu
    i.init.poke(false.B)
    i.start.poke(false.B)
    i.stop.poke(false.B)
    i.repeatCopy.poke(false.B)
    i.clear.poke(false.B)
    i.inWindow.poke(false.B)
    for (ch <- Seq(cpu.ar,cpu.aw)) {
      ch.valid.poke(false.B)
      ch.bits.addr.poke(probe.U)
      ch.bits.id.poke(0.U)
      ch.bits.size.poke(2.U)
      ch.bits.burst.poke(1.U)
      ch.bits.cache.poke(0.U)
      ch.bits.len.poke(0.U)
    }
    cpu.w.valid.poke(false.B)
    cpu.w.bits.data.poke(0.U)
    cpu.w.bits.strb.poke(15.U)
    cpu.w.bits.last.poke(true.B)
    cpu.r.ready.poke(true.B)
    cpu.b.ready.poke(true.B)

    def step(): Unit = c.clock.step()
    def until(ok: => Boolean): Unit = {
      var n = 0
      while (!ok && n < 512) { step(); n += 1 }
      assert(ok, "timeout on shared RAM")
    }
    def seed(xs: Seq[Long]): Unit = {
      i.busy.expect(false.B)
      i.init.poke(true.B)
      for (x <- xs) {
        i.addr.poke(x.U)
        i.data.poke(pattern(x).U)
        step()
      }
      i.init.poke(false.B)
    }
    def check(x: Long, expected: Long): Unit = withClue(f"RAM at 0x$x%x ") {
      cpu.ar.bits.addr.poke(x.U)
      cpu.ar.valid.poke(true.B)
      until(high(cpu.ar.ready))
      step()
      cpu.ar.valid.poke(false.B)
      until(high(cpu.r.valid))
      cpu.r.bits.last.expect(true.B)
      cpu.r.bits.resp.expect(0.U)
      cpu.r.bits.data.expect(expected.U)
      step()
    }
    def launch(src: Long, dst: Long, cols: Int, rows: Int = 1, gap: Int = 0): Unit = {
      i.busy.expect(false.B)
      i.desc.src.poke(src.U)
      i.desc.dst.poke(dst.U)
      i.desc.rows.poke(rows.U)
      i.desc.cols.poke(cols.U)
      i.desc.srcStride.poke(96.U)
      i.desc.dstStride.poke(112.U)
      i.desc.gap.poke(gap.U)
      i.start.poke(true.B)
      step()
      i.start.poke(false.B)
      i.busy.expect(true.B)
    }
    def clear(): Unit = {
      i.clear.poke(true.B)
      step()
      i.clear.poke(false.B)
      i.done.expect(false.B)
      i.err.expect(false.B)
      i.irq.expect(false.B)
    }
    def finished(): Unit = {
      i.busy.expect(false.B)
      i.err.expect(false.B)
      i.done.expect(true.B)
      i.irq.expect(true.B)
      clear()
    }
    def copy(src: Long, dst: Long, cols: Int, rows: Int, sizes: Seq[Int], gap: Int = 2): Unit = {
      // The oracle maps individual words, independent of the burst planner.
      val mapping = (for (r <- 0 until rows; k <- 0 until cols)
        yield (dst+112*r+4*k) -> (src+96*r+4*k)).toMap
      val xs = (src-4L to src+96L*(rows-1)+cols*4L by 4L) ++
        (dst-4L to dst+112L*(rows-1)+cols*4L by 4L)
      seed(xs)
      launch(src,dst,cols,rows,gap=gap)
      var reads = Vector.empty[(Long,Int)]
      var writes = Vector.empty[(Long,Int)]
      var rCount, wCount, bCount, ticks = 0
      while (high(i.busy) && ticks < 512) {
        i.err.expect(false.B)
        i.done.expect(false.B)
        if (high(i.arFire)) reads :+= (i.arAddr.peek().litValue.toLong, i.arLen.peek().litValue.toInt+1)
        if (high(i.awFire)) writes :+= (i.awAddr.peek().litValue.toLong, i.awLen.peek().litValue.toInt+1)
        if (gap == 0) {
          if (high(i.rFire) && rCount+1 == sizes.take(bCount+1).sum) {
            i.awFire.expect(true.B)
            i.wFire.expect(true.B)
          }
          if (high(i.bFire)) i.arFire.expect((bCount+1 < sizes.size).B)
        }
        if (high(i.rFire)) rCount += 1
        if (high(i.wFire)) wCount += 1
        if (high(i.bFire)) bCount += 1
        step()
        ticks += 1
      }
      finished()
      assert(reads.map(_._2) == sizes && writes.map(_._2) == sizes)
      def expand(b: Vector[(Long,Int)]) = b.flatMap { case (a,n) => (0 until n).map(k => a+4*k) }
      assert(expand(writes) == mapping.keys.toVector.sorted)
      assert(expand(reads) == expand(writes).map(mapping))
      assert(rCount == mapping.size && wCount == mapping.size && bCount == sizes.size)
      xs.foreach(x => check(x,pattern(mapping.getOrElse(x,x))))
    }
  }

  "DmaIntegration" should "copy rows across both pages and preserve guard words" in {
    simulate(new DmaIntegrationHarness("v0",0,0)) { c =>
      val t = new Driver(c)
      t.copy(s,d,20,2,Seq(2,2,16,16,4))
      t.copy(base+256,base+512,1,1,Seq(1))
      t.copy(base+256,base+512,17,1,Seq(16,1))
    }
  }

  it should "handoff on both response edges with zero gap" in {
    simulate(new DmaIntegrationHarness("v0",0,0)) { c =>
      val t = new Driver(c)
      t.copy(base+256,base+512,33,1,Seq(16,16,1),gap=0)
    }
  }

  it should "reject overlap and drain a stopped repeat with RAM stalls" in {
    simulate(new DmaIntegrationHarness("v1",2,1)) { c =>
      val t = new Driver(c)
      import t._
      val src = base + 256
      val dst = base + 512
      val xs = Seq(src,dst).flatMap(x => (-1 to 17).map(k => x+4*k))
      seed(xs)
      launch(src,src+4,4)
      for (_ <- 0 until 6) {
        i.arValid.expect(false.B)
        i.awValid.expect(false.B)
        i.dmaStart.expect(false.B)
        step()
      }
      i.err.expect(true.B)
      i.busy.expect(false.B)
      i.done.expect(false.B)
      clear()
      xs.foreach(x => check(x,pattern(x)))
      i.repeatCopy.poke(true.B)
      launch(src,dst,17,gap=1)
      until(high(i.done))
      i.busy.expect(true.B)
      i.irq.expect(true.B)
      clear()
      until(high(i.wStall))
      i.stop.poke(true.B)
      step()
      i.stop.poke(false.B)
      var writes, replies = 0
      for (_ <- 0 until 80) {
        i.arValid.expect(false.B)
        i.awValid.expect(false.B)
        if (high(i.wFire)) writes += 1
        if (high(i.bFire)) replies += 1
        step()
      }
      assert(writes == 15 && replies == 1)
      i.busy.expect(false.B)
      i.err.expect(false.B)
      i.done.expect(false.B)
      i.irq.expect(false.B)
      xs.foreach { x =>
        val from = if (x >= dst && x < dst+68) src+(x-dst) else x
        check(x,pattern(from))
      }
    }
  }

  for (policy <- Seq("v0","v1")) {
    it should s"share RAM under continuous CPU reads in $policy" in {
      simulate(new DmaIntegrationHarness(policy,0,0)) { c =>
        val t = new Driver(c)
        import t._
        val src = base + 256
        val dst = base + 512
        val xs = Seq(probe) ++ Seq(src,dst).flatMap(x => (-1 to 4).map(k => x+4*k))
        seed(xs)
        launch(src,dst,4)
        // Keep ARVALID high, including across a DMA grant. Drain the last
        // offered CPU read before switching to the readback phase.
        cpu.ar.valid.poke(true.B)
        var issued, returned, grants, forced, ties, cycles = 0
        var window = if (policy == "v1") 3 else 0
        var running = true
        while (running && cycles < 150) {
          i.inWindow.poke((window > 0).B)
          val competing = high(i.arValid) || high(i.awValid)
          val accepted = high(i.cpuStart)
          if (high(cpu.r.valid)) {
            cpu.r.bits.data.expect(pattern(probe).U)
            cpu.r.bits.resp.expect(0.U)
            cpu.r.bits.last.expect(true.B)
            returned += 1
          }
          if (accepted) {
            issued += 1
            if (competing && window > 0) window -= 1
            else if (competing) ties += 1
          }
          if (high(i.dmaStart)) {
            assert(window == 0)
            if (policy == "v1") {
              assert(ties == 8)
              i.cpuRun.expect(8.U)
              i.forced.expect(true.B)
            } else {
              // First AR follows a CPU grant. AW now competes on RLAST,
              // when round robin gives the CPU the first turn.
              assert(ties == (if (grants == 0) 0 else 1))
              i.forced.expect(false.B)
            }
            ties = 0
            grants += 1
          }
          if (high(i.forced)) forced += 1
          val withdraw = accepted && high(i.done)
          running = high(cpu.ar.valid) || returned < issued
          step()
          if (withdraw) cpu.ar.valid.poke(false.B)
          cycles += 1
        }
        assert(!running && issued == returned && returned > 0 && grants == 2)
        assert(forced == (if (policy == "v1") 2 else 0))
        finished()
        xs.foreach { x =>
          val from = if (x >= dst && x < dst+16) src+(x-dst) else x
          check(x,pattern(from))
        }
      }
    }
  }
}
