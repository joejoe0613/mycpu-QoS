// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import chisel3._
import mycpu.soc.Axi4LiteIO

/** Passive probes for the simulation harness. CPU issue precedes the crossbar.
  * DMA addresses are sampled downstream of fragmentation.
  */
class QosTrace extends Bundle {
  val time = UInt(64.W)
  val window, busy, forced = Bool()
  val cv, cw, cf, cr, cb = Bool()
  val ca, cd, rd = UInt(32.W)
  val cs = UInt(4.W)
  val dv, dw, df, dr, last, db, wf = Bool()
  val da, wd, data = UInt(32.W)
  val len = UInt(8.W)
  val strb = UInt(4.W)

  def observe(c: Axi4LiteIO, port: QosPort, now: UInt, active: Bool): Unit = {
    val p = port.io
    val d = p.dma
    time := now
    window := p.inWindow
    busy := active
    forced := p.forced
    cv := c.ar.valid || c.aw.valid
    cw := c.aw.valid
    cf := c.ar.fire || c.aw.fire
    ca := Mux(c.aw.valid, c.aw.bits.addr, c.ar.bits.addr)
    cd := c.w.bits.data
    cs := c.w.bits.strb
    cr := c.r.fire
    cb := c.b.fire
    rd := c.r.bits.data
    dv := d.ar.valid || d.aw.valid
    dw := d.aw.valid
    df := d.ar.fire || d.aw.fire
    val ax = Mux(d.aw.valid, d.aw.bits, d.ar.bits)
    da := ax.addr
    len := ax.len
    dr := d.r.fire
    last := d.r.bits.last
    data := d.r.bits.data
    db := d.b.fire
    wf := d.w.fire
    wd := d.w.bits.data
    strb := d.w.bits.strb
  }
}
