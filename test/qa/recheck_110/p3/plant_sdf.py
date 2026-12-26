"""New SDF faults for test/sdf_delays.py (QA, Q-010 item 3: P3 re-check).

    python3 plant_sdf.py ORIGINAL.sdf OUTDIR [ID ...]

Each is an SDF the netlist does not really get its delays from. None is
red team 15's (S1, S2: CELL entries renamed; S3: delays x 1.2).
SPDX-License-Identifier: Apache-2.0
"""
import os
import re
import sys

IC = re.compile(r"^ *\(INTERCONNECT .*\n", re.M)
TR = re.compile(r"\(([-\d.]+):([-\d.]*):([-\d.]+)\)")


def scale(t, k):
    return TR.sub(lambda m: "(" + ":".join("%.4f" % (float(v) * k) if v else v for v in m.groups()) + ")", t)


def n1(t):
    "every INTERCONNECT entry gone: no wire has a delay"
    return IC.sub("", t)


def n2(t):
    "every second INTERCONNECT entry gone"
    k = [0]

    def f(m):
        k[0] += 1
        return m.group(0) if k[0] & 1 else ""
    return IC.sub(f, t)


def n3(t):
    "the file written in ps with (TIMESCALE 1ps) turned to 1ns values / 1000: the header is not read"
    return scale(t, 0.001).replace("(TIMESCALE 1ns)", "(TIMESCALE 1us)")


def n4(t):
    "INTERCONNECT values as one number, (0.214), which SDF allows: every wire delay is dropped unread"
    return IC.sub(lambda m: TR.sub(lambda q: "(%s)" % q.group(3), m.group(0)), t)


def n5(t):
    "IOPATH entries lose their second (fall) delay: SDF then means fall = rise"
    return re.sub(r"(\(IOPATH (?:\(\w+ \S+\)|\S+) \S+ \([^()]*\)) \([^()]*\)\)", r"\1)", t)


def n6(t):
    "the slowest input's arc of every multi-input cell gone"
    def cell(m):
        s = m.group(0)
        ps = list(re.finditer(r"^ *\(IOPATH (\(\w+ \S+\)|\S+) (\S+) .*\n", s, re.M))
        if len(ps) < 2:
            return s
        w = max(ps, key=lambda p: max([float(v) for v in re.findall(r":([\d.]+)\)", p.group(0))] or [0]))
        rest = [p for p in ps if p is not w and re.findall(r":([\d.]+)\)", p.group(0))]
        return s[:w.start()] + s[w.end():] if rest else s
    return re.sub(r"\(CELL\s*\(CELLTYPE.*?(?=\(CELL\s*\(CELLTYPE|\Z)", cell, t, flags=re.S)


def n7(t):
    "a file of another corner: the header says 1.32 V, -40 C and the delays are 0.37 of the slow corner's"
    return scale(t, 0.37).replace("1.080::1.080", "1.320::1.320").replace("125.000::125.000", "-40.000::-40.000")


def n8(t):
    "every cell's delays under another cell's name (the instances shifted by one within a cell type)"
    r = re.compile(r'(\(CELL\s*\(CELLTYPE "(\w+)"\)\s*\(INSTANCE )([^)\s]+)\)')
    names = {}
    for m in r.finditer(t):
        names.setdefault(m.group(2), []).append(m.group(3))
    nxt = {a: b for v in names.values() for a, b in zip(v, v[1:] + v[:1])}
    return r.sub(lambda m: m.group(1) + nxt[m.group(3)] + ")", t)


CASES = {f.__name__: f for f in (n1, n2, n3, n4, n5, n6, n7, n8)}

if __name__ == "__main__":
    text = open(sys.argv[1]).read()
    for c in sys.argv[3:] or CASES:
        new = CASES[c](text)
        assert new != text, c
        open(os.path.join(sys.argv[2], c + ".sdf"), "w").write(new)
        print(c, CASES[c].__doc__)
