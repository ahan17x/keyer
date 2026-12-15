/*
 * Keyer-N pin crossbar (SEMANTICS 16.3, DECISIONS D-062). Combinational.
 *
 * own[i*NCORES +: NCORES] is the owner mask of OWN byte i (keyer_front):
 * i = 0..7 is uio[i], i = 8..13 is uo[i-6]. For a uio pin:
 *   no owner        oe 0, out 0
 *   one owner k     oe_k, out_k (push-pull or open-drain passes through)
 *   two or more     wired-AND: oe = OR over owners of (oe_k & ~out_k), out 0
 * For uo[2..7]: no owner 0, one owner uo_k, several the AND of the owners'.
 * The host pins are combined here too, so the top is wiring only:
 *   uo[0] = front-end MISO | OR over k of uo_k[0]
 *   uo[1] = OR over k of uo_k[1]  (IRQ)
 * Tile outputs are packed tile-major: uo_t[k*8 +: 8] is tile k's uo_out.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_xbar #(
    parameter NCORES = 2
) (
    input  wire [14*NCORES-1:0] own,
    input  wire [8*NCORES-1:0]  uo_t,
    input  wire [8*NCORES-1:0]  uio_out_t,
    input  wire [8*NCORES-1:0]  uio_oe_t,
    input  wire                 front_miso,
    output wire [7:0]           uo_out,
    output wire [7:0]           uio_out,
    output wire [7:0]           uio_oe
);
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
            assign uio_oe[p]  = multi ? |(o & oe & ~out) : |(o & oe);
            assign uio_out[p] = ~multi & |(o & out);
        end

        for (p = 2; p < 8; p = p + 1) begin : outs
            wire [NCORES-1:0] o     = own[(p+6)*NCORES +: NCORES];
            wire              multi = |(o & (o - 1'b1));
            wire [NCORES-1:0] v     = uo_p[p*NCORES +: NCORES];
            assign uo_out[p] = multi ? &(~o | v) : |(o & v);
        end
    endgenerate

    assign uo_out[0] = front_miso | (|uo_p[0 +: NCORES]);
    assign uo_out[1] = |uo_p[NCORES +: NCORES];
endmodule
