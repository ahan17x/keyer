#!/usr/bin/env python3
"""Refuse a netlist that is not just cells joined by wires (run.sh, step 1).

    python3 -I formal/lec/netlist_form.py NETLIST STDCELL_V MACRO_V...

The proof compares logic, as Yosys reads it. Yosys also reads things that
are no layout: a `wand` net turns two shorted outputs into an AND gate
before any check sees two drivers, a floating pin (1'bz, a tri-state cell)
is read as 0, a bus one net short is padded with 0, an `always` block is
read as logic no cell makes (QA red team 19, docs/QA.md P2b). Rather than
name such forms one by one, this script accepts one form only, the one
LibreLane writes (gds run 51012864700 uses nothing else):

  module TOP (the Tiny Tapeout ports);
  input / output NAME;  input / output [7:0] NAME;     each port as TOP_PORTS says
  wire NAME;                                           one bit, declared once
  CELL NAME (.PIN(NET), .PIN({NET, NET, ...}), ...);
  endmodule

CELL is a cell of STDCELL_V that cannot float its output, or a macro of
the MACRO_V files. Every PIN is a pin of that cell, given once, with as
many nets as the pin has bits; every input pin is connected. Every NET is
a declared wire or a port bit. No comment, attribute, directive, constant,
assign, other net type, range or statement. Who drives each net is checked
after this (Yosys's `check`, lec.py).

Exit 0 and a count if the netlist has this form; 1 with "REJECTED
(netlist form): line N: ..." for each finding otherwise; 2 on a setup error.
A netlist refused here is not necessarily wrong (a constant or an assign
can be right): it needs a look, and this file a reasoned change.
"""
import re
import sys

TOP = "tt_um_ahan17x_keyer"
TOP_PORTS = {"clk": ("input", 1), "ena": ("input", 1), "rst_n": ("input", 1),
             "ui_in": ("input", 8), "uio_in": ("input", 8), "uio_oe": ("output", 8),
             "uio_out": ("output", 8), "uo_out": ("output", 8)}
MAX_SHOWN = 20

# an escaped name ends at white space; everything else is a plain token.
# Any character outside these (a quote, a backquote, *, @, #, =) is refused.
TOKEN = re.compile(r"\\\S+(?=\s)|[A-Za-z_][\w$]*|\d+|[()\[\]{}.,:;]")
# text of a cell model that can leave an output undriven or resolved
FLOATS = re.compile(r"\b(bufif[01]|notif[01]|[rn]?[np]mos|r?cmos|r?tran\w*|pull\w*|tri\w*|wand|wor|"
                    r"supply[01]|inout)\b|'[sS]?[bodhBODH][\w?]*[zZ?]")


class Refused(Exception):
    pass


def lib_cells(texts):
    """{module: ({pin: (direction, width)}, can float)} of the model files."""
    out = {}
    for text in texts:
        text = re.sub(r"`ifdef\s+USE_POWER_PINS.*?`endif", " ", text, flags=re.S)
        text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
        for m in re.finditer(r"^\s*module\s+(\w+)\b(.*?)^\s*endmodule\b", text, re.M | re.S):
            pins = {}
            # `input A, B;`, `input [8:0] A;` and the same inside a port list
            for d in re.finditer(r"\b(input|output)\s+(?:wire\s+|reg\s+)?(?:\[\s*(\d+)\s*:\s*(\d+)\s*\]\s*)?"
                                 r"((?:\w+\s*,\s*(?!input\b|output\b|inout\b))*\w+)", m.group(2)):
                w = abs(int(d.group(2)) - int(d.group(3))) + 1 if d.group(2) else 1
                for n in re.split(r"\s*,\s*", d.group(4)):
                    pins[n] = (d.group(1), w)
            out[m.group(1)] = (pins, bool(FLOATS.search(m.group(2))))
    return out


class Reader:
    def __init__(self, text):
        self.toks = []
        i, n, line = 0, len(text), 1
        while i < n:
            c = text[i]
            if c in " \t\r\n":
                line += c == "\n"
                i += 1
                continue
            m = TOKEN.match(text, i)
            if not m:
                near = text[i:i + 200].split("\n")[0]
                raise Refused(f"line {line}: '{near.strip()[:60]}' is no part of a netlist of cells "
                              "and wires")
            self.toks.append((m.group(0), line))
            i = m.end()
        self.i = 0

    def peek(self):
        return self.toks[self.i][0] if self.i < len(self.toks) else ""

    def line(self):
        return self.toks[min(self.i, len(self.toks) - 1)][1] if self.toks else 0

    def next(self):
        t = self.peek()
        self.i += 1
        return t

    def want(self, t):
        ln, got = self.line(), self.next()
        if got != t:
            raise Refused(f"line {ln}: '{got}' where '{t}' belongs")

    def name(self):
        ln, t = self.line(), self.next()
        if not re.match(r"[A-Za-z_\\]", t):
            raise Refused(f"line {ln}: '{t}' where a name belongs")
        # \abc and abc are one name (IEEE 1364-2005 3.7.1), \a[0] and a[0] are not
        return t[1:] if re.fullmatch(r"\\[A-Za-z_][\w$]*", t) else t


KEYWORDS = {"module", "macromodule", "primitive", "input", "output", "inout", "wire", "assign", "always",
            "initial", "reg", "wand", "wor", "tri", "tri0", "tri1", "triand", "trior", "trireg", "supply0",
            "supply1", "defparam", "parameter", "localparam", "function", "task", "generate", "specify"}


