#!/usr/bin/env python3
"""Write I2C captures for the rtc8564 decoder (channels scl, sda;
timescale 1 us, SCL period 4 us). The RTC is at 51h. Every byte is ACKed.

rtc8564_past_0f.vcd       write to 51h from register 0Eh: 00 00 00 (the
                          third byte is past register 0Fh).
rtc8564_other_device.vcd  write to 50h (not the RTC): register 02h, 59h.
rtc8564_mix.vcd           the test case: a write to 50h (02h, 59h); a
                          write to 51h of registers 02h-08h (30 45 13 24
                          04 12 26: 2026-12-24 13:45:30, weekday 4); a
                          read of 51h from 02h (7 bytes, the same); a
                          write to 51h from 0Eh (00 00 00); a read of 51h
                          from 0Fh (2 bytes: 00 08); a read from 50h.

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

def reg_read(b, addr, reg, data):
    b.write(addr, [reg], stop=False)
    b.start()
    b.read(addr, len(data), data, start=False)

TIME = [0x30, 0x45, 0x13, 0x24, 0x04, 0x12, 0x26]
out = sys.argv[1] if len(sys.argv) > 1 else '.'
b = I2C(); b.write(0x51, [0x0e, 0x00, 0x00, 0x00])
b.vcd(os.path.join(out, 'rtc8564_past_0f.vcd'))
b = I2C(); b.write(0x50, [0x02, 0x59])
b.vcd(os.path.join(out, 'rtc8564_other_device.vcd'))
b = I2C()
b.write(0x50, [0x02, 0x59])
b.write(0x51, [0x02] + TIME)
reg_read(b, 0x51, 0x02, TIME)
b.write(0x51, [0x0e, 0x00, 0x00, 0x00])
reg_read(b, 0x51, 0x0f, [0x00, 0x08])
reg_read(b, 0x50, 0x00, [0x12, 0x34])
b.vcd(os.path.join(out, 'rtc8564_mix.vcd'))
