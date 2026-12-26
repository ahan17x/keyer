"""Case file of `graycode` (docs/LEARN.md 6), written from tools/judges/test_judge_graycode.py.
One message is the RTL case's whole inbox: seven moves and the judge's closing +1 move (eight
bytes). The seven moves take any value; the last byte keeps the RTL case's 01h, the sentinel the
judge needs to see the last position. N is 1."""
import os
import tempfile

import test_judge_graycode as J

MESSAGE = [range(256)] * 7 + [[J.SENTINEL]]
N = 1


def _data(messages):
    return bytes(b for m in messages for b in m)


def cycles(messages, clk_hz):
    return (J.nsteps(_data(messages)) + J.LATENCY + 4) * J.step_cycles(clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the moves replaced (test_graycode_rtl_case
    adds no other check)."""
    want = J.positions(_data(messages))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    J.check_positions(got, problems, want)
