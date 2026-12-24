#!/usr/bin/env python3
"""Write AVR ISP captures (SPI mode 0; channels clk, mosi, miso, reset).

RESET# (used as the SPI CS#) is held low for the whole capture; every
command is 4 bytes. Timescale 1 us, SCK period 2 us. The target echoes
the previous MOSI byte on MISO, as an AVR does.

avr_isp_sig_ff.vcd   Read Signature Byte 0 with MISO all FFh (no target).
avr_isp_sig_7f.vcd   Read Signature Byte 0 with a well-formed echo and
                     vendor code 7Fh.
avr_isp_scan.vcd     The test case: Programming Enable, Read Signature
                     Byte 0 with MISO all FFh, then Programming Enable
                     and the signature 1E 95 0F (ATmega328P).

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

class Spi:
    def __init__(self):
        self.t = 0
        self.lines = ['#0\n0!\n1"\n1#\n1$\n']
        self.state = {'!': 0, '"': 1, '#': 1, '$': 1}   # clk, mosi, miso, reset
        self.set(4, reset=0)
    def set(self, dt, **kv):
        self.t += dt
        names = {'clk': '!', 'mosi': '"', 'miso': '#', 'reset': '$'}
        ch = []
        for k, v in kv.items():
            if self.state[names[k]] != v:
                self.state[names[k]] = v
                ch.append('%d%s' % (v, names[k]))
        if ch:
            self.lines.append('#%d\n%s\n' % (self.t, '\n'.join(ch)))
    def xfer(self, mosi, miso):
        for mo, mi in zip(mosi, miso):
            for i in range(7, -1, -1):
                self.set(1, mosi=(mo >> i) & 1, miso=(mi >> i) & 1)
                self.set(1, clk=1)
                self.set(1, clk=0)
            self.set(2)
        self.set(4)
    def vcd(self, path):
        self.set(4, reset=1)
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module isp $end\n'
                    '$var wire 1 ! clk $end\n$var wire 1 " mosi $end\n'
                    '$var wire 1 # miso $end\n$var wire 1 $ reset $end\n'
                    '$upscope $end\n$enddefinitions $end\n')
            f.write(''.join(self.lines))
            f.write('#%d\n' % (self.t + 4))

def prog_enable(s):
    s.xfer([0xac, 0x53, 0x00, 0x00], [0xff, 0xac, 0x53, 0x00])

def sig(s, n, v):
    s.xfer([0x30, 0x00, n, 0x00], [0x00, 0x30, 0x00, v])

out = sys.argv[1] if len(sys.argv) > 1 else '.'
s = Spi(); s.xfer([0x30, 0x00, 0x00, 0x00], [0xff] * 4)
s.vcd(os.path.join(out, 'avr_isp_sig_ff.vcd'))
s = Spi(); sig(s, 0, 0x7f)
s.vcd(os.path.join(out, 'avr_isp_sig_7f.vcd'))
s = Spi()
prog_enable(s)
s.xfer([0x30, 0x00, 0x00, 0x00], [0xff] * 4)
prog_enable(s)
sig(s, 0, 0x1e); sig(s, 1, 0x95); sig(s, 2, 0x0f)
s.vcd(os.path.join(out, 'avr_isp_scan.vcd'))
