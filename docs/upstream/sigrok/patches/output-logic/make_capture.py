#!/usr/bin/env python3
"""Write expander_writes.vcd: two I2C writes (channels scl, sda;
timescale 1 us, SCL period 4 us).

1. PCA9571 at 0x25: write A5h (set the outputs).
2. TCA6408A at 0x20: write register 01h (output port) = 3Ch.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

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
    def start(self):
        self.set(sda=1); self.set(scl=1); self.set(sda=0); self.set(scl=0)
    def stop(self):
        self.set(sda=0); self.set(scl=1); self.set(sda=1, dt=2)
    def bit(self, v):
        self.set(sda=v); self.set(scl=1); self.set(dt=1); self.set(scl=0)
    def byte(self, v, ack=0):
        for i in range(7, -1, -1):
            self.bit((v >> i) & 1)
        self.bit(ack)
    def write(self, addr, data):
        self.set(dt=8)
        self.start()
        self.byte(addr << 1)
        for v in data:
            self.byte(v)
        self.stop()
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
            f.write('#%d\n' % (self.t + 8))

bus = I2C()
bus.write(0x25, [0xa5])
bus.write(0x20, [0x01, 0x3c])
bus.vcd(sys.argv[1] if len(sys.argv) > 1 else 'expander_writes.vcd')
