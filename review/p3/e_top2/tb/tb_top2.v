// review/p3/e_top2/tb/tb_top2.v: self-checking testbench of the 3e sketches (Icarus).
//
// Three rigs (tb_rig.v: core + frozen pin unit + memory) share clock, reset and pads:
//   n   the sketch core running the NEW instruction
//   o   the sketch core running the sequence it replaces (today's instructions)
//   f   the FROZEN core (keyer-s5) running that same old sequence
// Part 1, random trials. Every trial: random registers (both threads), flags, pin
// modes and drive registers, pads, thread, pin (0..31), register, k, timer period and
// phase, and a prologue that leaves the deadline already reached, due later, or (timer
// off) never due. Checked:
//   - n completes the new instruction in exactly the slot the rule names (first slot
//     with reached(NOW, DEADLINE + k), computed here from NOW and DEADLINE), and every
//     slot it blocks in changes no register, flag, LR, DEADLINE or drive register and
//     sends no pin command;
//   - after both have halted, n and o agree on all 16 registers, Z, C, LR, DEADLINE,
//     NOW, period, prescale and the four drive registers, and the PCs differ by the
//     words saved;
//   - the pin command and the HALT of n come the expected number of slots before o's;
//   - o and f agree in every cycle (pin command, commit, PC, running, blocked, drive
//     registers): the sketch runs an old program as the frozen core does.
// Part 2, rates: the fastest timer-paced clock and data bit each form allows, found by
// lowering the timer period until the thread no longer keeps up (NOW - DEADLINE grows).
//
// Defines: HAVE_A, HAVE_B (which additions the sketch under test has), TB_S0 (the
// keyer-s0 core), TRIALS (per kind and mode, default 300), SEED.
// The instruction words are built here from the encodings stated in REVIEW.md 3e, not
// from the sketch's header.
`default_nettype none
`timescale 1ns/1ps
`ifndef TRIALS
`define TRIALS 300
`endif
`ifndef SEED
`define SEED 1
`endif

