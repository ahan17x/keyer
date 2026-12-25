#!/usr/bin/env python3
"""The bench's status between runs, on the bench's own devices: up to
eight lines of text on the OLED (tile 0, fw/i2c_master.s) and the LED
stick in one colour (tile 0, fw/melody.s's LED mode, all 8 LEDs): dim
green for a pass, dim red for a fail, dim blue while a video starts.

Drawn only between runs (each run resets the chip at its start), so it
never shares a recording with a run. If the display or the stick does not
answer, the status says so and the run that follows goes on regardless.

    .venv/bin/python tools/bench_status.py --serial PORT --color green "VIDEO 1" "8.2 PASS"

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CLK = 50_000_000
COLORS = {"green": (8, 0, 0), "red": (0, 8, 0), "blue": (0, 0, 8), "off": (0, 0, 0)}   # GRB, dim
WIDTH = 21                                     # characters a line (bench.py's 5x7 font)
FONT = set(" ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:/-+")


def clean(text):
    """Upper case, only the font's characters, at most a line's width."""
    return "".join(c if c in FONT else " " for c in text.upper())[:WIDTH]


def screen(lines):
    """Eight lines, centred vertically."""
    lines = [clean(t) for t in lines][:8]
    top = (8 - len(lines)) // 2
    return [""] * top + lines + [""] * (8 - top - len(lines))


async def show(host, lines, color):
    """The stick first (melody.s resets the chip and latches its frame; the
    line then stays low), then the display on the same tile."""
    import bench
    import bench_garageband as bg
    import keyerhost as kh
    leds = None
    if color:
        g, r, b = COLORS[color]
        st = await bench.run_on_chip(host, "melody.s", 0, bench.leds_stream(8, (g, r, b)), 1, clock_hz=CLK)
        leds = st[0] == 0
    else:
        await host.reset()
    lane = bg.OledLane(0)
    oled = await lane.start(host, [0b001] * kh.OWN_BYTES, screen(lines), flush=True)
    await host.batch([bg.sel(0b001), ("w", kh.R_CTRL, [0])])
    return oled, leds


def draw(port, lines, color=None):
    """Returns a short line for the log: what the display and stick did."""
    import keyerhost as kh
    try:
        host = kh.KeyerHost(kh.open_serial(port, CLK), poll_limit=200000)
        oled, leds = kh.run_sync(show(host, lines, color))
    except Exception as e:  # noqa: BLE001: the status is never worth a run
        return "status: not shown (%s)" % (str(e)[:80] or type(e).__name__)
    return "status: display %s%s" % ("ACKed" if oled else "NOT ACKed",
                                      "" if color is None else ", stick %s %s" % (color, "set" if leds else "NOT set"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial", required=True)
    ap.add_argument("--color", choices=sorted(COLORS))
    ap.add_argument("lines", nargs="+")
    a = ap.parse_args(argv)
    msg = draw(a.serial, a.lines, a.color)
    print(msg)
    return 0 if "NOT" not in msg and "not shown" not in msg else 1


if __name__ == "__main__":
    sys.exit(main())
