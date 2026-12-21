"""Fault case for fw/swd.s (docs/faults.md section 5): one read of DPIDR
from an SW-DP target model (tools/protomodels_swd.py) that is already in
SWD mode, SWDIO decoded by sigrok's `swd`. SWDIO is moved from uio0 to
uio4 with -D (keyerasm's predefined symbols win over the source's .equ),
because the fault rig passes its flipped copy out on uio0.
SPDX-License-Identifier: Apache-2.0"""
import os
import tempfile

import proto_judge as pj
from protomodels_swd import SwdTargetModel

FW = "swd.s"
SWDIO = 4                                   # uio4 here; uio0 in the firmware's header
PINS = {"swclk": 19, "swdio": SWDIO}        # uo3, uio4
STACK = ["swd:swclk=swclk:swdio=swdio"]
DPIDR = 0x2BA01477
XFER, RD_DPIDR = 0x02, 0xA5                 # the firmware's XFER command; the request byte (tools/test_fw_swd.py)
RTL_CLK_HZ = pj.CLOCKS[0]


class _Machine:
    """The view of a rig that SwdTargetModel expects (keyersim.Machine's
    pad(), ext_uio and cycle)."""

    def __init__(self, rig):
        self.rig = rig

    def pad(self):
        return sum(self.rig.level(p) << p for p in PINS.values())

    @property
    def cycle(self):
        return self.rig.cycle

    @property
    def ext_uio(self):
        return sum(self.rig.level(p) << p for p in range(8))

    @ext_uio.setter
    def ext_uio(self, v):
        self.rig.set_ext(SWDIO, (v >> SWDIO) & 1)


def rtl_case(clk_hz=RTL_CLK_HZ):
    half = 2 * ((clk_hz + 4 * 1_000_000 - 1) // (4 * 1_000_000))
    target = SwdTargetModel(swclk=PINS["swclk"], swdio=SWDIO, dpidr=DPIDR, selected=True,
                            setup=half - 5, hold=8, min_high=half, min_low=half)
    box = {}

    def model(rig):
        m = box.get("m")
        if m is None or m.rig is not rig:
            m = box["m"] = _Machine(rig)
        target.on_cycle(m)

    def check(rig):
        assert rig.out[0] == [1, 0x77, 0x14, 0xA0, 0x2B, 0], rig.out[0]     # ACK OK, DPIDR, no parity error
        assert len(target.transactions) == 1 and target.errors == [], (target.transactions, target.errors[:3])
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "swd.vcd"), PINS), STACK)
        got = [(a.row, a.text) for a in anns if a.pd.startswith("swd")]
        assert got == [("read", "IDCODE"), ("ack", "OK"), ("data", "0x%08x" % DPIDR)], got

    return dict(fw=FW, clk_hz=clk_hz, symbols={"SWDIO": SWDIO}, inbox=[XFER, RD_DPIDR], models=[model],
                cycles=4000, pins=dict(PINS), check=check)
