"""Case file of `em4100` (docs/LEARN.md 6), written from tools/judges/test_judge_em4100.py.

One message is one tag number as the host hands it over: five inbox bytes
(the version/customer ID and the 32 data bits), any value. The RTL case
sends one tag, so N = 1. Nothing is fixed: the host interface has no
command, count or option byte.
"""
import os
import tempfile

import test_judge_em4100 as J

MESSAGE = [range(256)] * 5
N = 1                      # the RTL case sends one tag


def cycles(messages, clk_hz):
    """rtl_case()'s run length: the sheet's budget for that many tags."""
    return J.budget(clk_hz, len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the tag replaced (test_em4100_rtl_case adds
    no other check)."""
    sent = [bytes(m) for m in messages]
    tags, probs = J.line_check(rig.edges(J.DATA), rig.ns)
    assert not probs, probs[:5]
    assert tags == sent, "sent %s, the edges carry %s" % (J._fmt(sent), J._fmt(tags))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.DATA}))
    assert not problems, problems[:5]
    assert got == sent, "sent %s, sigrok read %s" % (J._fmt(sent), J._fmt(got))
