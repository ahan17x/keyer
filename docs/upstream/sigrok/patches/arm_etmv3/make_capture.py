#!/usr/bin/env python3
"""Write etmv3_branches.vcd: an ETMv3 byte stream as UART 8N1 at 100000
baud (one channel, swo; timescale 1 us), Thumb state, alternative branch
encoding (the decoder's default).

Bytes (each I-sync sets PC 0x20000140, so every branch starts from it):
  00 00 00 00 00 80   A-sync
  08 20 41 01 00 20   I-sync, tracing enabled, PC 0x20000140, Thumb
  05                  1-byte branch, A[6:1] = 000010: to 0x20000104
  08 20 41 01 00 20   I-sync
  85 02               2-byte branch to 0x20000104 (no exception)
  08 20 41 01 00 20   I-sync
  85 42 10            branch to 0x20000104, exception 0x008 (one byte)
  08 20 41 01 00 20   I-sync
  85 42 82 01         branch to 0x20000104, exception 0x011 (two bytes:
                      Exception[3:0] = 1 in bits 4:1 of the first,
                      Exception[8:4] = 1 in bits 4:0 of the second)

Usage: python3 make_capture.py [out.vcd]
"""
import sys

ISYNC = [0x08, 0x20, 0x41, 0x01, 0x00, 0x20]
data = [0x00] * 5 + [0x80] + ISYNC + [0x05] + ISYNC + [0x85, 0x02] + \
    ISYNC + [0x85, 0x42, 0x10] + ISYNC + [0x85, 0x42, 0x82, 0x01]

BIT = 10
t = 50
edges = [(0, 1)]
level = 1
def put(v, dt):
    global t, level
    if v != level:
        edges.append((t, v))
        level = v
    t += dt
for byte in data:
    put(0, BIT)
    for i in range(8):
        put((byte >> i) & 1, BIT)
    put(1, 2 * BIT)
with open(sys.argv[1] if len(sys.argv) > 1 else 'etmv3_branches.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module trace $end\n'
            '$var wire 1 ! swo $end\n$upscope $end\n$enddefinitions $end\n')
    for (et, v) in edges:
        f.write('#%d\n%d!\n' % (et, v))
    f.write('#%d\n' % (t + 50))
