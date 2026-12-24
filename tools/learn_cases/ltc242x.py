"""Case file of `ltc242x` (docs/LEARN.md 6), written from tools/judges/test_judge_ltc242x.py.

One message is one conversion result as the host writes it: three inbox
bytes, the 22-bit code (SIG, EXR, D19..D0) high byte first; N = 1 (the RTL
case sends one conversion). The top two bits of byte 0 keep the RTL case's
value: the firmware ignores them and they never reach the wire. The code is
kept in the judge's own range CODE_LO..CODE_HI (data sheet Table 2), which
limits the low six bits of byte 0 to 0x1E..0x31; bytes 1 and 2 take any
value.
"""
import os
import tempfile

import test_judge_ltc242x as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # the inbox does not depend on the clock
assert J.CODE_LO & 0xFFFF == 0 and J.CODE_HI & 0xFFFF == 0xFFFF

MESSAGE = [[(_RTL[0] & 0xC0) | h for h in range(J.CODE_LO >> 16, (J.CODE_HI >> 16) + 1)], range(256), range(256)]
N = 1                      # the RTL case sends one conversion


def cycles(messages, clk_hz):
    """rtl_case()'s run length, the judge's 70 ms per message."""
    return J.run_cycles(clk_hz, len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the conversion replaced (test_ltc242x_rtl_case
    adds no other check)."""
    want = J.expect(J.msgs_of([b for m in messages for b in m]))
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
