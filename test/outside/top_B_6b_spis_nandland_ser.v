`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 6b (docs/outside_cores.md section 2): pair 6's top with
// fw/spi_ser_master.s (serializer mode 3: SCK uio0, MOSI uio1, CS_n uo5,
// MISO ui3) and nandland's SPI_Slave, whose MISO enters Keyer on ui7
// (pulled up while the core tri-states it, as in Part A). The crossbar
// passes ui7 (PASS, tile 1's XOR) to uio4, and the uio4 pad is wired to
// Keyer's MISO, ui3. Both at 50 MHz.
// For the harness (partb.py): refpad = Keyer's SCK pad (uio0), raw = the
// core's MISO, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_6b_spis_nandland_ser ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  tri1 miso;
  wire raw = miso;
  wire copy = uio_in[4];
  wire [7:0] ui_k = {raw, ui_in[6:4], copy, ui_in[2:0]};
  wire refpad = uio_in[0];
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  wire sck = uio_in[0];
  wire mosi = uio_in[1];
  wire csn = uo_out[5];
  wire       rx_dv;
  wire [7:0] rx_byte;
  reg        tx_dv;
  reg  [7:0] tx_byte;

  SPI_Slave #(.SPI_MODE(0)) core (
      .i_Rst_L(core_rst_n), .i_Clk(clk),
      .o_RX_DV(rx_dv), .o_RX_Byte(rx_byte), .i_TX_DV(tx_dv), .i_TX_Byte(tx_byte),
      .i_SPI_Clk(sck), .o_SPI_MISO(miso), .i_SPI_MOSI(mosi), .i_SPI_CS_n(csn));
endmodule
