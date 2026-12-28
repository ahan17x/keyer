#!/usr/bin/env python3
"""The timing theorem's proofs (docs/PROOFS.md), on the frozen RTL.

    python3 formal/timing/run.py                 # every task
    python3 formal/timing/run.py core_C tile_F   # some tasks
    python3 formal/timing/run.py --bug NAME ...  # plant bug NAME, run the tasks it must break
                                                 # (bounded check for the counterexample, then PDR)
    python3 formal/timing/run.py --bugs          # every planted bug
    python3 formal/timing/run.py --list

Environment: REF (git ref of the RTL, default keyer-s5), BUILD (work
directory, default a temporary one), TMO (seconds per engine call, default
1800), JOBS (tasks at a time, default 4), BMC=N (also give the task's bounded verdict to depth N when PDR does
not finish).

Each task is a model of one module built from `git show REF:src/...`:
  core_* / s0core_*   keyer_core / keyer_s0_core alone, every input free,
                      with formal/timing/core_props.sv included before the
                      final endmodule of a copy (the copy differs from the
                      frozen file by that one line; checked here);
  tile_F / s0tile_F   keyer_tile / keyer_s0_tile, every pin free, the SRAM
                      macro replaced by formal/timing/sram_free.v (read data
                      free in every cycle), with tile_props.sv included the
                      same way and the other modules read without FORMAL;
  pins_P / s0pins_P   keyer_pins / keyer_s0_pins unchanged, under the wrapper
                      pins_props.sv.
Added from QA's red team 13 (2026-12-24, D-110 2), which showed that the
tasks above pass a tile whose every pin edge is one cycle late:
  core_R / s0core_R   the core with the Q_R block: a host RUN write sets
                      `running` to the written value (SEMANTICS 2.3, 10.3);
  tile_G / s0tile_G   the tile with tile_glue.sv included instead of
                      tile_props.sv: C and P at the tile, through its own
                      wiring (pin, FIFO and serializer waits on the tile's own
                      units; a committed SET/CLR changes its pin at the end of
                      that slot; host memory requests only while both threads
                      are stopped; no soft reset from a FIFO clear);
  pins_X / s0pins_X   the pin unit under pins_exact.sv: in every cycle the
                      drive registers are what SEMANTICS 5.3 makes of the
                      cycle before (pin_ref.sv), for every command, writer
                      and pin mode; level2 = level two cycles earlier;
                      level = the pads two cycles earlier (5.2).
  core_E / s0core_E   the core alone: the next PC of every instruction, what
                      starts a thread, the reset values, and the one pin
                      command or strobe each instruction sends;
  tile_W / s0tile_W   the tile's wiring (tile_wires.sv): the frozen core, pin
                      unit and FIFOs; host, capture and replay, serializer
                      and memory with free outputs (free_stub);
  tile_H / s0tile_H   the host interface at the tile's pads (tile_host.sv):
                      every strobe against a reference SPI receiver written
                      from SEMANTICS 10; every other unit with free outputs.
Added for QA's finding P1b (2026-12-28), which showed that the tasks above
pass a tile whose output pins are late or crossed, whose input pins are late,
and whose strobes to the serializer and the capture unit are lost:
  tile_P / s0tile_P   tile_pads.sv: from the program's word to the tile's own
                      output ports, and from its input ports to what the
                      program does (5.1 to 5.3, 7.2);
  tile_U / s0tile_U   tile_units.sv: every input port of every unit, in the
                      cycle and with the value SEMANTICS states; the program
                      memory with one tracked word (sram_track.v);
  tile_R / s0tile_R   tile_react.sv: what the serializer's and the capture
                      unit's registers do at the end of the slot that sends
                      them a strobe (14.2, 14.5, 15.2, 15.3, 15.9 c);
  tile_M / s0tile_M   tile_reads.sv: every host read and the IRQ, from the
                      host interface's ports to the tile's uo_out[1:0];
  core_V / s0core_V   core_values.sv: the registers, flags and timers after
                      every instruction (4, 6, 11, 12);
  chip_T              chip_top.sv: the frozen top with the chip's parameters,
                      front end and crossbar, from each tile's ports to the
                      chip's own pads and back (16, 18).
In these a name like u_ser.cfg_we is the unit's own port (see hier()).
core_V is proved by abc's scorr, sequential sweeping by induction: it must
reduce every assertion to the constant "holds" (constant_false()).
The model is built by Yosys with the script sby generates for its abc
engine (formal/core_pdr.sby's flow: prep, formalff, aigmap, write_aiger),
and proved by abc's PDR: an unbounded proof, "Property proved." The DELAY
tasks (core_D, s0core_D) are proved by k-induction instead, with
yosys-smtbmc and z3 on the SMT2 model sby builds for its smtbmc engine
(formal/core.sby's flow): no violation in the first K cycles after reset,
and K cycles that satisfy every assertion, from any state at all, are never
followed by one that does not (K=6, as core.sby's depth; set K to change
it). ENGINE=pdr or ENGINE=kind forces one engine for every task. One line
per task:
    TIMING <task> PASS|FAIL|UNKNOWN|ERROR  <build> + <engine> s  [detail]
Exit status 0 only if every task passes (with --bug / --bugs: only if every
task the bug must break FAILS).
"""
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
REF = os.environ.get("REF", "keyer-s5")
TMO = int(os.environ.get("TMO", "1800"))
BMC = int(os.environ.get("BMC", "0"))
K = int(os.environ.get("K", "6"))
ENGINE = os.environ.get("ENGINE", "")
JOBS = int(os.environ.get("JOBS", "4"))

CORE_PARTS = {"old": [], "S": ["Q_S"], "C": ["Q_C"], "D": ["Q_D"], "H": ["Q_H"], "R": ["Q_R"], "E": ["Q_E"]}
UNIT = {"u_core": "core", "u_pins": "pins", "u_imem": "imem", "u_cr": "capture", "u_ser": "ser",
        "u_host": "host", "u_inbox": "fifo", "u_outbox": "fifo"}
TILE_FILES = ["tile", "core", "fifo", "imem", "pins", "host", "capture", "ser"]

