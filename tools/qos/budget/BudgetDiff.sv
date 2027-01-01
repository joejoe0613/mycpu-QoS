// SPDX-License-Identifier: MIT
// Replay each transaction once per implementation, with independent stalls.
`include "axi/typedef.svh"
module BudgetDiff (
  input logic clock, reset, use_ref, wr, av, wv, wl, br, rr, dar, dwr, drvalid, drlast, dbvalid,
  input logic [31:0] addr, wd, drdata,
  input logic [3:0] ws, lim, cache,
  input logic [7:0] len,
  output logic a_ready, w_ready, bv, rv, rl, dv, dwv, dwl, drr, dbr, debit, blocked,
  output logic [31:0] rd, da, dwd,
  output logic [3:0] dws,
  output logic [7:0] dl,
  output logic [1:0] rb, bb
);
  typedef logic [31:0] addr_t;
  typedef logic [31:0] data_t;
  typedef logic [3:0] strb_t;
  typedef logic [1:0] id_t;
  typedef logic [0:0] user_t;
  `AXI_TYPEDEF_ALL(axi, addr_t, id_t, data_t, strb_t, user_t)
  axi_req_t up, dn, ref_dn, dut_dn;
  axi_resp_t ur, dr, ref_ur, dut_ur;
  always_comb begin
    up='0; dr='0;
    up.aw_valid=av && wr && use_ref; up.ar_valid=av && !wr && use_ref;
    up.aw.addr=addr; up.aw.len=len; up.aw.cache=cache; up.aw.size=2; up.aw.burst=1;
    up.ar.addr=addr; up.ar.len=len; up.ar.cache=cache; up.ar.size=2; up.ar.burst=1;
    up.w_valid=wv && use_ref; up.w.data=wd; up.w.strb=ws; up.w.last=wl;
    up.r_ready=rr; up.b_ready=br;
    dr.aw_ready=dar; dr.ar_ready=dar; dr.w_ready=dwr;
    dr.b_valid=dbvalid && use_ref;
    dr.r_valid=drvalid && use_ref; dr.r.data=drdata; dr.r.last=drlast;
  end
  axi_gran_burst_splitter #(
    .MaxReadTxns(4), .MaxWriteTxns(4), .CutPath(0), .DisableChecks(0),
    .AddrWidth(32), .DataWidth(32), .IdWidth(2), .UserWidth(1),
    .axi_req_t(axi_req_t), .axi_resp_t(axi_resp_t),
    .axi_aw_chan_t(axi_aw_chan_t), .axi_w_chan_t(axi_w_chan_t),
    .axi_b_chan_t(axi_b_chan_t), .axi_ar_chan_t(axi_ar_chan_t),
    .axi_r_chan_t(axi_r_chan_t)
  ) splitter (.clk_i(clock), .rst_ni(!reset), .len_limit_i({4'b0,lim}),
    .slv_req_i(up), .slv_resp_o(ref_ur), .mst_req_o(ref_dn), .mst_resp_i(dr));

  wire [31:0] left [2], gold [2];
  wire [15:0] ticks [2], period_left [2];
  wire spent [2], empty_ref [2], fire [2], paid [2];
  wire [6:0] bytes;
  BudgetGate gate(
    .clock, .reset, .io_lenLimit(lim), .io_mtime('0),
    .io_active_enable(1'b0), .io_active_period(17'd256),
    .io_active_start('0), .io_active_length('0), .io_active_latMax('0), .io_active_guard('0),
    .io_active_readEnable(1'b1), .io_active_writeEnable(1'b1),
    .io_active_budgetR(32'd100), .io_active_budgetW(32'd132),
    .io_leftR(left[0]), .io_leftW(left[1]), .io_ticksR(ticks[0]), .io_ticksW(ticks[1]),
    .io_spentR(spent[0]), .io_spentW(spent[1]), .io_acceptedR(fire[0]), .io_acceptedW(fire[1]),
    .io_bytes(bytes), .io_debitR(paid[0]), .io_debitW(paid[1]), .io_blocked(blocked),
    .io_done(), .io_need(),
    .io_up_aw_valid(av && wr && !use_ref), .io_up_aw_ready(dut_ur.aw_ready),
    .io_up_aw_bits_addr(addr), .io_up_aw_bits_len(len), .io_up_aw_bits_cache(cache),
    .io_up_aw_bits_size(3'd2), .io_up_aw_bits_burst(2'd1), .io_up_aw_bits_id('0),
    .io_up_ar_valid(av && !wr && !use_ref), .io_up_ar_ready(dut_ur.ar_ready),
    .io_up_ar_bits_addr(addr), .io_up_ar_bits_len(len), .io_up_ar_bits_cache(cache),
    .io_up_ar_bits_size(3'd2), .io_up_ar_bits_burst(2'd1), .io_up_ar_bits_id('0),
    .io_up_w_valid(wv && !use_ref), .io_up_w_ready(dut_ur.w_ready),
    .io_up_w_bits_data(wd), .io_up_w_bits_strb(ws), .io_up_w_bits_last(wl),
    .io_up_b_valid(dut_ur.b_valid), .io_up_b_ready(br),
    .io_up_b_bits_id(dut_ur.b.id[0]), .io_up_b_bits_resp(dut_ur.b.resp),
    .io_up_r_valid(dut_ur.r_valid), .io_up_r_ready(rr), .io_up_r_bits_id(dut_ur.r.id[0]),
    .io_up_r_bits_resp(dut_ur.r.resp), .io_up_r_bits_data(dut_ur.r.data), .io_up_r_bits_last(dut_ur.r.last),
    .io_down_aw_valid(dut_dn.aw_valid), .io_down_aw_ready(dar),
    .io_down_aw_bits_addr(dut_dn.aw.addr), .io_down_aw_bits_len(dut_dn.aw.len),
    .io_down_aw_bits_cache(dut_dn.aw.cache), .io_down_aw_bits_id(dut_dn.aw.id[0]),
    .io_down_aw_bits_size(dut_dn.aw.size), .io_down_aw_bits_burst(dut_dn.aw.burst),
    .io_down_ar_valid(dut_dn.ar_valid), .io_down_ar_ready(dar),
    .io_down_ar_bits_addr(dut_dn.ar.addr), .io_down_ar_bits_len(dut_dn.ar.len),
    .io_down_ar_bits_cache(dut_dn.ar.cache), .io_down_ar_bits_id(dut_dn.ar.id[0]),
    .io_down_ar_bits_size(dut_dn.ar.size), .io_down_ar_bits_burst(dut_dn.ar.burst),
    .io_down_w_valid(dut_dn.w_valid), .io_down_w_ready(dwr),
    .io_down_w_bits_data(dut_dn.w.data), .io_down_w_bits_strb(dut_dn.w.strb), .io_down_w_bits_last(dut_dn.w.last),
    .io_down_b_valid(dbvalid && !use_ref), .io_down_b_ready(dut_dn.b_ready),
    .io_down_b_bits_id('0), .io_down_b_bits_resp('0),
    .io_down_r_valid(drvalid && !use_ref), .io_down_r_ready(dut_dn.r_ready),
    .io_down_r_bits_data(drdata), .io_down_r_bits_last(drlast),
    .io_down_r_bits_id('0), .io_down_r_bits_resp('0)
  );
  assign dut_dn.aw.id[1]=0;
  assign dut_dn.ar.id[1]=0;
  assign dut_ur.r.id[1]=0;
  assign dut_ur.b.id[1]=0;
  for (genvar k=0;k<2;k++) begin : counters
    ax_rt_unit_counter #(.PeriodWidth(16), .BudgetWidth(32), .ax_bytes_t(logic [6:0])) ref_ctr (
      .clk_i(clock), .rst_ni(!reset), .enable_i(1'b1), .period_abort_i(1'b0),
      .ax_happening_i(fire[k]), .ax_bytes_i(bytes), .period_i(16'd255),
      .budget_i(k==0 ? 32'd100 : 32'd132), .period_left_o(period_left[k]),
      .budget_left_o(gold[k]), .budget_spent_o(empty_ref[k]));
    always @(posedge clock) if (!reset) begin
      assert ({left[k],ticks[k],spent[k]} == {gold[k],period_left[k],empty_ref[k]});
      assert (paid[k] == (fire[k] && !empty_ref[k] && period_left[k]!=0));
    end
  end
  assign debit=paid[0] || paid[1];
  assign dn=use_ref ? ref_dn : dut_dn;
  assign ur=use_ref ? ref_ur : dut_ur;
  assign a_ready=wr ? ur.aw_ready : ur.ar_ready;
  assign w_ready=ur.w_ready;
  assign bv=ur.b_valid; assign bb=ur.b.resp;
  assign rv=ur.r_valid; assign rb=ur.r.resp; assign rd=ur.r.data; assign rl=ur.r.last;
  assign dv=wr ? dn.aw_valid : dn.ar_valid;
  assign da=wr ? dn.aw.addr : dn.ar.addr;
  assign dl=wr ? dn.aw.len : dn.ar.len;
  assign dwv=dn.w_valid; assign dwd=dn.w.data; assign dws=dn.w.strb; assign dwl=dn.w.last;
  assign drr=dn.r_ready; assign dbr=dn.b_ready;
  always @(posedge clock) if (!reset) begin
    assert (!(wr ? (dn.ar_valid || rv) : (dn.aw_valid || dwv || bv)));
    if (dn.aw_valid && dar) assert ({dn.aw.id,dn.aw.cache,dn.aw.size,dn.aw.burst}=={2'b0,cache,3'd2,2'd1});
    if (dn.ar_valid && dar) assert ({dn.ar.id,dn.ar.cache,dn.ar.size,dn.ar.burst}=={2'b0,cache,3'd2,2'd1});
    if (rv) assert (ur.r.id==0);
    if (bv) assert (ur.b.id==0);
    if (!use_ref) begin
      assert ((fire[0] || fire[1]) == (dv && dar));
      if (dv && dar) assert (bytes == 4*(dl+1));
    end
  end
endmodule
