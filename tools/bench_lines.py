#!/usr/bin/env python3
"""The bench's line check (BENCH 8.1, after W13): is every AD3 wire on its pin?

Tile 0 runs fw/lines.s: every output Keyer can drive toggles at a rate of
its own (uio[i] every 2^i ticks of 25 us, uo2 to uo7 every 2^8 to 2^13
ticks). The AD3 records all sixteen lines for a few seconds with the
catalogue's workspace, and each line is judged by its own rate: a wire on
the wrong pin shows another pin's rate, a loose wire none.

DIO 13 to 15 are on ui3 to ui5, inputs: nothing on the bench drives them
(the AD3 only listens), so the check can only show they are quiet (no
short to a toggling line), not that the wire is in its hole.

    .venv/bin/python tools/bench_lines.py --serial PORT
    .venv/bin/python tools/bench_lines.py --csv captures/wf/lines.csv     (judge again)

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

CLOCK = 50_000_000
TICK_NS = 25_000                     # lines.s: T = CLK_HZ / 40000
RATE = 1_000_000
SECONDS = 3
NAME = "lines"
WORKSPACE = os.path.join(ROOT, "tools", "wf", "keyer_catalogue.dwf3work")

# DIO: (Keyer pin, the hole or row, counter bit or None for an input)
EXPECT = {
    0: ("uo3 (MIDI)", "J5-6", 9),
    1: ("uo4 (buzzer)", "the buzzer's row", 10),
    2: ("uo2 (stick)", "the stick's DIN row", 8),
    3: ("uio2 (OLED SCL)", "SCL's row, J4-7", 2),
    4: ("uio3 (OLED SDA)", "SDA's row, J4-8", 3),
    5: ("uio0", "J4-5", 0),
    6: ("uo5", "row 40, J5-8", 11),
    7: ("uo6", "J5-9", 12),
    8: ("uo7", "J5-10", 13),
    9: ("uio4", "J4-9", 4),
    10: ("uio5", "J4-10", 5),
    11: ("uio6", "J4-11", 6),
    12: ("uio7", "J4-12", 7),
    13: ("ui3", "J6-5", None),
    14: ("ui4", "J6-6", None),
    15: ("ui5", "J6-7", None),
}


def half_ns(bit, tick_ns=TICK_NS):
    return (1 << bit) * tick_ns


def judge(t_end, sigs, tick_ns=TICK_NS, sample_ns=1e9 / RATE):
    """[(dio, pin, hole, ok, text)] and whether every line is as expected.
    A line is right when its median time between edges is its own bit's
    (within 5 %), it has at least 4 edges, and it toggles from the start
    of the recording to its end: every gap within 2 samples of the line's
    own, the first edge within one gap of the start and the last within
    one of the end (QA F14: a wire that drops out part of the way)."""
    import ad3_capture as a
    known = {b: d for d, (_, _, b) in EXPECT.items() if b is not None}
    rows = []
    for dio, (pin, hole, bit) in EXPECT.items():
        try:
            e = a.signal(sigs, str(dio))
        except a.Ad3Error:
            rows.append((dio, pin, hole, False, "not in the recording"))
            continue
        times = [t for t, _ in e[1:]]
        gaps = sorted(y - x for x, y in zip(times, times[1:]))
        if bit is None:
            ok = len(times) == 0
            rows.append((dio, pin, hole, ok, "quiet, %s (an input: nothing drives it)" % ("high" if e[0][1] else "low")
                         if ok else "%d edges: something drives an input line" % len(times)))
            continue
        if len(times) < 4:
            rows.append((dio, pin, hole, False, "no toggling (%d edges): the wire is loose or not on %s" % (len(times), hole)))
            continue
        med = gaps[len(gaps) // 2]
        want = half_ns(bit, tick_ns)
        if abs(med - want) <= 0.05 * want:
            tol = 2 * sample_ns
            odd = [g for g in gaps if abs(g - med) > tol]
            holes = []
            if odd:
                holes.append("%d of %d gaps are not its %s (the longest %s)" % (len(odd), len(gaps), fmt(med), fmt(max(odd))))
            if times[0] - e[0][0] > med + tol:
                holes.append("no edge in the first %s" % fmt(times[0] - e[0][0]))
            if t_end - times[-1] > med + tol:
                holes.append("no edge in the last %s" % fmt(t_end - times[-1]))
            if holes:
                rows.append((dio, pin, hole, False, "toggles every %s, as %s, but drops out: %s: the wire is loose"
                             % (fmt(med), pin.split()[0], "; ".join(holes))))
                continue
            rows.append((dio, pin, hole, True, "toggles every %s, as %s" % (fmt(med), pin.split()[0])))
            continue
        near = min(known, key=lambda b: abs(half_ns(b, tick_ns) - med))
        other = EXPECT[known[near]][0].split()[0] if abs(half_ns(near, tick_ns) - med) <= 0.05 * half_ns(near, tick_ns) else None
        rows.append((dio, pin, hole, False, "toggles every %s, which is %s, not %s" % (
            fmt(med), other if other else "no pin's rate", pin.split()[0])))
    return rows, all(r[3] for r in rows)


def fmt(ns):
    return "%.1f ms" % (ns / 1e6) if ns >= 1e6 else "%.0f us" % (ns / 1e3)


def show(rows, ok, out=print):
    out("DIO  pin              hole                 result")
    for dio, pin, hole, good, text in rows:
        out("%-4d %-16s %-20s %s %s" % (dio, pin, hole, "ok  " if good else "FAIL", text))
    out("")
    out("lines OK: every driven line on its pin, the inputs quiet" if ok else "lines NOT OK: check the FAIL lines' wires")


async def start(host, words, syms):
    """Reset; every output pin to tile 0; tile 0 runs lines.s, tiles 1 and 2 stopped."""
    import keyerhost as kh
    await host.reset()
    n, _ = await host.mcid()
    if n != 3:
        raise SystemExit("MCID says %d tiles: load the three-core build (bench ready)" % n)
    await host.own([0b001] * kh.OWN_BYTES)
    hs = [kh.KeyerHost(host.t, core=i, poll_limit=200000) for i in range(3)]
    for h in hs:
        await h.stop()
    await hs[0].load_program(words)
    await hs[0].set_pc(0, syms["start"])
    await hs[0].run(1)
    return hs


async def finish(host, hs):
    await hs[0].stop()
    await host.reset()                 # every uio back to an input


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial")
    ap.add_argument("--csv", help="judge this recording again, without the board")
    ap.add_argument("--seconds", type=float, default=SECONDS)
    a = ap.parse_args(argv)
    import ad3_capture as ad3
    if a.csv:
        t_end, sigs = ad3.read_capture(a.csv)
        rows, ok = judge(t_end, sigs)
        show(rows, ok)
        return 0 if ok else 1
    if not a.serial:
        ap.error("--serial PORT, or --csv FILE")
    import bench
    import keyerhost as kh
    words, syms = bench._program("lines.s", CLOCK)
    host = kh.KeyerHost(kh.open_serial(a.serial, CLOCK), poll_limit=200000)
    print("tile 0: every output toggles at its own rate (fw/lines.s)")
    hs = kh.run_sync(start(host, words, syms))
    try:
        print("AD3: recording all 16 lines, %g s at 1 MHz" % a.seconds)
        env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", WORKSPACE))
        code = subprocess.run(["bash", os.path.join(HERE, "wf_capture.sh"), NAME, str(a.seconds), str(RATE)],
                              cwd=ROOT, env=env).returncode
    finally:
        kh.run_sync(finish(host, hs))
    csv = os.path.join(ROOT, "captures", "wf", NAME + ".csv")
    if code or not os.path.exists(csv):
        print("the AD3 recording failed (captures/wf/%s.status)" % NAME)
        return 1
    t_end, sigs = ad3.read_capture(csv)
    rows, ok = judge(t_end, sigs)
    show(rows, ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
