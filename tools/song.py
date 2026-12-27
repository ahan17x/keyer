"""The song demo (DECISIONS D-058): a whole MIDI file sent by the chip as
MIDI, every message at a planned cycle, with the buzzer playing the top
line and the WS2812 stick following it; fw/song.s, streamed over the Tang
Primer 25K bridge. Then the AD3's capture turned back into a .mid and
checked against the plan and the file.

    python3 tools/song.py plan SONG.mid [--plan-out plan.json] [--seconds S]   what will happen, and when
    python3 tools/song.py feed SONG.mid [--tx-ms 6.3]            the host feed model: slack per event
    python3 tools/song.py play --serial PORT SONG.mid [--plan-out plan.json]
    python3 tools/song.py check CAPTURE.csv --plan plan.json -o out.mid [--wav buz.wav] [--midi-ch none]

plan, feed and play take --clock HZ, the chip's clock (60 MHz by default,
the hardened clock, DECISIONS D-066): the firmware is assembled with
CLK_HZ = HZ (D-063). The Tang Primer 25K build runs at 50 MHz: --clock 50e6
there.

Thread 0 sends every channel message of the file in file order. Messages
in the same file tick go out back to back. A status byte equal to the one
sent before it is left out (running status), so each message is two bytes
on the wire unless its status changed. The messages themselves are the
file's.

Thread 1 plays the top line (the highest note of each onset group, between
TOP_LO and TOP_HI, cut at the next chosen onset) on the buzzer. Before
each tone it draws an LED frame: LEDs 0..k lit, k from the pitch, a dim
colour per pitch class (melody.colour).

Times. The plan counts core cycles from the CTRL write that starts both
threads (cycle 0). The offsets were measured once on the golden model.
tools/test_song.py checks them by running plans on the model and comparing
every edge, to the cycle:

  T0_A0       13     the MIDI start bit of grid tick T is at cycle T0_A0 + 1600 T
  T1_O0       48     thread 1's first event starts at origin O = T1_O0. A
                     segment's edge j is at O + j k p, and the next event's
                     origin is O + n k p + SEG_STEP
  SEG_STEP    46
  FRAME_STEP  11980  an LED frame at origin O: its first rise at O + FRAME_OFF,
  FRAME_OFF   32     the next origin O + FRAME_STEP

(the numbers at 50 MHz, where they were measured; set_clock(hz) sets them
for another clock, and the module sets them for DEFAULT_CLOCK_HZ, from
fw/song.s assembled with CLK_HZ = hz: MIDI_DIV; FRAME_OFF moved by two
cycles a slot of WS_K2, the wait before the first rise, and FRAME_STEP by
that and by 192 times the change of the WS2812 bit; the offsets in
instructions do not move)

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import bisect
import json
import math
import os
import struct
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import melody  # noqa: E402
import tapmelody  # noqa: E402

DEFAULT_CLOCK_HZ = 60_000_000   # the chip's clock (D-066)
# CLOCK_HZ, MIDI_DIV, FRAME_STEP, FRAME_OFF, HOLD_MARGIN and LONG_REST at
# 50 MHz, where the offsets were measured; set_clock(DEFAULT_CLOCK_HZ), after
# LONG_REST below, moves them to the default.
CLOCK_HZ = 50_000_000
MIDI_DIV = 1600
T0_A0 = 13
T1_O0, SEG_STEP = 48, 46
FRAME_STEP, FRAME_OFF = 11980, 32
FRAME_STEP_50, FRAME_OFF_50, WS_BIT_50, WS_K2_50 = FRAME_STEP, FRAME_OFF, 62, 13   # measured at 50 MHz
BIT_TICKS = 10              # ticks per byte on the wire (8N1)
MAX_WAIT = 0x1FFF           # thread 0: the longest wait in one event, 13 bits
SHORT_WAIT = 0x1F           # waits up to this fit in the event's first byte
PIPE = 16                   # inbox depth
# One host loop is one batch of at most BATCH_MAX request bytes: two full
# inbox writes (4 + 16 each) and a levels read, in one round trip of the
# serial link (keyerhost.BRIDGE_WINDOW is 48). The plan is made safe for
# loops of up to FEED_TX_MAX. Measured on the Dock, 500 batches of 48
# bytes: 6.0 ms median, 6.4 ms p99, 11.0 ms the longest.
FEED_TX_MAX = 0.008
BATCH_MAX = 48
READ_LEVELS_BYTES = 8       # 'X', length, command, four data bytes
HOLD_MARGIN = 32 * MIDI_DIV  # a held message gets this much slack beyond the model's (about 1 ms)
MIN_REST = 64               # cycles
GAP_S = 0.001               # silence between two tones, besides a half-period
LEAD_S = 0.5                # the first event's time after the run starts
TOP_LO, TOP_HI = 58, 86     # D-058: the top line's pitch range
GROUP_S = 0.030             # onsets this close are one chord
MIN_NOTE_S = 0.030          # top-line notes shorter than this are dropped
POP0_MARGIN = 400           # cycles: thread 0 pops an event at least this long before its tick
POP1_MARGIN = 100           # cycles: thread 1 pops an event this long before its origin
DATA_LEN = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}


# ---- the file -------------------------------------------------------------------------

def set_clock(clock_hz):
    """The plan's clock (D-063): every constant that depends on it, here and
    in tools/melody.py (the buzzer's half-periods), from fw/song.s
    assembled with CLK_HZ = clock_hz. Returns the symbols."""
    global CLOCK_HZ, MIDI_DIV, FRAME_STEP, FRAME_OFF, HOLD_MARGIN, LONG_REST
    import keyerasm
    with open(os.path.join(HERE, "..", "fw", "song.s")) as fh:
        _, syms, _ = keyerasm.assemble(fh.read(), symbols={"CLK_HZ": int(clock_hz)})
    melody.set_clock(clock_hz)
    CLOCK_HZ, MIDI_DIV = int(clock_hz), syms["MIDI_DIV"]
    k2 = 2 * (syms["WS_K2"] - WS_K2_50)
    FRAME_OFF = FRAME_OFF_50 + k2
    FRAME_STEP = FRAME_STEP_50 + 192 * (syms["WS_BIT"] - WS_BIT_50) + k2
    HOLD_MARGIN = 32 * MIDI_DIV
    LONG_REST = 50 * CLOCK_HZ // 1000
    return syms


def read_messages(data):
    """Every channel message of a format 0 or 1 SMF, in time order (file
    order within a tick, tracks in order): {'division', 'tempos', 'messages':
    [(seconds, tick, [status, data...])]}. Running status in the file is
    expanded. Meta events and sysex are skipped (the tempo map is used)."""
    i, hdr, tracks = 0, None, []
    while i + 8 <= len(data):
        ctype, clen = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + clen]
        if len(body) != clen:
            raise ValueError("truncated chunk")
        if ctype == b"MThd":
            hdr = struct.unpack(">HHH", body[:6])
        elif ctype == b"MTrk":
            tracks.append(body)
        i += 8 + clen
    if hdr is None:
        raise ValueError("no MThd chunk")
    fmt, _, division = hdr
    if fmt not in (0, 1) or division & 0x8000:
        raise ValueError("only format 0 or 1 with ticks per quarter")
    msgs, tempos = [], []
    for ti, trk in enumerate(tracks):
        j = tick = 0
        status = None
        k = 0
        while j < len(trk):
            delta, j = tapmelody._read_vlq(trk, j)
            tick += delta
            b0 = trk[j]
            if b0 == 0xFF:
                mtype = trk[j + 1]
                mlen, j = tapmelody._read_vlq(trk, j + 2)
                if mtype == 0x51 and mlen >= 3:
                    tempos.append((tick, int.from_bytes(trk[j:j + 3], "big")))
                j += mlen
                if mtype == 0x2F:
                    break
                continue
            if b0 in (0xF0, 0xF7):
                slen, j = tapmelody._read_vlq(trk, j + 1)
                j += slen
                status = None
                continue
            if b0 & 0x80:
                status = b0
                j += 1
            elif status is None:
                raise ValueError("data byte without a running status")
            n = DATA_LEN[status >> 4]
            msgs.append((tick, ti, k, [status] + list(trk[j:j + n])))
            j += n
            k += 1
    tempos.sort()
    msgs.sort(key=lambda m: (m[0], m[1], m[2]))
    out = [(tapmelody.ticks_to_seconds(t, division, tempos), t, b) for t, _, _, b in msgs]
    return {"division": division, "tempos": tempos, "messages": out}


def notes_of(messages):
    """tapmelody Notes from Note-On/Note-Off pairs (first on, first off)."""
    open_, out = {}, []
    for t, _, b in messages:
        kind, key = b[0] >> 4, b[1] if len(b) > 1 else None
        if kind == 0x9 and b[2] > 0:
            open_.setdefault((b[0] & 15, key), []).append((t, b[2]))
        elif kind in (0x8, 0x9) and open_.get((b[0] & 15, key)):
            on, vel = open_[(b[0] & 15, key)].pop(0)
            out.append(tapmelody.Note(round(on, 6), round(t - on, 6), key, vel))
    return sorted(out)


def top_line(notes, lo=TOP_LO, hi=TOP_HI, group_s=GROUP_S, min_s=MIN_NOTE_S):
    """One note per onset group: the highest in [lo, hi], cut 2 ms before
    the next chosen onset. Notes left shorter than min_s are dropped."""
    groups, cur = [], []
    for n in sorted(notes, key=lambda n: n.onset):
        if cur and n.onset - cur[0].onset > group_s:
            groups.append(cur)
            cur = []
        cur.append(n)
    if cur:
        groups.append(cur)
    chosen = []
    for g in groups:
        c = [n for n in g if lo <= n.note <= hi]
        if c:
            chosen.append(max(c, key=lambda n: (n.note, n.velocity)))
    out = []
    for i, n in enumerate(chosen):
        end = n.onset + n.duration
        if i + 1 < len(chosen):
            end = min(end, chosen[i + 1].onset - 0.002)
        if end - n.onset >= min_s:
            out.append(tapmelody.Note(round(n.onset, 6), round(end - n.onset, 6), n.note, n.velocity))
    return out


# ---- the plan -------------------------------------------------------------------------

LONG_REST = 50 * CLOCK_HZ // 1000   # rests longer than this are split (50 ms)
set_clock(DEFAULT_CLOCK_HZ)


def rest_segments(rest):
    """Rest segments (n, k, p) for `rest` cycles, SEG_STEP included between
    two of them. Up to LONG_REST, one segment: its error is at most k
    cycles (k <= 39 there, under 1 us). Longer: a short exact segment
    (n = k = 1), then the long one, so the long one is played while the
    host fills the inbox with the frame and tone that follow. Then the
    total is within one cycle (p even, as for tones)."""
    if rest <= LONG_REST:
        n, k, p = melody.rest_segment(rest)
        return [(n, k, p)]
    n, k, p = melody.rest_segment(rest - SEG_STEP - 32768)
    left = rest - n * k * p - SEG_STEP
    return [(1, 1, 2 * int(round(left / 2))), (n, k, p)]


def _ev0_head(n, wait):
    """fw/song.s thread 0: the event's first byte(s) for n wire bytes after
    `wait` ticks: h = n:2 long:1 w:5, then w_lo if long."""
    if wait <= SHORT_WAIT:
        return [n << 6 | wait]
    return [n << 6 | 0x20 | wait >> 8, wait & 0xFF]


def compile_song(messages, buzzer, lead_s=LEAD_S, hold=None):
    """messages: [(seconds, tick, bytes)] in order; buzzer: monophonic Notes.
    hold: {message index: earliest grid tick} (see plan_safe). Returns the
    plan: both event streams, split into events with the cycle by which
    each must be in the inbox, and every pin event's cycle."""
    hold = hold or {}
    lead = int(round(lead_s * CLOCK_HZ))

    # ---- thread 0 ---------------------------------------------------------------------
    ev0, need0, pop0, midi = [], [], [], []
    D, last_status = 0, None
    ev0_msg = []
    for mi, (t, tick, b) in enumerate(messages):
        want = lead + int(round(t * CLOCK_HZ))
        T = max(D + 1, int(round((want - T0_A0) / MIDI_DIV)), hold.get(mi, 0))
        while T - D > MAX_WAIT:
            ev0.append(_ev0_head(0, MAX_WAIT))
            ev0_msg.append(None)
            need0.append(T0_A0 + MIDI_DIV * D)       # popped right after the last event
            pop0.append(T0_A0 + MIDI_DIV * D)
            D += MAX_WAIT
        wire = b[1:] if b[0] == last_status else list(b)
        last_status = b[0]
        w = T - D
        ev0.append(_ev0_head(len(wire), w) + wire)
        ev0_msg.append(mi)
        pop0.append(T0_A0 + MIDI_DIV * D)            # the thread pops it when the last one ends
        start = T0_A0 + MIDI_DIV * T
        need0.append(start - POP0_MARGIN)
        midi.append({"cycle": start, "bytes": list(b), "wire": wire, "tick": tick,
                     "want": want, "error": start - want, "grid": T, "held": mi in hold})
        D = T + BIT_TICKS * len(wire)
    ev0.append([0])
    ev0_msg.append(None)
    need0.append(None)
    pop0.append(T0_A0 + MIDI_DIV * D)

    # ---- thread 1 ---------------------------------------------------------------------
    buzzer = list(buzzer)
    tapmelody.check_notes(buzzer)
    ev1, need1, tones, frames, late = [], [], [], [], []
    O = T1_O0
    lo = min((n.note for n in buzzer), default=0)
    hi = max((n.note for n in buzzer), default=0)

    def frame(mask, grb):
        nonlocal O
        g, r, b = (min(15, c) for c in grb)
        grb = (g, r, b)
        ev1.append([2, mask, g << 4 | r, b])
        need1.append(O - POP1_MARGIN)
        frames.append({"cycle": O + FRAME_OFF, "mask": mask, "grb": list(grb)})
        O += FRAME_STEP

    def segment(flags, p, k, n):
        nonlocal O
        ev1.append([flags, p & 0xFF, p >> 8, k, n & 0xFF, n >> 8])
        need1.append(O - POP1_MARGIN)
        O += n * k * p + SEG_STEP

    frame(0, (0, 0, 0))
    hps = [melody.half_period(melody.note_hz(n.note)) for n in buzzer]
    ons = [lead + int(round(n.onset * CLOCK_HZ)) for n in buzzer]
    for i, n in enumerate(buzzer):
        k, p = hps[i]
        kp = k * p
        rest = ons[i] - O - SEG_STEP - FRAME_STEP - kp
        if rest >= MIN_REST:
            for rn, rk, rp in rest_segments(rest):
                segment(0, rp, rk, rn)
        elif rest < 0:
            late.append(("tone", i, -rest))
        kk = 0 if hi == lo else int(round(7 * (n.note - lo) / (hi - lo)))
        frame((1 << (kk + 1)) - 1, melody.colour(n.note))
        first = O + kp
        hp = int(n.duration * CLOCK_HZ // kp)
        if i + 1 < len(buzzer):
            k2, p2 = hps[i + 1]
            kp2 = k2 * p2
            # room for the next rest (at least MIN_REST), frame and tone start
            room = ons[i + 1] - kp2 - FRAME_STEP - MIN_REST - 2 * SEG_STEP - (first - kp)
            # and a silence of a half-period plus GAP_S before its first edge
            quiet = ons[i + 1] - first - kp - int(GAP_S * CLOCK_HZ)
            hp = min(hp, room // kp, quiet // kp + 1)
        hp = max(2, hp - hp % 2)
        tones.append({"note": i, "first_edge": first, "half": kp, "k": k, "p": p,
                      "half_periods": hp, "hz": CLOCK_HZ / (2.0 * kp),
                      "target_hz": melody.note_hz(n.note), "error": first - ons[i]})
        while hp:
            m = min(hp, 65534)
            segment(1, p, k, m)
            hp -= m
    frame(0, (0, 0, 0))
    ev1.append([0x80])
    need1.append(None)
    end = max(midi[-1]["cycle"] + MIDI_DIV * BIT_TICKS * len(midi[-1]["wire"]) if midi else 0, O)
    return {"clock_hz": CLOCK_HZ, "lead": lead, "ev0": ev0, "ev1": ev1,
            "need0": need0, "need1": need1, "pop0": pop0, "ev0_msg": ev0_msg, "midi": midi, "tones": tones,
            "frames": frames, "late": late, "end": end,
            "buzzer": [list(n) for n in buzzer]}


def feed_bound(plan, tx_max=FEED_TX_MAX):
    """The latest each event can arrive, whatever the loops' phase, if no
    loop takes longer than tx_max (L). Per inbox, in order: event k fits
    once the event that must leave before it (lo) has been popped, at F =
    max(lo's pop, lo's arrival). If k-1 was written from a read at W and
    F <= W, k went in the same write (that read showed the room, and a
    batch has room for a whole inbox of each thread). Otherwise the first
    read after F, at most L later, sees the room: W = F + L. The write
    from a read lands by the end of the next loop: arrival = W + L.
    Events in the prefill arrive before the run. Returns [(tid, index,
    cycles late)] for events needed before their arrival bound."""
    L = int(round(tx_max * CLOCK_HZ))
    late = []
    for tid, ev, need, pop in ((0, plan["ev0"], plan["need0"], plan["pop0"]),
                               (1, plan["ev1"], plan["need1"], plan["need1"])):
        pre = _pick([(e, None) for e in ev], 0, PIPE)
        arrive = [0] * len(ev)
        lo, acc, W = -1, 0, -math.inf   # events lo+1 .. k fit in the inbox (acc bytes)
        for k in range(len(ev)):
            acc += len(ev[k])
            while acc > PIPE:
                lo += 1
                acc -= len(ev[lo])
            if k < pre:
                continue
            F = 0 if lo < 0 else max(pop[lo] if pop[lo] is not None else 0, arrive[lo])
            W = W if F <= W else F + L
            arrive[k] = W + L
            if need[k] is not None and arrive[k] > need[k]:
                late.append((tid, k, arrive[k] - need[k]))
    return late


def plan_safe(messages, buzzer, lead_s=LEAD_S, tx_max=FEED_TX_MAX, rounds=200):
    """compile_song, then hold back each message that feed_bound says could
    arrive late: it is planned that much later plus HOLD_MARGIN, so it goes
    out whole at a planned cycle and the thread raises no flag. Repeats
    until nothing can be late. Raises if a thread 1 (buzzer) event can be
    late: those are never held."""
    hold = {}
    for _ in range(rounds):
        plan = compile_song(messages, buzzer, lead_s, hold)
        late = feed_bound(plan, tx_max)
        if any(tid == 1 for tid, _, _ in late):
            raise ValueError("the buzzer stream cannot be fed with %.1f ms round trips" % (tx_max * 1e3))
        if not late:
            plan["feed_tx_max"] = tx_max
            return plan
        for _, j, c in late:
            mi = plan["ev0_msg"][j]
            if mi is None:              # a filler: hold the message before it
                mi = next((plan["ev0_msg"][k] for k in range(j - 1, -1, -1)
                           if plan["ev0_msg"][k] is not None), None)
            if mi is not None:
                T = plan["midi"][mi]["grid"]
                hold[mi] = max(hold.get(mi, 0), T + math.ceil((c + HOLD_MARGIN) / MIDI_DIV))
    raise ValueError("no safe plan after %d rounds" % rounds)


# Trimming (D-059, Ahan: "cut all the useless stuff from the midi file ... as
# long as it still plays fully in garage band"; he listened to the result).
TRIM_CC = (2, 91, 93, 121)  # breath, reverb and chorus amounts, reset all controllers
DRUM_CH = 9                 # the channel shown as a drum kit in GarageBand (channel 10)
SETUP_STEP_S = 0.004        # setup messages in the lead-in, one per step


def zero_length_notes(messages):
    """Indices of Note-On/Note-Off pairs on one channel and key within one
    tick (a note of no length: nothing sounds)."""
    drop, open_ = set(), {}
    for i, (_, tick, b) in enumerate(messages):
        if b[0] >> 4 not in (0x8, 0x9):
            continue
        key = (b[0] & 15, b[1])
        if b[0] >> 4 == 0x9 and b[2] > 0:
            open_.setdefault(key, []).append(i)
        elif open_.get(key):
            j = open_[key][-1]
            if messages[j][1] == tick:
                open_[key].pop()
                drop |= {i, j}
            else:
                open_[key].pop(0)
    return drop


def trim_messages(messages):
    """The messages less those that do not change what plays: notes of no
    length, the controllers in TRIM_CC, and the drum channel's Note-Offs."""
    zl = zero_length_notes(messages)
    out = []
    for i, x in enumerate(messages):
        b = x[2]
        kind = b[0] >> 4
        if i in zl or (kind == 0xB and b[1] in TRIM_CC):
            continue
        if (b[0] & 15) == DRUM_CH and (kind == 0x8 or (kind == 0x9 and b[2] == 0)):
            continue
        out.append(x)
    return out


def setup_in_lead(messages, lead_s=LEAD_S, step_s=SETUP_STEP_S):
    """The messages at the first tick that are not notes (instrument,
    volume, pan) moved into the lead-in, one every step_s from 20 ms after
    the run starts, in their order, so the first notes are not queued
    behind them. Returns the messages and how many were moved."""
    if not messages:
        return messages, 0
    k0 = messages[0][1]
    first = [x for x in messages if x[1] == k0]
    setup = [x for x in first if x[2][0] >> 4 not in (0x8, 0x9)]
    if not setup:
        return messages, 0
    t0 = -lead_s + 0.02
    if t0 + step_s * len(setup) > messages[0][0]:
        raise ValueError("%d setup messages do not fit in the lead-in" % len(setup))
    moved = [(t0 + i * step_s, x[1], x[2]) for i, x in enumerate(setup)]
    return moved + [x for x in messages if not (x[1] == k0 and x[2][0] >> 4 not in (0x8, 0x9))], len(setup)


def first_seconds(messages, seconds):
    """The messages before `seconds` into the song, and a Note-Off at
    `seconds` for every note still sounding then (the drums' notes are left
    alone: a trimmed file has no Note-Offs on that channel). For a run of
    part of a song (tools/bench_multi.py, plan --seconds)."""
    kept = [x for x in messages if x[0] < seconds]
    open_ = {}
    for _, _, b in kept:
        kind = b[0] >> 4
        if kind not in (0x8, 0x9) or (b[0] & 15) == DRUM_CH:
            continue
        key = (b[0] & 15, b[1])
        if kind == 0x9 and b[2] > 0:
            open_[key] = open_.get(key, 0) + 1
        elif open_.get(key):
            open_[key] -= 1
    tick = kept[-1][1] if kept else 0
    offs = [(float(seconds), tick, [0x80 | ch, key, 0])
            for (ch, key), n in sorted(open_.items()) for _ in range(n)]
    return kept + offs


def octave_shift(notes, octaves, lo=TOP_LO, hi=TOP_HI):
    """The buzzer's notes moved by whole octaves (the MIDI is not changed).
    octaves: an int, or "auto": the one shift for the whole song that puts
    the most notes inside [lo, hi], the smallest such shift if several do.
    Then any note still outside is moved alone, by octaves, to the nearest
    octave inside. Returns (notes, the shift in octaves, notes moved alone)."""
    if octaves == "auto":
        octaves = min(range(-4, 5), key=lambda k: (sum(not lo <= n.note + 12 * k <= hi for n in notes), abs(k)))
    out, alone = [], 0
    for n in notes:
        key = n.note + 12 * octaves
        while key < lo:
            key += 12
        while key > hi:
            key -= 12
        alone += key != n.note + 12 * octaves
        out.append(n._replace(note=key))
    return out, octaves, alone


def plan_file(path, lead_s=LEAD_S, seconds=None, octaves=0):
    """Plan a .mid as it is (trim it first with the trim command). The
    buzzer plays the top line of every channel but the drums. seconds: only
    the first that many seconds of the song (first_seconds). octaves: the
    buzzer's notes moved by octaves first (octave_shift: an int or "auto";
    0 leaves them as they are); the MIDI is the file's either way."""
    with open(path, "rb") as f:
        song = read_messages(f.read())
    if seconds is not None:
        song["messages"] = first_seconds(song["messages"], seconds)
    msgs, moved = setup_in_lead(song["messages"], lead_s)
    pitched = [x for x in msgs if (x[2][0] & 15) != DRUM_CH]
    notes, shift, alone = notes_of(pitched), 0, 0
    if octaves:
        notes, shift, alone = octave_shift(notes, octaves)
    plan = plan_safe(msgs, top_line(notes), lead_s)
    plan["division"], plan["tempos"], plan["setup_in_lead"] = song["division"], song["tempos"], moved
    plan["buzzer_octaves"], plan["buzzer_moved_alone"] = shift, alone
    return plan


def cut_messages(messages, at):
    """The messages before `at` seconds, and a Note-Off at `at` for every
    note still sounding then, on every channel (the drums too), so that
    nothing is left hanging in a synth that plays the cut file."""
    kept = [x for x in messages if x[0] < at]
    open_ = {}
    for _, _, b in kept:
        kind = b[0] >> 4
        if kind not in (0x8, 0x9):
            continue
        key = (b[0] & 15, b[1])
        if kind == 0x9 and b[2] > 0:
            open_[key] = open_.get(key, 0) + 1
        elif open_.get(key):
            open_[key] -= 1
    tick = kept[-1][1] if kept else 0
    return kept + [(float(at), tick, [0x80 | ch, key, 0])
                   for (ch, key), n in sorted(open_.items()) for _ in range(n)]


def summary(plan):
    m = plan["midi"]
    err = [x["error"] / CLOCK_HZ * 1e3 for x in m]
    wire = sum(len(x["wire"]) for x in m)
    b0 = sum(len(e) for e in plan["ev0"])
    b1 = sum(len(e) for e in plan["ev1"])
    cents = [abs(1200 * math.log2(t["hz"] / t["target_hz"])) for t in plan["tones"]]
    lines = ["%d MIDI messages, %d wire bytes (%d with the status repeated); "
             "inbox streams %d + %d bytes" % (len(m), wire, sum(len(x["bytes"]) for x in m), b0, b1),
             "MIDI start vs the file: %.3f to +%.3f ms (the grid is 0.032 ms; "
             "messages in one tick go out back to back)" % (min(err), max(err)),
             "buzzer: %d tones, onsets within %.2f us, pitch within %.3f cent; %d LED frames"
             % (len(plan["tones"]), max((abs(t["error"]) for t in plan["tones"]), default=0) / 50,
                max(cents, default=0), len(plan["frames"])),
             "ends %.3f s after the run starts" % (plan["end"] / CLOCK_HZ)]
    if plan.get("setup_in_lead"):
        lines.append("%d setup messages (not notes) at the first tick go out in the lead-in"
                     % plan["setup_in_lead"])
    held = [x for x in m if x["held"]]
    if held:
        he = [x["error"] / CLOCK_HZ * 1e3 for x in held]
        lines.append("%d messages held back so the host can always feed them (round trips up to "
                     "%.1f ms): %s ms after the file" % (len(held), plan.get("feed_tx_max", FEED_TX_MAX) * 1e3,
                     ", ".join("%.2f" % e for e in he) if len(he) <= 10
                     else "%.2f to %.2f, median %.2f" % (min(he), max(he), sorted(he)[len(he) // 2])))
    if plan["late"]:
        lines.append("late: %s" % plan["late"])
    return "\n".join(lines)


# ---- the host feed: a model, and the real thing ----------------------------------------

def _queues(plan):
    return {0: [(e, n) for e, n in zip(plan["ev0"], plan["need0"])],
            1: [(e, n) for e, n in zip(plan["ev1"], plan["need1"])]}


def _pick(q, sent, free):
    """Whole events from q[sent:] that fit in `free` bytes."""
    j, size = sent, 0
    while j < len(q) and size + len(q[j][0]) <= free:
        size += len(q[j][0])
        j += 1
    return j


def _order(q, sent):
    """Inboxes by the cycle the next unsent event is needed (sooner first)."""
    def key(tid):
        if sent[tid] >= len(q[tid]):
            return math.inf
        n = q[tid][sent[tid]][1]
        return -1 if n is None else n
    return sorted((0, 1), key=key)


def _loop_writes(q, sent, free, budget=BATCH_MAX - READ_LEVELS_BYTES):
    """The writes of one host loop: whole events for each inbox that fit its
    free space and the batch's budget of request bytes (4 per write, plus
    the data), the inbox needed sooner first. Returns {tid: new sent}."""
    out = {}
    for tid in _order(q, sent):
        j = _pick(q[tid], sent[tid], min(free[tid], budget - 4))
        if j > sent[tid]:
            out[tid] = j
            budget -= 4 + sum(len(e) for e, _ in q[tid][sent[tid]:j])
    return out


def feed_model(plan, tx_s=0.0063, phase=0.0):
    """A simulation of `play`'s loop at one round trip and phase (a report;
    the plan's guarantee is feed_bound). Each loop is one
    batch: the writes, then a levels read, in one round trip of tx_s. A loop writes into the space the last
    read showed, less what it has written since (the chip only takes
    bytes out between reads, so the space is never over-estimated). An
    event leaves the inbox when its thread pops it: thread 0 when the
    message before it has ended (pop0), thread 1 at its origin (need1),
    or on arrival if it came later. Returns {tid: least slack in cycles}
    and the events that arrive late: [(tid, index, cycles late)]. phase:
    the first loop starts this fraction of a round trip after the run."""
    q = _queues(plan)
    pops = {0: plan["pop0"], 1: [n if n is not None else math.inf for n in plan["need1"]]}
    sent, pushed_at = {}, {}
    for tid in (0, 1):
        sent[tid] = _pick(q[tid], 0, PIPE)
        pushed_at[tid] = [None] * sent[tid]       # before the run
    popped = {0: 0, 1: 0}

    def occ(tid, c):
        while popped[tid] < sent[tid]:
            j = popped[tid]
            arrived = pushed_at[tid][j] is None or pushed_at[tid][j] <= c
            if not arrived or pops[tid][j] > c:
                break
            popped[tid] += 1
        return sum(len(q[tid][j][0]) for j in range(popped[tid], sent[tid]))

    now = int(round(phase * tx_s * CLOCK_HZ))
    seen = {tid: occ(tid, 0) for tid in (0, 1)}  # the last read (prefilled, at the run)
    while sent[0] < len(q[0]) or sent[1] < len(q[1]):
        w = _loop_writes(q, sent, {tid: PIPE - seen[tid] for tid in (0, 1)})
        now += int(round(tx_s * CLOCK_HZ))
        for tid, j in w.items():
            pushed_at[tid] += [now] * (j - sent[tid])
            sent[tid] = j
        seen = {tid: occ(tid, now) for tid in (0, 1)}
    slack, late = {}, []
    for tid in (0, 1):
        pairs = [(j, a, q[tid][j][1]) for j, a in enumerate(pushed_at[tid])
                 if a is not None and q[tid][j][1] is not None]
        slack[tid] = min((nd - a for _, a, nd in pairs), default=None)
        late += [(tid, j, a - nd) for j, a, nd in pairs if a > nd]
    return slack, late


def op_bytes(ops):
    """Request bytes of register ops ("w", reg, data) / ("r", reg, n) on the
    bridge: 'X', the length (two bytes), the command, then one byte per
    data byte (keyerhost.bridge_xfer_request)."""
    return sum(4 + (len(a) if op == "w" else a) for op, _, a in ops)


class SongFeed:
    """`play` in pieces, so another tool can run the song on one tile of a
    Keyer-N chip and carry its own register ops in the song loop's round
    trips (tools/bench_multi.py). `host` is anything with KeyerHost's
    stop, load_program, set_pc, write, levels and batch; its transactions
    go to whichever tiles are selected, so a caller that selects other
    tiles in between must select the song's tile again before the next
    call. The order of calls:

        feed = SongFeed(host, plan)
        await feed.load()          # stop, program, PC1
        await feed.prefill()       # both inboxes, then a levels read
        (start both threads in one CTRL write; play: host.run(3))
        feed.started()
        while not feed.finished():
            extra_results = await feed.step(extra)
            if feed.gave_up():
                break

    step() makes one loop of `play`: the song's writes and outbox reads and
    a levels read, then the caller's ops, all in one batch (one round trip
    of the serial link). `extra(room)`, if given, returns the ops to append,
    their request bytes at most `room` (BATCH_MAX less the song's own:
    op_bytes), so a loop never grows past what the plan's FEED_TX_MAX was
    measured with; step() returns their results."""

    def __init__(self, host, plan, log=print, clock=time.time):
        self.host, self.plan, self.log, self.clock = host, plan, log, clock
        self.q = _queues(plan)
        self.sent = {0: 0, 1: 0}
        self.flags = {0: [], 1: []}
        self.lv = None
        self.t0 = None
        self.steps = 0
        self.total, self.shown = len(self.q[0]) + len(self.q[1]), 0

    async def load(self):
        import bench
        words, syms = bench._program("song.s", self.plan["clock_hz"])
        await self.host.stop()
        await self.host.load_program(words)
        await self.host.set_pc(1, syms["t1_init"])

    async def prefill(self):
        import keyerhost as kh
        q = self.q
        for tid in (0, 1):
            self.sent[tid] = _pick(q[tid], 0, PIPE)
            await self.host.write(kh.R_INBOX0 + 2 * tid, sum((e for e, _ in q[tid][:self.sent[tid]]), []))
        self.lv = await self.host.levels()

    def started(self):
        self.t0 = self.clock()

    def finished(self):
        q, sent, flags = self.q, self.sent, self.flags
        return not (sent[0] < len(q[0]) or sent[1] < len(q[1]) or not (0 in flags[0] and 0 in flags[1]))

    def song_ops(self):
        """The song's ops of the next loop (it marks the events as sent)."""
        import keyerhost as kh
        q, sent, lv = self.q, self.sent, self.lv
        w = _loop_writes(q, sent, {tid: PIPE - lv[2 * tid] for tid in (0, 1)})
        ops = [("w", kh.R_INBOX0 + 2 * tid, sum((e for e, _ in q[tid][sent[tid]:j]), []))
               for tid, j in w.items()]
        for tid, j in w.items():
            sent[tid] = j
        # outbox bytes (flags, rare) are read in the same batch, after the writes
        outs = [("r", kh.R_OUTBOX0 + 2 * tid, lv[1 + 2 * tid]) for tid in (0, 1) if lv[1 + 2 * tid]]
        return ops + outs + [("r", kh.R_LEVELS, 4)]

    def take(self, ops, res):
        """The results of song_ops()' ops."""
        import keyerhost as kh
        for (op, reg, _), got in zip(ops, res):
            if op == "r" and reg in (kh.R_OUTBOX0, kh.R_OUTBOX1):
                self.flags[(reg - kh.R_OUTBOX0) // 2] += got
        self.lv = res[len(ops) - 1]
        self.steps += 1
        done = self.sent[0] + self.sent[1]
        if done * 10 // self.total > self.shown:
            self.shown = done * 10 // self.total
            self.log("  %3d%% sent, %.0f s, late flags %s" % (self.shown * 10, self.clock() - self.t0,
                     {t: [hex(x) for x in f if x] for t, f in self.flags.items()}))

    async def step(self, extra=None):
        ops = self.song_ops()
        more = list(extra(BATCH_MAX - op_bytes(ops))) if extra is not None else []
        res = await self.host.batch(ops + more)
        self.take(ops, res[:len(ops)])
        return res[len(ops):]

    def gave_up(self):
        if self.clock() - self.t0 > self.plan["end"] / self.plan["clock_hz"] + 10:
            self.log("  no end flag 10 s after the planned end")
            return True
        return False


async def play(host, plan, log=print, clock=time.time):
    """Load, fill both inboxes, start both threads in one CTRL write, then
    loop as feed_model does: each loop writes whole events into the space
    the last read showed (less what was written since) and reads the
    levels again, in one batch. Returns the flags the threads pushed:
    {0: [...], 1: [...]}; [0] each when all was on time. clock gives the
    seconds that the 10 s give-up is measured in (a model's own time in
    the tests). The pieces are SongFeed's."""
    feed = SongFeed(host, plan, log, clock)
    await host.reset()
    await feed.load()
    await feed.prefill()
    await host.run(3)
    feed.started()
    while not feed.finished():
        await feed.step()
        if feed.gave_up():
            break
    await host.stop()
    return feed.flags


# ---- the capture ------------------------------------------------------------------------

def wire_messages(byte_list):
    """[(t, byte)] off the wire -> [(t of the message's first byte, [status,
    data...])], expanding running status. Bytes that fit no message are
    returned apart."""
    msgs, other = [], []
    status, cur, t_cur = None, None, None
    for t, b in byte_list:
        if b >= 0xF8:              # real time: may come anywhere, changes nothing
            other.append((t, [b]))
            continue
        if b & 0x80:
            if cur is not None:
                other.append((t_cur, cur))
            if b >= 0xF0:
                other.append((t, [b]))
                status, cur = None, None
                continue
            status, cur, t_cur = b, [b], t
        else:
            if cur is None:
                if status is None:
                    other.append((t, [b]))
                    continue
                cur, t_cur = [status], t
            cur.append(b)
        if cur is not None and len(cur) == 1 + DATA_LEN[cur[0] >> 4]:
            msgs.append((t_cur, cur))
            cur = None
    if cur is not None:
        other.append((t_cur, cur))
    return msgs, other


def write_mid(path, msgs, division, tempo_us):
    """A format 0 SMF: [(seconds, bytes)] at `division` ticks per quarter and
    one tempo. Running status is not used in the file."""
    tick_s = tempo_us / 1e6 / division
    trk = bytearray(b"\x00\xff\x51\x03" + tempo_us.to_bytes(3, "big"))
    last = 0
    for t, b in msgs:
        tick = max(last, int(round(t / tick_s)))
        trk += tapmelody.vlq(tick - last) + bytes(b)
        last = tick
    trk += b"\x00\xff\x2f\x00"
    with open(path, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, division))
        f.write(b"MTrk" + struct.pack(">I", len(trk)) + trk)


# The board's oscillator and the AD3's clock differ by a few ppm (+9.4 ppm
# on 2026-12-15), and the difference drifts as they warm (+5.07 to +4.46
# ppm over one song that day, +8.14 to +5.56 over another). The check fits
# the capture's time to the chip's piecewise (_clock_fit), which follows
# that drift and cannot follow a step (a message one MIDI tick, 32 us, out
# of place shows), and refuses a ratio beyond MAX_CLOCK_PPM.
MAX_CLOCK_PPM = 200


CLOCK_KNOT_S = 20.0          # the clock fit bends at most every 20 s of the run


class _clock_fit:
    """capture ns as a function of chip ns since the run started: least
    squares, continuous and straight between knots spaced at most
    CLOCK_KNOT_S apart (at least 3 segments; one straight line from 2
    points). The board's oscillator and the AD3's drift apart slowly as
    they warm (BUGS 88, 89); a smooth fit follows that, and cannot follow
    one message out of place by a MIDI tick (32 us)."""

    def __init__(self, xs, ys):
        # plain Python (the check workflow has no numpy): the normal
        # equations of a fit with hat functions are tridiagonal
        n = len(xs)
        if n < 2:
            off = (ys[0] - xs[0]) if n else 0.0
            self.kx, self.ky = [0.0, 1.0], [off, off + 1.0]
            return
        x, y = [float(v) for v in xs], [float(v) for v in ys]
        span = max(x[-1], 1.0)
        segs = max(3, math.ceil(span / (CLOCK_KNOT_S * 1e9)))
        if len(set(x)) < segs + 1:
            segs = 1
        h = span / segs
        self.kx = [i * h for i in range(segs + 1)]
        m = segs + 1
        d, e, r = [0.0] * m, [0.0] * m, [0.0] * m     # diagonal, upper, right side
        for xi, yi in zip(x, y):
            j = min(max(int(xi // h), 0), segs - 1)
            w = (xi - self.kx[j]) / h
            d[j] += (1 - w) ** 2
            d[j + 1] += w * w
            e[j] += (1 - w) * w
            r[j] += (1 - w) * yi
            r[j + 1] += w * yi
        for i in range(m):                            # a knot with no data: follow its neighbours
            if d[i] == 0.0:
                d[i] = 1e-12
        c, g = [0.0] * m, [0.0] * m                   # Thomas algorithm
        c[0], g[0] = e[0] / d[0], r[0] / d[0]
        for i in range(1, m):
            den = d[i] - e[i - 1] * c[i - 1]
            c[i] = e[i] / den if i < m - 1 else 0.0
            g[i] = (r[i] - e[i - 1] * g[i - 1]) / den
        ky = [0.0] * m
        ky[-1] = g[-1]
        for i in range(m - 2, -1, -1):
            ky[i] = g[i] - c[i] * ky[i + 1]
        self.ky = ky

    @staticmethod
    def _interp(x, k, v):
        """straight between the points (k, v), k rising, extended at both ends"""
        j = bisect.bisect_right(k, x) - 1
        j = min(max(j, 0), len(k) - 2)
        return v[j] + (x - k[j]) * (v[j + 1] - v[j]) / (k[j + 1] - k[j])

    def to_capture(self, x):
        return self._interp(x, self.kx, self.ky)

    def ppm(self, x):                 # d(capture)/d(chip) - 1, at chip time x
        k, v = self.kx, self.ky
        j = min(max(bisect.bisect_right(k, x) - 1, 0), len(k) - 2)
        return ((v[j + 1] - v[j]) / (k[j + 1] - k[j]) - 1) * 1e6

    def to_chip(self, t):
        return self._interp(t, self.ky, self.kx)


def check_capture(sigs, t_end_ns, plan, midi_ch="0", buz_ch="1", sample_ns=None):
    """Compare a capture with the plan. The capture's time is mapped to the
    chip's by a straight line fitted to the MIDI start bits (the offset,
    and the two clocks' ratio, reported in ppm). 'ok' when every message is
    the plan's, in order, each within one sample of its planned start
    after that mapping, every buzzer edge too, no framing error after the
    run starts (a reset before it can drop the pin) and the ratio within
    MAX_CLOCK_PPM. sample_ns: the capture's sample period; from the edges
    (the GCD of their times) if None. midi_ch None (or "none"): no MIDI
    was recorded; see check_buzzer_only."""
    import ad3_capture as ad3
    if midi_ch is None or str(midi_ch).lower() == "none":
        return check_buzzer_only(sigs, t_end_ns, plan, buz_ch, sample_ns)
    clk_ns = 1e9 / plan["clock_hz"]
    midi_e = ad3.signal(sigs, midi_ch)
    buz_e = ad3.signal(sigs, buz_ch)
    if sample_ns is None:
        g = 0
        for t, _ in midi_e[1:] + buz_e[1:]:
            g = math.gcd(g, int(round(t)))
        sample_ns = g or clk_ns
    dec = list(ad3.uart_decode(midi_e, t_end_ns, 31250))
    want = plan["midi"]

    def compare(start):
        """Messages from bytes at or after `start` (capture ns), the first
        mismatch, and the fit of capture time to chip time (_clock_fit),
        least squares on the start bits that match."""
        msgs, other = wire_messages([(t, b) for t, b, ok in dec if ok and t >= start])
        mismatch = None
        for i, (w, (t, b)) in enumerate(zip(want, msgs)):
            if b != w["bytes"]:
                mismatch = {"index": i, "want": w["bytes"], "got": b}
                break
        n = min(len(msgs), len(want)) if mismatch is None else mismatch["index"]
        xs = [w["cycle"] * clk_ns for w in want[:n]]
        ys = [t for t, _ in msgs[:n]]
        return msgs, other, mismatch, xs, ys, _clock_fit(xs, ys)
    # first from the first byte, then again from the run's start that fit gives
    # (a reset before the run can put a byte or a framing error on the pin)
    msgs, other, mismatch, xs, ys, fit = compare(-math.inf)
    if msgs:
        msgs, other, mismatch, xs, ys, fit = compare(fit.to_capture(0.0) - sample_ns)
    rep = {"sample_ns": sample_ns, "messages": len(msgs), "planned": len(want),
           "other": other[:10], "mismatch": mismatch}
    rep["offset_ns"] = fit.to_capture(0.0)
    span = xs[-1] if xs else 0.0
    rep["clock_ppm"] = float(fit.ppm(span / 2))
    rep["clock_ppm_range"] = (float(fit.ppm(0.0)), float(fit.ppm(span)))
    chip = fit.to_chip                # capture ns -> chip ns since the run started
    rep["bytes_before_run"] = sum(1 for t, _, ok in dec if ok and chip(t) < -sample_ns)
    rep["midi_max_error_ns"] = max((abs(chip(y) - x) for x, y in zip(xs, ys)), default=0.0)
    errs = [(t, b) for t, b, ok in dec if not ok]
    rep["framing_errors"] = sum(1 for t, _ in errs if chip(t) >= -sample_ns)
    rep["framing_errors_before_run"] = sum(1 for t, _ in errs if chip(t) < -sample_ns)
    buz = [chip(t) for t, _ in buz_e[1:]]
    buz = [t for t in buz if t >= 0]
    plan_edges = [(tt["first_edge"] + j * tt["half"]) * clk_ns
                  for tt in plan["tones"] for j in range(tt["half_periods"])]
    rep["buzzer_edges"], rep["buzzer_planned"] = len(buz), len(plan_edges)
    rep["buzzer_max_error_ns"] = (max((abs(a - b) for a, b in zip(buz, plan_edges)), default=0.0)
                                  if len(buz) == len(plan_edges) else None)
    tol = sample_ns + clk_ns + 1
    rep["ok"] = bool(len(msgs) == len(want) and rep["mismatch"] is None and not rep["framing_errors"]
                 and not other and rep["midi_max_error_ns"] <= tol
                 and rep["buzzer_max_error_ns"] is not None and rep["buzzer_max_error_ns"] <= tol
                 and abs(rep["clock_ppm"]) <= MAX_CLOCK_PPM)
    # vs the file: each message's planned start minus the file's time
    file_err = [(w["cycle"] - w["want"]) * clk_ns for w in want]
    rep["vs_file_ms"] = (min(file_err) / 1e6, max(file_err) / 1e6) if file_err else (0, 0)
    lead_ns = plan["lead"] * clk_ns
    # on the chip's clock, from the song's start (as the plan and the file count time)
    rep["captured"] = [((chip(t) - lead_ns) * 1e-9, b) for t, b in msgs]
    rep["buzzer_chip_edges"] = [(chip(t) - lead_ns, v) for t, v in buz_e if chip(t) >= lead_ns]
    rep["t_end_chip_ns"] = chip(t_end_ns) - lead_ns
    return rep


def check_buzzer_only(sigs, t_end_ns, plan, buz_ch="1", sample_ns=None):
    """check_capture for a recording without the MIDI pin (the N = 3 bench,
    tools/bench_multi.py, records CAN, the buzzer and the stick). The
    capture's time is fitted to the chip's on the buzzer edges instead,
    the k-th recorded edge against the plan's k-th (the pin idles low
    until the first tone, so every edge recorded is one of the song's).
    'ok' when there are as many edges as planned, each within one sample
    (and a clock cycle) of its planned time after that mapping, and the
    ratio is within MAX_CLOCK_PPM. The MIDI fields of check_capture's
    report are 0 or empty; "midi" is False."""
    import ad3_capture as ad3
    clk_ns = 1e9 / plan["clock_hz"]
    buz_e = ad3.signal(sigs, buz_ch)
    got = [t for t, _ in buz_e[1:]]
    if sample_ns is None:
        g = 0
        for t in got:
            g = math.gcd(g, int(round(t)))
        sample_ns = g or clk_ns
    plan_edges = [(tt["first_edge"] + j * tt["half"]) * clk_ns
                  for tt in plan["tones"] for j in range(tt["half_periods"])]
    n = min(len(got), len(plan_edges))
    xs, ys = plan_edges[:n], got[:n]
    fit = _clock_fit(xs, ys)
    chip = fit.to_chip
    span = xs[-1] if xs else 0.0
    rep = {"midi": False, "sample_ns": sample_ns, "messages": 0, "planned": 0, "other": [],
           "mismatch": None, "offset_ns": fit.to_capture(0.0),
           "clock_ppm": float(fit.ppm(span / 2)),
           "clock_ppm_range": (float(fit.ppm(0.0)), float(fit.ppm(span))),
           "bytes_before_run": 0, "midi_max_error_ns": 0.0, "framing_errors": 0,
           "framing_errors_before_run": 0, "vs_file_ms": (0, 0), "captured": []}
    rep["buzzer_edges"], rep["buzzer_planned"] = len(got), len(plan_edges)
    rep["buzzer_max_error_ns"] = (max((abs(chip(y) - x) for x, y in zip(xs, ys)), default=0.0)
                                  if len(got) == len(plan_edges) else None)
    tol = sample_ns + clk_ns + 1
    rep["ok"] = bool(rep["buzzer_max_error_ns"] is not None and rep["buzzer_max_error_ns"] <= tol
                     and abs(rep["clock_ppm"]) <= MAX_CLOCK_PPM)
    lead_ns = plan["lead"] * clk_ns
    rep["buzzer_chip_edges"] = [(chip(t) - lead_ns, v) for t, v in buz_e if chip(t) >= lead_ns]
    rep["t_end_chip_ns"] = chip(t_end_ns) - lead_ns
    return rep


def render_edges(path, edges_ns, t_end_ns, rate=48000, level=0.35):
    """A WAV of a pin from its edges [(t_ns, level)] (box-filtered, the DC
    taken out: what a buzzer driven by that pin is given)."""
    import numpy as np
    n = int(t_end_ns * 1e-9 * rate) + 1
    acc = np.zeros(n + 2)
    spn = rate * 1e-9                       # samples per ns
    for (a, v), (b, _) in zip(edges_ns, edges_ns[1:] + [(t_end_ns, 0)]):
        if not v:
            continue
        sa, sb = a * spn, b * spn
        ia, ib = int(sa), int(sb)
        if ia >= n:
            break
        if ia == ib:
            acc[ia] += sb - sa
        else:
            acc[ia] += ia + 1 - sa
            acc[ia + 1:min(ib, n + 2)] += 1
            if ib < n + 2:
                acc[ib] += sb - ib
    x = acc[:n]
    win = max(1, rate // 50)
    x = x - np.convolve(x, np.ones(win) / win, "same")
    pcm = (np.clip(x * level * 2, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm.tobytes())


# ---- command line -------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    tr = sub.add_parser("trim", help="write a copy without what does not change what plays (D-059)")
    tr.add_argument("song")
    tr.add_argument("-o", "--output", required=True)
    cu = sub.add_parser("cut", help="write the first AT seconds, every sounding note ended at AT")
    cu.add_argument("song")
    cu.add_argument("--at", type=float, required=True)
    cu.add_argument("-o", "--output", required=True)
    p = sub.add_parser("plan")
    p.add_argument("song")
    p.add_argument("--plan-out")
    f = sub.add_parser("feed")
    f.add_argument("song")
    for x in (p, f):
        x.add_argument("--clock", type=float, default=DEFAULT_CLOCK_HZ,
                       help="the chip's clock, Hz (default 60 MHz; the Tang Primer build: 50e6)")
        x.add_argument("--seconds", type=float, help="plan only the first SECONDS of the song")
    f.add_argument("--tx-ms", type=float, default=6.3, help="one round trip of the bridge (measured: 6.0 median, 6.3 p99)")
    pl = sub.add_parser("play")
    pl.add_argument("song")
    pl.add_argument("--serial", required=True)
    pl.add_argument("--plan-out")
    pl.add_argument("--clock", type=float, default=DEFAULT_CLOCK_HZ,
                    help="the chip's clock, Hz (default 60 MHz; the Tang Primer build: 50e6)")
    pl.add_argument("--seconds", type=float, help="play only the first SECONDS of the song")
    for x in (p, f, pl):
        x.add_argument("--octaves", default="0",
                       help='move the buzzer\'s notes by octaves: a number, or "auto" (octave_shift); the MIDI is unchanged')
    c = sub.add_parser("check")
    c.add_argument("capture")
    c.add_argument("--plan", required=True)
    c.add_argument("-o", "--output", help="the captured MIDI as a .mid")
    c.add_argument("--wav", help="the captured buzzer pin as a WAV")
    c.add_argument("--midi-ch", default="0", help='the MIDI pin\'s channel; "none": not recorded, check the buzzer only')
    c.add_argument("--buz-ch", default="1")
    a = ap.parse_args(argv)

    if a.cmd == "cut":
        with open(a.song, "rb") as fh:
            song = read_messages(fh.read())
        if len({u for _, u in song["tempos"]}) > 1:
            print("the file changes tempo: cut writes one tempo, so it is refused")
            return 1
        kept = cut_messages(song["messages"], a.at)
        tempo = song["tempos"][0][1] if song["tempos"] else 500000
        write_mid(a.output, [(t, b) for t, _, b in kept], song["division"], tempo)
        ons = [t for t, _, b in kept if b[0] >> 4 == 9 and b[2] > 0]
        ends = len(kept) - len([x for x in song["messages"] if x[0] < a.at])
        print("kept %d of %d messages, the last note starting at %.3f s; %d Note-Offs added at %.3f s; wrote %s"
              % (len(kept) - ends, len(song["messages"]), max(ons, default=0), ends, a.at, a.output))
        return 0
    if a.cmd == "trim":
        with open(a.song, "rb") as fh:
            song = read_messages(fh.read())
        kept = trim_messages(song["messages"])
        write_mid(a.output, [(t, b) for t, _, b in kept], song["division"], 500000)
        print("kept %d of %d messages; wrote %s" % (len(kept), len(song["messages"]), a.output))
        return 0
    if a.cmd in ("plan", "feed", "play"):
        set_clock(a.clock)
        octv = a.octaves if a.octaves == "auto" else int(a.octaves)
        plan = plan_file(a.song, seconds=a.seconds, octaves=octv)
        print(summary(plan))
        if octv:
            print("buzzer moved %+d octave(s); %d note(s) moved alone into %d..%d; the MIDI as the file"
                  % (plan["buzzer_octaves"], plan["buzzer_moved_alone"], TOP_LO, TOP_HI))
        if getattr(a, "plan_out", None):
            with open(a.plan_out, "w") as fh:
                json.dump(plan, fh)
        if plan["late"]:
            return 1
    if a.cmd == "feed":
        bound = feed_bound(plan)
        print("worst case (round trips up to %.1f ms, any phase): %d events can be late"
              % (FEED_TX_MAX * 1e3, len(bound)))
        slack, late = feed_model(plan, a.tx_ms / 1e3)
        print("feed model at %.1f ms a round trip: least slack %s ms; %d events late"
              % (a.tx_ms, {t: (None if s is None else round(s / CLOCK_HZ * 1e3, 2)) for t, s in slack.items()},
                 len(late)))
        for tid, j, c in late[:10]:
            print("  thread %d event %d late by %.2f ms" % (tid, j, c / CLOCK_HZ * 1e3))
        return 1 if late else 0
    if a.cmd == "play":
        import keyerhost as kh
        host = kh.KeyerHost(kh.open_serial(a.serial, plan["clock_hz"]), poll_limit=200000)
        flags = kh.run_sync(play(host, plan))
        bad = {t: [hex(x) for x in fl if x] for t, fl in flags.items()}
        print("flags: %s" % ("none (all on time)" if not any(bad.values()) else bad))
        return 1 if any(bad.values()) else 0
    if a.cmd == "check":
        import ad3_capture as ad3
        with open(a.plan) as fh:
            plan = json.load(fh)
        t_end, sigs = ad3.read_capture(a.capture)
        rep = check_capture(sigs, t_end, plan, a.midi_ch, a.buz_ch)
        print("sample period %.0f ns; the board's clock vs the AD3's: %+.2f ppm at the start, %+.2f at "
              "the end (corrected for below)" % (rep["sample_ns"], *rep["clock_ppm_range"]))
        if rep.get("midi", True):
            print("MIDI: %d of %d messages, framing errors %d, other bytes %d, first mismatch %s; "
                  "before the run started (the reset): %d framing errors, %d bytes, not counted"
                  % (rep["messages"], rep["planned"], rep["framing_errors"], len(rep["other"]), rep["mismatch"],
                     rep["framing_errors_before_run"], rep["bytes_before_run"]))
            print("MIDI start vs plan: worst %.1f us; plan vs file: %.3f to +%.3f ms"
                  % (rep["midi_max_error_ns"] / 1e3, *rep["vs_file_ms"]))
        else:
            print("MIDI: not recorded (--midi-ch none); the clock fit is on the buzzer edges")
        print("buzzer: %d of %d edges, worst %s us" % (rep["buzzer_edges"], rep["buzzer_planned"],
              None if rep["buzzer_max_error_ns"] is None else round(rep["buzzer_max_error_ns"] / 1e3, 2)))
        if a.output and not rep.get("midi", True):
            print("no MIDI recorded: %s not written" % a.output)
        elif a.output:
            tempo = plan["tempos"][0][1] if plan.get("tempos") else 500000
            write_mid(a.output, rep["captured"], plan.get("division", 480), tempo)
            print("wrote %s (%d messages, on the chip's clock)" % (a.output, len(rep["captured"])))
        if a.wav:
            e = [(0.0, 0)] + rep["buzzer_chip_edges"]
            render_edges(a.wav, e, max(0.0, rep["t_end_chip_ns"]))
            print("wrote %s (from the song's start, on the chip's clock)" % a.wav)
        print("OK" if rep["ok"] else "NOT OK")
        return 0 if rep["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
