"""Case file of `dsi` (docs/LEARN.md 6), written from tools/judges/test_judge_dsi.py.

One message is one dim level as the host writes it: one inbox byte, any
value, sent as one frame. The RTL case sends three levels, so N = 3.
"""
import os
import tempfile

import test_judge_dsi as J

MESSAGE = [range(256)]
N = len(J.rtl_case(J.RTL_CLK_HZ)["inbox"])         # the RTL case sends three frames


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many frames."""
    return int(J.run_ms(len(messages)) * 1e-3 * clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the levels replaced (test_dsi_rtl_case adds
    no other check)."""
    msg = bytes(b for m in messages for b in m)
    e = rig.edges(J.PIN)
    bad = J.timing_problems(e, rig.clk_hz, len(msg), grid_frac=0.05)
    assert not bad, bad[:5]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(J.vcd_of(os.path.join(d, "rtl.vcd"), e, rig.clk_hz,
                                           e[-1][0] + rig.cycles(10e6)))
    assert not problems, problems[:5]
    assert got == msg, "sent %s, sigrok read %s" % (msg.hex(), got.hex())
