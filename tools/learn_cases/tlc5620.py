"""Case file of `tlc5620` (docs/LEARN.md 6), written from tools/judges/test_judge_tlc5620.py.
One message is one DAC write as the host asks for it: two inbox bytes, header and code. The
header's bits 7:4 stay 0 (the firmware ignores them); its bits 3:0 and the code take any value,
as in the judge's own generator. N is 5, the RTL case's five writes."""
import os
import tempfile

import test_judge_tlc5620 as J

MESSAGE = [range(16), range(256)]
N = 5


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many writes."""
    n = len(messages)
    return (4 + 25 * n + 2 * (n - 1) + 6) * J.tick(clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the writes replaced (test_tlc5620_rtl_case
    adds no other check)."""
    words = [(m[0], m[1]) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    diff = J.compare(got, J.expected(words))
    assert diff is None, diff
