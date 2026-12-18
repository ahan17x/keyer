// Formal properties for keyer_crc, the CRC unit of SEMANTICS 15.10
// (DECISIONS D-093), proved by crc.sby. Every input free in every cycle
// except a reset in cycle 0 and at most one write strobe per cycle (the
// core sends one instruction's strobe per cycle; the threads execute in
// different cycles, 15.10).
//   K1 after reset crc_r = crc_p = 0;
//   K2 CRCB: crc_r is the byte-at-once reference below on the values of the
//      previous cycle: x = crc_r ^ rs[7:0], then eight shifts of x right,
//      each XORed with crc_p when the bit shifted out is 1 (the textbook
//      table-free reflected byte update, not the bit-serial form of the RTL);
//   K3 CRC1: crc_r = cstep(crc_r, rs[0]) as 15.10 writes it;
//   K4 CRCWL / CRCWH / CRCPL / CRCPH write exactly their half, and with no
//      strobe both registers hold (nothing else touches the unit).
`default_nettype none
module crc_props (
    input wire        clk,
    input wire        rst_n,
    input wire        b_we, one_we, rl_we, rh_we, pl_we, ph_we,
    input wire [15:0] wdata
);
    wire [31:0] crc_r, crc_p;
    keyer_crc dut (
        .clk (clk), .rst_n (rst_n), .b_we (b_we), .one_we (one_we),
        .rl_we (rl_we), .rh_we (rh_we), .pl_we (pl_we), .ph_we (ph_we),
        .wdata (wdata), .crc_r (crc_r), .crc_p (crc_p));

    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    always @(*) if (init) assume(!rst_n);
    wire [5:0] we = {b_we, one_we, rl_we, rh_we, pl_we, ph_we};
    always @(*) assume((we & (we - 6'd1)) == 6'd0);

    function [31:0] f_byte(input [31:0] r, input [7:0] d, input [31:0] p);
        integer k;
        reg [31:0] x;
        begin
            x = r ^ {24'd0, d};
            for (k = 0; k < 8; k = k + 1)
                x = x[0] ? ((x >> 1) ^ p) : (x >> 1);
            f_byte = x;
        end
    endfunction

    // previous cycle's inputs and state, registered whole
    reg        p_rst, p_b, p_one, p_rl, p_rh, p_pl, p_ph;
    reg [15:0] p_w;
    reg [31:0] p_r, p_p, p_ref8, p_ref1;
    always @(posedge clk) begin
        p_rst <= !rst_n;
        {p_b, p_one, p_rl, p_rh, p_pl, p_ph} <= we;
        p_w <= wdata; p_r <= crc_r; p_p <= crc_p;
        p_ref8 <= f_byte(crc_r, wdata[7:0], crc_p);
        p_ref1 <= {1'b0, crc_r[31:1]} ^ ((crc_r[0] ^ wdata[0]) ? crc_p : 32'd0);
    end

    always @(*) if (!init) begin
        if (p_rst) assert(crc_r == 32'd0 && crc_p == 32'd0);                  // K1
        else begin
            if (p_b)   assert(crc_r == p_ref8);                                 // K2
            if (p_one) assert(crc_r == p_ref1);                                 // K3
            if (p_rl)  assert(crc_r == {p_r[31:16], p_w});                      // K4
            if (p_rh)  assert(crc_r == {p_w, p_r[15:0]});
            if (!(p_b || p_one || p_rl || p_rh)) assert(crc_r == p_r);
            if (p_pl)  assert(crc_p == {p_p[31:16], p_w});
            if (p_ph)  assert(crc_p == {p_w, p_p[15:0]});
            if (!(p_pl || p_ph)) assert(crc_p == p_p);
        end
    end
endmodule
