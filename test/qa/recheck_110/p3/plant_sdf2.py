"""Second set of SDF faults for test/sdf_delays.py, after BUGS 199's fix (QA, Q-010).

    python3 plant_sdf2.py ORIGINAL.sdf OUTDIR [ID ...]
SPDX-License-Identifier: Apache-2.0
"""
import os
import re
import sys

from plant_sdf import IC, TR, scale


def _first(t, pat, f):
    m = re.search(pat, t, re.S)
    assert m, pat
    return t[:m.start()] + f(m.group(0)) + t[m.end():]


FLOP = r'\(CELL\s*\(CELLTYPE "sg13cmos5l_s?dfrbpq_\d"\).*?(?=\(CELL\s*\(CELLTYPE)'


def o1(t):
    "one flop's clock-to-Q delay written as 0.000"
    return _first(t, FLOP, lambda s: scale(s, 0))


def o2(t):
    "every wire delay written as 0.000 (entries all there, as from a file made before routing)"
    return IC.sub(lambda m: scale(m.group(0), 0), t)


def o3(t):
    "every triple's max field empty, (a::)"
    return TR.sub(lambda m: "(%s::)" % m.group(1), t)


def o4(t):
    "every wire entry followed by a second one for the same pin with a third of the delay"
    return IC.sub(lambda m: m.group(0) + scale(m.group(0), 1 / 3), t)


def o5(t):
    "ABSOLUTE turned into INCREMENT: the numbers are to be added to other delays"
    return t.replace("(ABSOLUTE", "(INCREMENT")


def o6(t):
    "the right header over another corner's delays (0.37 of slow)"
    return scale(t, 0.37)


def o7(t):
    "one cell's delays negative"
    return _first(t, FLOP, lambda s: scale(s, -1))


def o8(t):
    "every arc's input pin renamed to one the cell does not have"
    return re.sub(r"\(IOPATH (\(\w+ )?(\w+)", lambda m: "(IOPATH %sNOPIN" % (m.group(1) or ""), t)


def o9(t):
    "the file cut off after 60 % (a broken download)"
    return t[:len(t) * 6 // 10]


CASES = {f.__name__: f for f in (o1, o2, o3, o4, o5, o6, o7, o8, o9)}

if __name__ == "__main__":
    text = open(sys.argv[1]).read()
    for c in sys.argv[3:] or CASES:
        new = CASES[c](text)
        assert new != text, c
        open(os.path.join(sys.argv[2], c + ".sdf"), "w").write(new)
        print(c, CASES[c].__doc__)
