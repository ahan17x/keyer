"""Case file of `x2444m` (docs/LEARN.md 6), written from tools/judges/test_judge_x2444m.py.

The RTL case sends four instructions of different shapes (RCL, WREN, WRITE
with its word, STO), so one message is that whole inbox, six bytes, and
N = 1. The RCL, WREN and STO bytes keep the RTL case's values (their opcode
is a command; their four don't-care address bits are on the wire but the
decoder's annotation does not show them, so the judge cannot see them). In
the WRITE the four address bits and the two bytes of the word take any value.
"""
import math
import os
import tempfile

import test_judge_x2444m as J

_RTL = J.rtl_case(J.pj.CLOCKS[0])["inbox"]        # RCL, WREN, WRITE hi lo, STO
assert len(_RTL) == 6 and J.is_write(_RTL[2])

MESSAGE = [[_RTL[0]], [_RTL[1]], [0x80 | (a << 3) | J.WRITE for a in range(16)],
           range(256), range(256), [_RTL[5]]]
N = 1                      # the RTL case sends one such sequence


def msgs_of(messages):
    out = []
    for m in messages:
        out += [(m[0], None), (m[1], None), (m[2], (m[3] << 8) | m[4]), (m[5], None)]
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these instructions."""
    return int(math.ceil(J.run_ns(msgs_of(messages)) * clk_hz / 1e9))


def judge(rig, messages):
    """rtl_case()'s check with the instructions replaced (test_x2444m_rtl_case
    adds no other check)."""
    want, _ = J.expected(msgs_of(messages), [0] * 16)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == want, J.show(got, want)
