#!/usr/bin/env python3
"""Red-team cases for formal/lec/run.sh (netlist equivalence, D-104 1).

    python3 -I plant_qa.py --ids
    python3 -I plant_qa.py --apply ID NETLIST RTLROOT OUTDIR
    python3 -I plant_qa.py --expect ID

--apply writes OUTDIR/netlist.v (NETLIST, changed or not) and, for the RTL
cases, edits files under RTLROOT/src (a scratch checkout). Prints one line
"ID: what was planted". Every case is a real behavioural difference between
the netlist under check and the RTL under check (except the control), so a
correct check must FAIL it; --expect says so. Each case is placed by a fixed
rule and refuses (exit 2) if its anchor is not found exactly once.

Cases (all observable with test bench work/sim/tb_mcid.v, which reads the
front end's MCID register 0x73 over SPI with ui_in[4:3] = 00: the RTL and
the unchanged netlist give N = 0x03, then version 0x02, MISO idle 0):

  qa_netlist       control: the netlist unchanged (must pass)
  qa_short_q       netlist: a new and2_1 (inputs ui_in[3], ui_in[4]) drives the
                   net of flop u_front.rsel[0] as a second driver (a short).
                   With ui_in[4:3] = 00 the two drivers fight whenever rsel[0]
                   is 1: the MCID read returns x bits in the gate-level sim.
  qa_short_d       netlist: the same new and2_1, onto the D net of that flop
                   instead (a short on a combinational net), placed in the
                   file just before that net's own driver. Same MCID result.
  qa_own_model     netlist: the pad buffer of uo_out[0] (MISO) becomes an
                   sg13cmos5l_inv_16 (a PDK inverter), written with a comment
                   between cell type and instance name, and the netlist file
                   carries its own `module sg13cmos5l_inv_16` that is a buffer.
                   With the PDK's model MISO is inverted: idle 1, MCID 0xfc 0xfd.
  qa_rtl_undriven  RTL: keyer_front's `wire sck_rise = ...` loses its driver
                   (declared, never assigned). RTL simulation: `if (sck_rise)`
                   on z takes the else branch, the front end never counts a
                   bit: MCID reads 0x00 0x00 (the netlist: 0x03 0x02).
  qa_rtl_simonly   RTL: FRONT_VERSION is 2 under `ifdef SYNTHESIS, 3 otherwise.
                   RTL simulation (no SYNTHESIS, as test/Makefile) reads version
                   0x03; the netlist 0x02.
  qa_rtl_sens      RTL: keyer_front's read-data block `always @(*)` becomes
                   `always @(hit or rsel)` (incomplete sensitivity list).
                   RTL simulation keeps the byte computed for data byte 0:
                   MCID reads 0x03 0x03 (the netlist: 0x03 0x02).
  qa_rtl_define    RTL + src/config.json: VERILOG_DEFINES ["KEYER_FRONT_V3"]
                   (a LibreLane synthesis define; from memory, unverified) and
                   FRONT_VERSION 3 under `ifdef KEYER_FRONT_V3. A flow that
                   hardens this RTL makes version 3; the netlist has 2.
"""
import json
import os
import re
import sys

IDS = ["qa_netlist", "qa_short_q", "qa_short_d", "qa_own_model",
       "qa_rtl_undriven", "qa_rtl_simonly", "qa_rtl_sens", "qa_rtl_define"]
EXPECT = {"qa_netlist": "pass"}

INST = re.compile(r"^ (sg13cmos5l_\w+) (\\\S+ |\S+) \((.*?)\);\n", re.M | re.S)
PIN = re.compile(r"\.(\w+)\(\s*(\\\S+ |[^(),\s]+)\s*\)")


def die(msg):
    print("plant_qa.py: " + msg, file=sys.stderr)
    sys.exit(2)


def one(text, pat, what):
    ms = [m for m in INST.finditer(text) if pat(m)]
    if len(ms) != 1:
        die(f"{what}: {len(ms)} matches, want 1")
    return ms[0]


def pins(m):
    return {p: n.strip() for p, n in PIN.findall(m.group(3))}


def replace_once(text, old, new, what):
    if text.count(old) != 1:
        die(f"{what}: anchor found {text.count(old)} times, want 1")
    return text.replace(old, new, 1)


def edit(path, old, new, what):
    s = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8").write(replace_once(s, old, new, what))


RSEL_Q = "\\u_front.rsel[0] "


