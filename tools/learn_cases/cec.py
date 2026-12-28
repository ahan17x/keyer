"""Case file of `cec` (docs/LEARN.md 6), written from tools/judges/test_judge_cec.py.

The RTL case sends two frames of different shapes (a one-byte ping to an
absent device, then a four-byte broadcast), so one message is that whole
inbox, seven bytes `1, H, 4, H, D, D, D`, and N = 1. The two count bytes
keep the RTL case's values. There is no follower on the line, as in the RTL
case: the ping's header keeps a direct destination (0 to 14), so it is not
acknowledged, and the second header keeps the broadcast destination (15),
so nobody rejects it and all four blocks are sent. The initiator nibble of
both headers takes 0 to 14 and differs from the destination, as in the
judge's own plan; the three bytes after the broadcast header take any value
(the judge's plan draws them from all 256).
"""
import os
import tempfile

import test_judge_cec as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # 1, 0x45, 4, 0x4F, 0x82, 0x10, 0x00
assert len(_RTL) == 7 and _RTL[0] == 1 and _RTL[2] == 4 and (_RTL[3] & 15) == 15

MESSAGE = [[1], [(s << 4) | d for s in range(15) for d in range(15) if s != d],
           [4], [(s << 4) | 15 for s in range(15)], range(256), range(256), range(256)]
N = 1                      # the RTL case sends one such pair of frames


def _plan(messages):
    out = []
    for m in messages:
        out += [J.Frame(bytes(m[1:2]), 0), J.Frame(bytes(m[3:7]), None)]
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these frames."""
    return int(round(J.plan_us(_plan(messages)) * clk_hz / 1e6))


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced (test_cec_rtl_case adds
    no other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS, res_ns=J.RES_NS), _plan(messages))
