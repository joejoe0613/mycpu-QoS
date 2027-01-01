// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.FragSeqCtrl
import org.scalatest.flatspec.AnyFlatSpec
import scala.io.Source
import scala.util.Using

class FragSeqCtrlSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(val d: FragSeqCtrl) {
    val i = d.io
    def step(): Unit = d.clock.step()
    def ready(admit: Boolean = true, accept: Boolean = true, retire: Boolean = false): Unit = {
      i.admit.poke(admit.B)
      i.issue.ready.poke(accept.B)
      i.retire.poke(retire.B)
    }
    def request(addr: Long, n: Int, cap: Int, wr: Boolean, cache: Int = 2): Unit = {
      val a = i.request.bits.ax
      i.request.valid.poke(true.B)
      i.request.bits.write.poke(wr.B)
      a.addr.poke(addr.U)
      a.id.poke(0.U)
      a.len.poke((n-1).U)
      a.size.poke(2.U)
      a.burst.poke(1.U)
      a.cache.poke(cache.U)
      i.lenLimit.poke((cap-1).U)
    }
    def active(n: Int, last: Boolean, wr: Boolean): Unit = {
      i.active.valid.expect(true.B)
      i.active.bits.beats.expect(n.U)
      i.active.bits.isFinal.expect(last.B)
      i.active.bits.write.expect(wr.B)
    }
    def charge(read: Boolean, write: Boolean, bytes: Int): Unit = {
      i.readCharge.expect(read.B)
      i.writeCharge.expect(write.B)
      i.chargeBytes.expect(bytes.U)
    }
    def offer(addr: Long, n: Int, last: Boolean, wr: Boolean, cache: Int = 2,
              stalled: Boolean = false): Unit = {
      i.candidate.valid.expect(true.B)
      i.candidate.bits.beats.expect(n.U)
      i.issue.valid.expect(true.B)
      val a = i.issue.bits.ax
      a.addr.expect(addr.U)
      a.len.expect((n-1).U)
      a.burst.expect(1.U)
      a.size.expect(2.U)
      a.id.expect(0.U)
      a.cache.expect(cache.U)
      i.issue.bits.info.write.expect(wr.B)
      i.issue.bits.info.beats.expect(n.U)
      i.issue.bits.info.isFinal.expect(last.B)
      charge(!stalled && !wr, !stalled && wr, if (stalled) 0 else 4*n)
    }
    def finish(): Unit = {
      i.request.valid.poke(false.B)
      ready(retire = true)
      i.done.expect(true.B)
      i.issue.valid.expect(false.B)
      charge(false, false, 0)
      step()
      ready()
      i.active.valid.expect(false.B)
      i.done.expect(false.B)
      i.request.ready.expect(true.B)
    }
    ready()
    request(0, 1, 1, false)
    i.request.valid.poke(false.B)
  }

  "FragSeqCtrl" should "hold a stalled offer and hand off a 4 4 2 read" in {
    simulate(new FragSeqCtrl) { dut =>
      val x = new Driver(dut)
      val i = x.i
      x.request(0x1000, 10, 4, false)
      x.ready(admit = false)
      i.request.ready.expect(true.B)
      i.candidate.valid.expect(true.B)
      i.candidate.bits.beats.expect(4.U)
      i.issue.valid.expect(false.B)
      x.charge(false, false, 0)
      x.step()
      // Keep another request pending and change the live limit.
      x.request(0x2000, 2, 1, true)
      x.ready(accept = false)
      x.offer(0x1000, 4, false, false, stalled = true)
      x.step()
      x.ready(admit = false, accept = false)
      i.request.ready.expect(false.B)
      x.offer(0x1000, 4, false, false, stalled = true)
      x.step()
      x.ready(admit = false)
      x.offer(0x1000, 4, false, false)
      x.step()
      x.ready()
      x.active(4, false, false)
      i.issue.valid.expect(false.B)
      x.charge(false, false, 0)
      x.step()
      x.ready(retire = true)
      i.request.ready.expect(false.B)
      x.offer(0x1010, 4, false, false)
      x.step()
      x.ready(admit = false, retire = true)
      i.done.expect(false.B)
      i.issue.valid.expect(false.B)
      i.candidate.bits.beats.expect(2.U)
      x.step()
      x.ready()
      x.offer(0x1020, 2, true, false)
      x.step()
      x.active(2, true, false)
      i.done.expect(false.B)
      // Retire the read while accepting the held write. Its new cap is one.
      x.ready(retire = true, accept = false)
      i.request.ready.expect(true.B)
      i.done.expect(true.B)
      x.offer(0x2000, 1, false, true, stalled = true)
      x.step()
      i.request.valid.poke(false.B)
      i.lenLimit.poke(15.U)
      x.ready(admit = false)
      x.offer(0x2000, 1, false, true)
      x.step()
      x.ready(retire = true)
      x.offer(0x2004, 1, true, true)
      x.step()
      x.finish()
    }
  }

  it should "replace the retiring owner on all four direction pairs" in {
    simulate(new FragSeqCtrl) { dut =>
      val x = new Driver(dut)
      val i = x.i
      // R->R, R->W, W->W, W->R. Last address ends at the page boundary.
      val dirs = Seq(false, false, true, true, false)
      for ((wr, j) <- dirs.zipWithIndex) {
        val addr = if (j == 4) 0xffffffc0L else 0x2000L + 64*j
        x.request(addr, 16, 16, wr)
        x.ready(retire = j > 0)
        if (j > 0) x.active(16, true, dirs(j-1))
        i.request.ready.expect(true.B)
        i.done.expect((j > 0).B)
        x.offer(addr, 16, true, wr)
        x.step()
      }
      x.finish()
    }
  }

  it should "check every length limit cache and direction against the port plan" in {
    val vectors = sys.env.get("QOS_FRAG_PLAN").map { path =>
      Using.resource(Source.fromFile(path))(_.getLines().drop(1).toVector)
    }
    simulate(new FragSeqCtrl) { dut =>
      val x = new Driver(dut)
      val i = x.i
      var txn = 0
      var count = 0
      for (cache <- Seq(2, 0); n <- 1 to 16; cap <- 1 to 16; wr <- Seq(false, true)) {
        txn += 1
        x.request(0x1000, n, cap, wr, cache)
        val stride = if (cache == 0) n else cap
        for (offset <- 0 until n by stride) {
          val size = math.min(stride, n-offset)
          val last = offset+size == n
          val addr = 0x1000+4*offset
          x.ready(retire = offset != 0)
          i.request.valid.poke((offset == 0).B)
          i.request.ready.expect((offset == 0).B)
          i.done.expect(false.B)
          x.offer(addr, size, last, wr, cache)
          vectors.foreach { rows =>
            val dir = if (wr) "W" else "R"
            val end = if (last) 1 else 0
            assert(rows(count) == s"$txn,$dir,${offset/stride},$addr,${size-1},${4*size},${offset+size-1},$end")
          }
          count += 1
          x.step()
        }
        x.finish()
      }
      assert(txn == 1024 && count == 1652)
      vectors.foreach(rows => assert(rows.size == count))
      info(s"PASS $txn bursts, $count fragments, CSV checked=${vectors.isDefined}")
    }
  }
}
