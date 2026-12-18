"""Fault case for fw/spi_master.s (docs/faults.md section 5): one frame of
four bytes, MOSI decoded by sigrok's `spi`. SPDX-License-Identifier: Apache-2.0"""
import os
import tempfile

import proto_judge as pj

FW = "spi_master.s"
PINS = {"sck": 19, "mosi": 20, "cs": 21, "miso": 12}      # uo3, uo4, uo5, ui4 (the firmware's header)
STACK = ["spi:clk=sck:mosi=mosi:cs=cs:cpol=0:cpha=0:bitorder=msb-first:wordsize=8"]
DATA = [0x9A, 0x5C, 0x31, 0xE7]
RTL_CLK_HZ = pj.CLOCKS[0]


def rtl_case(clk_hz=RTL_CLK_HZ):
    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "spi.vcd"), {k: PINS[k] for k in ("sck", "mosi", "cs")}), STACK)
        bad = [a for a in anns if "arning" in a.row]
        assert not bad, bad[:3]
        got = [int(t, 16) for t in pj.texts(anns, "MOSI data", "spi")]
        assert got == DATA, "sent %s, sigrok read %s" % (["%02X" % b for b in DATA], ["%02X" % b for b in got])

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[len(DATA)] + DATA, models=[],
                cycles=6000, pins=dict(PINS), check=check)
