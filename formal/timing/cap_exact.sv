// Task cap_X / s0cap_X (attack round 1, 2026-12-28): the capture and replay
// unit alone, every input free in every cycle. x_* is what each register of
// SEMANTICS 14 must hold in this cycle, computed in the cycle before by 14.1
// to 14.7 and 15.9 c from the registers and the inputs, compared with the
// register in every cycle; and so are the memory port, the replay's pin
// command, the status and the counts. Written from the text, not the RTL.
// Queue and prefetch: only the entries they hold are compared.
`default_nettype none
module timing_cap_x (input wire clk, input wire rst_in);
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    wire rst_n = rst_in && r_pv;
    wire [23:0] level = $anyseq;
    wire [1:0]  running = $anyseq;
    wire        tid = $anyseq, host_busy = $anyseq, host_ctrl_we = $anyseq, core_ctrl_we = $anyseq;
    wire [3:0]  host_ctrl_val = $anyseq, core_ctrl_val = $anyseq;
    wire        cap_cfg_we = $anyseq, cap_buf_we = $anyseq, rep_cfg_we = $anyseq, rep_buf_we = $anyseq;
    wire [15:0] cap_cfg_val = $anyseq, mem_rdata = $anyseq;
    wire [7:0]  rep_cfg_val = $anyseq;
    wire        o_we, o_re, o_ca, o_ra, o_rv;
    wire [15:0] o_wd, o_ccfg;
    wire [7:0]  o_st, o_rcfg;
    wire [2:0]  o_rg;
    wire [3:0]  o_rm, o_rd;
`ifdef Q_S0
    localparam W = 8;
    wire [15:0] cap_buf_val = $anyseq, rep_buf_val = $anyseq;
    wire        ser_byte = 1'b0, ser_fend = 1'b0, ser_tx_full = 1'b0, ser_cfg_we = 1'b0, ser_tx_we = 1'b0, ser_runout = 1'b0;
    wire [7:0]  ser_v = 8'd0;
`else
    localparam W = 9;
    wire [7:0]  cap_buf_val = $anyseq, rep_buf_val = $anyseq;
    wire [1:0]  buf_idx = $anyseq;
    wire        ser_byte = $anyseq, ser_fend = $anyseq, ser_tx_full = $anyseq, ser_cfg_we = $anyseq, ser_tx_we = $anyseq,
                ser_runout = $anyseq;
    wire [7:0]  ser_v = $anyseq;
    wire        o_take, o_tw;
    wire [8:0]  o_tv;
`endif
    wire [W-1:0]   o_ad;
    wire [2*W-1:0] o_cnt, o_cb, o_rb;
    keyer_capture u_cr (
        .clk(clk), .rst_n(rst_n), .level(level), .running(running), .tid(tid), .host_busy(host_busy),
        .host_ctrl_we(host_ctrl_we), .host_ctrl_val(host_ctrl_val), .cap_cfg_we(cap_cfg_we), .cap_cfg_val(cap_cfg_val),
        .cap_buf_we(cap_buf_we), .cap_buf_val(cap_buf_val), .rep_cfg_we(rep_cfg_we), .rep_cfg_val(rep_cfg_val),
        .rep_buf_we(rep_buf_we), .rep_buf_val(rep_buf_val), .core_ctrl_we(core_ctrl_we), .core_ctrl_val(core_ctrl_val),
`ifndef Q_S0
        .buf_idx(buf_idx), .ser_byte(ser_byte), .ser_v(ser_v), .ser_fend(ser_fend), .ser_tx_full(ser_tx_full),
        .ser_cfg_we(ser_cfg_we), .ser_tx_we(ser_tx_we), .ser_runout(ser_runout), .cap_take(o_take), .rep_tx_we(o_tw),
        .rep_tx_val(o_tv),
`endif
        .mem_we(o_we), .mem_re(o_re), .mem_addr(o_ad), .mem_wdata(o_wd), .mem_rdata(mem_rdata), .cap_active(o_ca),
        .rep_active(o_ra), .status(o_st), .count(o_cnt), .cap_cfg_rd(o_ccfg), .cap_buf_rd(o_cb), .rep_cfg_rd(o_rcfg),
        .rep_buf_rd(o_rb), .rep_valid(o_rv), .rep_group(o_rg), .rep_mask(o_rm), .rep_data(o_rd));

    wire arm    = (host_ctrl_we && host_ctrl_val[0]) || (core_ctrl_we && core_ctrl_val[0]);
    wire disarm = (host_ctrl_we && host_ctrl_val[1]) || (core_ctrl_we && core_ctrl_val[1]);
    wire start  = (host_ctrl_we && host_ctrl_val[2]) || (core_ctrl_we && core_ctrl_val[2]);
    wire stop   = (host_ctrl_we && host_ctrl_val[3]) || (core_ctrl_we && core_ctrl_val[3]);
    wire free   = !host_busy && !running[!tid];                                                 // 14.1
