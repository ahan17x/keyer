#!/usr/bin/env python3
"""Write demodulated Qi captures (one channel, qi; timescale 1 us).

Bi-phase coding at 2 kbit/s: the line toggles at the start of every bit,
and a ONE toggles again in the middle. A packet is a preamble of 11 ONEs,
then per byte a start bit (0), 8 data bits LSB first, an odd parity bit
and a stop bit (1). The line is low (idle) before a packet and returns to
low after it: after an odd number of bytes the line is high at the end of
the last stop bit, so returning to idle adds an edge there; after an even
number of bytes it is already low, and the last edge is the one in the
middle of the last stop bit. Packets are 10 ms apart.

qi_checksum.vcd     Control Error 03 00 03 (checksum right), then
                    03 00 02 (checksum wrong).
qi_srq_then_ce.vcd  Specific Request 20 05 00 25 (4 bytes), then CE 03 00 03.
qi_pch.vcd          Power Control Hold-off 06 0a 0c (3 bytes).
qi_xid_trailing_edge.vcd
                    Extended Identification 81 11 22 33 44 55 66 77 88 81
                    (10 bytes), with an edge added at the end of the last
                    stop bit, so that the packet is complete for the
                    decoder as it is today; then CE 03 00 03.
qi_mix.vcd          The test case: CE ok, CE bad, SRQ, PCH, XID (no added
                    edge), CE ok.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys
from functools import reduce

HALF = 250        # half a bit at 2 kbit/s, in 1 us steps
GAP = 10000       # idle time between packets

def with_checksum(b):
    return b + [reduce(lambda x, y: x ^ y, b)]

def byte_bits(v):
    data = [(v >> i) & 1 for i in range(8)]
    parity = (sum(data) + 1) % 2
    return [0] + data + [parity, 1]

class Qi:
    def __init__(self):
        self.t = 0
        self.level = 0
        self.edges = [(0, 0)]
    def toggle(self):
        self.level ^= 1
        self.edges.append((self.t, self.level))
    def bit(self, b):
        self.toggle()
        self.t += HALF
        if b:
            self.toggle()
        self.t += HALF
    def packet(self, data, trailing_edge=False):
        self.t += GAP
        for _ in range(11):
            self.bit(1)
        for v in data:
            for b in byte_bits(v):
                self.bit(b)
        if self.level == 1 or trailing_edge:
            self.toggle()            # back to idle (or the added edge)
        if trailing_edge and self.level == 1:
            self.t += GAP // 2
            self.toggle()            # idle again before the next preamble
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module qi $end\n'
                    '$var wire 1 ! qi $end\n$upscope $end\n$enddefinitions $end\n')
            for (t, v) in self.edges:
                f.write('#%d\n%d!\n' % (t, v))
            f.write('#%d\n' % (self.t + GAP))

CE_OK = [0x03, 0x00, 0x03]
CE_BAD = [0x03, 0x00, 0x02]
SRQ = with_checksum([0x20, 0x05, 0x00])
PCH = with_checksum([0x06, 0x0a])
XID = with_checksum([0x81, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])

def capture(packets, name):
    q = Qi()
    for p in packets:
        if isinstance(p, tuple):
            q.packet(p[0], trailing_edge=True)
        else:
            q.packet(p)
    q.vcd(os.path.join(out, name))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
capture([CE_OK, CE_BAD], 'qi_checksum.vcd')
capture([SRQ, CE_OK], 'qi_srq_then_ce.vcd')
capture([PCH], 'qi_pch.vcd')
capture([(XID,), CE_OK], 'qi_xid_trailing_edge.vcd')
capture([CE_OK, CE_BAD, SRQ, PCH, XID, CE_OK], 'qi_mix.vcd')
