#!/usr/bin/env python3
"""Write enc28j60_unimplemented.vcd (SPI mode 0; channels clk, mosi,
miso, cs). Each command is one CS# frame; MISO answers 00h.

Opcodes as in the decoder's OPCODE_HANDLERS: RCR 000a aaaa,
BFS 100a aaaa, BFC 101a aaaa; ECON1 is register 1Fh (BSEL1:0 = bits 1:0).

1. BFC ECON1 03h   (select bank 0)
2. RCR 18h         (bank 0, an unimplemented register in lists.py)
3. RCR 1Ah         (bank 0, 'Reserved' in lists.py)
4. BFS ECON1 03h   (select bank 3)
5. RCR 0Bh         (bank 3, unimplemented)
6. RCR 16h         (bank 3, 'Reserved')

Usage: python3 make_capture.py [out.vcd]
"""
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

s = Spi()
for f in ([0xbf, 0x03], [0x18, 0x00], [0x1a, 0x00],
          [0x9f, 0x03], [0x0b, 0x00], [0x16, 0x00]):
    s.frame(f, [0x00] * len(f))
s.vcd(sys.argv[1] if len(sys.argv) > 1 else 'enc28j60_unimplemented.vcd')
