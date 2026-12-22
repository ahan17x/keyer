"""The melody demo: a note list (tools/tapmelody.py .txt or .mid) compiled
into fw/melody.s's two event streams, streamed to the chip over the Tang
Primer 25K bridge, with the exact cycle of every MIDI start bit and every
buzzer edge it should produce.

    python3 tools/melody.py plan NOTES.txt            what will be played, and when
    (plan and play take --clock HZ, the chip's clock, 60 MHz by default,
    the hardened clock, D-066: the firmware is assembled with CLK_HZ = HZ,
    D-063; the Tang Primer 25K build runs at 50 MHz: --clock 50e6 there)
    python3 tools/melody.py play --serial PORT NOTES.txt [--plan-out plan.json]
    python3 tools/melody.py testnotes -o test.txt     the made-up test sequence

Thread 0 (MIDI on uo3, the WS2812 stick on uo2): a Note-On (9n kk vv, as
an event that also draws the stick: LEDs 0..k lit, k from the pitch, a
colour per pitch class) at each onset, a Note-Off (8n kk 40) at each end,
on a grid of MIDI_DIV cycles = one MIDI bit (FACTS M10; 1600 at 50 MHz,
1920 at 60). Thread 1 (the buzzer,
uo4): a rest segment up to each onset, then a square tone segment of the
note's frequency, 440 * 2 ** ((n - 69) / 12) Hz (FACTS M25).

Times. The plan counts core cycles from the CTRL write that starts both
threads (cycle 0). The offsets below were measured once on the golden
model and are checked by tools/test_melody.py, which runs every plan it
makes on the model and compares every edge with the plan, to the cycle:

  T0_A0     17      the MIDI start bit of grid tick T is at cycle A + 1600 T,
                    A = T0_A0 for the first grid
  FRAME_C   11928   an LED frame drawn at tick F of grid A starts a new grid
                    A' = A + 1600 F + FRAME_C

(the numbers at 50 MHz, where they were measured; set_clock(hz) sets them
for another clock, and the module sets them for DEFAULT_CLOCK_HZ: MIDI_DIV
and the WS2812 bit from fw/melody.s assembled with CLK_HZ = hz, and FRAME_C
moves by 192 times the change of the WS2812 bit, the frame's 8 LEDs of 24
bits; the offsets in instructions do not move)
  T1_O0     42      the first buzzer segment's edge j is at T1_O0 + j k p
  SEG_STEP  42      each segment moves the next one's origin on by n k p + SEG_STEP

Quantization: a MIDI message starts on the 32 us grid, so its onset is
within 16 us of the note's (the grid restarts after each LED frame, at a
time the plan knows). A buzzer onset is within n k cycles of the note's,
the rounding of the rest of n segments of k ticks of p cycles before it
(p even): 4 cycles at most at 50 MHz and 6 at 60 for tools/test_melody.py's
notes; a rest shorter than MIN_REST is dropped (the tone starts late).
The tone's half-period is
an even number of cycles (an odd one would put alternate timer ticks on
the other thread's cycle), which moves the pitch by at most one cycle in
a half-period: 1731 / half-period cents, 0.07 cent at 1 kHz. Each tone
stops at least one of its own half-periods plus GAP_S before the next
one's first edge, so in a capture the gap between two tones is longer
than any half-period and the tones can be told apart.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tapmelody  # noqa: E402

DEFAULT_CLOCK_HZ = 60_000_000           # the chip's clock (D-066)
# CLOCK_HZ, MIDI_DIV and FRAME_C at 50 MHz, where the offsets were measured;
# set_clock(DEFAULT_CLOCK_HZ), after set_clock below, moves them to the default.
CLOCK_HZ = 50_000_000
MIDI_DIV = 1600
T0_A0, FRAME_C = 17, 11928
FRAME_C_50, WS_BIT_50 = FRAME_C, 62     # measured at 50 MHz
T1_O0, SEG_STEP = 42, 42
MSG_TICKS = 30              # three bytes of ten bits
MIN_REST = 64               # cycles: shorter rests are dropped (the tone starts late)
GAP_S = 0.001               # silence between tones, besides a half-period
LEAD_S = 0.5                # the first onset, after the run starts
MAX_WAIT = 65535
CHANNEL = 0                 # MIDI channel 1
OFF_VELOCITY = 0x40

PIPE = 16                   # inbox depth


def set_clock(clock_hz):
    """The plan's clock (D-063): the constants that depend on it, from
    fw/melody.s assembled with CLK_HZ = clock_hz. Returns the symbols."""
    global CLOCK_HZ, MIDI_DIV, FRAME_C
    import keyerasm
    with open(os.path.join(HERE, "..", "fw", "melody.s")) as f:
        _, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": int(clock_hz)})
    CLOCK_HZ, MIDI_DIV = int(clock_hz), syms["MIDI_DIV"]
    FRAME_C = FRAME_C_50 + 192 * (syms["WS_BIT"] - WS_BIT_50)
    return syms


set_clock(DEFAULT_CLOCK_HZ)


def note_hz(n):
    return tapmelody.note_freq(n)


def half_period(hz):
    """(k, p): k ticks of p cycles, p even, k * p closest to clock / 2 hz."""
    half = CLOCK_HZ / (2.0 * hz)
    k = max(1, math.ceil(half / 65534))
    p = 2 * int(round(half / k / 2))
    if not (2 <= p <= 65534 and k <= 255):
        raise ValueError("%.3f Hz is out of range" % hz)
    return k, p


def rest_segment(length):
    """(n, k, p) with n k p as close to `length` cycles as p even allows."""
    n = max(1, math.ceil(length / (255 * 65534)))
    k = max(1, math.ceil(length / (n * 65534)))
    p = 2 * int(round(length / (n * k) / 2))
    return n, k, max(2, p)


def colour(note):
    """A dim colour per pitch class (G, R, B), at most 16 a channel."""
    h = (note % 12) / 12.0
    r = max(0.0, 1 - abs(h * 3 - 0) * 2) + max(0.0, 1 - abs(h * 3 - 3) * 2)
    g = max(0.0, 1 - abs(h * 3 - 1) * 2)
    b = max(0.0, 1 - abs(h * 3 - 2) * 2)
    return tuple(int(round(16 * min(1.0, c))) for c in (g, r, b))


def compile_notes(notes, lead_s=LEAD_S, leds=True):
    """Returns the plan: a dict with the two byte streams and what the pins
    should show (every number in cycles from the run)."""
    notes = list(notes)
    tapmelody.check_notes(notes)
    lo = min(n.note for n in notes)
    hi = max(n.note for n in notes)
    lead = int(round(lead_s * CLOCK_HZ))
    ev0, ev1 = [], []
    midi, tones, frames, late = [], [], [], []

    # ---- thread 0 -------------------------------------------------------------
    A, D = T0_A0, 0

    def frame_event(kind, w, body):
        nonlocal A, D
        ev0.extend([kind, w & 0xFF, w >> 8] + body)

    def wait_for(c):
        """Ticks to wait from D so that the start bit is at or after c; long
        waits are split with redraw events (type 3, the current LEDs)."""
        nonlocal A, D
        while True:
            T = max(D + 1, int(round((c - A) / MIDI_DIV)))
            if T - D <= MAX_WAIT:
                return T
            w = MAX_WAIT - 1
            frame_event(3, w, [cur_mode] + list(cur_leds))
            F = D + w + 1
            frames.append(A + MIDI_DIV * F - T0_A0)
            A, D = A + MIDI_DIV * F + FRAME_C, 0

    cur_mode, cur_leds = 1, (0, 0, 0, 0)
    # the stick dark first (mode 1: LEDs 0..k)
    frame_event(3, 1, [1, 0, 0, 0, 0])
    frames.append(A + MIDI_DIV * 2 - T0_A0)
    A, D = A + MIDI_DIV * 2 + FRAME_C, 0

    msgs = []
    for i, n in enumerate(notes):
        on = lead + int(round(n.onset * CLOCK_HZ))
        off = lead + int(round((n.onset + n.duration) * CLOCK_HZ))
        if i + 1 < len(notes):   # the Note-Off leaves the next Note-On its tick
            nxt_on = lead + int(round(notes[i + 1].onset * CLOCK_HZ))
            off = min(off, nxt_on - (MSG_TICKS + 1) * MIDI_DIV)
        msgs.append((on, "on", i, n))
        msgs.append((off, "off", i, n))
    msgs.sort(key=lambda m: (m[0], m[1] == "on"))
    for want, kind, i, n in msgs:
        T = wait_for(want)
        w = T - D
        start = A + MIDI_DIV * T
        if kind == "on":
            k = 0 if hi == lo else int(round(7 * (n.note - lo) / (hi - lo)))
            g, r, b = colour(n.note) if leds else (0, 0, 0)
            body = [0x90 | CHANNEL, n.note, n.velocity]
            frame_event(1, w, body + [k, g, r, b])
            cur_leds = (k, g, r, b)
            F = T + MSG_TICKS + 1
            frames.append(A + MIDI_DIV * F - T0_A0)
            A, D = A + MIDI_DIV * F + FRAME_C, 0
        else:
            body = [0x80 | CHANNEL, n.note, OFF_VELOCITY]
            frame_event(2, w, body)
            D = T + MSG_TICKS
        midi.append({"cycle": start, "bytes": body, "note": i, "kind": kind,
                     "error": start - want})
    # the stick dark at the end
    frame_event(3, 1, [1, 0, 0, 0, 0])
    frames.append(A + MIDI_DIV * (D + 2) - T0_A0)
    ev0.append(0xFF)

    # ---- thread 1 -------------------------------------------------------------
    O = T1_O0
    hps = [half_period(note_hz(n.note)) for n in notes]
    ons = [lead + int(round(n.onset * CLOCK_HZ)) for n in notes]
    for i, n in enumerate(notes):
        k, p = hps[i]
        kp = k * p
        on = ons[i]
        rest = on - O - SEG_STEP - kp
        if rest >= MIN_REST:
            rn, rk, rp = rest_segment(rest)
            ev1.extend([0, rp & 0xFF, rp >> 8, rk, rn & 0xFF, rn >> 8])
            O += rn * rk * rp + SEG_STEP
        elif rest < 0:
            late.append(("tone", i, -rest))
        first = O + kp
        hp = int(n.duration * CLOCK_HZ // kp)
        if i + 1 < len(notes):
            # the next tone's segment starts one of its half-periods before
            # its first edge, after a rest of at least MIN_REST
            k2, p2 = hps[i + 1]
            gap = max(MIN_REST + k2 * p2, kp + int(GAP_S * CLOCK_HZ))
            hp = min(hp, (ons[i + 1] - first - 2 * SEG_STEP - gap + kp) // kp)
        hp = max(2, hp - hp % 2)
        tones.append({"note": i, "first_edge": first, "half": kp, "k": k, "p": p,
                      "half_periods": hp, "hz": CLOCK_HZ / (2.0 * kp),
                      "target_hz": note_hz(n.note), "error": first - on})
        while hp:
            m = min(hp, 65534)
            ev1.extend([1, p & 0xFF, p >> 8, k, m & 0xFF, m >> 8])
            O += m * kp + SEG_STEP
            hp -= m
    ev1.append(0x80)
    return {"clock_hz": CLOCK_HZ, "lead": lead, "ev0": ev0, "ev1": ev1, "midi": midi,
            "tones": tones, "frames": frames, "late": late,
            "notes": [list(n) for n in notes]}


def summary(plan):
    lines = []
    m_err = [abs(m["error"]) for m in plan["midi"] if m["kind"] == "on"]
    t_err = [abs(t["error"]) for t in plan["tones"]]
    cents = [1200 * math.log2(t["hz"] / t["target_hz"]) for t in plan["tones"]]
    lines.append("%d notes, %d MIDI messages, %d LED frames; streams %d + %d bytes"
                 % (len(plan["notes"]), len(plan["midi"]), len(plan["frames"]),
                    len(plan["ev0"]), len(plan["ev1"])))
    lines.append("MIDI onsets within %.1f us of the notes; buzzer onsets within %.2f us; "
                  "pitch within %.4f cent" % (max(m_err) / 50, max(t_err) / 50,
                                              max(abs(c) for c in cents)))
    end = max(plan["midi"][-1]["cycle"], plan["tones"][-1]["first_edge"]
              + plan["tones"][-1]["half"] * plan["tones"][-1]["half_periods"])
    lines.append("ends %.3f s after the run starts" % (end / CLOCK_HZ))
    if plan["late"]:
        lines.append("late: %s" % plan["late"])
    return "\n".join(lines)


def test_notes():
    """A short made-up sequence for the tests (not from any song): a few
    leaps, a repeated pitch, a legato pair, notes from 0.08 s to 0.5 s."""
    N = tapmelody.Note
    return [N(0.000, 0.250, 62, 100), N(0.300, 0.120, 69, 90), N(0.450, 0.080, 69, 80),
            N(0.560, 0.200, 57, 100), N(0.760, 0.150, 74, 110), N(0.950, 0.500, 65, 70)]


EVENT_SIZE = {0: {1: 10, 2: 6, 3: 8}, 1: {}}


def events(stream, tid):
    """Split a thread's byte stream into its events (fw/melody.s formats:
    thread 0 types 1, 2, 3 and the end byte; thread 1 six-byte segments and
    the end byte)."""
    out, i = [], 0
    while i < len(stream):
        b = stream[i]
        n = 1 if b >= 0x80 else EVENT_SIZE[tid].get(b, 6 if tid else None)
        if n is None:
            raise ValueError("thread %d: no event type %d at byte %d" % (tid, b, i))
        out.append(stream[i:i + n])
        i += n
    return out


# ---- streaming ----------------------------------------------------------------------

async def play(host, plan, log=print, clock=time.time):
    """Load, prefill both inboxes, start both threads in one CTRL write, and
    keep both inboxes topped up. Returns the flags the threads pushed.
    `clock` gives seconds for the final wait (the chip's time when the chip
    is simulated, as song.play takes it)."""
    from bench import _program
    words, syms = _program("melody.s", plan["clock_hz"])
    await host.reset()
    await host.stop()
    await host.load_program(words)
    await host.set_pc(1, syms["t1_init"])
    q = {0: events(plan["ev0"], 0), 1: events(plan["ev1"], 1)}

    async def top_up(tid, free):
        """Whole events only: a thread never waits on the rest of an event
        whose first bytes it has popped (that wait would move its edges
        with no flag)."""
        out = []
        while q[tid] and len(out) + len(q[tid][0]) <= free:
            out += q[tid].pop(0)
        if out:
            await host.write(_inbox(tid), out)

    await top_up(0, PIPE)
    await top_up(1, PIPE)
    await host.run(3)
    flags = {0: [], 1: []}
    while q[0] or q[1]:
        lv = await host.levels()
        for tid in (0, 1):
            await top_up(tid, PIPE - lv[2 * tid])
            if lv[1 + 2 * tid]:
                flags[tid] += await host.read(_outbox(tid), lv[1 + 2 * tid])
    deadline = clock() + plan["midi"][-1]["cycle"] / plan["clock_hz"] + 5
    while not (0 in flags[0] and 0 in flags[1]) and clock() < deadline:
        lv = await host.levels()
        for tid in (0, 1):
            if lv[1 + 2 * tid]:
                flags[tid] += await host.read(_outbox(tid), lv[1 + 2 * tid])
    await host.stop()
    return flags


def _inbox(tid):
    import keyerhost as kh
    return kh.R_INBOX0 + 2 * tid


def _outbox(tid):
    import keyerhost as kh
    return kh.R_OUTBOX0 + 2 * tid


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="print what the notes will play as")
    p.add_argument("notes")
    p.add_argument("-o", "--output", help="write the plan as JSON")
    p.add_argument("--clock", type=float, default=DEFAULT_CLOCK_HZ,
                   help="the chip's clock, Hz (default 60 MHz; the Tang Primer build: 50e6)")
    pl = sub.add_parser("play", help="play the notes on the board")
    pl.add_argument("notes")
    pl.add_argument("--serial", required=True)
    pl.add_argument("--plan-out", help="write the plan as JSON (for ad3_report.py)")
    pl.add_argument("--no-leds", action="store_true")
    pl.add_argument("--clock", type=float, default=DEFAULT_CLOCK_HZ,
                   help="the chip's clock, Hz (default 60 MHz; the Tang Primer build: 50e6)")
    t = sub.add_parser("testnotes", help="write the made-up test sequence")
    t.add_argument("-o", "--output", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "testnotes":
        tapmelody.write_notelist(a.output, test_notes())
        print(a.output)
        return 0
    set_clock(a.clock)
    plan = compile_notes(tapmelody.load_any(a.notes), leds=not getattr(a, "no_leds", False))
    print(summary(plan))
    out = a.output if a.cmd == "plan" else a.plan_out
    if out:
        with open(out, "w") as f:
            json.dump(plan, f, indent=1)
    if a.cmd == "plan":
        return 0
    import keyerhost as kh
    host = kh.KeyerHost(kh.SerialTransport(a.serial, clock_hz=plan["clock_hz"]), poll_limit=200000)
    flags = kh.run_sync(play(host, plan))
    bad = [b for b in flags[0] + flags[1] if b]
    print("flags: thread 0 %s, thread 1 %s" % (flags[0], flags[1]))
    if bad:
        print("the host fell behind: 0xE0 = a MIDI event late, 0xE1 = a buzzer segment late")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
