#!/usr/bin/env python3
"""Write ejtag_three_scans.vcd: MIPS EJTAG (5-bit IR) traffic.

Channels (0..3 in the .sr): tdi, tdo, tck, tms. Timescale 1 us, TCK
period 2 us; data changes on the falling edge.

1. TAP reset, Run-Test/Idle.
2. IR = 0x01 (IDCODE), DR 32 bits: TDI 0x00000000, TDO 0x12345679.
3. IR = 0x0a (CONTROL), DR 32 bits: TDI 0x00008000 (ProbEn),
   TDO 0x00048000 (ProbEn, PrAcc).
4. IR = 0x08 (ADDRESS), DR 32 bits: TDI 0x00000000, TDO 0xff200200.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

def lsb(v, n):
    return [(v >> i) & 1 for i in range(n)]

steps = []                                   # (tms, tdi, tdo) per TCK
def scan(ir, tdi, tdo):
    """From Run-Test/Idle: an IR scan (ir=True) or a DR scan, back to RTI."""
    steps.append((1, 0, 0))                  # RTI -> Select-DR
    if ir:
        steps.append((1, 0, 0))              # -> Select-IR
    steps.extend([(0, 0, 0), (0, 0, 0)])     # -> Capture, -> Shift
    for i in range(len(tdi)):
        steps.append((1 if i == len(tdi) - 1 else 0, tdi[i], tdo[i]))
    steps.extend([(1, 0, 0), (0, 0, 0)])     # Exit1 -> Update -> RTI

steps += [(1, 0, 0)] * 5 + [(0, 0, 0)] * 2   # Test-Logic-Reset, RTI
for insn, din, dout in ((0x01, 0x00000000, 0x12345679),
                        (0x0a, 0x00008000, 0x00048000),
                        (0x08, 0x00000000, 0xff200200)):
    scan(True, lsb(insn, 5), lsb(0x01, 5))
    scan(False, lsb(din, 32), lsb(dout, 32))
steps += [(0, 0, 0)] * 2

with open(sys.argv[1] if len(sys.argv) > 1 else 'ejtag_three_scans.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module jtag $end\n')
    for i, name in enumerate(('tdi', 'tdo', 'tck', 'tms')):
        f.write('$var wire 1 %s %s $end\n' % ('!"#$'[i], name))
    f.write('$upscope $end\n$enddefinitions $end\n#0\n0!\n0"\n0#\n0$\n')
    t = 1
    for tms, tdi, tdo in steps:
        f.write('#%d\n%d!\n%d"\n0#\n%d$\n#%d\n1#\n' % (t, tdi, tdo, tms, t + 1))
        t += 2
    f.write('#%d\n0#\n#%d\n' % (t, t + 2))
