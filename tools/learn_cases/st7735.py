"""Case file of `st7735` (docs/LEARN.md 6), written from tools/judges/test_judge_st7735.py.

The RTL case sends two transactions of different lengths (a command with
four parameter bytes, then one with two), so one message is that whole
inbox, ten bytes `4, CMD, P1..P4, 2, CMD, P1, P2`, and N = 1. The two
count bytes keep the RTL case's values. The command bytes and the
parameter bytes take any value: the firmware sends each as given (the
command byte with D/CX low), and the judge's own generator draws both from
all 256 values. The run is at the RTL case's SCK_HZ (125 kHz).
"""
import os
import tempfile

import test_judge_st7735 as J

_TRS = J.rtl_case(J.pj.CLOCKS[0])["trs"]          # the transactions do not depend on the clock
_LENS = [len(p) for _, p in _TRS]                  # 4, 2

MESSAGE = []
for _n in _LENS:
    MESSAGE += [[_n], range(256)] + [range(256)] * _n
N = 1                      # the RTL case sends one such sequence


def trs_of(messages):
    out = []
    for m in messages:
        i = 0
        for n in _LENS:
            assert m[i] == n
            out.append((m[i + 1], bytes(m[i + 2:i + 2 + n])))
            i += 2 + n
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these transactions."""
    return J.budget(trs_of(messages), clk_hz, J.BENCH_SCK_HZ)


def judge(rig, messages):
    """rtl_case()'s check with the transactions replaced (test_st7735_rtl_case
    adds no other check)."""
    msg = J.expected(trs_of(messages))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == msg, "sent %s, sigrok read %s" % (J.show(msg), J.show(got))
