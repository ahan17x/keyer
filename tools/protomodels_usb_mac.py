"""A stand-in for the Mac in the USB keyboard run's rehearsal (docs/BENCH.md
8.12): the usb_hid_keyboard judge's host (tools/judges/
test_judge_usb_hid_keyboard.py's HidHost, itself tools/protomodels_usb_host.py's
low-speed host) made to behave as the bench assumes a desktop host does,
on the golden model. It knows the line, USB's transactions and HID's boot
keyboard; it knows nothing of the firmware or of tools/bench_usb.py.

What it does, once attach() is called (the breakout plugged into the hub):
enumeration as the judge plays it (a bus reset, GET_DESCRIPTOR(device, 64)
at address 0, a second reset, SET_ADDRESS, the device and configuration
descriptors, DEVICE_QUALIFIER (STALLed), SET_CONFIGURATION), SET_IDLE and
GET_DESCRIPTOR(report); then for ever an IN to endpoint 1 every
`poll_cycles`, each DATA answered with ACK (the toggle must alternate:
"toggle" error otherwise), and the report read as a keyboard: a keycode
newly in the report is a key press (a to z, 1 to 0, Return, Space, -, .
from the HID Usage Tables 1.5, page 0x07, fetched 2026-12-23: 0x04 "a and
A" to 0x1D "z and Z", 0x1E "1 and !" to 0x27 "0 and )", 0x28 Return, 0x2C
Spacebar, 0x2D "-", 0x37 "."; Left Shift and Right Shift, modifier bits
1 and 5, the report descriptor's E0 to E7 as bits 0 to 7). Caps Lock
(0x39) toggles the stand-in's Caps Lock, and the next poll is followed by
SET_REPORT(Output) with the LED byte, bit 1 Caps Lock (HID 1.11 B.1, KH.18),
as the bench predicts the Mac does (unverified for macOS). Letters are
upper case when Shift or Caps Lock is on (not both), as a U.S. layout
types them.

What a real Mac does that this does not: its own enumeration order and
timing (10 ms resets and recovery here are the judge's 100 us and 200 us),
its polling interval (the bench's prediction is the endpoint's 10 ms;
here it is `poll_cycles`, shorter, so the rehearsal runs in minutes), key
repeat, the Keyboard Setup Assistant, and the layout.

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import protomodels_usb_host as uh  # noqa: E402
import test_judge_usb_hid_keyboard as J  # noqa: E402

VID, PID = 0x1209, 0x0001
CAPS = 0x39
SHIFTS = 0x22                       # Left Shift (E1) and Right Shift (E5): modifier bits 1 and 5


def char_of(kc, upper):
    if 0x04 <= kc <= 0x1D:
        c = chr(ord("a") + kc - 0x04)
        return c.upper() if upper else c
    if 0x1E <= kc <= 0x26:
        return str(kc - 0x1D)
    return {0x27: "0", 0x28: "\n", 0x2C: " ", 0x2D: "-", 0x37: "."}.get(kc, "<%02X>" % kc)


class MacHost(J.HidHost):
    """The host on D+ (uio4) and D- (uio5). on_cycle(m) as the judge's host;
    nothing happens on the bus until attach()."""

    def __init__(self, clk_hz, poll_cycles=None, seed=1):
        J.HidHost.__init__(self, clk_hz, seed=seed)
        self.poll_cycles = int(poll_cycles or clk_hz // 4000)       # 0.25 ms by default
        self.attached = False
        self.configured = False
        self.addr = J.ADDR
        self.caps = False
        self.text = []
        self.reports = []           # (cycle, PID name, report)
        self.prev = [0] * 8
        self.led_pending = None
        self.set_reports = []       # (LED byte, status)
        self.naks = 0
        self._last_toggle = None

    def attach(self):
        self.attached = True

        def script():
            steps = J.enumeration(64) + [J.ctl(J.ADDR, J.SET_IDLE, ("ok", b"")),
                                          J.ctl(J.ADDR, J.GET_REPORT_DESC, ("ok", J.REPORT_DESC))]
            for st in steps:
                ok = yield from self._step(st)
                if not ok:
                    self.aborted = st
                    return
            self.configured = True
            while True:
                t = yield from self._txn_in(self.addr, 1)
                if t.result in ("DATA0", "DATA1"):
                    if self._last_toggle == t.result:
                        self._err("toggle", "two %s in a row, both ACKed" % t.result)
                    self._last_toggle = t.result
                    self._report(list(t.data), t.result)
                elif t.result == "NAK":
                    self.naks += 1
                if self.led_pending is not None:
                    led, self.led_pending = self.led_pending, None
                    c = uh.Control(self.addr, J.SET_REPORT_OUT)
                    yield from self._control_out(c, [led])
                    self.set_reports.append((led, c.status))
                yield from self._wait(self.poll_cycles)
        self._queue(script())

    def _report(self, r, pid):
        self.reports.append((self.cycle, pid, r))
        new = [k for k in r[2:8] if k and k not in self.prev[2:8]]
        for kc in new:
            if kc == CAPS:
                self.caps = not self.caps
                self.led_pending = 0x02 if self.caps else 0x00
            else:
                self.text.append(char_of(kc, bool(r[0] & SHIFTS) != self.caps))
        self.prev = r

    def typed(self):
        return "".join(self.text)

    def ioreg(self):
        """What `ioreg -p IOUSB -l -w0` might list (an imitation, for the
        rehearsal's parser: the root, a made-up other device that must not
        be saved, and the keyboard once it is configured)."""
        out = ["+-o Root  <class IORegistryEntry, id 0x100000100, retain 30>",
               "  | {", '  |   "IOKitBuildVersion" = "(rehearsal stand-in)"', "  | }", "  | ",
               "  +-o (rehearsal stand-in) OtherDevice@01100000  <class IOUSBHostDevice, id 0x100000999>",
               "  |   {", '  |     "idProduct" = 4660', '  |     "idVendor" = 4617', '  |     "USB Address" = 1',
               "  |   }", "  |   "]
        if self.configured:
            out += ["  +-o (rehearsal stand-in) Device@01200000  <class IOUSBHostDevice, id 0x100000abc>",
                    "      {", '        "idProduct" = %d' % PID, '        "idVendor" = %d' % VID,
                    '        "USB Address" = %d' % self.addr, '        "Device Speed" = 0', "      }", "      "]
        return "\n".join(out) + "\n"


class PadView:
    """The pads of the rehearsal's chip as the host model sees them: the
    evening's cycle count, a pad() computed from the host's own drive this
    cycle, and an ext_uio that changes D+ and D- only."""

    def __init__(self, ev, dp=J.DP, dm=J.DM):
        self.ev = ev
        self.mask = (1 << dp) | (1 << dm)

    @property
    def cycle(self):
        return self.ev.cycles

    @property
    def ext_uio(self):
        return self.ev.m.ext_uio

    @ext_uio.setter
    def ext_uio(self, v):
        m = self.ev.m
        m.ext_uio = (m.ext_uio & ~self.mask & 0xFF) | (v & self.mask)

    def pad(self):
        m = self.ev.m
        uo, out, oe = m._last_pads
        return ((out & oe) | (m.ext_uio & ~oe)) & 0xFF
