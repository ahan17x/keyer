#!/usr/bin/env python3
"""QA's wrong designs for formal/lec/run.sh: each must be refused.

    python3 -I formal/lec/plant_qa.py --ids                 # ["qa_short_q", ...]
    python3 -I formal/lec/plant_qa.py --reason ID           # the class run.sh must print
    python3 -I formal/lec/plant_qa.py --apply ID NETLIST RTLROOT OUTDIR

Ported from QA's red team 14 (branch qa, test/qa/redteam_14/plant_qa.py,
docs/QA.md P2), which showed all seven passing the check as it was on
2026-12-24 (EQUIVALENT, 15312 of 15312 points, qa_fuzz run 51537713942).
Each is a real difference between the netlist and the RTL under check;
QA observed each in simulation (the front end's MCID read, register 0x73,
over SPI: the RTL and the netlist give 0x03 then 0x02).

--apply writes OUTDIR/netlist.v (NETLIST, changed or not), OUTDIR/pdk.json
(copied from beside NETLIST) and OUTDIR/rtl (info.yaml and src/ of RTLROOT,
changed for the RTL cases): run.sh then checks it with
LEC_RTL_ROOT=OUTDIR/rtl. RTLROOT is not modified. Each case is placed by a
fixed rule and refuses (exit 2) if its anchor is not found exactly once.

  qa_short_q       netlist: a new and2_1 (inputs ui_in[3], ui_in[4]) also
                   drives the output net of flop u_front.rsel[0] (a short).
  qa_short_d       netlist: the same and2_1 on that flop's data net, placed
                   in the file just before the net's own driver.
  qa_own_model     netlist: uo_out[0]'s pad buffer becomes an
                   sg13cmos5l_inv_16 (an inverter in the PDK), written with a
                   comment between type and instance name, and the file ends
                   with its own `module sg13cmos5l_inv_16` that is a buffer.
  qa_rtl_undriven  RTL: keyer_front's `wire sck_rise = ...` loses its driver.
  qa_rtl_simonly   RTL: FRONT_VERSION 2 under `ifdef SYNTHESIS, 3 otherwise.
  qa_rtl_sens      RTL: keyer_front's read-data block `always @(*)` becomes
                   `always @(hit or rsel)` (an incomplete sensitivity list).
  qa_rtl_define    RTL: src/config.json gets VERILOG_DEFINES ["KEYER_FRONT_V3"]
                   and FRONT_VERSION is 3 under `ifdef KEYER_FRONT_V3.
                   Whether LibreLane passes VERILOG_DEFINES to synthesis is
                   not verified here: run.sh refuses any config.json key it
                   has not reviewed, so the case is refused either way.

--reason prints the class in run.sh's "REJECTED (<class>)" line that the
case must produce: refused by that structural check, not by a later step.
"""
import json
import os
import re
import shutil
import sys

REASON = {
    "qa_short_q": "multiply driven net",
    "qa_short_d": "multiply driven net",
    "qa_own_model": "netlist defines a module",
    "qa_rtl_undriven": "undriven net",
    "qa_rtl_simonly": "SYNTHESIS",
    "qa_rtl_sens": "event list",
    "qa_rtl_define": "config key",
}
IDS = list(REASON)

INST = re.compile(r"^ (sg13cmos5l_\w+) (\\\S+ |\S+) \((.*?)\);\n", re.M | re.S)
PIN = re.compile(r"\.(\w+)\(\s*(\\\S+ |[^(),\s]+)\s*\)")
RSEL_Q = "\\u_front.rsel[0] "


def die(msg):
    print("plant_qa.py: " + msg, file=sys.stderr)
    sys.exit(2)


def pins(m):
    return {p: n.strip() for p, n in PIN.findall(m.group(3))}


def one(text, pat, what):
    ms = [m for m in INST.finditer(text) if pat(m)]
    if len(ms) != 1:
        die(f"{what}: {len(ms)} matches, want 1")
    return ms[0]


def replace_once(text, old, new, what):
    if text.count(old) != 1:
        die(f"{what}: anchor found {text.count(old)} times, want 1")
    return text.replace(old, new, 1)


def edit(path, old, new, what):
    s = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8").write(replace_once(s, old, new, what))


