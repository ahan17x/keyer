#!/usr/bin/env python3
"""Write RFM12 command captures (SPI mode 0; channels clk, mosi, miso, cs).

Each 16-bit command is one CS# frame, MISO idle high.

rfm12_frequency.vcd  Frequency Setting A680h (F = 680h, the power-on value).
rfm12_synchron.vcd   Synchron Pattern CED4h.
rfm12_init.vcd       The test case: Configuration 80D7h, Frequency A640h,
                     Synchron Pattern CED4h (sp still 0: two-byte pattern),
                     FIFO and Reset Mode CA89h (sp = 1: one-byte pattern),
                     Synchron Pattern CE2Bh, Frequency A7D0h.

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

def capture(cmds, name):
    s = Spi()
    for c in cmds:
        s.frame([c >> 8, c & 0xff])
    s.vcd(os.path.join(out, name))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
capture([0xa680], 'rfm12_frequency.vcd')
capture([0xced4], 'rfm12_synchron.vcd')
capture([0x80d7, 0xa640, 0xced4, 0xca89, 0xce2b, 0xa7d0], 'rfm12_init.vcd')
