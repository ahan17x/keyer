#!/usr/bin/env python3
"""Write two I2C captures of an EDID read at 0x50 (channels scl, sda).

edid_block0.vcd: write offset 0, repeated START, read 128 bytes: a base
    EDID 1.3 block, no extension (byte 7Eh = 0).
edid_256.vcd: the same base block with byte 7Eh = 1, then a CEA-861
    extension block (tag 02h, one video data block, one DTD), all 256
    bytes read in one transfer after the offset write of 0.

The chromaticity bytes (19h-22h) encode the sRGB primaries and D65 white,
rounded to 10 bits: R (655, 338), G (307, 614), B (154, 61), W (320, 337).
Timescale 1 us, one SCL period 4 us.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

def chroma(points):
    """points: [(x, y)] for R, G, B, W as 10-bit ints -> 10 bytes."""
    lo = []
    for pair in (points[0:2], points[2:4]):
        b = 0
        for (x, y) in pair:
            b = (b << 4) | ((x & 3) << 2) | (y & 3)
        lo.append(b)
    hi = []
    for (x, y) in points:
        hi += [x >> 2, y >> 2]
    return lo + hi

def base_block(n_ext):
    b = [0x00, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x00]
    b += [0x2e, 0x21]                    # PNP ID 'KQA'
    b += [0x34, 0x12]                    # product 0x1234
    b += [0x01, 0x00, 0x00, 0x00]        # serial 1
    b += [52, 2026 - 1990]               # week 52, 2026
    b += [1, 3]                          # EDID 1.3
    b += [0x80, 52, 29, 120, 0x0e]       # digital, 52x29 cm, gamma 2.20,
                                         # RGB, sRGB, preferred timing
    b += chroma([(655, 338), (307, 614), (154, 61), (320, 337)])
    b += [0x21, 0x08, 0x00]              # established timings
    b += [0x01, 0x01] * 8                # no standard timings
    # DTD 1920x1080@60
    b += [0x02, 0x3a, 0x80, 0x18, 0x71, 0x38, 0x2d, 0x40, 0x58, 0x2c,
          0x45, 0x00, 0x0f, 0x28, 0x21, 0x00, 0x00, 0x1e]
    name = b'KEYER QA\n'
    b += [0, 0, 0, 0xfc, 0] + list(name + b' ' * (13 - len(name)))
    b += [0, 0, 0, 0xfd, 0, 0x38, 0x4c, 0x1e, 0x53, 0x11, 0x00, 0x0a] + [0x20] * 6
    b += [0, 0, 0, 0x10, 0] + [0] * 13
    b += [n_ext]
    b += [(-sum(b)) & 0xff]
    assert len(b) == 128
    return b

def cea_block():
    b = [0x02, 0x03, 0x07, 0x01]         # tag, rev 3, DTDs at 7, 1 DTD
    b += [0x42, 0x90, 0x04]              # video data block: VIC 16 native, 4
    # DTD 1280x720@60
    b += [0x01, 0x1d, 0x00, 0x72, 0x51, 0xd0, 0x1e, 0x20, 0x6e, 0x28,
          0x55, 0x00, 0x0f, 0x28, 0x21, 0x00, 0x00, 0x1e]
    b += [0] * (127 - len(b))
    b += [(-sum(b)) & 0xff]
    assert len(b) == 128
    return b

class I2C:
    def __init__(self):
        self.t = 0
        self.ev = [(0, 1, 1)]
        self.scl = self.sda = 1
    def set(self, scl=None, sda=None, dt=1):
        self.t += dt
        if scl is not None:
            self.scl = scl
        if sda is not None:
            self.sda = sda
        self.ev.append((self.t, self.scl, self.sda))
    def start(self):                     # also a repeated START
        self.set(sda=1); self.set(scl=1); self.set(sda=0); self.set(scl=0)
    def stop(self):
        self.set(sda=0); self.set(scl=1); self.set(sda=1, dt=2)
    def bit(self, v):
        self.set(sda=v); self.set(scl=1); self.set(dt=1); self.set(scl=0)
    def byte(self, v, ack=0):
        for i in range(7, -1, -1):
            self.bit((v >> i) & 1)
        self.bit(ack)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module i2c $end\n'
                    '$var wire 1 ! scl $end\n$var wire 1 " sda $end\n'
                    '$upscope $end\n$enddefinitions $end\n')
            last = (None, None)
            for (t, scl, sda) in self.ev:
                if (scl, sda) == last:
                    continue
                f.write('#%d\n' % t)
                if scl != last[0]:
                    f.write('%d!\n' % scl)
                if sda != last[1]:
                    f.write('%d"\n' % sda)
                last = (scl, sda)
            f.write('#%d\n' % (self.t + 4))

def edid_read(data):
    bus = I2C()
    bus.set(dt=4)
    bus.start(); bus.byte(0xa0); bus.byte(0x00)
    bus.start(); bus.byte(0xa1)
    for i, v in enumerate(data):
        bus.byte(v, ack=1 if i == len(data) - 1 else 0)
    bus.stop()
    return bus

out = sys.argv[1] if len(sys.argv) > 1 else '.'
edid_read(base_block(0)).vcd(os.path.join(out, 'edid_block0.vcd'))
edid_read(base_block(1) + cea_block()).vcd(os.path.join(out, 'edid_256.vcd'))
