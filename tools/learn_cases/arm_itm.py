"""Case file of `arm_itm` (docs/LEARN.md 6), written from tools/judges/test_judge_arm_itm.py.

One message is one host message of the RTL case's shape, ten inbox bytes:
port, text length, five text bytes, value size, two value bytes; N = 1. The
text length (5) and the value size (2) are counts and keep the RTL case's
values. The port takes 0..31, each text byte 0x20..0x7E and each value byte
any value, as in the judge's own random messages().
"""
import os
import tempfile

import test_judge_arm_itm as J

_PORT, _TEXT, _VALUE = J.RTL_MSG
MESSAGE = ([range(32), [len(_TEXT)]] + [range(0x20, 0x7F)] * len(_TEXT)
           + [[len(_VALUE)]] + [range(256)] * len(_VALUE))
N = 1                      # the RTL case sends one message


def msgs_of(messages):
    out = []
    for m in messages:
        n = m[1]
        s = m[2 + n]
        out.append((m[0], bytes(m[2:2 + n]), bytes(m[3 + n:3 + n + s])))
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these messages."""
    return J.run_cycles(msgs_of(messages), int(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_arm_itm_rtl_case
    adds no other check)."""
    want = J.expected(msgs_of(messages))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"swo": J.SWO}))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
