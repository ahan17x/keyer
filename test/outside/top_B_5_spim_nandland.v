`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 5 (docs/outside_cores.md section 2): pair 5's top
// (nandland's SPI_Master_With_Single_CS, mode 0; Keyer's fw/spi_slave.s:
// SCK ui3, MOSI ui4, CS_n ui5, MISO uio0) with one of the core's three
// outputs entering Keyer on ui7: sel = 0 MOSI, 1 SCK, 2 CS_n. The crossbar
// passes ui7 (PASS, tile 1's XOR) to uio4, and the uio4 pad is wired to
// that line's Keyer pin; the other two go in as in Part A (through two
// flops when SCK is the passed line, below).
// HALF = CLKS_PER_HALF_BIT (default 10, clk / 20 as in Part A; the B11
// build uses 50, see the Makefile).
// For the harness (partb.py): refpad = Keyer's CS_n pad (ui5), raw = the
// core's line on ui7, copy = the uio4 pad, t1_bit = tile 1's uio4 output;
// sck_k and csn_k are Keyer's SCK and CS_n pads.
module top_B_5_spim_nandland ();
`ifndef HALF
  `define HALF 10
`endif
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  reg [1:0] sel;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire sck, mosi, csn;
  wire raw = sel == 2'd2 ? csn : sel == 2'd1 ? sck : mosi;
  wire copy = uio_in[4];
  // When SCK is the line passed through (B11), MOSI and CS_n go in
  // through two flops, the crossbar's latency (SEMANTICS 18.1), so that
  // the three keep Part A's timing between them: the master's CS_n hold
  // after the last SCK fall is one or two cycles, and SCK alone two cycles
  // late breaks the clean transfer. With MOSI or CS_n passed through, the
  // other lines go straight in (delaying SCK would move MISO's round trip
  // by two cycles at clk / 20).
  // CS_n goes through a third flop: this master raises CS_n one cycle after
  // its last SCK fall, under fw/spi_slave.s's stated minimum of 2, and at
  // clk / 100 Keyer then loses a frame's last byte with no fault at all (a
  // control run with the XOR bit left clear, PARTB_DRY=1, fails so). The
  // third flop makes the hold 2 cycles. Part A (clk / 20) has the same
  // 1-cycle hold and passed.
  reg [1:0] mosi_d;
  reg [2:0] csn_d;
  always @(posedge clk) begin
    mosi_d <= {mosi_d[0], mosi};
    csn_d <= {csn_d[1:0], csn};
  end
  wire sck_k  = sel == 2'd1 ? copy : sck;
  wire mosi_k = sel == 2'd0 ? copy : sel == 2'd1 ? mosi_d[1] : mosi;
  wire csn_k  = sel == 2'd2 ? copy : sel == 2'd1 ? csn_d[2] : csn;
  wire [7:0] ui_k = {raw, ui_in[6], csn_k, mosi_k, sck_k, ui_in[2:0]};
  wire refpad = csn_k;
  wire t1_bit = user_project.uio_out_t[12];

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
endmodule
