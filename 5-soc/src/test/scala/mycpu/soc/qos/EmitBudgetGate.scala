// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import java.nio.file.{Files, Paths}
import mycpu.soc.qos.axirt.BudgetGate

object EmitBudgetGate {
  def main(args: Array[String]): Unit = {
    val dir = Files.createDirectories(Paths.get(args.head))
    val sv = circt.stage.ChiselStage.emitSystemVerilog(new BudgetGate(), Array.empty,
      Array("-disable-all-randomization", "-strip-debug-info", "-default-layer-specialization=enable"))
    Files.writeString(dir.resolve("BudgetGate.sv"), sv)
  }
}
