"""Case file of `wiegand` (docs/LEARN.md 6), written from tools/judges/test_judge_wiegand.py.

One message is one frame as the host asks for it: the count byte and one
data byte; the RTL case sends one frame of five bits, so N = 1. The count
keeps the RTL case's value (5). In the data byte the five bits sent (bits 7
to 3) take any value; the three low bits are filler that the firmware does
not send, so the judge cannot see them, and they keep the RTL case's value
(all ones).
"""
import os
import tempfile

import test_judge_wiegand as J

wm = J.wm
_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # [5, 0x6F]
_NBITS = _RTL[0]
assert len(_RTL) == 2 and _NBITS == len(J.RTL_BITS) == 5

MESSAGE = [[_NBITS], [(v << 3) | (_RTL[1] & 7) for v in range(32)]]
N = 1                      # the RTL case sends one frame


def _bits(m):
    return [(m[1] >> (7 - i)) & 1 for i in range(m[0])]


def cycles(messages, clk_hz):
    """rtl_case()'s run length; a frame after the first adds its pulses and
    the firmware's gap between frames (10.12 ms, taken as 11 ms)."""
    t = 0.001 + J.BITWIDTH_MS / 1e3 + 0.001
    for m in messages:
        t += (m[0] - 1) * J.TPI_US / 1e6 + J.TPW_US / 1e6
    t += (len(messages) - 1) * 0.011
    return int(clk_hz * t)


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_wiegand_rtl_case
    adds no other check)."""
    want = [J.text(_bits(m)) for m in messages]
    e0, e1 = rig.edges(J.D0), rig.edges(J.D1)
    rx = wm.decode_edges(e0, e1, rig.clk_hz, timeout_us=4400.0)
    assert [f.text for f in rx.frames] == want, "the panel model read %s, sent %s" % (rx.frames, want)
    assert not rx.errors, rx.errors[:5]
    for p in J.pulse_list(e0, e1):
        w = rig.ns(p[1] - p[0]) / 1000 if p[1] is not None else None
        assert w is not None and wm.TPW_MIN_US <= w <= wm.TPW_MAX_US, "pulse width %s us" % w
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS, res_ns=J.RES_NS))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
