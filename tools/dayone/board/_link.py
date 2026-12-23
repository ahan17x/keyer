# The board side's link to the emulated demo board (tools/dayone/chip.py).
#
# MicroPython (or CPython) on this side, the chip model on the other, two
# named pipes between them: "up" carries what the RP2350 does to its pins,
# in order; "down" carries the answers to reads. Every message is one
# opcode byte and a fixed payload (tools/dayone/chip.py has the table):
#
#   0x00-0x7F  write GPIO (bits 0-5) to the level in bit 6
#   0x80-0xBF  read GPIO (bits 0-5): one byte back
#   0xC0-0xCF  the other operations, below
#
# Writes are buffered and sent before the next read, sleep answer or end of
# a command, so the chip side sees them in the order they were made.
#
# SPDX-License-Identifier: Apache-2.0

OP_SLEEP_US = 0xC0      # + u32 microseconds
OP_TICKS_US = 0xC1      # -> u32 microseconds (wraps)
OP_PIN_MODE = 0xC2      # + gpio, mode, pull
OP_ENABLE = 0xC3        # + len, project name -> status byte (0 = selected)
OP_RESET = 0xC4         # + 1 (hold the project in reset) or 0 (release)
OP_CLOCK = 0xC5         # + u32 Hz (0 stops the clock)
OP_UART_INIT = 0xC6     # + id, u32 baud, tx gpio, rx gpio
OP_UART_WRITE = 0xC7    # + id, u16 length, bytes
OP_UART_READ = 0xC8     # + id -> u16 length, bytes (everything received)
OP_DONE = 0xCF          # + status: the command has finished

_up = None
_down = None
_buf = bytearray()


def open_link(up_path, down_path):
    """Open the pipes, "up" first: the chip side opens them in the same
    order, so neither open waits for ever."""
    global _up, _down
    _up = open(up_path, "wb")
    _down = open(down_path, "rb")


def u32(v):
    v = int(v) & 0xFFFFFFFF
    return bytes([v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF, v >> 24])


def u16(v):
    return bytes([v & 0xFF, (v >> 8) & 0xFF])


def send(b):
    _buf.extend(b)
    if len(_buf) >= 4096:
        flush()


def flush():
    global _buf
    if not _buf:
        return
    data = bytes(_buf)
    _buf = bytearray()
    while data:
        n = _up.write(data)
        if n is None:
            n = 0
        data = data[n:]
    if hasattr(_up, "flush"):
        try:
            _up.flush()
        except OSError:
            # MicroPython's unix port on Linux refused flush() on the pipe
            # with EINVAL (dayone run 51013446158; macOS accepts it). The
            # bytes still arrive: every step's transcript matches
            # docs/DAY_ONE.md on Linux with this. CPython's buffered flush
            # does not raise here.
            pass


def _read(n):
    got = b""
    while len(got) < n:
        b = _down.read(n - len(got))
        if not b:
            raise OSError("chip side closed the link")
        got += b
    return got


def ask(b, n):
    """Send a request and return its n-byte answer."""
    send(b)
    flush()
    return _read(n)


def ask_counted(b):
    """Send a request whose answer is u16 length + bytes."""
    h = ask(b, 2)
    n = h[0] | (h[1] << 8)
    return _read(n) if n else b""
