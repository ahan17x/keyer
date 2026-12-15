// keyer_xbar against SEMANTICS 16.3 (D-062). The crossbar is combinational,
// so every property is over all inputs at once: a depth-1 proof covers
// every case. Written from the spec's table, not from keyer_xbar.v.
//
// 1. Reference: every pad equals the table of 16.3 (uio: unowned / one
//    owner / wired-AND; uo[2..7]: 0 / the owner / AND of owners; uo[0] =
//    front-end MISO | OR of uo_k[0]; uo[1] = OR of uo_k[1]).
// 2. The properties 16.3 lists: a pad driven high has exactly one owner;
//    a shared pin is never driven high; an unowned pin is released.
// 3. Non-interference: a second crossbar sees the same inputs except tile
//    K's outputs, any K, any values. Every pad whose owner mask leaves out K
//    is the same in both (uo[0] and uo[1] excepted, which every tile drives
//    by 16.2's OR).
// own[i*N + k] is bit k of OWN byte i; i = 0..7 is uio[i], i = 8..13 uo[i-6].
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module xbar_props #(parameter N = 2) (
    input wire [14*N-1:0] own,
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
    wire [7:0] uo_out, uio_out, uio_oe;
    keyer_xbar #(.NCORES(N)) dut(
        .own(own), .uo_t(uo_t), .uio_out_t(uio_out_t), .uio_oe_t(uio_oe_t),
        .front_miso(front_miso), .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe));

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
    keyer_xbar #(.NCORES(N)) dut2(
        .own(own), .uo_t(uo_t2), .uio_out_t(uio_out_t2), .uio_oe_t(uio_oe_t2),
        .front_miso(front_miso), .uo_out(uo_out2), .uio_out(uio_out2), .uio_oe(uio_oe2));

    // the reference, written from the table
    reg [7:0] r_oe, r_out, r_uo;
    reg [N-1:0] m;
    integer p, k, cnt;
    reg any_pull, all_hi, orv;
    always @* begin
        for (p = 0; p < 8; p = p + 1) begin
            m = own[p*N +: N];
            cnt = 0; any_pull = 0;
            for (k = 0; k < N; k = k + 1) begin
                if (m[k]) begin
                    cnt = cnt + 1;
                    if (uio_oe_t[k*8 + p] && !uio_out_t[k*8 + p]) any_pull = 1;
                end
            end
            r_oe[p] = 0; r_out[p] = 0;
            if (cnt == 1) begin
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
            cnt = 0; all_hi = 1;
            for (k = 0; k < N; k = k + 1)
                if (m[k]) begin
                    cnt = cnt + 1;
                    if (!uo_t[k*8 + p]) all_hi = 0;
                end
            r_uo[p] = (cnt == 0) ? 1'b0 : all_hi;
        end
    end

    function integer ones(input [N-1:0] v);
        integer b;
        begin
            ones = 0;
            for (b = 0; b < N; b = b + 1) ones = ones + v[b];
        end
    endfunction

    integer q;
    always @* begin
        // 1. the table
        assert (uio_oe == r_oe);
        assert (uio_out == r_out);
        assert (uo_out == r_uo);
        for (q = 0; q < 8; q = q + 1) begin
            // 2. driven high: exactly one owner; shared: never high; unowned: released
            if (uio_oe[q] && uio_out[q]) assert (ones(own[q*N +: N]) == 1);
            if (ones(own[q*N +: N]) >= 2) assert (!uio_out[q]);
            if (ones(own[q*N +: N]) == 0) assert (!uio_oe[q] && !uio_out[q]);
            // 3. tile kx reaches only the pins it owns
            if (kx < N && !own[q*N + kx]) begin
                assert (uio_oe2[q] == uio_oe[q]);
                assert (uio_out2[q] == uio_out[q]);
            end
        end
        for (q = 2; q < 8; q = q + 1) begin
            if (ones(own[(q + 6)*N +: N]) == 0) assert (!uo_out[q]);
            if (kx < N && !own[(q + 6)*N + kx]) assert (uo_out2[q] == uo_out[q]);
        end
    end
endmodule
