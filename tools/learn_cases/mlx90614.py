"""Case file of `mlx90614` (docs/LEARN.md 6), written from tools/judges/test_judge_mlx90614.py.

One message is one reading as the host writes it: two inbox bytes, low byte
then high byte, any 16-bit value; the firmware adds the address, the command
and the PEC. The RTL case sends one reading with no device on the bus (the
pull-ups NACK every byte); so does every message here. N = 1.
"""
import os
import tempfile

import test_judge_mlx90614 as J

MESSAGE = [range(256), range(256)]
N = 1                      # the RTL case sends one reading


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many readings."""
    return J.run_cycles(len(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the reading replaced (test_mlx90614_rtl_case
    adds no other check)."""
    vals = [m[0] | (m[1] << 8) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        toks, kel, cel, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    want_t, want_k, want_c = J.expected(vals, ack="NACK")
    assert not problems, problems[:5]
    assert (kel, cel) == (want_k, want_c), "sent %s, mlx90614 showed %s" % (want_k, kel)
    assert toks == want_t, "i2c: expected %s, got %s" % (want_t, toks)
