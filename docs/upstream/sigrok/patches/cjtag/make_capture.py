#!/usr/bin/env python3
"""Write cjtag_oscan1_pause.vcd: a cJTAG (IEEE 1149.7) OScan1 capture with
two 8-bit DR scans of TDI 0xa5 / TDO 0x3c, the second through Pause-DR
after bit 4 (observation for the jtag Pause defect, not a draft).

Channels: tckc, tmsc. Timescale 1 us, TCKC period 3 us (TMSC changes 1 us after TCKC falls).

The sequence follows what decoders/cjtag/pd.py itself recognises (the
1149.7 standard was not fetched): an escape of six TMSC edges while TCKC
is high selects OAC; 13 TCKC edges with TMSC high complete a 12-bit OAC
and switch to OScan1 in Test-Logic-Reset; then every JTAG TCK is three
TCKC edges carrying nTDI, TMS and TDO (the first one without nTDI).

Usage: python3 make_capture.py [out.vcd]
"""
import sys

ev = []          # (time, tckc, tmsc)
t = 0
tmsc = 0
def clock(v, escape=False):
    """One TCKC period with TMSC = v; optionally 6 TMSC edges while high."""
    global t, tmsc
    ev.append((t, 0, tmsc)); t += 1  # TCKC falls; TMSC changes after it
    tmsc = v
    ev.append((t, 0, tmsc)); t += 1
    ev.append((t, 1, tmsc))
    if escape:
        for _ in range(6):
            t += 1
            tmsc ^= 1
            ev.append((t, 1, tmsc))
    t += 1

for _ in range(4):
    clock(0)                         # 4-wire mode, Run-Test/Idle
clock(0, escape=True)                # escape: 6 edges -> OAC
for _ in range(13):
    clock(1)                         # OAC (12 bits) -> OScan1, TLR

first = True
def tck(tms, tdi, tdo):
    global first
    if not first:
        clock(0 if tdi else 1)       # nTDI
    first = False
    clock(tms)                       # TMS
    clock(tdo)                       # TDO

def lsb(v, n):
    return [(v >> i) & 1 for i in range(n)]

def dr_scan(tdi, tdo, pause_after=None):
    for s in [(1, 1, 1), (0, 1, 1), (0, 1, 1)]:   # Select, Capture, ->Shift
        tck(*s)
    n = len(tdi)
    for i in range(n):
        pause = pause_after is not None and i == pause_after - 1
        tck(1 if (i == n - 1 or pause) else 0, tdi[i], tdo[i])
        if pause:
            for s in [(0, 1, 1), (0, 1, 1), (1, 1, 1), (0, 1, 1)]:
                tck(*s)              # ->Pause, Pause, ->Exit2, ->Shift
    tck(1, 1, 1)                     # Exit1 -> Update
    tck(0, 1, 1)                     # Update -> Run-Test/Idle

tck(0, 1, 1)                         # TLR -> Run-Test/Idle
tck(0, 1, 1)
dr_scan(lsb(0xa5, 8), lsb(0x3c, 8))
dr_scan(lsb(0xa5, 8), lsb(0x3c, 8), pause_after=4)
tck(0, 1, 1)
clock(0)

with open(sys.argv[1] if len(sys.argv) > 1 else 'cjtag_oscan1_pause.vcd', 'w') as f:
    f.write('$timescale 1 us $end\n$scope module cjtag $end\n'
            '$var wire 1 ! tckc $end\n$var wire 1 " tmsc $end\n'
            '$upscope $end\n$enddefinitions $end\n')
    last = (None, None)
    for (et, c, m) in ev:
        if (c, m) == last:
            continue
        f.write('#%d\n' % et)
        if c != last[0]:
            f.write('%d!\n' % c)
        if m != last[1]:
            f.write('%d"\n' % m)
        last = (c, m)
    f.write('#%d\n0!\n#%d\n' % (t, t + 2))
