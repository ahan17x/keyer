`timescale 1ns/1ps
// Every SPI mode: the master samples MISO just before its sampling edge (leading edge for CPHA 0, trailing for CPHA 1).
module tbm;
  parameter MODE = 0;
  localparam CPOL = (MODE == 2) || (MODE == 3), CPHA = (MODE == 1) || (MODE == 3);
  reg clk = 0, rst_l = 0, sck = CPOL, mosi = 0, cs_n = 1, tx_dv = 0; reg [7:0] tx_byte = 0;
  wire rx_dv; wire [7:0] rx_byte; wire miso;
  SPI_Slave #(.SPI_MODE(MODE)) dut(.i_Rst_L(rst_l), .i_Clk(clk), .o_RX_DV(rx_dv), .o_RX_Byte(rx_byte),
    .i_TX_DV(tx_dv), .i_TX_Byte(tx_byte), .i_SPI_Clk(sck), .o_SPI_MISO(miso), .i_SPI_MOSI(mosi), .i_SPI_CS_n(cs_n));
  always #5 clk = ~clk;
  reg [15:0] got; integer i;
  initial begin
    #100 rst_l = 1; #100 cs_n = 0; #100 cs_n = 1; #100;
    @(posedge clk); tx_byte <= 8'hE4; tx_dv <= 1; @(posedge clk); tx_dv <= 0;
    got = 0; cs_n = 0; #500;
    for (i = 0; i < 16; i = i + 1) begin
      #499 if (!CPHA) got = {got[14:0], miso}; #1 sck = ~sck;   // leading edge
      #499 if (CPHA)  got = {got[14:0], miso}; #1 sck = ~sck;   // trailing edge
    end
    #500 cs_n = 1;
    $display("mode %0d: TX E4 E4, master read %04h (%s)", MODE, got, got == 16'hE4E4 ? "right" : "WRONG");
    $finish;
  end
endmodule
