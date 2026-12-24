`default_nettype none
`timescale 1ns / 1ps
// Pair 5 (docs/outside_cores.md): nandland's SPI_Master_With_Single_CS
// (mode 0) and Keyer's fw/spi_slave.s on tile 0. The core's SCK, MOSI and
// CS_n -> Keyer ui3, ui4, ui5; Keyer's MISO uio0 (driven while selected,
// pulled up otherwise) -> the core's MISO. Both at 50 MHz.
// HALF = CLKS_PER_HALF_BIT (make HALF=..., default 10: SCK = clk / 20, the
// fastest fw/spi_slave.s allows).
module top_5_spim_nandland ();
`ifndef HALF
  `define HALF 10
`endif
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire sck, mosi, csn;
  wire [7:0] ui_k = {ui_in[7:6], csn, mosi, sck, ui_in[2:0]};

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [2:0] tx_count;
  reg  [7:0] tx_byte;
  reg        tx_dv;
  wire       tx_ready;
  wire [2:0] rx_count;
  wire       rx_dv;
  wire [7:0] rx_byte;

  SPI_Master_With_Single_CS #(.SPI_MODE(0), .CLKS_PER_HALF_BIT(`HALF), .MAX_BYTES_PER_CS(4),
                              .CS_INACTIVE_CLKS(32)) core (
      .i_Rst_L(core_rst_n), .i_Clk(clk),
      .i_TX_Count(tx_count), .i_TX_Byte(tx_byte), .i_TX_DV(tx_dv), .o_TX_Ready(tx_ready),
      .o_RX_Count(rx_count), .o_RX_DV(rx_dv), .o_RX_Byte(rx_byte),
      .o_SPI_Clk(sck), .i_SPI_MISO(uio_in[0]), .o_SPI_MOSI(mosi), .o_SPI_CS_n(csn));

  spi_timing timing (.clk(clk), .rst_n(core_rst_n), .sck(sck), .csn(csn));
endmodule
