/*
 * REVIEW SKETCH (review/p3/c_bitflip): a hardware-timed bit flip for the
 * crossbar's pass-through. Not part of the chip; see SECTION.md beside it.
 *
 * Counts N edges on one synchronised input pin, waits D clocks (optional),
 * then raises `hf` for exactly M clocks. keyer_xbar inverts, during those
 * clocks, every passed-through pin whose PASS byte has bit 5 set.
 *
 * Written by the host through two front-end registers that every tile
 * already ignores (0x76 and 0x77 decode as front-end registers today):
 *   0x76 FLIPN  data byte i: byte i of {D, M, N} (N first, least significant
 *               byte first), at the end of e + 4 of that byte, as OWN/PASS
 *   0x77 FLIPC  byte 0: [7] ARM  [6] REPEAT  [5] FALL  [4] RISE  [3:0] SRC
 *               read: [7] busy (armed and not finished)  [6:0] as written
 *
 * Cycle timing. x(c) = xs(c)[SRC], the level a pass-through of SRC shows on
 * its output pad during cycle c (SEMANTICS 18.1: pad(c - 2)). An edge is
 * seen in cycle c when x(c) != x(c - 1) with the selected polarity, and it
 * is counted if the unit is counting during c. Let c be the cycle the Nth
 * counted edge is seen. Then
 *     hf = 1 during cycles c + 1 + D .. c + D + M, and 0 otherwise:
 * the passed copy is inverted from the second cycle of the level that
 * edge brought (D = 0), for exactly M cycles. N = 0, M = 0 mean 2^width.
 * A FLIPC write with ARM = 1 (end of cycle w) starts counting in w + 2 (in
 * w + 1 the edge detector still holds the old SRC's last level, so that
 * cycle is skipped) and restarts a unit that is busy; with ARM = 0 it stops
 * it (hf = 0 from w + 1). After the flip: REPEAT = 1 counts N edges again from the cycle
 * after the flip's last; REPEAT = 0 goes idle (busy reads 0).
 *
 * Parameters: NB, MB bytes of N and M (1 or 2), DB bytes of D (0, 1 or 2).
 * SHADOW = 1 keeps N, M, D in registers of their own (re-arm by FLIPC
 * alone, REPEAT works). SHADOW = 0 counts in the registers the host
 * writes: one shot, FLIPN must be rewritten before each ARM, no REPEAT,
 * and DB must be 0.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_flip #(
    parameter NB = 2,
    parameter MB = 2,
    parameter DB = 0,
    parameter SHADOW = 1
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] xs,         // the crossbar's synchroniser (18.1)
    input  wire        cfg_we,     // FLIPN data byte cfg_idx is written (end of e + 4)
    input  wire [3:0]  cfg_idx,
    input  wire        ctl_we,     // FLIPC byte 0 is written
    input  wire [7:0]  wdata,
    output wire        hf,         // invert the opted-in passed pins this cycle
    output wire [7:0]  status
);
    localparam NW = 8 * NB;
    localparam MW = 8 * MB;
    localparam TW = (DB > MB) ? 8 * DB : MW;           // the shared timer
    localparam CB = NB + MB + DB;                      // bytes of FLIPN
    localparam [1:0] S_IDLE = 2'd0, S_COUNT = 2'd1, S_DELAY = 2'd2, S_FLIP = 2'd3;

    reg [6:0]      ctl;            // REPEAT, FALL, RISE, SRC[3:0]
    reg [1:0]      st;
    reg            xd;             // x one cycle ago
    reg            skip;           // the cycle after a FLIPC write: xd is the old SRC's
    reg [NW-1:0]   cn;             // edges still to see
    reg [TW-1:0]   ct;             // clocks still to wait (delay) or to flip
    reg [8*CB-1:0] cfg;            // SHADOW: {D, M, N} as written

    wire x  = xs[ctl[3:0]];
    wire ev = ~skip & ((ctl[4] & x & ~xd) | (ctl[5] & ~x & xd));

    // N, M and D out of cfg, M and D zero-extended to the timer's width
    wire [NW-1:0] n_w = cfg[NW-1:0];
    wire [15:0]   m16, d16;
    generate
        if (MB == 1) begin : g_m1
            assign m16 = {8'd0, cfg[NW +: 8]};
        end else begin : g_m2
            assign m16 = cfg[NW +: 16];
        end
        if (DB == 0) begin : g_d0
            assign d16 = 16'd0;
        end else if (DB == 1) begin : g_d1
            assign d16 = {8'd0, cfg[NW + MW +: 8]};
        end else begin : g_d2
            assign d16 = cfg[NW + MW +: 16];
        end
    endgenerate
    wire [TW-1:0] m_t = m16[TW-1:0];
    wire [TW-1:0] d_t = d16[TW-1:0];
    wire          has_d = (SHADOW != 0) && (d16 != 16'd0);

    assign hf     = (st == S_FLIP);
    assign status = {st != S_IDLE, ctl};

    integer i;
    always @(posedge clk) begin
        if (!rst_n) begin
            ctl <= 7'd0; st <= S_IDLE; xd <= 1'b0; skip <= 1'b0;
            cn <= {NW{1'b0}}; ct <= {TW{1'b0}}; cfg <= {(8*CB){1'b0}};
        end else begin
            xd <= x;
            skip <= ctl_we;
            // ---- the engine ------------------------------------------------
            case (st)
                S_COUNT: if (ev) begin
                    if (cn == {{(NW-1){1'b0}}, 1'b1}) begin
                        if (has_d) begin
                            st <= S_DELAY; ct <= d_t;
                        end else begin
                            st <= S_FLIP;
                            if (SHADOW != 0) ct <= m_t;
                        end
                    end else cn <= cn - 1'b1;
                end
                S_DELAY: begin
                    if (ct == {{(TW-1){1'b0}}, 1'b1}) begin st <= S_FLIP; ct <= m_t; end
                    else ct <= ct - 1'b1;
                end
                S_FLIP: begin
                    if (ct == {{(TW-1){1'b0}}, 1'b1}) begin
                        if (SHADOW != 0 && ctl[6]) begin st <= S_COUNT; cn <= n_w; end
                        else st <= S_IDLE;
                    end else ct <= ct - 1'b1;
                end
                default: ;
            endcase
            // ---- host writes (they win over the engine) ----------------------
            if (cfg_we) begin
                for (i = 0; i < CB; i = i + 1)
                    if (cfg_idx == i[3:0]) begin
                        if (SHADOW != 0) cfg[8*i +: 8] <= wdata;
                        else if (i < NB) cn[8*i +: 8] <= wdata;
                        else ct[8*(i-NB) +: 8] <= wdata;
                    end
            end
            if (ctl_we) begin
                ctl <= wdata[6:0];
                st  <= wdata[7] ? S_COUNT : S_IDLE;
                if (SHADOW != 0) cn <= n_w;
            end
        end
    end
endmodule
