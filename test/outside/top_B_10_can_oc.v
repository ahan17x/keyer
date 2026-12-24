`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 10 (docs/outside_cores.md section 2): pair 10's top (the
// OpenCores can_top, Wishbone; Keyer's fw/can.s: the bus on uio0, open
// drain) with the core's tx_o entering Keyer on ui7. The crossbar passes
// ui7 (PASS, tile 1's XOR) to uio4, and the uio4 pad is the core's
// contribution to the bus's wired-AND: bus = Keyer's drive AND the copy;
// the core's rx_i and Keyer's uio0 read the bus. Both at 50 MHz.
// For the harness (partb.py): refpad = the bus at Keyer's pad (uio0),
// raw = the core's tx_o, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_10_can_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire raw;                                   // the core's tx_o
  wire copy = uio_oe[4] ? uio_out[4] : 1'b1;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire bus = k_drv[0] & copy;
  wire [7:0] line = {uio_ext[7:1], bus};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);
  wire [7:0] ui_k = {raw, ui_in[6:0]};
  wire refpad = bus;
  wire kd0 = k_drv[0];                        // Keyer's own drive of the bus
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [7:0] wb_adr;
  reg  [7:0] wb_dat_w;
  wire [7:0] wb_dat_r;
  reg        wb_we, wb_stb, wb_cyc;
  wire       wb_ack, bus_off_on, irq_on, clkout;

  can_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n), .wb_dat_i(wb_dat_w), .wb_dat_o(wb_dat_r),
      .wb_cyc_i(wb_cyc), .wb_stb_i(wb_stb), .wb_we_i(wb_we), .wb_adr_i(wb_adr), .wb_ack_o(wb_ack),
      .clk_i(clk), .rx_i(bus), .tx_o(raw), .bus_off_on(bus_off_on), .irq_on(irq_on),
      .clkout_o(clkout));
endmodule
