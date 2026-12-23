/*
 * REVIEW SKETCH (review/p3/a_crc): keyer_crc.v of this directory with the
 * number of steps the "byte" strobe b_we performs made a parameter, to size
 * cheaper variants of stage 3a (STEPS = 8 is the unit as specified, D-093;
 * 4 would be a nibble instruction, two slots a byte; 1 leaves CRC1 only).
 * Not a proposal for the encoding: only the datapath is sized.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_crc_steps #(
    parameter STEPS = 8        // steps CRCB does in a slot: 1, 2, 4 or 8
) (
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
            if (b_we)   crc_r <= (STEPS == 8) ? s8 : (STEPS == 4) ? s4 : (STEPS == 2) ? s2 : s1;
            if (one_we) crc_r <= s1;
            if (rl_we)  crc_r[15:0]  <= wdata;
            if (rh_we)  crc_r[31:16] <= wdata;
            if (pl_we)  crc_p[15:0]  <= wdata;
            if (ph_we)  crc_p[31:16] <= wdata;
        end
    end
endmodule
