#!/usr/bin/env python3
"""P1b re-check (QA, 2026-12-28): new bugs against master's 26 timing tasks.

    python3 test/qa/recheck_110/p1b/plant.py [WORKDIR] [bug ...]

Plants each bug in a copy of the frozen RTL (keyer-s5) with the project's own
builder (formal/timing/run.py, unchanged) and runs every task whose model
holds the edited file, on both tile kinds: bmc3 for 5 s, then PDR (TMO, default
300 s). Caught = any task fails. JOBS bugs at a time (default 3).

SPDX-License-Identifier: Apache-2.0
"""
import os, re, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", "formal", "timing"))
import run
run.TMO = int(os.environ.get("TMO", "300"))
FF = "    reg [7:0] qa_q; always @(posedge clk) qa_q <= %s;\n    // ---- pins -"
M = {
 # the tile's own ports
 "uo_late": ("tile", ("    // ---- pins -", "assign uo_out = {uo_fw[7:2], irq, miso};"),
             (FF % "uo_fw", "assign uo_out = {qa_q[7:2], irq, miso};"), "every edge on uo2 to uo7 leaves the tile one cycle late"),
 "uo_cross": ("tile", "assign uo_out = {uo_fw[7:2], irq, miso};", "assign uo_out = {uo_fw[6], uo_fw[7], uo_fw[5:2], irq, miso};",
              "uo6 and uo7 crossed on the way out of the tile"),
 "ui_late": ("tile", ("    // ---- pins -", ".ui_in (ui_in), .uio_in (uio_in),"), (FF % "ui_in", ".ui_in (qa_q), .uio_in (uio_in),"),
             "ui_in reaches the pin unit one cycle late: every wait on pins 8-15 is a cycle late"),
 "uio_late": ("tile", ("    // ---- pins -", ".ui_in (ui_in), .uio_in (uio_in),"), (FF % "uio_in", ".ui_in (ui_in), .uio_in (qa_q),"),
              "uio_in reaches the pin unit one cycle late"),
 "uio_cross": ("tile", ".ui_in (ui_in), .uio_in (uio_in),", ".ui_in (ui_in), .uio_in ({uio_in[7:2], uio_in[0], uio_in[1]}),",
               "a wait on pin 0 watches pin 1 and the reverse"),
 # strobes from the core to the units tile_W replaces
 "sertx_lost": ("tile", ".tx_we (ser_tx_we | rep_tx_we),", ".tx_we ((ser_tx_we & ~cap_active) | rep_tx_we),",
                "SERTX completes while a capture runs and sends nothing"),
 "sercfg_tid": ("tile", ".cfg_tid (dbg_tid),", ".cfg_tid (~dbg_tid),", "SERCFG gives the serializer to the other thread's timer"),
 "tick_swap": ("tile", ".tm_tick (tm_tick),\n        .level (level[7:0])", ".tm_tick ({tm_tick[0], tm_tick[1]}),\n        .level (level[7:0])",
               "the serializer is clocked by the other thread's timer"),
 "capc_lost": ("tile", ".core_ctrl_we (core_cr_we),", ".core_ctrl_we (core_cr_we & ~dbg_tid),", "CAPC of thread 1 completes and does nothing"),
 "rxack_lost": ("tile", ".rx_ack (ser_rx_ack),", ".rx_ack (ser_rx_ack & ~rep_active),", "SERRX completes while a replay runs and leaves the byte: read twice"),
 # controls: the same kind of edit where a task should see it
 "ctl_fetchok": ("tile", ".fetch_ok (fetch_ok),", ".fetch_ok (fetch_ok | cap_active),", "control: the core executes the engine's word"),
 "ctl_reppins": ("tile", ".rep_group (rep_group), .rep_mask (rep_mask), .rep_data (rep_data),\n        .ser_valid",
                 ".rep_group (rep_group), .rep_mask (rep_mask & {4{~pin_valid}}), .rep_data (rep_data),\n        .ser_valid", "control: a replay write is lost when the core writes a pin"),
}
# core, host and FIFO: the neighbours of what core_E, tile_H and tile_W check
M.update({
 "djnz_two": ("core", "wr_val = a_dec; z_we = 1'b0;\n                    if (wr_val != 16'd0) pc_next = pc_rel5;",
              "wr_val = a_dec - 16'd1; z_we = 1'b0;\n                    if (a_dec != 16'd0) pc_next = pc_rel5;", "DJNZ branches right and counts by two: half the loops"),
 "wrc_c": ("core", "`KEYER_RDC:  begin c_we = 1'b1; c_val = lv; end", "`KEYER_RDC:  begin c_we = 1'b1; c_val = lv2; end", "RDC reads the pin two cycles late"),
 "inr_late": ("core", "wr_val = {15'd0, lv}; z_we", "wr_val = {15'd0, lv2}; z_we", "INR reads the pin two cycles late"),
 "rdcyc": ("core", "`KEYER_RDCYC: begin wr_en = 1'b1; wr_val = cyc; end", "`KEYER_RDCYC: begin wr_en = 1'b1; wr_val = cyc - 16'd2; end", "RDCYC is a slot old"),
 "host_1000": ("host", "R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];",
               "R_FIFOCLR: if (data_idx == 8'd0 || data_idx == 8'd200) fifo_clr <= rx_byte[3:0];", "byte 200 of a FIFOCLR write clears a FIFO again"),
 "fifo_push_full": ("fifo", "assign full    = (wr_ptr[AW-1:0] == rd_ptr[AW-1:0]) && (wr_ptr[AW] != rd_ptr[AW]);",
                    "assign full    = (wr_ptr[AW-1:0] == rd_ptr[AW-1:0]) && (wr_ptr[AW] != rd_ptr[AW]) && !pop;", "control: full drops while the FIFO is popped"),
})
CORE = ["core_" + p for p in ("E", "C", "S", "H", "R", "old", "D")]
TILE = ["tile_W", "tile_H", "tile_G", "tile_F"]

def one(T, base, bug, s0):
    suf, old, new, what = M[bug]
    order = CORE + ["tile_G", "tile_W", "tile_F"] if suf == "core" else TILE
    t0 = time.time(); seen = []
    for t in order:
        name = s0 + t; spec = dict(T[name], bmc=5)
        try:
            v, tb, te, det = run.run_task(name, spec, base, bug=bug)
        except SystemExit as e:
            return bug, s0, "NOT PLANTED", str(e)[:110], time.time() - t0, what
        seen.append("%s %s" % (t, v))
        if v == "FAIL":
            return bug, s0, "caught", name + ": " + det.split("; ")[-1], time.time() - t0, what
    odd = [x for x in seen if not x.endswith("PASS")]
    return bug, s0, "NO VERDICT" if odd else "NOT CAUGHT", ", ".join(odd) or "passes " + " ".join(order), time.time() - t0, what

def main(a):
    base = a.pop(0) if a and a[0] not in M else tempfile.mkdtemp(prefix="p1b_")
    for b, (suf, old, new, what) in M.items():
        run.BUGS[b] = (suf, old, new, [], what)
    T = run.tasks(); jobs = [(b, s) for b in (a or M) for s in ("", "s0")]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
        for f in [ex.submit(one, T, base, b, s) for b, s in jobs]:
            b, s, v, det, el, what = f.result()
            print("%-15s %-3s %-11s %5.0f s  %-60s | %s" % (b, s or "s5", v, el, det, what), flush=True)

if __name__ == "__main__":
    main(sys.argv[1:])
