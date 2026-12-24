"""Case file of `sipi` (docs/LEARN.md 6), written from tools/judges/test_judge_sipi.py.
One message is one command of the RTL case's shape, a 32-bit write: ten inbox bytes, C = TAG << 5
| CMD, the channel, four address bytes, four data bytes. CMD keeps the RTL case's 06h; the tag
(0 to 7), the channel (0 to 3), the address and the data take any value. N is 1."""
import os
import tempfile

import test_judge_sipi as J

CMD = 0x06
MESSAGE = [[t << 5 | CMD for t in range(8)], range(4)] + [range(256)] * 8
N = 1


def _msg(m):
    return J.Msg(m[0] >> 5, m[0] & 0x1F, m[1], bytes(m[2:6]), bytes(m[6:10]))


def valid(m):
    """The frames the judge's messages() keeps."""
    return J.decoder_safe(_msg(m))


def cycles(messages, clk_hz):
    """rtl_case()'s run length: every frame's bits and gap, then the tail."""
    p = J.bit_cycles(clk_hz)
    return 3000 + (sum(len(_msg(m).bits()) + J.GAP_BITS for m in messages) + J.TAIL_BITS) * p


def judge(rig, messages):
    """rtl_case()'s check with the command replaced (test_sipi_rtl_case adds
    no other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"txp": J.TX}), [_msg(m) for m in messages])
