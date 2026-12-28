/*
 * Testbench for fpga/tangprimer25k/test_bridge.py: the board wrapper (the
 * UART-to-SPI bridge in front of the unmodified chip RTL), driven through
 * its UART pins. CPB is the bridge's clocks per bit: 434, the bitstream's
 * 115200 baud at 50 MHz, unless the Makefile overrides it.
 * With KEYER_PLL60 (Makefile.bridge PLL60=1) the wrapper is the 60 MHz
 * build's, behind sim_plla.v; CPB is then the test's bit time in clocks of
 * the 50 MHz input, and the bridge gets the same bit time in clocks of
 * 60 MHz, CPB x 6 / 5 rounded: 521, the bitstream's, at CPB = 434.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
`timescale 1ns / 1ps

module tb_bridge;
    parameter integer CPB = 434;
    reg        clk = 1'b0;
    reg        s1 = 1'b0;
    reg        s2 = 1'b0;
    reg        uart_rx = 1'b1;
    reg  [4:0] j6_ui = 5'd0;
    wire       uart_tx;
    wire [7:0] j4;
    wire [5:0] j5_uo;
    wire       j5_irq, j5_beat, j6_busy;

    genvar i;
    generate
        for (i = 0; i < 8; i = i + 1) begin : g_pull
            pullup (j4[i]);                // the weak pull-ups of the .cst
        end
    endgenerate

`ifdef KEYER_PLL60
    keyer_tangprimer25k_pll60 #(.CLKS_PER_BIT((CPB * 6 + 2) / 5)) dut (
        .clk(clk), .s1(s1), .s2(s2), .uart_rx(uart_rx), .uart_tx(uart_tx),
        .j4(j4), .j5_uo(j5_uo), .j5_irq(j5_irq), .j5_beat(j5_beat),
        .j6_ui(j6_ui), .j6_busy(j6_busy)
    );

    // the chip's host pins and reset, for the reset-rule check; the core's
    // clock, the PLL's lock and the board reset, for the 60 MHz checks
    wire spi_csn   = dut.u_board.u_bridge.spi_csn;
    wire spi_sck   = dut.u_board.u_bridge.spi_sck;
    wire chip_rst  = dut.u_board.u_keyer.rst_n;
    wire core_clk  = dut.clk60;
    wire pll_lock  = dut.lock;
    wire sys_rst_n = dut.u_board.sys_rst_n;
`else
    keyer_tangprimer25k #(.CLKS_PER_BIT(CPB)) dut (
        .clk(clk), .s1(s1), .s2(s2), .uart_rx(uart_rx), .uart_tx(uart_tx),
        .j4(j4), .j5_uo(j5_uo), .j5_irq(j5_irq), .j5_beat(j5_beat),
        .j6_ui(j6_ui), .j6_busy(j6_busy)
    );

    // the chip's host pins and reset, for the reset-rule check
    wire spi_csn  = dut.u_bridge.spi_csn;
    wire spi_sck  = dut.u_bridge.spi_sck;
    wire chip_rst = dut.u_keyer.rst_n;
`endif
endmodule
