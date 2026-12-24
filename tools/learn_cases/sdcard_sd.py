"""Case file of `sdcard_sd` (docs/LEARN.md 6), written from tools/judges/test_judge_sdcard_sd.py.

One message is one command as the host hands it over: five inbox bytes,
kind << 6 | index and the 32-bit argument, MSB first. The RTL case sends
three CMD0 (no response, so no card on the bus), so N = 3. The first byte
keeps the RTL case's value 0x00 (the response kind is an option, the index
a command); the four argument bytes take any value.
"""
import os
import random
import tempfile

import test_judge_sdcard_sd as J

_RTL = J.rtl_case(J.pj.CLOCKS[0])["inbox"]        # the inbox does not depend on the clock
assert len(_RTL) == 15 and _RTL[0] == _RTL[5] == _RTL[10] == 0x00

MESSAGE = [[_RTL[0]]] + [range(256)] * 4
N = 3                      # the RTL case sends three commands


def script_of(messages):
    rng = random.Random(0)                         # as rtl_case(); CMD0 has no response, so it is not drawn from
    return [J.entry(m[0] & 0x3F, int.from_bytes(bytes(m[1:5]), "big"), False, rng, J.NCR_MIN) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these commands."""
    return (J.clocks_needed(script_of(messages)) + 2 * J.GAP_CLOCKS) * 2 * J.half(clk_hz) + 64


def judge(rig, messages):
    """rtl_case()'s check with the commands replaced (test_sdcard_sd_rtl_case
    adds no other check)."""
    scr = script_of(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    probs = J.decode_problems(got, scr)
    assert not probs, probs[:6]
