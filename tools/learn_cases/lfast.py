"""Case file of `lfast` (docs/LEARN.md 6), written from tools/judges/test_judge_lfast.py.

One message is one frame as the host asks for it, in the RTL case's shape:
nine inbox bytes, the header (size, channel and CTS: fixed at the RTL case's)
and eight payload bytes. The payload takes any value, except that, as in the
judge's own generator, its first byte is neither 00 nor FF. N = 1: the RTL
case sends one frame.
"""
import os
import tempfile

import test_judge_lfast as J

HDR = J.BENCH_MSG[0]
MESSAGE = [[HDR], range(1, 255)] + [range(256)] * (J.SIZES[HDR >> 5] - 1)
N = 1


def _frames(messages):
    return [(m[0], bytes(m[1:])) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length, its per-frame part once per frame."""
    bits = sum(len(J.frame_bits(h, p)) + J.GAP_BITS + 24 for h, p in _frames(messages))
    return bits * J.bit_cycles(int(clk_hz)) + 600


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_lfast_rtl_case adds no
    other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.TX}), _frames(messages))
