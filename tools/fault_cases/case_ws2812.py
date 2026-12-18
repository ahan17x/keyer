"""Fault case for fw/ws2812.s (docs/faults.md section 5): two LEDs, the
line decoded by sigrok's `rgb_led_ws281x` (GRB on the wire, the default).
SPDX-License-Identifier: Apache-2.0"""
import os
import tempfile

import proto_judge as pj

FW = "ws2812.s"
PINS = {"din": 18}                                         # uo2 (the firmware's header)
STACK = ["rgb_led_ws281x:din=din"]
GRB = [0x12, 0xC4, 0x5A, 0x81, 0x3E, 0xA7]                 # two LEDs, green red blue each
RTL_CLK_HZ = pj.CLOCKS[0]


def rtl_case(clk_hz=RTL_CLK_HZ):
    want = ["#%02x%02x%02x" % (GRB[i + 1], GRB[i], GRB[i + 2]) for i in range(0, len(GRB), 3)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "ws.vcd"), PINS), STACK)
        bad = [a for a in anns if "arning" in a.row]
        assert not bad, bad[:3]
        got = pj.texts(anns, "RGB values", "rgb_led_ws281x")
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    # start-up reset wait (60 us), 48 bits of 1.25 us, the latch (60 us)
    cycles = int(clk_hz * (60e-6 + 48 * 1.25e-6 + 80e-6))
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[len(GRB), 0] + GRB, models=[],
                cycles=cycles, pins=dict(PINS), check=check)
