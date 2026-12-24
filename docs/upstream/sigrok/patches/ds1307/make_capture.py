#!/usr/bin/env python3
"""Write ds1307_pointer_read.vcd: I2C traffic to a DS1307 at 0x68
(channels scl, sda; timescale 1 us, one SCL period 4 us).

Four transactions, separated by STOP (days of week as the decoder
names them, 1 = Sunday):
  1. START D0 00 STOP                    set the register pointer only
  2. START D1 <7 bytes, last NACK> STOP  read 00h-06h from the pointer:
                                         Thursday 24.12.2026 13:07:42
                                         (BCD 42 07 13 05 24 12 26)
  3. START D0 00 <7 bytes> STOP          set Friday 25.12.2026 08:00:00
                                         (BCD 00 00 08 06 25 12 26)
  4. START D0 00 Sr D1 <7 bytes> STOP    read 00h-06h in one transfer
                                         (Friday 25.12.2026 08:00:05)

Usage: python3 make_capture.py [out.vcd]
"""
import sys

TIME = [0x42, 0x07, 0x13, 0x05, 0x24, 0x12, 0x26]
SET = [0x00, 0x00, 0x08, 0x06, 0x25, 0x12, 0x26]
LATER = [0x05] + SET[1:]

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
b.start(); b.byte(0xd0); b.byte(0x00); b.stop()
b.start(); b.byte(0xd1); b.read(TIME); b.stop()
b.start(); b.byte(0xd0); b.byte(0x00)
for v in SET:
    b.byte(v)
b.stop()
b.start(); b.byte(0xd0); b.byte(0x00); b.start(); b.byte(0xd1); b.read(LATER); b.stop()
b.vcd(sys.argv[1] if len(sys.argv) > 1 else 'ds1307_pointer_read.vcd')
