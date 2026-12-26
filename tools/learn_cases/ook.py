"""Case file of `ook` (docs/LEARN.md 6), written from tools/judges/test_judge_ook.py.

One message is one frame as the host asks for it: the count byte and the
payload. The RTL case sends one frame of two payload bytes, so the count
keeps its value (2), the two payload bytes take any value, and N = 1.
"""
import os
import tempfile

import test_judge_ook as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # [2, 0x5A, 0x3C]
assert len(_RTL) == 3 and _RTL[0] == 2

MESSAGE = [[_RTL[0]], range(256), range(256)]
N = 1                      # the RTL case sends one frame


def cycles(messages, clk_hz):
    """rtl_case()'s run length; a frame after the first adds its bits and
    the gap between frames with the judge's budget() margin of a tenth."""
    clk = min(int(clk_hz), J.RTL_CLK_HZ)
    h, g = J.half_cycles(clk), J.gap_cycles(clk)
    bits = sum(2 * len(J.frame_bits(bytes(m[1:]))) for m in messages)
    return int(bits * h * 1.01) + g + 400 + int((len(messages) - 1) * 1.1 * g)


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_ook_rtl_case adds
    no other check)."""
    msgs = [bytes(m[1:]) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        frames, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.PIN}))
    J.check_frames(frames, problems, msgs)
