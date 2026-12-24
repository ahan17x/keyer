"""Case file of `ir_rc6` (docs/LEARN.md 6), written from tools/judges/test_judge_ir_rc6.py.
One message is one key press as the host gives it: three inbox bytes, control, address, command.
Control is 0 or 1 (bit 0 is the toggle; the firmware ignores bits 7:1); address and command take
any value. N is 1."""
import os
import tempfile

import test_judge_ir_rc6 as J

MESSAGE = [range(2), range(256), range(256)]
N = 1


def cycles(messages, clk_hz):
    """rtl_case()'s run length; a further frame adds itself and the longest
    signal-free time the judge allows."""
    n = len(messages)
    return int(J.FIRST_MS * 1e-3 * clk_hz + (n * J.FRAME_T + (n - 1) * J.GAP_MAX_T + J.TAIL_T) * J.t_cyc(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_ir_rc6_rtl_case adds
    no other check)."""
    msgs = [tuple(m) for m in messages]
    env, led = rig.edges(J.IR), rig.edges(J.LED)
    a, b, problems = J.model_frames(env, led, rig.clk_hz)
    assert not problems, problems[:5]
    assert a == msgs and b == msgs, "sent %s, the receiver read %s (uo5) %s (uo6)" % (msgs, a, b)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.sigrok_frames(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == msgs, "sent %s, sigrok read %s" % (msgs, got)
