// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

class DmaControlSpec extends AnyFlatSpec with ChiselSim {
  private val src = 0x80000ffcL // first fragment is one word
  private val dst = 0x80002000L
  private def dut = new DmaControl(0x80000000L, 0x40000)

  private class Driver(c: DmaControl) {
    val i = c.io
    val a = i.axi
    val d = i.descriptor
    i.start.poke(false.B)
    i.stop.poke(false.B)
    i.repeatCopy.poke(false.B)
    i.irqEnable.poke(true.B)
    i.clearDone.poke(false.B)
    i.clearErr.poke(false.B)
    a.ar.ready.poke(false.B)
    a.aw.ready.poke(true.B)
    a.w.ready.poke(true.B)
    a.b.valid.poke(false.B)
    a.b.bits.id.poke(0.U)
    a.r.valid.poke(false.B)
    a.r.bits.id.poke(0.U)
    a.r.bits.last.poke(true.B)
    a.r.bits.data.poke(0x12345678L.U)
    def step(): Unit = c.clock.step()
    def quiet(): Unit = {
      a.ar.valid.expect(false.B)
      a.aw.valid.expect(false.B)
      a.w.valid.expect(false.B)
    }
    def status(busy: Boolean, done: Boolean, err: Boolean): Unit = {
      i.busy.expect(busy.B)
      i.done.expect(done.B)
      i.err.expect(err.B)
      i.irq.expect((done && i.irqEnable.peek().litToBoolean).B)
    }
    def launch(cols: Int = 1, gap: Int = 0): Unit = {
      d.src.poke(src.U)
      d.dst.poke(dst.U)
      d.cols.poke(cols.U)
      d.rows.poke(1.U)
      d.srcStride.poke(0.U)
      d.dstStride.poke(0.U)
      d.gap.poke(gap.U)
      i.start.poke(true.B)
      step()
      i.start.poke(false.B)
      d.src.poke(0.U)
      d.dst.poke(0.U)
      d.cols.poke(0.U)
      d.gap.poke(99.U)
    }
    def waitAr(): Unit = {
      for (_ <- 0 until 8 if !a.ar.valid.peek().litToBoolean) {
        quiet()
        step()
      }
      a.ar.valid.expect(true.B)
    }
    def ar(offset: Int = 0): Unit = {
      a.ar.ready.poke(true.B)
      a.ar.valid.expect(true.B)
      a.ar.bits.addr.expect((src+offset).U)
      a.ar.bits.len.expect(0.U)
      step()
      a.ar.ready.poke(false.B)
    }
    def read(err: Boolean = false): Unit = {
      a.aw.ready.poke(false.B)
      a.w.ready.poke(false.B)
      a.r.bits.resp.poke((if (err) 2 else 0).U)
      a.r.valid.poke(true.B)
      a.r.ready.expect(true.B)
      step()
      a.r.valid.poke(false.B)
    }
    def write(offset: Int = 0): Unit = {
      a.aw.ready.poke(true.B)
      a.w.ready.poke(true.B)
      a.aw.valid.expect(true.B)
      a.aw.bits.addr.expect((dst+offset).U)
      a.w.valid.expect(true.B)
      a.w.bits.data.expect(0x12345678L.U)
      a.w.bits.last.expect(true.B)
      step()
    }
    def response(err: Boolean = false): Unit = {
      a.b.bits.resp.poke((if (err) 2 else 0).U)
      a.b.valid.poke(true.B)
      a.b.ready.expect(true.B)
      i.busy.expect(true.B)
      step()
      a.b.valid.poke(false.B)
    }
    def pair(): Unit = {
      ar()
      read()
      write()
      response()
    }
    def clear(): Unit = {
      i.clearDone.poke(true.B)
      i.clearErr.poke(true.B)
      step()
      i.clearDone.poke(false.B)
      i.clearErr.poke(false.B)
    }
  }

