/*
 * Keyer CRC unit (SEMANTICS 0.13 section 15.10, DECISIONS D-093): stage 3a,
 * in the 512-word tile only (section 19). One unit per tile, shared by both
 * threads; separate from the serializer's CRC registers (15.1).
 *
 * REVIEW SKETCH (review/p3/a_crc): origin/s3a's src/keyer_crc.v with the
 * eight unrolled steps restructured so that no signal is both read and
 * written by the step logic. s3a held the nine intermediate values in one
 * 288-bit vector `chain`, each generate stage reading one slice and
 * assigning the next; Verilator 5.020 (the check workflow's) orders
 * combinational logic per variable, sees chain -> chain, and reports
 * UNOPTFLAT (check 51012175450). Here every stage's result is its own
 * 32-bit wire (s1 .. s8), computed by the function cstep of 15.10, so the
 * dependency graph is a line: crc_r -> s1 -> s2 -> ... -> s8. Ports, state
 * and behaviour are unchanged (review/p3/a_crc/equiv.sh: every flop input
 * and output bit proved equal to s3a's module).
 *
 * State: crc_r (the register) and crc_p (the polynomial), 32 bits each,
 * reset to 0 by rst_n and touched by nothing else (no soft reset, RUN
 * write, HALT, STOP or SERCFG).
 *
 * Step: cstep(r, p, b): fb = r[0] ^ b; r' = r >> 1; if fb: r' ^= p (the
 * reflected, least-significant-bit-first form). CRCB is eight steps with
 * rs[0] .. rs[7], unrolled in one cycle; CRC1 is the first of them alone.
 *
 * The core decodes the instruction (through the header names) and sends one
 * strobe per write, already gated by "the thread executes"; the instructions
 * never block, and the two threads execute in different cycles, so at most
 * one strobe is set in a cycle. The reads (CRCRL, CRCRH) are in the core,
 * from crc_r.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_crc (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        b_we,       // CRCB rs:  crc_r <= eight steps, rs[0] first
    input  wire        one_we,     // CRC1 rs:  crc_r <= cstep(crc_r, rs[0])
    input  wire        rl_we,      // CRCWL rs: crc_r[15:0]  <= rs
    input  wire        rh_we,      // CRCWH rs: crc_r[31:16] <= rs
    input  wire        pl_we,      // CRCPL rs: crc_p[15:0]  <= rs
    input  wire        ph_we,      // CRCPH rs: crc_p[31:16] <= rs
    input  wire [15:0] wdata,      // rs
    output reg  [31:0] crc_r,
    output reg  [31:0] crc_p
);
    // one reflected step of 15.10 with polynomial p and data bit b
    function [31:0] cstep;
        input [31:0] r;
        input [31:0] p;
        input        b;
        begin
            cstep = {1'b0, r[31:1]} ^ (p & {32{r[0] ^ b}});
        end
    endfunction

    // s<i>: crc_r after i steps with wdata[0] .. wdata[i-1]; one wire per
    // stage, each read only by the next stage (and s1, s8 by the register)
    wire [31:0] s1 = cstep(crc_r, crc_p, wdata[0]);
    wire [31:0] s2 = cstep(s1,    crc_p, wdata[1]);
    wire [31:0] s3 = cstep(s2,    crc_p, wdata[2]);
    wire [31:0] s4 = cstep(s3,    crc_p, wdata[3]);
    wire [31:0] s5 = cstep(s4,    crc_p, wdata[4]);
    wire [31:0] s6 = cstep(s5,    crc_p, wdata[5]);
    wire [31:0] s7 = cstep(s6,    crc_p, wdata[6]);
    wire [31:0] s8 = cstep(s7,    crc_p, wdata[7]);

    always @(posedge clk) begin
        if (!rst_n) begin
            crc_r <= 32'd0;
            crc_p <= 32'd0;
        end else begin
            if (b_we)   crc_r <= s8;
            if (one_we) crc_r <= s1;
            if (rl_we)  crc_r[15:0]  <= wdata;
            if (rh_we)  crc_r[31:16] <= wdata;
            if (pl_we)  crc_p[15:0]  <= wdata;
            if (ph_we)  crc_p[31:16] <= wdata;
        end
    end
endmodule
