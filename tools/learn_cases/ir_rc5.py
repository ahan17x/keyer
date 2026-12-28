"""Case file of `ir_rc5` (docs/LEARN.md 6), written from tools/judges/test_judge_ir_rc5.py.

One message is one frame as the host asks for it: two inbox bytes, toggle
and address (bit 5 and bits 4:0), then the command (0 to 63). The RTL case
sends one frame, so N = 1. Bits 7:6 of both bytes are ignored by the
firmware and never reach the wire; they are 0, as the judge's host_bytes()
writes them.
"""
import os
import tempfile

import test_judge_ir_rc5 as J

MESSAGE = [range(64), range(64)]
N = 1                      # the RTL case sends one frame


def cycles(messages, clk_hz):
    """rtl_case()'s run length (the judge's budget) for this many frames."""
    return J.budget(min(int(clk_hz), J.RTL_CLK_HZ), len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_ir_rc5_rtl_case
    adds no other check)."""
    fr = [(m[0] >> 5, m[0] & 31, m[1]) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), {"ir": J.IR}), fr)
