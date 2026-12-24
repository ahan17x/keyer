#!/usr/bin/env python3
"""Write ADXL345 SPI captures (SPI mode 3; channels cs, clk, mosi, miso;
timescale 1 us, SCK period 2 us).

Each transaction is one CS# frame: the command byte (bit 7 = read,
bit 6 = multiple bytes, bits 5:0 the register), then the data bytes,
with MOSI 00h and the device's bytes on MISO.

adxl345_x0_then_y1.vcd  read DATAX0 (32h) = 34h; then, in a second
                        frame, read DATAY1 (35h) = 56h.
adxl345_axes.vcd        the test case: a burst read from 32h
                        (34 12 78 56 BC 0A); read DATAX0 = 34h alone;
                        read DATAY1 = 56h alone; a burst read from 33h
                        (12 78 56).

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

class Spi:
    def __init__(self):
        self.t = 0
        self.lines = ['#0\n1!\n1"\n0#\n1$\n']
        self.state = {'!': 1, '"': 1, '#': 0, '$': 1}   # cs, clk, mosi, miso
    def set(self, dt, **kv):
        self.t += dt
        names = {'cs': '!', 'clk': '"', 'mosi': '#', 'miso': '$'}
        ch = []
        for k, v in kv.items():
            if self.state[names[k]] != v:
                self.state[names[k]] = v
                ch.append('%d%s' % (v, names[k]))
        if ch:
            self.lines.append('#%d\n%s\n' % (self.t, '\n'.join(ch)))
    def frame(self, mosi, miso):
        self.set(4, cs=0)
        for mo, mi in zip(mosi, miso):
            for i in range(7, -1, -1):
                # Mode 3: change data on the falling edge, sample on rising.
                self.set(1, clk=0, mosi=(mo >> i) & 1, miso=(mi >> i) & 1)
                self.set(1, clk=1)
        self.set(2, cs=1, mosi=0, miso=1)
        self.set(4)
    def read(self, reg, data):
        mb = 0x40 if len(data) > 1 else 0
        self.frame([0x80 | mb | reg] + [0] * len(data), [0xff] + data)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module spi $end\n'
                    '$var wire 1 ! cs $end\n$var wire 1 " clk $end\n'
                    '$var wire 1 # mosi $end\n$var wire 1 $ miso $end\n'
                    '$upscope $end\n$enddefinitions $end\n')
            f.write(''.join(self.lines))
            f.write('#%d\n' % (self.t + 4))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
s = Spi(); s.read(0x32, [0x34]); s.read(0x35, [0x56])
s.vcd(os.path.join(out, 'adxl345_x0_then_y1.vcd'))
s = Spi()
s.read(0x32, [0x34, 0x12, 0x78, 0x56, 0xbc, 0x0a])
s.read(0x32, [0x34])
s.read(0x35, [0x56])
s.read(0x33, [0x12, 0x78, 0x56])
s.vcd(os.path.join(out, 'adxl345_axes.vcd'))
