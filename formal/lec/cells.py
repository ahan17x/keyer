#!/usr/bin/env python3
"""Yosys-readable functional models of the sg13cmos5l standard cells a
netlist uses, made from the PDK's own simulation models.

    python3 -I formal/lec/cells.py STDCELL_V NETLIST_V [--suffix S] > cells.v

STDCELL_V is `ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/
sg13cmos5l_stdcell.v` of IHP-Open-PDK at the commit the netlist was built
with (its tt_submission's pdk.json; docs/FACTS.md I11). Yosys cannot read
that file as it stands: the sequential cells and the muxes are user-defined
primitives (sg13cmos5l_udp.v), and the setup/hold checks in the specify
blocks drive the `delayed_*` copies of the inputs the function reads. This
script keeps each used cell's function text unchanged and makes only these
edits, each of which it counts and prints at the end (on stderr):

  1. the `specify ... endspecify` block is deleted (timing only);
  2. `timescale` and `celldefine` lines are deleted;
  3. for every `delayed_X` wire, `assign delayed_X = X;` (what the
     timing check's delayed signal is when no delay is annotated);
  4. each UDP instance gets an instance name, and the UDPs used are
     replaced by the behavioural modules in UDP_MODELS below, written from
     the tables in sg13cmos5l_udp.v. Only the UDPs listed there are
     accepted: a used cell that instantiates any other UDP is an error.

The power-aware branches stay behind `ifdef USE_POWER_PINS`, which is not
defined. formal/lec/check_cells.py compares every model this script writes
against the PDK's original (with the UDP file) in Icarus, exhaustively for
the combinational cells and over a random sequence for the flops.

With --suffix every model and UDP model is renamed NAME + S (for that
comparison, where the PDK's own UDPs are loaded too).
Exits 1 if the netlist file defines any module other than the top (a
cell model of its own would replace the PDK's: QA red team 14,
`qa_own_model`), or holds a hot comment (translate_off, ...) or a compiler
directive other than `timescale and `default_nettype (either can hide
netlist text from Yosys); 2 if a cell the netlist uses has no model in
STDCELL_V.
Cell types are found with comments and attributes removed, so a comment
between type and instance name hides nothing; run.sh also checks with
Yosys that the netlist defines only the top, and with netlist_form.py that
it holds nothing but cells and wires.
"""
import hashlib
import re
import sys

# Behavioural equivalents of the UDPs in sg13cmos5l_udp.v that the used
# cells instantiate, two-valued. Port order is the UDP's.
#   ihp_mux2 (z, a, b, s): table rows "1 ? 0 : 1", "? 1 1 : 1" -> s ? b : a
#   ihp_mux4 (z, a, b, c, d, s0, s1): rows "a ? ? ? 0 0", "? b ? ? 1 0",
#       "? ? c ? 0 1", "? ? ? d 1 1" -> s1 ? (s0 ? d : c) : (s0 ? b : a)
#   ihp_dff_r (q, v, clk, d, r, xcr): row "? ? ? 1 ? : ? : 0" (r = 1 clears,
#       whatever the clock), rows "? (01) 0 ? ? : 0" and "? (01) 1 0 ? : 1"
#       (rising clock loads d while r = 0); v is the timing-check notifier
#       and xcr is tied 0 by every cell that uses it (rows with xcr = 1 or x
#       only resolve x states).
UDP_MODELS = {
    "ihp_mux2": """module ihp_mux2 (z, a, b, s);
    output z;
    input a, b, s;
    assign z = s ? b : a;
endmodule
""",
    "ihp_mux4": """module ihp_mux4 (z, a, b, c, d, s0, s1);
    output z;
    input a, b, c, d, s0, s1;
    assign z = s1 ? (s0 ? d : c) : (s0 ? b : a);
endmodule
""",
    "ihp_dff_r": """module ihp_dff_r (q, v, clk, d, r, xcr);
    output reg q;
    input v, clk, d, r, xcr;
    always @(posedge clk or posedge r)
        if (r) q <= 1'b0;
        else   q <= d;
endmodule
""",
}

ALL_UDPS = ("ihp_latch", "ihp_dff_err", "ihp_dff", "ihp_dff_r_err", "ihp_dff_r",
            "ihp_dff_s_err", "ihp_dff_s", "ihp_dff_sr_err", "ihp_dff_sr_0",
            "ihp_dff_sr_1", "ihp_latch_r", "ihp_latch_s", "ihp_latch_sr_0",
            "ihp_latch_sr_1", "ihp_mux2", "ihp_mux4", "ihp_mux8")


TOP = "tt_um_ahan17x_keyer"
# an escaped identifier (kept whole: it may hold // or /*), a comment or an
# attribute (both blanked)
_LEX = re.compile(r"(\\\S+)|/\*.*?\*/|//[^\n]*|\(\*.*?\*\)", re.S)


def strip_comments(text):
    """text with comments and attributes blanked, escaped names kept."""
    return _LEX.sub(lambda m: m.group(1) or re.sub(r"[^\n]", " ", m.group(0)), text)


def used_cells(netlist_text):
    """Every sg13cmos5l_ cell type instantiated (`TYPE NAME (`), comments and
    attributes between the words allowed."""
    code = strip_comments(netlist_text)
    return sorted(set(re.findall(r"(?<![\\\w$.])(sg13cmos5l_\w+)\s+(?:\\\S+\s|[A-Za-z_][\w$]*)\s*\(",
                                 code)))