`ifdef Q_S0
    wire g7c = 1'b0, g7r = 1'b0;
`else
    wire g7c = u_cr.cap_group == 3'd7, g7r = u_cr.rep_group == 3'd7;
`endif
    wire [31:0] lv = {8'd0, level};
    wire [3:0]  nib = lv[{u_cr.cap_group, 2'b00} +: 4];
    wire [3:0]  s = nib & u_cr.cap_mask;

    reg          cap_armed, cap_trig, cap_done, cap_ovf, cap_was;
    reg [3:0]    cap_last;
    reg [11:0]   cap_dt, rep_dt;
    reg [W-1:0]  cap_n, cap_w, rep_k, rep_f, rep_n;
    reg [1:0]    qc, pc;                              // entries in the queue, in the prefetch
    reg [15:0]   q0, q1, p0, p1;
    reg          rep_active, rep_done, rep_under, fly;
    reg          wr, prod, appl, und, rd, take;
    reg [15:0]   ent;
    reg [1:0]    held;
    wire [11:0]  tgt = u_cr.pf0[15:4] == 12'd0 ? 12'd1 : u_cr.pf0[15:4];
    wire         head = u_cr.pf_count != 2'd0;
    wire [W-1:0] nrep = u_cr.rep_len != 0 ? u_cr.rep_len : u_cr.cap_w;
    always @(*) begin
        cap_armed = u_cr.cap_armed; cap_trig = u_cr.cap_trig; cap_ovf = u_cr.cap_ovf; cap_was = u_cr.cap_was_armed;
        cap_last = u_cr.cap_last; cap_dt = u_cr.cap_dt; cap_n = u_cr.cap_n; cap_w = u_cr.cap_w; qc = u_cr.q_count;
        q0 = u_cr.q0; q1 = u_cr.q1;
        // the oldest entry leaves (14.4)
        wr = free && u_cr.q_count != 2'd0;
        if (wr) begin q0 = u_cr.q1; qc = u_cr.q_count - 2'd1; cap_w = u_cr.cap_w + 1'b1; end
        // an entry is produced (14.3, 14.4; 15.9 c)
        prod = 1'b0; ent = 16'd0;
        take = g7c && u_cr.cap_armed && !arm;
        if (g7c) begin
            if (take && ser_byte) begin prod = 1'b1; ent = {8'd0, ser_v}; cap_trig = 1'b1; end
        end else if (u_cr.cap_armed && !u_cr.cap_trig) begin
            if (u_cr.cap_tmask == 4'd0 || ((nib & u_cr.cap_tmask) == (u_cr.cap_tpat & u_cr.cap_tmask)
                                           && (u_cr.cap_prev & u_cr.cap_tmask) != (u_cr.cap_tpat & u_cr.cap_tmask))) begin
                prod = 1'b1; ent = {12'd0, s}; cap_trig = 1'b1; cap_last = s; cap_dt = 12'd1;
            end
        end else if (u_cr.cap_armed) begin
            if (s != u_cr.cap_last) begin prod = 1'b1; ent = {u_cr.cap_dt, s}; cap_last = s; cap_dt = 12'd1; end
            else if (u_cr.cap_dt == 12'd4095) begin prod = 1'b1; ent = {12'd4095, u_cr.cap_last}; cap_dt = 12'd1; end
            else cap_dt = u_cr.cap_dt + 12'd1;
        end
        if (prod) begin
            cap_n = u_cr.cap_n + 1'b1;
            if (qc == 2'd2) begin cap_ovf = 1'b1; cap_armed = 1'b0; end
            else begin
                if (qc == 2'd0) q0 = ent; else q1 = ent;
                qc = qc + 2'd1;
            end
            if (cap_n == u_cr.cap_len) cap_armed = 1'b0;
        end
        if (take && ser_fend) cap_armed = 1'b0;
        // 14.2
        if (disarm) cap_armed = 1'b0;
        if (arm) begin
            cap_armed = u_cr.cap_len != 0; cap_trig = 1'b0; cap_ovf = 1'b0; cap_n = 0; cap_w = 0; qc = 2'd0; cap_was = 1'b1;
        end
        cap_done = !cap_armed && qc == 2'd0 && cap_was;

        rep_active = u_cr.rep_active; rep_done = u_cr.rep_done; rep_under = u_cr.rep_under; rep_k = u_cr.rep_k;
        rep_f = u_cr.rep_f; rep_n = u_cr.rep_n; rep_dt = u_cr.rep_dt; pc = u_cr.pf_count; p0 = u_cr.pf0; p1 = u_cr.pf1;
        appl = 1'b0; und = 1'b0;
        // 14.7, 15.9 c
        if (u_cr.rep_active) begin
            if (g7r) begin
                und  = ser_runout;
                appl = head && !ser_tx_full && !ser_cfg_we && !ser_tx_we && !ser_runout && !start && !stop;
            end else if (u_cr.rep_k == 0) appl = head;
            else if (head) begin appl = u_cr.rep_dt == tgt; und = u_cr.rep_dt > tgt; end
            else und = u_cr.rep_dt == 12'd4095;
            if (u_cr.rep_dt != 12'd4095) rep_dt = u_cr.rep_dt + 12'd1;
        end
        // 14.6: held or in flight, without the one applied now
        held = u_cr.pf_count + {1'b0, u_cr.pf_fly} - {1'b0, appl};
        rd = free && u_cr.q_count == 2'd0 && u_cr.rep_active && u_cr.rep_f < u_cr.rep_n && held < 2'd2;
        fly = rd;
        if (rd) rep_f = u_cr.rep_f + 1'b1;
        if (appl) begin
            p0 = u_cr.pf1; pc = u_cr.pf_count - 2'd1; rep_k = u_cr.rep_k + 1'b1; rep_dt = 12'd1;
            if (rep_k == u_cr.rep_n) begin rep_active = 1'b0; rep_done = 1'b1; end
        end
        if (u_cr.pf_fly) begin
            if (pc == 2'd0) p0 = mem_rdata; else p1 = mem_rdata;
            pc = pc + 2'd1;
        end
        if (und) begin rep_under = 1'b1; rep_active = 1'b0; rep_done = 1'b1; end
        // 14.5
        if (stop) begin rep_active = 1'b0; rep_done = 1'b1; end
        if (!rep_active) pc = 2'd0;
        if (start) begin
            rep_active = nrep != 0; rep_done = nrep == 0; rep_under = 1'b0; rep_k = 0; rep_f = 0; rep_dt = 12'd0;
            rep_n = nrep; pc = 2'd0; fly = 1'b0;
        end
    end
    always @(*) if (rst_n) begin
        assert(o_we == wr && o_re == rd);
        if (wr) assert(o_ad == u_cr.cap_base + u_cr.cap_w && o_wd == u_cr.q0);
        if (rd) assert(o_ad == u_cr.rep_base + u_cr.rep_f);
        assert(o_rv == appl && o_rg == u_cr.rep_group && o_rm == u_cr.rep_mask);
        if (appl) assert(o_rd == u_cr.pf0[3:0]);
        assert(o_ca == (u_cr.cap_armed || u_cr.q_count != 2'd0) && o_ra == u_cr.rep_active);
        assert(o_st == {1'b0, u_cr.rep_under, u_cr.rep_done, u_cr.rep_active, u_cr.cap_ovf, u_cr.cap_done, u_cr.cap_trig, o_ca});
        assert(o_cnt == {u_cr.rep_k, u_cr.cap_w} && o_cb == {u_cr.cap_len, u_cr.cap_base} && o_rb == {u_cr.rep_len, u_cr.rep_base});
        assert(o_ccfg == {u_cr.cap_tmask, u_cr.cap_tpat, u_cr.cap_mask, 1'b0, u_cr.cap_group});                    // 10.4
        assert(o_rcfg == {u_cr.rep_mask, 1'b0, u_cr.rep_group});
`ifndef Q_S0
        assert(o_take == take && o_tw == (appl && g7r));
        if (o_tw) assert(o_tv == u_cr.pf0[8:0]);
