"""Case file of `xy2_100` (docs/LEARN.md 6), written from tools/judges/test_judge_xy2_100.py.

One message is one point as the host writes it: four inbox bytes, X high,
X low, Y high, Y low, any value. The RTL case sends three points, so N = 3.
The judge reads the frames with repeats collapsed, so a point equal to the
one before it in a run would not be seen; valid() cannot say that of two
messages, and random points are equal once in 2**32.
"""
import os
import tempfile

import test_judge_xy2_100 as J

MESSAGE = [range(256)] * 4
N = 3                      # the RTL case sends three points


def _points(messages):
    return [((m[0] << 8) | m[1], (m[2] << 8) | m[3]) for m in messages]


def _xy(clk_hz):
    return J.rtl_case(clk_hz)["symbols"]["XY_HZ"]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many points."""
    return J.frame_cycles(int(clk_hz), _xy(clk_hz)) * (2 + J.FRAMES_PER_POINT * len(messages)) + 400


def judge(rig, messages):
    """rtl_case()'s check with the points replaced (test_xy2_100_rtl_case
    adds no other check)."""
    msg = _points(messages)
    xy = _xy(rig.clk_hz)
    rises = J.first_rises(rig.edges(J.CLK))
    assert len(rises) > J.BITS, "no frames on CLK (uio4)"
    mean_ns = rig.ns(rises[-1] - rises[0]) / (len(rises) - 1)
    assert abs(mean_ns * xy / 1e9 - 1) < 0.1, "mean clock period %.0f ns for %d Hz" % (mean_ns, xy)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        frames, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    got = J.collapse(frames)
    assert got == J.expected(msg), "sent %s, sigrok read %s" % (J.expected(msg), got)
