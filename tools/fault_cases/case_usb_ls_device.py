"""Fault case for fw/usb_ls_device.s (docs/faults.md section 5): a bus
reset (compressed, as tools/test_fw_usb_ls_device.py) and one
GET_DESCRIPTOR(device, 8) at address 0 from the USB low-speed host model
(tools/protomodels_usb_host.py), D+ and D- decoded by sigrok's
`usb_signalling` and `usb_packet`. The pair moves from pair 0 (uio0, uio1)
to pair 2 (uio4, uio5) with -D (DP, DM and the SERCFG byte USBCFG; keyerasm's
predefined symbols win over the source's .equ), because the fault rig passes
its flipped copies out on uio0 and uio1.
SPDX-License-Identifier: Apache-2.0"""
import os
import tempfile

import proto_judge as pj
import protomodels_usb_host as usb

FW = "usb_ls_device.s"
DP, DM = 4, 5                               # pair 2 here; pair 0 in the firmware's header
USBCFG = 0x35 | 2 << 6                      # the header's 0x35 (NRZI, stuffing, CRC-16, receiver, PID outside) on pair 2
PINS = {"dp": DP, "dm": DM}
STACK = ["usb_signalling:dp=dp:dm=dm:signalling=low-speed", "usb_packet:signalling=low-speed"]
RST, REC = 64, 16                           # compressed bus reset and recovery, bit times (the firmware test's)
LENGTH = 8
RTL_CLK_HZ = pj.CLOCKS[0]


class _Machine:
    """The view of a rig that UsbLsHost expects (keyersim.Machine's pad(),
    ext_uio and cycle)."""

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
        for p in PINS.values():
            self.rig.set_ext(p, (v >> p) & 1)


def rtl_case(clk_hz=RTL_CLK_HZ):
    host = usb.UsbLsHost(bit_cycles=clk_hz / usb.BIT_RATE, dp=DP, dm=DM, seed=1)
    host.reset(RST, REC)
    ctl = host.get_descriptor(0, usb.DESC_DEVICE, LENGTH)
    box = {}

    def model(rig):
        m = box.get("m")
        if m is None or m.rig is not rig:
            m = box["m"] = _Machine(rig)
        host.on_cycle(m)

    def check(rig):
        assert host.errors == [], host.errors[:3]
        assert ctl.done and len(ctl.data) == LENGTH and ctl.data[:2] == [18, usb.DESC_DEVICE], (ctl.done, ctl.data)
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "usb.vcd"), PINS), STACK)
        bad = [(a.pd, a.row, a.text) for a in anns if "rror" in a.text or "rror" in a.row]
        assert not bad, bad[:3]
        pids = [a.text for a in anns if a.pd.startswith("usb_packet") and a.row == "Packet fields"
                and a.text.startswith("PID: ")]
        assert pids[:4] == ["PID: SETUP", "PID: DATA0", "PID: ACK", "PID: IN"], pids
        assert "PID: DATA1" in pids, pids

    return dict(fw=FW, clk_hz=clk_hz, symbols={"DP": DP, "DM": DM, "USBCFG": USBCFG}, inbox=[], models=[model],
                cycles=60000, pins=dict(PINS), check=check)
