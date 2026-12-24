#!/usr/bin/env python3
"""Write nRF905 captures (SPI mode 0; channels clk, mosi, miso, cs).

Each command is one CS# frame. MISO carries the status byte 00h in the
command byte's slot and then echoes FFh.

nrf905_empty_payload.vcd  W_TX_PAYLOAD (20h) with no data byte.
nrf905_empty_cc.vcd       CHANNEL_CONFIG (80h) with no data byte.
nrf905_cc.vcd             CHANNEL_CONFIG 8Ch 6Ch (+10 dBm, 433 MHz, channel 108).
nrf905_rx_pw.vcd          W_CONFIG from register 3: 20h (RX_PW = 32).
nrf905_mix.vcd            The test case: W_TX_PAYLOAD with no data, then
                          CHANNEL_CONFIG (80h) with no data, then
                          CHANNEL_CONFIG 8Ch 6Ch, then
                          W_CONFIG reg 3 = 20h, reg 4 = 10h, then
                          W_TX_PAYLOAD 01 02 03 04.

Usage: python3 make_capture.py [outdir]
"""
import os
import sys

class Spi:
    """SPI mode 0 writer; channels clk, mosi, miso, cs (0..3 in the .sr).
    Timescale 1 us, SCK period 2 us."""
    def __init__(self, with_miso=True):
        self.t = 0
        self.with_miso = with_miso
        self.names = {'clk': '!', 'mosi': '"', 'miso': '#', 'cs': '$'}
        if not with_miso:
            del self.names['miso']
        self.state = {k: (0 if k == 'clk' else 1) for k in self.names}
        self.lines = ['#0\n' + ''.join('%d%s\n' % (self.state[k], c)
                                       for k, c in self.names.items())]
    def set(self, dt, **kv):
        self.t += dt
        ch = []
        for k, v in kv.items():
            if k in self.names and self.state[k] != v:
                self.state[k] = v
                ch.append('%d%s' % (v, self.names[k]))
        if ch:
            self.lines.append('#%d\n%s\n' % (self.t, '\n'.join(ch)))
    def frame(self, mosi, miso=None):
        miso = miso if miso is not None else [0xff] * len(mosi)
        self.set(4, cs=0)
        for mo, mi in zip(mosi, miso):
            for i in range(7, -1, -1):
                self.set(1, mosi=(mo >> i) & 1, miso=(mi >> i) & 1)
                self.set(1, clk=1)
                self.set(1, clk=0)
        self.set(2, cs=1, mosi=1, miso=1)
        self.set(4)
    def vcd(self, path):
        with open(path, 'w') as f:
            f.write('$timescale 1 us $end\n$scope module spi $end\n')
            for k, c in self.names.items():
                f.write('$var wire 1 %s %s $end\n' % (c, k))
            f.write('$upscope $end\n$enddefinitions $end\n')
            f.write(''.join(self.lines))
            f.write('#%d\n' % (self.t + 4))

def capture(frames, name):
    s = Spi()
    for f in frames:
        s.frame(f, [0x00] + [0xff] * (len(f) - 1))
    s.vcd(os.path.join(out, name))

out = sys.argv[1] if len(sys.argv) > 1 else '.'
capture([[0x20]], 'nrf905_empty_payload.vcd')
capture([[0x80]], 'nrf905_empty_cc.vcd')
capture([[0x8c, 0x6c]], 'nrf905_cc.vcd')
capture([[0x03, 0x20]], 'nrf905_rx_pw.vcd')
capture([[0x20], [0x80], [0x8c, 0x6c], [0x03, 0x20, 0x10], [0x20, 0x01, 0x02, 0x03, 0x04]],
        'nrf905_mix.vcd')
