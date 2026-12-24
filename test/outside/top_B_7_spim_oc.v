`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 7 (docs/outside_cores.md section 2): pair 7's top (the
// OpenCores spi_top, Wishbone; Keyer's fw/spi_slave.s: SCK ui3, MOSI ui4,
// CS_n ui5, MISO uio0) with one of the core's three outputs entering Keyer
// on ui7: sel = 0 MOSI, 1 SCK, 2 CS_n (ss[0]). The crossbar passes ui7
// (PASS, tile 1's XOR) to uio4, and the uio4 pad is wired to that line's
// Keyer pin; the other two go in as in Part A (through two flops when
// SCK is the passed line, below).
// For the harness (partb.py): refpad = Keyer's CS_n pad (ui5), raw = the
// core's line on ui7, copy = the uio4 pad, t1_bit = tile 1's uio4 output;
// sck_k and csn_k are Keyer's SCK and CS_n pads.
module top_B_7_spim_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  reg [1:0] sel;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire sck, mosi;
  wire [7:0] ss;
  wire csn = ss[0];
  wire raw = sel == 2'd2 ? csn : sel == 2'd1 ? sck : mosi;
  wire copy = uio_in[4];
  // When SCK is the line passed through (B11), MOSI and CS_n go in
  // through two flops, the crossbar's latency (SEMANTICS 18.1), so that
  // the three keep Part A's timing between them: the master's CS_n hold
  // after the last SCK fall is one or two cycles, and SCK alone two cycles
  // late breaks the clean transfer. With MOSI or CS_n passed through, the
  // other lines go straight in (delaying SCK would move MISO's round trip
  // by two cycles at clk / 20).
  reg [1:0] mosi_d, csn_d;
  always @(posedge clk) begin
    mosi_d <= {mosi_d[0], mosi};
    csn_d <= {csn_d[0], csn};
  end
  wire sck_k  = sel == 2'd1 ? copy : sck;
  wire mosi_k = sel == 2'd0 ? copy : sel == 2'd1 ? mosi_d[1] : mosi;
  wire csn_k  = sel == 2'd2 ? copy : sel == 2'd1 ? csn_d[1] : csn;
  wire [7:0] ui_k = {raw, ui_in[6], csn_k, mosi_k, sck_k, ui_in[2:0]};
  wire refpad = csn_k;
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [4:0]  wb_adr;
  reg  [31:0] wb_dat_w;
  wire [31:0] wb_dat_r;
  reg         wb_we, wb_stb, wb_cyc;
  wire        wb_ack, wb_err, wb_int;

  spi_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n), .wb_adr_i(wb_adr), .wb_dat_i(wb_dat_w),
      .wb_dat_o(wb_dat_r), .wb_sel_i(4'b1111), .wb_we_i(wb_we), .wb_stb_i(wb_stb),
      .wb_cyc_i(wb_cyc), .wb_ack_o(wb_ack), .wb_err_o(wb_err), .wb_int_o(wb_int),
      .ss_pad_o(ss), .sclk_pad_o(sck), .mosi_pad_o(mosi), .miso_pad_i(uio_in[0]));
endmodule
