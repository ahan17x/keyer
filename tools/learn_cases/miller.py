"""Case file of `miller` (docs/LEARN.md 6), written from tools/judges/test_judge_miller.py.

The RTL case sends two frames of different shapes, so one message is its
whole inbox, eight bytes: header 0 and one byte (a short frame; its 7 low
bits are sent, bit 7 is ignored and kept 0), header 5 and five bytes of any
value (a standard frame). The headers are lengths and stay fixed. N = 1.
"""
import os
import tempfile

import test_judge_miller as J

MESSAGE = [[0], range(128), [5]] + [range(256)] * 5
N = 1


def _frames(messages):
    out = []
    for m in messages:
        out += [(m[0], bytes(m[1:2])), (m[2], bytes(m[3:8]))]
    return out


def cycles(messages, clk_hz):
    return J.budget(_frames(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced (test_miller_rtl_case's
    other assertion is about the RTL case's length, not the run)."""
    frames = _frames(messages)
    assert J.inbox(frames) == [b for m in messages for b in m]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.DATA}))
    assert not problems, problems[:5]
    assert got == J.expected(frames), "sent %s, sigrok read %s" % (J.expected(frames), got)
