"""Case file of `sda2506` (docs/LEARN.md 6), written from tools/judges/test_judge_sda2506.py.

One message is one store as the host asks for it: two inbox bytes, 0x80 | A
and V. The RTL case sends two stores, so N = 2. Bit 7 of the first byte is
the command (store, not read) and keeps the RTL case's value; the seven
address bits and the value byte take any value. The RTL case has no reads
and no model of the EEPROM; neither has any message here.
"""
import os
import tempfile

import test_judge_sda2506 as J

MESSAGE = [[0x80 | a for a in range(128)], range(256)]
N = 2                      # the RTL case sends two stores


def ops_of(messages):
    return [("S", m[0] & 0x7F, m[1]) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these stores."""
    ops = ops_of(messages)
    return int(clk_hz * 1e-6 * (sum(2 * (J.T_PROG[1] + 100) + 400 for _ in ops) + 200))


def judge(rig, messages):
    """rtl_case()'s check with the stores replaced (test_sda2506_rtl_case
    adds no other check)."""
    want, _ = J.expect(ops_of(messages), J.memory())
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS, res_ns=J.RES_NS))
    J.check_events(got, problems, want)
