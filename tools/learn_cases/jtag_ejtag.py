"""Case file of `jtag_ejtag` (docs/LEARN.md 6), written from tools/judges/test_judge_jtag_ejtag.py.
One message is the RTL case's whole inbox, one command stream of 16 bytes: reset, IR 0x0A, two
32-bit DR scans, IR 0x0E, IR 0x1F, one 8-bit DR scan. The reset, the instruction codes and the
DR command bytes (which hold the lengths) keep the RTL case's values; the nine TDI bytes take
any value. N is 1."""
import os
import tempfile

import test_judge_jtag_ejtag as J

_D = range(256)
MESSAGE = [[J.RESET], [0x0A], [0x9F], _D, _D, _D, _D, [0x9F], _D, _D, _D, _D, [0x0E], [0x1F], [0x87], _D]
N = 1


def _ops(messages):
    return J.parse([b for m in messages for b in m])


def cycles(messages, clk_hz):
    return J.budget(_ops(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_jtag_ejtag_rtl_case
    adds no check of the run)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), _ops(messages))
