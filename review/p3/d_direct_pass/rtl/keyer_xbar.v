/* REVIEW SKETCH (review/p3/d_direct_pass): keyer-s5's keyer_xbar.v with a direct
 * pass-through selected by PASS bit 4, written by mk_rtl.py. Not part of the chip. */
/*
 * Keyer-N pin crossbar (SEMANTICS 16.1, 16.3 and 18, DECISIONS D-062,
 * D-073).
 *
 * own[i*NCORES +: NCORES] is the owner mask of OWN byte i and
 * pass[i*8 +: 8] the PASS byte of the same pin (keyer_front): i = 0..7 is
 * uio[i], i = 8..13 is uo[i-6]. For a uio pin without pass-through (16.3):
 *   no owner        oe 0, out 0
 *   one owner k     oe_k, out_k (push-pull or open-drain passes through)
 *   two or more     wired-AND: oe = OR over owners of (oe_k & ~out_k), out 0
 * For uo[2..7]: no owner 0, one owner uo_k, several the AND of the owners'.
 *
 * Pass-through (18.2): a pin with pass bit 7 set and fewer than two owners
 * is driven push-pull with xs[src] XOR b, src = pass[3:0], b = the
 * exclusive owner's output bit (uio_out_k or uo_k) when pass bit 6 is set,
 * else 0 (an unowned pin has no owner bit, so b = 0). The owner's uio_oe_k
 * is ignored. xs is this module's own two-flop synchroniser on the pads of
 * pins 0-15 (18.1: uio_in, then ui_in; never the looped value, 18.3):
 * xs(c) = pad(c - 2), 0 in cycles 0 and 1. A shared pin ignores PASS.
 *
 * Tile inputs (16.1, 18.3): tile k gets ui_in with ui[2] = CS_n | ~sel[k]
 * and, for j = 0..4 with loop bit 7 set, ui[3 + j] = uo_out[loop[2:0]] of
 * the same cycle in place of the pad. uo_out is a function of flops only
 * (the tiles' drive registers and MISO/IRQ, the front end's MISO and
 * registers, xs), so this is no combinational loop. Every tile sees the
 * same uio_in.
 *
 * The host pins are combined here too, so the top is wiring only:
 *   uo[0] = front-end MISO | OR over k of uo_k[0]
 *   uo[1] = OR over k of uo_k[1]  (IRQ)
 * Tile buses are packed tile-major: uo_t[k*8 +: 8] is tile k's uo_out,
 * ui_t[k*8 +: 8] its ui_in.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_xbar #(
    parameter NCORES = 2,
    parameter DIRECT_SRC = 8,               // 8: ui pads only; 16: any input pad
    parameter [13:0] DIRECT_MASK = 14'h3FFF // outputs that have the bypass
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire [7:0]           ui_in,        // the pads
    input  wire [7:0]           uio_in,
    input  wire [NCORES-1:0]    sel,
    input  wire [14*NCORES-1:0] own,
    input  wire [14*8-1:0]      pass,
    input  wire [5*8-1:0]       loop,
    input  wire [8*NCORES-1:0]  uo_t,
    input  wire [8*NCORES-1:0]  uio_out_t,
    input  wire [8*NCORES-1:0]  uio_oe_t,
    input  wire                 front_miso,
    output wire [7:0]           uo_out,
    output wire [7:0]           uio_out,
    output wire [7:0]           uio_oe,
    output wire [8*NCORES-1:0]  ui_t
);
    // ---- synchroniser on pins 0-15 (18.1): bit s is firmware pin s ------------
    reg [15:0] xs1, xs;
    always @(posedge clk) begin
        if (!rst_n) begin xs1 <= 16'd0; xs <= 16'd0; end
        else begin xs1 <= {ui_in, uio_in}; xs <= xs1; end
    end

    // ---- direct pass-through (review sketch): the pads, not synchronised ------
    wire [15:0] pads = {ui_in, uio_in};

    // transpose to pin-major: bit k of x_p[p*NCORES +: NCORES] is tile k's pin p
    wire [8*NCORES-1:0] uo_p, out_p, oe_p;
    genvar p, k;
    generate
        for (p = 0; p < 8; p = p + 1) begin : tr
            for (k = 0; k < NCORES; k = k + 1) begin : tk
                assign uo_p [p*NCORES + k] = uo_t     [k*8 + p];
                assign out_p[p*NCORES + k] = uio_out_t[k*8 + p];
                assign oe_p [p*NCORES + k] = uio_oe_t [k*8 + p];
            end
        end

        for (p = 0; p < 8; p = p + 1) begin : bidir
            wire [NCORES-1:0] o     = own[p*NCORES +: NCORES];
            wire              multi = |(o & (o - 1'b1));   // two or more owners
            wire [NCORES-1:0] oe    = oe_p [p*NCORES +: NCORES];
            wire [NCORES-1:0] out   = out_p[p*NCORES +: NCORES];
            wire [7:0]        pb    = pass[p*8 +: 8];
            wire              thru  = pb[7] & ~multi;       // passed through (18.2)
            wire              b     = pb[6] & |(o & out);   // the exclusive owner's bit
            wire              dsel  = pb[4] & DIRECT_MASK[p] & ((DIRECT_SRC == 16) | pb[3]);
            wire              dv    = (DIRECT_SRC == 16) ? pads[pb[3:0]] : ui_in[pb[2:0]];
            wire              sv    = dsel ? dv : xs[pb[3:0]];   // direct or two flops late
            assign uio_oe[p]  = thru | (multi ? |(o & oe & ~out) : |(o & oe));
            assign uio_out[p] = thru ? sv ^ b : ~multi & |(o & out);
        end

        for (p = 2; p < 8; p = p + 1) begin : outs
            wire [NCORES-1:0] o     = own[(p+6)*NCORES +: NCORES];
            wire              multi = |(o & (o - 1'b1));
            wire [NCORES-1:0] v     = uo_p[p*NCORES +: NCORES];
            wire [7:0]        pb    = pass[(p+6)*8 +: 8];
            wire              thru  = pb[7] & ~multi;
            wire              b     = pb[6] & |(o & v);
            wire              dsel  = pb[4] & DIRECT_MASK[p+6] & ((DIRECT_SRC == 16) | pb[3]);
            wire              dv    = (DIRECT_SRC == 16) ? pads[pb[3:0]] : ui_in[pb[2:0]];
            wire              sv    = dsel ? dv : xs[pb[3:0]];   // direct or two flops late
            assign uo_out[p] = thru ? sv ^ b : (multi ? &(~o | v) : |(o & v));
        end
    endgenerate

    assign uo_out[0] = front_miso | (|uo_p[0 +: NCORES]);
    assign uo_out[1] = |uo_p[NCORES +: NCORES];

    // ---- tile inputs (16.1, 18.3) --------------------------------------------
    wire [7:3] ui_hi;
    generate
        for (p = 0; p < 5; p = p + 1) begin : lp
            wire [7:0] lb = loop[p*8 +: 8];
            assign ui_hi[3 + p] = lb[7] ? uo_out[lb[2:0]] : ui_in[3 + p];
        end
        for (k = 0; k < NCORES; k = k + 1) begin : tui
            assign ui_t[k*8 +: 8] = {ui_hi, ui_in[2] | ~sel[k], ui_in[1:0]};
        end
    endgenerate
endmodule
