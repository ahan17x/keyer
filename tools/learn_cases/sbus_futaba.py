"""Case file of `sbus_futaba` (docs/LEARN.md 6), written from tools/judges/test_judge_sbus_futaba.py.
One message is one host message of the RTL case's shape: 15 inbox bytes, a first byte and seven
channel values of two bytes. The first byte's high nibble keeps the RTL case's count (6, seven
channels) and its low nibble, the four flags, takes any value; each channel is 0 to 2047, so
its second byte is 0 to 7 (the firmware drops bits 15:11). N is 1."""
import os
import tempfile

import test_judge_sbus_futaba as J

MESSAGE = [range(0x60, 0x70)] + [range(256), range(8)] * 7
N = 1


def cycles(messages, clk_hz):
    return J.run_cycles(len(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_sbus_futaba_rtl_case
    adds no check of the run)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), {"sbus": J.PIN}), [bytes(m) for m in messages])
