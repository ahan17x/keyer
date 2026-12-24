#!/usr/bin/env python3
"""Write two XFP captures (I2C, channels scl, sda; timescale 1 us, SCL
period 4 us): an offset write of 00h to 0x50, a repeated START and a
read of lower-memory bytes 00h to 3Bh.

Byte 00h = 06h (XFP), temperature high alarm (02h-03h) = 4600h (70.0 C),
VPS (3Ah-3Bh) = 0102h, every other byte 0, except:

xfp_aux_zero.vcd   nothing else.
xfp_aux_set.vcd    AUX 1 high alarm (2Ah-2Bh) = 1234h and AUX 2 low
                   warning (38h-39h) = 0010h.

Usage: python3 make_capture.py [outdir]
"""
import os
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

def read(bus, addr, offset, data):
    bus.set(dt=8)
    bus.start(); bus.byte(addr << 1); bus.byte(offset)
    bus.start(); bus.byte((addr << 1) | 1)
    for i, v in enumerate(data):
        bus.byte(v, ack=1 if i == len(data) - 1 else 0)
    bus.stop()

def lower_memory(aux):
    m = [0] * 0x3c
    m[0x00] = 0x06
    m[0x02], m[0x03] = 0x46, 0x00
    m[0x3a], m[0x3b] = 0x01, 0x02
    if aux:
        m[0x2a], m[0x2b] = 0x12, 0x34
        m[0x38], m[0x39] = 0x00, 0x10
    return m

out = sys.argv[1] if len(sys.argv) > 1 else '.'
for name, aux in (('xfp_aux_zero.vcd', False), ('xfp_aux_set.vcd', True)):
    bus = I2C()
    read(bus, 0x50, 0x00, lower_memory(aux))
    bus.vcd(os.path.join(out, name))
