# A stand-in for MicroPython's `machine` module on the Tiny Tapeout demo
# board, for tools/dayone/run.py: Pin and UART, wired over _link to the chip
# model in tools/dayone/chip.py instead of to the RP2350's pads.
#
# Only what tools/keyerhost.py's BoardTransport and docs/DAY_ONE.md use:
#   Pin(id, mode=-1, pull=-1, *, value=None), Pin.IN/OUT/OPEN_DRAIN,
#   Pin.PULL_UP/PULL_DOWN, value([v]), on(), off(), init(), calling a Pin;
#   UART(id, baudrate=..., tx=Pin, rx=Pin), write(buf), read([n]), any().
# The constants' values are this file's own (the code that uses them names
# them, never their numbers).
#
# SPDX-License-Identifier: Apache-2.0

import _link


class Pin:
    IN = 0
    OUT = 1
    OPEN_DRAIN = 2
    PULL_UP = 1
    PULL_DOWN = 2

    def __init__(self, id, mode=-1, pull=-1, value=None):
        if not isinstance(id, int) or not 0 <= id < 48:
            raise ValueError("invalid pin %r" % (id,))
        self._id = id
        self._mode = Pin.IN
        self._pull = 0
        self._out = 0
        self.init(mode, pull, value)

    def init(self, mode=-1, pull=-1, value=None):
        if value is not None:
            self._out = 1 if value else 0
        if mode != -1:
            self._mode = mode
        if pull != -1:
            self._pull = 0 if pull is None else pull
        if mode != -1 or pull != -1:
            _link.send(bytes([_link.OP_PIN_MODE, self._id, self._mode, self._pull]))
        if value is not None or (mode == Pin.OUT):
            _link.send(bytes([self._id | (0x40 if self._out else 0)]))

    def value(self, v=None):
        if v is None:
            if self._mode == Pin.OUT:
                return self._out
            return _link.ask(bytes([0x80 | self._id]), 1)[0]
        self._out = 1 if v else 0
        _link.send(bytes([self._id | (0x40 if self._out else 0)]))

    def __call__(self, v=None):
        return self.value(v)

    def on(self):
        self.value(1)

    def off(self):
        self.value(0)

    def __repr__(self):
        return "Pin(GPIO%d)" % self._id


class UART:
    def __init__(self, id, baudrate=115200, tx=None, rx=None, **kw):
        if tx is None or rx is None:
            raise ValueError("this stand-in needs tx= and rx= pins")
        self._id = id
        self._rx = b""
        _link.send(bytes([_link.OP_UART_INIT, id]) + _link.u32(baudrate) + bytes([tx._id, rx._id]))

    def write(self, buf):
        buf = bytes(buf)
        _link.send(bytes([_link.OP_UART_WRITE, self._id]) + _link.u16(len(buf)) + buf)
        return len(buf)

    def _fetch(self):
        self._rx += _link.ask_counted(bytes([_link.OP_UART_READ, self._id]))

    def any(self):
        self._fetch()
        return len(self._rx)

    def read(self, n=-1):
        self._fetch()
        if n is None or n < 0:
            got, self._rx = self._rx, b""
        else:
            got, self._rx = self._rx[:n], self._rx[n:]
        return got if got else None
