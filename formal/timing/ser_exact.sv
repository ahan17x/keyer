// Task ser_X / s0ser_X (attack round 1, 2026-12-28): the serializer alone,
// every input free in every cycle. x_* is what each register of SEMANTICS
// 15.1 must hold in this cycle, computed in the cycle before by the rules of
// 15.2 to 15.6, 15.8 and 15.9 from the registers and the inputs; each is
// compared with the register in every cycle, and so are the pin command, the
// status word and the group 7 events. Written from the text, not the RTL.
`default_nettype none
module timing_ser_x (input wire clk, input wire rst_in);
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    wire rst_n = rst_in && r_pv;
    wire        cfg_we = $anyseq, cfg_tid = $anyseq, tx_we_f = $anyseq, tx_val_c = $anyseq, rx_ack_f = $anyseq, st_ack = $anyseq;
    wire [7:0]  cfg_val = $anyseq, tx_val = $anyseq, level = $anyseq;
    wire [31:0] period = $anyseq;
    wire [1:0]  pz = $anyseq;                         // prescale[t] = 0
    wire [1:0]  tm_tick = {pz[1] && period[31:16] != 16'd0, pz[0] && period[15:0] != 16'd0};   // tile_U, U1
    // the strobes as the tile sends them (tile_U and tile_R): SERTX and the
    // replay only while the holding register is empty, SERRX only with
    // something to take
    wire tx_we  = tx_we_f && !u_ser.tx_full;
    wire rx_ack = rx_ack_f && (u_ser.rx_valid || u_ser.rx_end);
    wire        o_pv, o_drive, o_wout, o_p, o_n, o_full, o_idle, o_rxv, o_rxe;
    wire [1:0]  o_k, o_sel;
    wire [15:0] o_st, o_rx;
`ifdef Q_S0
    wire        cap_take = 1'b0;
    wire [3:0]  miso_lv = 4'd0;
    assign      o_sel = 2'b11;
`else
    wire        cap_take = $anyseq;
    wire [3:0]  miso_lv = $anyseq;
    wire        o_byte, o_fend, o_run;
    wire [7:0]  o_v;
`endif
    keyer_ser u_ser (
        .clk(clk), .rst_n(rst_n), .cfg_we(cfg_we), .cfg_val(cfg_val), .cfg_tid(cfg_tid), .tx_we(tx_we), .tx_val(tx_val),
        .tx_val_c(tx_val_c), .rx_ack(rx_ack), .st_ack(st_ack), .period(period), .tm_tick(tm_tick), .level(level),
`ifndef Q_S0
        .miso_lv(miso_lv), .pin_sel(o_sel), .cap_take(cap_take), .byte_done(o_byte), .byte_v(o_v), .frame_end(o_fend),
        .tx_runout(o_run),
`endif
        .pin_valid(o_pv), .pin_k(o_k), .pin_drive(o_drive), .pin_wout(o_wout), .pin_p(o_p), .pin_n(o_n),
        .rd_st(o_st), .rd_rx(o_rx), .tx_full(o_full), .tx_idle(o_idle), .rx_valid(o_rxv), .rx_end(o_rxe));

    // 15.1
    wire [7:0]  cfg = u_ser.cfg;
    wire [1:0]  k = cfg[7:6];
    wire        stuff = cfg[2], crc32 = cfg[3], rxen = cfg[4], rxskip = cfg[5];
    wire        cpol = cfg[2], cpha = cfg[3], msb = cfg[5];
    wire        md1 = cfg[1:0] == 2'd1, md2 = cfg[1:0] == 2'd2;
`ifdef Q_S0
    wire        md3 = 1'b0;                           // 19: mode 3 is off
`else
    wire        md3 = cfg[1:0] == 2'd3;
