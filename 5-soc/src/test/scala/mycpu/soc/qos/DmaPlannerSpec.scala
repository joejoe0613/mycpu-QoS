// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

private[qos] case class PlanJob(s: Long, d: Long, n: Int = 1, w: Long = 1,
                                ss: Long = 0, ds: Long = 0)

class DmaPlannerSpec extends AnyFlatSpec with ChiselSim {
  private val base = 0x80000000L
  private val size = 0x40000L
  private val end = base + size

  // Compare all row pairs independently of the hardware's sorted traversal.
  private def legal(j: PlanJob): Boolean = {
    val a = (0 until j.n).map(i => j.s + i * j.ss)
    val b = (0 until j.n).map(i => j.d + i * j.ds)
    val len = 4 * j.w
    j.n > 0 && j.w > 0 && Seq(j.s,j.d,j.ss,j.ds).forall(_ % 4 == 0) &&
      (a ++ b).forall(x => x >= base && x + len <= end) &&
      a.forall(x => b.forall(y => x + len <= y || y + len <= x))
  }

  private class Driver(c: DmaPlanner) {
    val p = c.io.plan
    val cmd = c.io.cmd
    c.io.clear.poke(false.B)
    c.io.repeatCopy.poke(false.B)
    p.ready.poke(false.B)
    cmd.valid.poke(false.B)

    def start(j: PlanJob): Unit = {
      cmd.ready.expect(true.B)
      cmd.valid.poke(true.B)
      cmd.bits.src.poke(j.s.U)
      cmd.bits.dst.poke(j.d.U)
      cmd.bits.rows.poke(j.n.U)
      cmd.bits.cols.poke(j.w.U)
      cmd.bits.srcStride.poke(j.ss.U)
      cmd.bits.dstStride.poke(j.ds.U)
      cmd.bits.gap.poke(7.U)
      c.clock.step()
      cmd.valid.poke(false.B)
      cmd.bits.cols.poke(0.U)
      cmd.bits.src.poke(0.U)
      var remaining = 2 * j.n + 3
      while (!p.valid.peek().litToBoolean && !c.io.rejected.peek().litToBoolean && remaining > 0) {
        c.clock.step()
        remaining -= 1
      }
      p.valid.expect(legal(j).B)
      c.io.rejected.expect((!legal(j)).B)
    }

    def consume(j: PlanJob): Unit = {
      for (r <- 0 until j.n) {
        var s = j.s + r * j.ss
        var d = j.d + r * j.ds
        var left = j.w
        while (left > 0) {
          // Walk one word at a time until either page changes.
          val k = (0 until 16).takeWhile(i => i < left &&
            (s + i*4)/4096 == s/4096 && (d + i*4)/4096 == d/4096).size
          def verify(): Unit = {
            p.valid.expect(true.B)
            p.bits.src.expect(s.U)
            p.bits.dst.expect(d.U)
            p.bits.beats.expect(k.U)
            p.bits.last.expect((r == j.n - 1 && k == left).B)
          }
          verify()
          c.clock.step(2)
          verify()
          p.ready.poke(true.B)
          c.clock.step()
          p.ready.poke(false.B)
          s += k*4
          d += k*4
          left -= k
        }
      }
    }

    def run(j: PlanJob): Unit = withClue(j.toString) {
      start(j)
      if (legal(j)) consume(j) else c.clock.step()
      cmd.ready.expect(true.B)
      p.valid.expect(false.B)
      c.io.rejected.expect(false.B)
    }
  }

  "DmaPlanner" should "check all rows, split both pages and preserve stalled plans" in {
    simulate(new DmaPlanner(base, size)) { c =>
      val t = new Driver(c)
      val a = PlanJob(base, base + 0x20000)
      Seq(a, a.copy(w=16), a.copy(w=17), a.copy(w=16384),
        PlanJob(base+0xff0, base+0x2ff8, w=20),
        PlanJob(base, base+16, 3, 4, 32, 32),
        PlanJob(base, base+32, 2, 4, 32, 32),
        a.copy(n=0), a.copy(w=0), a.copy(s=base-4), a.copy(d=end-4),
        a.copy(d=end-4,w=2), a.copy(w=0xffffffffL), a.copy(n=2,ds=0xfffffffcL),
        a.copy(s=base+1), a.copy(d=base+2), a.copy(ss=1), a.copy(ds=3),
        a.copy(n=3,ss=0,ds=4), a.copy(n=4,ss=4,ds=0)).foreach(t.run)
      val rng = new scala.util.Random(312)
      def addr = base + 4L*rng.nextInt(2048)
      for (_ <- 0 until 128) {
        val s = addr
        val d = if (rng.nextBoolean()) addr else s + 4L*rng.nextInt(64)
        t.run(PlanJob(s,d,1+rng.nextInt(5),1+rng.nextInt(50),
          4L*rng.nextInt(80),4L*rng.nextInt(80)))
      }
    }
  }

  it should "rewind on repeat and discard unissued plans on clear" in {
    simulate(new DmaPlanner(base, size)) { c =>
      val t = new Driver(c)
      val j = PlanJob(base, base+4096, 2, 17, 80, 96)
      c.io.repeatCopy.poke(true.B)
      t.start(j)
      t.consume(j)
      c.io.repeatCopy.poke(false.B)
      t.consume(j)
      t.start(j)
      c.io.clear.poke(true.B)
      c.io.plan.valid.expect(false.B)
      c.clock.step()
      c.io.clear.poke(false.B)
      t.run(j)
    }
  }
}
