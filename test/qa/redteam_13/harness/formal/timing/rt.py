#!/usr/bin/env python3
"""Red-team driver (rt13). Plants mutants in scratch copies of the frozen RTL
(git show keyer-s5:src/...) and runs the proof tasks of run.py on them, with
run.py's own model scripts and engines, plus two new test tasks:

  tile_G / s0tile_G   the tile with tile_glue.sv included (C and P at the tile)
  pins_X / s0pins_X   the pin unit under pins_exact.sv (P the other way, 5.2)

    python3 rt.py --list
    python3 rt.py --frozen TASK...            # a task on the frozen RTL (PDR; BMC fallback with BMC=N)
    python3 rt.py --mut NAME [TASK...]        # mutant NAME on both tile kinds; default tasks of the mutant
"""
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as R  # noqa: E402


def sub1(old, new):
    def f(text, s0):
        o, n = (R.s0name(old), R.s0name(new)) if s0 else (old, new)
        if text.count(o) != 1:
            raise SystemExit("anchor occurs %d times: %r" % (text.count(o), o[:60]))
        return text.replace(o, n)
    return f


def chain(*fs):
    def f(text, s0):
        for g in fs:
            text = g(text, s0)
        return text
    return f


def pins_cmd_late(text, s0):
    """The pin unit registers the core's command before applying it (a
    pipeline stage 'for timing'): every core pinwrite lands one cycle late."""
    i = text.index("    // ---- drive registers")
    head, tail = text[:i], text[i:]
    for w in ("cmd_valid", "cmd_op", "cmd_pin", "cmd_data"):
        tail = re.sub(r"\b%s\b" % w, "q_" + w, tail)
    regs = ("    reg q_cmd_valid; reg [2:0] q_cmd_op; reg [4:0] q_cmd_pin; reg [7:0] q_cmd_data;\n"
            "    always @(posedge clk) begin\n"
            "        q_cmd_valid <= rst_n & cmd_valid; q_cmd_op <= cmd_op; q_cmd_pin <= cmd_pin; q_cmd_data <= cmd_data;\n"
            "    end\n")
    return head + regs + tail


TILE_PIN_PIPE = chain(
    sub1("    wire        rep_valid;\n",
         "    wire        rep_valid;\n"
         "    // pipeline register between the core and the pin unit (\"for timing closure\")\n"
         "    reg         pq_valid; reg [2:0] pq_op; reg [4:0] pq_pin; reg [7:0] pq_data;\n"
         "    always @(posedge clk) begin\n"
         "        pq_valid <= rst_n & pin_valid; pq_op <= pin_op; pq_pin <= pin_pin; pq_data <= pin_data;\n"
         "    end\n"),
    sub1(".cmd_valid (pin_valid), .cmd_op (pin_op), .cmd_pin (pin_pin), .cmd_data (pin_data),",
         ".cmd_valid (pq_valid), .cmd_op (pq_op), .cmd_pin (pq_pin), .cmd_data (pq_data),"))

CORE_BLK = """            // run / halt, core-initiated first, host last (2.3)
            for (tp = 0; tp < NT; tp = tp + 1) begin
                if (x_pc[tp]  & do_halt)  begin running[tp] <= 1'b0; halted[tp] <= 1'b1; end
                if (xo_pc[tp] & do_start) begin running[tp] <= 1'b1; halted[tp] <= 1'b0; end
                if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; delay[tp] <= 8'd0; end
            end
"""
HOST_BLK = """            if (host_run_we) begin
                for (tp = 0; tp < NT; tp = tp + 1) begin
                    if (host_run_val[tp]) begin
                        running[tp] <= 1'b1; halted[tp] <= 1'b0;
                    end else begin
                        running[tp] <= 1'b0; delay[tp] <= 8'd0;
                    end
                end
            end
"""
# the host's RUN write applied first, the core's HALT/START/STOP last: the core wins a same-cycle conflict
C_RUN_ORDER = sub1(CORE_BLK + HOST_BLK, HOST_BLK + CORE_BLK)

