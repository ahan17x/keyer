"""Case file of `rgb_led_spi` (docs/LEARN.md 6), written from tools/judges/test_judge_rgb_led_spi.py.

One message is one frame as the host asks for it, ten inbox bytes: the LED
count, which keeps the RTL case's value (3), then red, green and blue of
each of the three LEDs, any value. The RTL case sends one frame; N = 1.
"""
import os
import tempfile

import test_judge_rgb_led_spi as J

_LEDS = J.RTL_MSG[0]
MESSAGE = [[_LEDS]] + [range(256)] * (3 * _LEDS)
N = 1                      # the RTL case sends one frame


def cycles(messages, clk_hz):
    """rtl_case()'s run length: the start allowance, every LED at the slowest
    allowed phases, the RTL tail after the last frame (and the judge's
    frame tail, the latch, after every frame before it)."""
    ns = J.START_NS + sum(m[0] * J.LED_NS for m in messages) + (len(messages) - 1) * J.FRAME_TAIL_NS + J.RTL_TAIL_NS
    return int(round(ns * clk_hz / 1e9))


def judge(rig, messages):
    """rtl_case()'s check with the frame replaced (test_rgb_led_spi_rtl_case
    adds no other check)."""
    want = J.colours([bytes(m[1:]) for m in messages])
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        got, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
