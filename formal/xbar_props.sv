// keyer_xbar against SEMANTICS 16.1, 16.3 and 18 (D-062, D-073, D-075),
// written from the spec, not from keyer_xbar.v. The crossbar has one piece
// of state, its two-flop synchroniser xs (18.1); every other output is a
// function of the inputs of the same cycle. All inputs are free in every
// cycle (own, pass, loop, sel and every tile output change at will); reset
// in the first cycle only, and again whenever rst_n is low.
//
// 1. Reference: every pad and every tile's ui_in equals a model of the
//    spec's tables: 18.1 (xs(c) = pad(c - 2), 0 in cycles 0 and 1, kept here
//    as an unreset pad history and a cycle count, not as a reset shift
//    register), 18.2 (pass-through: en, not shared, xs[src] XOR the
//    exclusive owner's bit when x = 1; uio_oe = 1), 16.3 otherwise (uio:
//    unowned / one owner / wired-AND; uo[2..7]: 0 / the owner / AND of
//    owners; uo[0] = front-end MISO | OR of uo_k[0]; uo[1] = OR of
//    uo_k[1]), 16.1 and 18.3 for the tiles (ui[2] = CS_n | ~sel[k];
//    ui[3 + j] = the reference's uo[q] when loop[j] is enabled, else the
//    pad; ui[0..1] the pads). The tile-input reference is built from the
//    pads, sel, loop and the uo outputs only, which is 18.4's fourth
//    bullet.
// 2. 18.4, first bullet: with every pass[P][7] = 0 and every loop[j][7] = 0
//    the crossbar equals keyer-s0's (formal/legacy_s0_xbar/keyer_xbar.v,
//    byte-identical to src/keyer_xbar.v at branch multi, renamed
//    keyer_xbar_s0 by xbar.sby) on every pad, uo[0] included (the MISO
//    exemption of 18.4 concerns the front end's registers, not this
//    module, whose front_miso input is shared), and every tile's ui_in is
//    the s0 top's {ui[7:3], ui[2] | ~sel[k], ui[1:0]}.
// 3. 18.4, third bullet and 16.3's properties: a pin not passed through
//    that is unowned is released (uio) or 0 (uo); a uio pad driven high
//    that is not passed through has exactly one owner; a shared uio pin is
//    never driven high, passed through or not; a uio pad driven high has
//    exactly one owner or is passed through.
// 4. Non-interference (16.3, 18.4 second bullet): a second crossbar sees
//    the same inputs except tile K's outputs (any K, any values). Every
//    pad whose owner mask leaves out K is the same in both (uo[0] and
//    uo[1] excepted, which every tile drives by 16.2's OR); a pin passed
//    through without XOR is the same in both whoever owns it; so a
//    passed-through pad depends on no tile other than its exclusive owner.
// own[i*N + k] is bit k of OWN byte i and pass[i*8 +: 8] PASS byte i;
// i = 0..7 is uio[i], i = 8..13 uo[i-6]. loop[j*8 +: 8] is LOOP byte j.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module xbar_props #(parameter N = 2) (
    input wire            clk,
    input wire            rst_n,
    input wire [7:0]      ui_in,
    input wire [7:0]      uio_in,
    input wire [N-1:0]    sel,
    input wire [14*N-1:0] own,
    input wire [14*8-1:0] pass,
    input wire [5*8-1:0]  loop,
    input wire [8*N-1:0]  uo_t,
    input wire [8*N-1:0]  uio_out_t,
    input wire [8*N-1:0]  uio_oe_t,
    input wire            front_miso,
    // the second crossbar's tile K outputs
    input wire [7:0]      uo_x,
    input wire [7:0]      uio_out_x,
    input wire [7:0]      uio_oe_x,
    input wire [3:0]      kx
);
    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    always @(*) if (init) assume (!rst_n);

    wire [7:0] uo_out, uio_out, uio_oe;
    wire [8*N-1:0] ui_t;
    keyer_xbar #(.NCORES(N)) dut (
        .clk(clk), .rst_n(rst_n), .ui_in(ui_in), .uio_in(uio_in), .sel(sel),
        .own(own), .pass(pass), .loop(loop),
        .uo_t(uo_t), .uio_out_t(uio_out_t), .uio_oe_t(uio_oe_t), .front_miso(front_miso),
        .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe), .ui_t(ui_t));

    // tile K's outputs replaced
    reg [8*N-1:0] uo_t2, uio_out_t2, uio_oe_t2;
    integer j;
    always @* begin
        uo_t2 = uo_t; uio_out_t2 = uio_out_t; uio_oe_t2 = uio_oe_t;
        for (j = 0; j < N; j = j + 1)
            if (j == kx) begin
                uo_t2[j*8 +: 8] = uo_x;
                uio_out_t2[j*8 +: 8] = uio_out_x;
                uio_oe_t2[j*8 +: 8] = uio_oe_x;
            end
    end
    wire [7:0] uo_out2, uio_out2, uio_oe2;
    wire [8*N-1:0] ui_t2;
    keyer_xbar #(.NCORES(N)) dut2 (
        .clk(clk), .rst_n(rst_n), .ui_in(ui_in), .uio_in(uio_in), .sel(sel),
        .own(own), .pass(pass), .loop(loop),
        .uo_t(uo_t2), .uio_out_t(uio_out_t2), .uio_oe_t(uio_oe_t2), .front_miso(front_miso),
        .uo_out(uo_out2), .uio_out(uio_out2), .uio_oe(uio_oe2), .ui_t(ui_t2));

    // keyer-s0's crossbar (16.3, combinational) on the same inputs
    wire [7:0] uo_s0, uio_out_s0, uio_oe_s0;
    keyer_xbar_s0 #(.NCORES(N)) s0 (
        .own(own), .uo_t(uo_t), .uio_out_t(uio_out_t), .uio_oe_t(uio_oe_t),
        .front_miso(front_miso), .uo_out(uo_s0), .uio_out(uio_out_s0), .uio_oe(uio_oe_s0));

    // ---- 18.1: xs(c) = pad(c - 2), 0 for cycles 0 and 1 ----------------------
    reg [15:0] pad1, pad2;          // the pads one and two cycles ago (no reset)
    reg [1:0]  cyc;                 // cycles since reset, saturating at 2
    always @(posedge clk) begin
        pad1 <= {ui_in, uio_in};
        pad2 <= pad1;
        if (!rst_n) cyc <= 2'd0;
        else if (cyc != 2'd2) cyc <= cyc + 2'd1;
    end
    wire [15:0] r_xs = (cyc == 2'd2) ? pad2 : 16'd0;

    // ---- the reference, from the tables ---------------------------------------
    function integer ones(input [N-1:0] v);
        integer b;
        begin
            ones = 0;
            for (b = 0; b < N; b = b + 1) ones = ones + v[b];
        end
    endfunction

    reg [7:0] r_oe, r_out, r_uo, thru;
    reg [8*N-1:0] r_ui;
    reg [7:0] pb, lb;
    reg [N-1:0] m;
    reg [4:0] r_hi;
    integer p, k, cnt;
    reg any_pull, all_hi, orv, own_bit;
    always @* begin
        thru = 8'd0;
        for (p = 0; p < 8; p = p + 1) begin
            m = own[p*N +: N];
            pb = pass[p*8 +: 8];
            cnt = 0; any_pull = 0; own_bit = 0;
            for (k = 0; k < N; k = k + 1) begin
                if (m[k]) begin
                    cnt = cnt + 1;
                    own_bit = uio_out_t[k*8 + p];
                    if (uio_oe_t[k*8 + p] && !uio_out_t[k*8 + p]) any_pull = 1;
                end
            end
            r_oe[p] = 0; r_out[p] = 0;
            if (pb[7] && cnt < 2) begin
                thru[p] = 1;
                r_oe[p] = 1;
                r_out[p] = r_xs[pb[3:0]] ^ (pb[6] && cnt == 1 && own_bit);
            end else if (cnt == 1) begin
                for (k = 0; k < N; k = k + 1)
                    if (m[k]) begin r_oe[p] = uio_oe_t[k*8 + p]; r_out[p] = uio_out_t[k*8 + p]; end
            end else if (cnt >= 2) begin
                r_oe[p] = any_pull; r_out[p] = 0;
            end
        end
        orv = front_miso;
        for (k = 0; k < N; k = k + 1) orv = orv | uo_t[k*8];
        r_uo[0] = orv;
        orv = 0;
        for (k = 0; k < N; k = k + 1) orv = orv | uo_t[k*8 + 1];
        r_uo[1] = orv;
        for (p = 2; p < 8; p = p + 1) begin
            m = own[(p + 6)*N +: N];
            pb = pass[(p + 6)*8 +: 8];
            cnt = 0; all_hi = 1; own_bit = 0;
            for (k = 0; k < N; k = k + 1)
                if (m[k]) begin
                    cnt = cnt + 1;
                    own_bit = uo_t[k*8 + p];
                    if (!uo_t[k*8 + p]) all_hi = 0;
                end
            if (pb[7] && cnt < 2) begin
                r_uo[p] = r_xs[pb[3:0]] ^ (pb[6] && cnt == 1 && own_bit);
            end else
                r_uo[p] = (cnt == 0) ? 1'b0 : all_hi;
        end
        // 16.1, 18.3: what every tile receives
        for (j = 0; j < 5; j = j + 1) begin
            lb = loop[j*8 +: 8];
            r_hi[j] = lb[7] ? r_uo[lb[2:0]] : ui_in[3 + j];
        end
        for (k = 0; k < N; k = k + 1)
            r_ui[k*8 +: 8] = {r_hi, ui_in[2] | ~sel[k], ui_in[1:0]};
    end

    // the "every enable 0" condition of 18.4 and the s0 top's tile inputs
    reg all_off;
    reg [8*N-1:0] ui_s0;
    always @* begin
        all_off = 1;
        for (p = 0; p < 14; p = p + 1) if (pass[p*8 + 7]) all_off = 0;
        for (p = 0; p < 5; p = p + 1) if (loop[p*8 + 7]) all_off = 0;
        for (k = 0; k < N; k = k + 1)
            ui_s0[k*8 +: 8] = {ui_in[7:3], ui_in[2] | ~sel[k], ui_in[1:0]};
    end

    integer q;
    always @* if (!init) begin
        // 1. the tables
        assert (uio_oe == r_oe);
        assert (uio_out == r_out);
        assert (uo_out == r_uo);
        assert (ui_t == r_ui);
        // 2. every enable 0: keyer-s0's crossbar and tile inputs
        if (all_off) begin
            assert (uo_out == uo_s0);
            assert (uio_out == uio_out_s0);
            assert (uio_oe == uio_oe_s0);
            assert (ui_t == ui_s0);
        end
        for (q = 0; q < 8; q = q + 1) begin
            // 3. 16.3 for pins not passed through; 18.4's uio rules for all
            if (!thru[q]) begin
                if (uio_oe[q] && uio_out[q]) assert (ones(own[q*N +: N]) == 1);
                if (ones(own[q*N +: N]) == 0) assert (!uio_oe[q] && !uio_out[q]);
            end
            if (ones(own[q*N +: N]) >= 2) assert (!uio_out[q] && !thru[q]);
            if (uio_oe[q] && uio_out[q]) assert (ones(own[q*N +: N]) == 1 || thru[q]);
            // 4. tile kx reaches only the pins it owns; a pin passed through
            //    without XOR depends on no tile
            if (kx < N && !own[q*N + kx]) begin
                assert (uio_oe2[q] == uio_oe[q]);
                assert (uio_out2[q] == uio_out[q]);
            end
            if (thru[q] && !pass[q*8 + 6]) begin
                assert (uio_oe2[q] == uio_oe[q] && uio_oe[q]);
                assert (uio_out2[q] == uio_out[q]);
            end
        end
        for (q = 2; q < 8; q = q + 1) begin
            if (ones(own[(q + 6)*N +: N]) == 0 && !pass[(q + 6)*8 + 7]) assert (!uo_out[q]);
            if (kx < N && !own[(q + 6)*N + kx]) assert (uo_out2[q] == uo_out[q]);
            if (pass[(q + 6)*8 + 7] && !pass[(q + 6)*8 + 6] && ones(own[(q + 6)*N +: N]) < 2)
                assert (uo_out2[q] == uo_out[q]);
        end
    end
endmodule