# QA red team 13's c_run_order: the host's RUN write applied first and the
# core's HALT/START/STOP last, so the core wins a same-cycle conflict
_CORE_BLK = """            // run / halt, core-initiated first, host last (2.3)
            for (tp = 0; tp < NT; tp = tp + 1) begin
                if (x_pc[tp]  & do_halt)  begin running[tp] <= 1'b0; halted[tp] <= 1'b1; end
                if (xo_pc[tp] & do_start) begin running[tp] <= 1'b1; halted[tp] <= 1'b0; end
                if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; delay[tp] <= 8'd0; end
            end
"""
_HOST_BLK = """            if (host_run_we) begin
                for (tp = 0; tp < NT; tp = tp + 1) begin
                    if (host_run_val[tp]) begin
                        running[tp] <= 1'b1; halted[tp] <= 1'b0;
                    end else begin
                        running[tp] <= 1'b0; delay[tp] <= 8'd0;
                    end
                end
            end
"""

# name: (file suffix (keyer_<x>.v / keyer_s0_<x>.v), old text, new text, tasks it must break)
# Old and new may be tuples of texts: several edits of the one file, in order.
BUGS = {
    "slot_regs": ("core", "    wire [NT-1:0] x_rf   = sel_rf & run_ok;",
                  "    wire [NT-1:0] x_rf   = run_ok;", ["core_S"],
                  "the register file's write enable forgets the slot owner"),
    "slot_strobe": ("core", "        if (!exec_io) begin\n            pin_valid = 1'b0;",
                    "        if (1'b0) begin\n            pin_valid = 1'b0;", ["core_S"],
                    "a pin command leaves the core in a slot whose owner does not execute"),
    "commit_serwt": ("core", "is_wait = 1'b1; wait_base = ser_tx_idle & ~ser_tx_full; end",
                     "is_wait = 1'b1; wait_base = ser_tx_idle; end", ["core_C"],
                     "SERWT ignores a full holding register"),
    "commit_setc": ("core", "                `KEYER_SETC:  begin c_we = 1'b1; c_val = 1'b1; end",
                    "                `KEYER_SETC:  begin c_we = 1'b1; c_val = 1'b1; done = ~out_full; end",
                    ["core_C"], "SETC, not on the list, blocks while the outbox is full"),
    "delay_long": ("core", "                    if (delay_load) delay[tp] <= imm8;",
                   "                    if (delay_load) delay[tp] <= imm8 + 8'd1;", ["core_D"],
                   "DELAY n occupies n + 2 slots"),
    "delay_stop": ("core",
                   "                if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; delay[tp] <= 8'd0; end",
                   "                if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; end", ["core_D"],
                   "STOP leaves the stopped thread's DELAY count"),
    "stop_softreset": ("core", "                if (host_rst[tp]) begin\n                    lr[tp] <=",
                       "                if (host_rst[tp]) begin\n                    running[tp] <= 1'b0;\n"
                       "                    lr[tp] <=", ["core_H"],
                       "a host soft reset also stops the thread"),
    "waitd_early": ("core", "    wire [7:0]  tm_k       = tm_misc ? imm8 : 8'd0;",
                    "    wire [7:0]  tm_k       = 8'd0;", ["core_old", "core_C"],
                    "WAITD k completes when DEADLINE, not DEADLINE + k, is reached"),
    "fetch_engine": ("capture", "    wire free = ~host_busy & ~(tid ? running[0] : running[1]);",
                     "    wire free = ~host_busy;", ["tile_F"],
                     "capture and replay take the memory port from a running thread"),
    "fetch_host": ("tile", "        .imem_allowed (~running[0] & ~running[1]),",
                   "        .imem_allowed (1'b1),", ["tile_F"],
                   "the host reads and writes program memory while a thread runs"),
    "pins_glitch": ("pins", "            uo_out  <= n_uo;",
                    "            uo_out  <= n_uo ^ {sync2[0], 7'd0};", ["pins_P"],
                    "an output register follows an input pad with no write"),
    # QA's red team 13 (2026-12-24): ten bugs the tasks above did not catch;
    # each is caught by one of the tasks it added (D-110 2).
    "rt13_pin_pipe": ("tile",
                      ("    wire        rep_valid;\n",
                       ".cmd_valid (pin_valid), .cmd_op (pin_op), .cmd_pin (pin_pin), .cmd_data (pin_data),"),
                      ("    wire        rep_valid;\n"
                       "    reg         pq_valid; reg [2:0] pq_op; reg [4:0] pq_pin; reg [7:0] pq_data;\n"
                       "    always @(posedge clk) begin\n"
                       "        pq_valid <= rst_n & pin_valid; pq_op <= pin_op; pq_pin <= pin_pin; pq_data <= pin_data;\n"
                       "    end\n",
                       ".cmd_valid (pq_valid), .cmd_op (pq_op), .cmd_pin (pq_pin), .cmd_data (pq_data),"),
                      ["tile_G"], "a register between the core's pin command and the pin unit: every pin edge one cycle late"),
    "rt13_level_swap": ("tile", ".level (level), .level2 (level2),\n        .pin_valid",
                        ".level (level2), .level2 (level),\n        .pin_valid", ["tile_G"],
                        "the core's level and level2 swapped at the tile: WT0/WT1 two cycles late"),
    "rt13_outbox_flip": ("tile", ".outbox_full (outbox_full), .outbox_empty (outbox_empty),",
                         ".outbox_full ({outbox_full[0], outbox_full[1]}), .outbox_empty (outbox_empty),",
                         ["tile_G"], "PUSH waits on the other thread's outbox"),
    "rt13_mem_owner": ("tile", ".imem_allowed (~running[0] & ~running[1]),",
                       ".imem_allowed (~(dbg_tid ? running[1] : running[0])),", ["tile_G"],
                       "the host uses program memory whenever the thread whose fetch it takes is stopped"),
    "rt13_fifoclr_rst": ("host", "R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];",
                         "R_FIFOCLR: if (data_idx == 8'd0) begin fifo_clr <= rx_byte[3:0]; "
                         "rst_pulse <= {|rx_byte[3:2], |rx_byte[1:0]}; end", ["tile_G"],
                         "a FIFOCLR write also soft-resets the thread"),
    "rt13_rep_drops_core": ("pins", "n_uo      = (n_uo & ~rep_uo) | (rep_d8 & rep_uo);",
                            "n_uo      = rep_valid ? ((uo_out & ~rep_uo) | (rep_d8 & rep_uo)) : n_uo;",
                            ["pins_X"], "a replay write of uo drops the core's write of the same cycle"),
    "rt13_level2_uo": ("pins", "assign level2 = {uo_d2, lvl_d2};", "assign level2 = {uo_d1, lvl_d2};",
                       ["pins_X"], "level2 of the output pins is one cycle old, not two"),
    "rt13_sync3": ("pins", "assign level  = {uo_out, sync2};", "assign level  = {uo_out, lvl_d1};",
                   ["pins_X"], "a third synchroniser flop: level = pad(c - 3)"),
    "rt13_run_order": ("core", _CORE_BLK + _HOST_BLK, _HOST_BLK + _CORE_BLK, ["core_R"],
                       "the core's HALT/START/STOP win over a host RUN write of the same cycle"),
    "rt13_host_nostop": ("core",
                         "                    end else begin\n                        running[tp] <= 1'b0; delay[tp] <= 8'd0;",
                         "                    end else begin\n                        delay[tp] <= 8'd0;", ["core_R"],
                         "a host RUN write of 0 does not stop a running thread"),
    # QA's red team 18 (2026-12-26): the 25 bugs, and h02 without a verdict,
    # that passed the 20 tasks of 2026-12-24. An optional sixth field names
    # the one tile kind that has the code ("keyer_": the 512-word tile).
    "rt18_c01_wait_twice": ("core",
        '                    pc[tp] <= pc_next;\n',
        '                    pc[tp] <= blocked[tp] ? pc_cur : pc_next;\n',
        ["core_E"], 'a wait that blocked at least once does not advance the PC when it completes: it is executed a second time'),
    "rt18_c02_rst_pc": ("core",
        '                    pc[tp] <= pc_next;\n',
        '                    pc[tp] <= host_rst[tp] ? pc_cur : pc_next;\n',
        ["core_E"], "an instruction that commits in the cycle of its thread's soft reset is executed again"),
    "rt18_c03_halt_starts": ("core",
        "`KEYER_HALT:  do_halt = 1'b1;",
        "`KEYER_HALT:  begin do_halt = 1'b1; do_start = 1'b1; end",
        ["core_E"], 'HALT also starts the other thread'),
    "rt18_c05_bp_level2": ("core",
        'wire        blv    = lvl32[bpin];',
        'wire        blv    = lvl232[bpin];',
        ["core_E"], 'BP0/BP1 read level2: a poll loop sees a pin two cycles late'),
    "rt18_c06_bdr_late": ("core",
        '`KEYER_COND_DR:  if (tm_reached) pc_next',
        "`KEYER_COND_DR:  if (tm_reached && tm_diff != 16'd0) pc_next",
        ["core_E"], 'BDR branches one tick after the deadline'),
    "rt18_c07_reset_run1": ("core",
        "running <= {NT{1'b0}}; halted <=",
        "running <= 2'b10; halted <=",
        ["core_E"], 'thread 1 comes out of reset running, with no RUN write and no START'),
    "rt18_c08_reset_vals": ("core",
        ("cyc    <= 16'd0;",
         "period[tt] <= 16'd0; prescale[tt] <= 16'd0; now[tt] <= 16'd0; deadline[tt] <= 16'd0;\n            end\n"),
        ("cyc    <= 16'd2;",
         "period[tt] <= 16'd0; prescale[tt] <= 16'd0; now[tt] <= 16'hFFFF; deadline[tt] <= 16'd0;\n            end\n"),
        ["core_E"], 'after reset CYC is 2, not 0, and NOW is 0xFFFF, so the deadline does not count as reached'),
    "rt18_c15_push1_lost": ("core",
        'outbox_push = x_io & {NT{push_req}};',
        "outbox_push = x_io & {NT{push_req}} & 2'b01;",
        ["core_E"], 'a PUSH of thread 1 completes and pushes nothing'),
    "rt18_p01_pinmode_drop": ("pins",
        'n_uio_out = n_uio_out & ~host_mode_val;',
        'n_uio_out = uio_out & ~host_mode_val;',
        ["pins_X"], "a host PINMODE write drops the core's SET/CLR of the same cycle on every pin 0-7, also pins it does not name"),
    "rt18_p02_ser_sel_drop": ("pins",
        '        // serializer write(p, v, e) on',
        "        if (ser_valid) n_uio_out = (n_uio_out & ~(8'd3 << {ser_k, 1'b0})) | (uio_out & (8'd3 << {ser_k, 1'b0}));\n        // serializer write(p, v, e) on",
        ["pins_X"], "a serializer write of one pin of its pair (SPI master, ser_sel) drops the core's write of the other pin", "keyer_"),
    "rt18_p03_ser_wout_drop": ("pins",
        ('n_uio_out = (n_uio_out & ~(ser_w & {8{ser_wout}})) | (ser_v8 & ser_w & {8{ser_wout}});',),
        ('n_uio_out = (n_uio_out & ~ser_w) | ((ser_wout ? ser_v8 : uio_out) & ser_w);',),
        ["pins_X"], "a serializer release (wout = 0, writes uio_oe only) drops the core's uio_out write of the same cycle"),
    "rt18_p04_od_defer": ("pins",
        ('    integer i;\n    always @(*) begin\n',
         '        if (cmd_valid) begin\n',
         '                            n_uio_oe  = cmd_data[0] ? (uio_oe & ~pin_bit) : (uio_oe | pin_bit);\n'),
        ("    integer i;\n    reg [7:0] pend_m, pend_v;\n    always @(posedge clk) if (!rst_n) begin pend_m <= 8'd0; pend_v <= 8'd0; end\n        else if (cmd_valid) begin pend_m <= (cmd_op == OP_WRITE) ? (od_mask & pin_bit) : 8'd0; pend_v <= {8{~cmd_data[0]}}; end\n    always @(*) begin\n",
         '        if (cmd_valid) begin\n            n_uio_oe = (uio_oe & ~(pend_m & od_mask)) | (pend_m & od_mask & pend_v);\n',
         ''),
        ["pins_X"], 'SET/CLR on an open-drain pin reaches the pad only at the next pin command, whenever that is'),
    "rt18_p05_set_releases": ("pins",
        'n_uio_out = cmd_data[0] ? (uio_out | pin_bit) : (uio_out & ~pin_bit);',
        'n_uio_out = cmd_data[0] ? (uio_out | pin_bit) : (uio_out & ~pin_bit);\n                            if (cmd_data[0]) n_uio_oe = uio_oe & ~pin_bit;',
        ["pins_X"], 'SET on a push-pull pin 0-7 also clears its output enable: the pad is released, not driven high'),
    "rt18_p06_uo16": ("pins",
        "wire [7:0] uo_allowed = 8'hFC;",
        "wire [7:0] uo_allowed = 8'hFF;",
        ["pins_X"], 'SET 16 / SET 17 write, and pins 16, 17 read back 1'),
    "rt18_p07_pin24": ("pins",
        "(cmd_pin >= 5'd16) && (cmd_pin < 5'd24);",
        "(cmd_pin >= 5'd16);",
        ["pins_X"], 'SET/CLR of the reserved pins 26-31 write pins 18-23'),
    "rt18_p10_reset_oe": ("pins",
        "uio_out <= 8'd0; uio_oe <= 8'd0; od_mask",
        "uio_out <= 8'd0; uio_oe <= 8'hFF; od_mask",
        ["pins_X"], 'all bidirectional pins are driven low after reset'),
    "rt18_p11_outb_prev": ("pins",
        ('    integer i;\n    always @(*) begin\n',
         '                            n_uio_out[i] = cmd_data[i];\n'),
        ('    integer i;\n    reg [7:0] cd_q;\n    always @(posedge clk) if (cmd_valid && cmd_op == OP_OUTB) cd_q <= cmd_data;\n    always @(*) begin\n',
         '                            n_uio_out[i] = cd_q[i];\n'),
        ["pins_X"], 'OUTB writes the byte of the OUTB before it: the pins show a byte one OUTB late'),
    "rt18_t01_run_swap": ("tile",
        '.host_run_val (run_val)',
        '.host_run_val ({run_val[0], run_val[1]})',
        ["tile_W"], "the host's RUN bits reach the other thread"),
    "rt18_t02_rst_swap": ("tile",
        '.host_rst (rst_pulse)',
        '.host_rst ({rst_pulse[0], rst_pulse[1]})',
        ["tile_W"], "the host's soft reset clears the other thread's timer, DELAY count, LR and flags"),
    "rt18_t03_pcwe_swap": ("tile",
        '.host_pc_we (pc_we)',
        '.host_pc_we ({pc_we[0], pc_we[1]})',
        ["tile_W"], "a PC0 write moves thread 1's PC and the reverse"),
    "rt18_t04_push_swap": ("tile",
        '.push (outbox_push[g])',
        '.push (outbox_push[1-g])',
        ["tile_W"], "PUSH appends to the other thread's outbox"),
    "rt18_t09_cmd_rep": ("tile",
        '.cmd_valid (pin_valid)',
        '.cmd_valid (pin_valid & ~rep_valid)',
        ["tile_W"], "at the tile a replay apply drops the core's pin command of the same cycle, whatever pins the two name"),
    "rt18_t10_cmd_ser": ("tile",
        '.cmd_valid (pin_valid)',
        ".cmd_valid (pin_valid & ~(ser_pin_valid & pin_pin < 5'd8))",
        ["tile_W"], "at the tile a serializer write drops the core's command to any pin 0-7 of the same cycle"),
    "rt18_h01_clr_then_rst": ("host",
        "run_we <= 1'b0; rst_pulse <= 2'b00; pc_we",
        "run_we <= 1'b0; rst_pulse <= {|fifo_clr[3:2], |fifo_clr[1:0]}; pc_we",
        ["tile_H"], 'a FIFOCLR write soft-resets the thread one cycle after it clears the FIFO'),
    "rt18_h02_ctrl_again": ("host",
        "R_CTRL: if (data_idx == 8'd0) begin",
        "R_CTRL: if (data_idx[0] == 1'b0) begin",
        ["tile_H"], 'the third byte of a CTRL write is obeyed again (it can stop or reset a thread)'),
    "rt18_f01_full15": ("fifo",
        'assign full    = (wr_ptr[AW-1:0] == rd_ptr[AW-1:0]) && (wr_ptr[AW] != rd_ptr[AW]);',
        'assign full    = count[AW] | (&count[AW-1:0]);',
        ["tile_W"], 'a FIFO is full at 15 entries: PUSH blocks one byte early'),
}


