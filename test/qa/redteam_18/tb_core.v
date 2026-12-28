// Directed checks of the core against SEMANTICS; T selects one. CORE, PCW per kind.
`default_nettype none
module tb;
  reg clk=0, rst_n=0; always #5 clk=~clk;
  reg [15:0] mem[0:511]; reg [15:0] rd=0;
  wire [`PCW-1:0] fa; reg [23:0] level=0, level2=0; reg [23:0] l1=0;
  wire pv; wire [2:0] pop_; wire [4:0] pp; wire [7:0] pd; wire [1:0] ip, op, running, halted, blocked;
  reg run_we=0; reg [1:0] run_val=0, hrst=0, pcwe=0; wire ret, tid; wire [15:0] ir; wire [7:0] owd;
  always @(posedge clk) begin rd <= mem[fa]; l1 <= level; level2 <= l1; end
  `CORE dut(.clk(clk),.rst_n(rst_n),.fetch_addr(fa),.imem_rdata(rd),.fetch_ok(1'b1),.level(level),.level2(level2),
    .pin_valid(pv),.pin_op(pop_),.pin_pin(pp),.pin_data(pd),.inbox_rdata(16'd0),.inbox_empty(2'b11),.inbox_full(2'b00),.inbox_pop(ip),
    .outbox_wdata(owd),.outbox_push(op),.outbox_full(2'b00),.outbox_empty(2'b11),.host_run_we(run_we),.host_run_val(run_val),.host_rst(hrst),
    .host_pc_we(pcwe),.host_pc_val(8'd0),
`ifdef HAS_HI
    .host_pc_hi(1'b0),
`endif
    .running(running),.halted(halted),.blocked(blocked),.cap_active(1'b0),.rep_active(1'b0),
    .ser_tx_full(1'b0),.ser_tx_idle(1'b1),.ser_rx_valid(1'b0),.ser_rx_end(1'b0),.ser_rd_st(16'd0),.ser_rd_rx(16'd0),
    .dbg_retire(ret),.dbg_tid(tid),.dbg_ir(ir));
  integer i, bad=0, c=0, a=-1, b=-1, n=0; always @(posedge clk) if (rst_n) c<=c+1;
  task fail(input [8*60-1:0] s); begin bad=bad+1; $display("  cycle %0d: %0s", c, s); end endtask
  task go(input [1:0] v); begin @(negedge clk); run_we=1; run_val=v; @(negedge clk); run_we=0; end endtask
  localparam NOP=16'hF000, HALT=16'hF100, SET18=16'hC012, WT1=16'hC700, PUSH=16'hE000, BRA_SELF=16'h90FF;
  initial begin
    for(i=0;i<512;i=i+1) mem[i]=NOP;
    case(`T)
    1: begin mem[0]=WT1; mem[1]=SET18; mem[2]=HALT; end                       // 2.2, 7.2
    2: begin mem[0]=SET18; mem[1]=HALT; end                                   // 3.2: soft reset, PC stands
    3: begin mem[0]=HALT; end                                                 // 9: HALT, other untouched
    5: begin mem[0]=16'hA800; mem[1]=16'h90FE; mem[2]=HALT; mem[0]=16'hA801; end // BP1 0,+1 / BRA 0
    6: begin mem[0]={4'h9,3'd7,1'b0,8'd3}; mem[1]=HALT; mem[4]=SET18; mem[5]=HALT; end // 6.2: BDR with NOW=DEADLINE
    8: begin mem[0]=PUSH; mem[1]=HALT; end                                    // 7.3 PUSH by thread 1
    endcase
    repeat(3) @(negedge clk);
    rst_n=1; #1;
    if (`T==7) begin if (dut.cyc!==16'd0) fail("CYC is not 0 in cycle 0 (1, 3.1)"); if (dut.now[0]!==16'd0) fail("NOW is not 0 after reset (3.1, 6.2)"); end
    if (`T==4) begin repeat(6) begin if (running!==2'b00) fail("a thread runs after reset, no RUN write (3.1)"); @(negedge clk); #1; end end
    if (`T==1) begin go(2'b01); repeat(7) @(negedge clk); level[0]=1; #1;
      repeat(12) begin if (ret && tid==0 && ir==WT1 && a<0) a=c; if (pv && b<0) b=c; @(negedge clk); #1; end
      $display("  WT1 completes in cycle %0d, SET in cycle %0d", a, b); if (b!=a+2) fail("the instruction after the wait is not in the next slot (2.2)"); end
    if (`T==2) begin go(2'b01); #1; while(!(ret && ir==SET18)) begin @(negedge clk); #1; end a=c; hrst=2'b01; @(negedge clk); hrst=0; #1;
      repeat(6) begin if (pv) n=n+1; @(negedge clk); #1; end if (n!=0) fail("SET executed again after a soft reset in its slot (3.2)"); end
    if (`T==3) begin go(2'b01); repeat(8) begin #1 if (running[1]) fail("thread 1 runs, nobody started it (2.3, 9)"); @(negedge clk); end end
    if (`T==5) begin level=0; go(2'b01); repeat(7) @(negedge clk); #1; while(tid!=0 || ir!=16'h90FE) begin @(negedge clk); #1; end
      @(negedge clk); level[0]=1; #1; while(!(ret && tid==0 && ir==16'hA801)) begin @(negedge clk); #1; end a=c; @(negedge clk); @(negedge clk); #1;
      if (ir!==HALT) fail("BP1 not taken in the slot in which level = 1 (5.2)"); end
    if (`T==6) begin go(2'b01); repeat(10) begin #1 if (pv) n=n+1; @(negedge clk); end if (n!=1) fail("BDR not taken with NOW = DEADLINE (6.2)"); end
    if (`T==8) begin go(2'b10); repeat(8) begin #1 if (op[1]) n=n+1; @(negedge clk); end if (n!=1) fail("PUSH of thread 1 completed, pushes seen is not 1 (7.3)"); end
    $display("%s", bad ? "VIOLATION" : "OK"); $finish(0);
  end
endmodule
