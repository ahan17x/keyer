`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 9 (docs/outside_cores.md section 2): pair 9's top with the
// 16550's stx_pad_o entering Keyer on ui7; the crossbar passes it (PASS,
// tile 1's XOR) to uio4, and the uio4 pad is wired to Keyer's RX, ui3.
// Keyer TX uo2 -> srx_pad_i as in Part A. Both at 50 MHz.
// For the harness (partb.py): refpad = the reference pin's pad (ui7), raw =
// the core's line, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_9_uart_16550 ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire raw;                                   // the core's stx_pad_o
  wire copy = uio_in[4];
  wire [7:0] ui_k = {raw, ui_in[6:4], copy, ui_in[2:0]};
  wire refpad = raw;
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [2:0] wb_adr;
  reg  [7:0] wb_dat_w;
  wire [7:0] wb_dat_r;
  reg        wb_we, wb_stb, wb_cyc;
  wire       wb_ack, int_o, rts, dtr;

  uart_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n),
      .wb_adr_i(wb_adr), .wb_dat_i(wb_dat_w), .wb_dat_o(wb_dat_r), .wb_we_i(wb_we),
      .wb_stb_i(wb_stb), .wb_cyc_i(wb_cyc), .wb_ack_o(wb_ack), .wb_sel_i(4'b1111),
      .int_o(int_o),
      .stx_pad_o(raw), .srx_pad_i(uo_out[2]),
      .rts_pad_o(rts), .cts_pad_i(1'b1), .dtr_pad_o(dtr), .dsr_pad_i(1'b1), .ri_pad_i(1'b1),
      .dcd_pad_i(1'b1));
endmodule
