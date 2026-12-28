"""Case file of `lin` (docs/LEARN.md 6), written from tools/judges/test_judge_lin.py.
One message is one frame as the host asks for it: identifier, data length, three data bytes.
The length keeps the RTL case's 3; the identifier is 0 to 59 (the judge's generator keeps 60 and
61 for eight-byte frames); the data bytes take any value. N is 1."""
import os
import tempfile

import test_judge_lin as J

MESSAGE = [range(60), [3], range(256), range(256), range(256)]
N = 1


def _frames(messages):
    return [(m[0], bytes(m[2:])) for m in messages]


def cycles(messages, clk_hz):
    return J.run_cycles(_frames(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_lin_rtl_case adds no
    other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"lin": J.LIN}), _frames(messages))
