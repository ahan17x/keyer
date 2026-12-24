#!/usr/bin/env python3
"""Write ds2408_car_ral.vcd: 1-Wire at standard speed (one channel, owr;
timescale 1 us), two transactions with the DS2408:

1. Reset/presence, Skip ROM (CCh), Channel-Access Read (F5h), then three
   PIO samples read from the device: 5Ah, C3h, 0Fh.
2. Reset/presence, Skip ROM (CCh), Reset Activity Latches (C3h), then two
   bytes read from the device: AAh, AAh.

Timing: reset low 480 us, presence low 120 us after 30 us, then 400 us high; each slot
70 us: write 1 = low 6 us, write 0 = low 60 us; read slot = master low
6 us, the device holds the line low until 30 us for a 0.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

t = 10
edges = [(0, 1)]
level = 1

def drive(v, dt):
    global t, level
    if v != level:
        edges.append((t, v))
        level = v
    t += dt

def reset():
    drive(0, 480); drive(1, 30); drive(0, 120); drive(1, 400)

def write_byte(v):
    for i in range(8):
        if (v >> i) & 1:
            drive(0, 6); drive(1, 64)
        else:
            drive(0, 60); drive(1, 10)

def read_byte(v):
    for i in range(8):
        if (v >> i) & 1:
            drive(0, 6); drive(1, 64)
        else:
            drive(0, 30); drive(1, 40)

reset(); write_byte(0xcc); write_byte(0xf5)
for b in (0x5a, 0xc3, 0x0f):
    read_byte(b)
drive(1, 500)
reset(); write_byte(0xcc); write_byte(0xc3)
for b in (0xaa, 0xaa):
    read_byte(b)
drive(1, 500)

with open(sys.argv[1] if len(sys.argv) > 1 else 'ds2408_car_ral.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module ow $end\n'
            '$var wire 1 ! owr $end\n$upscope $end\n$enddefinitions $end\n')
    for (et, v) in edges:
        f.write('#%d\n%d!\n' % (et, v))
    f.write('#%d\n' % t)
