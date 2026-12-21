`default_nettype none
`timescale 1ns / 1ps
// Pair 4 (docs/outside_cores.md): the OpenCores i2cSlave (freecores/
// i2cslave, Steve Fielding; address 0x3C, registers 0 to 3 written by the
// controller, 4 to 7 inputs) and Keyer's fw/i2c_master.s on tile 0 (SCL
// uio2, SDA uio3, open drain). SDA is a pulled-up net (tri1) that the
// core (its inout drives 0 or Z) and Keyer (0 when its uio output enable
// is set and its output is 0) pull low: the AND of the two drives. SCL is
// Keyer's drive alone (the core only reads it). Both at 50 MHz.
module top_4_i2cs_fielding ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  tri1 sda;
  assign sda = k_drv[3] ? 1'bz : 1'b0;
  wire scl = k_drv[2];
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  wire [7:0] reg0, reg1, reg2, reg3;
  reg  [7:0] reg4, reg5, reg6, reg7;

  i2cSlave core (
      .clk(clk), .rst(!core_rst_n), .sda(sda), .scl(scl),
      .myReg0(reg0), .myReg1(reg1), .myReg2(reg2), .myReg3(reg3),
      .myReg4(reg4), .myReg5(reg5), .myReg6(reg6), .myReg7(reg7));
endmodule
