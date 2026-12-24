#!/usr/bin/env python3
"""Write uart_quote.vcd: UART 8N1 at 100000 baud (one channel, rx;
timescale 1 us, 10 us per bit), sending the bytes  a " \\ b  (61h 22h 5Ch 62h).

The uart decoder with format=ascii shows each byte as its character, so
the annotation texts are a, ", \\ and b.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

BIT = 10
t = 20
edges = [(0, 1)]
level = 1
def put(v, dt):
    global t, level
    if v != level:
        edges.append((t, v))
        level = v
    t += dt
for byte in b'a"\\b':
    put(0, BIT)                                # start bit
    for i in range(8):
        put((byte >> i) & 1, BIT)              # data, LSB first
    put(1, 3 * BIT)                            # stop bit and idle
with open(sys.argv[1] if len(sys.argv) > 1 else 'uart_quote.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module uart $end\n'
            '$var wire 1 ! rx $end\n$upscope $end\n$enddefinitions $end\n')
    for (et, v) in edges:
        f.write('#%d\n%d!\n' % (et, v))
    f.write('#%d\n' % (t + 20))