def check(text, lib):
    """(findings, instances): findings as (line, text)."""
    found = []
    r = Reader(text)
    r.want("module")
    if r.name() != TOP:
        raise Refused(f"line 1: the module is not {TOP}")
    r.want("(")
    order = [r.name()]
    while r.peek() == ",":
        r.next()
        order.append(r.name())
    r.want(")")
    r.want(";")
    if sorted(order) != sorted(TOP_PORTS):
        raise Refused(f"line 1: ports {order}, not {sorted(TOP_PORTS)}")
    nets, wires, n_inst, names, uses = set(), set(), 0, set(), []
    seen_ports = set()
    while r.peek() != "endmodule":
        ln = r.line()
        if r.i >= len(r.toks):
            raise Refused("no endmodule")
        word = r.peek()
        if word in ("input", "output"):
            r.next()
            width = 1
            if r.peek() == "[":
                r.next()
                hi = r.next()
                r.want(":")
                lo = r.next()
                r.want("]")
                if (hi, lo) != ("7", "0"):
                    found.append((ln, f"port range [{hi}:{lo}], not [7:0]"))
                width = 8
            n = r.name()
            r.want(";")
            if TOP_PORTS.get(n) != (word, width) or n in seen_ports:
                found.append((ln, f"{word} {n} of {width} bits is not the top's port, or is there twice"))
            seen_ports.add(n)
            nets |= {n} if width == 1 else {f"{n}[{i}]" for i in range(8)}
        elif word == "wire":
            r.next()
            if r.peek() == "[":
                raise Refused(f"line {ln}: a wire with a range (every wire is one bit)")
            n = r.name()
            r.want(";")
            if n in wires or n in TOP_PORTS:
                found.append((ln, f"wire {n} is declared twice or is a port"))
            wires.add(n)
        elif word in KEYWORDS:
            raise Refused(f"line {ln}: '{word}' is no wire, port or cell")
        else:
            n_inst += 1
            cell, inst = r.name(), r.name()
            if inst in names or inst in wires:
                found.append((ln, f"name {inst} is used twice"))
            names.add(inst)
            pins, floats = lib.get(cell, ({}, False))
            if cell not in lib:
                found.append((ln, f"{cell} {inst}: not a cell of the PDK file or an SRAM macro"))
            elif floats:
                found.append((ln, f"{cell} {inst}: its output can float (a tri-state cell)"))
            r.want("(")
            given = set()
            while r.peek() != ")":
                if given:
                    r.want(",")
                pl = r.line()
                r.want(".")
                pin = r.name()
                r.want("(")
                conn = []
                if r.peek() == "{":
                    r.next()
                    conn.append(bit(r))
                    while r.peek() == ",":
                        r.next()
                        conn.append(bit(r))
                    r.want("}")
                elif r.peek() != ")":
                    conn.append(bit(r))
                r.want(")")
                if pin in given:
                    found.append((pl, f"{inst}: pin {pin} is given twice"))
                given.add(pin)
                if cell in lib:
                    if pin not in pins:
                        found.append((pl, f"{inst}: {cell} has no pin {pin}"))
                    elif len(conn) != pins[pin][1]:
                        found.append((pl, f"{inst}: {len(conn)} nets on pin {pin}, which has "
                                          f"{pins[pin][1]} bits"))
                uses += [(pl, inst, pin, b) for b in conn]
            r.want(")")
            r.want(";")
            for p, (d, _) in sorted(pins.items()):
                if d == "input" and p not in given:
                    found.append((ln, f"{inst}: input pin {p} of {cell} is not connected"))
    r.want("endmodule")
    if r.i != len(r.toks):
        raise Refused(f"line {r.line()}: text after endmodule")
    nets |= wires
    if seen_ports != set(TOP_PORTS):
        found.append((1, f"ports not declared: {sorted(set(TOP_PORTS) - seen_ports)}"))
    for pl, inst, pin, b in uses:
        if b not in nets:
            found.append((pl, f"{inst}: pin {pin} on {b}, which is no declared wire or port bit"))
    return sorted(set(found)), n_inst


def bit(r):
    """One net: a name, or a port with one index, as `nets` spells it."""
    n = r.name()
    if r.peek() == "[" and not n.startswith("\\"):
        r.next()
        ln, i = r.line(), r.next()
        r.want("]")
        if not i.isdigit():
            raise Refused(f"line {ln}: '{i}' where a bit number belongs")
        return f"{n}[{int(i)}]"
    return n


def main(argv):
    if len(argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    lib = lib_cells([open(p, encoding="utf-8").read() for p in argv[2:]])
    if not any(c.startswith("sg13cmos5l_") for c in lib) or not any(c.startswith("RM_") for c in lib):
        print("netlist_form.py: no cells or no macros in the model files", file=sys.stderr)
        return 2
    try:
        found, n = check(open(argv[1], encoding="utf-8", errors="replace").read(), lib)
    except Refused as e:
        print(f"REJECTED (netlist form): {e}")
        return 1
    for ln, what in found[:MAX_SHOWN]:
        print(f"REJECTED (netlist form): line {ln}: {what}")
    if found:
        print(f"netlist form: {len(found)} findings")
        return 1
    print(f"netlist form: {n} cells, one-bit wires and the ports; nothing else")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
