"""Case file of `adf435x` (docs/LEARN.md 6), written from tools/judges/test_judge_adf435x.py.

One message is one register word as the host writes it: four inbox bytes,
most significant first. The RTL case sends three words, so N = 3. The
firmware sends a word as given; a message is any word the judge's own
make_word() can make: control bits 0 to 5 (R0 to R5), every reserved bit
as the register map fixes it, no reserved code, R counter not 0, INT at
least 23. (Random words that pass are mostly R0, R2 and R1, the registers
of the RTL case; R5 has two free bits and is practically never drawn.)
"""
import os
import tempfile

import test_judge_adf435x as J

# DB31 is reserved (0) in every register; DB2..DB0 select R0 to R5
MESSAGE = [range(128), range(256), range(256), [b for b in range(256) if (b & 7) in J.FIELDS]]
N = 3                      # the RTL case sends three register words

_FREE = {r: sum(((1 << w) - 1) << off for off, w, _, _ in J.FIELDS[r]) | 7 for r in J.FIELDS}


def _word(m):
    return int.from_bytes(bytes(m), "big")


def valid(m):
    """The conditions of the judge's make_word()."""
    w = _word(m)
    reg = w & 7
    if reg not in J.FIELDS or (w & ~_FREE[reg]) != J.FIXED.get(reg, 0) or (J.FIXED.get(reg, 0) & _FREE[reg]):
        return False
    if reg == 0 and J.field(w, 15, 16) < 23:
        return False
    if reg == 2 and J.field(w, 14, 10) == 0:
        return False
    return not any(r == reg and J.field(w, off, width) in bad for r, off, width, bad in J.RESERVED_CODES)


assert all(valid(list(w.to_bytes(4, "big"))) for w in J.RTL_WORDS)


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many words."""
    return J.run_cycles(int(clk_hz), len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the words replaced (test_adf435x_rtl_case
    adds no other check)."""
    want = J.expected([_word(m) for m in messages])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == want, J.diff(got, want)
