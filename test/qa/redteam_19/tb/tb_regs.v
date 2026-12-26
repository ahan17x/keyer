`timescale 1ns/1ps
// Reads the front end's registers over SPI and reports the MISO pad (uo_out[0]).
// UI43: ui_in[4:3]. Prints pad values too.
`ifndef UI43
`define UI43 2'b01
`endif
module tb;
  reg clk = 0, rst_n = 0, sck = 0, mosi = 0, csn = 1;
  wire [7:0] ui_in = {3'b000, `UI43, csn, mosi, sck};
  wire [7:0] uo_out, uio_out, uio_oe;
  tt_um_ahan17x_keyer
`ifndef GL
    #(.NCORES(3), .MEM512(8'h01))
`endif
    dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(8'h00), .uio_out(uio_out), .uio_oe(uio_oe),
         .ena(1'b1), .clk(clk), .rst_n(rst_n));
  always #10 clk = ~clk;
  task half; begin repeat (6) @(negedge clk); end endtask
  integer i, j, bad = 0;
  reg [7:0] r, rn;
  // any pad that is not 0 or 1 while out of reset, sampled every cycle
  always @(negedge clk) if (rst_n && (^{uo_out, uio_oe} === 1'bx)) bad = bad + 1;
  task xfer(input [7:0] tx); begin
    for (i = 7; i >= 0; i = i - 1) begin
      mosi = tx[i]; half; sck = 1; r[i] = uo_out[0];
`ifdef GL
      rn[i] = dut.uo_out[0];
`endif
      half; sck = 0;
    end
  end endtask
  task rd(input [7:0] a, input integer n); begin
    csn = 0; half; xfer(a); $write("  reg %h:", a);
    for (j = 0; j < n; j = j + 1) begin xfer(8'h01); $write(" %b", r); end
    
`ifdef GL
    $write("   net named uo_out[0], last byte %b", rn);
`endif
    $write("\n"); half; csn = 1; repeat (10) @(negedge clk);
  end endtask
  initial begin
    repeat (5) @(negedge clk); rst_n = 1; repeat (5) @(negedge clk);
    $display("  idle uo_out %b uio_oe %b", uo_out, uio_oe);
    rd(8'h73, 5); rd(8'h70, 2); rd(8'h71, 2); rd(8'h72, 3); rd(8'h75, 2);
    rd(8'h0F, 2);
    $display("  cycles with an x or z pad bit: %0d", bad);
`ifdef MACRO
    $display("  tile0 SRAM: A_BIST_EN %b A_BIST_ADDR %b A_DOUT %b", dut.\tile0.u_tile.u_imem.u_sram .A_BIST_EN, dut.\tile0.u_tile.u_imem.u_sram .A_BIST_ADDR, dut.\tile0.u_tile.u_imem.u_sram .A_DOUT);
`endif
    $finish;
  end
endmodule
