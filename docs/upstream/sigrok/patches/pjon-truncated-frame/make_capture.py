#!/usr/bin/env python3
"""Write PJDL mode 1 captures of PJON frames (one channel, line;
timescale 1 us).

PJDL mode 1: data bit 44 us, pad bit 116 us. A frame starts with three
synchronization pads (pad bit high, then one data bit low); every byte
is a synchronization pad and 8 data bits, LSB first, high = 1. The line
is low when idle.

The PJON frame: RX_ID 11h, CFG 02h (TX info), LENGTH 9, META_CRC,
TX_ID 05h, payload 68 69 21 ("hi!"), END_CRC (CRC8, polynomial 97h
reflected, as the pjon decoder computes it).

pjon_whole.vcd          the frame.
pjon_truncated.vcd      the same frame cut after its 6th byte (the first
                        payload byte), then idle.
pjon_truncated_then_whole.vcd
                        the truncated frame, idle, then the whole frame.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

DATA, PAD = 44, 116

def crc8(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            odd = crc & 1
            crc >>= 1
            if odd:
                crc ^= 0x97
    return crc

def frame():
    f = [0x11, 0x02, 9]
    f.append(crc8(f))
    f += [0x05, 0x68, 0x69, 0x21]
    f.append(crc8(f))
    assert len(f) == 9
    return f

class Line:
    def __init__(self):
        self.t = 0
        self.level = 0
        self.edges = [(0, 0)]
    def drive(self, v, dt):
        if v != self.level:
            self.edges.append((self.t, v))
            self.level = v
        self.t += dt
    def sync_pad(self):
        self.drive(1, PAD); self.drive(0, DATA)
    def send(self, data):
        self.drive(0, 2000)
        for _ in range(3):
            self.sync_pad()
        for b in data:
            self.sync_pad()
            for i in range(8):
                self.drive((b >> i) & 1, DATA)
        self.drive(0, 2000)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module pjdl $end\n'
                    '$var wire 1 ! line $end\n$upscope $end\n$enddefinitions $end\n')
            for (t, v) in self.edges:
                f.write('#%d\n%d!\n' % (t, v))
            f.write('#%d\n' % self.t)

out = sys.argv[1] if len(sys.argv) > 1 else '.'
for name, frames in (('pjon_whole.vcd', [frame()]),
                     ('pjon_truncated.vcd', [frame()[:6]]),
                     ('pjon_truncated_then_whole.vcd', [frame()[:6], frame()])):
    line = Line()
    for fr in frames:
        line.send(fr)
    line.vcd(os.path.join(out, name))