  "DmaControl" should "keep sticky flags and gate irq across busy starts and W1C" in {
    simulate(dut) { c =>
      val t = new Driver(c)
      import t._
      launch()
      waitAr()
      i.start.poke(true.B) // invalid replacement must not affect the active job
      i.clearErr.poke(true.B)
      ar()
      i.start.poke(false.B)
      i.clearErr.poke(false.B)
      status(true,false,true)
      read()
      write()
      status(true,false,true)
      i.clearDone.poke(true.B)
      response()
      i.clearDone.poke(false.B)
      status(false,true,true)
      i.irqEnable.poke(false.B)
      i.clearErr.poke(true.B)
      step()
      i.clearErr.poke(false.B)
      status(false,true,false)
      i.irqEnable.poke(true.B)
      step()
      status(false,true,false)
      clear()
      status(false,false,false)
      step()
    }
  }

  it should "forward a single word and restart on B until STOP" in {
    simulate(dut) { c =>
      val t = new Driver(c)
      import t._
      i.repeatCopy.poke(true.B)
      launch()
      waitAr()
      ar()
      a.ar.ready.poke(true.B)
      for (k <- 0 until 2) {
        a.r.bits.resp.poke(0.U)
        a.r.bits.data.poke((41+k).U)
        a.r.valid.poke(true.B)
        a.r.ready.expect(true.B)
        a.aw.valid.expect(true.B)
        a.aw.bits.addr.expect(dst.U)
        a.w.valid.expect(true.B)
        a.w.bits.data.expect((41+k).U)
        a.w.bits.last.expect(true.B)
        step()
        a.r.valid.poke(false.B)
        i.stop.poke((k == 1).B)
        a.b.bits.resp.poke(0.U)
        a.b.valid.poke(true.B)
        a.b.ready.expect(true.B)
        a.ar.valid.expect((k == 0).B)
        if (k == 0) a.ar.bits.addr.expect(src.U)
        step()
        a.b.valid.poke(false.B)
        status(k == 0,true,false)
      }
      quiet()
    }
  }

  it should "repeat the snapshot with gap and stop after a held AR" in {
    simulate(dut) { c =>
      val t = new Driver(c)
      import t._
      i.repeatCopy.poke(true.B)
      launch(cols=2,gap=2)
      waitAr()
      pair()
      status(true,false,false)
      for (_ <- 0 until 2) { quiet(); step() }
      ar(4)
      read()
      write(4)
      response()
      status(true,true,false)
      quiet()
      clear()
      quiet()
      step()
      status(true,false,false)
      a.ar.valid.expect(true.B)
      step()
      i.stop.poke(true.B)
      a.ar.valid.expect(true.B)
      step()
      i.stop.poke(false.B)
      pair()
      status(false,false,false)
      for (_ <- 0 until 4) { quiet(); step() }
    }
  }

  it should "prioritize stop during start validation gap and final response" in {
    simulate(dut) { c =>
      val t = new Driver(c)
      import t._
      i.stop.poke(true.B)
      launch()
      status(false,false,false)
      i.stop.poke(false.B)
      launch()
      i.stop.poke(true.B)
      step()
      status(false,false,false)
      i.stop.poke(false.B)
      launch(cols=2,gap=3)
      waitAr()
      pair()
      i.stop.poke(true.B)
      step()
      i.stop.poke(false.B)
      status(false,false,false)
      quiet()
      i.repeatCopy.poke(true.B)
      launch()
      waitAr()
      ar()
      read()
      write()
      i.start.poke(true.B)
      i.stop.poke(true.B)
      response()
      i.start.poke(false.B)
      i.stop.poke(false.B)
      status(false,true,false)
      quiet()
      clear()
      launch()
      waitAr()
      pair()
      status(true,true,false)
      i.repeatCopy.poke(false.B)
      pair()
      status(false,true,false)
      quiet()
    }
  }

  it should "end repeat on descriptor read or write failure and allow restart" in {
    simulate(dut) { c =>
      val t = new Driver(c)
      import t._
      i.repeatCopy.poke(true.B)
      launch(cols=0)
      quiet()
      step()
      status(false,false,true)
      clear()
      launch()
      waitAr()
      ar()
      read(err=true)
      quiet()
      status(false,false,true)
      clear()
      launch()
      waitAr()
      ar()
      read()
      write()
      i.clearErr.poke(true.B)
      response(err=true)
      i.clearErr.poke(false.B)
      status(false,false,true)
      quiet()
      clear()
      i.repeatCopy.poke(false.B)
      launch()
      waitAr()
      pair()
      status(false,true,false)
    }
  }
}
