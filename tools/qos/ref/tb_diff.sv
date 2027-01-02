// SPDX-License-Identifier: MIT
// Lane 0 runs AXI-RT, lane 1 the Chisel port. Only the transaction is shared.
module tb_diff (
  input logic begin_txn,
  input logic clock,
  input logic reset,
  input logic wr,
  input logic av [0:1],
  input logic wv [0:1],
  input logic wl [0:1],
  input logic br [0:1],
  input logic rr [0:1],
  input logic dar [0:1],
  input logic dwr [0:1],
  input logic drvalid [0:1],
  input logic drlast [0:1],
  input logic dbvalid [0:1],
  input logic [31:0] addr,
  input logic [31:0] wd [0:1],
  input logic [31:0] drdata [0:1],
  input logic [3:0] ws [0:1],
  input logic [3:0] lim,
  input logic [3:0] cache,
  input logic [7:0] len,
  output logic a_ready [0:1],
  output logic w_ready [0:1],
  output logic bv [0:1],
  output logic rv [0:1],
  output logic rl [0:1],
  output logic dv [0:1],
  output logic dwv [0:1],
  output logic dwl [0:1],
  output logic drr [0:1],
  output logic dbr [0:1],
  output logic debit [0:1],
  output logic blocked [0:1],
  output logic [31:0] rd [0:1],
  output logic [31:0] da [0:1],
  output logic [31:0] dwd [0:1],
  output logic [3:0] dws [0:1],
  output logic [7:0] dl [0:1],
  output logic [1:0] rb [0:1],
  output logic [1:0] bb [0:1]
);
  for (genvar i=0; i<2; i++) begin : lanes
    BudgetDiff lane (
      .use_ref(i == 0),
      .clock(clock),
      .reset(reset),
      .wr(wr),
      .av(av[i]),
      .wv(wv[i]),
      .wl(wl[i]),
      .br(br[i]),
      .rr(rr[i]),
      .dar(dar[i]),
      .dwr(dwr[i]),
      .drvalid(drvalid[i]),
      .drlast(drlast[i]),
      .dbvalid(dbvalid[i]),
      .addr(addr),
      .wd(wd[i]),
      .drdata(drdata[i]),
      .ws(ws[i]),
      .lim(lim),
      .cache(cache),
      .len(len),
      .a_ready(a_ready[i]),
      .w_ready(w_ready[i]),
      .bv(bv[i]),
      .rv(rv[i]),
      .rl(rl[i]),
      .dv(dv[i]),
      .dwv(dwv[i]),
      .dwl(dwl[i]),
      .drr(drr[i]),
      .dbr(dbr[i]),
      .debit(debit[i]),
      .blocked(blocked[i]),
      .rd(rd[i]),
      .da(da[i]),
      .dwd(dwd[i]),
      .dws(dws[i]),
      .dl(dl[i]),
      .rb(rb[i]),
      .bb(bb[i])
    );
  end

  int unsigned hits [0:1023];
  int seed;
  string path;
  initial begin
    if (!$value$plusargs("seed=%d", seed)) $fatal(1, "missing seed");
    if (!$value$plusargs("coverage=%s", path)) $fatal(1, "missing coverage");
    for (int k=0; k<1024; k++) hits[k]=0;
  end
  logic [48:0] held;
  always @(posedge clock) if (!reset) begin
    if (begin_txn) begin
      assert (len<16 && (cache==0 || cache==2));
      held <= {addr,wr,cache,len,lim};
      hits[{lim,len[3:0],cache[1],wr}] <= hits[{lim,len[3:0],cache[1],wr}]+1;
    end else begin
      assert (held == {addr,wr,cache,len,lim});
    end
  end
  final begin
    int fd;
    fd=$fopen(path,"a");
    if (fd == 0) $fatal(1, "coverage open");
    for (int k=0; k<1024; k++)
      $fdisplay(fd,"%0d,%c,%0d,%0d,%0d,%0d",seed,k[0]?"W":"R",k&2,(k>>2)&15,k>>6,hits[k]);
    $fclose(fd);
  end
endmodule