from bugs_p1b import QA_P1B
BUGS.update(QA_P1B)

def sh(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, **kw)


def frozen(name):
    r = subprocess.run(["git", "-C", ROOT, "show", "%s:src/%s" % (REF, name)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if r.returncode:
        sys.exit("cannot read src/%s at %s: %s" % (name, REF, r.stderr.strip()))
    return r.stdout


def with_include(text, inc):
    """The frozen module with one `include line before its final endmodule.
    Give `inc` as an absolute path: Yosys looks in the current directory
    before the including file's (QA red team 13, G11)."""
    i = text.rindex("endmodule")
    out = text[:i] + '`include "%s"\n' % inc + text[i:]
    assert out.replace('`include "%s"\n' % inc, "", 1) == text
    return out


def s0name(text):
    return text.replace("`KEYER_", "`KEYER_S0_")


def free_stub(text):
    """The module of `text` with the same ports and parameters and nothing
    inside but a free value ($anyseq, new in every cycle) on every output:
    an over-approximation of the module, whatever it does."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    m = re.search(r"^module\b.*?\)\s*;", text, re.M | re.S)
    head = re.sub(r"\boutput\s+reg\b", "output wire", m.group(0))
    outs = re.findall(r"\boutput\s+wire\s*(?:\[[^\]]*\]\s*)?(\w+)\s*(?=[,)])", head)
    if not outs or len(outs) != len(re.findall(r"\boutput\b", head)):
        sys.exit("free_stub: not every output of %s is read" % head.split()[1])
    return "`default_nettype none\n" + head + "\n" + "".join("    assign %s = $anyseq;\n" % o for o in outs) + "endmodule\n"


HIER = re.compile(r"\b((?:fifos\[\d\]\.|tile\d\.)?u_\w+(?:\.u_\w+)*)\.(\w+)\b")


def hier(text, module_of, params=()):
    """Let a property at the top of a model name a port or register INSIDE an
    instance (u_ser.cfg_we). Yosys' Verilog front end has no hierarchical
    references, but its flatten pass joins a wire of the parent that is called
    \\u_ser.cfg_we and marked hierconn to that very wire of the instance. So
    each such name in `text` becomes an escaped identifier, declared with the
    width the instance's module gives it. model_script checks that every one
    was joined. module_of maps an instance name to its module's source text."""
    decl = []
    text = re.sub(r"//[^\n]*", "", text)
    for inst, sig in sorted(set(HIER.findall(text))):
        src = re.sub(r"/\*.*?\*/|//[^\n]*", " ", module_of(inst), flags=re.S)
        width = None
        for m in re.finditer(r"\b(?:wire|reg)\b\s*(?:signed\s*)?(\[[^\]]*\])?([^;]*?)(?=[;)]|\binput\b|\boutput\b)", src, re.S):
            names = re.sub(r"=[^,;]*", "", m.group(2))
            if re.search(r"(?<![\w\[])%s\b(?!\s*\[)" % sig, names):
                width = m.group(1) or ""
                break
        if width is None:       # only the other tile kind has it; a use of it is then a Yosys error
            continue
        for k, v in params:
            width = re.sub(k, str(v), width)
        decl.append("    (* hierconn *) wire %s \\%s.%s ;" % (width, inst, sig))
    names = HIER.sub(lambda m: "\\%s.%s " % m.groups(), text)
    at = names.index(");\n") + 3 if re.search(r"^module\b", names, re.M) else 0
    return names[:at] + "\n".join(decl) + "\n" + names[at:]


CHIP_FILES = ["tt_um_ahan17x_keyer.v", "keyer_front.v", "keyer_xbar.v", "keyer_tile.v", "keyer_s0_tile.v"]


def paste(text):
    """The property text with the shared reference files (*.svh) in place of their `include lines."""
    return re.sub(r'`include "(\w+\.svh)"', lambda m: open(os.path.join(HERE, m.group(1))).read(), text)


def core_params(s0):
    """The parameters that give the widths hier() reads, with their values here."""
    return ((r"\bAW\b", 4), (r"\bWIDTH\b", 8), (r"\bNTHREADS\b", 2), (r"\bNT\b", 2), (r"\bTW\b", 1),
            (r"\$bits\(pc_cur\)", 8 if s0 else 9))


def tasks():
    t = {}
    for kind, pre in (("core", "keyer_"), ("s0core", "keyer_s0_")):
        for part, defs in CORE_PARTS.items():
            t["%s_%s" % (kind, part)] = dict(kind="core", pre=pre, defs=defs,
                                             engine="kind" if part == "D" else "pdr")
    t["tile_F"] = dict(kind="tile", pre="keyer_")
    t["s0tile_F"] = dict(kind="tile", pre="keyer_s0_")
    t["tile_G"] = dict(kind="tile", pre="keyer_", props="tile_glue.sv")
    t["s0tile_G"] = dict(kind="tile", pre="keyer_s0_", props="tile_glue.sv")
    for name, props, real in (("tile_W", "tile_wires.sv", ("core", "pins", "fifo")),
                              ("tile_H", "tile_host.sv", ("host",))):
        t[name] = dict(kind="tile", pre="keyer_", props=props, real=real)
        t["s0" + name] = dict(kind="tile", pre="keyer_s0_", props=props, real=real)
    for name, props, real in (("tile_P", "tile_pads.sv", ("core", "pins", "fifo")),
                              ("tile_U", "tile_units.sv", ("core", "pins", "fifo", "imem")),
                              ("tile_R", "tile_react.sv", ("core", "ser", "capture")),
                              ("tile_M", "tile_reads.sv", ("host",))):
        t[name] = dict(kind="tile", pre="keyer_", props=props, real=real, hier=True)
        t["s0" + name] = dict(kind="tile", pre="keyer_s0_", props=props, real=real, hier=True)
    t["chip_T"] = dict(kind="chip", pre="", hier=True)
    for name in ("tile_U", "s0tile_U"):
        t[name]["sram"] = "sram_track.v"
    for name in ("tile_H", "s0tile_H"):
        t[name]["bmc"] = 10        # its counterexamples are whole SPI transactions: PDR finds them sooner
    for name, unit, props, top, extra in (
            ("core_V", "core", "core_values.sv", "timing_values", dict(sweep=True, bmc=20)),
            ("ser_X", "ser", "ser_exact.sv", "timing_ser_x", {}),
            ("cap_X", "capture", "cap_exact.sv", "timing_cap_x", {}),
            ("fifo_X", "fifo", "fifo_exact.sv", "timing_fifo_x", dict(ind=2))):
        for p0, pre in (("", "keyer_"), ("s0", "keyer_s0_")):
            t[p0 + name] = dict(kind="unit", pre=pre, unit=unit, props=props, top=top, hier=True, **extra)
    t["pins_P"] = dict(kind="pins", pre="keyer_")
    t["s0pins_P"] = dict(kind="pins", pre="keyer_s0_")
    t["pins_X"] = dict(kind="pins", pre="keyer_", props="pins_exact.sv", top="timing_pins_x")
    t["s0pins_X"] = dict(kind="pins", pre="keyer_s0_", props="pins_exact.sv", top="timing_pins_x")
    return t


def plant(d, pre, bug):
    """Apply planted bug to the copy of the frozen file in d. Returns False if not this tile kind's file."""
    suffix, old, new = BUGS[bug][:3]
    path = os.path.join(d, pre + suffix + ".v")
    if not os.path.exists(path):
        return False
    olds, news = (old, new) if isinstance(old, tuple) else ((old,), (new,))
    text = open(path).read()
    for o, n in zip(olds, news):
        if pre == "keyer_s0_":
            o, n = s0name(o), s0name(n)
        if text.count(o) != 1:
            sys.exit("bug %s: the text to replace occurs %d times in %s" % (bug, text.count(o), path))
        text = text.replace(o, n)
    open(path, "w").write(text)
    return True


def build(name, spec, d, bug=None, engine="pdr"):
    """Write the sources and the Yosys script of task `name` into d; return the script path."""
    os.makedirs(d, exist_ok=True)
    pre = spec["pre"]
    isa = pre + "isa.vh"
    if spec["kind"] != "chip":
        open(os.path.join(d, isa), "w").write(frozen(isa))
    s0 = "-DQ_S0 " if pre == "keyer_s0_" else ""
    reads = []
    if spec["kind"] == "core":
        props = open(os.path.join(HERE, "core_props.sv")).read()
        open(os.path.join(d, "core_props.sv"), "w").write(s0name(props) if pre == "keyer_s0_" else props)
        open(os.path.join(d, pre + "core.v"), "w").write(frozen(pre + "core.v"))
        if bug:
            plant(d, pre, bug)
        text = open(os.path.join(d, pre + "core.v")).read()
        if spec["defs"]:
            text = with_include(text, os.path.join(d, "core_props.sv"))
        open(os.path.join(d, pre + "core.v"), "w").write(text)
        defs = " ".join("-D" + x for x in spec["defs"])
        reads.append("read_verilog -formal -sv %s%s -I%s %s/%score.v" % (s0, defs, d, d, pre))
        top = pre + "core"
    elif spec["kind"] == "chip":
        cfg = frozen("config.json")
        if '"SYNTH_PARAMETERS": ["NCORES=3", "MEM512=1"]' not in cfg:
            sys.exit("chip_T is written for NCORES=3 MEM512=1; src/config.json at %s says otherwise" % REF)
        files = {f: frozen(f) for f in CHIP_FILES}
        for f in files:
            open(os.path.join(d, f), "w").write(files[f])
        if bug:
            plant(d, "", bug)
        for f in CHIP_FILES[3:]:
            stub = free_stub(files[f])
            open(os.path.join(d, f), "w").write(stub)
            reads.append("read_verilog -formal -sv %s/%s" % (d, f))
        for f in CHIP_FILES[1:3]:
            reads.append("read_verilog -sv %s/%s" % (d, f))
        path = os.path.join(d, CHIP_FILES[0])
        text = with_include(open(path).read(), os.path.join(d, "chip_top.sv"))
        open(path, "w").write(text)
        ptext = hier(paste(open(os.path.join(HERE, "chip_top.sv")).read()),
                     lambda inst: files[{"u_front": "keyer_front.v", "u_xbar": "keyer_xbar.v",
                                         "tile0.u_tile": "keyer_tile.v"}.get(inst, "keyer_s0_tile.v")], ())
        open(os.path.join(d, "chip_top.sv"), "w").write(ptext)
        reads.append("read_verilog -formal -sv %s" % path)
        top = CHIP_FILES[0][:-2]
        reads.append("chparam -set NCORES 3 -set MEM512 1 %s" % top)
    elif spec["kind"] == "unit":            # one frozen unit under a wrapper module of its own
        unit, props = spec["unit"], spec["props"]
        path = os.path.join(d, pre + unit + ".v")
        open(path, "w").write(frozen(pre + unit + ".v"))
        if bug:
            plant(d, pre, bug)
        text, view = open(path).read(), ""
        if os.path.exists(os.path.join(HERE, unit + "_view.sv")):
            view = open(os.path.join(HERE, unit + "_view.sv")).read()
            open(os.path.join(d, unit + "_view.sv"), "w").write(view)
            text = with_include(text, os.path.join(d, unit + "_view.sv"))
            open(path, "w").write(text)
        ptext = hier(open(os.path.join(HERE, props)).read(), lambda inst: text + view, core_params(s0))
        ptext = ptext.replace("keyer_" + unit, pre + unit)
        ptext = ptext.replace('`include "keyer_isa.vh"', '`include "%s"' % os.path.join(d, isa))
        open(os.path.join(d, props), "w").write(s0name(ptext) if pre == "keyer_s0_" else ptext)
        reads.append("read_verilog -sv -I%s %s" % (d, path))
        reads.append("read_verilog -formal -sv %s-I%s %s/%s" % (s0, d, d, props))
        top = spec["top"]
    elif spec["kind"] == "tile":
        for f in TILE_FILES:
            open(os.path.join(d, pre + f + ".v"), "w").write(frozen(pre + f + ".v"))
        if bug:
            plant(d, pre, bug)
        props = spec.get("props", "tile_props.sv")
        tile = os.path.join(d, pre + "tile.v")
        text = with_include(open(tile).read(), os.path.join(d, props))
        open(tile, "w").write(text)
        ptext = paste(open(os.path.join(HERE, props)).read())
        if "pins" not in spec.get("real", TILE_FILES[1:]):     # a stand-in has no registers to name
            ptext = re.sub(r"`ifdef REAL_PINS.*?`endif\n", "", ptext, flags=re.S)
        if spec.get("hier"):
            view = open(os.path.join(HERE, "core_view.sv")).read()
            core = os.path.join(d, pre + "core.v")
            open(os.path.join(d, "core_view.sv"), "w").write(view)
            text = with_include(open(core).read(), os.path.join(d, "core_view.sv"))
            open(core, "w").write(text)

            def module_of(inst):
                unit = inst.split(".")[-1]
                if unit in ("u_sram", "u_w"):
                    mods = open(os.path.join(HERE, "sram_track.v")).read().split("\nmodule ")
                    return mods[3 if unit == "u_w" else 2 if s0 else 1]
                return open(os.path.join(d, pre + UNIT[unit] + ".v")).read() + (view if unit == "u_core" else "")
            ptext = hier(ptext, module_of,
                         core_params(s0))
        ptext = ptext.replace('`include "keyer_isa.vh"', '`include "%s"' % os.path.join(d, isa))
        open(os.path.join(d, props), "w").write(s0name(ptext) if pre == "keyer_s0_" else ptext)
        sram = spec.get("sram", "sram_free.v")
        open(os.path.join(d, sram), "w").write(open(os.path.join(HERE, sram)).read())
        # the tile copy and the memory stub carry formal statements; the
        # other modules are read as for synthesis, without FORMAL
        real = spec.get("real", TILE_FILES[1:])
        reads.append("read_verilog -formal -sv %s%s-I%s %s %s/%s" % (
            s0, "-DREAL_PINS ", d, tile, d, sram))
        if "timing_pin_ref" in ptext:
            reads.append("read_verilog -sv %s" % os.path.join(HERE, "pin_ref.sv"))
        for f in TILE_FILES[1:]:
            path = os.path.join(d, pre + f + ".v")
            if f not in real:
                stub = free_stub(open(path).read())
                open(path, "w").write(stub)
                reads.append("read_verilog -formal -sv %s" % path)
                continue
            reads.append("read_verilog -sv -I%s %s/%s%s.v" % (d, d, pre, f))
        top = pre + "tile"
    else:
        open(os.path.join(d, pre + "pins.v"), "w").write(frozen(pre + "pins.v"))
        if bug:
            plant(d, pre, bug)
        props = spec.get("props", "pins_props.sv")
        open(os.path.join(d, props), "w").write(open(os.path.join(HERE, props)).read())
        if props == "pins_exact.sv":
            reads.append("read_verilog -sv %s" % os.path.join(HERE, "pin_ref.sv"))
        reads.append("read_verilog -sv %s/%spins.v" % (d, pre))
        reads.append("read_verilog -formal -sv %s%s/%s" % (s0, d, props))
        top = spec.get("top", "timing_pins")
    path = os.path.join(d, "model.ys")
    open(path, "w").write(model_script(reads, top, d, engine, spec.get("hier")))
    return path


def model_script(reads, top, d, engine="pdr", hier=False):
    """sby's model scripts (design.ys, design_prep.ys, then design_aiger.ys for
    the abc engine or design_smt2.ys for the smtbmc engine), as one script."""
    script = "\n".join(reads) + "\n"
    if hier:                    # join the names inside the instances first (see hier())
        script += "hierarchy -check -top %s\nproc\nflatten\nselect -assert-none w:* a:hierconn %%i\n" % top
    script += """prep -top %s
hierarchy -smtcheck
rename -witness
scc -select; simplemap; select -clear
memory_nordff
async2sync
chformal -assume -early
opt_clean
formalff -setundef -clk2ff -ff2anyinit -hierarchy
chformal -live -fair -cover -remove
opt_clean
check
setundef -undriven -anyseq
opt -fast
rename -witness
opt_clean
""" % top
    if engine == "kind":
        script += """hierarchy -smtcheck
delete */t:$print
formalff -assume
dffunmap
tee -o %s/stat.txt stat
write_smt2 -wires %s/design.smt2
""" % (d, d)
    else:
        script += """delete */t:$print
hierarchy -simcheck
formalff -assume
flatten
setundef -undriven -anyseq
setattr -unset keep
delete -output
opt -full
techmap
opt -fast
memory_map -formal
formalff -clk2ff -ff2anyinit
simplemap
dffunmap
aigmap
opt_clean
tee -o %s/stat.txt stat
write_aiger -I -B -zinit -no-startoffset -map %s/design.aim %s/design.aig
""" % (d, d, d)
    return script


def kind_proof(d):
    """k-induction with yosys-smtbmc and z3, as sby's `mode prove` does: base case and step, both K deep."""
    smt = os.path.join(d, "design.smt2")
    t0 = time.time()
    base = sh(["yosys-smtbmc", "-s", "z3", "--presat", "--noprogress", "-t", str(K), smt])
    step = sh(["yosys-smtbmc", "-s", "z3", "--presat", "--noprogress", "-i", "-t", str(K), smt])
    te = time.time() - t0
    open(os.path.join(d, "kind.log"), "w").write(base.stdout + "\n==== induction step ====\n" + step.stdout)
    b_ok = "Status: PASSED" in base.stdout
    s_ok = "Status: PASSED" in step.stdout
    if b_ok and s_ok:
        return "PASS", te, "k-induction, k = %d: base case and step pass; proved for every depth" % K
    if not b_ok and "Status: FAILED" in base.stdout:
        m = re.search(r"Assert failed in [^\n]*?(\w+\.s?v:\d+)", base.stdout)
        st = re.findall(r"Checking assertions in step (\d+)", base.stdout)
        return "FAIL", te, "k-induction base case: counterexample in cycle %s (%s)" % (
            st[-1] if st else "?", m.group(1) if m else "?")
    if b_ok and "Status: FAILED" in step.stdout:
        m = re.search(r"Assert failed in [^\n]*?(\w+\.s?v:\d+)", step.stdout)
        return "UNKNOWN", te, "k-induction, k = %d: step fails (%s); BOUNDED: no violation in %d cycles" % (
            K, m.group(1) if m else "?", K)
    return "ERROR", te, "yosys-smtbmc gave no status"


def constant_false(aig):
    """True if the AIGER file has no latch, no gate and only the constant 0 as
    `bad` output: what abc's scorr (sequential sweeping by induction, which
    merges only what it proves equal in every reachable state) leaves of a
    model whose every assertion holds."""
    if not os.path.exists(aig):
        return False
    text = open(aig, "rb").read().split(b"\n")
    m = re.match(rb"aig (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)( \d+)*$", text[0])
    if not m:
        return False
    inputs, latches, outs, ands, bad = (int(x) for x in m.groups()[1:6])
    return latches == 0 and ands == 0 and outs == 0 and bad > 0 and text[1:1 + bad] == [b"0"] * bad


def run_task(name, spec, base, bug=None):
    d = os.path.join(base, name + ("__" + bug if bug else ""))
    engine = ENGINE or spec.get("engine", "pdr")
    ys = build(name, spec, d, bug, engine)
    t0 = time.time()
    r = sh(["yosys", "-q", "-l", os.path.join(d, "model.log"), "-s", ys])
    tb = time.time() - t0
    aig = os.path.join(d, "design.aig" if engine == "pdr" else "design.smt2")
    if r.returncode or not os.path.exists(aig):
        tail = r.stdout.strip().splitlines()[-3:]
        return "ERROR", tb, 0.0, "model build failed: " + " | ".join(tail)
    # a wire with two drivers, or a name inside an instance declared with the
    # wrong width, would prove something else than what the file says
    log = open(os.path.join(d, "model.log")).read()
    bad = re.search(r"Warning: (Drivers conflicting|multiple conflicting drivers|Widening signal)[^\n]*", log)
    if bad:
        return "ERROR", tb, 0.0, "model refused: " + bad.group(0)
    if engine == "kind":
        v, te, detail = kind_proof(d)
        return v, tb, te, detail
    stat = open(os.path.join(d, "stat.txt")).read()
    m = re.search(r"\$_AND_\s+(\d+)|(\d+)\s+\$_AND_", stat)
    ands = (m.group(1) or m.group(2)) if m else "?"
    ff = re.search(r"\$_?[dD][fF][fF]\w*\s+(\d+)|(\d+)\s+\$_?[fF][fF]_?", stat)
    t0 = time.time()
    if bug:
        # a planted bug: look for the counterexample first, by bounded model
        # checking (PDR finds it too, but its run time varies from 1 s to minutes)
        r = sh(["yosys-abc", "-c", "read_aiger %s; fold; strash; print_stats; bmc3 -F 300 -T %d" % (aig, spec.get("bmc", 120))])
        open(os.path.join(d, "bmc.log"), "w").write(r.stdout)
        m = re.search(r"Output (\d+) of miter .* was asserted in frame (\d+)", r.stdout)
        if m:
            lat = re.search(r"lat\s*=\s*(\d+)", r.stdout)
            return "FAIL", tb, time.time() - t0, "%s latches, %s ANDs; BMC: counterexample in frame %s" % (
                lat.group(1) if lat else "?", ands, m.group(2))
    if spec.get("sweep"):
        red = os.path.join(d, "reduced.aig")
        r = sh(["yosys-abc", "-c", "read_aiger %s; strash; print_stats; scorr; write_aiger %s" % (aig, red)])
        open(os.path.join(d, "scorr.log"), "w").write(r.stdout)
        if constant_false(red):
            lat = re.search(r"lat\s*=\s*(\d+)", r.stdout)
            return "PASS", tb, time.time() - t0, "%s latches, %s ANDs; scorr: every assertion reduces to true; proved for every depth" % (
                lat.group(1) if lat else "?", ands)
    if spec.get("ind"):
        # k-induction on the conjunction of the assertions: no violation in the
        # first cycles (base case), then abc's inductive step over `ind` frames
        n = spec["ind"]
        pre_ = "read_aiger %s; fold; strash; print_stats; orpos; strash; " % aig
        r1 = sh(["yosys-abc", "-c", pre_ + "bmc3 -F %d" % (n + 2)])
        r2 = sh(["yosys-abc", "-c", pre_ + "ind -F %d -C 10000000" % n])
        open(os.path.join(d, "ind.log"), "w").write(r1.stdout + "\n==== induction step ====\n" + r2.stdout)
        m = re.search(r"No output asserted in (\d+) frames", r1.stdout)
        if m and int(m.group(1)) >= n and "Networks are equivalent" in r2.stdout:
            lat = re.search(r"lat\s*=\s*(\d+)", r2.stdout)
            return "PASS", tb, time.time() - t0, "%s latches, %s ANDs; k-induction, k = %d; proved for every depth" % (
                lat.group(1) if lat else "?", ands, n)
    r = sh(["yosys-abc", "-c", "read_aiger %s; fold; strash; print_stats; pdr -T %d" % (aig, TMO)])
    te = time.time() - t0
    open(os.path.join(d, "pdr.log"), "w").write(r.stdout)
    lat = re.search(r"lat\s*=\s*(\d+)", r.stdout)
    detail = "%s latches, %s ANDs" % (lat.group(1) if lat else "?", ands)
    if "Property proved" in r.stdout:
        return "PASS", tb, te, detail + "; PDR: proved for every depth"
    m = re.search(r"Output (\d+) of miter .* was asserted in frame (\d+)", r.stdout)
    if m:
        return "FAIL", tb, te, detail + "; PDR: counterexample in frame %s" % m.group(2)
    if BMC:
        t0 = time.time()
        r2 = sh(["yosys-abc", "-c", "read_aiger %s; fold; strash; bmc3 -F %d -T %d" % (aig, BMC, TMO)])
        te += time.time() - t0
        open(os.path.join(d, "bmc.log"), "w").write(r2.stdout)
        m = re.search(r"was asserted in frame (\d+)", r2.stdout)
        if m:
            return "FAIL", tb, te, detail + "; BMC: counterexample in frame %s" % m.group(1)
        m = re.search(r"No output asserted in (\d+) frames", r2.stdout)
        if m:
            return "UNKNOWN", tb, te, detail + "; PDR undecided in %d s; BOUNDED: no violation in %s frames" % (TMO, m.group(1))
    return "UNKNOWN", tb, te, detail + "; PDR undecided in %d s" % TMO


def line(name, res):
    v, tb, te, detail = res
    print("TIMING %-22s %-7s %5.1f + %6.1f s  %s" % (name, v, tb, te, detail), flush=True)


def main(argv):
    T = tasks()
    if "--list" in argv:
        print("tasks:", " ".join(T))
        for b, v in BUGS.items():
            print("bug %-15s %-8s must break %-18s %s" % (b, v[0], ",".join(v[3]), v[4]))
        return 0
    base = os.environ.get("BUILD") or tempfile.mkdtemp(prefix="keyer_timing_")
    os.makedirs(base, exist_ok=True)
    print("RTL at %s (%s); work directory %s" % (
        REF, sh(["git", "-C", ROOT, "rev-parse", "--short", REF + "^{commit}"]).stdout.strip(), base), flush=True)
    if "--bug" in argv or "--bugs" in argv:
        names = list(BUGS) if "--bugs" in argv else argv[argv.index("--bug") + 1:]
        todo = [("%s+%s" % (tt, b), tt, b) for b in names for t in BUGS[b][3]
                for tt in (t, "s0" + t)                       # both tile kinds
                if len(BUGS[b]) < 6 or BUGS[b][5] == T[tt]["pre"]]
        ok = run_all(todo, T, base, "FAIL")
        print("planted bugs: %d, %d runs: %s" % (
            len(names), len(todo), "every one is caught" if ok else "NOT every one is caught"))
        return 0 if ok else 1
    names = [a for a in argv if not a.startswith("-")] or list(T)
    ok = run_all([(n, n, None) for n in names], T, base, "PASS")
    print("tasks: %d: %s" % (len(names), "every one passes" if ok else "NOT every one passes"))
    return 0 if ok else 1


def run_all(todo, T, base, want):
    """Run (label, task, bug) entries, JOBS at a time, and print them in order. True if every verdict is `want`."""
    ok = bool(todo)
    with ThreadPoolExecutor(max_workers=max(1, JOBS)) as ex:
        for (label, _, _), res in zip(todo, ex.map(lambda x: run_task(x[1], T[x[1]], base, bug=x[2]), todo)):
            line(label, res)
            ok = ok and res[0] == want
    return ok


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
