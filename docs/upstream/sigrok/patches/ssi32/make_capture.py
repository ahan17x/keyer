#!/usr/bin/env python3
"""Write SSI32 captures (SPI mode 0; channels clk, mosi, miso, cs, or
clk, mosi, cs for the MOSI-only ones).

Each message is one CS# frame: a 64-byte CTRL message (CTRL, LUN, SIZE,
CRC, then data, padded with 00h) or a 4-byte ACK message (first byte with
bit 7 set). The CRC byte is a fixed 5Ah (the decoder does not check it).

ssi32_ctrl.vcd        CTRL 21h LUN 03h SIZE 8 on MOSI, reply SIZE 0 on MISO.
ssi32_mosi_only.vcd   The same MOSI bytes, no MISO channel.
ssi32_size61.vcd      CTRL with SIZE 61 (3Dh) on MOSI: 1 more than fits.
ssi32_mix.vcd         The test case (with MISO): the CTRL of
                      ssi32_ctrl.vcd, an ACK 81h (reply 82h), a CTRL with
                      SIZE 61 on MOSI, a CTRL whose reply has SIZE FFh.
ssi32_mix_mosi_only.vcd  The same MOSI bytes as ssi32_mix.vcd, no MISO.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

class Spi:
    """SPI mode 0 writer; channels clk, mosi, miso, cs (0..3 in the .sr).
    Timescale 1 us, SCK period 2 us."""
    def __init__(self, with_miso=True):
        self.t = 0
        self.with_miso = with_miso
        self.names = {'clk': '!', 'mosi': '"', 'miso': '#', 'cs': '$'}
        if not with_miso:
            del self.names['miso']
        self.state = {k: (0 if k == 'clk' else 1) for k in self.names}
        self.lines = ['#0\n' + ''.join('%d%s\n' % (self.state[k], c)
                                       for k, c in self.names.items())]
    def set(self, dt, **kv):
        self.t += dt
        ch = []
        for k, v in kv.items():
            if k in self.names and self.state[k] != v:
                self.state[k] = v
                ch.append('%d%s' % (v, self.names[k]))
        if ch:
            self.lines.append('#%d\n%s\n' % (self.t, '\n'.join(ch)))
    def frame(self, mosi, miso=None):
        miso = miso if miso is not None else [0xff] * len(mosi)
        self.set(4, cs=0)
        for mo, mi in zip(mosi, miso):
            for i in range(7, -1, -1):
                self.set(1, mosi=(mo >> i) & 1, miso=(mi >> i) & 1)
                self.set(1, clk=1)
                self.set(1, clk=0)
        self.set(2, cs=1, mosi=1, miso=1)
        self.set(4)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module spi $end\n')
            for k, c in self.names.items():
                f.write('$var wire 1 %s %s $end\n' % (c, k))
            f.write('$upscope $end\n$enddefinitions $end\n')
            f.write(''.join(self.lines))
            f.write('#%d\n' % (self.t + 4))

def ctrl(ctl, lun, size, data):
    m = [ctl, lun, size, 0x5a] + data
    return m + [0] * (64 - len(m))

TX8 = ctrl(0x21, 0x03, 8, [0x10, 0x20, 0x30, 0x40, 0x50, 0x60, 0x70, 0x80])
RX0 = ctrl(0x21, 0x03, 0, [])
ACK_TX, ACK_RX = [0x81, 0, 0, 0], [0x82, 0, 0, 0]
TX61 = ctrl(0x22, 0x03, 61, list(range(1, 61)))
TX2 = ctrl(0x23, 0x03, 2, [0xaa, 0x55])
RXFF = ctrl(0x23, 0x03, 0xff, [0x11] * 60)

def capture(msgs, name, with_miso=True):
    s = Spi(with_miso)
    for mo, mi in msgs:
        s.frame(mo, mi)
    s.vcd(os.path.join(out, name))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
capture([(TX8, RX0)], 'ssi32_ctrl.vcd')
capture([(TX8, RX0)], 'ssi32_mosi_only.vcd', with_miso=False)
capture([(TX61, RX0)], 'ssi32_size61.vcd')
mix = [(TX8, RX0), (ACK_TX, ACK_RX), (TX61, RX0), (TX2, RXFF)]
capture(mix, 'ssi32_mix.vcd')
capture(mix, 'ssi32_mix_mosi_only.vcd', with_miso=False)
