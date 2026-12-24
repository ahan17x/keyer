"""Case file of `caliper` (docs/LEARN.md 6), written from tools/judges/test_judge_caliper.py.

One message is one 24-bit reading as the host writes it: three inbox bytes,
least significant byte first, any value (the firmware sends all 24 bits as
given and the judge reads all 24 on the pins). The RTL case sends one
reading, so N = 1.
"""
import os
import tempfile

import test_judge_caliper as J

MESSAGE = [range(256)] * 3
N = 1                      # the RTL case sends one packet


def _words(messages):
    return [m[0] | (m[1] << 8) | (m[2] << 16) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length, with the judge's packet spacing for each
    packet after the first."""
    n = len(messages)
    return round(clk_hz * (J.FIRST_MAX_US + (n - 1) * J.SPACING_MAX_US + 24 * J.BIT_MAX_US + 60.0) / 1e6)


def judge(rig, messages):
    """rtl_case()'s check with the reading replaced (test_caliper_rtl_case
    adds no other check)."""
    words = _words(messages)
    ce, de = rig.edges(J.CLK), rig.edges(J.DATA)
    probs = J.bit_problems(ce, de, words)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        probs += J.decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), words)
    assert not probs, probs
