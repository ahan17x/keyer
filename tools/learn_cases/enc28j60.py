"""Case file of `enc28j60` (docs/LEARN.md 6), written from tools/judges/test_judge_enc28j60.py.

The RTL case sends five commands of different shapes in one inbox (SRC, WCR,
BFS, WCR, WBM of three bytes: FF 43 01 vv 86 03 mm 42 02 vv 7A 03 dd dd dd),
so one message is that whole inbox, fifteen bytes, and N = 1. Command bytes
(opcode and register), bank bytes and the WBM count keep the RTL case's
values; the two WCR values, the BFS mask and the three buffer bytes vary.
The BFS mask is never 0, the restriction of the judge's own commands().
"""
import os
import tempfile

import test_judge_enc28j60 as J

_D = range(256)
MESSAGE = [[0xFF],
           [0x43], [0x01], _D,
           [0x86], [0x03], range(1, 256),
           [0x42], [0x02], _D,
           [0x7A], [0x03], _D, _D, _D]
N = 1                      # one inbox of five commands of different shapes


def _cmds(messages):
    out = []
    for m in messages:
        out += [("SRC",), ("WCR", 1, 0x03, m[3]), ("BFS", 3, 0x06, m[6]), ("WCR", 2, 0x02, m[9]),
                ("WBM", bytes(m[12:15]))]
    return out


_RTL = [b for c in J.RTL_CMDS for b in J.inbox_bytes(c)]
assert _cmds([_RTL]) == list(J.RTL_CMDS), "the case file no longer has the shape of the judge's RTL case"


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the commands of these messages."""
    return J.run_cycles(_cmds(messages), clk_hz, J.BENCH_SCK_HZ)


def judge(rig, messages):
    """rtl_case()'s check with the commands replaced (test_enc28j60_rtl_case
    adds no other check)."""
    cmds = _cmds(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        errs = J.verdict(rig.vcd(os.path.join(d, "rtl.vcd"), {"cs": J.CS, "sck": J.SCK, "mosi": J.MOSI}),
                         cmds, miso=False)
    assert not errs, "\n".join(errs)
