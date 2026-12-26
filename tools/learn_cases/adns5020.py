"""Case file of `adns5020` (docs/LEARN.md 6), written from tools/judges/test_judge_adns5020.py.

The RTL case sends three transactions of different shapes (write, read,
write: 8B dd 00 8D dd), so one message is that whole inbox, five bytes, and
N = 1. The three command bytes (direction bit and register) keep the RTL
case's values; the two write data bytes vary. The data written to register
0x0D never has bit 1 set (power down), the restriction of the judge's own
messages(). There is no sensor, so the read returns 0xFF from the pull-up,
as in the RTL case.
"""
import os
import tempfile

import test_judge_adns5020 as J

MESSAGE = [[0x8B], range(256), [0x00], [0x8D], [d for d in range(256) if not d & 0x02]]
N = 1                      # one indivisible stream of three transactions


def _txns(messages):
    return [t for m in messages for t in ((m[0], m[1]), (m[2], 0xFF), (m[3], m[4]))]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the transactions of these messages."""
    return J.run_cycles(len(_txns(messages)), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the transactions replaced
    (test_adns5020_rtl_case adds no other check)."""
    txns = _txns(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == J.expected(txns), "sent %s, sigrok read %s" % (J.expected(txns), got)
