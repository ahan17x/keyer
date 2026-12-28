"""Case file of `sae_j1850_vpw` (docs/LEARN.md 6), written from tools/judges/test_judge_sae_j1850_vpw.py.

One message is one frame as the host asks for it: six inbox bytes, the
length byte (5, the RTL case's) and five message bytes, any value, except
that the fourth message byte is never 0x01, the restriction of the judge's
own messages() (the pinned decoder raises an exception on mode 1 frames).
The RTL case sends one frame, so N = 1.
"""
import os
import tempfile

import test_judge_sae_j1850_vpw as J

_D = range(256)
MESSAGE = [[5], _D, _D, _D, [v for v in range(256) if v != 0x01], _D]
N = 1                      # the RTL case sends one frame


def cycles(messages, clk_hz):
    """rtl_case()'s run length, the lead and the frame once per message."""
    us = sum(J.LEAD_MAX_US + J.frame_us(bytes(m[1:])) for m in messages) + J.TAIL_US
    return int(us * clk_hz / 1e6)


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_sae_j1850_vpw_rtl_case
    adds no other check)."""
    want = [J.frame(bytes(m[1:])) for m in messages]
    sent = [bytes(f).hex() for f in want]
    frames, probs = J.parse(rig.edges(J.PIN), rig.clk_hz, None, J.TOL_US + J.BENCH_TOL_US, strict=False)
    assert not probs, probs[:5]
    assert frames == want, "sent %s, the line carries %s" % (sent, [bytes(f).hex() for f in frames])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, probs = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not probs, probs[:5]
    assert got == want, "sent %s, sigrok read %s" % (sent, [bytes(f).hex() for f in got])
