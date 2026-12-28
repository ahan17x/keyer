// Task chip_T (2026-12-28): the chip's own pads. The top is the frozen one
// with the chip's parameters (three tiles, tile 0 with 512 words: NCORES = 3
// and MEM512 = 1, src/config.json), the front end and the crossbar are the
// frozen modules, and each tile is a stand-in with free outputs. Written
// from SEMANTICS 16.1 to 16.3 and 18, not from the RTL.
//   T1  every pad is, in the same cycle, what the tables of 16.3 and 18.2
//       make of the ports of the tiles named in OWN; a passed-through pad is
//       its source pad two cycles earlier (18.1)
//   T2  every input port of every tile is the pad of the same cycle, with
//       CS_n gated by sel and ui[3..7] looped back where LOOP says so
//       (16.1, 18.3)
//   T3  sel, OWN, PASS and LOOP hold what the host's bytes wrote, from the
//       cycle 16.2 states (end of e + 4; sel when CS_n is seen high)
//   T4  uo[0]: the front end's own read bytes, ORed with the tiles' MISO;
//       uo[1]: the tiles' IRQs (16.2)
// The host keeps to 10.1 (assumed below): outside it the front end is
// undefined.
`define H_CSN ui_in[2]
    localparam N = NCORES;
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    always @(*) if (!r_pv) assume(!rst_n);
    wire r_ok = r_pv && rst_n;
`include "spi_ref.svh"
    // 10.1's constraints on the pads
    reg [2:0] c_sck, c_csn;                         // cycles SCK, CS_n has held its level, 0 to 4 or more
    reg       c_sq, c_cq;
    always @(posedge clk) begin
        c_sq <= ui_in[0]; c_cq <= ui_in[2];
        if (!r_ok) begin c_sck <= 3'd0; c_csn <= 3'd0; end
        else begin
            c_sck <= ui_in[0] != c_sq ? 3'd1 : c_sck == 3'd4 ? 3'd4 : c_sck + 3'd1;
            c_csn <= ui_in[2] != c_cq ? 3'd1 : c_csn == 3'd4 ? 3'd4 : c_csn + 3'd1;
        end
    end
    always @(*) begin
        if (!rst_n) assume(ui_in[2] && !ui_in[0]);                                // CS_n high in reset
        if (r_ok) begin
            if (ui_in[0] != c_sq) assume(c_sck == 3'd4);                          // half-periods of 4 cycles
            if (ui_in[2] != c_cq) assume(!ui_in[0] && !c_sq && c_sck == 3'd4);    // SCK low when CS_n moves
            if (c_cq && !ui_in[2]) assume(c_csn == 3'd4);                         // CS_n high for 4 cycles
        end
    end
    // T3
    reg [14*N-1:0] t_own;
    reg [111:0]    t_pass;
    reg [39:0]     t_loop;
    reg [N-1:0]    t_sel, t_nxt;
    reg            t_pend, t_w;                     // a byte written takes effect at the end of e + 4
    reg [6:0]      t_reg;
    reg [3:0]      t_i;
    reg [7:0]      t_b;
    integer i, i1, i2;                              // one loop variable per block
    always @(posedge clk) begin
        t_w <= rst_n && h_on && h_done && !h_cmd && h_wr; t_reg <= h_reg; t_i <= h_nd; t_b <= h_byte;
        if (!rst_n) begin
            t_own <= {14{{{(N-1){1'b0}}, 1'b1}}}; t_pass <= 112'd0; t_loop <= 40'd0;
            t_sel <= 1; t_nxt <= 0; t_pend <= 1'b0;
        end else begin
            for (i = 0; i < 14; i = i + 1) begin
                if (t_w && t_reg == 7'h72 && t_i == i) t_own[i*N +: N] <= t_b[N-1:0];
                if (t_w && t_reg == 7'h74 && t_i == i) t_pass[i*8 +: 8] <= t_b;
            end
            for (i = 0; i < 5; i = i + 1) if (t_w && t_reg == 7'h75 && t_i == i) t_loop[i*8 +: 8] <= t_b;
            if (t_w && t_reg == 7'h70 && t_i == 4'd0) begin t_nxt <= t_b[N-1:0]; t_pend <= 1'b1; end
            if (!h_on && t_pend) begin t_sel <= t_nxt; t_pend <= 1'b0; end
        end
    end
    // 18.1
    reg [15:0] t_p1, t_xs;
    always @(posedge clk) begin
        t_p1 <= rst_n ? {ui_in, uio_in} : 16'd0;
        t_xs <= rst_n ? t_p1 : 16'd0;
    end
    // T1: the tiles' ports, tile k at bit 8k
    wire [23:0] t_uo  = {tile2.u_tile.uo_out,  tile1.u_tile.uo_out,  tile0.u_tile.uo_out};
    wire [23:0] t_out = {tile2.u_tile.uio_out, tile1.u_tile.uio_out, tile0.u_tile.uio_out};
    wire [23:0] t_oe  = {tile2.u_tile.uio_oe,  tile1.u_tile.uio_oe,  tile0.u_tile.uio_oe};
    // the front end's bytes (16.2, 18): sampled at the falling edge after the byte before
    reg       f_pend;
    reg [7:0] f_sh, f_v;
    always @(*) begin
        f_v = 8'd0;
        if (h_reg == 7'h70 && h_nd == 4'd0) f_v[N-1:0] = t_sel;
        if (h_reg == 7'h71 && h_nd == 4'd0) f_v[N-1:0] = {t_uo[17], t_uo[9], t_uo[1]};
        if (h_reg == 7'h73 && h_nd == 4'd0) f_v = NCORES;
        if (h_reg == 7'h73 && h_nd == 4'd1) f_v = 8'd2;
        for (i1 = 0; i1 < 14; i1 = i1 + 1) if (h_nd == i1) begin
            if (h_reg == 7'h72) f_v[N-1:0] = t_own[i1*N +: N];
            if (h_reg == 7'h74) f_v = t_pass[i1*8 +: 8];
        end
        for (i1 = 0; i1 < 5; i1 = i1 + 1) if (h_nd == i1 && h_reg == 7'h75) f_v = t_loop[i1*8 +: 8];
    end
    always @(posedge clk)
        if (!rst_n || !h_on) begin f_pend <= 1'b0; f_sh <= 8'd0; end
        else begin
            if (h_rd) f_pend <= 1'b1;
            else if (h_dn) f_pend <= 1'b0;
            if (h_dn) f_sh <= f_pend ? f_v : {f_sh[6:0], 1'b0};
        end
    // the pin with OWN mask m and PASS byte b, its owners' output and enable bits o, e
    function [1:0] pad(input [2:0] m, input [7:0] b, input [2:0] o, input [2:0] e, input [15:0] xs);
        reg one, many;
        begin
            one  = m == 3'b001 || m == 3'b010 || m == 3'b100;
            many = m != 3'b000 && !one;
            if (b[7] && !many) pad = {1'b1, xs[b[3:0]] ^ (b[6] && one && (m & o) != 3'b000)};       // 18.2
            else if (one)      pad = {(m & e) != 3'b000, (m & o) != 3'b000};                       // 16.3
            else if (many)     pad = {(m & e & ~o) != 3'b000, 1'b0};
            else               pad = 2'b00;
        end
    endfunction
    function upad(input [2:0] m, input [7:0] b, input [2:0] o, input [15:0] xs);
        reg one, many;
        begin
            one  = m == 3'b001 || m == 3'b010 || m == 3'b100;
            many = m != 3'b000 && !one;
            if (b[7] && !many) upad = xs[b[3:0]] ^ (b[6] && one && (m & o) != 3'b000);
            else upad = m != 3'b000 && (m & ~o) == 3'b000;
        end
    endfunction
    genvar g;
    generate for (g = 0; g < 8; g = g + 1) begin : t_pads
        always @(*) if (r_ok)
            assert({uio_oe[g], uio_out[g]} == pad(t_own[g*N +: N], t_pass[g*8 +: 8],
                {t_out[16+g], t_out[8+g], t_out[g]}, {t_oe[16+g], t_oe[8+g], t_oe[g]}, t_xs));                  // T1
        if (g >= 2) always @(*) if (r_ok)
            assert(uo_out[g] == upad(t_own[(g+6)*N +: N], t_pass[(g+6)*8 +: 8], {t_uo[16+g], t_uo[8+g], t_uo[g]}, t_xs));
    end endgenerate
    reg [7:3] t_hi;
    always @(*) for (i2 = 0; i2 < 5; i2 = i2 + 1)
        t_hi[3+i2] = t_loop[8*i2+7] ? uo_out[t_loop[8*i2 +: 3]] : ui_in[3+i2];
    always @(*) if (r_ok) begin
        assert(uo_out[0] == (f_sh[7] || t_uo[0] || t_uo[8] || t_uo[16]));                                       // T4
        assert(uo_out[1] == (t_uo[1] || t_uo[9] || t_uo[17]));
        assert(u_front.sel == t_sel && u_front.own == t_own && u_front.pass == t_pass && u_front.loop == t_loop);  // T3
        assert(u_front.miso == f_sh[7]);
        assert(tile0.u_tile.ui_in == {t_hi, ui_in[2] || !t_sel[0], ui_in[1:0]});                                // T2
        assert(tile1.u_tile.ui_in == {t_hi, ui_in[2] || !t_sel[1], ui_in[1:0]});
        assert(tile2.u_tile.ui_in == {t_hi, ui_in[2] || !t_sel[2], ui_in[1:0]});
        assert(tile0.u_tile.uio_in == uio_in && tile1.u_tile.uio_in == uio_in && tile2.u_tile.uio_in == uio_in);
    end
    always @(*) if (r_pv) assert(tile0.u_tile.rst_n == rst_n && tile1.u_tile.rst_n == rst_n && tile2.u_tile.rst_n == rst_n);
    // ties of the reference to the front end's own registers, asserted too
    // (the front end takes a byte one cycle later than the reference counts it)
    reg  t_d2, t_c2;
    reg  [3:0] t_nb;                                // bytes of this transaction, saturating at 15
    always @(posedge clk) begin
        t_d2 <= rst_n && h_on && h_done; t_c2 <= h_cmd;
        t_nb <= (!rst_n || !h_on) ? 4'd0 : t_d2 && t_nb != 4'd15 ? t_nb + 4'd1 : t_nb;
    end
    always @(*) if (r_ok) begin
        assert(u_front.sck_s == h_sck && u_front.mosi_s == h_mosi && u_front.csn_s == h_csn);
        assert(u_front.bitcnt == h_n && u_front.shift_in[6:0] == h_sh && u_front.done1 == h_done && u_front.done2 == t_d2);
        if (h_done) assert(u_front.shift_in == h_byte);
        if (t_d2) assert(u_front.shift_in == t_b && t_b == h_byte && !h_cmd && t_c2 == (u_front.byte_idx == 4'd0)
                         && t_i == (t_c2 ? 4'd0 : t_nb - 4'd1) || t_nb == 4'd15);
        assert(u_front.byte_idx == t_nb);
        if (!t_d2) assert(h_cmd == (t_nb == 4'd0) && (h_cmd || h_nd == t_nb - 4'd1 || t_nb == 4'd15 && h_nd >= 4'd14));
        if (!t_d2 && !h_cmd) assert(u_front.is_write == h_wr && u_front.hit == (h_reg[6:3] == 4'b1110)
                                    && u_front.rsel == h_reg[2:0]);
        if (!t_d2) assert(u_front.load_pending == f_pend);
        assert(u_front.tx_shift == f_sh && u_front.sel_pend == t_pend);
        if (t_pend) assert(u_front.sel_next == t_nxt);
        assert(u_xbar.xs == t_xs && u_xbar.xs1 == t_p1);
    end
