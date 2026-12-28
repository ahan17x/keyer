"""Case file of `jtag_stm32` (docs/LEARN.md 6), written from tools/judges/test_judge_jtag_stm32.py.

The RTL case sends three host messages of different shapes (DPACC of six
bytes, BYPASS of two, APACC of six), so one message is that whole inbox,
14 bytes, and N = 1. The three instruction bytes keep the RTL case's values.
In DPACC and APACC the request byte takes 0 to 7 (RnW and A[3:2], the three
bits the firmware shifts out; bits 7:3 never reach the wire) and the four
DATA bytes any value; the BYPASS byte takes any value. These are the ranges
of the judge's own message().
"""
import os
import tempfile

import test_judge_jtag_stm32 as J

_RTL = [list(m) for m in J.RTL_MSGS]
assert [len(m) for m in _RTL] == [6, 2, 6] and [m[0] for m in _RTL] == [0x0A, 0x0F, 0x0B]

_D = range(256)
MESSAGE = [[0x0A], range(8), _D, _D, _D, _D, [0x0F], _D, [0x0B], range(8), _D, _D, _D, _D]
N = 1                      # the RTL case sends one such sequence


def _msgs(messages):
    out = []
    for m in messages:
        out += [bytes(m[0:6]), bytes(m[6:8]), bytes(m[8:14])]
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for these host messages."""
    return J.run_cycles(int(clk_hz), len(_msgs(messages)))


def judge(rig, messages):
    """rtl_case()'s check with the messages replaced, then the timing and
    scan rules test_jtag_stm32_rtl_case applies to the run."""
    msgs = _msgs(messages)
    cmds, fields, items, _ = J.expected(msgs)
    cmds = [c for c in cmds if not c.startswith(("Previous transaction", "IDCODE: "))]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not got[3], got[3][:5]
    gc = [c for c in got[0] if not c.startswith(("Previous transaction", "IDCODE: "))]
    assert gc == cmds, "commands: sigrok read %s, expected %s" % (gc, cmds)
    assert got[1] == fields, "IR fields: sigrok read %s, expected %s" % (got[1], fields)
    assert got[2] == items, "BYPASS: sigrok read %s, expected %s" % (got[2], items)
    faults = J.timing_faults(J.rig_edges(rig), rig.clk_hz, rig.cycle) + J.scan_faults(J.rig_edges(rig), msgs)
    assert not faults, faults[:10]
