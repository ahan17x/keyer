#!/usr/bin/env python3
"""Write ltc242x_zero.vcd: four LTC2421/LTC2422 results read over SPI
(mode 0, MSB first; channels clk, miso, cs; timescale 1 us, SCK period
2 us), one 24-bit word per CS# frame: EOC (bit 23) = 0, CH (22) = 0,
SIG (21), EXR (20), code (19..0).

1. SIG 1, EXR 0, code 80000h   (half of full scale, positive)
2. SIG 1, EXR 0, code 0        ("0+")
3. SIG 0, EXR 0, code 0        (the word the draft calls "0-")
4. SIG 0, EXR 1, code FFFFFh   (-1 LSB)

Usage: python3 make_capture.py [out.vcd]
"""
import sys

words = [(1 << 21) | 0x80000, 1 << 21, 0, (1 << 20) | 0xfffff]
state = {'!': 0, '"': 1, '#': 1}       # clk, miso, cs
t = 0
lines = ['#0\n0!\n1"\n1#\n']

def set_(dt, **kv):
    global t
    t += dt
    names = {'clk': '!', 'miso': '"', 'cs': '#'}
    ch = []
    for k, v in kv.items():
        if state[names[k]] != v:
            state[names[k]] = v
            ch.append('%d%s' % (v, names[k]))
    if ch:
        lines.append('#%d\n%s\n' % (t, '\n'.join(ch)))

for w in words:
    set_(4, cs=0)
    for i in range(23, -1, -1):
        set_(1, miso=(w >> i) & 1)
        set_(1, clk=1)
        set_(1, clk=0)
    set_(2, cs=1, miso=1)
set_(4)
with open(sys.argv[1] if len(sys.argv) > 1 else 'ltc242x_zero.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module spi $end\n'
            '$var wire 1 ! clk $end\n$var wire 1 " miso $end\n'
            '$var wire 1 # cs $end\n$upscope $end\n$enddefinitions $end\n')
    f.write(''.join(lines))
    f.write('#%d\n' % (t + 4))
