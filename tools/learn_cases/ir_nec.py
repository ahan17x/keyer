"""Case file of `ir_nec` (docs/LEARN.md 6), written from tools/judges/test_judge_ir_nec.py.

One message is one host message of four inbox bytes: address low, address
high, command, repeat count. The repeat count is a count and keeps the RTL
case's 0; the RTL case is decoded as standard NEC, which requires address
high = inverted address low (valid()). N = 1: the RTL case sends one message.
"""
import os
import tempfile

import test_judge_ir_nec as J

MESSAGE = [range(256), range(256), range(256), [0]]
N = 1


def valid(message):
    return message[1] == message[0] ^ 0xFF


def cycles(messages, clk_hz):
    return J.run_cycles([tuple(m) for m in messages], clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_ir_nec_rtl_case adds
    no other check)."""
    msgs = [tuple(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"led": J.LED}), msgs, False)
