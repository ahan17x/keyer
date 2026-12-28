"""Case file of `ir_sirc` (docs/LEARN.md 6), written from tools/judges/test_judge_ir_sirc.py.

One message is one host message of the RTL case's shape: five inbox bytes,
N (frames), the bit count, command, address, extended byte; N = 1. The
frame count (1) and the bit count (20) keep the RTL case's values. The
command takes 0 to 127, the address 0 to 31 and the extended byte any
value: what a 20-bit frame carries, and the ranges of the judge's own
random_message().
"""
import os
import tempfile

import test_judge_ir_sirc as J

_RTL = J.host_bytes(J.RTL_MSG)                     # [1, 20, 0x1A, 0x1A, 0xE2]
assert len(_RTL) == 5 and _RTL[:2] == [1, 20]

MESSAGE = [[1], [20], range(128), range(32), range(256)]
N = 1                      # the RTL case sends one message


def _msgs(messages):
    return [tuple(m) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length (the judge's run_cycles(), the same figure
    for one frame) for these messages."""
    return J.run_cycles(_msgs(messages), int(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_ir_sirc_rtl_case
    adds no other check)."""
    msgs = _msgs(messages)
    slack = max(2, rig.cycles(2500))
    prob = J.line_problems(rig.edges(J.IR), rig.edges(J.LED), rig.clk_hz, msgs, slack=slack, strict=False)
    assert not prob, prob[:8]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        prob = J.decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"ir": J.IR}), msgs)
    assert not prob, prob
