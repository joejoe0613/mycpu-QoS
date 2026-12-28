// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._

/** Decoded CTRL and STATUS interface. The MMIO layer supplies one-cycle
  * start/stop and W1C pulses, and the current repeat and irq enable levels.
  */
class DmaControl(ramBase: BigInt, ramBytes: BigInt) extends Module {
  val io = IO(new Bundle {
    val descriptor = Input(new DmaDescriptor)
    val start = Input(Bool())
    val stop = Input(Bool())
    val repeatCopy = Input(Bool())
    val irqEnable = Input(Bool())
    val clearDone = Input(Bool())
    val clearErr = Input(Bool())
    val busy = Output(Bool())
    val done = Output(Bool())
    val err = Output(Bool())
    val irq = Output(Bool())
    val axi = new Axi4IO
  })

  private val engine = Module(new DmaEngineCore(ramBase, ramBytes))
  private val e = engine.io
  io.axi <> e.axi
  e.stop := io.stop
  e.repeatCopy := io.repeatCopy
  io.busy := e.busy

  // Stop wins. A busy start never replaces or queues another descriptor.
  private val request = io.start && !io.stop
  e.cmd.valid := request && !e.busy
  e.cmd.bits := io.descriptor
  when(e.cmd.valid) { assert(e.cmd.ready) }

  // A hardware event on the W1C edge takes priority over software.
  private val done = RegInit(false.B)
  private val err = RegInit(false.B)
  done := e.completed || (done && !io.clearDone)
  err := e.failed || (request && e.busy) || (err && !io.clearErr)
  io.done := done
  io.err := err
  io.irq := io.irqEnable && done
}
