/*
 * Keyer-N: protocol emulator for the Jane Street ASIC competition.
 * Tiny Tapeout top level (SEMANTICS 16, DECISIONS D-062): NCORES tiles
 * (keyer_tile, the frozen single-core design), the host front end
 * (keyer_front, registers 0x70-0x73) and the pin crossbar (keyer_xbar,
 * which also forms uo[0] MISO and uo[1] IRQ). After reset tile 0 is
 * selected and owns every output, so the pads are those of the single-core
 * design (16.4).
 *
 * Pins:
 *   ui[0]  SCK   (host SPI)      uo[0]  MISO (host SPI)
 *   ui[1]  MOSI                  uo[1]  IRQ
 *   ui[2]  CS_n                  uo[2..7] firmware outputs (pins 18-23)
 *   ui[3..7] firmware inputs (pins 11-15); ui[0..2] readable as pins 8-10
 *   uio[0..7] firmware bidirectional pins 0-7 (push-pull or open-drain)
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module tt_um_ahan17x_keyer #(
    parameter NCORES = 2        // 1 to 8 (SEMANTICS 16); tiles beyond 8 are not generated
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire [NCORES-1:0]    sel, irq;
    wire [14*NCORES-1:0] own;
    wire                 front_miso;
    wire [8*NCORES-1:0]  uo_t, uio_out_t, uio_oe_t;

    keyer_front #(.NCORES (NCORES)) u_front (
        .clk (clk), .rst_n (rst_n),
        .sck (ui_in[0]), .mosi (ui_in[1]), .csn (ui_in[2]), .miso (front_miso),
        .irq (irq), .sel (sel), .own (own)
    );

    // Tile k is the generate block tileK (no index brackets, so the SRAM
    // macro's flattened name is tileK.u_tile.u_imem.u_sram, D-062), present
    // when NCORES > k. 16.1: CS_n gated by sel; every other input unchanged.
`define KEYER_TILE(NAME, K) \
    if (NCORES > K) begin : NAME \
        keyer_tile u_tile ( \
            .ui_in   ({ui_in[7:3], ui_in[2] | ~sel[K], ui_in[1:0]}), \
            .uo_out  (uo_t[K*8 +: 8]), \
            .uio_in  (uio_in), \
            .uio_out (uio_out_t[K*8 +: 8]), \
            .uio_oe  (uio_oe_t[K*8 +: 8]), \
            .ena     (ena), \
            .clk     (clk), \
            .rst_n   (rst_n) \
        ); \
        assign irq[K] = uo_t[K*8 + 1]; \
    end
    generate
        `KEYER_TILE(tile0, 0)
        `KEYER_TILE(tile1, 1)
        `KEYER_TILE(tile2, 2)
        `KEYER_TILE(tile3, 3)
        `KEYER_TILE(tile4, 4)
        `KEYER_TILE(tile5, 5)
        `KEYER_TILE(tile6, 6)
        `KEYER_TILE(tile7, 7)
    endgenerate
`undef KEYER_TILE

    keyer_xbar #(.NCORES (NCORES)) u_xbar (
        .own (own), .uo_t (uo_t), .uio_out_t (uio_out_t), .uio_oe_t (uio_oe_t),
        .front_miso (front_miso),
        .uo_out (uo_out), .uio_out (uio_out), .uio_oe (uio_oe)
    );
endmodule
