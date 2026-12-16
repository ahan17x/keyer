"""Bench checks for the Tang Primer 25K build (docs/BENCH.md): OLED text,
the WS2812 stick and a buzzer tone, each run by the chip's own firmware
and driven from the Mac over the board's UART-to-SPI bridge.

    python3 tools/bench.py --serial PORT oled "HELLO KEYER"
    python3 tools/bench.py --serial PORT leds [--count 8] [--grb 0 8 0]
    python3 tools/bench.py --serial PORT tone [--hz 440] [--seconds 2]

--clock HZ is the chip's clock, 60 MHz by default (the hardened clock,
DECISIONS D-066); the firmware is built with CLK_HZ = HZ. The Tang Primer
25K build runs on its 50 MHz crystal: give --clock 50e6 there.

The OLED uses fw/i2c_master.s (SCL uio2 = J4 pin 7, SDA uio3 = J4 pin 8)
with the SSD1306's own command set (docs/FACTS.md M11, M12). The LEDs and
the tone use fw/melody.s (WS data uo2 = J5 pin 5, buzzer uo4 = J5 pin 7):
its LED-mode event lights LEDs 0..count-1, and its thread 1 plays one
tone segment. Each command resets the chip, loads its firmware, streams
the bytes and waits for the firmware's completion byte.

The byte streams are built by plain functions (`oled_stream`,
`leds_stream`, `tone_stream`), which tools/test_bench.py runs through the
same firmware on the golden model.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FW = os.path.join(HERE, "..", "fw")
CLOCK_HZ = 60_000_000      # the chip's clock (D-066); the Tang Primer build's is 50 MHz

# ---- SSD1306 (FACTS M11, M12) ----------------------------------------------------
OLED_ADDR = 0x3C                       # 0111100; 0x3D when SA0 is high
CTRL_CMD, CTRL_DATA = 0x00, 0x40       # control byte: Co = 0, D/C# = 0 / 1


def oled_init_cmds(height=64):
    """The datasheet's initialisation flow (application note figure 2), with
    horizontal addressing so a frame is one stream of bytes."""
    mux, com = (0x3F, 0x12) if height == 64 else (0x1F, 0x02)
    return [0xAE, 0xD5, 0x80, 0xA8, mux, 0xD3, 0x00, 0x40, 0x8D, 0x14,
            0x20, 0x00, 0xA1, 0xC8, 0xDA, com, 0x81, 0x7F, 0xA4, 0xA6, 0xAF]


# A 5x7 font of our own, uppercase only (lowercase is shown as uppercase).
_GLYPHS = {
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "#.#.#", ".#.#."],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ".": [".....", ".....", ".....", ".....", ".....", ".##..", ".##.."],
    ",": [".....", ".....", ".....", ".....", ".##..", "..#..", ".#..."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
    "?": [".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    ":": [".....", ".##..", ".##..", ".....", ".##..", ".##..", "....."],
    "'": ["..#..", "..#..", ".#...", ".....", ".....", ".....", "....."],
    "/": [".....", "....#", "...#.", "..#..", ".#...", "#....", "....."],
    "=": [".....", ".....", "#####", ".....", "#####", ".....", "....."],
    "+": [".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."],
}


def glyph_columns(ch):
    """Five column bytes of a character, bit 0 the top row (an SSD1306 page
    byte has its least significant bit at the top)."""
    rows = _GLYPHS.get(ch.upper(), _GLYPHS["?"])
    return [sum(1 << r for r in range(7) if rows[r][c] == "#") for c in range(5)]


def oled_frame(text, height=64):
    """128 x height pixels as height/8 pages of 128 bytes: 21 characters a
    line, lines split at newlines and wrapped."""
    pages = height // 8
    lines = []
    for part in text.split("\n"):
        while len(part) > 21:
            lines.append(part[:21])
            part = part[21:]
        lines.append(part)
    frame = [0] * (128 * pages)
    for p, line in enumerate(lines[:pages]):
        x = 0
        for ch in line:
            for col in glyph_columns(ch) + [0]:
                frame[p * 128 + x] = col
                x += 1
    return frame


def i2c_write(addr, data):
    """fw/i2c_master.s bytecode for one write transaction: START, WRITE n,
    STOP. The firmware pushes one status byte per WRITE (0 = all ACKed)."""
    if len(data) > 254:
        raise ValueError("one WRITE carries at most 255 bytes, the address included")
    return [0x01, 0x03, len(data) + 1, addr << 1] + list(data) + [0x02]


def oled_stream(text, height=64, addr=OLED_ADDR):
    """The whole bytecode: init, the address window, the frame (one write
    per page). Returns (bytes, number of status bytes to expect)."""
    out = i2c_write(addr, [CTRL_CMD] + oled_init_cmds(height))
    out += i2c_write(addr, [CTRL_CMD, 0x21, 0, 127, 0x22, 0, height // 8 - 1])
    frame = oled_frame(text, height)
    for p in range(height // 8):
        out += i2c_write(addr, [CTRL_DATA] + frame[p * 128:(p + 1) * 128])
    return out, 2 + height // 8


# ---- fw/melody.s: LEDs and a tone ---------------------------------------------------

def leds_stream(count=8, grb=(0, 8, 0)):
    """Thread 0: the LED-mode event (mode 1, LEDs 0..count-1 lit) one grid
    tick after start, then the end byte. Completion: 0x00 on outbox 0."""
    if not 1 <= count <= 8:
        raise ValueError("count is 1 to 8")
    g, r, b = grb
    return [3, 1, 0, 1, count - 1, g & 0xFF, r & 0xFF, b & 0xFF, 0xFF]


def tone_segments(hz, seconds, clock_hz=CLOCK_HZ):
    """Thread 1 segments for one square tone: half-period H = clock / (2 hz)
    cycles as k timer ticks of p cycles (k = ceil(H / 65535)), n half-periods
    (even, at most 65534 a segment). Returns (segments, the frequency
    actually produced)."""
    half = clock_hz / (2.0 * hz)
    k = max(1, math.ceil(half / 65535))
    p = int(round(half / k))
    if not (1 <= p <= 65535 and k <= 255):
        raise ValueError("%.3f Hz is out of range" % hz)
    n = 2 * max(1, int(round(hz * seconds)))
    segs = []
    while n:
        m = min(n, 65534)
        segs.append([1, p & 0xFF, p >> 8, k, m & 0xFF, m >> 8])
        n -= m
    return segs, clock_hz / (2.0 * k * p)


def tone_stream(hz=440.0, seconds=2.0, clock_hz=CLOCK_HZ):
    segs, f = tone_segments(hz, seconds, clock_hz)
    return [b for s in segs for b in s] + [0x80], f


# ---- running it on the board --------------------------------------------------------

def _program(name, clock_hz=CLOCK_HZ):
    """fw/NAME assembled with CLK_HZ = clock_hz (D-063)."""
    import keyerasm
    with open(os.path.join(FW, name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": int(clock_hz)})
    return keyerasm.to_list(words, size=max(words) + 1), syms


async def run_on_chip(host, fw, tid, stream, done_bytes, pc=None, clock_hz=CLOCK_HZ):
    """Reset, load fw, fill thread tid's inbox with the start of the stream,
    start the thread (at its label pc), push the rest, then pop done_bytes
    completion bytes. Returns them. The inbox is filled before the start
    because melody.s flags a segment that is not there when due (0xE1): a
    thread started first would wait for the serial link (BUGS 83)."""
    import keyerhost as kh
    words, syms = _program(fw, clock_hz)
    await host.reset()
    await host.stop()
    await host.load_program(words)
    if pc is not None:
        await host.set_pc(tid, syms[pc])
    first = min(len(stream), kh.FIFO_DEPTH)
    await host.push(tid, stream[:first])
    await host.run(1 << tid)
    if first < len(stream):
        await host.push(tid, stream[first:])
    got = await host.pop(tid, done_bytes, wait=True)
    await host.stop()
    return got


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial", required=True, help="the Dock's serial port, e.g. /dev/cu.usbserial-XXXX")
    ap.add_argument("--clock", type=float, default=CLOCK_HZ,
                    help="the chip's clock, Hz (default 60 MHz; the Tang Primer build: 50e6)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("oled", help="text on the SSD1306")
    o.add_argument("text")
    o.add_argument("--height", type=int, choices=(32, 64), default=64)
    o.add_argument("--addr", type=lambda s: int(s, 16), default=OLED_ADDR, help="hex, 3C or 3D")
    le = sub.add_parser("leds", help="light the WS2812 stick")
    le.add_argument("--count", type=int, default=8)
    le.add_argument("--grb", type=int, nargs=3, default=(0, 8, 0), metavar=("G", "R", "B"),
                    help="0-255 each; keep it low (default: dim red)")
    t = sub.add_parser("tone", help="a square tone on the buzzer")
    t.add_argument("--hz", type=float, default=440.0)
    t.add_argument("--seconds", type=float, default=2.0)
    a = ap.parse_args(argv)

    import keyerhost as kh
    clk = int(a.clock)
    host = kh.KeyerHost(kh.SerialTransport(a.serial, clock_hz=clk), poll_limit=200000)
    if a.cmd == "oled":
        stream, n = oled_stream(a.text, a.height, a.addr)
        st = kh.run_sync(run_on_chip(host, "i2c_master.s", 0, stream, n, clock_hz=clk))
        bad = [s for s in st if s]
        if bad:
            print("no ACK from 0x%02X (status %s): check SCL on J4-7, SDA on J4-8, power, "
                  "and try --addr 3D" % (a.addr, " ".join("%02X" % s for s in st)))
            return 1
        print("oled: %d writes ACKed" % n)
    elif a.cmd == "leds":
        st = kh.run_sync(run_on_chip(host, "melody.s", 0, leds_stream(a.count, a.grb), 1, clock_hz=clk))
        print("leds: frame sent (%02X)" % st[0])
    else:
        stream, f = tone_stream(a.hz, a.seconds, clk)
        st = kh.run_sync(run_on_chip(host, "melody.s", 1, stream, 1, pc="t1_init", clock_hz=clk))
        if st[0] != 0:
            print("tone: the host fell behind (%02X)" % st[0])
            return 1
        print("tone: %.3f Hz for %.2f s" % (f, a.seconds))
    return 0


if __name__ == "__main__":
    sys.exit(main())
