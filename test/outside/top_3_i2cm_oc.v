`default_nettype none
`timescale 1ns / 1ps
// Pair 3 (docs/outside_cores.md): the OpenCores I2C controller
// (freecores/i2c, i2c_master_top, Richard Herveille; Wishbone, 8-bit) and
// Keyer's fw/i2c_slave.s on tile 0 (SCL uio2, SDA uio3, open drain). The
// core drives a line low when its *_padoen_o (active low) is 0 (its
// *_pad_o is always 0). Each line is the AND of every side's drive,
// released to 1 as by a pull-up. Both at 50 MHz.
module top_3_i2cm_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire scl_o, scl_oen, sda_o, sda_oen;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire scl = k_drv[2] & (scl_oen | scl_o);
  wire sda = k_drv[3] & (sda_oen | sda_o);
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [2:0] wb_adr;
  reg  [7:0] wb_dat_w;
  wire [7:0] wb_dat_r;
  reg        wb_we, wb_stb, wb_cyc;
  wire       wb_ack, wb_inta;

  // arst_i held inactive (ARST_LVL 1: active high); wb_rst_i is the reset
  i2c_master_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n), .arst_i(1'b0),
      .wb_adr_i(wb_adr), .wb_dat_i(wb_dat_w), .wb_dat_o(wb_dat_r), .wb_we_i(wb_we),
      .wb_stb_i(wb_stb), .wb_cyc_i(wb_cyc), .wb_ack_o(wb_ack), .wb_inta_o(wb_inta),
      .scl_pad_i(scl), .scl_pad_o(scl_o), .scl_padoen_o(scl_oen),
      .sda_pad_i(sda), .sda_pad_o(sda_o), .sda_padoen_o(sda_oen));
endmodule
