// Per-program trial (docs/PROOFS.md, last section): "no WAITD is reached
// late", on the frozen core with one assembled program in a ROM
// (formal/timing/prog.py). Included before the final endmodule of a copy
// of the frozen keyer_core, as core_props.sv is; uses the decode of the
// core's own property block (f_waitd, f_sett, f_dl), which T1-T7 tie to
// the timer rules.
//
// A WAITD k is LATE if, at the first slot in which its thread executes it,
// the deadline had already been reached at the thread's previous slot: it
// would have completed a slot earlier had the thread got there in time.
// (Reaching it in the very slot the deadline is reached is on time.)
//   p_nowp[t]  NOW[t] as it was during t's previous slot; 0 after a SETT
//              of t, which restarts the timer at NOW = DEADLINE = 0.
//   first evaluation: the thread executes a WAITD and blocked[t] is 0
//              (blocked[t] = t executed at its previous slot and did not
//              complete, SEMANTICS 2.2).
// `P_PEROK(p), written by prog.py into prog_periods.vh, is the invariant
// that carries the timer period across the induction: every thread's
// period is 0 (reset) or one of the constants the program loads
// (--periods); 1 when none is given. `P_INV is the conjunction of the
// --inv expressions (1 when none): further invariants, proved with the
// property, not assumed.
`include "prog_periods.vh"
    reg  [16*NT-1:0] p_nowp;
    integer pq;
    always @(posedge clk)
        for (pq = 0; pq < NT; pq = pq + 1)
            if (!rst_n) p_nowp[16*pq +: 16] <= 16'd0;
            else if (tid == pq) p_nowp[16*pq +: 16] <= (commit && f_sett) ? 16'd0 : now[pq];
    wire [15:0] p_np    = p_nowp[16*tid +: 16];
    wire [15:0] p_dprev = p_np - (f_dl + {8'd0, ir[7:0]});
    wire        p_late  = exec && f_waitd && !blocked[tid] && !p_dprev[15];
    reg         p_per_ok;
    integer     pp;
    always @(*) begin
        p_per_ok = 1'b1;
        for (pp = 0; pp < NT; pp = pp + 1)
            if (!(`P_PEROK(period[pp]))) p_per_ok = 1'b0;
    end
    always @(*) if (f_past_valid && rst_n) begin
        assert(!p_late);
        assert(p_per_ok);
        assert(`P_INV);
    end
