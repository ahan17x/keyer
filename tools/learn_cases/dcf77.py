"""Case file of `dcf77` (docs/LEARN.md 6), written from tools/judges/test_judge_dcf77.py.
One message is one minute's time code as the host gives it: nine inbox bytes. B0 and B1 take any
value; B2 is exactly one of Z1/Z2 plus A2; B3..B8 are a valid time and date in BCD with its own
weekday, as the judge's generator draws them. Bits the firmware does not send stay 0. N is 1."""
import datetime
import os
import tempfile

import test_judge_dcf77 as J

MESSAGE = [
    range(256), range(256),
    [1, 2, 5, 6],                           # Z1 xor Z2, and A2
    [J.bcd(v) for v in range(60)],          # minute
    [J.bcd(v) for v in range(24)],          # hour
    [J.bcd(v) for v in range(1, 32)],       # day
    range(1, 8),                            # weekday, 1 = Monday
    [J.bcd(v) for v in range(1, 13)],       # month
    [J.bcd(v) for v in range(100)],         # year
]
N = 1
_T0 = datetime.datetime(2000, 1, 1)
_T1 = _T0 + datetime.timedelta(days=100 * 365)      # messages() draws its times below this


def valid(m):
    """A date that exists, in the span messages() draws from, with its weekday."""
    try:
        t = datetime.datetime(2000 + J.bcd2int(m[8]), J.bcd2int(m[7]), J.bcd2int(m[5]),
                              J.bcd2int(m[4]), J.bcd2int(m[3]))
    except ValueError:
        return False
    return t < _T1 and t.isoweekday() == m[6]


def cycles(messages, clk_hz):
    """The judge's run_cycles(), the length of its own decode runs. Longer
    than rtl_case()'s 60.42 s, which at RTL_CLK_HZ ends before a 200 ms mark
    58 does (the lead-in is 285 ms late there, fw/dcf77.s Limits): that
    length fits the RTL case's literal message, whose date parity is 0, and
    no message whose date parity is 1."""
    return J.run_cycles(clk_hz, len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_dcf77_rtl_case
    adds no other check)."""
    msgs = [bytes(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        bad = J.decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": J.DATA}), msgs)
    assert not bad, "\n".join(bad)
