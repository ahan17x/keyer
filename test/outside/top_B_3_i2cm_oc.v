`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 3 (docs/outside_cores.md section 2): pair 3's top (the
// OpenCores i2c_master_top, Keyer's fw/i2c_slave.s: SCL uio2, SDA uio3)
// with one of the core's two line drives entering Keyer on ui7: sel = 0
// its SDA drive, 1 its SCL drive (a drive is 1 when released: *_padoen_o
// or *_pad_o, as in Part A). The crossbar passes ui7 (PASS, tile 1's XOR)
// to uio4, and the uio4 pad is the core's contribution to that line's
// wired-AND; the other line is as in Part A.
// For the harness (partb.py): refpad = Keyer's SCL pad (uio2), raw = the
// core's drive on ui7, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_3_i2cm_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  reg sel;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire scl_o, scl_oen, sda_o, sda_oen;
  wire core_scl = scl_oen | scl_o;
  wire core_sda = sda_oen | sda_o;
  wire raw = sel ? core_scl : core_sda;
  wire copy = uio_oe[4] ? uio_out[4] : 1'b1;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire scl = k_drv[2] & (sel ? copy : core_scl);
  wire sda = k_drv[3] & (sel ? core_sda : copy);
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);
  wire [7:0] ui_k = {raw, ui_in[6:0]};
  wire refpad = scl;
  wire ksda = k_drv[3];                       // Keyer's own SDA drive
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [2:0] wb_adr;
  reg  [7:0] wb_dat_w;
  wire [7:0] wb_dat_r;
  reg        wb_we, wb_stb, wb_cyc;
  wire       wb_ack, wb_inta;

  i2c_master_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n), .arst_i(1'b0),
      .wb_adr_i(wb_adr), .wb_dat_i(wb_dat_w), .wb_dat_o(wb_dat_r), .wb_we_i(wb_we),
      .wb_stb_i(wb_stb), .wb_cyc_i(wb_cyc), .wb_ack_o(wb_ack), .wb_inta_o(wb_inta),
      .scl_pad_i(scl), .scl_pad_o(scl_o), .scl_padoen_o(scl_oen),
      .sda_pad_i(sda), .sda_pad_o(sda_o), .sda_padoen_o(sda_oen));
endmodule
