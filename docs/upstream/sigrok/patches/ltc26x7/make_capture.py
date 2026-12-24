#!/usr/bin/env python3
"""Write I2C captures for the ltc26x7 decoder (channels scl, sda;
timescale 1 us, SCL period 4 us). Every byte is ACKed.

ltc26x7_general_call.vcd  general call 00h, data 06h; then a write to the
                          LTC2607 at 10h: 30 80 00 (Write and Power Up
                          DAC A, code 8000h).
ltc26x7_reserved.vcd      write to 10h with the reserved command 0010b:
                          20 80 00; then 30 80 00 as above.
ltc26x7_mix.vcd           the test case: 30 80 00 to 10h, a write to 08h
                          (bits 6:4 zero) 00, the reserved 20 80 00 to
                          10h, then 31 40 00 to 10h (DAC B).

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

class I2C:
    """Bit-level I2C master (open-drain lines scl, sda), 1 us steps,
    SCL period 4 us. Writes a VCD with scl, sda."""
    def __init__(self):
        self.t = 0
        self.ev = [(0, 1, 1)]
        self.scl = self.sda = 1
        self.set(dt=4)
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
        self.set(sda=0); self.set(scl=1); self.set(sda=1, dt=2); self.set(dt=8)
    def bit(self, v):
        self.set(sda=v); self.set(scl=1); self.set(dt=1); self.set(scl=0)
    def byte(self, v, ack=0):
        for i in range(7, -1, -1):
            self.bit((v >> i) & 1)
        self.bit(ack)
    def write(self, addr, data, stop=True):
        """Write transaction to a 7-bit address; the slave ACKs every byte."""
        self.start()
        self.byte(addr << 1)
        for v in data:
            self.byte(v)
        if stop:
            self.stop()
    def read(self, addr, n, data, start=True):
        """Read n bytes (values from data); the master NACKs the last one."""
        if start:
            self.start()
        self.byte((addr << 1) | 1)
        for i in range(n):
            self.byte(data[i], ack=1 if i == n - 1 else 0)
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
            f.write('#%d\n' % (self.t + 4))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
b = I2C(); b.write(0x00, [0x06]); b.write(0x10, [0x30, 0x80, 0x00])
b.vcd(os.path.join(out, 'ltc26x7_general_call.vcd'))
b = I2C(); b.write(0x10, [0x20, 0x80, 0x00]); b.write(0x10, [0x30, 0x80, 0x00])
b.vcd(os.path.join(out, 'ltc26x7_reserved.vcd'))
b = I2C()
b.write(0x10, [0x30, 0x80, 0x00])
b.write(0x08, [0x00])
b.write(0x10, [0x20, 0x80, 0x00])
b.write(0x10, [0x31, 0x40, 0x00])
b.vcd(os.path.join(out, 'ltc26x7_mix.vcd'))
