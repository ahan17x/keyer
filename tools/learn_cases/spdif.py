"""Case file of `spdif` (docs/LEARN.md 6), written from tools/judges/test_judge_spdif.py.

One message is one stereo frame as the host asks for it: four inbox bytes
(sample A low, high, sample B low, high), any value. N = 3: the RTL case
sends three frames of that shape.
"""
import os
import tempfile

import test_judge_spdif as J

MESSAGE = [range(256)] * 4
N = len(J.RTL_MSG)


def _frame(m):
    return (m[0] | m[1] << 8, m[2] | m[3] << 8)


def cycles(messages, clk_hz):
    """rtl_case()'s run length for that many frames."""
    return (J.START_FRAMES + J.LEAD + len(messages) + J.LATENCY + 2) * J.frame_cycles(clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced (test_spdif_rtl_case adds
    no other check)."""
    sent = [_frame(m) for m in messages]
    assert J.to_bytes(sent) == [b for m in messages for b in m]
    p = J.cell(rig.clk_hz)
    subs, probs, _ = J.parse(rig.edges(J.OUT), rig.clk_hz, tol=max(1, p // 4))
    _, more = J.check_stream(subs, sent, rig.clk_hz)
    probs = probs + more
    assert not probs, probs[:5]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        data, _, sp = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"spdif": J.OUT}))
    assert not sp, sp[:5]
    assert data == sent, "sent %s, sigrok read %s" % (J.fmt(sent), J.fmt(data))
