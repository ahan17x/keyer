#!/usr/bin/env python3
"""Write AM2302-style single-wire captures (one channel, sda; timescale
1 us; the line idles high).

Per frame: host low 1000 us, high 30 us; sensor low 80 us, high 80 us;
40 bits, each low 50 us then high 26 us (0) or 70 us (1), MSB first;
then low 50 us and release. Frame bytes: 02 58 (60.0 %), 00 E1
(22.5 C), checksum 3B. Frames are 3 ms apart.

am230x_bad_bit.vcd        one frame in which bit 18 (in the third byte)
                          is high for 50 us, which fits neither window.
am230x_good_bad_good.vcd  a good frame, the bad frame, a good frame.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

FRAME = [0x02, 0x58, 0x00, 0xe1, 0x3b]

class Line:
    def __init__(self):
        self.t = 0
        self.level = 1
        self.edges = [(0, 1)]
    def drive(self, v, dt):
        if v != self.level:
            self.edges.append((self.t, v))
            self.level = v
        self.t += dt
    def frame(self, bad_bit=None):
        self.drive(1, 3000)
        self.drive(0, 1000); self.drive(1, 30)
        self.drive(0, 80); self.drive(1, 80)
        n = 0
        for b in FRAME:
            for i in range(7, -1, -1):
                high = 70 if (b >> i) & 1 else 26
                if n == bad_bit:
                    high = 50
                self.drive(0, 50); self.drive(1, high)
                n += 1
        self.drive(0, 50); self.drive(1, 3000)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module dht $end\n'
                    '$var wire 1 ! sda $end\n$upscope $end\n$enddefinitions $end\n')
            for (t, v) in self.edges:
                f.write('#%d\n%d!\n' % (t, v))
            f.write('#%d\n' % self.t)

out = sys.argv[1] if len(sys.argv) > 1 else '.'
l = Line(); l.frame(bad_bit=18); l.vcd(os.path.join(out, 'am230x_bad_bit.vcd'))
l = Line(); l.frame(); l.frame(bad_bit=18); l.frame()
l.vcd(os.path.join(out, 'am230x_good_bad_good.vcd'))
