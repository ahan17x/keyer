"""Case file of `flexray` (docs/LEARN.md 6), written from tools/judges/test_judge_flexray.py.

One message is one frame as the host hands it over: the five header bytes,
then the ten payload bytes of the RTL case's five two-byte words; N = 1.
Header bytes 0 to 3 and the top two bits of byte 4 keep the RTL case's
values: they hold the indicators, the frame ID, the payload length (which
the firmware counts by) and the host-supplied header CRC over them, which
the judge requires to be right; no one-bit change of them is a frame the
judge accepts. The cycle count (low six bits of byte 4) and the ten payload
bytes take any value.
"""
import os
import tempfile

import test_judge_flexray as J

fr = J.fr
_RTL = J.rtl_case(J.pj.CLOCKS[0])["inbox"]        # the inbox does not depend on the clock

MESSAGE = [[b] for b in _RTL[:4]] + [[(_RTL[4] & 0xC0) | c for c in range(64)]] + [range(256)] * 10
N = 1                      # the RTL case sends one frame


def frame_of(m):
    return fr.Frame(*fr.parse_header(m[:5]), bytes(m[5:]))


def valid(m):
    f = frame_of(m)
    return f.length * 2 == len(f.payload) and f.hcrc == fr.header_crc(f.sync, f.startup, f.fid, f.length)


def cycles(messages, clk_hz):
    """rtl_case()'s run length, one frame's bound per frame."""
    return J.STARTUP + sum(J.frame_cycles(frame_of(m), clk_hz) for m in messages) + int(40 * J.bit_cycles(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_flexray_rtl_case
    adds no other check)."""
    fs = [frame_of(m) for m in messages]
    rxd = J.rxd_edges(rig.edges(J.TXD), rig.edges(J.TXEN))
    got = fr.receive(rxd, rig.clk_hz / fr.BIT_RATE)
    assert [r.frame for r in got] == fs and not any(r.errors for r in got), \
        "receiver model read %s" % [(r.frame, r.errors) for r in got]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        t_end = rxd[-1][0] + int(20 * rig.clk_hz / fr.BIT_RATE)
        J.check_sigrok(J.pj.write_vcd(os.path.join(d, "rtl.vcd"), rig.clk_hz, {"rxd": rxd}, t_end), fs)
