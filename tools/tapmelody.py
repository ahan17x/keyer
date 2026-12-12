#!/usr/bin/env python3
"""Record a melody on the Mac keyboard (or from a hummed WAV) for the demo.

Subcommands (``tapmelody.py --help`` and ``tapmelody.py CMD --help``):

  record [-o STEM]          tk window, the keyboard is a piano (the default)
  convert IN -o OUT         .txt <-> .mid, optional --quantize S, --transpose N
  play IN                   render IN (.txt or .mid) to a WAV and play it
  transcribe IN.wav -o OUT  pitch-track a hummed take (needs librosa)
  edit IN.txt               tk window to correct a note list

Keyboard map (record). Two piano rows, each one octave and a third,
chromatic, the black keys on the row above the white keys (tracker style):

  lower: Z S X D C V G B H N J M , L . ; /   = C C# D D# E F F# G G# A A# B
                                                C' C#' D' D#' E'
  upper: Q 2 W 3 E R 5 T 6 Y 7 U I 9 O 0 P   = the same, one octave higher

With the default base 60 the lower row starts at MIDI note 60 (middle C,
FACTS M24) and the upper row at 72; the whole map spans 60 to 88.
Left / Right arrow: octave down / up (base 24 to 96). Space: start / stop
a take. Return: play the selected take. BackSpace: discard it. The Save
button writes the selected take as STEM.txt and STEM.mid.

Timing. Key-down and key-up times are taken with time.perf_counter() in
the tk handlers. Auto-repeat is ignored (FACTS M29, unverified): a press of
a key that is already down is dropped (macOS Tk repeats KeyPress), and a
release followed by a press of the same key within ``REPEAT_GAP_S``
(30 ms) with no other key event in between is dropped as a pair (X11
alternates Release/Press). A real re-strike of one key faster than 30 ms
is therefore merged into one note. Monophonic: a key going down while
another is held ends the held note at that instant (legato); releasing
a key that is no longer the sounding note does nothing, and releasing
the sounding key does not bring back a note still held underneath.
Nothing is quantized unless ``convert --quantize`` asks for it.

Sound. No live sound while playing: the only stdlib route on macOS is a
process per note (afplay), whose start-up delay would make the playing
worse, not better. After a take, Return renders the take to a WAV
(square wave, stdlib ``wave``) and plays it with ``afplay`` if it exists;
without it the WAV path is printed. Frequency of note n:
440 * 2 ** ((n - 69) / 12) Hz (FACTS M25).

Note list (.txt), parsed by other tools::

  # keyer note list v1
  # onset_s duration_s midi_note velocity
  0.000000 0.412345 60 100

Times in seconds from the first key-down, 6 decimals, sorted by onset,
no overlaps (onset + duration <= next onset, compared in whole
microseconds), notes 0..127, velocity 1..127 (100 unless given).

MIDI (.mid): Standard MIDI File format 0, one track, channel 1, division
480 ticks per quarter note, tempo meta FF 51 03 07 A1 20 (500,000 us per
quarter note = 120 bpm), so one tick is 500000 / 480 us = 1/960 s.
Note-On 9n kk vv at the onset, Note-Off 8n kk 40 at the end, End of Track
FF 2F 00 (FACTS M20 to M24). Each event time t is written as the nearest
tick, round(t * 960) with halves rounded up, computed on whole
microseconds: every onset and every end is within half a tick (1/1920 s,
0.52 ms) of the note list's time, every duration within one tick
(1/960 s). Rounding is monotonic, so legato stays legato and the notes
never overlap. A .mid read back gives times that are multiples of 1/960 s;
written as a note list (6 decimals) and back, the ticks are exactly the
same.

Hummed takes (transcribe) use librosa.pyin (probabilistic YIN, FACTS M27),
an optional dependency: ``pip install librosa``. Voiced frames are rounded
to the nearest MIDI note, runs of equal notes form segments, segments
shorter than ``--min-note`` are merged into the neighbouring segment of
the same voiced stretch whose median is closest (or dropped when alone),
each segment's note is the median of its frames, rounded, and adjacent
segments that end on the same note are joined. ``edit`` then corrects
the result by hand.

The GUI (record, edit) needs tkinter; Homebrew's Python needs
``brew install python-tk@3.13`` for it (FACTS M28, docs/SETUP.md).
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from typing import Iterable, NamedTuple, Sequence

NOTELIST_HEADER = "# keyer note list v1"
NOTELIST_COLUMNS = "# onset_s duration_s midi_note velocity"
DEFAULT_VELOCITY = 100
REPEAT_GAP_S = 0.030

TICKS_PER_QUARTER = 480
TEMPO_US = 500_000  # per quarter note: 120 bpm

US = 1_000_000


class Note(NamedTuple):
    onset: float  # seconds
    duration: float  # seconds
    note: int  # MIDI note number 0..127
    velocity: int = DEFAULT_VELOCITY


def _us(t: float) -> int:
    return round(t * US)


def _end_us(n: Note) -> int:
    return _us(n.onset) + _us(n.duration)


def note_freq(n: float) -> float:
    """12-TET frequency of MIDI note n, A4 = note 69 = 440 Hz (FACTS M25)."""
    return 440.0 * 2.0 ** ((n - 69) / 12.0)


def hz_to_midi(f: float) -> float:
    return 69.0 + 12.0 * math.log2(f / 440.0)


# ---------------------------------------------------------------- keyboard

LOWER_ROW = "zsxdcvgbhnjm,l.;/"
UPPER_ROW = "q2w3er5t6y7ui9o0p"
_KEYSYM_CHAR = {"comma": ",", "period": ".", "semicolon": ";", "slash": "/"}


def key_offsets() -> dict[str, int]:
    """Key character -> semitones above the base note."""
    m = {}
    for i, ch in enumerate(LOWER_ROW):
        m[ch] = i
    for i, ch in enumerate(UPPER_ROW):
        m[ch] = 12 + i
    return m


def keysym_char(keysym: str) -> str | None:
    """The key character of a tk keysym (FACTS M30), or None."""
    k = _KEYSYM_CHAR.get(keysym, keysym)
    return k.lower() if len(k) == 1 else None


# ------------------------------------------------------- events -> notes

def _pitch(key) -> int:
    return key if isinstance(key, int) else key[-1]


def notes_from_events(events: Iterable[tuple], end_time: float | None = None,
                      velocity: int = DEFAULT_VELOCITY,
                      repeat_gap: float = REPEAT_GAP_S) -> list[Note]:
    """Build monophonic notes from raw key events.

    ``events`` are ``(time_s, key, down)``: ``key`` is a MIDI note number, or
    a tuple whose last element is the note (the recorder uses
    ``(keysym, note)`` so that two keys of the same pitch stay apart);
    ``down`` is True for a press. A note still sounding at the end closes at
    ``end_time`` (default: the last event's time). Times in the result are
    from the first key-down, rounded to whole microseconds.
    """
    ev = sorted(events, key=lambda e: e[0])  # stable: equal times keep order
    # X11 auto-repeat: release then press of the same key, adjacent, < gap.
    keep = [True] * len(ev)
    for i in range(len(ev) - 1):
        t0, k0, d0 = ev[i][:3]
        t1, k1, d1 = ev[i + 1][:3]
        if keep[i] and not d0 and d1 and k0 == k1 and t1 - t0 <= repeat_gap:
            keep[i] = keep[i + 1] = False
    held: set = set()
    sounding = None  # (key, onset_us)
    raw: list[tuple[int, int, int]] = []  # onset_us, end_us, note

    def close(t_us):
        k, on = sounding
        if t_us > on:
            raw.append((on, t_us, _pitch(k)))

    last = None
    for (t, k, d, *_), ok in zip(ev, keep):
        if not ok:
            continue
        t_us = _us(t)
        last = t_us
        if d:
            if k in held:  # macOS auto-repeat
                continue
            held.add(k)
            if sounding is not None:
                close(t_us)  # legato
            sounding = (k, t_us)
        else:
            if k not in held:
                continue
            held.discard(k)
            if sounding is not None and sounding[0] == k:
                close(t_us)
                sounding = None
    if sounding is not None:
        close(_us(end_time) if end_time is not None else last)
    if not raw:
        return []
    t0 = raw[0][0]
    return [Note((a - t0) / US, (b - a) / US, n, velocity) for a, b, n in raw]


# ---------------------------------------------------------- note list

def check_notes(notes: Sequence[Note]) -> None:
    """Raise ValueError unless sorted, non-overlapping and in range."""
    prev_end = None
    prev_on = None
    for i, n in enumerate(notes):
        if not 0 <= n.note <= 127:
            raise ValueError(f"note {i}: MIDI note {n.note} outside 0..127")
        if not 1 <= n.velocity <= 127:
            raise ValueError(f"note {i}: velocity {n.velocity} outside 1..127")
        on, dur = _us(n.onset), _us(n.duration)
        if on < 0 or dur < 0:
            raise ValueError(f"note {i}: negative onset or duration")
        if prev_on is not None and on < prev_on:
            raise ValueError(f"note {i}: not sorted by onset")
        if prev_end is not None and on < prev_end:
            raise ValueError(f"note {i}: overlaps the note before it "
                             "(the list must be monophonic)")
        prev_on, prev_end = on, on + dur


def write_notelist(path: str, notes: Sequence[Note]) -> None:
    notes = sorted(notes, key=lambda n: n.onset)
    check_notes(notes)
    with open(path, "w") as f:
        f.write(NOTELIST_HEADER + "\n" + NOTELIST_COLUMNS + "\n")
        for n in notes:
            f.write(f"{n.onset:.6f} {n.duration:.6f} {n.note:d} {n.velocity:d}\n")


def read_notelist(path: str) -> list[Note]:
    with open(path) as f:
        lines = f.read().splitlines()
    if not lines or lines[0].strip() != NOTELIST_HEADER:
        raise ValueError(f"{path}: first line is not {NOTELIST_HEADER!r}")
    notes = []
    for no, line in enumerate(lines[1:], start=2):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split()
        if len(parts) != 4:
            raise ValueError(f"{path}:{no}: expected 4 fields, got {len(parts)}")
        notes.append(Note(float(parts[0]), float(parts[1]),
                          int(parts[2]), int(parts[3])))
    check_notes(notes)
    return notes


# ---------------------------------------------------------------- MIDI

def vlq(n: int) -> bytes:
    """Variable-length quantity (FACTS M21)."""
    if not 0 <= n <= 0x0FFFFFFF:
        raise ValueError(f"VLQ out of range: {n}")
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def us_to_ticks(u: int, tpq: int = TICKS_PER_QUARTER,
                tempo_us: int = TEMPO_US) -> int:
    """Nearest tick of time u (whole microseconds), halves up."""
    return (2 * u * tpq + tempo_us) // (2 * tempo_us)


def midi_bytes(notes: Sequence[Note], tpq: int = TICKS_PER_QUARTER,
               tempo_us: int = TEMPO_US, channel: int = 0) -> bytes:
    """A Standard MIDI File, format 0, of a monophonic note list."""
    notes = sorted(notes, key=lambda n: n.onset)
    check_notes(notes)
    evs = []  # (tick, order, data); offs before ons at the same tick
    for n in notes:
        on = us_to_ticks(_us(n.onset), tpq, tempo_us)
        off = us_to_ticks(_end_us(n), tpq, tempo_us)
        evs.append((on, 1, bytes([0x90 | channel, n.note, n.velocity])))
        evs.append((off, 0, bytes([0x80 | channel, n.note, 0x40])))
    evs.sort(key=lambda e: (e[0], e[1]))
    trk = bytearray(b"\x00\xff\x51\x03" + tempo_us.to_bytes(3, "big"))
    now = 0
    status = None  # meta events cancel running status (FACTS M22)
    for tick, _, data in evs:
        trk += vlq(tick - now)
        now = tick
        if data[0] == status:
            trk += data[1:]
        else:
            trk += data
            status = data[0]
    trk += b"\x00\xff\x2f\x00"
    head = b"MThd" + struct.pack(">IHHH", 6, 0, 1, tpq)
    return head + b"MTrk" + struct.pack(">I", len(trk)) + bytes(trk)


def write_midi(path: str, notes: Sequence[Note], tpq: int = TICKS_PER_QUARTER,
               tempo_us: int = TEMPO_US, channel: int = 0) -> None:
    with open(path, "wb") as f:
        f.write(midi_bytes(notes, tpq, tempo_us, channel))


class MidiNote(NamedTuple):
    on_tick: int
    off_tick: int
    note: int
    velocity: int
    channel: int


def _read_vlq(b: bytes, i: int) -> tuple[int, int]:
    n = 0
    for _ in range(4):
        c = b[i]
        i += 1
        n = (n << 7) | (c & 0x7F)
        if not c & 0x80:
            return n, i
    raise ValueError("variable-length quantity longer than 4 bytes")


def parse_midi(data: bytes) -> dict:
    """Parse a format 0 or 1 SMF: note on/off (running status, Note-On with
    velocity 0 as Note-Off), tempo meta; other meta, sysex and channel
    messages are skipped. Returns ``{'format', 'division', 'tempos':
    [(tick, us_per_quarter)], 'notes': [MidiNote]}`` with notes sorted by
    on_tick."""
    i = 0
    hdr = None
    tracks = []
    while i + 8 <= len(data):
        ctype = data[i:i + 4]
        clen = struct.unpack(">I", data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + clen]
        if len(body) != clen:
            raise ValueError("truncated chunk")
        if ctype == b"MThd":
            hdr = struct.unpack(">HHH", body[:6])
        elif ctype == b"MTrk":
            tracks.append(body)
        i += 8 + clen  # alien chunks are skipped
    if hdr is None:
        raise ValueError("no MThd chunk")
    fmt, _ntrks, division = hdr
    if fmt not in (0, 1):
        raise ValueError(f"SMF format {fmt} not supported (0 and 1 are)")
    if division & 0x8000:
        raise ValueError("SMPTE time division not supported")
    tempos = []
    notes = []
    datalen = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}
    for trk in tracks:
        j = 0
        tick = 0
        status = None
        open_notes: dict[tuple[int, int], list[tuple[int, int]]] = {}
        while j < len(trk):
            delta, j = _read_vlq(trk, j)
            tick += delta
            b0 = trk[j]
            if b0 == 0xFF:
                mtype = trk[j + 1]
                mlen, j = _read_vlq(trk, j + 2)
                mdata = trk[j:j + mlen]
                j += mlen
                status = None
                if mtype == 0x51 and mlen >= 3:
                    tempos.append((tick, int.from_bytes(mdata[:3], "big")))
                elif mtype == 0x2F:
                    break
                continue
            if b0 in (0xF0, 0xF7):
                slen, j = _read_vlq(trk, j + 1)
                j += slen
                status = None
                continue
            if b0 & 0x80:
                status = b0
                j += 1
            elif status is None:
                raise ValueError("data byte without a running status")
            kind, ch = status >> 4, status & 0x0F
            n = datalen.get(kind)
            if n is None:
                raise ValueError(f"unexpected status byte {status:#04x}")
            d = trk[j:j + n]
            j += n
            if kind == 0x9 and d[1] > 0:
                open_notes.setdefault((ch, d[0]), []).append((tick, d[1]))
            elif kind == 0x8 or kind == 0x9:
                q = open_notes.get((ch, d[0]))
                if q:
                    on, vel = q.pop(0)
                    notes.append(MidiNote(on, tick, d[0], vel, ch))
    tempos.sort(key=lambda x: x[0])
    notes.sort(key=lambda m: (m.on_tick, m.note))
    return {"format": fmt, "division": division, "tempos": tempos,
            "notes": notes}


def ticks_to_seconds(tick: int, division: int,
                     tempos: Sequence[tuple[int, int]]) -> float:
    """Tempo map: 120 bpm until the first tempo event (FACTS M23)."""
    t = 0.0
    last_tick, us = 0, TEMPO_US
    for tt, tus in tempos:
        if tt >= tick:
            break
        t += (tt - last_tick) * us / division
        last_tick, us = tt, tus
    t += (tick - last_tick) * us / division
    return t / US


def read_midi(path: str) -> list[Note]:
    """Notes of a type 0 or 1 file in seconds (may overlap if the file is
    polyphonic; ``make_monophonic`` fixes that)."""
    with open(path, "rb") as f:
        p = parse_midi(f.read())
    out = []
    for m in p["notes"]:
        on = ticks_to_seconds(m.on_tick, p["division"], p["tempos"])
        off = ticks_to_seconds(m.off_tick, p["division"], p["tempos"])
        out.append(Note(round(on, 6), round(round(off, 6) - round(on, 6), 6),
                        m.note, m.velocity))
    return out


# ------------------------------------------------------ transformations

def make_monophonic(notes: Sequence[Note]) -> list[Note]:
    """End each note at the next onset where they overlap; drop notes left
    with no length (a later note at the same onset wins)."""
    ns = sorted(notes, key=lambda n: n.onset)
    out = []
    for i, n in enumerate(ns):
        end = _end_us(n)
        if i + 1 < len(ns):
            end = min(end, _us(ns[i + 1].onset))
        on = _us(n.onset)
        if end > on:
            out.append(n._replace(onset=on / US, duration=(end - on) / US))
    return out


def quantize(notes: Sequence[Note], grid_s: float) -> list[Note]:
    """Snap onsets and ends to the nearest multiple of grid_s. A note that
    would vanish keeps one grid step; overlaps then end at the next onset."""
    if grid_s <= 0:
        raise ValueError("grid must be positive")
    g = _us(grid_s)
    out = []
    for n in notes:
        on = round(_us(n.onset) / g) * g
        end = round(_end_us(n) / g) * g
        if end <= on:
            end = on + g
        out.append(n._replace(onset=on / US, duration=(end - on) / US))
    return make_monophonic(out)


def transpose(notes: Sequence[Note], semitones: int) -> list[Note]:
    out = [n._replace(note=n.note + semitones) for n in notes]
    for n in out:
        if not 0 <= n.note <= 127:
            raise ValueError(f"transposed note {n.note} outside 0..127")
    return out


# ------------------------------------------------------- sound output

def render_wav(path: str, notes: Sequence[Note], rate: int = 22050,
               shape: str = "square", amplitude: float = 0.25) -> None:
    """16-bit mono WAV of the notes, 5 ms attack and release ramps."""
    end = max((n.onset + n.duration for n in notes), default=0.0) + 0.2
    buf = array("h", bytes(2 * int(end * rate + 1)))
    ramp = max(1, int(0.005 * rate))
    full = int(amplitude * 32767)
    for n in notes:
        f = note_freq(n.note)
        a = int(n.onset * rate)
        length = max(0, int((n.onset + n.duration) * rate) - a)
        r = min(ramp, length // 2 or 1)
        for k in range(length):
            if shape == "sine":
                v = math.sin(2 * math.pi * f * k / rate)
            else:
                v = 1.0 if (f * k / rate) % 1.0 < 0.5 else -1.0
            env = min(1.0, k / r, (length - k) / r)
            buf[a + k] = int(full * v * env)
    if sys.byteorder == "big":
        buf.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(buf.tobytes())


def play_notes(notes: Sequence[Note], shape: str = "square",
               wait: bool = True) -> str:
    """Render to a temporary WAV and play it with afplay when present.
    Returns the WAV path."""
    fd, path = tempfile.mkstemp(prefix="tapmelody-", suffix=".wav")
    os.close(fd)
    render_wav(path, notes, shape=shape)
    player = shutil.which("afplay")
    if player is None:
        print(f"no afplay on this system; the take is in {path}")
    elif wait:
        subprocess.run([player, path], check=False)
    else:
        subprocess.Popen([player, path])
    return path


# ----------------------------------------------------------- transcribe

def segment_f0(f0_hz: Sequence[float], hop_s: float, min_note_s: float = 0.1,
               velocity: int = DEFAULT_VELOCITY) -> list[Note]:
    """Notes from a frame-wise f0 track (Hz; NaN, None or <= 0 = unvoiced).
    Frame i is centred on time i * hop_s and covers [i, i + 1) * hop_s."""
    midi = []
    for f in f0_hz:
        if f is None or not f > 0 or math.isnan(f):
            midi.append(None)
        else:
            midi.append(hz_to_midi(f))
    # segments: [start, end) frames, run id, frame values
    segs = []
    run = -1
    prev_voiced = False
    for i, m in enumerate(midi):
        if m is None:
            prev_voiced = False
            continue
        r = round(m)
        if not prev_voiced:
            run += 1
            segs.append([i, i + 1, run, [m]])
        elif round(segs[-1][3][-1]) == r:
            segs[-1][1] = i + 1
            segs[-1][3].append(m)
        else:
            segs.append([i, i + 1, run, [m]])
        prev_voiced = True
    min_frames = max(1, math.ceil(min_note_s / hop_s - 1e-9))

    def med(s):
        return statistics.median(s[3])

    while True:
        short = [k for k, s in enumerate(segs) if s[1] - s[0] < min_frames]
        if not short:
            break
        k = min(short, key=lambda k: (segs[k][1] - segs[k][0], k))
        s = segs[k]
        nbrs = [j for j in (k - 1, k + 1)
                if 0 <= j < len(segs) and segs[j][2] == s[2]]
        if not nbrs:
            del segs[k]
            continue
        j = min(nbrs, key=lambda j: (abs(med(segs[j]) - med(s)), j))
        a, b = (j, k) if j < k else (k, j)
        segs[a] = [segs[a][0], segs[b][1], s[2], segs[a][3] + segs[b][3]]
        del segs[b]
    notes_raw = []
    for s in segs:
        n = round(med(s))
        if notes_raw and notes_raw[-1][2] == n and notes_raw[-1][3] == s[2]:
            notes_raw[-1][1] = s[1]
        else:
            notes_raw.append([s[0], s[1], n, s[2]])
    if not notes_raw:
        return []
    t0 = _us(notes_raw[0][0] * hop_s)
    out = []
    for a, b, n, _ in notes_raw:
        on, end = _us(a * hop_s) - t0, _us(b * hop_s) - t0
        out.append(Note(on / US, (end - on) / US, min(127, max(0, n)), velocity))
    return out


LIBROSA_PIP = "pip install librosa"


def transcribe(path: str, min_note_s: float, fmin: float, fmax: float,
               hop: int = 256, rate: int = 22050) -> list[Note]:
    try:
        import librosa  # optional (FACTS M27)
    except ImportError:
        print("transcribe needs the optional pitch tracker librosa; install it "
              f"in this environment with:\n  {sys.executable} -m {LIBROSA_PIP}",
              file=sys.stderr)
        raise SystemExit(2)
    y, sr = librosa.load(path, sr=rate, mono=True)
    f0, _voiced, _prob = librosa.pyin(y, fmin=fmin, fmax=fmax, sr=sr,
                                      frame_length=2048, hop_length=hop)
    return segment_f0([float(x) for x in f0], hop / sr, min_note_s)


# ---------------------------------------------------------- edit helpers

def edit_nudge(notes: list[Note], i: int, semitones: int) -> list[Note]:
    out = list(notes)
    out[i] = out[i]._replace(note=min(127, max(0, out[i].note + semitones)))
    return out


def edit_delete(notes: list[Note], i: int) -> list[Note]:
    return notes[:i] + notes[i + 1:]


def edit_merge(notes: list[Note], i: int) -> list[Note]:
    """Join note i with note i + 1: note i's pitch, from i's onset to the
    end of i + 1."""
    if i + 1 >= len(notes):
        return list(notes)
    a, b = notes[i], notes[i + 1]
    end = _end_us(b)
    m = a._replace(duration=(end - _us(a.onset)) / US)
    return notes[:i] + [m] + notes[i + 2:]


def edit_split(notes: list[Note], i: int) -> list[Note]:
    """Split note i into two halves of the same pitch."""
    n = notes[i]
    on, dur = _us(n.onset), _us(n.duration)
    if dur < 2:
        return list(notes)
    h = dur // 2
    return notes[:i] + [n._replace(duration=h / US),
                        n._replace(onset=(on + h) / US,
                                   duration=(dur - h) / US)] + notes[i + 1:]


# ----------------------------------------------------------------- GUI

def _tk():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except ImportError:
        print("this command needs tkinter; with Homebrew's Python: "
              "brew install python-tk@3.13 (see docs/SETUP.md)",
              file=sys.stderr)
        raise SystemExit(2)
    return tk, filedialog, messagebox


def save_take(stem: str, notes: Sequence[Note]) -> tuple[str, str]:
    base = stem[:-4] if stem.endswith((".txt", ".mid")) else stem
    txt, mid = base + ".txt", base + ".mid"
    write_notelist(txt, notes)
    write_midi(mid, notes)
    return txt, mid


def _note_name(n: int) -> str:
    names = "C C# D D# E F F# G G# A A# B".split()
    return f"{names[n % 12]}{n // 12 - 1}"


def _describe(notes: Sequence[Note]) -> str:
    if not notes:
        return "empty"
    end = notes[-1].onset + notes[-1].duration
    return f"{len(notes)} notes, {end:.2f} s"


def run_record(stem: str, velocity: int, base: int) -> int:
    tk, filedialog, messagebox = _tk()
    offsets = key_offsets()
    root = tk.Tk()
    root.title("tapmelody: record")
    st = {"base": base, "rec": False, "events": [], "held": {},
          "takes": [], "t_start": 0.0}

    help_text = (
        "lower row:  Z S X D C V G B H N J M , L . ; /\n"
        "upper row:  Q 2 W 3 E R 5 T 6 Y 7 U I 9 O 0 P  (one octave up)\n"
        "chromatic from C; black keys on the row above the white keys\n"
        "Space: start/stop take   Left/Right: octave down/up\n"
        "Return: play selected take   BackSpace: discard it\n"
        "No live sound: takes are played back after recording.")
    tk.Label(root, text=help_text, justify="left",
             font=("Menlo", 12)).pack(padx=8, pady=6)
    status = tk.StringVar()
    tk.Label(root, textvariable=status, font=("Menlo", 13, "bold")).pack()
    lb = tk.Listbox(root, width=50, height=10, takefocus=0,
                    exportselection=False)
    lb.pack(padx=8, pady=6)
    bar = tk.Frame(root)
    bar.pack(pady=4)

    def show():
        lo = st["base"]
        status.set(("RECORDING  " if st["rec"] else "idle  ") +
                   f"lower row starts at {_note_name(lo)} ({lo})")

    def refresh():
        lb.delete(0, "end")
        for k, t in enumerate(st["takes"]):
            lb.insert("end", f"take {k + 1}: {_describe(t)}")
        if st["takes"]:
            lb.selection_clear(0, "end")
            lb.selection_set("end")

    def selected():
        sel = lb.curselection()
        return sel[0] if sel else None

    def toggle(_e=None):
        now = time.perf_counter()
        if not st["rec"]:
            st.update(rec=True, events=[], held={}, t_start=now)
        else:
            st["rec"] = False
            notes = notes_from_events(st["events"], end_time=now,
                                      velocity=velocity)
            if notes:
                st["takes"].append(notes)
                refresh()
        show()

    def press(e):
        t = time.perf_counter()
        if e.keysym == "space":
            return toggle()
        if e.keysym in ("Left", "Right"):
            if not st["rec"]:
                d = -12 if e.keysym == "Left" else 12
                st["base"] = min(96, max(24, st["base"] + d))
                show()
            return
        if e.keysym == "Return":
            return play()
        if e.keysym == "BackSpace":
            return discard()
        ch = keysym_char(e.keysym)
        if not st["rec"] or ch not in offsets:
            return
        if ch in st["held"]:  # repeat: same key object as the first press
            st["events"].append((t, (ch, st["held"][ch]), True))
            return
        n = st["base"] + offsets[ch]
        if 0 <= n <= 127:
            st["held"][ch] = n
            st["events"].append((t, (ch, n), True))

    def release(e):
        t = time.perf_counter()
        ch = keysym_char(e.keysym)
        if not st["rec"] or ch not in st["held"]:
            return
        n = st["held"][ch]
        st["events"].append((t, (ch, n), False))
        # X11 sends release+press for a repeat; keep the mapping until the
        # press decides (notes_from_events pairs them), but forget it if
        # no press follows.
        root.after(60, lambda: _forget(ch, n))

    def _forget(ch, n):
        evs = st["events"]
        last = next((e for e in reversed(evs) if e[1] == (ch, n)), None)
        if last is not None and not last[2]:
            st["held"].pop(ch, None)

    def play(_e=None):
        k = selected()
        if k is not None and not st["rec"]:
            play_notes(st["takes"][k], wait=False)

    def discard(_e=None):
        k = selected()
        if k is not None and not st["rec"]:
            del st["takes"][k]
            refresh()

    def save():
        k = selected()
        if k is None:
            return
        path = filedialog.asksaveasfilename(
            initialfile=os.path.basename(stem) + ".txt",
            initialdir=os.path.dirname(os.path.abspath(stem)),
            defaultextension=".txt")
        if path:
            txt, mid = save_take(path, st["takes"][k])
            messagebox.showinfo("saved", f"{txt}\n{mid}")

    for label, fn in (("Play", play), ("Discard", discard),
                      ("Save...", save), ("Quit", root.destroy)):
        tk.Button(bar, text=label, command=fn, takefocus=0).pack(
            side="left", padx=4)
    root.bind_all("<KeyPress>", press)
    root.bind_all("<KeyRelease>", release)
    show()
    root.mainloop()
    return 0


def run_edit(path: str) -> int:
    tk, _fd, messagebox = _tk()
    notes = load_any(path)
    root = tk.Tk()
    root.title(f"tapmelody: edit {os.path.basename(path)}")
    st = {"notes": notes}
    lb = tk.Listbox(root, width=48, height=20, font=("Menlo", 12),
                    exportselection=False)
    lb.pack(side="left", fill="both", expand=True, padx=6, pady=6)
    side = tk.Frame(root)
    side.pack(side="right", fill="y", padx=6)

    def refresh(sel=None):
        lb.delete(0, "end")
        for n in st["notes"]:
            lb.insert("end", f"{n.onset:9.3f} s {n.duration:7.3f} s  "
                      f"{n.note:3d} {_note_name(n.note):4s}")
        if sel is not None and st["notes"]:
            sel = min(sel, len(st["notes"]) - 1)
            lb.selection_set(sel)
            lb.see(sel)

    def cur():
        s = lb.curselection()
        return s[0] if s else None

    def op(fn, *a):
        def run(_e=None):
            i = cur()
            if i is not None:
                st["notes"] = fn(st["notes"], i, *a)
                refresh(i)
        return run

    def play_one(_e=None):
        i = cur()
        if i is not None:
            n = st["notes"][i]
            play_notes([n._replace(onset=0.0)], wait=False)

    def save(_e=None):
        txt, mid = save_take(path, st["notes"])
        messagebox.showinfo("saved", f"{txt}\n{mid}")

    for label, fn in (("Play note (p)", play_one),
                      ("Play all", lambda: play_notes(st["notes"], wait=False)),
                      ("Up a semitone (+)", op(edit_nudge, 1)),
                      ("Down a semitone (-)", op(edit_nudge, -1)),
                      ("Merge with next (m)", op(edit_merge)),
                      ("Split in two (s)", op(edit_split)),
                      ("Delete (d)", op(edit_delete)),
                      ("Save", save), ("Quit", root.destroy)):
        tk.Button(side, text=label, command=fn).pack(fill="x", pady=2)
    for key, fn in (("p", play_one), ("plus", op(edit_nudge, 1)),
                    ("equal", op(edit_nudge, 1)),
                    ("minus", op(edit_nudge, -1)), ("m", op(edit_merge)),
                    ("s", op(edit_split)), ("d", op(edit_delete))):
        root.bind(f"<KeyPress-{key}>", fn)
    refresh(0)
    root.mainloop()
    return 0


# ------------------------------------------------------------------ CLI

def load_any(path: str) -> list[Note]:
    if path.lower().endswith((".mid", ".midi")):
        return read_midi(path)
    return read_notelist(path)


def cmd_convert(a) -> int:
    notes = load_any(a.input)
    if a.mono:
        notes = make_monophonic(notes)
    if a.transpose:
        notes = transpose(notes, a.transpose)
    if a.quantize is not None:
        notes = quantize(notes, a.quantize)
    try:
        if a.output.lower().endswith((".mid", ".midi")):
            write_midi(a.output, notes)
        else:
            write_notelist(a.output, notes)
    except ValueError as e:
        print(f"{a.output}: {e} (use --mono to end overlapping notes at "
              "the next onset)", file=sys.stderr)
        return 1
    print(f"{a.output}: {_describe(notes)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tapmelody.py",
        description="Record a melody on the keyboard or from a hummed WAV, "
        "and write it as a note list (.txt) and a Standard MIDI File (.mid). "
        "Without a subcommand: record.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("record", help="tk window: the keyboard is a piano")
    r.add_argument("-o", "--output", default="take",
                   help="default file stem for Save (writes STEM.txt and "
                   "STEM.mid; default: take)")
    r.add_argument("--velocity", type=int, default=DEFAULT_VELOCITY,
                   help="velocity of every note (default 100)")
    r.add_argument("--base", type=int, default=60,
                   help="MIDI note of the lower row's Z key (default 60)")
    c = sub.add_parser("convert", help="convert between .txt and .mid")
    c.add_argument("input", help="IN.txt or IN.mid (type 0 or 1)")
    c.add_argument("-o", "--output", required=True, help="OUT.txt or OUT.mid")
    c.add_argument("--quantize", type=float, metavar="GRID_S", default=None,
                   help="snap onsets and ends to this grid in seconds "
                   "(default: off, the timing is kept)")
    c.add_argument("--transpose", type=int, default=0, metavar="N",
                   help="shift every note by N semitones")
    c.add_argument("--mono", action="store_true",
                   help="end overlapping notes at the next onset (for "
                   "polyphonic .mid input)")
    pl = sub.add_parser("play", help="render IN to a WAV and play it")
    pl.add_argument("input", help="IN.txt or IN.mid")
    pl.add_argument("--shape", choices=("square", "sine"), default="square")
    pl.add_argument("--wav", help="also keep the WAV at this path")
    t = sub.add_parser("transcribe", help="hummed WAV -> note list and .mid "
                       f"(needs librosa: {LIBROSA_PIP})")
    t.add_argument("input", help="IN.wav")
    t.add_argument("-o", "--output", required=True,
                   help="OUT.txt (OUT.mid is written next to it)")
    t.add_argument("--min-note", type=float, default=0.1, metavar="S",
                   help="shortest note in seconds (default 0.1)")
    t.add_argument("--fmin", type=float, default=65.0,
                   help="lowest pitch in Hz (default 65, about C2)")
    t.add_argument("--fmax", type=float, default=1000.0,
                   help="highest pitch in Hz (default 1000)")
    e = sub.add_parser("edit", help="tk window to correct a note list")
    e.add_argument("input", help="IN.txt (saved in place, with IN.mid)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cmd = args.cmd or "record"
    if cmd == "record":
        return run_record(getattr(args, "output", "take"),
                          getattr(args, "velocity", DEFAULT_VELOCITY),
                          getattr(args, "base", 60))
    if cmd == "convert":
        return cmd_convert(args)
    if cmd == "play":
        notes = load_any(args.input)
        if args.wav:
            render_wav(args.wav, notes, shape=args.shape)
        play_notes(notes, shape=args.shape)
        return 0
    if cmd == "transcribe":
        notes = transcribe(args.input, args.min_note, args.fmin, args.fmax)
        txt, mid = save_take(args.output, notes)
        print(f"{txt}, {mid}: {_describe(notes)}; correct it with: "
              f"tapmelody.py edit {txt}")
        return 0
    if cmd == "edit":
        return run_edit(args.input)
    return 1


if __name__ == "__main__":
    sys.exit(main())