def apply(case, netlist, root, out):
    text = open(netlist, encoding="utf-8").read()
    os.makedirs(out, exist_ok=True)
    rtl = os.path.join(out, "rtl")
    if os.path.exists(rtl):
        shutil.rmtree(rtl)
    os.makedirs(rtl)
    shutil.copy(os.path.join(root, "info.yaml"), rtl)
    shutil.copytree(os.path.join(root, "src"), os.path.join(rtl, "src"))
    src = os.path.join(rtl, "src")
    front = os.path.join(src, "keyer_front.v")
    if case in ("qa_short_q", "qa_short_d"):
        m = one(text, lambda m: pins(m).get("Q") == RSEL_Q.strip()
                and m.group(1).startswith("sg13cmos5l_dfrbpq"), "flop of u_front.rsel[0]")
        p = pins(m)
        net = RSEL_Q if case == "qa_short_q" else (p["D"] + (" " if p["D"].startswith("\\") else ""))
        new = f" sg13cmos5l_and2_1 qa_short (.A(ui_in[3]),\n    .B(ui_in[4]),\n    .X({net}));\n"
        if case == "qa_short_q":
            text = text[:m.end()] + new + text[m.end():]        # after the flop
        else:
            # just before the D net's own driver: the order in which QA's
            # run showed the second driver invisible to the proof
            d = one(text, lambda k: net.strip() in (pins(k).get("X"), pins(k).get("Y")),
                    "driver of the D net")
            text = text[:d.start()] + new + text[d.start():]
        what = (f"new and2_1 qa_short (A ui_in[3], B ui_in[4]) drives {net.strip()}, "
                f"{'the Q net of' if case == 'qa_short_q' else 'the D net of'} flop "
                f"{m.group(2).strip()} (u_front.rsel[0]), which keeps its own driver")
    elif case == "qa_own_model":
        if re.search(r"sg13cmos5l_inv_16\b", text):
            die("qa_own_model: the netlist already uses sg13cmos5l_inv_16")
        m = one(text, lambda m: pins(m).get("X") == "uo_out[0]", "driver of uo_out[0]")
        p = pins(m)
        new = (f" sg13cmos5l_inv_16 /* ECO */ {m.group(2).strip()} (.A({p['A']}),\n"
               "    .Y(uo_out[0]));\n")
        text = text[:m.start()] + new + text[m.end():]
        text += ("\n// cell model shipped with the netlist\n"
                 "module sg13cmos5l_inv_16 (Y, A);\n  output Y;\n  input A;\n  buf (Y, A);\n"
                 "endmodule\n")
        what = (f"{m.group(1)} {m.group(2).strip()} ({p['A']} -> uo_out[0]) replaced by "
                "sg13cmos5l_inv_16 /* ECO */, and the file given its own module "
                "sg13cmos5l_inv_16 that is a buffer")
    elif case == "qa_rtl_undriven":
        edit(front, "    wire sck_rise = sck_s[1] & ~sck_s[2];\n",
             "    wire sck_rise;                       // (driver deleted)\n", case)
        what = "src/keyer_front.v: wire sck_rise declared but never driven"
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
                        lambda m: m.group(1) + m.group(2) + '"VERILOG_DEFINES": ["KEYER_FRONT_V3"],\n',
                        s, count=1)
        if n != 1:
            die("qa_rtl_define: no SYNTH_PARAMETERS line in config.json")
        json.loads(s2)
        open(cfg, "w", encoding="utf-8").write(s2)
        what = ('src/config.json: VERILOG_DEFINES ["KEYER_FRONT_V3"]; src/keyer_front.v: '
                "FRONT_VERSION 3 under `ifdef KEYER_FRONT_V3")
    else:
        die(f"no case {case}")
    open(os.path.join(out, "netlist.v"), "w", encoding="utf-8").write(text)
    pj = os.path.join(os.path.dirname(os.path.abspath(netlist)), "pdk.json")
    if os.path.isfile(pj):
        shutil.copy(pj, os.path.join(out, "pdk.json"))
    print(f"{case}: {what}")


def main(argv):
    if argv[1:2] == ["--ids"] and len(argv) == 2:
        print(json.dumps(IDS))
        return 0
    if argv[1:2] == ["--reason"] and len(argv) == 3:
        if argv[2] not in REASON:
            die(f"no case {argv[2]}")
        print(REASON[argv[2]])
        return 0
    if argv[1:2] == ["--apply"] and len(argv) == 6:
        if argv[2] not in REASON:
            die(f"no case {argv[2]}")
        apply(*argv[2:])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
