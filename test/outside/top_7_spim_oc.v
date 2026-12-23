`default_nettype none
`timescale 1ns / 1ps
// Pair 7 (docs/outside_cores.md): the OpenCores SPI master (freecores/spi,
// spi_top, Simon Srot), Wishbone, and Keyer's fw/spi_slave.s on tile 0.
// The core's sclk, mosi and ss[0] -> Keyer ui3, ui4, ui5; Keyer's MISO
// uio0 (driven while selected, pulled up otherwise) -> the core's miso.
// Both at 50 MHz.
module top_7_spim_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire sck, mosi;
  wire [7:0] ss;
  wire csn = ss[0];
  wire [7:0] ui_k = {ui_in[7:6], csn, mosi, sck, ui_in[2:0]};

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

  spi_timing timing (.clk(clk), .rst_n(core_rst_n), .sck(sck), .csn(csn));
endmodule
