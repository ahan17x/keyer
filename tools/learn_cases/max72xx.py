"""Case file of `max72xx` (docs/LEARN.md 6), written from tools/judges/test_judge_max72xx.py.

One message is one register write as the host asks for it: two inbox bytes,
address then data. The RTL case sends four writes, so N = 4. The firmware
sends both bytes as given. The address takes the 14 values of the judge's
own messages() (ADDRS: the registers sigrok's decoder names; any other
address is a warning annotation, which the judge refuses); the data byte
takes any value.
"""
import os
import tempfile

import test_judge_max72xx as J

MESSAGE = [J.ADDRS, range(256)]
N = 4                      # the RTL case sends four register writes


def cycles(messages, clk_hz):
    """rtl_case()'s run length (the judge's budget) for this many writes."""
    return J.budget(len(messages), int(clk_hz))


def judge(rig, messages):
    """rtl_case()'s check with the writes replaced (test_max72xx_rtl_case
    adds no other check)."""
    writes = [(m[0], m[1]) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        vcd = rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS)
        J.judge_recording(vcd, J.rig_signals(rig), writes)
