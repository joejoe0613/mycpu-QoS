// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import chisel3.simulator.scalatest.ChiselSim
import org.scalatest.flatspec.AnyFlatSpec

/** Only used by the stand-alone tests. No CPU core, DMA engine or splitter. */
class QosPortRamHarness(policy: String, h: Int, w: Int) extends Module {
  val io = IO(new Bundle {
    val cpu = Flipped(new Axi4IO)
    val dma = Flipped(new Axi4IO)
    val inWindow = Input(Bool())
    val cpuStart = Output(Bool())
    val dmaStart = Output(Bool())
    val forced = Output(Bool())
    val cpuRun = Output(UInt(4.W))
  })
  private val port = Module(new QosPort(policy))
  private val ram = Module(new QosRam(2048, true, h, w))
  port.io.cpu <> io.cpu
  port.io.dma <> io.dma
  port.io.inWindow := io.inWindow
  ram.io.d <> port.io.mem
  ram.io.i := DontCare
  ram.io.i.ar.valid := false.B
  ram.io.i.aw.valid := false.B
  ram.io.i.w.valid := false.B
  ram.io.i.r.ready := true.B
  ram.io.i.b.ready := true.B
  ram.io.load := DontCare
  ram.io.load.valid := false.B
  io.cpuStart := port.io.cpuStart
  io.dmaStart := port.io.dmaStart
  io.forced := port.io.forced
  io.cpuRun := port.io.cpuRun
}

class QosSpec extends AnyFlatSpec with ChiselSim with org.scalatest.BeforeAndAfterAll {
  private def init(x: Axi4IO, dma: Boolean): Unit = {
    for (ch <- Seq(x.ar, x.aw)) {
      ch.valid.poke(false.B)
      ch.bits.addr.poke(0.U)
      ch.bits.id.poke(0.U)
      ch.bits.size.poke(2.U)
      ch.bits.burst.poke(1.U)
      ch.bits.len.poke(0.U)
      ch.bits.cache.poke((if (dma) 2 else 0).U)
    }
    x.w.valid.poke(false.B)
    x.w.bits.data.poke(0.U)
    x.w.bits.strb.poke(15.U)
    x.w.bits.last.poke(true.B)
    x.r.ready.poke(true.B)
    x.b.ready.poke(true.B)
  }

  // Independent AXI drivers. Keep a losing request valid until its own grant.
  private def offer(x: Axi4IO, addr: Int, n: Int = 1): Unit = {
    x.ar.valid.poke(true.B)
    x.ar.bits.addr.poke(addr.U)
    x.ar.bits.len.poke((n - 1).U)
  }
  private def store(x: Axi4IO, addr: Int, data: Int, n: Int = 1): Unit = {
    x.aw.valid.poke(true.B)
    x.aw.bits.addr.poke(addr.U)
    x.aw.bits.len.poke((n - 1).U)
    x.w.valid.poke(true.B)
    x.w.bits.data.poke(data.U)
    x.w.bits.last.poke((n == 1).B)
  }
  private def clearWrite(x: Axi4IO): Unit = {
    x.aw.valid.poke(false.B)
    x.w.valid.poke(false.B)
  }

  for (policy <- Seq("v0", "v1")) {
    it should s"arbitrate continuous requests and route every response in $policy" in {
      simulate(new QosPortRamHarness(policy, 0, 0)) { t =>
        val c = t.io.cpu
        val d = t.io.dma
        init(c, false)
        init(d, true)
        t.io.inWindow.poke(false.B)
        store(c, 0, 17)
        c.aw.ready.expect(true.B)
        c.w.ready.expect(true.B)
        t.clock.step()
        clearWrite(c)
        c.b.valid.expect(true.B)
        store(d, 64, 91)
        d.aw.ready.expect(true.B)
        d.w.ready.expect(true.B)
        t.clock.step()
        clearWrite(d)
        d.b.valid.expect(true.B)
        offer(c, 0)
        offer(d, 64)
        // A DMA grant was last. CPU wins the next tie in both policies.
        var previousDma = false
        for (k <- 0 until 30) {
          val inside = k >= 9 && k < 21
          val winDma = if (policy == "v0") k % 2 == 1 else k == 8 || k == 29
          t.io.inWindow.poke(inside.B)
          t.io.cpuStart.expect((!winDma).B)
          t.io.dmaStart.expect(winDma.B)
          t.io.forced.expect((policy == "v1" && winDma).B)
          c.ar.ready.expect((!winDma).B)
          d.ar.ready.expect(winDma.B)
          if (k > 0) {
            c.r.valid.expect((!previousDma).B)
            d.r.valid.expect(previousDma.B)
            if (previousDma) d.r.bits.data.expect(91.U) else c.r.bits.data.expect(17.U)
          }
          previousDma = winDma
          t.clock.step()
        }
        d.ar.valid.poke(false.B)
        d.r.valid.expect(true.B)
        c.ar.ready.expect(true.B)
        t.clock.step()
        c.ar.valid.poke(false.B)
        c.r.valid.expect(true.B)
        t.clock.step()
      }
    }
  }

