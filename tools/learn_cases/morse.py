"""Case file of `morse` (docs/LEARN.md 6), written from tools/judges/test_judge_morse.py.

The RTL case sends one command stream, so one message is its whole inbox,
nine bytes: the speed byte (an option, fixed at the RTL case's) and a text of
the RTL text's shape, five signs, a space (fixed), two signs. A sign is any
of the judge's character set, letters in upper case only (as the RTL text;
the two cases of a letter are the same on the wire). N = 1.
"""
import os
import tempfile

import test_judge_morse as J

SIGNS = sorted(ord(c) for c in set(J.CHARSET) if c.upper() == c)
MESSAGE = [[0x80 | J.RTL_WPM]] + [[ord(c)] if c == " " else SIGNS for c in J.RTL_TEXT]
N = 1


def _text(messages):
    return "".join(bytes(m[1:]).decode("ascii") for m in messages)


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the text."""
    units = sum(n for _, n in J.plan(_text(messages))) + J.TAIL_UNITS + 2
    return int(round((J.FIRST_MARK_NS + units * J.unit_ns(J.RTL_WPM)) * clk_hz / 1e9))


def judge(rig, messages):
    """rtl_case()'s check with the text replaced (test_morse_rtl_case's other
    assertions are about the RTL case's size, not the run)."""
    text = _text(messages)
    probs = J.timing_problems(rig.edges(J.KEY), rig.clk_hz, J.RTL_WPM, text)
    assert not probs, "\n".join(probs[:8])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        vcd = rig.vcd(os.path.join(d, "rtl.vcd"), {"key": J.KEY}, res_ns=J.RES_NS)
        J.check_decode(vcd, J.RTL_WPM, text)
