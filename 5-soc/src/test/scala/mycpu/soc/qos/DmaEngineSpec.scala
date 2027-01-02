// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

class DmaEngineSpec extends AnyFlatSpec with ChiselSim {
  private val base = 0x80000000L
  private val dst = base + 0x2000
  private def engine = new DmaEngine(base, 0x40000)

  private class Driver(c: DmaEngine) {
    val a = c.io.axi
    val cmd = c.io.cmd
    cmd.valid.poke(false.B)
    a.ar.ready.poke(false.B)
    a.r.valid.poke(false.B)
    a.r.bits.id.poke(0.U)
    a.aw.ready.poke(false.B)
    a.w.ready.poke(false.B)
    a.b.valid.poke(false.B)
    a.b.bits.id.poke(0.U)

    def quiet(): Unit = {
      a.ar.valid.expect(false.B)
      a.aw.valid.expect(false.B)
      a.w.valid.expect(false.B)
    }
    def tick(): Unit = {
      c.io.busy.expect(true.B)
      cmd.ready.expect(false.B)
      c.io.done.expect(false.B)
      c.io.error.expect(false.B)
      c.clock.step()
    }
    private var zero = false
    def start(n: Int, gap: Int = 0, s: Long = base, d: Long = dst, rows: Int = 1): Unit = {
      zero = gap == 0
      cmd.ready.expect(true.B)
      cmd.bits.src.poke(s.U)
      cmd.bits.dst.poke(d.U)
      cmd.bits.cols.poke(n.U)
      cmd.bits.rows.poke(rows.U)
      cmd.bits.srcStride.poke(128.U)
      cmd.bits.dstStride.poke(256.U)
      cmd.bits.gap.poke(gap.U)
      cmd.valid.poke(true.B)
      c.clock.step()
      cmd.valid.poke(false.B)
      cmd.bits.gap.poke(99.U)
      cmd.bits.dst.poke(0.U)
      var count = 0
      while (c.io.busy.peek().litToBoolean && !a.ar.valid.peek().litToBoolean && count < 16) {
        quiet()
        tick()
        count += 1
      }
    }
    def addr(x: Axi4Addr, p: Long, n: Int): Unit = {
      x.addr.expect(p.U)
      x.len.expect((n-1).U)
      x.size.expect(2.U)
      x.burst.expect(1.U)
      x.cache.expect(2.U)
      x.id.expect(0.U)
    }
    def data(p: Long): Long = 0xab000000L + (p-base)/4
    def read(s: Long, n: Int, stall: Int = 0, err: Int = -1): Unit = {
      for (i <- 0 to stall) {
        a.ar.ready.poke((i == stall).B)
        a.ar.valid.expect(true.B)
        addr(a.ar.bits,s,n)
        a.aw.valid.expect(false.B)
        a.w.valid.expect(false.B)
        tick()
      }
      a.ar.ready.poke(false.B)
      for (i <- 0 until n) {
        if (stall > 0 && i == 1) { quiet(); tick() }
        a.r.valid.poke(true.B)
        a.r.bits.data.poke(data(s+4*i).U)
        a.r.bits.last.poke((i == n-1).B)
        a.r.bits.resp.poke((if (i == err) 2 else 0).U)
        a.r.ready.expect(true.B)
        if (zero && i == n-1 && err < 0) {
          a.aw.valid.expect(true.B)
          a.w.valid.expect(true.B)
          a.w.bits.data.expect(data(s).U)
          a.w.bits.last.expect((n == 1).B)
        } else quiet()
        tick()
        a.r.valid.poke(false.B)
      }
    }
    def write(s: Long, d: Long, n: Int, awAt: Int = 0, stalls: Set[Int] = Set.empty,
              delay: Int = 0, error: Boolean = false, next: Boolean = false): Unit = {
      var beat = 0
      var cycle = 0
      while (cycle <= awAt || beat < n) {
        a.ar.valid.expect(false.B)
        a.b.ready.expect(false.B)
        a.aw.ready.poke((cycle >= awAt).B)
        a.aw.valid.expect((cycle <= awAt).B)
        if (cycle <= awAt) addr(a.aw.bits,d,n)
        a.w.ready.poke((!stalls(cycle)).B)
        a.w.valid.expect((beat < n).B)
        if (beat < n) {
          a.w.bits.data.expect(data(s+4*beat).U)
          a.w.bits.strb.expect(15.U)
          a.w.bits.last.expect((beat == n-1).B)
          if (!stalls(cycle)) beat += 1
        }
        tick()
        cycle += 1
      }
      a.aw.ready.poke(false.B)
      a.w.ready.poke(false.B)
      for (i <- 0 to delay) {
        a.b.valid.poke((i == delay).B)
        a.b.bits.resp.poke((if (error) 2 else 0).U)
        a.b.ready.expect(true.B)
        a.ar.valid.expect((next && i == delay && zero && !error).B)
        a.aw.valid.expect(false.B)
        a.w.valid.expect(false.B)
        tick()
      }
      a.b.valid.poke(false.B)
    }
    def gap(n: Int): Unit = {
      for (_ <- 0 until n) { quiet(); tick() }
      a.ar.valid.expect(true.B)
    }
    def finish(error: Boolean = false): Unit = {
      quiet()
      c.io.busy.expect(false.B)
      cmd.ready.expect(true.B)
      c.io.done.expect((!error).B)
      c.io.error.expect(error.B)
      c.clock.step()
      c.io.done.expect(false.B)
      c.io.error.expect(false.B)
    }
  }

  "DmaEngine" should "copy four words and wait for the final response" in {
    simulate(engine) { c =>
      val t = new Driver(c)
      t.start(4)
      t.read(base,4)
      t.write(base,dst,4,delay=3)
      t.finish()
    }
  }
  it should "handle stalls and independent AW and W handshakes" in {
    simulate(engine) { c =>
      val t = new Driver(c)
      t.start(4)
      t.read(base,4,stall=2)
      t.write(base,dst,4,awAt=3,stalls=Set(1,2,5,6),delay=2)
      t.finish()
      t.start(1)
      t.read(base,1)
      t.write(base,dst,1,awAt=3)
      t.finish()
      t.start(4)
      t.read(base,4)
      t.write(base,dst,4,stalls=Set(0,1))
      t.finish()
    }
  }
  it should "respect gaps and both page boundaries across strided rows" in {
    simulate(engine) { c =>
      val t = new Driver(c)
      val s = base + 0xff0
      val d = dst + 0xff8
      t.start(20,3,s,d,2)
      for ((offset,n) <- Seq((0,2),(8,2),(16,16))) {
        t.read(s+offset,n)
        t.write(s+offset,d+offset,n)
        t.gap(3)
      }
      t.read(s+128,16)
      t.write(s+128,d+256,16)
      t.gap(3)
      t.read(s+192,4)
      t.write(s+192,d+320,4)
      t.finish()
    }
  }
  it should "drain failures reject overlap and restart with zero gap" in {
    simulate(engine) { c =>
      val t = new Driver(c)
      t.start(4,d=base)
      t.finish(error=true)
      t.start(17)
      t.read(base,16,err=1)
      t.finish(error=true)
      t.start(17)
      t.read(base,16)
      t.write(base,dst,16,error=true)
      t.finish(error=true)
      t.start(17)
      t.read(base,16)
      t.write(base,dst,16,next=true)
      t.gap(0)
      t.read(base+64,1)
      t.write(base+64,dst+64,1)
      t.finish()
    }
  }
}
