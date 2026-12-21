`default_nettype none
`timescale 1ns / 1ps
// Pair 6 (docs/outside_cores.md): nandland's SPI_Slave (mode 0) and Keyer's
// fw/spi_ser_master.s (serializer mode 3): SCK uio0, MOSI uio1, CS_n uo5, MISO ui3,
// on tile 0. MISO is tri-stated by the core while CS_n is high: a pull-up
// (tri1) holds it at 1 then. Both at 50 MHz.
module top_6b_spis_nandland_ser ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  tri1 miso;
  wire [7:0] ui_k = {ui_in[7:4], miso, ui_in[2:0]};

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

  // When the core's MISO changes, as the clock sees it (while CS_n is low):
  // with an SCK rising edge, with a falling edge, or with neither.
  reg sck_q, miso_q;
  reg [15:0] miso_at_rise, miso_at_fall, miso_other;
  always @(posedge clk)
    if (!core_rst_n) begin
      sck_q <= 0;
      miso_q <= 1;
      miso_at_rise <= 0;
      miso_at_fall <= 0;
      miso_other <= 0;
    end else begin
      sck_q <= sck;
      miso_q <= miso;
      if (!csn && miso != miso_q) begin
        if (sck && !sck_q) miso_at_rise <= miso_at_rise + 1;
        else if (!sck && sck_q) miso_at_fall <= miso_at_fall + 1;
        else miso_other <= miso_other + 1;
      end
    end
endmodule
