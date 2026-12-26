"""Case file of `arm_tpiu` (docs/LEARN.md 6), written from tools/judges/test_judge_arm_tpiu.py.

The RTL case sends one trace as one command stream: three records of
different lengths and the flush (ID 2 dd dd, ID 3 dd dd dd, ID 2 dd dd, 00),
so one message is that whole inbox, fourteen bytes, and N = 1. The three
length bytes and the flush byte keep the RTL case's values. The seven data
bytes take any value; the three source IDs take 0x01 to 0x6F, the IDs of the
judge's own make_traces() and the firmware's limit.
"""
import os
import tempfile

import test_judge_arm_tpiu as J

_ID = range(0x01, 0x70)
_D = range(256)
MESSAGE = []
for _sid, _data in J.RTL_TRACES[0]:
    MESSAGE += [_ID, [len(_data)]] + [_D] * len(_data)
MESSAGE += [[0x00]]
N = 1                      # one trace: an indivisible stream of records and a flush


def _traces(messages):
    out = []
    for m in messages:
        tr, i = [], 0
        while m[i] != 0x00:
            n = m[i + 1]
            tr.append((m[i], bytes(m[i + 2:i + 2 + n])))
            i += 2 + n
        out.append(tr)
    return out


assert _traces([J.host_bytes(J.RTL_TRACES)]) == J.RTL_TRACES, "the case file no longer reads the judge's RTL case"


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the traces of these messages."""
    return J.run_cycles(_traces(messages), clk_hz, host_gap=0)


def judge(rig, messages):
    """rtl_case()'s check with the trace replaced (test_arm_tpiu_rtl_case
    checks nothing more of the run)."""
    traces = _traces(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        probs = J.judge_recording(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), rig.clk_hz, traces)
    assert not probs, probs[:8]
