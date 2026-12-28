"""Case file of `t55xx` (docs/LEARN.md 6), written from tools/judges/test_judge_t55xx.py.

One message is one command as the host asks for it, in the RTL case's shape:
two inbox bytes, the bit count (6, fixed) and one byte with the six bits in
its high end. As in the judge's own generator for this command, the bits are
1, page, 0 and a 3-bit address; the two unused low bits are ignored by the
firmware and kept 0. N = 1: the RTL case sends one command.
"""
import os
import tempfile

import test_judge_t55xx as J

NBITS = len(J.RTL_BITS)
MESSAGE = [[NBITS], [0x80 | page << 6 | addr << 2 for page in (0, 1) for addr in range(8)]]
N = 1


def _bits(m):
    return format(m[1], "08b")[:m[0]]


def cycles(messages, clk_hz):
    return J.budget([_bits(m) for m in messages], clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the command replaced (test_t55xx_rtl_case adds
    no other check)."""
    sent = [_bits(m) for m in messages]
    assert [b for s in sent for b in J.pack(s)] == [b for m in messages for b in m]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.DATA}))
    assert not problems, problems[:5]
    assert got == [J.expect(s) for s in sent], "sent %s, sigrok read %s" % ([J.expect(s) for s in sent], got)
