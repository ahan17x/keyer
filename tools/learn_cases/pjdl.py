"""Case file of `pjdl` (docs/LEARN.md 6), written from tools/judges/test_judge_pjdl.py.

One message is one frame as the host hands it over: the header byte (the
count of frame bytes, with bit 7 clear: no response asked) and the RTL
case's six frame bytes; N = 1. The header keeps the RTL case's value (it is
a count and an option); the six frame bytes take any value. As in the RTL
case no frame asks for a response, so there is no recipient on the line and
the outbox gets 0x00 per frame.
"""
import os
import tempfile

import test_judge_pjdl as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]          # 6, then the six frame bytes
assert _RTL[0] == len(_RTL) - 1 < 0x80

MESSAGE = [[_RTL[0]]] + [range(256)] * _RTL[0]
N = 1                      # the RTL case sends one frame


def frames_of(messages):
    return [(bytes(m[1:]), J.PLAIN, None, 0) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length: the idle before each frame and the frame,
    then the idle after and 400 us."""
    us = sum(J.IDLE_US + J.seg_us(J.body_segs(d)) for d, _, _, _ in frames_of(messages)) + J.IDLE_US + 400
    return int(us * clk_hz / 1e6)


def judge(rig, messages):
    """The outbox check test_pjdl_rtl_case makes, then rtl_case()'s check,
    with the frame replaced."""
    frames = frames_of(messages)
    assert rig.out[0] == J.outbox(frames), "outbox %s, want %s" % (
        bytes(rig.out[0]).hex(), bytes(J.outbox(frames)).hex())
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    probs = J.decode_problems(got, frames)
    assert not probs, probs
