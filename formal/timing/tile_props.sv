// Timing theorem, tile part (docs/PROOFS.md): a running thread never loses a
// slot. For keyer_tile and keyer_s0_tile (the names used are the same).
//
// formal/timing/run.sh includes this file before the final `endmodule` of a
// copy of the frozen tile (the copy differs from the frozen file by that
// one `include line, which run.sh checks). It adds two registers that only
// the assertions read. The tile is the proof's top: the host interface,
// capture and replay, the serializer, the FIFOs, the pin unit and the core
// are the frozen modules, read without FORMAL (so none of their own
// assumptions is in force); every pin of the tile is free in every cycle;
// the program memory is formal/timing/sram_free.v, whose read data is a
// free value in every cycle. Reset is assumed in the first cycle only.
//
//   F1 (SEMANTICS 2.1). If thread t was running during cycle c - 1 and is
//      running during its slot c, the word in front of it is a valid fetch:
//      it executes. The host and the capture and replay engines can take
//      the memory port only from a thread that was not running, so the one
//      slot a thread can lose is its first after a start.
//   F2. The fetch is invalid exactly after a cycle in which the host or an
//      engine used the port (and in the cycle after a reset).
    reg       q_pv = 1'b0;
    reg [1:0] q_run_d;
    always @(posedge clk) begin q_pv <= 1'b1; q_run_d <= running; end
    always @(*) if (!q_pv) assume(!rst_n);
    always @(posedge clk) if (q_pv && $past(rst_n) && rst_n) begin
        if (running[dbg_tid] && q_run_d[dbg_tid]) assert(fetch_ok);                 // F1
        assert(fetch_ok == !($past(host_access) || $past(cr_access)));              // F2
        // the engines never use the port in a cycle whose fetch serves a
        // running thread, and the host never while a thread runs (10.5, 14.1)
        if ($past(cr_access))   assert(!$past(running[~dbg_tid]));
    end
