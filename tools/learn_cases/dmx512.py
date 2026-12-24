"""Case file of `dmx512` (docs/LEARN.md 6), written from tools/judges/test_judge_dmx512.py.

One message is one packet as the host asks for it, in the RTL case's shape:
15 inbox bytes, the slot count (12, 0: a length, fixed), the start code and 12
slot values. The start code takes the two values of the judge's own generator
(0x00, 0x17); the slots take any value. N = 1: the RTL case sends one packet.
"""
import os
import tempfile

import test_judge_dmx512 as J

SLOTS = len(J.RTL_MSG[1])
MESSAGE = [[SLOTS & 0xFF], [SLOTS >> 8], [0x00, 0x17]] + [range(256)] * SLOTS
N = 1


def _packet(m):
    return (m[2], bytes(m[3:]))


def cycles(messages, clk_hz):
    """rtl_case()'s run length, its per-packet part once per packet."""
    us = 100 + 200
    for m in messages:
        n = len(m) - 3
        us += J.BREAK_MAX + J.MAB_MAX + 44 * (n + 1) + J.MTBS_MAX * n
    return J.us_cycles(clk_hz, us)


def judge(rig, messages):
    """rtl_case()'s check with the packet replaced (test_dmx512_rtl_case's
    other assertions are about the RTL case's size, not the run)."""
    sent = [_packet(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dmx": J.TX}))
    assert not problems, problems[:5]
    assert got == sent, "sent %s, sigrok read %s" % (J.show(sent), J.show(got))
