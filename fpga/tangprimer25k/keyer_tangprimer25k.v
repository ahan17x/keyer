/*
 * Keyer on the Sipeed Tang Primer 25K with its Dock (GW5A-LV25MG121, 50 MHz
 * oscillator on E2; pins from Sipeed's Dock schematic, docs/FACTS.md M1-M5).
 *
 * A board wrapper around the unmodified Tiny Tapeout top, built with
 * `KEYER_IMEM_FLOPS (the behavioural program memory, which maps to block
 * RAM, as do the four FIFOs). The core runs on the 50 MHz crystal; the
 * ASIC is hardened at 60 MHz (D-066), so firmware for this board is built
 * with -D CLK_HZ=50000000 and the host passes a 50 MHz clock.
 *
 * The host SPI (ui[0..2], uo[0]) is not on a pin: keyer_uart_spi_bridge
 * drives it from the Dock's USB serial port (the debugger's UART, FPGA
 * pins B3 = RX, C3 = TX), so tools/keyerhost.py talks to the chip from the
 * Mac with `--port`. The bridge also owns the chip's reset ('R').
 *
 * Pins (fpga/tangprimer25k/tangprimer25k.cst, docs/BENCH.md):
 *   PMOD J4 pins 5-12   uio[0..7]   firmware pins 0-7 (bidirectional;
 *                                   weak pull-ups on, for I2C)
 *   PMOD J5 pins 5-10   uo[2..7]    firmware pins 18-23
 *   PMOD J5 pin 11      uo[1]       IRQ
 *   PMOD J5 pin 12      heartbeat   about 1.5 Hz while the clock runs
 *   PMOD J6 pins 5-9    ui[3..7]    firmware pins 11-15
 *   PMOD J6 pin 10      bridge busy (debug)
 *   S1 (H11)            reset (pressed = high): chip and bridge
 *   S2 (H10)            ui[7] as well as J6 pin 9 (OR), a button for firmware
 *
 * Reset: a power-on counter holds both resets low for 255 clocks after
 * configuration (flops come up 0), then follows S1 through a two-flop
 * synchroniser. The chip's rst_n is also held low by the bridge's 'R'.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_tangprimer25k #(
    parameter integer CLKS_PER_BIT = 434    // 115200 baud at 50 MHz
) (
    input  wire       clk,
    input  wire       s1,
    input  wire       s2,
    input  wire       uart_rx,
    output wire       uart_tx,
    inout  wire [7:0] j4,           // uio[0..7]
    output wire [5:0] j5_uo,        // uo[2..7]
    output wire       j5_irq,
    output wire       j5_beat,
    input  wire [4:0] j6_ui,        // ui[3..7]
    output wire       j6_busy
);
    // ---- reset -----------------------------------------------------------------
    reg [7:0]  por;
    reg [1:0]  s1_sync;
    reg        sys_rst_n;
    reg [24:0] beat;
`ifndef SYNTHESIS
    initial begin por = 8'd0; s1_sync = 2'b00; sys_rst_n = 1'b0; beat = 25'd0; end
`endif
    always @(posedge clk) begin
        if (por != 8'hFF) por <= por + 8'd1;
        s1_sync   <= {s1_sync[0], s1};
        sys_rst_n <= (por == 8'hFF) & ~s1_sync[1];
        beat      <= beat + 25'd1;
    end

    // ---- the bridge ------------------------------------------------------------
    wire sck, mosi, csn, miso, chip_rst_n, busy;
    keyer_uart_spi_bridge #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_bridge (
        .clk        (clk),
        .rst_n      (sys_rst_n),
        .uart_rx    (uart_rx),
        .uart_tx    (uart_tx),
        .spi_sck    (sck),
        .spi_mosi   (mosi),
        .spi_csn    (csn),
        .spi_miso   (miso),
        .chip_rst_n (chip_rst_n),
        .busy       (busy)
    );

    // ---- bidirectional firmware pins -------------------------------------------
    wire [7:0] uio_in, uio_out, uio_oe;
    genvar i;
    generate
        for (i = 0; i < 8; i = i + 1) begin : g_uio
            assign j4[i] = uio_oe[i] ? uio_out[i] : 1'bz;
        end
    endgenerate
    assign uio_in = j4;

    // ---- the design ------------------------------------------------------------
    wire [7:0] ui_in = {j6_ui[4] | s2, j6_ui[3:0], csn, mosi, sck};
    wire [7:0] uo_out;

    tt_um_ahan17x_keyer u_keyer (
        .ui_in   (ui_in),
        .uo_out  (uo_out),
        .uio_in  (uio_in),
        .uio_out (uio_out),
        .uio_oe  (uio_oe),
        .ena     (1'b1),
        .clk     (clk),
        .rst_n   (sys_rst_n & chip_rst_n)
    );

    assign miso    = uo_out[0];
    assign j5_irq  = uo_out[1];
    assign j5_uo   = uo_out[7:2];
    assign j5_beat = beat[24];
    assign j6_busy = busy;
endmodule
