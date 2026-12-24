#!/usr/bin/env python3
"""Write stm32_abort.vcd: STM32F10x JTAG traffic, two TAPs in series.

The IR scan is 9 bits: the Cortex-M3 TAP's 4 bits first (LSB), then the
boundary-scan TAP's 5 bits, which is how decoders/jtag_stm32 splits it.
DR scans carry the M3 TAP's register first, then the BS TAP's BYPASS bit.

Channels (0..3 in the .sr): tdi, tdo, tck, tms. Timescale 1 us, TCK
period 2 us; data changes on the falling edge.

1. TAP reset, Run-Test/Idle.
2. IR IDCODE (M3 1110, BS 11111); DR 33 bits, TDO 0x3ba00477 + bypass 0.
3. IR ABORT (M3 1000, BS 11111); DR 36 bits: TDI = the 35-bit chain
   DATA[31:0] = 0x00000001 (DAPABORT) in bits 34:3, A[3:2] = 0, RnW = 0,
   i.e. 0x8, then the bypass bit 0; TDO = 0x2 (bits 2:0 = 010).
4. IR BYPASS (M3 1111, BS 11111); DR 2 bits, TDI 01.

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
for ir, n, din, dout in ((0x1fe, 33, 0x0, 0x3ba00477),
                         (0x1f8, 36, 0x8, 0x2),
                         (0x1ff, 2, 0x1, 0x0)):
    scan(True, lsb(ir, 9), lsb(0x1, 9))
    scan(False, lsb(din, n), lsb(dout, n))
steps += [(0, 0, 0)] * 2

with open(sys.argv[1] if len(sys.argv) > 1 else 'stm32_abort.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module jtag $end\n')
    for i, name in enumerate(('tdi', 'tdo', 'tck', 'tms')):
        f.write('$var wire 1 %s %s $end\n' % ('!"#$'[i], name))
    f.write('$upscope $end\n$enddefinitions $end\n#0\n0!\n0"\n0#\n0$\n')
    t = 1
    for tms, tdi, tdo in steps:
        f.write('#%d\n%d!\n%d"\n0#\n%d$\n#%d\n1#\n' % (t, tdi, tdo, tms, t + 1))
        t += 2
    f.write('#%d\n0#\n#%d\n' % (t, t + 2))