`endif
    wire [15:0] T = u_ser.owner ? period[31:16] : period[15:0];
    wire        tick = (md1 || md2 || md3) && tm_tick[u_ser.owner];
    wire        lp = level[{k, 1'b0}], ln = level[{k, 1'b1}];
    wire [31:0] poly = crc32 ? 32'hEDB88320 : 32'h0000A001;
    wire [31:0] init = crc32 ? 32'hFFFFFFFF : 32'h0000FFFF;
    wire [31:0] res  = crc32 ? 32'hDEBB20E3 : 32'h0000B001;
    wire [4:0]  wm1  = crc32 ? 5'd31 : 5'd15;
    function [31:0] step(input [31:0] r, input b, input [31:0] p);
        step = (r >> 1) ^ ((r[0] != b) ? p : 32'd0);
    endfunction
    function out(input [7:0] sh, input m);
        out = m ? sh[7] : sh[0];
    endfunction
    function [7:0] nxt(input [7:0] sh, input m);
        nxt = m ? sh << 1 : sh >> 1;
    endfunction

    // the registers after this cycle, and this cycle's pin write
    reg [7:0]  tx_hold, tx_sh, rx_sh, rx_hold;
    reg        tx_hold_c, tx_full, tx_c, tx_app, tx_half, tx_bit, tx_line;
    reg [1:0]  tx_state;
    reg [4:0]  tx_n, crc5;
    reg [2:0]  tx_ones, rx_n, rx_ones;
    reg [31:0] crc_m;
    reg        rx_state, rx_psym, rx_w, rx_first, rx_valid, rx_end, rx_ovr, rx_serr, rx_ferr, rx_c5ok, rx_cok, rx_drop;
    reg [15:0] rx_cnt;
    reg        rx_pend;
    reg [1:0]  rx_pipe;
    reg        wp, wn, vp, vn, we_, wo;               // write P, write N, their values, enable, output written
    reg        em, em_b, cnt;                         // emit(b), count(b)
    reg        s, bit_, d, fin, start;                // bit(d), end(), a frame starts
    reg        done_byte;
    reg [7:0]  v;
    reg        runout, fend, sym, edg;
    always @(*) begin
        tx_hold = u_ser.tx_hold; tx_hold_c = u_ser.tx_hold_c; tx_full = u_ser.tx_full; tx_state = u_ser.tx_state;
        tx_sh = u_ser.tx_sh; tx_c = u_ser.tx_c; tx_app = u_ser.tx_app; tx_n = u_ser.tx_n; tx_half = u_ser.tx_half;
        tx_bit = u_ser.tx_bit; tx_ones = u_ser.tx_ones; tx_line = u_ser.tx_line; crc_m = u_ser.crc_m; crc5 = u_ser.crc5;
        rx_state = u_ser.rx_state; rx_sh = u_ser.rx_sh; rx_n = u_ser.rx_n; rx_ones = u_ser.rx_ones; rx_psym = u_ser.rx_psym;
        rx_cnt = u_ser.rx_cnt; rx_w = u_ser.rx_w; rx_first = u_ser.rx_first; rx_hold = u_ser.rx_hold;
        rx_valid = u_ser.rx_valid; rx_end = u_ser.rx_end; rx_ovr = u_ser.rx_ovr; rx_serr = u_ser.rx_serr;
        rx_ferr = u_ser.rx_ferr; rx_c5ok = u_ser.rx_c5ok; rx_cok = u_ser.rx_cok; rx_drop = u_ser.rx_drop;
`ifdef Q_S0
        rx_pend = 1'b0; rx_pipe = 2'd0;
