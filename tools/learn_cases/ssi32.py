"""Case file of `ssi32` (docs/LEARN.md 6), written from tools/judges/test_judge_ssi32.py.
One message is the RTL case's whole inbox, two items of different shapes (13 bytes): a CTRL
message CTRL, LUN, SIZE, CRC and 8 data bytes, then a one-byte ACK. SIZE keeps the RTL case's 8
(a length); CTRL keeps bit 7 clear and ACK keeps it set (the message kind). N is 1."""
import os
import tempfile

import test_judge_ssi32 as J

MESSAGE = [range(0x80), range(256), [8], range(256)] + [range(256)] * 8 + [range(0x80, 0x100)]
N = 1


def _msgs(messages):
    return [x for m in messages for x in (bytes(m[:12]), bytes(m[12:]))]


def cycles(messages, clk_hz):
    return J.run_cycles(_msgs(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the messages replaced, then the timing check
    that test_ssi32_rtl_case makes after it."""
    msgs = _msgs(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), msgs, None, rx_content=False)
    bad = J.timing_problems(J.sig_of(rig), msgs, rig.clk_hz)
    assert not bad, bad[:10]
