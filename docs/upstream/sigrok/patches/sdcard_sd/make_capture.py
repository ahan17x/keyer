#!/usr/bin/env python3
"""Write sdcard_sd_cmd0_crc.vcd: SD bus mode, channels cmd, clk
(timescale 1 us, CLK period 4 us; CMD changes while CLK is low and is
sampled on the rising edge).

Two CMD0 (GO_IDLE_STATE) tokens with argument 0, 8 idle clocks apart:
the first with CRC7 4Ah (token 40 00 00 00 00 95), the second with
CRC7 4Bh (last byte 97h, one CRC bit flipped).

The CRC7 used here (x^7 + x^3 + 1 over the first 40 bits) gives the CRC
field of 28 of the 32 command and response tokens in sigrok-test's
sdcard_sd expected outputs from real cards.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

def crc7(data):
    crc = 0
    for byte in data:
        for i in range(7, -1, -1):
            bit = ((byte >> i) & 1) ^ ((crc >> 6) & 1)
            crc = (crc << 1) & 0x7f
            if bit:
                crc ^= 0x09
    return crc

good = [0x40, 0, 0, 0, 0]
good.append((crc7(good) << 1) | 1)
assert good[5] == 0x95
bad = good[:5] + [good[5] ^ 0x02]

bits = [1] * 16
for tok in (good, bad):
    for b in tok:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [1] * 8
t = 0
lines = []
cmd = None
for b in bits:
    if b != cmd:
        lines.append('#%d\n%d!\n' % (t, b))
        cmd = b
    lines.append('#%d\n1"\n' % (t + 2))
    lines.append('#%d\n0"\n' % (t + 4))
    t += 4
with open(sys.argv[1] if len(sys.argv) > 1 else 'sdcard_sd_cmd0_crc.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module sd $end\n'
            '$var wire 1 ! cmd $end\n$var wire 1 " clk $end\n'
            '$upscope $end\n$enddefinitions $end\n#0\n0"\n')
    f.write(''.join(lines))
    f.write('#%d\n' % (t + 4))
