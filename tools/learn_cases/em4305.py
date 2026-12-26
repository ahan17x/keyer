"""Case file of `em4305` (docs/LEARN.md 6), written from tools/judges/test_judge_em4305.py.

One message is one command as the host asks for it, in the RTL case's shape:
five inbox bytes, the command byte and four data bytes. The command byte keeps
the RTL case's 1; the data bytes take any value the judge's own generator
allows (valid(): J.decodable, the decoder's limit). N = 1: the RTL case sends
one command.
"""
import os
import tempfile

import test_judge_em4305 as J

MESSAGE = [[1]] + [range(256)] * 4
N = 1


def _cmd(m):
    return (m[0], 0, list(m[1:5]))


def valid(message):
    return J.decodable(_cmd(message))


def cycles(messages, clk_hz):
    """rtl_case()'s run length; a further command adds its own bits and the
    widest time between commands."""
    fcs = J.LEAD[1] + 340 + (len(messages) - 1) * J.BETWEEN[1]
    for m in messages:
        b = J.cmd_bits(_cmd(m))
        fcs += J.FFS[1] + b.count("1") * J.ONE + b.count("0") * (J.ZERO_ON[1] + J.ZERO_GAP[1])
    return fcs * J.fc(clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the command replaced (test_em4305_rtl_case adds
    no other check)."""
    cmds = [_cmd(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.PIN}), cmds, exact_ffs=False)