# name: (file suffix, mutation, default tasks, part, description)
MUTS = {
    # ---- core -------------------------------------------------------------
    "c_tick_long": ("core", sub1(
        "prescale[tt] <= ((prescale[tt] == 16'd0) ? period[tt] : prescale[tt]) - 16'd1;",
        "prescale[tt] <= (prescale[tt] == 16'd0) ? period[tt] : prescale[tt] - 16'd1;"),
        ["core_old", "core_C"], "W",
        "prescaler reloads period, not period - 1: one tick every period + 1 cycles"),
    "c_sett_stopped": ("core", sub1("if (x_tm[tt] & do_sett) begin", "if (sel_tm[tt] & do_sett) begin"),
        ["core_old", "core_S"], "W/S",
        "SETT enable uses the slot select, not 'executes': a stopped thread's slot word restarts its timer"),
    "c_serrx_noend": ("core", sub1("is_wait = 1'b1; wait_base = ser_rx_valid | ser_rx_end;",
                                   "is_wait = 1'b1; wait_base = ser_rx_valid;"),
        ["core_C"], "C", "SERRX ignores the frame end"),
    "c_delay_runwe": ("core", sub1(
        "if (host_run_val[tp]) begin\n                        running[tp] <= 1'b1; halted[tp] <= 1'b0;",
        "if (host_run_val[tp]) begin\n                        running[tp] <= 1'b1; halted[tp] <= 1'b0; delay[tp] <= 8'd0;"),
        ["core_D"], "C (DELAY)", "a host RUN write of 1 to a running thread restarts its DELAY"),
    "c_run_order": ("core", C_RUN_ORDER, ["core_old", "core_S", "core_H"], "H1 / 2.3",
        "host RUN write applied before HALT/START/STOP, so the core's change wins a same-cycle conflict"),
    "c_host_nostop": ("core", sub1("                    end else begin\n                        running[tp] <= 1'b0; delay[tp] <= 8'd0;",
                                   "                    end else begin\n                        delay[tp] <= 8'd0;"),
        ["core_old", "core_H", "core_D"], "H1 / 10.3",
        "a host RUN write of 0 no longer stops a running thread (it only clears its DELAY count)"),
    # ---- pin unit ---------------------------------------------------------
    "p_cmd_late": ("pins", pins_cmd_late, ["pins_P"], "P",
        "the pin unit registers the core's command before applying it (one cycle late)"),
    "p_rep_drops_core": ("pins", sub1("n_uo      = (n_uo & ~rep_uo) | (rep_d8 & rep_uo);",
                                      "n_uo      = rep_valid ? ((uo_out & ~rep_uo) | (rep_d8 & rep_uo)) : n_uo;"),
        ["pins_P"], "P",
        "a replay write of uo pins is applied to the old uo_out, dropping a core write of the same cycle"),
    "p_level2_uo": ("pins", sub1("assign level2 = {uo_d2, lvl_d2};", "assign level2 = {uo_d1, lvl_d2};"),
        ["pins_P"], "C (WTR/WTF)", "level2 of the output pins 16-23 is one cycle old, not two"),
    "p_sync3": ("pins", sub1("assign level  = {uo_out, sync2};", "assign level  = {uo_out, lvl_d1};"),
        ["pins_P"], "C (pin waits)", "a third synchroniser flop: level = pad(c - 3)"),
    # ---- tile glue ----------------------------------------------------------
    "t_pin_pipe": ("tile", TILE_PIN_PIPE, ["tile_F"], "P",
        "a register stage between the core's pin command and the pin unit"),
    "t_level_swap": ("tile", sub1(".level (level), .level2 (level2),\n        .pin_valid",
                                  ".level (level2), .level2 (level),\n        .pin_valid"),
        ["tile_F"], "C (pin waits)", "the core's level and level2 inputs swapped at the tile"),
    "t_outbox_flip": ("tile", sub1(".outbox_full (outbox_full), .outbox_empty (outbox_empty),",
                                   ".outbox_full ({outbox_full[0], outbox_full[1]}), .outbox_empty (outbox_empty),"),
        ["tile_F"], "C (PUSH)", "outbox_full bits reversed at the core port: PUSH waits on the other thread's outbox"),
    "t_host_allowed": ("tile", sub1(".imem_allowed (~running[0] & ~running[1]),",
                                    ".imem_allowed (~(running[0] & running[1])),"),
        ["tile_F"], "H2", "host may use the memory port while one thread runs (De Morgan slip)"),
    "t_fetchok_rd": ("tile", sub1("else fetch_ok <= ~(host_access | cr_access);",
                                  "else fetch_ok <= ~(host_access | cr_mem_we);"),
        ["tile_F"], "H2", "a replay read does not invalidate the next fetch"),
    "h_mem_owner": ("tile", sub1(".imem_allowed (~running[0] & ~running[1]),",
                                 ".imem_allowed (~(dbg_tid ? running[1] : running[0])),"),
        ["tile_F"], "H", "host memory traffic allowed whenever the thread whose fetch it takes is stopped, not only when both are"),
    # ---- capture / host -----------------------------------------------------
    "cap_parity": ("capture", sub1("wire free = ~host_busy & ~(tid ? running[0] : running[1]);",
                                   "wire free = ~host_busy & ~(tid ? running[1] : running[0]);"),
        ["tile_F"], "H2", "capture/replay test the running bit of the current, not the next, slot owner"),
    "h_fifoclr_rst": ("host", sub1("R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];",
                                   "R_FIFOCLR: if (data_idx == 8'd0) begin fifo_clr <= rx_byte[3:0]; "
                                   "rst_pulse <= {|rx_byte[3:2], |rx_byte[1:0]}; end"),
        ["tile_F"], "H/W", "a FIFOCLR write also soft-resets the thread (zeroes NOW, DEADLINE, period of a running thread)"),
}


