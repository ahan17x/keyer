#!/usr/bin/env python3
"""Write I2C captures for the atsha204a decoder (channels scl, sda;
timescale 1 us, SCL period 4 us). The device is at 64h; commands are
written to word address 03h. Every byte is ACKed.

The CRC-16 is computed with polynomial 8005h, initial value 0, bits LSB
first, sent low byte first; this matches all 39 blocks of the real
atsha204a_snippet.sr in sigrok-dumps.

atsha204a_crc.vcd     DevRev (count 7, opcode 30h, 00, 00 00) with the
                      right CRC, then the same with one CRC bit flipped.
atsha204a_opcode.vcd  a command with opcode 55h and the right CRC.
atsha204a_zone.vcd    Read (02h) with param1 03h (zone bits 11b) and the
                      right CRC.
atsha204a_mix.vcd     the test case: DevRev; a 4-byte response 04 00 + CRC;
                      DevRev with a bad CRC; a response 04 FF with a bad
                      CRC; opcode 55h; Read with zone bits 11b; DevRev.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

def crc16(data):
    crc = 0
    for byte in data:
        for i in range(8):
            if ((byte >> i) & 1) != (crc >> 15):
                crc = ((crc << 1) ^ 0x8005) & 0xffff
            else:
                crc = (crc << 1) & 0xffff
    return [crc & 0xff, crc >> 8]

def block(body, flip=0):
    b = [len(body) + 3] + body
    c = crc16(b)
    c[0] ^= flip
    return b + c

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

ADDR = 0x64
DEVREV = [0x30, 0x00, 0x00, 0x00]
def cmd(b, body, flip=0):
    b.write(ADDR, [0x03] + block(body, flip))
def resp(b, body, flip=0):
    r = block(body, flip)
    b.read(ADDR, len(r), r)

out = sys.argv[1] if len(sys.argv) > 1 else '.'
b = I2C(); cmd(b, DEVREV); cmd(b, DEVREV, flip=0x01)
b.vcd(os.path.join(out, 'atsha204a_crc.vcd'))
b = I2C(); cmd(b, [0x55, 0x00, 0x00, 0x00])
b.vcd(os.path.join(out, 'atsha204a_opcode.vcd'))
b = I2C(); cmd(b, [0x02, 0x03, 0x00, 0x00])
b.vcd(os.path.join(out, 'atsha204a_zone.vcd'))
b = I2C()
cmd(b, DEVREV); resp(b, [0x00])
cmd(b, DEVREV, flip=0x01); resp(b, [0xff], flip=0x80)
cmd(b, [0x55, 0x00, 0x00, 0x00])
cmd(b, [0x02, 0x03, 0x00, 0x00])
cmd(b, DEVREV)
b.vcd(os.path.join(out, 'atsha204a_mix.vcd'))