  it should "keep a DMA burst intact and retire RLAST into a CPU write" in {
    simulate(new QosPortRamHarness("v1", 2, 0)) { t =>
      val c = t.io.cpu
      val d = t.io.dma
      init(c, false)
      init(d, true)
      t.io.inWindow.poke(false.B)
      store(d, 0, 1, 4)
      d.aw.ready.expect(true.B)
      d.w.ready.expect(true.B)
      t.clock.step()
      d.aw.valid.poke(false.B)
      for (k <- 1 to 5) {
        d.w.bits.data.poke(math.max(2, k-1).U)
        d.w.bits.last.poke((k == 5).B)
        d.w.ready.expect((k >= 3).B)
        t.io.dmaStart.expect(false.B)
        t.clock.step()
      }
      d.w.valid.poke(false.B)
      d.b.valid.expect(true.B)
      offer(d, 0, 4)
      d.ar.ready.expect(true.B)
      t.clock.step()
      d.ar.valid.poke(false.B)
      t.io.inWindow.poke(true.B)
      store(c, 64, 99)
      for (k <- 1 to 5) {
        c.aw.ready.expect(false.B)
        c.w.ready.expect(false.B)
        d.r.valid.expect((k >= 3).B)
        if (k >= 3) d.r.bits.data.expect((k-2).U)
        t.clock.step()
      }
      d.r.ready.poke(false.B)
      for (_ <- 0 until 3) {
        d.r.valid.expect(true.B)
        d.r.bits.last.expect(true.B)
        d.r.bits.data.expect(4.U)
        c.aw.ready.expect(false.B)
        c.w.ready.expect(false.B)
        t.clock.step()
      }
      d.r.ready.poke(true.B)
      d.r.valid.expect(true.B)
      c.aw.ready.expect(true.B)
      c.w.ready.expect(true.B)
      t.io.cpuStart.expect(true.B)
      t.clock.step()
      clearWrite(c)
      c.b.ready.poke(false.B)
      offer(d, 64)
      t.clock.step(2)
      for (_ <- 0 until 3) {
        c.b.valid.expect(true.B)
        d.b.valid.expect(false.B)
        d.ar.ready.expect(false.B)
        t.clock.step()
      }
      c.b.ready.poke(true.B)
      d.ar.ready.expect(true.B)
      t.clock.step()
      d.ar.valid.poke(false.B)
      t.clock.step(2)
      d.r.valid.expect(true.B)
      d.r.bits.data.expect(99.U)
      t.clock.step()
    }
  }

  it should "lock stalled addresses and keep independently arriving AW and W together" in {
    simulate(new QosPort("v1")) { t =>
      val c = t.io.cpu
      val d = t.io.dma
      val m = t.io.mem
      init(c, false)
      init(d, true)
      t.io.inWindow.poke(false.B)
      m.ar.ready.poke(false.B)
      m.aw.ready.poke(true.B)
      m.w.ready.poke(true.B)
      m.b.valid.poke(false.B)
      m.b.bits.id.poke(0.U)
      m.b.bits.resp.poke(0.U)
      m.r.valid.poke(false.B)
      m.r.bits.last.poke(true.B)
      m.r.bits.id.poke(0.U)
      m.r.bits.data.poke(7.U)
      m.r.bits.resp.poke(0.U)
      offer(d, 128)
      m.ar.valid.expect(true.B)
      t.clock.step()
      offer(c, 256)
      t.io.inWindow.poke(true.B)
      for (_ <- 1 to 3) {
        m.ar.bits.addr.expect(128.U)
        t.io.dmaStart.expect(false.B)
        t.clock.step()
      }
      m.ar.ready.poke(true.B)
      d.ar.ready.expect(true.B)
      c.ar.ready.expect(false.B)
      t.clock.step()
      d.ar.valid.poke(false.B)
      m.r.valid.poke(true.B)
      d.r.valid.expect(true.B)
      c.ar.ready.expect(true.B)
      t.clock.step()
      c.ar.valid.poke(false.B)
      c.r.valid.expect(true.B)
      t.clock.step()
      m.r.valid.poke(false.B)
      for (awFirst <- Seq(true, false)) {
        store(d, 64, 123)
        d.aw.valid.poke(awFirst.B)
        d.w.valid.poke((!awFirst).B)
        t.io.dmaStart.expect(true.B)
        t.clock.step()
        offer(c, 256)
        d.aw.valid.poke((!awFirst).B)
        d.w.valid.poke(awFirst.B)
        c.ar.ready.expect(false.B)
        m.aw.valid.expect((!awFirst).B)
        m.w.valid.expect(awFirst.B)
        t.io.dmaStart.expect(false.B)
        t.clock.step()
        clearWrite(d)
        m.b.valid.poke(true.B)
        d.b.valid.expect(true.B)
        c.ar.ready.expect(true.B)
        t.clock.step()
        m.b.valid.poke(false.B)
        c.ar.valid.poke(false.B)
        m.r.valid.poke(true.B)
        c.r.valid.expect(true.B)
        t.clock.step()
        m.r.valid.poke(false.B)
      }
    }
  }

