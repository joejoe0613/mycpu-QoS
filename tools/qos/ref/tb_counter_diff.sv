// SPDX-License-Identifier: MIT
// Drive the pinned counter and the emitted Chisel RTL from identical inputs.
`timescale 1ns/1ps
module tb_counter_diff #(
  parameter int PW = 8,
  parameter int BW = 8
);
  bit clock, reset, enable, period_abort, ax_happening;
  bit [6:0] ax_bytes;
  bit [PW-1:0] period;
  bit [BW-1:0] budget;
  wire [PW-1:0] ref_period, dut_period;
  wire [BW-1:0] ref_left, dut_left;
  wire ref_spent, dut_spent;

  ax_rt_unit_counter #(.PeriodWidth(PW), .BudgetWidth(BW), .ax_bytes_t(logic [6:0]))
  upstream (
    .clk_i(clock), .rst_ni(!reset), .enable_i(enable), .period_abort_i(period_abort),
    .ax_happening_i(ax_happening), .ax_bytes_i(ax_bytes), .period_i(period),
    .budget_i(budget), .period_left_o(ref_period), .budget_left_o(ref_left),
    .budget_spent_o(ref_spent)
  );
  RtCounter dut (
    .clock(clock), .reset(reset), .io_enable(enable), .io_periodAbort(period_abort),
    .io_axHappening(ax_happening), .io_axBytes(ax_bytes), .io_period(period),
    .io_budget(budget), .io_periodLeft(dut_period), .io_budgetLeft(dut_left),
    .io_spent(dut_spent)
  );

  int checks = 0;
  task automatic tick(input bit rst, en, abort_req, event_ax,
                      input bit [6:0] bytes_in, input bit [PW-1:0] p,
                      input bit [BW-1:0] b);
    reset = rst;
    enable = en;
    period_abort = abort_req;
    ax_happening = event_ax;
    ax_bytes = bytes_in;
    period = p;
    budget = b;
    #5 clock = 1;
    #1;
    if ({dut_period,dut_left,dut_spent} !== {ref_period,ref_left,ref_spent})
      $fatal(1,"cycle %0d ref=%0d/%0d/%b dut=%0d/%0d/%b",
             checks,ref_period,ref_left,ref_spent,dut_period,dut_left,dut_spent);
    checks++;
    #4 clock = 0;
  endtask

  bit [31:0] state_word = 32'h4b2026ab;
  initial begin
    if ($test$plusargs("wave")) begin
      $dumpfile("counter.vcd");
      $dumpvars(0,tb_counter_diff);
    end
    tick(1,0,0,0, 0,3,24);
    tick(0,0,0,0, 0,3,24);
    tick(0,1,0,1,16,3,24);
    tick(0,1,0,1,16,3,24);
    tick(0,1,0,1, 4,3,24);
    tick(0,1,0,1,16,3,32);
    tick(0,1,0,1,32,3,32);
    tick(0,1,0,1, 4,3,32);
    tick(0,1,0,0, 0,3,32);
    tick(0,1,0,1,16,3,64);
    tick(0,1,0,0,16,3,64);
    tick(0,0,0,1,16,3,64);
    tick(0,1,1,1,16,5,96);
    tick(0,0,1,1, 4,1,96);
    tick(0,1,0,1, 8,1,96);
    tick(0,1,1,1,16,5,96);
    tick(0,1,0,1,64,5,96);
    if (!$test$plusargs("wave")) begin
      tick(1,1,1,1,64,'1,'1);
      tick(0,1,0,1,64,'1,'1);
      tick(0,1,0,1,64,'1,'1);
      tick(1,0,0,0,0,0,0);
      // Reproducible across simulators. Short periods exercise repeated reloads.
      repeat (10000) begin
        state_word ^= state_word << 13;
        state_word ^= state_word >> 17;
        state_word ^= state_word << 5;
        tick(state_word[15:8] == 0, state_word[0], &state_word[4:1], state_word[5],
             {({1'b0,state_word[19:16]} + 5'd1), 2'b00}, PW'(state_word[24:20]),
             state_word[6] ? BW'(state_word[31:25]) : BW'(state_word));
      end
    end
    $display("PASS RtCounter PW=%0d BW=%0d cycles=%0d",PW,BW,checks);
    $finish;
  end
endmodule
