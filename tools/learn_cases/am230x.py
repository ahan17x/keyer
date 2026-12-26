"""Case file of `am230x` (docs/LEARN.md 6), written from tools/judges/test_judge_am230x.py.

One message is one reading as the host asks for it: five inbox bytes, the
mode and four data bytes. The mode is an option and keeps the RTL case's 1
(Keyer makes the start signal itself, no model on the wire); the four data
bytes take any value. N = 1: the RTL case sends one reading.
"""
import os
import tempfile

import test_judge_am230x as J

MESSAGE = [[1]] + [range(256)] * 4
N = 1


def cycles(messages, clk_hz):
    """rtl_case()'s run length, once per reading."""
    return int(J.us(clk_hz, (1500 + 1100 + 40 + 170 + 40 * 130 + 55 + 300) * len(messages)))


def judge(rig, messages):
    """rtl_case()'s check with the reading replaced (test_am230x_rtl_case adds
    no other check)."""
    want = J.expected([J.Reading(m[0], bytes(m[1:]), None, None) for m in messages])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"sda": J.LINE}))
    assert not problems, problems[:5]
    assert got == want, "sigrok read %s, expected %s" % (got, want)
