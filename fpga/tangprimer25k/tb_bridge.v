/*
 * Testbench for fpga/tangprimer25k/test_bridge.py: the board wrapper (the
 * UART-to-SPI bridge in front of the unmodified chip RTL), driven through
 * its UART pins. CPB is the bridge's clocks per bit: 434, the bitstream's
 * 115200 baud at 50 MHz, unless the Makefile overrides it.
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

    keyer_tangprimer25k #(.CLKS_PER_BIT(CPB)) dut (
        .clk(clk), .s1(s1), .s2(s2), .uart_rx(uart_rx), .uart_tx(uart_tx),
        .j4(j4), .j5_uo(j5_uo), .j5_irq(j5_irq), .j5_beat(j5_beat),
        .j6_ui(j6_ui), .j6_busy(j6_busy)
    );

    // the chip's host pins and reset, for the reset-rule check
    wire spi_csn  = dut.u_bridge.spi_csn;
    wire spi_sck  = dut.u_bridge.spi_sck;
    wire chip_rst = dut.u_keyer.rst_n;
endmodule
