"""Case file of `stepper_motor` (docs/LEARN.md 6), written from tools/judges/test_judge_stepper_motor.py.

The RTL case sends four moves of 3 bytes (C, PL, PH) whose step counts differ
(3, 2, 4, 1). A step count is a count, so it keeps the RTL case's value, and
the four moves are then not one shape: one message is the whole inbox, twelve
bytes, and N = 1. In each move the direction bit (C bit 7) and the period
vary. The period is an even number of microseconds from 4 to 80 (PH = 0):
4 to 80 is the short range of the judge's own messages(), and bit 0 is fixed
because the RTL check allows 1.2 us on a period, so a change of 1 us is not
seen by the judge.
"""
import os
import tempfile

import test_judge_stepper_motor as J

_PL = range(J.P_MIN_US, 81, 2)
MESSAGE = []
for _d, _n, _p in J.RTL_MOVES:
    MESSAGE += [[_n, 0x80 | _n], _PL, [0]]
N = 1                      # one inbox of four moves with different step counts


def _moves(messages):
    out = []
    for m in messages:
        for i in range(0, len(m), 3):
            out.append((m[i] >> 7, m[i] & 0x7F, m[i + 1] | (m[i + 2] << 8)))
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the moves of these messages."""
    return J.run_cycles(J.steps_of(_moves(messages)), clk_hz, tail_us=10)


def judge(rig, messages):
    """rtl_case()'s check with the moves replaced (test_stepper_motor_rtl_case
    checks nothing more of the run)."""
    steps = J.steps_of(_moves(messages))
    se, de = rig.edges(J.STEP), rig.edges(J.DIR)
    rises = [c for c, v in se[1:] if v == 1]
    assert len(rises) == len(steps), "%d rising STEP edges for %d steps" % (len(rises), len(steps))
    assert J._level(de, rises[-1]) == steps[-1][0], "DIR wrong at the last step"
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        anns, probs = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), steps, slack_us=1.2)
    assert not probs, "\n".join(probs)
