/*
 * Keyer on the Tang Primer 25K Dock with the core at 60 MHz, the ASIC's
 * clock (D-066), instead of the Dock's 50 MHz: the board wrapper
 * keyer_tangprimer25k, unchanged, behind the FPGA's PLL. Built only by
 * `MHZ=60 bash fpga/tangprimer25k/build.sh` (build/keyer_60.fs); the default
 * build does not read this file. Firmware for it is built for the chip's
 * 60 MHz (no -D CLK_HZ=50000000) and the host is given a 60 MHz clock.
 *
 * PLL: the GW5A's PLLA, 50 MHz x 24 / 20 = 60 MHz (ratio 6/5).
 *   IDIV_SEL 1, FBDIV_SEL 1, MDIV_SEL 24: VCO = 50 / 1 x 1 x 24 = 1200 MHz
 *   ODIV0_SEL 20:                         CLKOUT0 = 1200 / 20 = 60 MHz
 * The parameter names are Yosys's PLLA cell (gowin/cells_xtra_gw5a.v); the
 * VCO formula and its 800 to 1600 MHz range for the GW5A-25A are Apicula
 * 0.36's (apycula/gowin_pack.py, get_pll_attrvals and
 * get_permitted_pll_freqs). Neither was checked against Gowin's documents
 * (unverified). On the board, 2026-12-27 (docs/BENCH.md 8.13): the bridge
 * answers at 521 clocks a bit, and a 10BASE-T frame's bit time on TX+ is
 * 100.0125 ns by the AD3's clock (6 core clocks), so the core's clock is
 * 60 MHz less 125 ppm by that clock: the ratio is 6/5. The heartbeat was
 * not measured.
 *
 * Reset: PLLA's LOCK is low until the PLL has locked. Its inverse is ORed
 * into the inner wrapper's S1 input, so the chip and the bridge are in
 * reset (through S1's two-flop synchroniser, on the 60 MHz clock) from
 * configuration until lock, and again if lock is ever lost; after lock the
 * inner wrapper's 255-clock power-on count and S1 work as before.
 *
 * The bridge: 521 clocks a bit, 60 MHz / 521 = 115163 baud, 0.03 % under
 * the host's 115200 (434 at 50 MHz gives 115207).
 *
 * What shows the clock on the board: the heartbeat on J5 pin 12 is bit 24
 * of a counter of core clocks, 60 MHz / 2^25 = 1.788 Hz (a period of
 * 559.2 ms); the 50 MHz build gives 1.490 Hz (671.1 ms).
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_tangprimer25k_pll60 #(
    parameter integer CLKS_PER_BIT = 521    // 115200 baud at 60 MHz (520.83)
) (
    input  wire       clk,          // the Dock's 50 MHz
    input  wire       s1,
    input  wire       s2,
    input  wire       uart_rx,
    output wire       uart_tx,
    inout  wire [7:0] j4,
    output wire [5:0] j5_uo,
    output wire       j5_irq,
    output wire       j5_beat,
    input  wire [4:0] j6_ui,
    output wire       j6_busy
);
    wire       clk60, lock;
    wire [7:0] mdrdo;
    wire       o1, o2, o3, o4, o5, o6, ofb;

    PLLA #(
        .FCLKIN     ("50"),
        .IDIV_SEL   (1),
        .FBDIV_SEL  (1),
        .MDIV_SEL   (24),
        .ODIV0_SEL  (20),
        .CLKOUT0_EN ("TRUE"),
        .CLKFB_SEL  ("INTERNAL")
    ) u_pll (
        .CLKIN         (clk),
        .CLKFB         (1'b0),
        .RESET         (1'b0),
        .PLLPWD        (1'b0),
        .RESET_I       (1'b0),
        .RESET_O       (1'b0),
        .PSSEL         (3'd0),
        .PSDIR         (1'b0),
        .PSPULSE       (1'b0),
        .SSCPOL        (1'b0),
        .SSCON         (1'b0),
        .SSCMDSEL      (7'd0),
        .SSCMDSEL_FRAC (3'd0),
        .MDCLK         (1'b0),
        .MDOPC         (2'd0),
        .MDAINC        (1'b0),
        .MDWDI         (8'd0),
        .MDRDO         (mdrdo),
        .LOCK          (lock),
        .CLKOUT0       (clk60),
        .CLKOUT1       (o1),
        .CLKOUT2       (o2),
        .CLKOUT3       (o3),
        .CLKOUT4       (o4),
        .CLKOUT5       (o5),
        .CLKOUT6       (o6),
        .CLKFBOUT      (ofb)
    );

    keyer_tangprimer25k #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_board (
        .clk     (clk60),
        .s1      (s1 | ~lock),
        .s2      (s2),
        .uart_rx (uart_rx),
        .uart_tx (uart_tx),
        .j4      (j4),
        .j5_uo   (j5_uo),
        .j5_irq  (j5_irq),
        .j5_beat (j5_beat),
        .j6_ui   (j6_ui),
        .j6_busy (j6_busy)
    );

    wire _unused = &{1'b0, mdrdo, o1, o2, o3, o4, o5, o6, ofb};
endmodule
