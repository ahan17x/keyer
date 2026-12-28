"""Case file of `mrf24j40` (docs/LEARN.md 6), written from tools/judges/test_judge_mrf24j40.py.

The RTL case sends four operations of different shapes (a short write, two
long writes into the TX Normal FIFO, the short write that triggers the
frame), so one message is that whole inbox, 14 bytes, and N = 1. The four
op bytes keep the RTL case's values. The first short write takes any
address of the judge's short_pool() (the registers its own messages() draw
from) and any data byte. The two long writes keep their FIFO addresses (0
and 1, in order, as messages() writes a frame) and take any data byte. The
last write keeps its address and data (TXNCON, 0x01: the trigger, fixed in
messages() too). All are writes, so no radio is needed on SDO.
"""
import os
import tempfile

import test_judge_mrf24j40 as J

_RTL = J.rtl_case(J.pj.CLOCKS[0])["inbox"]         # 1 01 4B, 3 00 00 01, 3 01 00 02, 1 1B 01
assert _RTL == J.host_bytes(J.RTL_OPS) and len(_RTL) == 14
assert [o[0] for o in J.RTL_OPS] == ["sw", "lw", "lw", "sw"] and J.RTL_OPS[3] == ("sw", J.TXNCON, 0x01)

_D = range(256)
MESSAGE = [[_RTL[0]], J.short_pool(), _D,
           [_RTL[3]], [_RTL[4]], [_RTL[5]], _D,
           [_RTL[7]], [_RTL[8]], [_RTL[9]], _D,
           [_RTL[11]], [_RTL[12]], [_RTL[13]]]
N = 1                      # the RTL case sends one such sequence


def _ops(messages):
    out = []
    for m in messages:
        ops = [("sw", m[1], m[2]), ("lw", m[4] | (m[5] << 8), m[6]),
               ("lw", m[8] | (m[9] << 8), m[10]), ("sw", m[12], m[13])]
        assert J.host_bytes(ops) == list(m), (ops, m)
        out += ops
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length (the judge's budget) for these operations."""
    return J.budget(_ops(messages), int(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the operations replaced (test_mrf24j40_rtl_case
    adds no other check)."""
    ops = _ops(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        anns = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    probs = J.judge_decode(anns, ops)
    assert not probs, "\n".join(probs)
