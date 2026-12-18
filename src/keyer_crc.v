/*
 * Keyer CRC unit (SEMANTICS 0.13 section 15.10, DECISIONS D-093): stage 3a,
 * in the 512-word tile only (section 19). One unit per tile, shared by both
 * threads; separate from the serializer's CRC registers (15.1).
 *
 * State: crc_r (the register) and crc_p (the polynomial), 32 bits each,
 * reset to 0 by rst_n and touched by nothing else (no soft reset, RUN
 * write, HALT, STOP or SERCFG).
 *
 * Step: cstep(r, b): fb = r[0] ^ b; r' = r >> 1; if fb: r' ^= crc_p (the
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
    // chain[32i +: 32]: crc_r after i steps with wdata[0] .. wdata[i-1]
    wire [32*9-1:0] chain;
    assign chain[31:0] = crc_r;
    genvar i;
    generate
        for (i = 0; i < 8; i = i + 1) begin : g_step
            wire [31:0] r  = chain[32*i +: 32];
            wire        fb = r[0] ^ wdata[i];
            assign chain[32*(i+1) +: 32] = {1'b0, r[31:1]} ^ (crc_p & {32{fb}});
        end
    endgenerate

    always @(posedge clk) begin
        if (!rst_n) begin
            crc_r <= 32'd0;
            crc_p <= 32'd0;
        end else begin
            if (b_we)   crc_r <= chain[32*8 +: 32];
            if (one_we) crc_r <= chain[32*1 +: 32];
            if (rl_we)  crc_r[15:0]  <= wdata;
            if (rh_we)  crc_r[31:16] <= wdata;
            if (pl_we)  crc_p[15:0]  <= wdata;
            if (ph_we)  crc_p[31:16] <= wdata;
        end
    end
endmodule
