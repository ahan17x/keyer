#!/usr/bin/env python3
"""Write mlx90614_read_word.vcd: SMBus traffic to an MLX90614 at 0x5A
(channels scl, sda; timescale 1 us, one SCL period 4 us).

Two transactions, separated by STOP:
  1. The SMBus read word of RAM 07h (Tobj1), as the device answers it:
     START B4 07 Sr B5, then the device sends D2 3A (0x3AD2 = 301.16 K)
     and the PEC 30, NACKed by the master. (The bytes of the data sheet's
     read-word example, FACTS_PROTOCOLS UP13.)
  2. The form the decoder was written for (as in the sigrok-dumps
     melexis_mlx90614 captures): START 00 07 Sr 00, then the bytes
     D0 3A 30 (0x3AD0 = 301.12 K) on the write side.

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
    def start(self):                     # also a repeated START
        self.set(sda=1); self.set(scl=1); self.set(sda=0); self.set(scl=0)
    def stop(self):
        self.set(sda=0); self.set(scl=1); self.set(sda=1, dt=2); self.set(dt=20)
    def bit(self, v):
        self.set(sda=v); self.set(scl=1); self.set(dt=1); self.set(scl=0)
    def byte(self, v, ack=0):
        for i in range(7, -1, -1):
            self.bit((v >> i) & 1)
        self.bit(ack)
    def read(self, data):
        for i, v in enumerate(data):
            self.byte(v, ack=1 if i == len(data) - 1 else 0)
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

b = I2C()
b.set(dt=4)
b.start(); b.byte(0xb4); b.byte(0x07); b.start(); b.byte(0xb5)
b.read([0xd2, 0x3a, 0x30]); b.stop()
b.start(); b.byte(0x00); b.byte(0x07); b.start(); b.byte(0x00)
b.byte(0xd0); b.byte(0x3a); b.byte(0x30, ack=1); b.stop()
b.vcd(sys.argv[1] if len(sys.argv) > 1 else 'mlx90614_read_word.vcd')