HOT = re.compile(r"\b(synopsys|synthesis|pragma|translate_off|translate_on|full_case|"
                 r"parallel_case)\b")


def hidden_text(netlist_text):
    """What in the netlist Yosys could read differently from a simulator or
    from layout: a hot comment (`// synopsys translate_off`: Yosys skips the
    text up to translate_on) or a compiler directive (`ifdef SYNTHESIS: Yosys
    defines it). LibreLane's netlists have neither (gds run 51012864700: no
    comment, no backquote), so any is refused."""
    found = []
    for m in _LEX.finditer(netlist_text):
        if not m.group(1) and m.group(0).startswith("/") and HOT.search(m.group(0)):
            found.append("comment " + " ".join(m.group(0).split())[:60])
    code = _LEX.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), netlist_text)
    for m in re.finditer(r"`\s*(\w+)", code):
        if m.group(1) not in ("timescale", "default_nettype"):
            found.append("directive `" + m.group(1))
    return found


def defined_modules(netlist_text):
    """Names of the modules (and UDPs) the netlist file defines."""
    code = strip_comments(netlist_text)
    return re.findall(r"(?<![\\\w$.])(?:module|macromodule|primitive)\s+(\\\S+|[A-Za-z_][\w$]*)",
                      code)


def translate(name, body, suffix, counts):
    out = re.sub(r"\n[ \t]*specify\b.*?\bendspecify[^\n]*", "\n", body, flags=re.S)
    if out != body:
        counts["specify blocks deleted"] += 1
    lines = []
    udps = set()
    n_udp = 0
    for line in out.split("\n"):
        if re.match(r"\s*`(timescale|celldefine|endcelldefine)\b", line):
            continue
        m = re.match(r"(\s*)(ihp_\w+)\s*\(", line)
        if m:
            udp = m.group(2)
            if udp not in ALL_UDPS:
                raise SystemExit(f"cells.py: {name}: unknown primitive {udp}")
            if udp not in UDP_MODELS:
                raise SystemExit(f"cells.py: {name} uses UDP {udp}, which has no model "
                                 "in cells.py UDP_MODELS; write one from sg13cmos5l_udp.v")
            udps.add(udp)
            line = f"{m.group(1)}{udp}{suffix} lec_udp{n_udp} (" + line[m.end():]
            n_udp += 1
            counts["UDP instances named"] += 1
        lines.append(line)
    out = "\n".join(lines)
    delayed = sorted(set(re.findall(r"\bdelayed_(\w+)", out)))
    if delayed:
        assigns = "".join(f"\tassign delayed_{s} = {s};\n" for s in delayed)
        out = re.sub(r"\nendmodule\s*$", "\n" + assigns + "endmodule", out)
        counts["delayed_ assigns added"] += len(delayed)
    if suffix:
        out = re.sub(r"^module\s+" + name + r"\b", f"module {name}{suffix}", out)
    return out, udps


def main(argv):
    suffix = ""
    if "--suffix" in argv:
        i = argv.index("--suffix")
        suffix = argv[i + 1]
        args = argv[1:i] + argv[i + 2:]
    else:
        args = argv[1:]
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    lib_path, net_path = args
    lib = open(lib_path, encoding="utf-8").read()
    net = open(net_path, encoding="utf-8", errors="replace").read()
    mods = {m.group(1): m.group(0) for m in
            re.finditer(r"^module\s+(\w+)\b.*?^endmodule\b", lib, re.M | re.S)}
    hidden = hidden_text(net)
    if hidden:
        print("REJECTED (netlist text Yosys reads differently): " + "; ".join(hidden[:10]) +
              " (a hot comment or a compiler directive can hide netlist text from the check)",
              file=sys.stderr)
        return 1
    own = [m for m in defined_modules(net) if m != TOP]
    if own:
        print("REJECTED (netlist defines a module): the netlist file defines "
              + ", ".join(own) + "; it must hold only " + TOP + " (cell models come from the "
              "PDK through cells.py, never from the netlist)", file=sys.stderr)
        return 1
    cells = used_cells(net)
    missing = [c for c in cells if c not in mods]
    if missing:
        print("cells.py: no model for " + ", ".join(missing), file=sys.stderr)
        return 2
    counts = {"specify blocks deleted": 0, "UDP instances named": 0,
              "delayed_ assigns added": 0}
    udps = set()
    sha = hashlib.sha256(lib.encode("utf-8")).hexdigest()
    print("// Generated by formal/lec/cells.py from the IHP-Open-PDK simulation models")
    print(f"// sg13cmos5l_stdcell.v sha256 {sha}")
    print("// Copyright 2024 IHP PDK Authors, Apache License 2.0 (the source's header).")
    print("// Edits: specify blocks and timescale/celldefine deleted; delayed_X = X;")
    print("// UDP instances named and the UDPs replaced by behavioural modules.")
    print("`default_nettype wire")
    for c in cells:
        text, u = translate(c, mods[c], suffix, counts)
        udps |= u
        print(text)
        print()
    for u in sorted(udps):
        print(re.sub(r"^module\s+" + u + r"\b", f"module {u}{suffix}", UDP_MODELS[u]))
    print(f"cells.py: {len(cells)} cell types; " +
          "; ".join(f"{k}: {v}" for k, v in counts.items()) +
          f"; UDPs modelled: {', '.join(sorted(udps)) or 'none'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
