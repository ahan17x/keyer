/*
 * A simulation model of the GW5A's PLLA, for the bridge simulation of the
 * 60 MHz build only (Makefile.bridge PLL60=1); never synthesised. It makes
 * CLKOUT0 = CLKIN / IDIV_SEL x FBDIV_SEL x MDIV_SEL / ODIV0_SEL from the
 * measured period of CLKIN (the formula keyer_tangprimer25k_pll60.v uses),
 * running from the second input edge, and raises LOCK after LOCK_CYCLES
 * input clocks. LOCK_CYCLES is this model's choice, long enough that the
 * wrapper's 255-clock power-on count ends first, so the simulation shows
 * the reset held by LOCK; it says nothing about the real PLL's lock time.
 * The other outputs are held low and the other inputs ignored.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
`timescale 1ns / 1ps

module PLLA #(
    parameter         FCLKIN     = "100.0",
    parameter integer IDIV_SEL   = 1,
    parameter integer FBDIV_SEL  = 1,
    parameter integer MDIV_SEL   = 8,
    parameter integer ODIV0_SEL  = 8,
    parameter         CLKOUT0_EN = "TRUE",
    parameter         CLKFB_SEL  = "INTERNAL",
    parameter integer LOCK_CYCLES = 400
) (
    input  wire       CLKIN,
    input  wire       CLKFB,
    input  wire       RESET,
    input  wire       PLLPWD,
    input  wire       RESET_I,
    input  wire       RESET_O,
    input  wire [2:0] PSSEL,
    input  wire       PSDIR,
    input  wire       PSPULSE,
    input  wire       SSCPOL,
    input  wire       SSCON,
    input  wire [6:0] SSCMDSEL,
    input  wire [2:0] SSCMDSEL_FRAC,
    input  wire       MDCLK,
    input  wire [1:0] MDOPC,
    input  wire       MDAINC,
    input  wire [7:0] MDWDI,
    output wire [7:0] MDRDO,
    output reg        LOCK,
    output reg        CLKOUT0,
    output wire       CLKOUT1,
    output wire       CLKOUT2,
    output wire       CLKOUT3,
    output wire       CLKOUT4,
    output wire       CLKOUT5,
    output wire       CLKOUT6,
    output wire       CLKFBOUT
);
    real    t_last, t_in;
    integer n;
    initial begin LOCK = 1'b0; CLKOUT0 = 1'b0; n = 0; t_last = 0.0; t_in = 0.0; end

    always @(posedge CLKIN) begin
        t_in   = $realtime - t_last;
        t_last = $realtime;
        if (n < LOCK_CYCLES) n = n + 1;
        else LOCK = 1'b1;
    end

    always begin
        if (n >= 2) #(t_in * IDIV_SEL * ODIV0_SEL / (2.0 * FBDIV_SEL * MDIV_SEL)) CLKOUT0 = ~CLKOUT0;
        else @(posedge CLKIN);
    end

    assign MDRDO = 8'd0;
    assign {CLKOUT1, CLKOUT2, CLKOUT3, CLKOUT4, CLKOUT5, CLKOUT6, CLKFBOUT} = 7'd0;
endmodule