module tb_top2;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg        rst_n = 1'b0;
    reg  [7:0] ui = 8'd0, ext = 8'd0;
    reg        run_we = 1'b0;
    reg  [1:0] run_val = 2'b00;
    reg        thr = 1'b0;
    reg  [8:0] tstart = 9'd0;

    tb_rig        n (.clk (clk), .rst_n (rst_n), .ui (ui), .ext (ext), .run_we (run_we), .run_val (run_val), .thr (thr), .tstart (tstart));
    tb_rig        o (.clk (clk), .rst_n (rst_n), .ui (ui), .ext (ext), .run_we (run_we), .run_val (run_val), .thr (thr), .tstart (tstart));
    tb_rig_frozen f (.clk (clk), .rst_n (rst_n), .ui (ui), .ext (ext), .run_we (run_we), .run_val (run_val), .thr (thr), .tstart (tstart));

    // ---- instruction words (docs/isa.md field layout; sub-opcodes as numbers) ----
    localparam [15:0] NOP = 16'hF000, HALT = 16'hF100;
    function [15:0] i_ldi (input [2:0] rd, input [7:0] v);          i_ldi  = {4'h6, rd, 1'b0, v};      endfunction
    function [15:0] i_sett(input [2:0] rs);                         i_sett = {4'hE, rs, 4'd4, 5'd0};   endfunction
    function [15:0] i_misc(input [3:0] fn, input [7:0] v);          i_misc = {4'hF, fn, v};            endfunction
    function [15:0] i_pin (input [3:0] fn, input t, input [1:0] x, input [4:0] p); i_pin = {4'hC, fn, t, x, p}; endfunction
    function [15:0] i_pinr(input [2:0] r, input [2:0] fn, input x, input [4:0] p); i_pinr = {4'hD, r, fn, x, p}; endfunction
    function [15:0] i_alu1(input [2:0] rd, input [3:0] fn, input [4:0] off);       i_alu1 = {4'h1, rd, fn, off}; endfunction
    localparam [3:0] M_WAITD = 4'd3, M_DELAY = 4'd4, M_SETD = 4'd9;
    localparam [3:0] P_SET = 4'd0, P_CLR = 4'd1, P_WRC = 4'd10, P_RDC = 4'd11;
    localparam [3:0] A_SHL = 4'd0, A_SHR = 4'd1, A_RCL = 4'd2, A_RCR = 4'd3, A_DJNZ = 4'd10;
    localparam [2:0] R_OUTR = 3'd0, R_SHLO = 3'd2, R_SHRO = 3'd3, R_SHLI = 3'd4, R_SHRI = 3'd5;

    integer seed = `SEED;
    function integer rnd(input integer m); rnd = {$random(seed)} % m; endfunction

    // ---- programs ------------------------------------------------------------
    reg [15:0] pn [0:511];
    reg [15:0] po [0:511];
    integer ln, lo;
    task pre (input [15:0] w); begin pn[ln] = w; ln = ln + 1; po[lo] = w; lo = lo + 1; end endtask
    task addn(input [15:0] w); begin pn[ln] = w; ln = ln + 1; end endtask
    task addo(input [15:0] w); begin po[lo] = w; lo = lo + 1; end endtask
    task load; integer i; begin
        for (i = 0; i < 512; i = i + 1) begin
            n.mem[i] = (i < ln) ? pn[i] : HALT;
            o.mem[i] = (i < lo) ? po[i] : HALT;
            f.mem[i] = (i < lo) ? po[i] : HALT;
        end
    end endtask

    integer errors = 0;
    integer cur_kind = 0, cur_mode = 0, cur_trial = 0;
    task err(input [255:0] what); begin
        errors = errors + 1;
        if (errors <= 20) $display("ERROR t=%0d kind=%0d mode=%0d trial=%0d: %0s", $time, cur_kind, cur_mode, cur_trial, what);
    end endtask

    // ---- the rule, checked in every slot that evaluates the new instruction ------
    reg         chk_en = 1'b0;
    integer     tk = 0;              // its k (0: not a tick-timed form)
    reg         snap_valid;
    reg [15:0]  s_regs [0:15];
    reg [1:0]   s_fz, s_fc;
    reg [15:0]  s_dl;
    reg [8:0]   s_lr;
    reg [31:0]  s_pins;
    reg [15:0]  d_now;
    reg         want;
    integer     blocked_slots, ci;
    always @(negedge clk) begin
        if (!rst_n) begin snap_valid = 1'b0; blocked_slots = 0; end
        else if (chk_en && n.u_core.exec && n.u_core.tid == thr && n.u_core.pc_cur == tstart) begin
            d_now = n.u_core.now[thr] - (n.u_core.deadline[thr] + tk);
            want  = (tk == 0) || !d_now[15];
            if (n.u_core.commit !== want) err("completion differs from reached(NOW, DEADLINE + k)");
            if (!want) begin
                blocked_slots = blocked_slots + 1;
                if (n.pin_valid) err("pin command from a blocked slot");
            end
            if (snap_valid) begin
                for (ci = 0; ci < 16; ci = ci + 1)
                    if (n.u_core.regs[ci] !== s_regs[ci]) err("a register changed while blocked");
                if ({n.u_core.fz[1], n.u_core.fz[0]} !== s_fz || {n.u_core.fc[1], n.u_core.fc[0]} !== s_fc) err("a flag changed while blocked");
                if (n.u_core.deadline[thr] !== s_dl) err("DEADLINE changed while blocked");
                if (n.u_core.lr[thr] !== s_lr) err("LR changed while blocked");
                if ({n.uio_out, n.uio_oe, n.od_mask, n.uo_out} !== s_pins) err("a drive register changed while blocked");
            end else begin
                for (ci = 0; ci < 16; ci = ci + 1) s_regs[ci] = n.u_core.regs[ci];
                s_fz = {n.u_core.fz[1], n.u_core.fz[0]}; s_fc = {n.u_core.fc[1], n.u_core.fc[0]};
                s_dl = n.u_core.deadline[thr]; s_lr = n.u_core.lr[thr];
                s_pins = {n.uio_out, n.uio_oe, n.od_mask, n.uo_out};
                snap_valid = 1'b1;
            end
        end
    end

    // ---- o against f, every cycle ----------------------------------------------
    always @(negedge clk) if (rst_n && chk_en) begin
        if (o.pin_valid !== f.pin_valid ||
            (o.pin_valid && {o.pin_op, o.pin_pin, o.pin_data} !== {f.pin_op, f.pin_pin, f.pin_data}) ||
            o.u_core.commit !== f.u_core.commit || o.u_core.pc_cur !== f.u_core.pc_cur ||
            o.running !== f.running || o.blocked !== f.blocked || o.halted !== f.halted ||
            {o.uio_out, o.uio_oe, o.od_mask, o.uo_out} !== {f.uio_out, f.uio_oe, f.od_mask, f.uo_out})
            err("the sketch and the frozen core differ on the old sequence");
    end

    // ---- state comparison at the end of a trial ---------------------------------
    integer si;
`define CMP_STATE(X, Y, TAG) \
    begin \
        for (si = 0; si < 16; si = si + 1) if (X.u_core.regs[si] !== Y.u_core.regs[si]) err({TAG, ": register"}); \
        for (si = 0; si < 2; si = si + 1) begin \
            if (X.u_core.fz[si] !== Y.u_core.fz[si]) err({TAG, ": Z"}); \
            if (X.u_core.fc[si] !== Y.u_core.fc[si]) err({TAG, ": C"}); \
            if (X.u_core.lr[si] !== Y.u_core.lr[si]) err({TAG, ": LR"}); \
            if (X.u_core.deadline[si] !== Y.u_core.deadline[si]) err({TAG, ": DEADLINE"}); \
            if (X.u_core.now[si] !== Y.u_core.now[si]) err({TAG, ": NOW"}); \
            if (X.u_core.period[si] !== Y.u_core.period[si]) err({TAG, ": period"}); \
            if (X.u_core.prescale[si] !== Y.u_core.prescale[si]) err({TAG, ": prescale"}); \
        end \
        if (X.uio_out !== Y.uio_out) err({TAG, ": uio_out"}); \
        if (X.uio_oe !== Y.uio_oe) err({TAG, ": uio_oe"}); \
        if (X.od_mask !== Y.od_mask) err({TAG, ": od_mask"}); \
        if (X.uo_out !== Y.uo_out) err({TAG, ": uo_out"}); \
    end

    // ---- reset, random state (the same in the three rigs), start -----------------
    task deposit(input integer mode, input integer per); integer i; reg [15:0] v, nw; reg [7:0] od, oe, out, uo; reg z, c; begin
        for (i = 0; i < 16; i = i + 1) begin
            v = $random(seed);
            if (rnd(8) == 0) v = 16'd0; else if (rnd(8) == 0) v = 16'h8000; else if (rnd(8) == 0) v = 16'h0001;
            n.u_core.regs[i] = v; o.u_core.regs[i] = v; f.u_core.regs[i] = v;
        end
        for (i = 0; i < 2; i = i + 1) begin
            z = $random(seed); c = $random(seed);
            n.u_core.fz[i] = z; o.u_core.fz[i] = z; f.u_core.fz[i] = z;
            n.u_core.fc[i] = c; o.u_core.fc[i] = c; f.u_core.fc[i] = c;
        end
        od = $random(seed); oe = $random(seed); out = $random(seed); out = out & ~od; uo = $random(seed); uo = uo & 8'hFC;
        n.u_pins.od_mask = od; o.u_pins.od_mask = od; f.u_pins.od_mask = od;
        n.u_pins.uio_oe = oe;  o.u_pins.uio_oe = oe;  f.u_pins.uio_oe = oe;
        n.u_pins.uio_out = out; o.u_pins.uio_out = out; f.u_pins.uio_out = out;
        n.u_pins.uo_out = uo;  o.u_pins.uo_out = uo;  f.u_pins.uo_out = uo;
        if (mode == 1) begin
            // the timer as some earlier code left it: any phase, NOW near the wrap one
            // time in three, DEADLINE up to 4 ticks either side of NOW
            nw = (rnd(3) == 0) ? (16'hFFFC + rnd(8)) : $random(seed);
            v  = nw - 16'd4 + rnd(9);
            n.u_core.period[thr] = per;   o.u_core.period[thr] = per;   f.u_core.period[thr] = per;
            i = (per == 0) ? 0 : rnd(per);
            n.u_core.prescale[thr] = i;   o.u_core.prescale[thr] = i;   f.u_core.prescale[thr] = i;
            n.u_core.now[thr] = nw;       o.u_core.now[thr] = nw;       f.u_core.now[thr] = nw;
            n.u_core.deadline[thr] = v;   o.u_core.deadline[thr] = v;   f.u_core.deadline[thr] = v;
        end
    end endtask

    task start_all(input integer mode, input integer per); begin
        rst_n = 1'b0; run_we = 1'b0; chk_en = 1'b0;
        @(negedge clk); @(negedge clk);
        load;
        ext = $random(seed); ui = $random(seed);
        @(negedge clk); rst_n = 1'b1;
        @(negedge clk);
        deposit(mode, per);
        repeat (4) @(negedge clk);          // level is valid from cycle 2 (5.2)
        chk_en = 1'b1;
        run_we = 1'b1; run_val = thr ? 2'b10 : 2'b01;
        @(negedge clk); run_we = 1'b0;
    end endtask

    // ---- part 1: one random trial -------------------------------------------------
    // kind: 0 SETW 1 CLRW 2 WRCW 3 OUTRW | 4 SHLO 5 SHRO 6 SHLI 7 SHRI
    //       8 SHLOW 9 SHROW 10 SHLIW 11 SHRIW
    integer n_done = 0, n_blocked = 0, n_unblocked = 0, n_stuck = 0;
    task trial(input integer kind, input integer mode);
        integer per, dn, k, tmo, cw, dexp;
        reg [2:0] r; reg [4:0] p; reg left;
    begin
        cur_kind = kind; cur_mode = mode;
        thr = rnd(2);
        k = (kind <= 2) ? 1 + rnd(4) : 1;
        r = rnd(8); p = (rnd(8) == 0) ? 24 + rnd(8) : rnd(24);
        per = (mode == 0) ? 1 + rnd(7) : rnd(8);
        dn = rnd(16);
        ln = 0; lo = 0;
        if (mode == 0) begin pre(i_ldi(3'd7, per)); pre(i_sett(3'd7)); end
        else begin pre(NOP); pre(NOP); end
        pre(i_misc(M_DELAY, dn));
        if (rnd(2) == 0) pre(i_misc(M_SETD, rnd(4))); else pre(NOP);
        tstart = ln;
        left = (kind == 4 || kind == 6 || kind == 8 || kind == 10);
        tk = 0;
        case (kind)
            0, 1, 2: begin
                tk = k;
                addo(i_misc(M_WAITD, k));
                addo(i_pin((kind == 0) ? P_SET : (kind == 1) ? P_CLR : P_WRC, 1'b0, 2'b00, p));
                addn(i_pin((kind == 0) ? P_SET : (kind == 1) ? P_CLR : P_WRC, 1'b1, k - 1, p));
            end
            3: begin
                tk = 1;
                addo(i_misc(M_WAITD, 1)); addo(i_pinr(r, R_OUTR, 1'b0, p));
                addn(i_pinr(r, R_OUTR, 1'b1, p));
            end
            4, 5: begin
                addo(i_alu1(r, left ? A_SHL : A_SHR, 5'd0)); addo(i_pin(P_WRC, 1'b0, 2'b00, p));
                addn(i_pinr(r, left ? R_SHLO : R_SHRO, 1'b0, p));
            end
            6, 7: begin
                addo(i_pin(P_RDC, 1'b0, 2'b00, p)); addo(i_alu1(r, left ? A_RCL : A_RCR, 5'd0));
                addn(i_pinr(r, left ? R_SHLI : R_SHRI, 1'b0, p));
            end
            8, 9: begin
                tk = 1;
                addo(i_alu1(r, left ? A_SHL : A_SHR, 5'd0)); addo(i_misc(M_WAITD, 1)); addo(i_pin(P_WRC, 1'b0, 2'b00, p));
                addn(i_pinr(r, left ? R_SHLO : R_SHRO, 1'b1, p));
            end
            default: begin
                tk = 1;
                addo(i_misc(M_WAITD, 1)); addo(i_pin(P_RDC, 1'b0, 2'b00, p)); addo(i_alu1(r, left ? A_RCL : A_RCR, 5'd0));
                addn(i_pinr(r, left ? R_SHLI : R_SHRI, 1'b1, p));
            end
        endcase
        addn(HALT); addo(HALT);
        start_all(mode, per);
        tmo = 0;
        while (!(n.halted[thr] && o.halted[thr] && f.halted[thr]) && tmo < 500) begin @(negedge clk); tmo = tmo + 1; end
        repeat (2) @(negedge clk);
        `CMP_STATE(o, f, "old sequence, sketch vs frozen")
        if (o.u_core.pc[thr] !== f.u_core.pc[thr]) err("old sequence, sketch vs frozen: PC");
        if (tmo >= 500) begin
            // never due: only with the timer off, and then nothing may have happened
            n_stuck = n_stuck + 1;
            if (!(mode == 1 && per == 0)) err("did not finish with the timer running");
            if (n.c0 >= 0 || n.ns != 0 || !n.blocked[thr]) err("timer off: the new instruction did something");
        end else begin
            n_done = n_done + 1;
            if (n.c0 > n.e0) n_blocked = n_blocked + 1; else n_unblocked = n_unblocked + 1;
            `CMP_STATE(n, o, "new vs old")
            if (o.u_core.pc[thr] - n.u_core.pc[thr] !== (lo - ln)) err("new vs old: PC difference is not the words saved");
            if (n.e0 !== o.e0) err("the two programs did not reach the sequence in the same slot");
            case (kind)
                0, 1, 2, 3: begin   // WAITD k ; write  ->  one slot earlier
                    if (n.ns != 1 || o.ns != 1) err("A: number of pin commands");
                    if (o.c0 !== n.c0) err("A: the fused form and WAITD complete in different slots");
                    if (n.s_first !== n.c0) err("A: pin command not in the completing slot");
                    if (o.s_first !== n.c0 + 2) err("A: old pin command not one slot after the wait");
                    if (o.t_halt - n.t_halt !== 2) err("A: not one slot earlier");
                end
                4, 5: begin         // SHx ; WRC  ->  one slot earlier
                    if (n.ns != 1 || o.ns != 1) err("B out: number of pin commands");
                    if (n.c0 !== n.e0 || n.s_first !== n.e0 || o.s_first !== n.e0 + 2) err("B out: slots");
                    if (o.t_halt - n.t_halt !== 2) err("B out: not one slot earlier");
                end
                6, 7: begin         // RDC ; RCx  ->  one slot earlier
                    if (n.ns != 0 || o.ns != 0) err("B in: a pin command");
                    if (n.c0 !== n.e0 || o.t_halt - n.t_halt !== 2) err("B in: not one slot earlier");
                end
                8, 9: begin         // SHx ; WAITD 1 ; WRC  ->  two slots earlier, one if it had to wait
                    cw = (n.c0 > n.e0 + 2) ? n.c0 : n.e0 + 2;      // where the old WAITD completes
                    dexp = cw + 2 - n.c0;
                    if (n.ns != 1 || o.ns != 1) err("B out, timed: number of pin commands");
                    if (n.s_first !== n.c0 || o.s_first !== cw + 2) err("B out, timed: slots");
                    if (o.t_halt - n.t_halt !== dexp) err("B out, timed: slots saved");
                    if (!(dexp == 2 || dexp == 4)) err("B out, timed: saved neither one slot nor two");
                end
                default: begin      // WAITD 1 ; RDC ; RCx  ->  two slots earlier
                    if (n.ns != 0 || o.ns != 0) err("B in, timed: a pin command");
                    if (o.c0 !== n.c0 || o.t_halt - n.t_halt !== 4) err("B in, timed: not two slots earlier");
                end
            endcase
        end
        chk_en = 1'b0;
    end endtask

    // ---- part 2: rates --------------------------------------------------------------
    // Run pn on rig n, thread 0, with timer period per, for ncyc cycles or until it
    // halts (every program here runs for more than 400 cycles). A program keeps up
    // when NOW - DEADLINE at the end is within 2 ticks of what it was at cycle 100; a
    // late program falls further behind with every wait. The period is the distance
    // between pin commands on pin mpin with data mdat, over the second half of the run.
    integer r_min, r_max, r_late, r_cnt;
    task run_rate(input integer per, input integer ncyc, input [4:0] mpin, input mdat);
        integer i, last, d, len; reg [15:0] lt, lt0;
    begin
        pn[0] = i_ldi(3'd7, per);
        thr = 1'b0; tstart = 9'd511; lo = 0;
        start_all(0, per); chk_en = 1'b0;
        len = 0;
        lt0 = 16'd0;
        while (len < ncyc && !n.halted[0]) begin
            @(negedge clk); len = len + 1;
            if (len == 100) lt0 = n.u_core.now[0] - n.u_core.deadline[0];
        end
        lt = n.u_core.now[0] - n.u_core.deadline[0] - lt0;
        r_late = (lt[15] || lt <= 16'd2) ? 0 : 1;
        if (len < 400) begin errors = errors + 1; $display("ERROR rate: the program ran only %0d cycles", len); end
        r_min = 1000000; r_max = -1; r_cnt = 0; last = -1;
        for (i = 0; i < n.ns && i < 256; i = i + 1)
            if (n.s_pinm[i] == mpin && n.s_dat[i] == mdat && n.s_cyc[i] > len / 2) begin
                if (last >= 0) begin
                    d = n.s_cyc[i] - last; r_cnt = r_cnt + 1;
                    if (d < r_min) r_min = d;
                    if (d > r_max) r_max = d;
                end
                last = n.s_cyc[i];
            end
    end endtask

    // the smallest timer period at which the program keeps up, and the period it gives
    integer q_per, q_min, q_max;
    task fastest(input [4:0] mpin, input mdat); integer per; begin
        q_per = -1;
        for (per = 1; per <= 24 && q_per < 0; per = per + 1) begin
            run_rate(per, 600, mpin, mdat);
            if (!r_late && r_cnt > 4) begin q_per = per; q_min = r_min; q_max = r_max; end
        end
    end endtask
    task expect_rate(input [8*56-1:0] what, input integer per, input integer mn, input integer mx); begin
        $display("  %0s: timer period %0d cycles, %0d..%0d cycles between edges (%0d words)", what, q_per, q_min, q_max, ln - 2);
        if (q_per !== per || q_min !== mn || q_max !== mx) begin
            errors = errors + 1;
            $display("ERROR rate: expected period %0d, %0d..%0d", per, mn, mx);
        end
    end endtask

    localparam [4:0] CK = 5'd18, DA = 5'd19;       // uo[2], uo[3]
    integer u, pass;
    task prog_begin; begin ln = 2; pn[1] = i_sett(3'd7); end endtask
    task rep_begin; begin addn(i_ldi(3'd4, 8'd255)); end endtask         // loop count in r4

    initial begin
        // ---------------- part 1 ----------------
        for (pass = 0; pass < 12; pass = pass + 1) begin
`ifndef HAVE_A
            if (pass <= 3) pass = 4;
`endif
`ifndef HAVE_B
            if (pass >= 4) pass = 12;
`endif
            if (pass < 12) begin
                for (cur_trial = 0; cur_trial < `TRIALS; cur_trial = cur_trial + 1) trial(pass, 0);
                for (cur_trial = 0; cur_trial < `TRIALS; cur_trial = cur_trial + 1) trial(pass, 1);
            end
        end
        $display("part 1: %0d trials finished (%0d waited at least one slot, %0d did not), %0d never due (timer off); %0d errors",
                 n_done, n_blocked, n_unblocked, n_stuck, errors);

        // ---------------- part 2 ----------------
        $display("part 2: fastest timer-paced forms (cycles; the clock is 60 MHz in the chip)");
        // a clock, unrolled: today / tick-timed
        prog_begin; for (u = 0; u < 60; u = u + 1) begin addn(i_misc(M_WAITD, 1)); addn(i_pin(P_SET, 1'b0, 2'b00, CK)); addn(i_misc(M_WAITD, 1)); addn(i_pin(P_CLR, 1'b0, 2'b00, CK)); end
        fastest(CK, 1'b1); expect_rate("clock, unrolled, WAITD 1 ; SET ; WAITD 1 ; CLR", 4, 8, 8);
`ifdef HAVE_A
        prog_begin; for (u = 0; u < 120; u = u + 1) begin addn(i_pin(P_SET, 1'b1, 2'b00, CK)); addn(i_pin(P_CLR, 1'b1, 2'b00, CK)); end
        fastest(CK, 1'b1); expect_rate("clock, unrolled, SETW ; CLRW", 2, 4, 4);
`endif
        // a clock in a DJNZ loop
        prog_begin; rep_begin; addn(i_misc(M_WAITD, 1)); addn(i_pin(P_SET, 1'b0, 2'b00, CK)); addn(i_misc(M_WAITD, 1)); addn(i_pin(P_CLR, 1'b0, 2'b00, CK)); addn(i_alu1(3'd4, A_DJNZ, -5'd5));
        fastest(CK, 1'b1); expect_rate("clock, loop, WAITD 1 ; SET ; WAITD 1 ; CLR ; DJNZ", 5, 10, 10);
`ifdef HAVE_A
        prog_begin; rep_begin; addn(i_pin(P_SET, 1'b1, 2'b00, CK)); addn(i_pin(P_CLR, 1'b1, 2'b00, CK)); addn(i_alu1(3'd4, A_DJNZ, -5'd3));
        fastest(CK, 1'b1); expect_rate("clock, loop, SETW ; CLRW ; DJNZ", 3, 6, 6);
`endif
        // clocked data out, the loop of fw/adf435x.s (TOP2.md): bit period = CLK rising edges
        prog_begin; rep_begin;
        addn(i_pin(P_WRC, 1'b0, 2'b00, DA)); addn(i_misc(M_WAITD, 1)); addn(i_pin(P_SET, 1'b0, 2'b00, CK)); addn(i_alu1(3'd2, A_SHL, 5'd0)); addn(i_alu1(3'd1, A_RCL, 5'd0));
        addn(i_misc(M_WAITD, 1)); addn(i_pin(P_CLR, 1'b0, 2'b00, CK)); addn(i_alu1(3'd4, A_DJNZ, -5'd8));
        fastest(CK, 1'b1); expect_rate("adf435x bit loop today (8 words)", 8, 16, 16);
`ifdef HAVE_A
        prog_begin; rep_begin;
        addn(i_pin(P_WRC, 1'b0, 2'b00, DA)); addn(i_pin(P_SET, 1'b1, 2'b00, CK)); addn(i_alu1(3'd2, A_SHL, 5'd0)); addn(i_alu1(3'd1, A_RCL, 5'd0));
        addn(i_pin(P_CLR, 1'b1, 2'b00, CK)); addn(i_alu1(3'd4, A_DJNZ, -5'd6));
        fastest(CK, 1'b1); expect_rate("adf435x bit loop with SETW / CLRW (6 words)", 6, 12, 12);
`endif
        // a timed data bit, unrolled and in a loop: bit period = writes to the data pin
        prog_begin; for (u = 0; u < 80; u = u + 1) begin addn(i_alu1(3'd0, A_SHL, 5'd0)); addn(i_misc(M_WAITD, 1)); addn(i_pin(P_WRC, 1'b0, 2'b00, DA)); end
        fastest(DA, 1'b0); expect_rate("data bit, unrolled, SHL ; WAITD 1 ; WRC", 6, 6, 6);
        prog_begin; rep_begin; addn(i_alu1(3'd0, A_SHL, 5'd0)); addn(i_misc(M_WAITD, 1)); addn(i_pin(P_WRC, 1'b0, 2'b00, DA)); addn(i_alu1(3'd4, A_DJNZ, -5'd4));
        fastest(DA, 1'b0); expect_rate("data bit, loop, SHL ; WAITD 1 ; WRC ; DJNZ", 8, 8, 8);
`ifdef HAVE_A
        prog_begin; for (u = 0; u < 120; u = u + 1) begin addn(i_alu1(3'd0, A_SHL, 5'd0)); addn(i_pin(P_WRC, 1'b1, 2'b00, DA)); end
        fastest(DA, 1'b0); expect_rate("data bit, unrolled, SHL ; WRCW", 4, 4, 4);
        prog_begin; rep_begin; addn(i_alu1(3'd0, A_SHL, 5'd0)); addn(i_pin(P_WRC, 1'b1, 2'b00, DA)); addn(i_alu1(3'd4, A_DJNZ, -5'd3));
        fastest(DA, 1'b0); expect_rate("data bit, loop, SHL ; WRCW ; DJNZ", 6, 6, 6);
`endif
`ifdef HAVE_B
        prog_begin; for (u = 0; u < 250; u = u + 1) addn(i_pinr(3'd0, R_SHLO, 1'b1, DA));
        fastest(DA, 1'b0); expect_rate("data bit, unrolled, SHLOW", 2, 2, 2);
        prog_begin; rep_begin; addn(i_pinr(3'd0, R_SHLO, 1'b1, DA)); addn(i_alu1(3'd4, A_DJNZ, -5'd2));
        fastest(DA, 1'b0); expect_rate("data bit, loop, SHLOW ; DJNZ", 4, 4, 4);
`endif
        if (errors == 0) $display("PASS"); else $display("FAIL: %0d errors", errors);
        $finish;
    end
endmodule
