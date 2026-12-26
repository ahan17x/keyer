"""Case file of the reference judge `uart` (docs/LEARN.md 6). Not in the
pool: the rig and its tests are built on it.

One message is the judge's RTL-case message shape: seven bytes, any value.
"""
import os
import tempfile

import proto_judge as pj
import test_judge_uart as J

MESSAGE = [range(256)] * 7
N = 1


def cycles(messages, clk_hz):
    n = sum(len(m) for m in messages)
    return (n * 10 + 20) * J.div(clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the message replaced."""
    msg = bytes(b for m in messages for b in m)
    assert pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"tx": J.TX}), rig.clk_hz)
    assert not problems, problems[:5]
    assert got == msg, "sent %s, sigrok read %s" % (msg.hex(), got.hex())
