# A stand-in for MicroPython's `time` module, for tools/dayone/run.py.
#
# On the demo board the chip runs from its own clock while the RP2350 sleeps.
# Here the chip is a model that moves only when told to, so a sleep is a
# message: the chip side runs the model for that long at the project clock.
# ticks_us() is the emulation's time, which also advances with every pin
# operation (tools/dayone/chip.py, OP_CYCLES).
#
# SPDX-License-Identifier: Apache-2.0

import _link


def sleep_us(us):
    us = int(us)
    if us > 0:
        _link.send(bytes([_link.OP_SLEEP_US]) + _link.u32(us))


def sleep_ms(ms):
    sleep_us(int(ms) * 1000)


def sleep(s):
    sleep_us(int(s * 1000000))


def ticks_us():
    b = _link.ask(bytes([_link.OP_TICKS_US]), 4)
    return b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24)


def ticks_ms():
    return ticks_us() // 1000


def ticks_add(t, d):
    return (t + d) & 0xFFFFFFFF


def ticks_diff(a, b):
    d = (a - b) & 0xFFFFFFFF
    return d - 0x100000000 if d & 0x80000000 else d
