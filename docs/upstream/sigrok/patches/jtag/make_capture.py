#!/usr/bin/env python3
"""Write jtag_pause.vcd: three JTAG scans, two of them through Pause.

Channels (in this order, so they are 0..3 in the .sr): tdi, tdo, tck, tms.
Timescale 1 us, TCK period 2 us (data changes on the falling edge, the
target samples on the rising edge).

1. Reset (5 x TMS=1), Run-Test/Idle.
2. IR scan, 4 bits, TDI 0x5 (LSB first), TDO 0x1; Pause-IR after bit 2.
3. DR scan, 8 bits, TDI 0xa5, TDO 0x3c; no pause.
4. DR scan, 8 bits, TDI 0xa5, TDO 0x3c; Pause-DR after bit 4.
5. DR scan, 8 bits, TDI 0xa5, TDO 0x3c; Capture-DR -> Exit1-DR ->
   Pause-DR -> Exit2-DR -> Shift-DR before the first bit.

On the edges that do not shift (Capture, Exit1, Pause, Exit2, Update) TDI
and TDO are driven high, so a bit taken on one of them shows as a 1.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

def scan(steps, bits_tdi, bits_tdo, pause_after=None):
    """Append (tms, tdi, tdo) per TCK: Select, Capture, Shift..., Update, Idle."""
    n = len(bits_tdi)
    steps += [(1, 1, 1), (0, 1, 1)]            # RTI->Select, Select->Capture
    if pause_after == 0:
        steps += [(1, 1, 1),                   # Capture->Exit1
                  (0, 1, 1),                   # Exit1->Pause
                  (0, 1, 1),                   # Pause->Pause
                  (1, 1, 1),                   # Pause->Exit2
                  (0, 1, 1)]                   # Exit2->Shift
    else:
        steps += [(0, 1, 1)]                   # Capture->Shift (no shift)
    for i in range(n):
        pause = pause_after is not None and i == pause_after - 1
        last = (i == n - 1) or pause
        steps.append((1 if last else 0, bits_tdi[i], bits_tdo[i]))
        if pause:
            steps += [(0, 1, 1),               # Exit1->Pause
                      (0, 1, 1),               # Pause->Pause
                      (1, 1, 1),               # Pause->Exit2
                      (0, 1, 1)]               # Exit2->Shift
    steps += [(1, 1, 1), (0, 1, 1)]            # Exit1->Update, Update->RTI

def lsb_bits(v, n):
    return [(v >> i) & 1 for i in range(n)]

steps = [(1, 1, 1)] * 5 + [(0, 1, 1)]          # Test-Logic-Reset, then RTI
steps.append((0, 1, 1))                        # stay in RTI
# IR scan: from RTI, Select-DR then Select-IR.
steps.append((1, 1, 1))                        # RTI->Select-DR
ir = []
scan(ir, lsb_bits(0x5, 4), lsb_bits(0x1, 4), pause_after=2)
steps += ir                                    # its first (1,..) is Select-DR->Select-IR
scan(steps, lsb_bits(0xa5, 8), lsb_bits(0x3c, 8))
scan(steps, lsb_bits(0xa5, 8), lsb_bits(0x3c, 8), pause_after=4)
scan(steps, lsb_bits(0xa5, 8), lsb_bits(0x3c, 8), pause_after=0)
steps += [(0, 1, 1)] * 2

ids = {'tdi': '!', 'tdo': '"', 'tck': '#', 'tms': '$'}
out = open(sys.argv[1] if len(sys.argv) > 1 else 'jtag_pause.vcd', 'w')
out.write('$timescale 1 us $end\n$scope module jtag $end\n')
for name in ('tdi', 'tdo', 'tck', 'tms'):
    out.write('$var wire 1 %s %s $end\n' % (ids[name], name))
out.write('$upscope $end\n$enddefinitions $end\n')
t = 0
out.write('#0\n1! 1" 0# 1$\n'.replace(' ', '\n'))
t = 1
for tms, tdi, tdo in steps:
    out.write('#%d\n%d!\n%d"\n0#\n%d$\n' % (t, tdi, tdo, tms))
    out.write('#%d\n1#\n' % (t + 1))
    t += 2
out.write('#%d\n0#\n#%d\n0#\n' % (t, t + 2))
out.close()
