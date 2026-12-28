"""Case file of `ad5626` (docs/LEARN.md 6), written from tools/judges/test_judge_ad5626.py.

One message is one 12-bit code as the host writes it: two inbox bytes, the
code's bits 11..8 in the low nibble of the first and bits 7..0 in the
second. The first byte's high nibble is fixed at 0: the firmware masks it
off (it never reaches the wire) and the judge's own host_bytes() never sets
it. The RTL case sends three codes, so N = 3.
"""
import os
import tempfile

import test_judge_ad5626 as J

MESSAGE = [range(16), range(256)]
N = len(J.RTL_CODES)       # the RTL case sends three codes


def _codes(messages):
    return [(m[0] << 8) | m[1] for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many codes."""
    return J.run_cycles(len(messages), clk_hz, J.BENCH_SCLK_HZ)


def judge(rig, messages):
    """rtl_case()'s check with the codes replaced (test_ad5626_rtl_case adds
    no other check)."""
    want = J.texts_for(_codes(messages))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
