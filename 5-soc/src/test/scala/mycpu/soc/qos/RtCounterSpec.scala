// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.soc.qos.axirt.RtCounter
import org.scalatest.flatspec.AnyFlatSpec

class RtCounterSpec extends AnyFlatSpec with ChiselSim {
  private class Driver(d: RtCounter) {
    def tick(p: Int, b: Long, bytes: Int = 0, en: Boolean = true,
             abort: Boolean = false, event: Boolean = true): Unit = {
      d.io.period.poke(p.U)
      d.io.budget.poke(b.U)
      d.io.axBytes.poke(bytes.U)
      d.io.axHappening.poke(event.B)
      d.io.enable.poke(en.B)
      d.io.periodAbort.poke(abort.B)
      d.clock.step()
    }
    def check(p: Int, b: Long, spent: Boolean): Unit = {
      d.io.periodLeft.expect(p.U)
      d.io.budgetLeft.expect(b.U)
      d.io.spent.expect(spent.B)
    }
  }

  "RtCounter" should "hold a wrapped budget until expiry and prioritize reload" in {
    simulate(new RtCounter(8, 8)) { d =>
      val x = new Driver(d)
      x.tick(3, 24, en = false)
      x.check(3, 24, false)
      x.tick(3, 24, 16)
      x.check(2, 8, false)
      x.tick(3, 24, 16)
      x.check(1, 248, true)
      x.tick(3, 24, 4)
      x.check(0, 248, true)
      x.tick(3, 32, 16)
      x.check(3, 32, false)
      x.tick(3, 32, 32)
      x.check(2, 0, true)
    }
  }

  it should "accept a charge on abort and ignore disabled or absent transfers" in {
    simulate(new RtCounter(8, 8)) { d =>
      val x = new Driver(d)
      x.tick(3, 64)
      x.tick(3, 64, 16, event = false)
      x.check(2, 64, false)
      x.tick(3, 64, 16, en = false)
      x.check(2, 64, false)
      x.tick(5, 96, 16, abort = true)
      x.check(5, 48, false)
      x.tick(1, 96, 4, en = false, abort = true)
      x.check(1, 48, false)
      x.tick(1, 96, 8)
      x.check(0, 40, false)
      x.tick(5, 96, 16, abort = true)
      x.check(5, 96, false)
    }
  }

  it should "handle the full SoC widths and zero credit" in {
    simulate(new RtCounter()) { d =>
      val x = new Driver(d)
      x.tick(0, 0)
      x.check(0, 0, true)
      x.tick(65535, 0xffffffffL, 64)
      x.check(65535, 0xffffffffL, false)
      x.tick(65535, 0, 64)
      x.check(65534, 0xffffffbfL, false)
      x.tick(1, 0, abort = true)
      x.tick(1, 0)
      x.tick(1, 0)
      x.check(1, 0, true)
      x.tick(1, 0, 64)
      x.check(0, 0, true)
    }
  }
}

/** Generate the same RTL tested by ChiselSim for the reference harness. */
object EmitRtCounter {
  def main(args: Array[String]): Unit = {
    val dir = java.nio.file.Paths.get(args.head)
    java.nio.file.Files.createDirectories(dir)
    for ((p, b) <- Seq((8, 8), (16, 32))) {
      val sv = circt.stage.ChiselStage.emitSystemVerilog(new RtCounter(p, b), Array.empty,
        Array("-disable-all-randomization", "-strip-debug-info", "-default-layer-specialization=enable"))
      java.nio.file.Files.writeString(dir.resolve(s"RtCounter$b.sv"), sv)
    }
  }
}