`endif
    end
    localparam XW = 5 + 4 + 4 + 12 + 2*W + 2 + 4 + 3*W + 12 + 2;
    wire [XW-1:0] n_all = {cap_armed, cap_trig, cap_done, cap_ovf, cap_was, cap_last, nib, cap_dt, cap_n, cap_w, qc,
                           rep_active, rep_done, rep_under, fly, rep_k, rep_f, rep_n, rep_dt, pc};
    wire [XW-1:0] r_all = {u_cr.cap_armed, u_cr.cap_trig, u_cr.cap_done, u_cr.cap_ovf, u_cr.cap_was_armed, u_cr.cap_last,
                           u_cr.cap_prev, u_cr.cap_dt, u_cr.cap_n, u_cr.cap_w, u_cr.q_count, u_cr.rep_active, u_cr.rep_done,
                           u_cr.rep_under, u_cr.pf_fly, u_cr.rep_k, u_cr.rep_f, u_cr.rep_n, u_cr.rep_dt, u_cr.pf_count};
    // the configuration (10.3); tile_R's R4 states the same at the tile
    wire [4*W+21:0] c_all = {u_cr.cap_group, u_cr.cap_mask, u_cr.cap_tpat, u_cr.cap_tmask, u_cr.rep_group, u_cr.rep_mask,
                             u_cr.cap_len, u_cr.cap_base, u_cr.rep_len, u_cr.rep_base};
    reg  [4*W+21:0] y_all;
    reg  [2*W-1:0]  n_cb, n_rb;
    always @(*) begin
        n_cb = {u_cr.cap_len, u_cr.cap_base}; n_rb = {u_cr.rep_len, u_cr.rep_base};
`ifdef Q_S0
        if (cap_buf_we) n_cb = cap_buf_val;
        if (rep_buf_we) n_rb = rep_buf_val;
