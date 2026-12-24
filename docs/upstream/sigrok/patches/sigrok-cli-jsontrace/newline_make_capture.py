#!/usr/bin/env python3
"""Write newline_mxc6225xu.vcd: an I2C read of MXC6225XU registers
00h-02h (XOUT 05h, YOUT FBh, STATUS 94h) at address 15h (channels scl,
sda; timescale 1 us, SCL period 4 us): START, 15h write, register 00h,
repeated START, 15h read, three bytes, STOP.

The mxc6225xu decoder's STATUS annotation is one text of five lines,
each ended by a newline character, so the JSON trace output gets a
newline inside a string.

Usage: python3 newline_make_capture.py [out.vcd]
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

ADDR = 0x15
data = [0x05, 0xfb, 0x94]
bus = I2C()
bus.set(dt=8)
bus.start(); bus.byte(ADDR << 1); bus.byte(0x00)
bus.start(); bus.byte((ADDR << 1) | 1)
for i, v in enumerate(data):
    bus.byte(v, ack=1 if i == len(data) - 1 else 0)
bus.stop()
bus.vcd(sys.argv[1] if len(sys.argv) > 1 else 'newline_mxc6225xu.vcd')
