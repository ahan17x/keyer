"""Case file of `sdq` (docs/LEARN.md 6), written from tools/judges/test_judge_sdq.py.

One message is one frame as the host asks for it: the count of written
bytes (3), the count of read bytes (1), then the three written bytes, any
value. The two counts keep the RTL case's values. The RTL case sends one
frame with no slave on the wire, so the read byte is 0xff on the wire; N = 1.
"""
import os
import tempfile

import test_judge_sdq as J

MESSAGE = [[3], [1], range(256), range(256), range(256)]
N = 1                      # the RTL case sends one frame


def script_of(messages):
    return [(bytes(m[2:2 + m[0]]), b"\xff" * m[1]) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these frames."""
    return int(J.us(clk_hz, J.budget_us(script_of(messages)) + 200.0))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_sdq_rtl_case adds
    no other check)."""
    script = script_of(messages)
    P = J.timing_problems(rig.edges(J.SDQ), script, rig.clk_hz, present=False)
    assert not P, "\n".join(P[:12])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"sdq": J.SDQ}), script, present=False)
