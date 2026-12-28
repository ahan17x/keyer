// Timing theorem, core part (docs/PROOFS.md). Properties for keyer_core and,
// with `KEYER_ read as `KEYER_S0_, for keyer_s0_core.
//
// formal/timing/run.sh includes this file before the final `endmodule` of a
// copy of the frozen core (git show keyer-s5:src/keyer_core.v; the copy
// differs from the frozen file by that one `include line, which run.sh
// checks). It adds wires, registers that only the assertions read, and
// assertions: nothing here drives a signal of the core. It is read with
// FORMAL defined, so the core's own property block (T1-T9, P3-P8, S1, D1,
// F1: what formal/core.sby proves) is part of every task and its
// f_past_valid and its reset assumption (reset in the first cycle) are used
// here. Every input of the core is free in every cycle: the instruction
// word, fetch_ok, the pin levels, the FIFO flags, the serializer flags, the
// host strobes.
//
// One part per define (run.sh: one task per part), so that a planted bug
// shows which part it breaks:
//   Q_S  slots: who executes when, and who can change a thread's state
//   Q_C  the commit rule: the named waits, exactly, and nothing else blocks
//   Q_D  DELAY n occupies exactly n + 1 slots (reference counter)
//   Q_H  what stops a thread: HALT, STOP, host RUN = 0, and nothing else
//   Q_R  a host RUN write against a core-initiated change of the same cycle
//   Q_E  the next PC of every instruction, what starts a thread, the soft
//        and hard reset values, and the one command or strobe each
//        instruction sends out of the core
// The decode below is written from SEMANTICS 6, 7, 9, 12 and 15.2 and
// src/keyer_isa.vh, not from the core's execute block.

    // ---- decode of the instruction word in front of the slot owner ---------
    wire [3:0] q_maj   = ir[15:12];
    wire       q_misc  = (q_maj == `KEYER_MAJ_MISC);
    wire       q_xfer  = (q_maj == `KEYER_MAJ_XFER);
    wire       q_pinm  = (q_maj == `KEYER_MAJ_PIN);
    wire       q_waitd = q_misc && (ir[11:8] == `KEYER_WAITD);
    wire       q_delay = q_misc && (ir[11:8] == `KEYER_DELAY);
    wire       q_seri  = q_misc && (ir[11:8] == `KEYER_SERI || ir[11:8] == `KEYER_SERIC);
    wire       q_halt  = q_misc && (ir[11:8] == `KEYER_HALT);
    wire       q_stop  = q_misc && (ir[11:8] == `KEYER_STOP);
    wire       q_wt0   = q_pinm && (ir[11:8] == `KEYER_WT0);
    wire       q_wt1   = q_pinm && (ir[11:8] == `KEYER_WT1);
    wire       q_wtr   = q_pinm && (ir[11:8] == `KEYER_WTR);
    wire       q_wtf   = q_pinm && (ir[11:8] == `KEYER_WTF);
    wire       q_push  = q_xfer && (ir[8:5] == `KEYER_PUSH);
    wire       q_pop   = q_xfer && (ir[8:5] == `KEYER_POP);
    wire       q_ser   = q_xfer && (ir[8:5] == `KEYER_SER);
    wire [3:0] q_g     = ir[`KEYER_SER_G_MSB:`KEYER_SER_G_LSB];
    wire       q_stx   = q_ser && (q_g == `KEYER_SERG_TX || q_g == `KEYER_SERG_TXC);
    wire       q_srx   = q_ser && (q_g == `KEYER_SERG_RX);
    wire       q_swt   = q_ser && (q_g == `KEYER_SERG_WT);
    // the waits that have a timeout form (7.4, 15.2), and their T bit
    wire       q_twait = q_wt0 || q_wt1 || q_wtr || q_wtf || q_push || q_pop || q_stx || q_srx || q_swt;
    wire       q_tbit  = q_pinm ? ir[`KEYER_PIN_TBIT] : ir[`KEYER_XFER_TBIT];
    // the whole list of instructions that may block (the theorem's list)
    wire       q_listed = q_waitd || q_delay || q_seri || q_twait;

    // ---- the state a listed wait observes (SEMANTICS 1: during the slot) ---
    wire [15:0] q_now  = now[tid];
    wire [15:0] q_dl   = deadline[tid];
    wire [15:0] q_d0   = q_now - q_dl;
    wire [15:0] q_dk   = q_now - (q_dl + {8'd0, ir[7:0]});
    wire        q_reach0 = !q_d0[15];                 // reached(NOW, DEADLINE)
    wire        q_reachk = !q_dk[15];                 // reached(NOW, DEADLINE + k)
    wire [31:0] q_lv32  = {8'd0, level};
    wire [31:0] q_lv232 = {8'd0, level2};
    wire        q_lv    = q_lv32[ir[4:0]];
    wire        q_lv2   = q_lv232[ir[4:0]];
    reg         q_base;                               // base condition (7.2, 7.3, 15.2)
    always @(*) begin
        q_base = 1'b0;
        if (q_wt0)  q_base = !q_lv;
        if (q_wt1)  q_base = q_lv;
        if (q_wtr)  q_base = q_lv && !q_lv2;
        if (q_wtf)  q_base = !q_lv && q_lv2;
        if (q_push) q_base = !outbox_full[tid];
        if (q_pop)  q_base = !inbox_empty[tid];
        if (q_stx || q_seri) q_base = !ser_tx_full;
        if (q_srx)  q_base = ser_rx_valid || ser_rx_end;
        if (q_swt)  q_base = ser_tx_idle && !ser_tx_full;
    end
    wire [7:0]  q_dcount = delay[tid];                // the slot owner's DELAY count (7.6)
    reg         q_done_ref;                           // "completes in this slot", by the rules
    always @(*) begin
        q_done_ref = 1'b1;                            // 2.2: everything not listed completes
        if (q_waitd) q_done_ref = q_reachk;                                   // 6.2, 7.5
        if (q_twait) q_done_ref = q_base || (q_tbit && q_reach0);             // 7.2-7.4, 15.2
        if (q_seri)  q_done_ref = q_base;                                     // 15.2: no timeout form
        if (q_delay) q_done_ref = (q_dcount == 8'd0) ? (ir[7:0] == 8'd0)      // 7.6, per slot
                                                     : (q_dcount == 8'd1);
    end

    integer qt, qt1, qt2, qt3, qt4, qt5, qr;

`ifdef Q_S
    // S. Slots (SEMANTICS 1, 2.1, 2.2).
    always @(*) if (f_past_valid && rst_n) begin
        // the slot owner is the cycle count mod 2, and it executes iff it is
        // running and its fetch was valid; no other thread executes
        assert(tid == cyc[TW-1:0]);
        assert(exec == (running[tid] && fetch_ok));
        assert(exec_io == exec);
        assert(commit == (exec && done));
        // nothing leaves the core in a cycle whose owner does not execute,
        // and a FIFO strobe is only ever the owner's
        if (!exec) assert(!pin_valid && !cr_ctrl_we && !ser_cfg_we && !ser_tx_we && !ser_rx_ack
                          && !ser_st_ack && inbox_pop == {NT{1'b0}} && outbox_push == {NT{1'b0}});
        for (qt = 0; qt < NT; qt = qt + 1)
            if (tid != qt) assert(!inbox_pop[qt] && !outbox_push[qt]);
    end
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n) begin
        assert(cyc == $past(cyc + 16'd1));            // every cycle is one slot
        for (qt1 = 0; qt1 < NT; qt1 = qt1 + 1) begin
            // a thread's registers change only at the end of a slot of its
            // own in which it commits; LR also by the soft reset (3.2)
            for (qr = 0; qr < 8; qr = qr + 1)
                if (regs[8*qt1+qr] != $past(regs[8*qt1+qr]))
                    assert($past(commit && tid == qt1));
            if (lr[qt1] != $past(lr[qt1]))
                assert($past(commit && tid == qt1) || $past(host_rst[qt1]));
            // blocked[t] is rewritten at t's slots only, with "executed and
            // did not complete" (2.2)
            if ($past(tid) == qt1) assert(blocked[qt1] == $past(exec && !done));
            else assert(blocked[qt1] == $past(blocked[qt1]));
        end
    end
`endif

`ifdef Q_C
    // C. The commit rule: an instruction completes in the slot in which it is
    //    evaluated unless it is on the list, and a listed one completes
    //    exactly when its rule says. done does not depend on whether the
    //    thread executes, so this is stated for every cycle.
    always @(*) if (f_past_valid && rst_n) begin
        assert(done == q_done_ref);
        if (!q_listed) assert(done);
    end
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n)
        for (qt2 = 0; qt2 < NT; qt2 = qt2 + 1) begin
            // a thread that executed and did not complete is at the same PC
            // (2.2), unless the host stopped it and wrote its PC... which it
            // cannot in that cycle: the thread was running (10.3)
            if ($past(exec && !done && tid == qt2)) assert(pc[qt2] == $past(pc[qt2]));
            // the PC moves only at the end of a slot in which the thread
            // commits, or by a host write while it is not running (10.3)
            if (pc[qt2] != $past(pc[qt2]))
                assert($past(commit && tid == qt2) || $past(host_pc_we[qt2] && !running[qt2]));
        end
`endif

`ifdef Q_D
    // D. DELAY n occupies exactly n + 1 consecutive slots of its thread
    //    (7.6), counted by a reference that does not read the core's count:
    //    q_dact  a DELAY of this thread has been evaluated and not completed
    //    q_dn    its n
    //    q_dseen the slots it has occupied so far
    //    q_dvoid the thread was shown a different word while it was in
    //            progress (the memory's read data is free here; a program
    //            does not change under a blocked thread), after which
    //            nothing is claimed until the count is cleared
    //    cleared, as 7.6 says, when an instruction of the thread completes
    //    or the thread stops (STOP, host RUN = 0, soft reset; HALT is a
    //    completion).
    reg [NT-1:0]   q_dact, q_dvoid;
    reg [8*NT-1:0] q_dn, q_dseen;                     // thread t at [8t+7:8t]
    integer qd;
    always @(posedge clk) begin
        for (qd = 0; qd < NT; qd = qd + 1) begin
            if (!rst_n) begin
                q_dact[qd] <= 1'b0; q_dvoid[qd] <= 1'b0;
                q_dn[8*qd +: 8] <= 8'd0; q_dseen[8*qd +: 8] <= 8'd0;
            end else if ((commit && tid == qd) || (commit && q_stop && otid == qd)
                         || (host_run_we && !host_run_val[qd]) || host_rst[qd]) begin
                q_dact[qd] <= 1'b0; q_dvoid[qd] <= 1'b0;
            end else if (exec && !done && tid == qd) begin
                if (!q_dact[qd]) begin
                    if (q_delay) begin
                        q_dact[qd] <= 1'b1; q_dn[8*qd +: 8] <= ir[7:0]; q_dseen[8*qd +: 8] <= 8'd1;
                    end
                end else if (q_delay && ir[7:0] == q_dn[8*qd +: 8])
                    q_dseen[8*qd +: 8] <= q_dseen[8*qd +: 8] + 8'd1;
                else q_dvoid[qd] <= 1'b1;
            end
        end
    end
    always @(*) if (f_past_valid && rst_n) begin
        for (qt3 = 0; qt3 < NT; qt3 = qt3 + 1) begin
            if (exec && tid == qt3 && q_delay) begin
                // first evaluation: completes at once iff n = 0
                if (!q_dact[qt3]) assert(done == (ir[7:0] == 8'd0));
                // the same DELAY n again: completes iff it has occupied n slots
                else if (!q_dvoid[qt3] && ir[7:0] == q_dn[8*qt3 +: 8])
                    assert(done == (q_dseen[8*qt3 +: 8] == q_dn[8*qt3 +: 8]));
            end
            // what ties the reference to the core's count (proved with the rest)
            if (!q_dact[qt3]) assert(delay[qt3] == 8'd0);
            else if (!q_dvoid[qt3]) begin
                assert(q_dseen[8*qt3 +: 8] >= 8'd1 && q_dseen[8*qt3 +: 8] <= q_dn[8*qt3 +: 8]);
                assert(delay[qt3] == q_dn[8*qt3 +: 8] - q_dseen[8*qt3 +: 8] + 8'd1);
            end
        end
    end
`endif

`ifdef Q_H
    // H. What stops a thread (2.3, 9): its own HALT, the other thread's STOP,
    //    a host RUN write with its bit 0. Nothing else clears running. (That
    //    it starts only by a host RUN bit of 1 or the other thread's START is
    //    the core's own P4.)
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n)
        for (qt4 = 0; qt4 < NT; qt4 = qt4 + 1) begin
            if ($past(running[qt4]) && !running[qt4])
                assert($past(host_run_we && !host_run_val[qt4])
                       || $past(commit && q_halt && tid == qt4)
                       || $past(commit && q_stop && otid == qt4));
            // and without a host RUN write these do stop it
            if (!$past(host_run_we) && ($past(commit && q_halt && tid == qt4)
                                        || $past(commit && q_stop && otid == qt4)))
                assert(!running[qt4]);
        end
`endif

`ifdef Q_R
    // Task core_R (from QA's red team 13, D-110 2): SEMANTICS 2.3 and 10.3, a host RUN write and
    // a core-initiated change in the same cycle: running takes the host's
    // value for every thread.
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n)
        for (qt5 = 0; qt5 < NT; qt5 = qt5 + 1)
            if ($past(host_run_we)) assert(running[qt5] == $past(host_run_val[qt5]));
`endif

`ifdef Q_E
    // Task core_E (QA's red team 18, 2026-12-26: findings A, B and I). From
    // SEMANTICS 2.2 to 2.4, 3, 7.3, 9, 10.3, 12, 14.2 and 15.2. Q_S0: the
    // 256-word core, whose PC and LR have 8 bits (19).
    localparam EW = $bits(pc_cur);
    wire [EW-1:0] e_pc  = pc[tid];
    wire [15:0]   e_rs  = regs[{tid, ir[11:9]}];
    wire [31:0]   e_lv  = {8'd0, level};
    wire          e_z   = fz[tid];
    wire          e_c   = fc[tid];
    wire [15:0]   e_r1  = e_rs - 16'd1;
    wire [15:0]   e_o8  = {{8{ir[7]}}, ir[7:0]};
    wire [15:0]   e_o6  = {{10{ir[5]}}, ir[5:0]};
    wire [15:0]   e_o5  = {{11{ir[4]}}, ir[4:0]};
    reg  [EW-1:0] e_next;                             // PC after the instruction (2.2, 2.4, 12)
    always @(*) begin
        e_next = e_pc + 1'b1;
        if (q_maj == `KEYER_MAJ_BCC
            && (ir[11:9] == `KEYER_COND_RA
                || (ir[11:9] == `KEYER_COND_EQ && e_z)  || (ir[11:9] == `KEYER_COND_NE && !e_z)
                || (ir[11:9] == `KEYER_COND_CS && e_c)  || (ir[11:9] == `KEYER_COND_CC && !e_c)
                || (ir[11:9] == `KEYER_COND_FE && inbox_empty[tid])
                || (ir[11:9] == `KEYER_COND_FNE && !inbox_empty[tid])
                || (ir[11:9] == `KEYER_COND_DR && q_reach0)))
            e_next = e_pc + 1'b1 + e_o8[EW-1:0];
        if (q_maj == `KEYER_MAJ_BPIN && e_lv[ir[10:6]] == ir[11]) e_next = e_pc + 1'b1 + e_o6[EW-1:0];
        if (q_maj == `KEYER_MAJ_JMP) e_next = ir[EW-1:0];                        // JMP, CALL
        if (q_maj == `KEYER_MAJ_ALU1 && ir[8:5] == `KEYER_DJNZ && e_r1 != 16'd0)
            e_next = e_pc + 1'b1 + e_o5[EW-1:0];
        if (q_xfer && ir[8:5] == `KEYER_JMPR) e_next = e_rs[EW-1:0];
        if (q_misc && ir[11:8] == `KEYER_RET) e_next = lr[tid];
    end
    wire          e_call  = (q_maj == `KEYER_MAJ_JMP) && (ir[11] == `KEYER_CALL);
    wire          e_start = q_misc && (ir[11:8] == `KEYER_START);
    // the pin instructions (12, 5.3) and their command, as pin_ref.sv numbers them
    wire          e_outr = (q_maj == `KEYER_MAJ_PINR) && (ir[8:6] == `KEYER_OUTR);
    wire          e_pw   = (q_pinm && (ir[11:8] == `KEYER_SET || ir[11:8] == `KEYER_CLR
                                       || ir[11:8] == `KEYER_WRC)) || e_outr;
    wire          e_outb  = q_xfer && (ir[8:5] == `KEYER_OUTB);
    wire          e_outoe = q_xfer && (ir[8:5] == `KEYER_OUTOE);
    wire          e_oen = q_pinm && (ir[11:8] == `KEYER_OEN);
    wire          e_oef = q_pinm && (ir[11:8] == `KEYER_OEF);
    wire          e_od  = q_pinm && (ir[11:8] == `KEYER_OD);
    wire          e_pp  = q_pinm && (ir[11:8] == `KEYER_PP);
    wire          e_bit = e_outr ? e_rs[0] : (ir[11:8] == `KEYER_SET) || (ir[11:8] == `KEYER_WRC && e_c);
    wire          e_push = q_xfer && (ir[8:5] == `KEYER_PUSH || ir[8:5] == `KEYER_PUSHNB);
    wire          e_pop  = q_xfer && (ir[8:5] == `KEYER_POP || ir[8:5] == `KEYER_POPNB);
    integer et, et1, et2;
    always @(*) if (f_past_valid && rst_n) begin
        // E1. one pin command iff a pin instruction executes, and which
        assert(pin_valid == (exec && (e_pw || e_outb || e_outoe || e_oen || e_oef || e_od || e_pp)));
        if (pin_valid) begin
            assert(pin_op == (e_pw ? 3'd0 : e_oen ? 3'd1 : e_oef ? 3'd2 : e_od ? 3'd3 : e_pp ? 3'd4
                              : e_outb ? 3'd5 : 3'd6));
            if (!e_outb && !e_outoe) assert(pin_pin == ir[4:0]);
            if (e_pw) assert(pin_data[0] == e_bit);
            if (e_outb || e_outoe) assert(pin_data == e_rs[7:0]);
        end
        // E2. the FIFO, serializer and capture strobes: what a completed
        //     PUSH, POP, SERTX, ... does outside the core
        for (et = 0; et < NT; et = et + 1) begin
            assert(outbox_push[et] == (exec && tid == et && e_push && !outbox_full[et]));
            assert(inbox_pop[et] == (exec && tid == et && e_pop && !inbox_empty[et]));
        end
        if (outbox_push != {NT{1'b0}}) assert(outbox_wdata == e_rs[7:0]);
        assert(ser_tx_we == (exec && (q_stx || q_seri) && !ser_tx_full));
        if (ser_tx_we) assert(ser_wdata == (q_seri ? ir[7:0] : e_rs[7:0])
                              && ser_tx_c == (q_seri ? ir[11:8] == `KEYER_SERIC : q_g == `KEYER_SERG_TXC));
        assert(ser_cfg_we == (exec && q_ser && q_g == `KEYER_SERG_CFG));
        if (ser_cfg_we) assert(ser_wdata == e_rs[7:0]);
        assert(ser_rx_ack == (exec && q_srx && (ser_rx_valid || ser_rx_end)));
        assert(ser_st_ack == (exec && q_ser && q_g == `KEYER_SERG_ST));
        assert(cr_ctrl_we == (exec && q_xfer && ir[8:5] == `KEYER_CAPC));
        if (cr_ctrl_we) assert(cr_ctrl_val == e_rs[3:0]);
    end
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n)
        for (et1 = 0; et1 < NT; et1 = et1 + 1) begin
            // E3. the next PC: of the instruction that completed, or a host
            //     PC write to a thread that is not running (10.3)
            if ($past(commit && tid == et1)) assert(pc[et1] == $past(e_next));
`ifdef Q_S0
            else if ($past(host_pc_we[et1] && !running[et1])) assert(pc[et1] == $past(host_pc_val));
`else
            else if ($past(host_pc_we[et1] && !running[et1]))
                assert(pc[et1] == $past(host_pc_hi ? {host_pc_val[0], pc[et1][7:0]} : {1'b0, host_pc_val}));
`endif
            else assert(pc[et1] == $past(pc[et1]));
            // E4. LR: CALL, or 0 by the soft reset, which also clears the
            //     flags and the DELAY count and wins (3.2)
            if ($past(host_rst[et1])) assert(lr[et1] == 0 && !fz[et1] && !fc[et1] && delay[et1] == 8'd0);
            else if ($past(commit && tid == et1 && e_call)) assert(lr[et1] == $past(e_pc + 1'b1));
            else assert(lr[et1] == $past(lr[et1]));
            // E5. a thread starts only by a host RUN bit of 1 or by the other
            //     thread's START, decoded here (2.3, 9); either starts it
            if (!$past(running[et1]) && running[et1])
                assert($past(host_run_we && host_run_val[et1]) || $past(commit && e_start && otid == et1));
            if ($past(commit && e_start && otid == et1) && !$past(host_run_we)) assert(running[et1]);
        end
    // E6. every register is 0 after a reset (3.1)
    always @(posedge clk) if (f_past_valid && !$past(rst_n)) begin
        assert(cyc == 16'd0 && running == {NT{1'b0}} && halted == {NT{1'b0}} && blocked == {NT{1'b0}});
        for (et2 = 0; et2 < NT; et2 = et2 + 1)
            assert(pc[et2] == 0 && lr[et2] == 0 && !fz[et2] && !fc[et2] && now[et2] == 16'd0
                   && deadline[et2] == 16'd0 && period[et2] == 16'd0 && prescale[et2] == 16'd0
                   && delay[et2] == 8'd0);
        for (et2 = 0; et2 < 8*NT; et2 = et2 + 1) assert(regs[et2] == 16'd0);
    end
`endif
