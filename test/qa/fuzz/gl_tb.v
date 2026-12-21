// QA fuzz farm, gate level: the hardened netlist (tt_submission of a gds
// run) on a stimulus file, pads out, as harness.cpp does for the RTL.
// Stimulus: 3 bytes per cycle {bit0 rst_n, bit1 ena}, ui_in, uio_ext.
// Output: one line per cycle, uo_out uio_out uio_oe in hex (x for X),
// sampled during the cycle with that cycle's inputs applied.
// Usage: vvp gl_sim +stim=FILE +out=FILE
`timescale 1ns / 1ps
module gl_tb;
  reg clk = 1'b0, rst_n = 1'b0, ena = 1'b1;
  reg [7:0] ui_in = 8'h04, uio_ext = 8'hFF;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);
  tt_um_ahan17x_keyer dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
                           .uio_oe(uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));
  integer fi, fo, f, u, e;
  reg [1023:0] sname, oname;
  initial begin
    if (!$value$plusargs("stim=%s", sname) || !$value$plusargs("out=%s", oname)) begin
      $display("usage: +stim=FILE +out=FILE"); $finish;
    end
    fi = $fopen(sname, "rb");
    fo = $fopen(oname, "w");
    f = $fgetc(fi);
    while (f != -1) begin
      u = $fgetc(fi);
      e = $fgetc(fi);
      rst_n = f[0];
      ena = f[1];
      ui_in = u[7:0];
      uio_ext = e[7:0];
      #8;
      $fwrite(fo, "%h %h %h\n", uo_out, uio_out, uio_oe);
      #2 clk = 1'b1;
      #10 clk = 1'b0;
      f = $fgetc(fi);
    end
    $fclose(fo);
    $finish;
  end
endmodule
