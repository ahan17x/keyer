`default_nettype none
`timescale 1ns / 1ps
// Measures, in clk cycles, the SPI timing an outside master gives
// fw/spi_slave.s, against the limits in that file's header: the shortest
// SCK half period, CS_n low to the first SCK rising edge, the last SCK
// falling edge to CS_n high, and CS_n high between frames. Test only.
module spi_timing (
    input wire clk,
    input wire rst_n,
    input wire sck,
    input wire csn
);
  reg [31:0] cyc, t_edge, t_fall, t_csfall, t_csrise;
  reg [31:0] min_half, min_cs_to_rise, min_fall_to_cs, min_cs_high;
  reg sck_q, csn_q, first, seen_rise;
  always @(posedge clk)
    if (!rst_n) begin
      cyc <= 0;
      sck_q <= sck;
      csn_q <= csn;
      first <= 0;
      seen_rise <= 0;
      t_edge <= 0;
      t_fall <= 0;
      t_csfall <= 0;
      t_csrise <= 0;
      min_half <= 32'hFFFFFFFF;
      min_cs_to_rise <= 32'hFFFFFFFF;
      min_fall_to_cs <= 32'hFFFFFFFF;
      min_cs_high <= 32'hFFFFFFFF;
    end else begin
      cyc <= cyc + 1;
      sck_q <= sck;
      csn_q <= csn;
      if (csn_q && !csn) begin
        t_csfall <= cyc;
        first <= 1;
        if (seen_rise && cyc - t_csrise < min_cs_high) min_cs_high <= cyc - t_csrise;
      end
      if (!csn_q && csn) begin
        t_csrise <= cyc;
        seen_rise <= 1;
        if (cyc - t_fall < min_fall_to_cs) min_fall_to_cs <= cyc - t_fall;
      end
      if (sck_q != sck && !csn) begin
        if (!first && cyc - t_edge < min_half) min_half <= cyc - t_edge;
        t_edge <= cyc;
      end
      if (!sck_q && sck && !csn && first) begin
        first <= 0;
        if (cyc - t_csfall < min_cs_to_rise) min_cs_to_rise <= cyc - t_csfall;
      end
      if (sck_q && !sck) t_fall <= cyc;
    end
endmodule