def tasks():
    t = R.tasks()
    t["core_R"] = dict(kind="core", pre="keyer_", defs=["Q_R"], engine="pdr")
    t["s0core_R"] = dict(kind="core", pre="keyer_s0_", defs=["Q_R"], engine="pdr")
    t["tile_G"] = dict(kind="tile", pre="keyer_", props="tile_glue.sv")
    t["s0tile_G"] = dict(kind="tile", pre="keyer_s0_", props="tile_glue.sv")
    t["pins_X"] = dict(kind="pins", pre="keyer_", props="pins_exact.sv", top="timing_pins_x")
    t["s0pins_X"] = dict(kind="pins", pre="keyer_s0_", props="pins_exact.sv", top="timing_pins_x")
    return t


def build(name, spec, d, mut=None, engine="pdr"):
    os.makedirs(d, exist_ok=True)
    pre = spec["pre"]
    s0 = pre == "keyer_s0_"
    isa = pre + "isa.vh"
    open(os.path.join(d, isa), "w").write(R.frozen(isa))

    def plant(path):
        if not mut:
            return
        suffix, f = MUTS[mut][0], MUTS[mut][1]
        p = os.path.join(d, pre + suffix + ".v")
        if os.path.exists(p):
            mtext = f(open(p).read(), s0)
            open(p, "w").write(mtext)

    reads = []
    if spec["kind"] == "core":
        props = open(os.path.join(HERE, "core_props.sv")).read()
        open(os.path.join(d, "core_props.sv"), "w").write(R.s0name(props) if s0 else props)
        open(os.path.join(d, pre + "core.v"), "w").write(R.frozen(pre + "core.v"))
        plant(None)
        text = open(os.path.join(d, pre + "core.v")).read()
        if spec["defs"]:
            text = R.with_include(text, "core_props.sv")
        open(os.path.join(d, pre + "core.v"), "w").write(text)
        defs = " ".join("-D" + x for x in spec["defs"])
        reads.append("read_verilog -formal -sv %s -I%s %s/%score.v" % (defs, d, d, pre))
        top = pre + "core"
    elif spec["kind"] == "tile":
        for f in R.TILE_FILES:
            open(os.path.join(d, pre + f + ".v"), "w").write(R.frozen(pre + f + ".v"))
        plant(None)
        props = spec.get("props", "tile_props.sv")
        tile = os.path.join(d, pre + "tile.v")
        ttext = R.with_include(open(tile).read(), props)
        open(tile, "w").write(ttext)
        ptext = open(os.path.join(HERE, props)).read()
        if s0:
            ptext = R.s0name(ptext).replace('"keyer_isa.vh"', '"keyer_s0_isa.vh"')
        open(os.path.join(d, props), "w").write(ptext)
        open(os.path.join(d, "sram_free.v"), "w").write(open(os.path.join(HERE, "sram_free.v")).read())
        reads.append("read_verilog -formal -sv -I%s %s %s/sram_free.v" % (d, tile, d))
        for f in R.TILE_FILES[1:]:
            reads.append("read_verilog -sv -I%s %s/%s%s.v" % (d, d, pre, f))
        top = pre + "tile"
    else:
        open(os.path.join(d, pre + "pins.v"), "w").write(R.frozen(pre + "pins.v"))
        plant(None)
        props = spec.get("props", "pins_props.sv")
        open(os.path.join(d, props), "w").write(open(os.path.join(HERE, props)).read())
        reads.append("read_verilog -sv %s/%spins.v" % (d, pre))
        reads.append("read_verilog -formal -sv %s%s/%s" % ("-DQ_S0 " if s0 else "", d, props))
        top = spec.get("top", "timing_pins")
    path = os.path.join(d, "model.ys")
    open(path, "w").write(R.model_script(reads, top, d, engine))
    return path


# run.py's run_task, with our build (bug != None: BMC first, then PDR)
def run_task(name, spec, base, mut=None):
    R.build = lambda n, s, d, bug=None, engine="pdr": build(n, s, d, mut, engine)
    return R.run_task(name, spec, base, bug=("M" if mut else None))


def main(argv):
    T = tasks()
    if "--list" in argv:
        for m, v in MUTS.items():
            print("%-17s %-8s %-12s %-28s %s" % (m, v[0], v[3], ",".join(v[2]), v[4]))
        return 0
    base = os.environ.get("BUILD") or tempfile.mkdtemp(prefix="rt13_")
    print("work directory", base, flush=True)
    if "--frozen" in argv:
        for n in [a for a in argv if not a.startswith("-")]:
            R.line(n, run_task(n, T[n], base))
        return 0
    i = argv.index("--mut")
    m = argv[i + 1]
    names = [a for a in argv[i + 2:] if not a.startswith("-")] or MUTS[m][2]
    for t in names:
        for tt in ([t, "s0" + t] if not t.startswith("s0") and os.environ.get("ONEKIND") is None else [t]):
            res = run_task(tt, T[tt], os.path.join(base, m), mut=m)
            R.line("%s+%s" % (tt, m), res)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