  it should "count only competing starts and prefer CPU at the cap inside a window" in {
    simulate(new QosPortRamHarness("v1", 0, 0)) { t =>
      val c = t.io.cpu
      val d = t.io.dma
      init(c, false)
      init(d, true)
      t.io.inWindow.poke(false.B)
      offer(c, 0)
      for (_ <- 0 until 12) {
        t.io.cpuRun.expect(0.U)
        t.io.cpuStart.expect(true.B)
        t.clock.step()
      }
      offer(d, 64)
      for (i <- 0 until 8) {
        t.io.cpuRun.expect(i.U)
        t.io.cpuStart.expect(true.B)
        t.clock.step()
      }
      t.io.inWindow.poke(true.B)
      t.io.cpuRun.expect(8.U)
      t.io.forced.expect(false.B)
      t.io.cpuStart.expect(true.B)
      t.clock.step()
      t.io.cpuRun.expect(0.U)
      c.ar.valid.poke(false.B)
      t.io.dmaStart.expect(true.B)
      t.io.forced.expect(false.B)
      t.clock.step()
      d.ar.valid.poke(false.B)
      d.r.valid.expect(true.B)
      t.clock.step()
    }
  }

  // Each next address must handshake on the previous response edge.
  // Exercise the whole-burst path here. Task 4 adds the FragSeq path.
  private val rows = scala.collection.mutable.ArrayBuffer.empty[String]
  override protected def afterAll(): Unit = {
    try {
      if (rows.size == 640) {
        val root = java.nio.file.Paths.get(sys.props.getOrElse("mycpu.root", "."))
        val folder = root.resolve("results/qos/verify")
        java.nio.file.Files.createDirectories(folder)
        val header = "H,w,pair,B,expected_cycle,observed_cycle,idle_cycles"
        java.nio.file.Files.writeString(folder.resolve("timing-port.csv"),
          (header +: rows).mkString("", "\n", "\n"))
      }
    } finally super.afterAll()
  }

  for (h <- Seq(0, 1, 2, 4, 15); w <- Seq(0, 1)) {
    it should s"check continuous V1 DMA timing H=$h w=$w" in {
      simulate(new QosPortRamHarness("v1", h, w)) { t =>
        val d = t.io.dma
        init(t.io.cpu, false)
        init(d, true)
        t.io.inWindow.poke(false.B)
        var cycle = 0
        def step(): Unit = {
          t.clock.step()
          cycle += 1
        }
        for (n <- 1 to 16) {
          val expected = h + n * (1 + w)
          var previous = ""
          var lastEdge = cycle
          for (op <- Seq("W", "W", "R", "R", "W")) {
            val start = cycle
            val write = op == "W"
            if (write) {
              store(d, 0, 1, n)
              d.aw.ready.expect(true.B)
              d.w.ready.expect(true.B)
            } else {
              offer(d, 0, n)
              d.ar.ready.expect(true.B)
            }
            t.io.dmaStart.expect(true.B)
            step()
            d.aw.valid.poke(false.B)
            d.ar.valid.poke(false.B)
            var sent = if (write) 1 else 0
            var received = 0
            var complete = false
            while (!complete && cycle - start <= expected + 1) {
              val age = cycle - start
              val send = write && sent < n
              d.w.valid.poke(send.B)
              if (send) {
                d.w.bits.data.poke((sent + 1).U)
                d.w.bits.last.poke((sent + 1 == n).B)
                d.w.ready.expect((age > h).B)
                if (d.w.ready.peek().litToBoolean) sent += 1
              }
              val readBeat = !write && age == h + (received + 1) * (1 + w)
              d.r.valid.expect(readBeat.B)
              if (readBeat) {
                received += 1
                d.r.bits.data.expect(received.U)
                d.r.bits.resp.expect(0.U)
                d.r.bits.last.expect((received == n).B)
              }
              if (d.b.valid.peek().litToBoolean) {
                assert(write && sent == n)
                d.b.bits.resp.expect(0.U)
                complete = true
              } else if (received == n) complete = true
              if (!complete) step()
            }
            val observed = cycle - start
            assert(complete && observed == expected && start == lastEdge)
            if (previous.nonEmpty) {
              rows += s"$h,$w,$previous$op,$n,$expected,$observed,${start - lastEdge}"
            }
            previous = op
            lastEdge = cycle
          }
        }
        step()
      }
    }
  }
}
