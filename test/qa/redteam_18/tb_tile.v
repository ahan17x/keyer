// Directed checks at the tile, driven only through its pins (host SPI); T selects one.
`default_nettype none
module tb;
  reg clk=0, rst_n=0; always #5 clk=~clk;
  reg sck=0, mosi=0, csn=1; wire [7:0] uo, uio_out, uio_oe;
  `TILE dut(.ui_in({5'd0,csn,mosi,sck}),.uo_out(uo),.uio_in(8'd0),.uio_out(uio_out),.uio_oe(uio_oe),.ena(1'b1),.clk(clk),.rst_n(rst_n));
  integer bad=0, i, n=0, hits=0;
  task byte_(input [7:0] b); begin for(i=7;i>=0;i=i-1) begin mosi=b[i]; repeat(5) @(negedge clk); sck=1; repeat(5) @(negedge clk); sck=0; end repeat(5) @(negedge clk); end endtask
  task w1(input [6:0] r, input [7:0] b0); begin csn=0; repeat(5) @(negedge clk); byte_({1'b1,r}); byte_(b0); csn=1; repeat(12) @(negedge clk); end endtask
  task w2(input [6:0] r, input [7:0] b0, input [7:0] b1); begin csn=0; repeat(5) @(negedge clk); byte_({1'b1,r}); byte_(b0); byte_(b1); csn=1; repeat(12) @(negedge clk); end endtask
  task w3(input [6:0] r, input [7:0] b0, input [7:0] b1, input [7:0] b2); begin csn=0; repeat(5) @(negedge clk); byte_({1'b1,r}); byte_(b0); byte_(b1); byte_(b2); csn=1; repeat(12) @(negedge clk); end endtask
  task poke(input [7:0] a, input [15:0] w); begin w1(7'h04,a); w2(7'h05,w[7:0],w[15:8]); end endtask
  task chk(input ok, input [8*80-1:0] s); if (!ok) begin bad=bad+1; if (bad<4) $display("  %0s", s); end endtask
  // monitor for T=5: a committed SET/CLR of pin 20 (replay drives pins 0-3 only) lands in the next cycle
  reg m=0, mv=0, mr=0;
  always @(posedge clk) begin
    if (m && `T==5) begin n=n+1; if (mr) hits=hits+1;
      if (dut.uo_fw[4]!==mv) begin bad=bad+1; if (bad<3) $display("  SET/CLR 20 committed, pin 20 did not change in the next cycle; a replay write of pins 0-3 was in the same cycle: %b (5.3)", mr); end end
    m  <= rst_n && dut.dbg_retire && (dut.dbg_ir==16'hC014 || dut.dbg_ir==16'hC114); mv <= dut.dbg_ir==16'hC014; mr <= dut.rep_valid; end
  // T=9: watch FIFO level at a blocked PUSH
  integer blk=-1; always @(posedge clk) if (`T==9 && dut.running[0] && !dut.dbg_tid && dut.fetch_ok && dut.dbg_ir==16'hE000 && !dut.dbg_retire && blk<0) blk = dut.outbox_count[0];
  initial begin
    repeat(4) @(negedge clk); rst_n=1; repeat(8) @(negedge clk);
    case(`T)
    1: begin poke(0,16'h90FF); w1(7'h00,8'h01); chk(dut.running===2'b01, "CTRL = 0x01: running is not 01 (10.3)"); end
    2: begin poke(0,16'hF500); poke(1,16'hF100); w1(7'h00,8'h01); chk(dut.u_core.fc[0]===1, "setup"); w1(7'h00,8'h04);
             chk(dut.u_core.fc[0]===0, "CTRL = 0x04 (RST0): C of thread 0 is not cleared (3.2, 10.3)"); end
    3: begin w1(7'h02,8'h05); chk(dut.u_core.pc[0]==5 && dut.u_core.pc[1]==0, "PC0 write of 5: PC[0], PC[1] are not 5, 0 (10.3)"); end
    4: begin poke(0,16'hE000); poke(1,16'hF100); w1(7'h00,8'h01);
             chk(dut.outbox_count[0]==1 && dut.outbox_count[1]==0, "PUSH by thread 0: the byte is not in outbox 0 (7.3)"); end
    5: begin poke(0,16'hC014); poke(1,16'hC114); poke(2,16'hC014); poke(3,16'hC114); poke(4,16'h90FB);
             for (n=0;n<24;n=n+1) poke(8'h40+n, {12'd3, n[3:0]}); n=0;
             w1(7'h14,8'hF0); w2(7'h15,8'h40,8'd24); w1(7'h00,8'h01); w1(7'h11,8'h04); repeat(200) @(negedge clk);
             $display("  %0d SET/CLR 20 checked, %0d with a replay write of another pin in the same cycle", n, hits); chk(hits>0, "no coincidence"); end
    6: begin poke(0,16'hF500); poke(1,16'hF100); w1(7'h00,8'h01); chk(dut.u_core.fc[0]===1, "setup"); w1(7'h0E,8'h01);
             chk(dut.u_core.fc[0]===1, "FIFOCLR = 1 (inbox 0) also cleared C of thread 0: a soft reset (10.3)"); end
    7: begin poke(0,16'h90FF); w3(7'h00,8'h01,8'h00,8'h00); chk(dut.running===2'b01, "CTRL bytes 01 00 00: further bytes not ignored, thread 0 stopped (10.3)"); end
    9: begin poke(0,16'hE000); poke(1,16'h90FE); w1(7'h00,8'h01); repeat(100) @(negedge clk); chk(blk==16, "PUSH blocks with the outbox below 16 entries (7.3, 8)"); $display("  PUSH first blocked at occupancy %0d", blk); end
    endcase
    $display("%s", bad ? "VIOLATION" : "OK"); $finish(0);
  end
endmodule
