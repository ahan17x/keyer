"""Case file of `pjon` (docs/LEARN.md 6), written from tools/judges/test_judge_pjon.py.

One message is one packet as the host hands it over: the count byte, the
receiver id, the header, then the RTL case's five bytes after the meta CRC
(sender id, the two port bytes, two payload bytes); eight bytes, N = 1. The
count and the header keep the RTL case's values (a length, and the options:
sender info, port, CRC32, no acknowledgement, so there is no receiver on
the line). The receiver id and the sender id take 1 to 254, the two port
bytes and the two payload bytes any value: the ranges of the judge's own
messages().
"""
import os
import tempfile

import test_judge_pjon as J

_RTL = J.rtl_case(J.RTL_CLK_HZ)["inbox"]           # 7, 42, 0x32, 1, 0x1F, 0x42, 'K', 'y'
assert len(_RTL) == 8 and _RTL[0] == 7 and _RTL[2] == 0x32

_ID = range(1, 255)
MESSAGE = [[_RTL[0]], _ID, [_RTL[2]], _ID, range(256), range(256), range(256), range(256)]
N = 1                      # the RTL case sends one packet


def _msg(m):
    out = J.Msg(m[1], bytes(m[6:8]), tx_id=m[3], port=(m[4] << 8) | m[5], c32=True)
    assert out.host == list(m), (out.host, m)
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length: per packet the idle before it and its
    frame, then 1000 us."""
    us = sum(J.IDLE_US[1] + 3 * (J.PAD_US + J.DATA_US) + _msg(m).L * (J.PAD_US + 9 * J.DATA_US)
             for m in messages) + 1000
    return int(us * clk_hz / 1e6)


def judge(rig, messages):
    """rtl_case()'s check with the packet replaced (test_pjon_rtl_case adds
    no other check)."""
    msgs = [_msg(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        frames, rels, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    J.assert_decodes(frames, rels, problems, msgs)