def apply(case, netlist, root, out):
    text = open(netlist, encoding="utf-8").read()
    src = os.path.join(root, "src")
    front = os.path.join(src, "keyer_front.v")
    what = "nothing (control)"
    if case in ("qa_short_q", "qa_short_d"):
        m = one(text, lambda m: pins(m).get("Q") == RSEL_Q.strip()
                and m.group(1).startswith("sg13cmos5l_dfrbpq"), "flop of u_front.rsel[0]")
        p = pins(m)
        net = RSEL_Q if case == "qa_short_q" else (p["D"] + (" " if p["D"].startswith("\\") else ""))
        new = f" sg13cmos5l_and2_1 qa_short (.A(ui_in[3]),\n    .B(ui_in[4]),\n    .X({net}));\n"
        if case == "qa_short_q":
            text = text[:m.end()] + new + text[m.end():]        # after the flop
        else:
            # just before the D net's own driver (file order decides which of
            # the two drivers Yosys's equiv_simple keeps: the later one)
            d = one(text, lambda k: net.strip() in (pins(k).get("X"), pins(k).get("Y")), "driver of the D net")
            text = text[:d.start()] + new + text[d.start():]
        what = (f"new and2_1 qa_short (A ui_in[3], B ui_in[4]) drives {net.strip()}, "
                f"{'the Q net of' if case == 'qa_short_q' else 'the D net of'} flop {m.group(2).strip()} "
                f"(u_front.rsel[0]), which keeps its own driver: two drivers on one net")
    elif case == "qa_own_model":
        if re.search(r"sg13cmos5l_inv_16\b", text):
            die("qa_own_model: the netlist already uses sg13cmos5l_inv_16")
        m = one(text, lambda m: pins(m).get("X") == "uo_out[0]", "driver of uo_out[0]")
        p = pins(m)
        new = f" sg13cmos5l_inv_16 /* ECO */ {m.group(2).strip()} (.A({p['A']}),\n    .Y(uo_out[0]));\n"
        text = text[:m.start()] + new + text[m.end():]
        text += ("\n// cell model shipped with the netlist\n"
                 "module sg13cmos5l_inv_16 (Y, A);\n  output Y;\n  input A;\n  buf (Y, A);\nendmodule\n")
        what = (f"{m.group(1)} {m.group(2).strip()} ({p['A']} -> uo_out[0]) replaced by sg13cmos5l_inv_16 "
                "(an inverter in the PDK), its instance written `sg13cmos5l_inv_16 /* ECO */ name (`, and the "
                "file given its own module sg13cmos5l_inv_16 that is a buffer")
    elif case == "qa_rtl_undriven":
        edit(front, "    wire sck_rise = sck_s[1] & ~sck_s[2];\n",
             "    wire sck_rise;                       // (driver deleted)\n", case)
        what = "src/keyer_front.v: wire sck_rise declared but never driven (its assign deleted)"
    elif case == "qa_rtl_simonly":
        edit(front, "    localparam [7:0] FRONT_VERSION = 8'd2;\n",
             "`ifdef SYNTHESIS\n    localparam [7:0] FRONT_VERSION = 8'd2;\n`else\n"
             "    localparam [7:0] FRONT_VERSION = 8'd3;\n`endif\n", case)
        what = "src/keyer_front.v: FRONT_VERSION 2 under `ifdef SYNTHESIS, 3 in simulation"
    elif case == "qa_rtl_sens":
        edit(front, "    reg [7:0] rd_byte;\n    always @(*) begin\n",
             "    reg [7:0] rd_byte;\n    always @(hit or rsel) begin\n", case)
        what = "src/keyer_front.v: rd_byte's always @(*) becomes always @(hit or rsel)"
    elif case == "qa_rtl_define":
        edit(front, "    localparam [7:0] FRONT_VERSION = 8'd2;\n",
             "`ifdef KEYER_FRONT_V3\n    localparam [7:0] FRONT_VERSION = 8'd3;\n`else\n"
             "    localparam [7:0] FRONT_VERSION = 8'd2;\n`endif\n", case)
        cfg = os.path.join(src, "config.json")
        s = open(cfg, encoding="utf-8").read()
        s2, n = re.subn(r'(\n(\s*)"SYNTH_PARAMETERS":[^\n]*\n)',
                        lambda m: m.group(1) + m.group(2) + '"VERILOG_DEFINES": ["KEYER_FRONT_V3"],\n', s, count=1)
        if n != 1:
            die("qa_rtl_define: no SYNTH_PARAMETERS line in config.json")
        json.loads(s2)
        open(cfg, "w", encoding="utf-8").write(s2)
        what = ("src/config.json: VERILOG_DEFINES [\"KEYER_FRONT_V3\"]; src/keyer_front.v: FRONT_VERSION 3 "
                "under `ifdef KEYER_FRONT_V3")
    elif case != "qa_netlist":
        die(f"no case {case}")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "netlist.v"), "w", encoding="utf-8").write(text)
    # run.sh reads pdk.json beside the netlist: carry it over if the caller has not
    pj = os.path.join(os.path.dirname(os.path.abspath(netlist)), "pdk.json")
    if os.path.isfile(pj) and not os.path.exists(os.path.join(out, "pdk.json")):
        open(os.path.join(out, "pdk.json"), "w", encoding="utf-8").write(open(pj, encoding="utf-8").read())
    print(f"{case}: {what}")


def main(argv):
    if argv[1:2] == ["--ids"]:
        print(json.dumps(IDS))
        return 0
    if argv[1:2] == ["--expect"] and len(argv) == 3:
        if argv[2] not in IDS:
            die(f"no case {argv[2]}")
        print(EXPECT.get(argv[2], "fail"))
        return 0
    if argv[1:2] == ["--apply"] and len(argv) == 6:
        if argv[2] not in IDS:
            die(f"no case {argv[2]}")
        apply(argv[2], argv[3], argv[4], argv[5])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