`else
        if (cap_buf_we && buf_idx == 2'd0) n_cb[8:0]  = {1'b0, cap_buf_val};
        if (cap_buf_we && buf_idx == 2'd1) n_cb[17:9] = {1'b0, cap_buf_val};
        if (cap_buf_we && buf_idx == 2'd2) begin n_cb[8] = cap_buf_val[0]; n_cb[17] = cap_buf_val[1]; end
        if (rep_buf_we && buf_idx == 2'd0) n_rb[8:0]  = {1'b0, rep_buf_val};
        if (rep_buf_we && buf_idx == 2'd1) n_rb[17:9] = {1'b0, rep_buf_val};
        if (rep_buf_we && buf_idx == 2'd2) begin n_rb[8] = rep_buf_val[0]; n_rb[17] = rep_buf_val[1]; end
        assume(buf_idx != 2'd3);                      // tile_H: the host sends 0, 1 and 2
`endif
    end
    wire [6:0]  n_cg = cap_cfg_we ? {cap_cfg_val[2:0], cap_cfg_val[7:4]} : {u_cr.cap_group, u_cr.cap_mask};
    wire [7:0]  n_ct = cap_cfg_we ? {cap_cfg_val[11:8], cap_cfg_val[15:12]} : {u_cr.cap_tpat, u_cr.cap_tmask};
    wire [6:0]  n_rg = rep_cfg_we ? {rep_cfg_val[2:0], rep_cfg_val[7:4]} : {u_cr.rep_group, u_cr.rep_mask};
    reg [XW-1:0] x_all;
    reg [15:0]   x_q0, x_q1, x_p0, x_p1;
    always @(posedge clk) begin
        x_all <= rst_n ? n_all : {XW{1'b0}};
        y_all <= rst_n ? {n_cg, n_ct, n_rg, n_cb, n_rb} : {(4*W+22){1'b0}};
        x_q0 <= q0; x_q1 <= q1; x_p0 <= p0; x_p1 <= p1;
    end
    genvar g;
    generate for (g = 0; g < XW; g = g + 1) begin : xb
        always @(*) assert((r_all[g] && r_pv) == (x_all[g] && r_pv));
    end
    for (g = 0; g < 4*W+22; g = g + 1) begin : yb
        always @(*) assert((c_all[g] && r_pv) == (y_all[g] && r_pv));
    end endgenerate
    always @(*) if (r_pv) begin
        if (u_cr.q_count != 2'd0) assert(u_cr.q0 == x_q0);
        if (u_cr.q_count == 2'd2) assert(u_cr.q1 == x_q1);
        if (u_cr.pf_count != 2'd0) assert(u_cr.pf0 == x_p0);
        if (u_cr.pf_count == 2'd2) assert(u_cr.pf1 == x_p1);
        assert(u_cr.q_count != 2'd3 && u_cr.pf_count + {1'b0, u_cr.pf_fly} <= 3'd2);
        if (!u_cr.rep_active) assert(u_cr.pf_count == 2'd0);
    end
endmodule