`else
        rx_pend = u_ser.rx_pend; rx_pipe = u_ser.rx_pipe;
`endif
        wp = 1'b0; wn = 1'b0; vp = 1'b0; vn = 1'b0; we_ = 1'b1; wo = 1'b1;
        em = 1'b0; em_b = 1'b0; cnt = 1'b0; s = 1'b0; bit_ = 1'b0; d = 1'b0; fin = 1'b0; start = 1'b0;
        done_byte = 1'b0; v = 8'd0; runout = 1'b0; fend = 1'b0; sym = lp; edg = 1'b0;

        // ---- receiver (15.4 to 15.6), before the transmitter so that a
        //      start's crc_m stands
        if (!md3 && !((md1 || md2) && rxen && u_ser.tx_state == 2'd0)) begin
            rx_state = 1'b0; rx_sh = 8'hFF; rx_n = 3'd0; rx_ones = 3'd0; rx_psym = 1'b0; rx_cnt = 16'd0;
            rx_w = 1'b1; rx_first = 1'b0;
        end else if (md1) begin
            edg = lp != u_ser.rx_last;
            if (edg) rx_cnt = T >> 1;
            else if (u_ser.rx_cnt != 16'd0) rx_cnt = u_ser.rx_cnt - 16'd1;
            else begin
                rx_cnt = T - 16'd1;
                if (!lp && !ln) begin fin = 1'b1; rx_psym = 1'b0; end
                else begin bit_ = 1'b1; d = lp == u_ser.rx_psym; rx_psym = lp; end
            end
        end else if (md2) begin
`ifdef Q_S0
            sym = lp; edg = lp != u_ser.rx_last;
`else
            sym = miso_lv[k]; edg = sym != u_ser.rx_lr;                         // 15.9 a
`endif
            if (edg && u_ser.rx_w) begin
                rx_w = 1'b0; bit_ = 1'b1; d = sym;
`ifdef Q_S0
                rx_cnt = T + (T >> 1) - 16'd2;
`else
                rx_cnt = T + (T >> 1) - 16'd2 + {15'd0, T[0]};                  // 15.9 b
`endif
            end else if (u_ser.rx_cnt != 16'd0) rx_cnt = u_ser.rx_cnt - 16'd1;
            else if (!u_ser.rx_w) begin rx_w = 1'b1; rx_cnt = {T[14:0], 1'b0} - 16'd1; end
            else fin = 1'b1;
        end
        // bit(d), 15.5
        if (bit_) begin
            if (u_ser.rx_state && stuff && u_ser.rx_ones == 3'd6) begin
                rx_ones = 3'd0;
                if (d) rx_serr = 1'b1;
            end else begin
                if (u_ser.rx_state && stuff) rx_ones = d ? u_ser.rx_ones + 3'd1 : 3'd0;
                v = {d, u_ser.rx_sh[7:1]};
                rx_sh = v;
                if (!u_ser.rx_state) begin
                    if (v == (md1 ? 8'h80 : 8'hD5)) begin
                        start = 1'b1;
                        rx_state = 1'b1; rx_n = 3'd0; rx_first = 1'b1; rx_ones = !stuff ? 3'd0 : md1 ? 3'd1 : 3'd2;
                        crc5 = 5'h1F; crc_m = init;
                        rx_valid = 1'b0; rx_end = 1'b0; rx_ovr = 1'b0; rx_serr = 1'b0; rx_ferr = 1'b0;
                    end
                end else begin
                    if (!(rxskip && u_ser.rx_first)) begin
                        crc5 = step({27'd0, u_ser.crc5}, d, 32'h14); crc_m = step(u_ser.crc_m, d, poly);
                    end
                    if (u_ser.rx_n == 3'd7) begin
                        rx_n = 3'd0; rx_first = 1'b0; done_byte = 1'b1;
                    end else rx_n = u_ser.rx_n + 3'd1;
                end
            end
        end
`ifndef Q_S0
        // 15.8 MISO
        if (md3 && u_ser.rx_pipe != 2'd0) rx_pipe = u_ser.rx_pipe - 2'd1;
        if (md3 && u_ser.rx_pipe == 2'd1) begin
            d = miso_lv[k];
            v = msb ? {u_ser.rx_sh[6:0], d} : {d, u_ser.rx_sh[7:1]};
            rx_sh = v;
            if (u_ser.rx_n == 3'd7) begin rx_n = 3'd0; done_byte = rxen; end
            else rx_n = u_ser.rx_n + 3'd1;
        end
        if (md3 && tick && u_ser.rx_pend) begin rx_pend = 1'b0; rx_pipe = 2'd2; end
`endif
        // a whole byte: to the capture (15.9 c) or to rx_hold
        if (done_byte && !cap_take) begin
            if (u_ser.rx_valid) rx_ovr = 1'b1;
            else begin rx_hold = v; rx_valid = 1'b1; end
        end
        // end(), 15.5
        if (fin) begin
            if (u_ser.rx_state) begin
                fend = 1'b1;
                rx_end = 1'b1; rx_ferr = u_ser.rx_n != 3'd0; rx_c5ok = u_ser.crc5 == 5'h06; rx_cok = u_ser.crc_m == res;
            end
            rx_state = 1'b0; rx_sh = 8'hFF; rx_n = 3'd0; rx_ones = 3'd0; rx_first = 1'b0;
        end
        // SERRX and the status reads (15.2); a frame start's drop wins
        if (rx_ack && u_ser.rx_valid)  rx_valid = 1'b0;
        if (rx_ack && !u_ser.rx_valid) rx_end = 1'b0;
        if (st_ack || (rx_ack && !u_ser.rx_valid)) rx_drop = 1'b0;
        if (start && ((u_ser.rx_valid && !rx_ack) || (u_ser.rx_end && !(rx_ack && !u_ser.rx_valid)))) rx_drop = 1'b1;

        // ---- transmitter: 15.3 in modes 1 and 2, 15.8 in mode 3
        if (tick && md3) begin
            if (u_ser.tx_state == 2'd0) begin
                if (u_ser.tx_full) begin
                    tx_sh = u_ser.tx_hold; tx_full = 1'b0; tx_state = 2'd1; tx_n = 5'd0; tx_half = 1'b0;
                    if (!cpha) begin wn = 1'b1; vn = out(u_ser.tx_hold, msb); end
                end
            end else if (u_ser.tx_state == 2'd1 && !u_ser.tx_half) begin
                wp = 1'b1; vp = !cpol; tx_half = 1'b1;
                if (cpha) begin wn = 1'b1; vn = out(u_ser.tx_sh, msb); end
                else rx_pend = 1'b1;
            end else if (u_ser.tx_state == 2'd1) begin
                wp = 1'b1; vp = cpol; tx_half = 1'b0;
                if (cpha) rx_pend = 1'b1;
                if (u_ser.tx_n == 5'd7) begin
                    if (u_ser.tx_full) begin
                        tx_sh = u_ser.tx_hold; tx_full = 1'b0; tx_n = 5'd0;
                        if (!cpha) begin wn = 1'b1; vn = out(u_ser.tx_hold, msb); end
                    end else begin tx_state = 2'd3; runout = 1'b1; end
                end else begin
                    tx_sh = nxt(u_ser.tx_sh, msb); tx_n = u_ser.tx_n + 5'd1;
                    if (!cpha) begin wn = 1'b1; vn = out(nxt(u_ser.tx_sh, msb), msb); end
                end
            end else tx_state = 2'd0;
        end else if (tick) begin
            if (md2 && u_ser.tx_half) begin                                     // 1
                wp = 1'b1; wn = 1'b1; vp = u_ser.tx_bit; vn = !u_ser.tx_bit; tx_half = 1'b0;
            end else if (u_ser.tx_state == 2'd0) begin                          // 2
                if (u_ser.tx_full) begin
                    tx_sh = u_ser.tx_hold; tx_c = u_ser.tx_hold_c; tx_app = u_ser.tx_hold_c; tx_full = 1'b0;
                    tx_state = 2'd1; tx_n = 5'd0; tx_ones = 3'd0; tx_line = 1'b0; crc_m = init;
                end
            end else if (stuff && u_ser.tx_ones == 3'd6) begin                  // 3
                em = 1'b1; em_b = 1'b0; tx_ones = 3'd0;
            end else if (u_ser.tx_state == 2'd1) begin                          // 4
                em = 1'b1; em_b = u_ser.tx_sh[0]; cnt = 1'b1;
                if (u_ser.tx_c) crc_m = step(u_ser.crc_m, em_b, poly);
                if (u_ser.tx_n == 5'd7) begin
                    tx_n = 5'd0;
                    if (u_ser.tx_full) begin
                        tx_sh = u_ser.tx_hold; tx_c = u_ser.tx_hold_c; tx_app = u_ser.tx_app || u_ser.tx_hold_c;
                        tx_full = 1'b0;
                    end else begin tx_state = u_ser.tx_app ? 2'd2 : 2'd3; runout = 1'b1; end
                end else begin tx_sh = u_ser.tx_sh >> 1; tx_n = u_ser.tx_n + 5'd1; end
            end else if (u_ser.tx_state == 2'd2) begin                          // 5
                em = 1'b1; em_b = !u_ser.crc_m[0]; cnt = 1'b1; crc_m = u_ser.crc_m >> 1;
                if (u_ser.tx_n == wm1) begin tx_n = 5'd0; tx_state = 2'd3; end
                else tx_n = u_ser.tx_n + 5'd1;
            end else begin                                                      // 6
                tx_n = u_ser.tx_n + 5'd1;
                if (md1) begin
                    if (u_ser.tx_n <= 5'd1) begin wp = 1'b1; wn = 1'b1; end
                    if (u_ser.tx_n == 5'd2) begin wp = 1'b1; wn = 1'b1; vn = 1'b1; end
                    if (u_ser.tx_n == 5'd3) begin
                        wp = 1'b1; wn = 1'b1; we_ = 1'b0; wo = 1'b0; tx_state = 2'd0; tx_n = 5'd0;
                    end
                end else begin
                    if (u_ser.tx_n == 5'd0) begin wp = 1'b1; wn = 1'b1; vp = 1'b1; end
                    if (u_ser.tx_n == 5'd6) begin wp = 1'b1; wn = 1'b1; tx_state = 2'd0; tx_n = 5'd0; end
                end
            end
            if (em) begin
                wp = 1'b1; wn = 1'b1;
                if (md1) begin s = em_b ? u_ser.tx_line : !u_ser.tx_line; tx_line = s; end
                else begin s = !em_b; tx_bit = em_b; tx_half = 1'b1; end
                vp = s; vn = !s;
            end
            if (cnt && stuff) tx_ones = em_b ? u_ser.tx_ones + 3'd1 : 3'd0;
        end
        // SERTX and the replay's group 7 (15.2, 15.9 c)
        if (tx_we) begin tx_hold = tx_val; tx_hold_c = tx_val_c; tx_full = 1'b1; end
        // SERCFG overrides all of it but the group 7 events (15.2, 15.9 c)
        if (cfg_we) begin
            wp = u_ser.tx_state != 2'd0; wn = wp && !md3; we_ = !md1; wo = 1'b1;
            vp = md3 && cpol; vn = md1;
            tx_hold = 8'd0; tx_hold_c = 1'b0; tx_full = 1'b0; tx_state = 2'd0; tx_sh = 8'd0; tx_c = 1'b0; tx_app = 1'b0;
            tx_n = 5'd0; tx_half = 1'b0; tx_bit = 1'b0; tx_ones = 3'd0; tx_line = 1'b0; crc_m = 32'd0; crc5 = 5'd0;
            rx_state = 1'b0; rx_sh = 8'hFF; rx_n = 3'd0; rx_ones = 3'd0; rx_psym = 1'b0; rx_cnt = 16'd0; rx_w = 1'b1;
            rx_first = 1'b0; rx_hold = 8'd0; rx_valid = 1'b0; rx_end = 1'b0; rx_ovr = 1'b0; rx_serr = 1'b0;
            rx_ferr = 1'b0; rx_c5ok = 1'b0; rx_cok = 1'b0; rx_drop = 1'b0; rx_pend = 1'b0; rx_pipe = 2'd0;
        end
    end

    // ---- this cycle's outputs
    always @(*) if (rst_n) begin
        assert((o_pv && o_sel[0]) == wp && (o_pv && o_sel[1]) == wn);
        if (wp || wn) assert(o_k == k && o_drive == we_ && o_wout == wo);
        if (wp && wo) assert(o_p == vp);
        if (wn && wo) assert(o_n == vn);
        assert(o_full == u_ser.tx_full && o_idle == (u_ser.tx_state == 2'd0) && o_rxv == u_ser.rx_valid && o_rxe == u_ser.rx_end);
        assert(o_st == {5'd0, u_ser.rx_drop, u_ser.rx_ferr, u_ser.rx_serr, u_ser.rx_ovr, u_ser.rx_cok, u_ser.rx_c5ok,
                        u_ser.rx_end, u_ser.rx_state, u_ser.rx_valid, u_ser.tx_state != 2'd0, u_ser.tx_full});       // 15.7
        assert(o_rx == (u_ser.rx_valid ? {8'd0, u_ser.rx_hold} : o_st));
`ifndef Q_S0
        assert(o_byte == done_byte && o_fend == fend && o_run == runout);                                            // 15.9 c
        if (done_byte) assert(o_v == v);
`endif
    end
    // ---- the registers after it
    localparam XW = 134;
    wire [XW-1:0] n_all = {tx_hold, tx_hold_c, tx_full, tx_state, tx_sh, tx_c, tx_app, tx_n, tx_half, tx_bit, tx_ones, tx_line,
        crc_m, crc5, rx_state, rx_sh, rx_n, rx_ones, rx_psym, rx_cnt, rx_w, rx_first, rx_hold, rx_valid, rx_end, rx_ovr,
        rx_serr, rx_ferr, rx_c5ok, rx_cok, rx_drop, rx_pend, rx_pipe, cfg_we ? cfg_val : cfg, cfg_we ? cfg_tid : u_ser.owner,
        lp, miso_lv[k]};
    wire [XW-1:0] r_all = {u_ser.tx_hold, u_ser.tx_hold_c, u_ser.tx_full, u_ser.tx_state, u_ser.tx_sh, u_ser.tx_c, u_ser.tx_app,
        u_ser.tx_n, u_ser.tx_half, u_ser.tx_bit, u_ser.tx_ones, u_ser.tx_line, u_ser.crc_m, u_ser.crc5, u_ser.rx_state,
        u_ser.rx_sh, u_ser.rx_n, u_ser.rx_ones, u_ser.rx_psym, u_ser.rx_cnt, u_ser.rx_w, u_ser.rx_first, u_ser.rx_hold,
        u_ser.rx_valid, u_ser.rx_end, u_ser.rx_ovr, u_ser.rx_serr, u_ser.rx_ferr, u_ser.rx_c5ok, u_ser.rx_cok, u_ser.rx_drop,
`ifdef Q_S0
        3'd0, u_ser.cfg, u_ser.owner, u_ser.rx_last, 1'b0};
`else
        u_ser.rx_pend, u_ser.rx_pipe, u_ser.cfg, u_ser.owner, u_ser.rx_last, u_ser.rx_lr};
`endif
    reg [XW-1:0] x_all;
    always @(posedge clk) x_all <= rst_n ? n_all : {XW{1'b0}};                                                        // 3.1
    generate genvar g; for (g = 0; g < XW; g = g + 1) begin : xb
        always @(*) assert((r_all[g] && r_pv) == (x_all[g] && r_pv));
    end endgenerate
    // what the rules keep true, so that the comparison is of reachable states
    always @(*) if (r_pv) begin
        if (md3) assert(!u_ser.rx_state && u_ser.rx_ones == 3'd0 && u_ser.tx_ones == 3'd0 && !u_ser.tx_app
                        && u_ser.tx_state != 2'd2 && !u_ser.rx_first && (u_ser.tx_state == 2'd1 || !u_ser.tx_half));
`ifndef Q_S0
        if (!md3) assert(!u_ser.rx_pend && u_ser.rx_pipe == 2'd0);
        assert(u_ser.rx_pipe != 2'd3);
`endif
        if (!md2 && !md3) assert(!u_ser.tx_half);
        if (md2 && u_ser.tx_state == 2'd0) assert(!u_ser.tx_half);
        if (u_ser.tx_state == 2'd3) assert(md3 ? u_ser.tx_n == 5'd7 : u_ser.tx_n <= (md1 ? 5'd3 : 5'd6));
        if (u_ser.tx_state == 2'd1) assert(u_ser.tx_n <= 5'd7);
        if (u_ser.tx_state == 2'd2) assert(u_ser.tx_n <= wm1);
        if (u_ser.tx_state != 2'd0) assert(md1 || md2 || md3);
        if (u_ser.rx_state && stuff) assert(u_ser.rx_ones <= 3'd6);
        if (!(md1 || md2 || md3)) assert(u_ser.tx_state == 2'd0);
    end
endmodule
