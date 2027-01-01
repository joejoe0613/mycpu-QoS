// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.FragSeq
import org.scalatest.flatspec.AnyFlatSpec

/** Test-only link. Unsupported SIZE is injected after the fragment checker
  * so that the real RAM produces SLVERR and suppresses the failing stores.
  */
class FragRamHarness(sync: Boolean, h: Int, waits: Int, faults: Boolean) extends Module {
  val io = IO(new Bundle {
    val up = Flipped(new Axi4IO)
    val limit = Input(UInt(4.W))
    val inject = Input(Bool())
    val awFire, arFire, wFire, bFire, rFire, wLast, rLast, done = Output(Bool())
    val addr = Output(UInt(32.W))
    val len = Output(UInt(8.W))
    val bytes = Output(UInt(7.W))
    val bResp, rResp = Output(UInt(2.W))
  })
  private val f = Module(new FragSeq).io
  private val ram = Module(new QosRam(2048, sync, h, waits, checkSubset = !faults)).io
  private val d = f.down
  ram.i.ar.valid := false.B
  ram.i.aw.valid := false.B
  ram.i.w.valid := false.B
  ram.i.ar.bits := 0.U.asTypeOf(ram.i.ar.bits)
  ram.i.aw.bits := 0.U.asTypeOf(ram.i.aw.bits)
  ram.i.w.bits := 0.U.asTypeOf(ram.i.w.bits)
  ram.i.r.ready := true.B
  ram.i.b.ready := true.B
  ram.load := 0.U.asTypeOf(chiselTypeOf(ram.load))
  f.up <> io.up
  f.lenLimit := io.limit
  f.admit := true.B
  ram.d <> d
  if (faults) {
    when(io.inject && d.aw.bits.addr === 0xff0.U) { ram.d.aw.bits.size := 1.U }
    when(io.inject && d.ar.bits.addr === 0xff0.U) { ram.d.ar.bits.size := 1.U }
  }
  io.awFire := d.aw.fire
  io.arFire := d.ar.fire
  io.addr := Mux(d.aw.valid, d.aw.bits.addr, d.ar.bits.addr)
  io.len := Mux(d.aw.valid, d.aw.bits.len, d.ar.bits.len)
  io.bytes := f.chargeBytes
  io.done := f.done
  io.wFire := d.w.fire
  io.wLast := d.w.fire && d.w.bits.last
  io.rFire := d.r.fire
  io.rLast := d.r.fire && d.r.bits.last
  io.bFire := d.b.fire
  io.bResp := d.b.bits.resp
  io.rResp := d.r.bits.resp
  assert(f.writeCharge === d.aw.fire && f.readCharge === d.ar.fire)
}

class FragRamSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(dut: FragRamHarness) {
    val i = dut.io
    val u = i.up
    private val memory = scala.collection.mutable.Map.empty[Int, Long]
    private var pending = false
    private var seq = 0
    var writes, reads, aw, ar, w, r, b, bytes, handoffs = 0
    var wStalls, rStalls, bStalls, badB, badR = 0
    def high(x: Bool): Boolean = x.peek().litToBoolean
    def tick(): Unit = dut.clock.step()
    u.b.ready.poke(true.B)
    u.r.ready.poke(true.B)
    u.w.valid.poke(false.B)
    u.ar.valid.poke(false.B)
    u.aw.valid.poke(false.B)

