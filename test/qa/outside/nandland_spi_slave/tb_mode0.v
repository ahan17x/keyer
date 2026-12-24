`timescale 1ns/1ps
// QA's own minimal test of nandland SPI_Slave (SPI_MODE 0), not the firmware session's harness.
// A mode-0 master: SCK idles low, MOSI/MISO change on the falling edge, both sides sample on the rising edge.
// The slave is given TX bytes; the master reads them two ways:
//   R: the MISO value just before each rising edge (what mode 0 says a master samples);
//   F: the MISO value just before each falling edge (the last value before the slave's own change time in mode 0).
// It also counts, for each MISO change, whether it came at a rising or a falling SCK edge.
module tb;
  reg clk = 0, rst_l = 0, sck = 0, mosi = 0, cs_n = 1, tx_dv = 0;
  reg [7:0] tx_byte = 8'h00;
  wire rx_dv; wire [7:0] rx_byte; wire miso;
  SPI_Slave #(.SPI_MODE(0)) dut(.i_Rst_L(rst_l), .i_Clk(clk), .o_RX_DV(rx_dv), .o_RX_Byte(rx_byte),
    .i_TX_DV(tx_dv), .i_TX_Byte(tx_byte), .i_SPI_Clk(sck), .o_SPI_MISO(miso), .i_SPI_MOSI(mosi), .i_SPI_CS_n(cs_n));
  always #5 clk = ~clk;                       // 100 MHz system clock; SCK 1 MHz (period 1000 ns)
  integer rise_chg = 0, fall_chg = 0; reg last_sck = 0; reg last_miso = 1'bx;
  always @(miso) if (!cs_n && last_miso !== 1'bx) begin
    if (sck && !last_sck) rise_chg = rise_chg + 1; else if (!sck && last_sck) fall_chg = fall_chg + 1;
  end
  always @(*) begin #0.001 last_sck = sck; end
  always @(miso) #0.001 last_miso = miso;
  task load(input [7:0] b); begin @(posedge clk); tx_byte <= b; tx_dv <= 1; @(posedge clk); tx_dv <= 0; end endtask
  reg [15:0] r, f; integer i;
  task frame(input integer nbits); begin
    r = 0; f = 0;
    cs_n = 0; #500;                            // CS_n low half a period before the first rising edge
    for (i = 0; i < nbits; i = i + 1) begin
      #499 r = {r[14:0], miso}; #1 sck = 1;     // sample just before the rising edge, then rise
      #499 f = {f[14:0], miso}; #1 sck = 0;     // sample just before the falling edge, then fall
    end
    #500 cs_n = 1; #1000;
  end endtask
  initial begin
    #100 rst_l = 1; #100; cs_n = 0; #100 cs_n = 1; #100;   // one CS_n pulse first: the core sets its MISO registers only on CS_n rising
    load(8'hE4); frame(8);
    $display("one byte, TX E4: before rising edges %02h, before falling edges %02h", r[7:0], f[7:0]);
    load(8'hA5); frame(16);
    $display("two bytes, TX A5 A5: before rising edges %04h, before falling edges %04h", r, f);
    $display("MISO changes inside frames: %0d at a rising SCK edge, %0d at a falling SCK edge", rise_chg, fall_chg);
    $finish;
  end
endmodule
