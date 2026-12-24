"""Case file of `ook_oregon` (docs/LEARN.md 6), written from tools/judges/test_judge_ook_oregon.py.

One message is one sensor message as the host hands it over: the nibble
count L, then the L = 12 payload nibbles of the RTL case's EC40 (temperature)
message, two to a byte, the earlier nibble in bits 3:0; seven inbox bytes,
N = 1. L is a length and the sensor ID (nibbles 0 to 3, bytes 1 and 2) is
the message's type, which sets how the decoder reads and checks the rest:
they keep the RTL case's values. The other nibbles are data and take the
values the judge's own messages() draws for them: channel 1, 2 or 4, two
rolling-code nibbles of any value, flags 0, 4, 8 or 12, three temperature
digits 0 to 9 and a sign nibble 0 or 8.
"""
import os
import tempfile

import test_judge_ook_oregon as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # the inbox does not depend on the clock
assert len(_RTL) == 7 and _RTL[0] == 12


def _byte(lo, hi):
    return [l | (h << 4) for l in lo for h in hi]


MESSAGE = [
    [_RTL[0]],                         # L
    [_RTL[1]], [_RTL[2]],              # sensor ID
    _byte((1, 2, 4), range(16)),       # channel, rolling code
    _byte(range(16), (0, 4, 8, 12)),   # rolling code, flags
    _byte(range(10), range(10)),       # temperature digits
    _byte(range(10), (0, 8)),          # temperature digit, sign
]
N = 1                      # the RTL case sends one message (twice on the air)


def _msgs(messages):
    out = []
    for m in messages:
        nibs = [n for b in m[1:] for n in (b & 0xF, b >> 4)][:m[0]]
        out.append((nibs, 0))
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length, once per message."""
    clk = int(clk_hz)
    return sum(int((2 * len(J.copy_halves(nibs)) + 26) * clk / J.HALF_HZ + 0.008 * clk) + 12_000
               for nibs, _ in _msgs(messages))


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_ook_oregon_rtl_case
    checks nothing more of the run)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_recording(rig.vcd(os.path.join(d, "rtl.vcd"), {"tx": J.TX}), _msgs(messages))
