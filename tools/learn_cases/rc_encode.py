"""Case file of `rc_encode` (docs/LEARN.md 6), written from tools/judges/test_judge_rc_encode.py.

One message is one code as the host asks for it: three inbox bytes, four
trits a byte, two bits each (0, 1 or 2; 3 is no trit). As in the judge's own
generator, a code has all three trit values (valid()). N = 1: the RTL case
sends one code.
"""
import os
import tempfile

import test_judge_rc_encode as J

TRIT_BYTES = [b for b in range(256) if all((b >> s) & 3 != 3 for s in (0, 2, 4, 6))]
MESSAGE = [TRIT_BYTES] * 3
N = 1


def _word(m):
    return "".join("01f"[(b >> s) & 3] for b in m for s in (6, 4, 2, 0))


def valid(message):
    return set(_word(message)) == set("01f")


def cycles(messages, clk_hz):
    """rtl_case()'s run length, a frame per code (and the most a sync low may
    grow between frames)."""
    n = len(messages)
    return int(J.ms(clk_hz) + (n * J.FRAME_ALPHA + (n - 1) * J.GAP_MAX_EXTRA + J.TAIL_ALPHA) * J.alpha(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the code replaced (test_rc_encode_rtl_case adds
    no other check)."""
    msgs = [_word(m) for m in messages]
    assert all(bytes(m) == J.pack(w) for m, w in zip(messages, msgs))
    bad = J.timing_problems(rig.edges(J.DOUT), rig.clk_hz, msgs)
    assert not bad, "\n".join(bad)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dout": J.DOUT}))
    assert not problems, problems[:5]
    assert got == J.expected(msgs), "sent %s, sigrok read %s" % (J.expected(msgs), got)