    // Leave the final response on the bus. The next call must accept its
    // address on that very edge. All tests offer W with the original AW.
    def txn(write: Boolean, base: Int, n: Int, cap: Int, cache: Int = 2,
            masked: Boolean = false, fault: Boolean = false, stall: Boolean = false): Unit = {
      require(!fault || (base == 0xff0 && n == 4 && cap == 2 && cache == 2))
      seq += 1
      val stride = if (cache == 0) n else cap
      val ch = if (write) u.aw else u.ar
      ch.bits.addr.poke(base.U)
      ch.bits.len.poke((n-1).U)
      ch.bits.id.poke(0.U)
      ch.bits.burst.poke(Axi4.Incr.U)
      ch.bits.size.poke(Axi4.Word.U)
      ch.bits.cache.poke(cache.U)
      ch.valid.poke(true.B)
      i.limit.poke((cap-1).U)
      i.inject.poke(fault.B)
      val values = Vector.tabulate(n)(j => (0xa5000000L ^ (seq * 0x10203L) ^ (j * 0x1010101L)) & 0xffffffffL)
      def strb(j: Int): Int = if (masked) (j*7)%16 else 15
      def drive(j: Int): Unit = {
        u.w.valid.poke(true.B)
        u.w.bits.data.poke(values(j).U)
        u.w.bits.strb.poke(strb(j).U)
        u.w.bits.last.poke((j == n-1).B)
      }
      if (write) drive(0)
      ch.ready.expect(true.B)
      i.done.expect(pending.B)
      if (pending) handoffs += 1
      var issued, count, replies, cycles, held = 0
      def issue(): Unit = {
        val size = math.min(n-issued, stride)
        assert(size > 0)
        i.awFire.expect(write.B)
        i.arFire.expect((!write).B)
        i.addr.expect((base+4*issued).U)
        i.len.expect((size-1).U)
        i.bytes.expect((4*size).U)
        issued += size
        bytes += 4*size
        if (write) aw += 1 else ar += 1
      }
      def store(): Unit = {
        val a = base+count*4
        i.wLast.expect(((count+1)%stride == 0 || count+1 == n).B)
        if (!(fault && count < stride)) {
          val mask = (0 until 4).filter(k => (strb(count) & (1<<k)) != 0)
            .map(k => 255L << (8*k)).sum
          if (masked) assert(memory.contains(a))
          memory(a) = (memory.getOrElse(a, 0L) & ~mask) | (values(count) & mask)
        }
        count += 1
        w += 1
      }
      issue()
      if (write) {
        writes += 1
        i.wFire.expect(true.B)
        store()
      } else reads += 1
      tick()
      ch.valid.poke(false.B)
      i.limit.poke(15.U)
      var finished = false
      while (!finished) {
        cycles += 1
        assert(cycles < 512, s"timeout at transaction $seq")
        if (write && count < n) drive(count) else u.w.valid.poke(false.B)
        val pause = stall && held < 2
        u.b.ready.poke((!write || !pause).B)
        u.r.ready.poke((write || !pause).B)
        if (pause && high(if (write) u.b.valid else u.r.valid)) {
          held += 1
          if (write) bStalls += 1 else rStalls += 1
        }
        if (write && count < n && !high(u.w.ready)) wStalls += 1
        val boundary = if (write) high(i.bFire) else high(i.rLast)
        if (boundary && issued < n) issue()
        else {
          i.awFire.expect(false.B)
          i.arFire.expect(false.B)
          i.bytes.expect(0.U)
        }
        if (write) {
          if (high(i.bFire)) {
            i.bResp.expect((if (fault && replies == 0) 2 else 0).U)
            if (fault && replies == 0) badB += 1
            replies += 1
            b += 1
          }
          if (high(i.wFire)) store()
          if (high(u.b.valid)) {
            assert(count == n)
            u.b.bits.resp.expect((if (fault) 2 else 0).U)
            finished = !pause
          }
        } else if (high(u.r.valid)) {
          val error = fault && count < stride
          u.r.bits.data.expect((if (error) 0L else memory(base+4*count)).U)
          u.r.bits.resp.expect((if (error) 2 else 0).U)
          u.r.bits.last.expect((count+1 == n).B)
          i.rFire.expect((!pause).B)
          if (!pause) {
            if (error) badR += 1
            count += 1
            r += 1
            i.rLast.expect((count%stride == 0 || count == n).B)
            finished = count == n
          }
        }
        i.done.expect(finished.B)
        if (!finished) tick()
      }
      assert(count == n && issued == n && (!write || replies == (n+stride-1)/stride))
      if (stall) assert(held == 2)
      pending = true
    }

    def finish(name: String): Unit = {
      tick()
      i.done.expect(false.B)
      u.b.valid.expect(false.B)
      u.r.valid.expect(false.B)
      assert(aw == b && bytes == (w+r)*4 && handoffs == writes+reads-1)
      info(s"FRAG_RAM $name,$writes,$reads,$aw,$ar,$w,$r,$b,$bytes,$handoffs,$wStalls,$rStalls,$bStalls,$badB,$badR")
    }
  }

  "FragRam" should "round trip ten words across three fragments" in {
    simulate(new FragRamHarness(true, 0, 0, false)) { dut =>
      val x = new Driver(dut)
      x.txn(true, 0xfd8, 10, 4)
      x.txn(false, 0xfd8, 10, 4)
      x.finish("copy")
    }
  }

  it should "drain RAM errors under stalls and recover" in {
    simulate(new FragRamHarness(true, 2, 1, true)) { dut =>
      val x = new Driver(dut)
      x.txn(true, 0xff0, 4, 4)
      x.txn(true, 0xff0, 4, 2, fault = true, stall = true)
      x.txn(false, 0xff0, 4, 2, fault = true, stall = true)
      x.txn(false, 0xff0, 4, 2)
      x.txn(true, 0xff0, 4, 4)
      x.txn(false, 0xff0, 4, 4)
      assert(x.wStalls > 0 && x.badB == 1 && x.badR == 2)
      x.finish("fault")
    }
  }

  it should "preserve guard words and masked lanes across all four handoffs" in {
    simulate(new FragRamHarness(false, 1, 1, false)) { dut =>
      val x = new Driver(dut)
      x.txn(true, 0xfbc, 1, 1)
      x.txn(true, 0x1000, 1, 1)
      x.txn(true, 0xfc0, 16, 16)
      x.txn(true, 0xfc0, 16, 3, masked = true)
      x.txn(false, 0xfbc, 1, 1)
      x.txn(false, 0xfc0, 16, 5)
      x.txn(false, 0x1000, 1, 1)
      x.txn(true, 0x1000, 1, 1)
      x.txn(false, 0x1000, 1, 1)
      x.finish("mask")
    }
  }

  it should "sweep lengths limits and cache modes at a page boundary" in {
    simulate(new FragRamHarness(true, 0, 0, false)) { dut =>
      val x = new Driver(dut)
      for (cache <- Seq(2, 0); n <- 1 to 16; cap <- 1 to 16) {
        x.txn(true, 4096-4*n, n, cap, cache)
        x.txn(false, 4096-4*n, n, cap, cache)
      }
      assert(x.aw == 826 && x.ar == 826 && x.w == 4352 && x.r == 4352)
      x.finish("sweep")
    }
  }
}
