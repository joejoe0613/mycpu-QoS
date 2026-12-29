// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import mycpu.common.MemMap
import mycpu.soc.{Emit, Soc, SocConfig, WaitStates}
import org.scalatest.flatspec.AnyFlatSpec

/** Self-contained RV32 smoke ROM. No dependency on an installed assembler.
  * x1=RAM, x2=DMA registers, x6=SimCtrl, x8=destination.
  */
class QosSocSpec extends AnyFlatSpec with ChiselSim {
  private def lui(rd: Int, addr: Long): Long = (addr & 0xfffff000L) | (rd << 7) | 0x37
  private def addi(rd: Int, rs: Int, n: Int): Long =
    ((n & 4095).toLong << 20) | (rs << 15) | (rd << 7) | 0x13
  private def sw(rs: Int, base: Int, off: Int): Long =
    ((off & 0xfe0).toLong << 20) | (rs << 20) | (base << 15) | ((off & 31) << 7) | 0x2023
  private def lw(rd: Int, base: Int, off: Int): Long =
    (off.toLong << 20) | (base << 15) | (rd << 7) | 0x2003
  private def li(rd: Int, n: Long): Seq[Long] =
    Seq(lui(rd,n+2048),addi(rd,rd,n.toInt))
  private def mip(rd: Int): Long = 0x34402073L | (rd << 7)
  private val first = addi(11,0,42)
  private val exit = sw(11,6,MemMap.SimCtrl.Exit)
  private val loop = 0x0000006fL
  private def image(mode: String): Seq[Long] = {
    val setup = Seq(lui(1,MemMap.ramBase),lui(6,MemMap.simCtrlBase),
      addi(8,1,256),addi(5,0,2)) ++
      li(3,first) ++ Seq(sw(3,1,0)) ++ li(3,exit) ++ Seq(sw(3,1,4)) ++
      li(3,loop) ++ Seq(sw(3,1,8))
    val transfer = if (mode == "base") Seq(addi(8,1,0)) else Seq(
      lui(2,QosMap.Base),sw(1,2,8),sw(8,2,12),             // SRC, DST
      addi(3,0,1),sw(3,2,16),addi(3,0,3),sw(3,2,20),    // one row of three words
      addi(3,0,9),sw(3,2,0),                              // IRQ enable + Start
      lw(4,2,4),0xfe001ee3L | (5 << 20) | (4 << 15),      // bne x4,x5,-4 until Done
      mip(13),sw(5,2,4),lw(15,2,4),mip(14))               // check MEIP and W1C
    setup ++ transfer ++ Seq(lw(12,8,0),0x0000100fL,0x00040067L,loop) // fence.i; jr x8
  }

  "QoS SoC" should "preserve region indices and reject unsupported combinations" in {
    val b = Soc.regions(MemMap.ramBytes)
    assert(b.size == 7 && b(Soc.Ram).perMaster)
    for (mode <- Seq("v0","v1")) {
      val regions = Soc.regions(MemMap.ramBytes,mode)
      assert(regions.init == b && regions(Soc.Qos).base == QosMap.Base)
      assert(regions(Soc.Qos).size == 4096 && !regions(Soc.Qos).perMaster)
    }
    val cfg = SocConfig(Seq(loop))
    assert(cfg.qos == "base")
    cfg.copy(ramWait=WaitStates.Random(3))
    assertThrows[IllegalArgumentException](cfg.copy(qos="v0",ramWait=WaitStates.Random(3)))
    assertThrows[IllegalArgumentException](cfg.copy(qos="v1",txnOverhead=16))
    assertThrows[IllegalArgumentException](cfg.copy(qos="v9"))
    assert(Emit.parse(Array("out","qos=v1","txnOverhead=2","qosLog=1")).nonEmpty)
  }

  for (mode <- Seq("base","v0","v1")) {
    it should s"execute RAM code after data port writes in $mode" in {
      val cfg = SocConfig(image(mode),qos=mode,txnOverhead=if (mode == "v1") 2 else 0,
        qosLog=mode != "base")
      simulate(new Soc(cfg)) { c =>
        val io = c.io
        io.load.valid.poke(false.B)
        io.load.bits.addr.poke(0.U)
        io.load.bits.data.poke(0.U)
        io.uartRxd.poke(true.B)
        io.phoneEvent.get.valid.poke(false.B)
        io.phoneEvent.get.bits.poke(0.U)
        var cycles = 0
        var readback, raised, cleared, statusZero, fetched = false
        while (!io.exit.valid.peek().litToBoolean && cycles < 1200) {
          if (io.retire.valid.peek().litToBoolean) {
            val r = io.retire.bits
            r.trap.expect(false.B)
            val value = r.rdValue.peek().litValue
            r.rd.peek().litValue.toInt match {
              case 12 => readback = value == first
              case 13 => raised = value.testBit(11)
              case 14 => cleared = !value.testBit(11)
              case 15 => statusZero = value == 0
              case 11 =>
                fetched = r.pc.peek().litValue == MemMap.ramBase + (if (mode == "base") 0 else 256)
              case _ =>
            }
          }
          c.clock.step()
          cycles += 1
        }
        io.exit.valid.expect(true.B)
        io.exit.bits.expect(42.U)
        assert(readback && fetched)
        if (mode != "base") assert(raised && cleared && statusZero)
        info(s"$mode cycles=$cycles exit=42 readback=$readback fetched=$fetched meip=$raised clear=$cleared")
      }
    }
  }
}
