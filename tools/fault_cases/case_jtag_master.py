"""Fault case for fw/jtag_master.s (docs/faults.md section 5): a TAP reset,
a 5-bit IR scan and a 32-bit DR scan, TDI decoded by sigrok's `jtag`.
SPDX-License-Identifier: Apache-2.0"""
import os
import tempfile

import proto_judge as pj

FW = "jtag_master.s"
PINS = {"tck": 19, "tms": 20, "tdi": 21, "tdo": 12}        # uo3, uo4, uo5, ui4 (the firmware's header)
STACK = ["jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo"]
IR = (5, [0x1E])
DR = (32, [0x78, 0x56, 0x34, 0x12])
RTL_CLK_HZ = pj.CLOCKS[0]


def bitstring(n, bs):
    """jtag's TDI bitstring text: bits last-shifted first."""
    v = 0
    for i, b in enumerate(bs):
        v |= b << (8 * i)
    v &= (1 << n) - 1
    return format(v, "0%db" % n)


def rtl_case(clk_hz=RTL_CLK_HZ):
    # each scan with the register it went to (QA F25: a wrong TMS level turns the data
    # scan into an instruction scan with the same bits)
    want = ["IR " + bitstring(*IR), "DR " + bitstring(*DR)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "jtag.vcd"), PINS), STACK)
        bad = [a for a in anns if "arning" in a.row]
        assert not bad, bad[:3]
        got = [t.split(" ", 1)[0] + " " + t.split(": ", 1)[1].split(" ", 1)[0]
               for t in pj.texts(anns, "Bitstrings (TDI)", "jtag")]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    inbox = [0x01, 0x03, IR[0]] + IR[1] + [0x02, DR[0]] + DR[1]
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox, models=[],
                cycles=20000, pins=dict(PINS), check=check)
