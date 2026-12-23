`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 4 (docs/outside_cores.md section 2): pair 4's top (the
// Fielding i2cSlave at 0x3C, Keyer's fw/i2c_master.s: SCL uio2, SDA uio3)
// with the core's SDA drive entering Keyer on ui7. The core's drive is its
// own internal sdaOut (read, not changed: its i2cSlave.v drives its inout
// sda low when sdaOut is 0). The crossbar passes ui7 (PASS, tile 1's XOR)
// to uio4, and the uio4 pad is the core's contribution to SDA's wired-AND,
// which Keyer reads. The core's inout reads the AND of its own drive and
// everything else on the line (Keyer and the copy): while its own drive is
// inverted on the copy it still reads its own drive, as a target that
// reads back the pin it drives would. SCL is Keyer's drive and the target
// side's, which is 1 except while hold_scl (B7) holds it low: the top's
// change for a hold longer than fault_at.s can make (its width is 16 bits:
// 1.3 ms at 50 MHz; Keyer's stretch timeout is 25 ms). No `sel`: the core
// never drives SCL.
// For the harness (partb.py): refpad = Keyer's SCL pad (uio2), raw = the
// core's SDA drive on ui7, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_4_i2cs_fielding ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  reg hold_scl;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire raw = core.sdaOut;
  wire copy = uio_oe[4] ? uio_out[4] : 1'b1;
  wire sda_wire = k_drv[3] & copy;           // what Keyer reads
  tri1 sda_core;                              // the core's inout
  assign sda_core = sda_wire ? 1'bz : 1'b0;
  wire scl = k_drv[2] & ~hold_scl;
  wire [7:0] line = {uio_ext[7:4], sda_wire, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);
  wire [7:0] ui_k = {raw, ui_in[6:0]};
  wire refpad = scl;
  wire sda = sda_wire;
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  wire [7:0] reg0, reg1, reg2, reg3;
  reg  [7:0] reg4, reg5, reg6, reg7;

  i2cSlave core (
      .clk(clk), .rst(!core_rst_n), .sda(sda_core), .scl(scl),
      .myReg0(reg0), .myReg1(reg1), .myReg2(reg2), .myReg3(reg3),
      .myReg4(reg4), .myReg5(reg5), .myReg6(reg6), .myReg7(reg7));
endmodule
