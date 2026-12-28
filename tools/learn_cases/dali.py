"""Case file of `dali` (docs/LEARN.md 6), written from the judge
tools/judges/test_judge_dali.py and its rtl_case().

One message is one forward frame as the host asks for it: two inbox bytes,
address and command, any value. The RTL case sends one frame that no gear
answers; so does every message here (there is no gear on the line).
"""
import os
import tempfile

import test_judge_dali as J

MESSAGE = [range(256), range(256)]
N = 1                      # the RTL case sends one forward frame


def cycles(messages, clk_hz):
    """rtl_case()'s run length, once per frame."""
    return int(round((4 + (34 + J.LISTEN_TE + 8) * len(messages)) * J.te(clk_hz)))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_dali_rtl_case adds
    no other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    items = [J.Item(m[0], m[1], None, 0, 1.0) for m in messages]
    with tempfile.TemporaryDirectory() as d:
        raw, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dali": J.PIN}, res_ns=J.RES_NS))
    assert not problems, problems[:5]
    assert raw == J.expected_texts(items), "sent %s, sigrok read %s" % (J.expected_texts(items), raw)
