#!/usr/bin/env python3
"""Write SD card SPI-mode captures (SPI mode 0; channels clk, mosi, miso, cs).

Each command is one CS# frame: the 6-byte command token, then two bytes
of FFh on MOSI; the card answers R1 in the second of them. Timescale
1 us, SCK period 2 us.

sdcard_spi_cmd55_cmd0.vcd   CMD55 (R1 01h), then CMD0 (R1 01h)
sdcard_spi_cmd55_acmd51.vcd CMD55 (R1 00h), then ACMD51 SEND_SCR (R1 00h)
sdcard_spi_cmd41.vcd        CMD41 without CMD55 before it (R1 05h)
sdcard_spi_acmd_mix.vcd     the test case: CMD0, CMD55, ACMD41, CMD55,
                            CMD0, CMD55, ACMD51, CMD41, CMD55, ACMD41

Usage: python3 make_capture.py [outdir]
"""
import os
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

def token(cmd, arg=0):
    t = [0x40 | cmd, (arg >> 24) & 0xff, (arg >> 16) & 0xff, (arg >> 8) & 0xff, arg & 0xff]
    return t + [(crc7(t) << 1) | 1]

class Spi:
    def __init__(self):
        self.t = 0
        self.lines = []
        self.state = {'!': 0, '"': 1, '#': 1, '$': 1}   # clk, mosi, miso, cs
        self.emit(dict(self.state))
    def emit(self, changes):
        out = ['%d%s' % (v, k) for k, v in changes.items()]
        self.lines.append('#%d\n%s\n' % (self.t, '\n'.join(out)))
    def set(self, dt, **kv):
        self.t += dt
        names = {'clk': '!', 'mosi': '"', 'miso': '#', 'cs': '$'}
        ch = {}
        for k, v in kv.items():
            if self.state[names[k]] != v:
                self.state[names[k]] = v
                ch[names[k]] = v
        if ch:
            self.emit(ch)
    def frame(self, mosi, miso):
        self.set(2, cs=0)
        for mo, mi in zip(mosi, miso):
            for i in range(7, -1, -1):
                self.set(1, mosi=(mo >> i) & 1, miso=(mi >> i) & 1)
                self.set(1, clk=1)
                self.set(1, clk=0)
        self.set(1, cs=1, mosi=1, miso=1)
    def command(self, cmd, r1, arg=0):
        t = token(cmd, arg)
        self.frame(t + [0xff, 0xff], [0xff] * 7 + [r1])
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module spi $end\n'
                    '$var wire 1 ! clk $end\n$var wire 1 " mosi $end\n'
                    '$var wire 1 # miso $end\n$var wire 1 $ cs $end\n'
                    '$upscope $end\n$enddefinitions $end\n')
            f.write(''.join(self.lines))
            f.write('#%d\n' % (self.t + 4))

def capture(cmds):
    s = Spi()
    for c in cmds:
        s.command(*c)
    return s

out = sys.argv[1] if len(sys.argv) > 1 else '.'
capture([(55, 0x01), (0, 0x01)]).vcd(os.path.join(out, 'sdcard_spi_cmd55_cmd0.vcd'))
capture([(55, 0x00), (51, 0x00)]).vcd(os.path.join(out, 'sdcard_spi_cmd55_acmd51.vcd'))
capture([(41, 0x05, 0x40000000)]).vcd(os.path.join(out, 'sdcard_spi_cmd41.vcd'))
capture([(0, 0x01), (55, 0x01), (41, 0x01, 0x40000000),
         (55, 0x01), (0, 0x01),
         (55, 0x01), (51, 0x01),
         (41, 0x05, 0x40000000),
         (55, 0x01), (41, 0x00, 0x40000000)]).vcd(os.path.join(out, 'sdcard_spi_acmd_mix.vcd'))
