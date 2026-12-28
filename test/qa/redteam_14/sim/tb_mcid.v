`timescale 1ns/1ps
// Reads the front end's MCID register (0x73) over SPI: two data bytes
// (N, then the front-end version), and reports MISO (uo_out[0]) idle after
// reset. ui_in[4:3] are held at QA_UI43 (default 0).
`ifndef QA_UI43
`define QA_UI43 2'b00
`endif
module tb;
  reg clk = 0, rst_n = 0;
  reg sck = 0, mosi = 0, csn = 1;
  wire [7:0] ui_in = {3'b000, `QA_UI43, csn, mosi, sck};
  wire [7:0] uo_out, uio_out, uio_oe;
  tt_um_ahan17x_keyer
`ifndef GL
    #(.NCORES(3), .MEM512(8'h01))
`endif
    dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(8'h00), .uio_out(uio_out), .uio_oe(uio_oe),
         .ena(1'b1), .clk(clk), .rst_n(rst_n));
  always #10 clk = ~clk;
  task half; begin repeat (6) @(negedge clk); end endtask
  reg [7:0] rx;
  integer i;
  task xfer(input [7:0] tx, output [7:0] r); begin
    for (i = 7; i >= 0; i = i - 1) begin
      mosi = tx[i]; half; sck = 1; r[i] = uo_out[0]; half; sck = 0;
    end
  end endtask
  reg [7:0] b0, b1;
  initial begin
    repeat (5) @(negedge clk); rst_n = 1; repeat (5) @(negedge clk);
    $display("MISO idle after reset: %b", uo_out[0]);
    csn = 0; half;
    xfer(8'h73, rx); xfer(8'h00, b0); xfer(8'h00, b1);
    half; csn = 1; repeat (10) @(negedge clk);
    $display("MCID read: byte0 %b (N)  byte1 %b (version)", b0, b1);
    $finish;
  end
endmodule
