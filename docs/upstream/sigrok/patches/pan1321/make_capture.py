#!/usr/bin/env python3
"""Write pan1321_jsda_comma.vcd: host-to-module UART traffic for a
PAN1321 (channels tx, rx; 115200 8N1; timescale 1 ns, so 8680 ns per
bit and a 1 GHz samplerate in the .sr; idle high).

tx (host):    AT+JSDA=005,ab,cd\\r\\n   (the five data bytes contain a comma)
              AT+JSDA=002,hi\\r\\n
rx (module):  OK\\r\\n after each command.

Usage: python3 make_capture.py [out.vcd]
"""
import sys

BIT = 8680
ev = []          # (time, channel, level)

def uart(ch, t, text):
    for c in text.encode():
        ev.append((t, ch, 0)); t += BIT
        for i in range(8):
            ev.append((t, ch, (c >> i) & 1)); t += BIT
        ev.append((t, ch, 1)); t += 2 * BIT
    return t

t = 50 * BIT
t = uart('!', t, 'AT+JSDA=005,ab,cd\r\n') + 20 * BIT
t = uart('"', t, 'OK\r\n') + 20 * BIT
t = uart('!', t, 'AT+JSDA=002,hi\r\n') + 20 * BIT
t = uart('"', t, 'OK\r\n') + 50 * BIT

with open(sys.argv[1] if len(sys.argv) > 1 else 'pan1321_jsda_comma.vcd', 'w') as f:
    f.write('$timescale 1 ns $end\n$scope module uart $end\n'
            '$var wire 1 ! tx $end\n$var wire 1 " rx $end\n$upscope $end\n'
            '$enddefinitions $end\n#0\n1!\n1"\n')
    last = {'!': 1, '"': 1}
    for (tt, ch, v) in sorted(ev):
        if last[ch] != v:
            f.write('#%d\n%d%s\n' % (tt, v, ch)); last[ch] = v
    f.write('#%d\n' % t)
