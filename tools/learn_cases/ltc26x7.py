"""Case file of `ltc26x7` (docs/LEARN.md 6), written from tools/judges/test_judge_ltc26x7.py.

One message is one Write Word frame as the host hands it over: four inbox
bytes, the 7-bit slave address, the command/DAC byte, the data MSB and the
data LSB. The RTL case sends two frames, so N = 2. The firmware sends all
four as given, so all four carry data, with the restrictions of the judge's
own generator (messages()): the address is one of Table 1 or the global
address (the judge refuses any other, on which the pinned decoder hangs),
the command nibble one of Table 2's five codes and the DAC nibble one of
the three the decoder names. As in the RTL case there is no device on the
bus: every ACK slot reads NACK and the outbox byte of each frame is 0x0F.
"""
import os
import tempfile

import test_judge_ltc26x7 as J

MESSAGE = [sorted(J.ADDR_TEXT),
           [(c << 4) | d for c in sorted(J.COMMANDS) for d in sorted(J.DACS)],
           range(256), range(256)]
N = 2                      # the RTL case sends two frames


def cycles(messages, clk_hz):
    """rtl_case()'s run length for that many frames."""
    return J.run_cycles(clk_hz, len(messages))


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced, then the outbox check
    test_ltc26x7_rtl_case makes after it."""
    frames = [tuple(m) for m in messages]
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS), frames, device=None)
    assert rig.out[0] == [0x0F] * len(frames), "outbox %s with no device on the bus" % rig.out[0]
