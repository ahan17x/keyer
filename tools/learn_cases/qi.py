"""Case file of `qi` (docs/LEARN.md 6), written from tools/judges/test_judge_qi.py.

One message is one packet as the host hands it over: the header byte and the
message bytes it announces, no checksum (the firmware adds it). The RTL case
sends one Control Error packet (header 0x03, one message byte). The header is
the packet's type and gives its length, so it keeps 0x03; the one message
byte takes any value. N = 1.
"""
import os
import tempfile

import test_judge_qi as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # the inbox does not depend on the clock

MESSAGE = [[_RTL[0]]] + [range(256)] * (len(_RTL) - 1)
N = 1                      # the RTL case sends one packet


def _packets(messages):
    return [bytes(m) + bytes([J.checksum(m)]) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length, one packet's bound per packet."""
    return int((sum(J.START_S + (J.PRE_MAX + 11 * len(p)) * 2 * J.HALF_S + J.HALF_S for p in _packets(messages))
                + 1e-3) * clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the packet replaced (test_qi_rtl_case checks
    nothing more of the run)."""
    pks = _packets(messages)
    edges = rig.edges(J.QI)
    probs = J.timing_problems(edges, rig.clk_hz, len(pks))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        probs += J.decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"qi": J.QI}), pks)
    assert not probs, "\n".join(probs)
