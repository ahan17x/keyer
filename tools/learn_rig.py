#!/usr/bin/env python3
"""The rig of the learning test (docs/LEARN.md): the speaker on tile 1, tile
0's capture engine as the listener, the learned program on tile 2, all on
the Keyer-N golden model through its pin-level host.

  learn_rig.py accept ID                     the case file's acceptance (LEARN.md 6)
  learn_rig.py record ID -R R -o F [--case N] [--shuffle]
                                             the recordings of LEARN.md 5 as one file
  learn_rig.py learn F OUTDIR                run the learner on a recordings file, apart (LEARN.md 2)
  learn_rig.py check ID PROG.s -R R [--wrong] [-o F]
                                             the three trials of LEARN.md 7
  learn_rig.py listen ID                     one recording beside the pads it watched
  learn_rig.py twin ID PROG.s [-R R] [--tol C]
                                             the program's pins beside the speaker's, same messages

R is the draw's randomness (64 hex), or `dev` for the development seeds.

The rig knows the judges (through tools/learn_cases/); the learner
(tools/keyerlearn.py) is never imported here and never imports this.
The recordings file names no protocol.

SPDX-License-Identifier: Apache-2.0
"""
import argparse
import hashlib
import importlib
import json
import os
import random
import re
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges"), os.path.join(HERE, "learn_cases")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import learn_pool as lp  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

run = kh.run_sync
LISTENER, SPEAKER, LEARNED = 0, 1, 2
MEM512 = 1                 # the chip as built: tile 0 has 512 words, tiles 1 and 2 have 256 (SEMANTICS 19)
CAP_LEN = 511              # entries in tile 0's memory (docs/CAPTURE.md)
MAX_WINDOWS = 8            # LEARN.md 5
OVERLAP = 40               # entries a window shares with the one before it
N_RANDOM = 16              # LEARN.md 5, item 3
N_MULTI = 4                # item 4
N_TRIALS = 3               # LEARN.md 7
DEV_R = "dev"
# One constant of the rig's own host timing per kind of route, measured on
# the model by _lag() and checked against the pads by
# tools/test_learn_rig.py: an entry's cycle on the pads is the cycle the
# arming transaction started at, plus the deltas up to the entry, plus LAG.
LAG = {}


# ---------------------------------------------------------------- case files

def case(jid):
    """tools/learn_cases/<id>.py, with the defaults a case file may leave out.
    A synthetic case (SYNTH = True: a speaker written for the learner's
    development, tools/learn_cases/synth/) has no judge: its judge() is
    twin_judge, the speaker's own waveform."""
    m = importlib.import_module(jid)
    m.ID = jid
    m.MESSAGE = [sorted(set(int(v) for v in vals)) for vals in m.MESSAGE]
    if not hasattr(m, "valid"):
        m.valid = lambda msg: True
    if getattr(m, "SYNTH", False):
        m.FW = os.path.join(HERE, "learn_cases", "synth", m.FW)
        m.SYMBOLS = getattr(m, "SYMBOLS", {})
        m.TX = list(m.TX)
        m.PINS = {"p%d" % p: p for p in m.TX}
        if not hasattr(m, "judge"):
            m.judge = lambda rig, messages, _m=m: twin_judge(_m, rig, messages)
        return m
    j = importlib.import_module("test_judge_" + jid)
    if not hasattr(m, "CLK_HZ"):
        m.CLK_HZ = int(getattr(j, "RTL_CLK_HZ", pj.CLOCKS[0]))
    rc = j.rtl_case(m.CLK_HZ)
    if not hasattr(m, "FW"):
        m.FW = rc["fw"]
    if not hasattr(m, "SYMBOLS"):
        m.SYMBOLS = dict(rc.get("symbols") or {})
    if not hasattr(m, "PINS"):
        m.PINS = dict(rc["pins"])
    if not hasattr(m, "TX"):
        m.TX = sorted(p for p in m.PINS.values() if p < 8 or p >= 18)
    return m


def is_message(c, msg):
    return len(msg) == len(c.MESSAGE) and all(b in vals for b, vals in zip(msg, c.MESSAGE)) and bool(c.valid(list(msg)))


def random_message(c, rng):
    for _ in range(10000):
        msg = [rng.choice(vals) for vals in c.MESSAGE]
        if c.valid(list(msg)):
            return msg
    raise ValueError("%s: no valid message in 10000 tries" % c.ID)


def flips(c, msg):
    """Every copy of msg with one bit of one byte flipped that is a message."""
    out = []
    for i in range(len(msg)):
        for b in range(8):
            m2 = list(msg)
            m2[i] ^= 1 << b
            if is_message(c, m2):
                out.append(m2)
    return out


def seed(R, what, jid, n=0):
    return lp.seed(R, what, jid, n)


def training_lists(c, R):
    """The message lists of LEARN.md 5, in order: (kind, [message, ...])."""
    rng = random.Random(seed(R, "train", c.ID, 0))
    base = random_message(c, rng)
    out = [("base", [base])]
    out += [("flip", [m]) for m in flips(c, base)]
    out += [("random", [random_message(c, rng)]) for _ in range(N_RANDOM)]
    out += [("multi", [random_message(c, rng) for _ in range(c.N)]) for _ in range(N_MULTI)]
    return out


def trial_messages(c, R, trial):
    rng = random.Random(seed(R, "test", c.ID, trial))
    return [random_message(c, rng) for _ in range(c.N)]


def inbox_of(messages):
    return [b for m in messages for b in m]


# ---------------------------------------------------------------- the crossbar's routes

def own_index(pin):
    return pin if pin < 8 else pin - 10


def route(tx):
    """How tile 0's capture engine watches the pins `tx` (LEARN.md 5):
    group, watch mask, per channel (pad, capture bit, extra cycles), and the
    PASS and LOOP bytes, None where the front end keeps its reset value."""
    tx = list(tx)
    if not 1 <= len(tx) <= 4:
        raise ValueError("1 to 4 pins, not %r" % (tx,))
    if all(p < 8 for p in tx) and len({p // 4 for p in tx}) == 1:
        ch = [dict(pad=p, bit=p % 4, extra=0) for p in tx]
        return dict(kind="direct", group=tx[0] // 4, mask=sum(1 << c["bit"] for c in ch), chan=ch,
                    pass_=None, loop=None, spare=[])
    pas, loop, ch, spare = [0] * kh.PASS_BYTES, [0] * kh.LOOP_BYTES, [], []
    free = [p for p in range(18, 24) if p not in tx]
    for n, p in enumerate(tx):
        j = n + 1                                  # ui[3 + j] = ui4..ui7 = capture group 3, bit n
        if p >= 18:
            loop[j] = kh.loop_byte(p - 16)
            ch.append(dict(pad=p, bit=n, extra=0))
        else:
            s = free.pop(0)
            spare.append(s)
            pas[own_index(s)] = kh.pass_byte(p)
            loop[j] = kh.loop_byte(s - 16)
            ch.append(dict(pad=p, bit=n, extra=2))  # SEMANTICS 18.2: two cycles
    return dict(kind="loop", group=3, mask=(1 << len(tx)) - 1, chan=ch,
                pass_=pas if spare else None, loop=loop, spare=spare)


# ---------------------------------------------------------------- one run of the chip

class _View:
    """rig.m for a judge: the chip's pads, the tile's machine for the rest,
    the cycle count stopped at the end of the case (tools/concurrency.py's
    TileView without a pin map)."""

    def __init__(self, rec, chip):
        object.__setattr__(self, "_r", rec)
        object.__setattr__(self, "_k", chip)

    def pad(self):
        return self._k.pad()

    @property
    def cycle(self):
        r = self._r                      # counted from the firmware's start, as the trace is
        if r.t0 is None:
            return 0
        return r.n_cycles if r.stopped else min(self._k.cycle - r.t0, r.n_cycles)

    @property
    def uio_oe(self):
        return self._k.tiles[self._r.tile].uio_oe & 0xFF

    def __getattr__(self, name):
        if name in ("ext_uio", "ext_ui"):
            return getattr(self._k, name)
        return getattr(self._k.tiles[self._r.tile], name)

    def __setattr__(self, name, v):
        if name in ("ext_uio", "ext_ui"):
            setattr(self._k, name, v)
        else:
            setattr(self._k.tiles[self._r.tile], name, v)


class Rec:
    """What a judge sees of a run: proto_judge.Rig's interface on one tile
    of the chip (the pads from the cycle the firmware starts)."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, tile, clk_hz, n_cycles):
        self.tile, self.clk_hz, self.n_cycles = tile, int(clk_hz), int(n_cycles)
        self.t0 = None
        self.stopped = False
        self.trace = []
        self.out = {0: [], 1: []}
        self.out_at = {0: [], 1: []}
        self.models = []
        self.chip = self.m = None

    def attach(self, chip):
        self.chip = chip
        self.m = _View(self, chip)

    @property
    def cycle(self):
        return 0 if self.t0 is None else min(self.chip.cycle - self.t0, self.n_cycles)

    def level(self, pin):
        return (self.chip.pad() >> pin) & 1

    def set_ext(self, pin, v):
        k = self.chip
        if pin < 8:
            k.ext_uio = (k.ext_uio & ~(1 << pin)) | ((1 if v else 0) << pin)
        elif 11 <= pin < 16:
            k.ext_ui = (k.ext_ui & ~(1 << (pin - 8))) | ((1 if v else 0) << (pin - 8))
        else:
            raise ValueError("pin %d cannot be driven from outside" % pin)

    def driven(self, pin):
        return pin >= 16 or bool((self.m.uio_oe >> pin) & 1)

    def halted(self, tid=0):
        return self.chip.tiles[self.tile].threads[tid].halted

    def pending(self, tid=0):
        return 0

    def add(self, model):
        self.models.append(model)
        return model

    def pre(self, k):
        if self.t0 is None:
            if not any(t.running for t in k.tiles[self.tile].threads):
                return
            self.t0 = k.cycle
        if self.stopped:
            return
        c = k.cycle - self.t0
        if c >= self.n_cycles:
            self.stopped = True
            return
        p = k.pad()
        if not self.trace or self.trace[-1][1] != p:
            self.trace.append((c, p))
        for f in self.models:
            f(self)
        t = k.tiles[self.tile]
        for tid in (0, 1):
            b = t.host_outbox_pop(tid)
            if b is not None:
                self.out[tid].append(b)
                self.out_at[tid].append(c)


def run_chip(words, tile, tx, inbox, n_cycles, clk_hz, rt=None, arm_at=None, io=None, stop_when_full=False):
    """One run from reset: load `words` into `tile`, give it the pins `tx`,
    fill thread 0's inbox, start thread 0, run n_cycles. With a route `rt`
    tile 0's capture engine records: armed before the start, or (arm_at)
    that many cycles after it. Returns (rec, capture) where capture is None
    or dict(armed, entries, status); `armed` is the cycle the arming
    transaction started at, counted from the firmware's start (arm_at asks
    for that cycle). io: as
    tools/concurrency.py's, every cycle's inputs and pads for the RTL
    replay."""
    k = KeyerN(3, mem512=MEM512)
    k.ext_uio = 0xFF
    rec = Rec(tile, clk_hz, n_cycles)
    rec.attach(k)
    ins, outs = [], []

    def pre(kk):
        rec.pre(kk)
        if io is not None:
            c = kk.cycle
            i = (kk.ext_ui & 0xFF, kk.ext_uio & 0xFF)
            if not ins or ins[-1][1:] != i:
                ins.append((c,) + i)
            o = tuple(kk.pads())
            if not outs or outs[-1][1:] != o:
                outs.append((c,) + o)

    t = ModelTransport(k, on_cycle=pre)
    fe = kh.KeyerHost(t)
    h = kh.KeyerHost(t, core=tile)
    lis = kh.KeyerHost(t, core=LISTENER)
    run(h.load_program(list(words)))
    own = [0] * kh.OWN_BYTES
    for p in tx:
        own[own_index(p)] = 1 << tile
    run(fe.own(own))
    armed = None
    if rt is not None:
        if rt["pass_"] is not None:
            run(fe.passthru(rt["pass_"]))
        if rt["loop"] is not None:
            run(fe.loop(rt["loop"]))
        run(lis.capture_config(rt["group"], rt["mask"], 0, 0, base=0, length=CAP_LEN))
    if inbox:
        run(h.push(0, list(inbox)))
    if rt is not None and arm_at is None:
        run(fe.coresel(1 << LISTENER))
        armed = k.cycle
        run(t.xfer(0x80 | kh.R_CR_CTRL, [kh.CR_ARM]))
    run(h.run(1))
    if rt is not None and arm_at is not None:
        run(fe.coresel(1 << LISTENER))
        while k.cycle - rec.t0 < arm_at:
            pre(k)
            k.step()
        armed = k.cycle
        run(t.xfer(0x80 | kh.R_CR_CTRL, [kh.CR_ARM]))
    lt = k.tiles[LISTENER].cr          # the listener's capture engine
    while rec.t0 is None or k.cycle - rec.t0 < n_cycles:
        pre(k)
        k.step()
        if stop_when_full and lt.cap_done and not (k.cycle & 255):
            break                          # the buffer is full: the rest of the run adds no entry
    rec.stopped = True
    cap = None
    if rt is not None:
        run(h.stop())
        st = run(lis.cr_status())
        cap = dict(armed=armed - rec.t0, entries=[list(e) for e in run(lis.capture_read(0))], status=st["raw"])
    if io is not None:
        io.update(ins=ins, outs=outs, cycles=k.cycle)
    return rec, cap


class _OneTile:
    """A chip of one 256-word tile, for run_tile (development only)."""

    def __init__(self, m, tile, tx):
        self.m, self.tiles = m, {tile: m}
        self.keep = sum(1 << p for p in tx) | 0x00FF00           # the tile's own pads, and the ui pads as given
        self.idle = 0x0000FF                                      # every other uio pad pulled up, uo pad low

    @property
    def cycle(self):
        return self.m.cycle

    def pad(self):
        return (self.m.pad() & self.keep) | (self.idle & ~self.keep)

    ext_uio = property(lambda self: self.m.ext_uio, lambda self, v: setattr(self.m, "ext_uio", v))
    ext_ui = property(lambda self: self.m.ext_ui, lambda self, v: setattr(self.m, "ext_ui", v))


def run_tile(words, tx, inbox, n_cycles, clk_hz):
    """run_chip's judge view from ONE 256-word tile of the model, with no
    host SPI, no other tile and no capture engine: about ten times faster.
    A development shortcut (`check --quick`, `twin --quick`); the run of
    LEARN.md 7 never uses it. tools/test_learn_rig.py checks that it gives
    run_chip's changes on the reference case."""
    import keyersim_s0
    m = keyersim_s0.Tile256(LEARNED)
    m.load(list(words) + [0] * (256 - len(words)))
    m.ext_uio, m.ext_ui = 0xFF, 0x04
    for b in inbox:
        m.host_inbox_push(0, b)
    k = _OneTile(m, LEARNED, tx)
    rec = Rec(LEARNED, clk_hz, n_cycles)
    rec.attach(k)
    m.host_run(0, True)
    rec.t0 = m.cycle - 1                   # the rig counts from the cycle after the start takes effect
    while k.cycle - rec.t0 < n_cycles:
        rec.pre(k)
        m.step()
    rec.stopped = True
    return rec, None


QUICK = False      # set by --quick: judge_run and twin use run_tile


def _run(words, tile, tx, inbox, n, clk_hz, io=None):
    if QUICK:
        if io is not None or os.environ.get("KEYER_LEARN_RUN"):
            raise SystemExit("--quick is for development only")
        return run_tile(words, tx, inbox, n, clk_hz)
    return run_chip(words, tile, tx, inbox, n, clk_hz, io=io)


# ---------------------------------------------------------------- recordings

def _lag(kind):
    """LAG[kind], measured once with a program that changes a pin twice:
    with the engine armed before the start (the first change gives the
    constant) and armed between the two changes (the second must give the
    same)."""
    if kind in LAG:
        return LAG[kind]
    tx = [4] if kind == "direct" else [21]
    on, off = ("oen", "oef") if kind == "direct" else ("set", "clr")    # uio4: pulled up, driven low, released
    src = "\n".join(["        delay 255", "        delay 255", "        delay 255", "        %s %d" % (on, tx[0]),
                     "        delay 255", "        delay 255", "        %s %d" % (off, tx[0]), "        halt"]) + "\n"
    words = assemble_text(src, 60_000_000)
    rt = route(tx)
    assert rt["kind"] == kind
    rec, cap = run_chip(words, SPEAKER, tx, [], 2800, 60_000_000, rt=rt)
    first, second = [c for c, _ in rec.edges(tx[0])[1:3]]
    e = cap["entries"]
    assert len(e) == 3 and e[0][0] == 0 and e[2][0] == second - first, e
    lag = first - (cap["armed"] + e[1][0])
    rec2, cap2 = run_chip(words, SPEAKER, tx, [], 2800, 60_000_000, rt=rt, arm_at=first + 200 - lag)
    e2 = cap2["entries"]
    assert len(e2) == 2 and second - (cap2["armed"] + e2[1][0]) == lag, (kind, lag, cap2)
    LAG[kind] = lag
    return lag


def absolute(cap, kind):
    """A window's entries as [(cycle, nibble)], in cycles of the pads
    counted from the firmware's start. Idle entries (the value of the one
    before) are kept: they carry time."""
    t = cap["armed"] + _lag(kind)
    out = []
    for d, v in cap["entries"]:
        t += d
        out.append((t, v))
    return out


def join(windows):
    """The changes of several windows' absolute entries as one list
    [(cycle, nibble)] (the first is the level at arming). Where two windows
    overlap they must agree (LEARN.md 5)."""
    out = []
    for w in windows:
        ch = [x for i, x in enumerate(w) if i == 0 or x[1] != w[i - 1][1]]
        if not out:
            out = ch
            continue
        last = out[-1][0]
        start = ch[0][0]
        old = [x for x in out if x[0] > start]
        new_in = [x for x in ch[1:] if x[0] <= last]
        if old != new_in:
            raise ValueError("windows disagree where they overlap: %s / %s" % (old[:4], new_in[:4]))
        lvl = [x for x in out if x[0] <= start][-1][1]
        if lvl != ch[0][1]:
            raise ValueError("the level at arming (%X) is not the level recorded before (%X)" % (ch[0][1], lvl))
        out += [x for x in ch[1:] if x[0] > last]
    return out


def channel_edges(changes, rt):
    """Per channel [(cycle, level)] from a joined list."""
    out = []
    for c in rt["chan"]:
        e = []
        for t, v in changes:
            b = (v >> c["bit"]) & 1
            if not e or e[-1][1] != b:
                e.append([t - c["extra"], b])
        out.append(e)
    return out


class NotRecorded(Exception):
    """A run the listener could not record (LEARN.md 5: it is left out)."""


def record(c, messages, words=None, io_list=None):
    """One recording of the speaker with `messages`: dict(messages, end,
    windows, edges, complete). io_list collects each run's io."""
    if words is None:
        words = speaker_words(c)
    rt = route(c.TX)
    n = int(c.cycles(messages, c.CLK_HZ))
    wins, arm_at = [], None
    complete = True
    while True:
        io = {} if io_list is not None else None
        rec, cap = run_chip(words, SPEAKER, c.TX, inbox_of(messages), n, c.CLK_HZ, rt=rt, arm_at=arm_at, io=io,
                            stop_when_full=True)
        if io_list is not None:
            io_list.append(io)
        if cap["status"] & 8:
            raise NotRecorded("the capture engine lost entries (overflow)")
        wins.append(cap)
        if len(cap["entries"]) < CAP_LEN:
            break
        if len(wins) == MAX_WINDOWS:
            complete = False
            break
        a = absolute(cap, rt["kind"])
        arm_at = a[-OVERLAP][0] - _lag(rt["kind"])
    try:
        changes = join([absolute(w, rt["kind"]) for w in wins])
    except ValueError as e:
        raise NotRecorded(str(e))
    last = absolute(wins[-1], rt["kind"])[-1][0]
    return dict(messages=[list(m) for m in messages], end=last, complete=complete,
                windows=[dict(armed=w["armed"], entries=w["entries"]) for w in wins],
                edges=channel_edges(changes, rt)), rec


def record_quick(c, messages, words=None):
    """A development shortcut (never used by the run of LEARN.md 7): the
    recording that record() gives, made from the pads of one 256-word tile
    of the model with no host SPI and no capture engine, about twenty
    times faster. tools/test_learn_rig.py checks it equals record() on the
    reference case. The capture memory's limit is applied to the count of
    changes."""
    import keyersim_s0
    if words is None:
        words = speaker_words(c)
    n = int(c.cycles(messages, c.CLK_HZ))
    m = keyersim_s0.Tile256(SPEAKER)
    m.load(list(words) + [0] * (256 - len(words)))
    m.ext_uio, m.ext_ui = 0xFF, 0x04
    for b in inbox_of(messages):
        m.host_inbox_push(0, b)
    idle = m.pad()
    m.host_run(0, True)
    trace = []
    c0 = m.cycle
    while m.cycle - c0 < n:
        p = m.pad()
        if not trace or trace[-1][1] != p:
            trace.append((m.cycle - c0 + 1, p))     # the rig counts from the cycle after the start takes effect
        m.step()
    mask = sum(1 << p for p in c.TX)
    ch = [(-300, idle)] + [x for i, x in enumerate(trace) if (i == 0 and (x[1] ^ idle) & mask)
                           or (i > 0 and (x[1] ^ trace[i - 1][1]) & mask)]
    limit = MAX_WINDOWS * (CAP_LEN - OVERLAP)
    complete = len(ch) <= limit
    ch = ch[:limit]
    edges = []
    for p in c.TX:
        e = []
        for t, v in ch:
            b = (v >> p) & 1
            if not e or e[-1][1] != b:
                e.append([t, b])
        edges.append(e)
    last = max([e[-1][0] for e in edges] + [0])
    last += ((n - last) // 4095) * 4095 if n > last else 0
    return dict(messages=[list(x) for x in messages], end=last, complete=complete, windows=[], edges=edges)


def speaker_words(c):
    path = c.FW if os.path.isabs(c.FW) else pj.fw_path(c.FW)
    words, _, _ = pj.assemble(path, c.CLK_HZ, c.SYMBOLS, 256)
    return words[:max(i for i, w in enumerate(words) if w) + 1]


def assemble_text(src, clk_hz, max_words=256):
    words, _, _ = keyerasm.assemble(src, symbols={"CLK_HZ": int(clk_hz)})
    if not words:
        raise ValueError("the program is empty")
    if max(words) > max_words - 1:
        raise ValueError("the program reaches word %d, past %d" % (max(words), max_words))
    lst = keyerasm.to_list(words)
    return lst[:max(words) + 1]


LEFT_OUT = []      # the runs the last recordings_file() could not record: (kind, messages, why)


def recordings_file(c, R, case_no=0, shuffle=False, log=None, io_list=None, quick=False):
    """The file the learner is given (LEARN.md 5): no name, no judge."""
    words = speaker_words(c)
    rt = route(c.TX)
    recs, left_out = [], []
    for kind, msgs in training_lists(c, R):
        label = " ".join(bytes(m).hex() for m in msgs)
        try:
            r = record_quick(c, msgs, words) if quick else record(c, msgs, words, io_list)[0]
        except NotRecorded as e:
            left_out.append((kind, label, str(e)))
            if log:
                log("  %-6s %s: NOT RECORDED: %s" % (kind, label, e))
            continue
        if not r.pop("complete"):          # LEARN.md 5: a run that needs more than 8 windows is not recorded
            left_out.append((kind, label, "more than %d windows" % MAX_WINDOWS))
            if log:
                log("  %-6s %s: NOT RECORDED: it needs more than %d windows" % (kind, label, MAX_WINDOWS))
            continue
        recs.append(r)
        if log:
            log("  %-6s %s: %d window(s), %d changes" % (kind, label, len(r["windows"]), sum(len(e) for e in r["edges"])))
    if log:
        log("recorded %d runs, %d left out" % (len(recs), len(left_out)))
    LEFT_OUT[:] = left_out
    f = dict(format=1, case=0, clock_hz=c.CLK_HZ, pullups_on_uio=True,
                listener=dict(entries=CAP_LEN, delta_bits=12, max_windows=MAX_WINDOWS),
                channels=[dict(pad=ch["pad"]) for ch in rt["chan"]],
                message_bytes=len(c.MESSAGE), recordings=recs)
    return shuffled(f) if shuffle else f


# ---------------------------------------------------------------- the check

def judge_run(c, words, messages, tile=LEARNED, io=None):
    """Run `words` on `tile` with the messages and let the judge decide:
    (passed, text)."""
    try:
        n = int(c.cycles(messages, c.CLK_HZ))
        rec, _ = _run(words, tile, c.TX, inbox_of(messages), n, c.CLK_HZ, io=io)
        if rec.t0 is None:
            return False, "the program never started"
        c.judge(rec, [list(m) for m in messages])
        return True, ""
    except Exception as e:         # an AssertionError is a fail; so is anything else, with its text
        return False, traceback.format_exception_only(type(e), e)[-1].strip()[:400]


_POP = re.compile(r"^(\s*(?:[A-Za-z_.][\w.]*:)?\s*)pop\s+(r[0-7])\b(.*)$", re.I)


def wrong_program(src):
    """LEARN.md 8: one instruction added after the first POP of the text,
    complementing the byte it took."""
    out, done = [], False
    for line in src.splitlines():
        out.append(line)
        m = _POP.match(line.split(";")[0]) if not done else None
        if m:
            out.append("        xori %s, 0xFF        ; control: the wrong program" % m.group(2))
            done = True
    if not done:
        raise ValueError("the program has no POP")
    return "\n".join(out) + "\n"


def check(c, src, R, wrong=False, io_list=None):
    """The three trials: dict(passed, trials=[(passed, text)], words)."""
    if wrong:
        src = wrong_program(src)
    try:
        words = assemble_text(src, c.CLK_HZ)
    except Exception as e:
        return dict(passed=False, trials=[], words=0, error="does not assemble: %s" % str(e)[:300])
    trials = []
    for t in range(1, N_TRIALS + 1):
        io = {} if io_list is not None else None
        trials.append(judge_run(c, words, trial_messages(c, R, t), io=io))
        if io_list is not None:
            io_list.append(io)
    return dict(passed=all(p for p, _ in trials), trials=trials, words=len(words))


def accept(c, log=print):
    """LEARN.md 6: the speaker's own firmware passes judge() for 3 random
    message lists, and fails when one bit of one message is changed after
    the judge was told the original."""
    if not pj.sigrok_ready():
        raise SystemExit("sigrok-cli or the pinned decoders are missing: the judges cannot decide")
    words = speaker_words(c)
    rng = random.Random(seed("accept", "accept", c.ID, 0))
    ok = True
    for n in range(3):
        msgs = [random_message(c, rng) for _ in range(c.N)]
        p, text = judge_run(c, words, msgs)
        log("%s list %d %s: %s %s" % (c.ID, n + 1, " ".join(bytes(m).hex() for m in msgs), "pass" if p else "FAIL", text))
        ok &= p
        k = rng.randrange(len(msgs))
        alts = flips(c, msgs[k])
        if not alts:
            log("%s list %d: no one-bit change is a message" % (c.ID, n + 1))
            ok = False
            continue
        changed = list(msgs)
        changed[k] = rng.choice(alts)
        p2, text2 = judge_run_told(c, words, changed, msgs)
        log("%s list %d with %s sent in place of %s: %s %s" % (
            c.ID, n + 1, bytes(changed[k]).hex(), bytes(msgs[k]).hex(), "rejected" if not p2 else "ACCEPTED", text2[:120]))
        ok &= not p2
    return ok


def changed_message(c, words, R, io_list=None):
    """A control added after the pre-registration and before the run
    (LEARN.md 10a): in each of the three trials the program is given the
    trial's messages with ONE bit of one message changed, and the judge is
    told the trial's messages. It must fail all three. Unlike the
    wrong-program control of LEARN.md 8, the changed bit is always one the
    case file lets vary, so it cannot fall on a byte the format ignores.
    dict(trials=[(passed, text)], held)."""
    trials = []
    for t in range(1, N_TRIALS + 1):
        told = trial_messages(c, R, t)
        rng = random.Random(seed(R, "changed", c.ID, t))
        ks = [k for k in range(len(told)) if flips(c, told[k])]
        if not ks:
            trials.append((True, "no one-bit change is a message"))
            continue
        k = rng.choice(ks)
        sent = list(told)
        sent[k] = rng.choice(flips(c, told[k]))
        io = {} if io_list is not None else None
        trials.append(judge_run_told(c, words, sent, told, io=io))
        if io_list is not None:
            io_list.append(io)
    return dict(trials=trials, held=not any(p for p, _ in trials))


def judge_run_told(c, words, sent, told, io=None):
    try:
        n = int(c.cycles(told, c.CLK_HZ))
        rec, _ = _run(words, LEARNED, c.TX, inbox_of(sent), n, c.CLK_HZ, io=io)
        c.judge(rec, [list(m) for m in told])
        return True, ""
    except Exception as e:
        return False, traceback.format_exception_only(type(e), e)[-1].strip()[:400]


# ---------------------------------------------------------------- the speaker's own waveform

def twin(c, words, messages, tol=0):
    """The program `words` beside the speaker's firmware, both on tile 2
    with the same messages: (same, text). Same: on every pin of the case
    the two have the same changes in the same order, each within `tol`
    cycles. The text names the first difference. A development and
    diagnosis tool; the test's verdict is the judge's."""
    n = int(c.cycles(messages, c.CLK_HZ))
    a, _ = _run(speaker_words(c), LEARNED, c.TX, inbox_of(messages), n, c.CLK_HZ)
    b, _ = _run(words, LEARNED, c.TX, inbox_of(messages), n, c.CLK_HZ)
    return twin_compare(c, a, b, tol)


def twin_compare(c, a, b, tol=0):
    worst, lines = 0, []
    for p in c.TX:
        ea, eb = a.edges(p), b.edges(p)
        for i, (x, y) in enumerate(zip(ea, eb)):
            if x[1] != y[1]:
                lines.append("pin %d change %d: the speaker goes to %d at cycle %d, the program to %d at %d" % (
                    p, i, x[1], x[0], y[1], y[0]))
                break
            d = abs(x[0] - y[0])
            if d > tol:
                lines.append("pin %d change %d (to %d): the speaker at cycle %d, the program at %d (%+d)" % (
                    p, i, x[1], x[0], y[0], y[0] - x[0]))
                break
            worst = max(worst, d)
        else:
            if len(ea) != len(eb):
                lines.append("pin %d: the speaker has %d changes, the program %d (the first %d agree)" % (
                    p, len(ea) - 1, len(eb) - 1, min(len(ea), len(eb)) - 1))
    if lines:
        return False, "; ".join(lines)
    return True, "every change of every pin within %d cycles" % worst


def twin_judge(c, rig, messages, tol=2):
    """judge() of a synthetic case: the run must show the speaker's own
    waveform for the messages, each change within `tol` cycles."""
    n = int(c.cycles(messages, c.CLK_HZ))
    a, _ = _run(speaker_words(c), LEARNED, c.TX, inbox_of(messages), n, c.CLK_HZ)
    same, text = twin_compare(c, a, rig, tol)
    assert same, text


# ---------------------------------------------------------------- io files for the RTL replay

def write_io(io_list, d, prefix):
    """Each run's inputs and pads (run_chip's io) as <d>/<prefix>_<n>.json.gz,
    in the order the runs were made: what test/test_learn.py replays into
    the RTL."""
    import gzip
    os.makedirs(d, exist_ok=True)
    for n, io in enumerate(io_list):
        with gzip.open(os.path.join(d, "%s_%04d.json.gz" % (prefix, n)), "wt") as f:
            json.dump(dict(cycles=io["cycles"], ins=io["ins"], outs=io["outs"]), f, separators=(",", ":"))


def shuffled(f):
    """LEARN.md 8: the recordings file with the labels of the single-message
    runs moved one place along."""
    g = json.loads(json.dumps(f))
    single = [i for i, r in enumerate(g["recordings"]) if len(r["messages"]) == 1]
    labels = [g["recordings"][i]["messages"] for i in single]
    for n, i in enumerate(single):
        g["recordings"][i]["messages"] = labels[(n + 1) % len(single)]
    return g


# ---------------------------------------------------------------- the learner, apart

LEARNER_FILES = ("keyerlearn.py", "keyerasm.py", "keyer_isa.py", "keyersim.py")
LEARNER_TIMEOUT = 3600


def learner_sha256():
    with open(os.path.join(HERE, "keyerlearn.py"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def learn(recordings_path, outdir, timeout=LEARNER_TIMEOUT, files_dir=HERE):
    """Run the learner as LEARN.md 2 says: a separate process in a new
    directory that holds the learner, the chip's three tools and the
    recordings file, and nothing else; Python in isolated mode (no
    environment, no user site, no path but the directory). Returns
    dict(status, reason, seconds, program, description): status is
    `learned`, `declined`, `crashed` or `timeout`."""
    import shutil
    import subprocess
    import tempfile
    import time
    os.makedirs(outdir, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="keyerlearn_") as d:
        for f in LEARNER_FILES:
            shutil.copy(os.path.join(files_dir, f), os.path.join(d, f))
        shutil.copy(recordings_path, os.path.join(d, "recordings.json"))
        t = time.time()
        try:
            p = subprocess.run([sys.executable, "-I", "keyerlearn.py", "recordings.json", "out"], cwd=d,
                               capture_output=True, text=True, timeout=timeout, env={"PATH": "/usr/bin:/bin"})
            status, log = None, (p.stdout + p.stderr)
        except subprocess.TimeoutExpired as e:
            status, log = "timeout", ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        secs = time.time() - t
        res = dict(status=status, reason="", seconds=round(secs, 1), program=None, description=None)
        out = os.path.join(d, "out")
        if status is None:
            try:
                with open(os.path.join(out, "result.json")) as f:
                    r = json.load(f)
                res["status"] = r.get("status") if r.get("status") in ("learned", "declined") else "crashed"
                res["reason"] = str(r.get("reason", ""))[:1000]
            except Exception:
                res["status"] = "crashed"
                res["reason"] = "no result.json; exit %d; %s" % (p.returncode, log.strip()[-400:])
        for name, key in (("program.s", "program"), ("description.md", "description")):
            src = os.path.join(out, name)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(outdir, name))
                with open(src) as f:
                    res[key] = f.read()
        if res["status"] == "learned" and not res["program"]:
            res["status"], res["reason"] = "crashed", "status learned without program.s"
        with open(os.path.join(outdir, "learner.log"), "w") as f:
            f.write(log)
        with open(os.path.join(outdir, "result.json"), "w") as f:
            json.dump(dict(status=res["status"], reason=res["reason"], seconds=res["seconds"]), f)
    return res


# ---------------------------------------------------------------- one protocol's verdict, and the table

def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def learner_result(d):
    """What the learner left in directory d: (status, reason, program text)."""
    prog = _read(os.path.join(d, "program.s"))
    log = (_read(os.path.join(d, "log.txt")) or "").strip()
    try:
        r = json.loads(_read(os.path.join(d, "result.json")) or "")
        if not isinstance(r, dict):
            raise ValueError("result.json is not an object")
        status = r.get("status") if r.get("status") in ("learned", "declined") else "crashed"
        reason = str(r.get("reason", ""))[:1000]
    except ValueError:
        status, reason = "crashed", "no usable result.json: " + log[-300:]
    if log.endswith("exit 124") or log.endswith("exit 137"):       # the time limit: whatever it left does not count
        status, reason, prog = "timeout", "the learner was stopped at the time limit", None
    if status == "learned" and not prog:
        status, reason = "crashed", "status learned without program.s"
    return status, reason, prog


def verdict(c, R, learned_dir, recordings=None, io_dir=None, case_no=0, accept_file=None, learner_file=None):
    """LEARN.md 7 and 8 for one protocol, from the learner's output
    directories <learned_dir>/out and <learned_dir>/out_shuffled."""
    import hashlib
    res = dict(id=c.ID, case=case_no, clock_hz=c.CLK_HZ, pads=list(c.TX), message_bytes=len(c.MESSAGE),
               n_messages=c.N, learner_sha256=None, accepted=None)
    if learner_file and os.path.exists(learner_file):
        with open(learner_file, "rb") as f:
            res["learner_sha256"] = hashlib.sha256(f.read()).hexdigest()
    if accept_file:                                    # the case file's acceptance in this job (LEARN.md 6)
        t = (_read(accept_file) or "").strip().splitlines()
        res["accepted"] = bool(t) and t[-1].strip() == "accepted"
    planned = training_lists(c, R)
    if recordings:
        with open(recordings) as f:
            rf = json.load(f)
        rr = rf["recordings"]
        seen = set(tuple(m) for r in rr for m in r["messages"])
        res["recordings"] = dict(planned=len(planned), runs=len(rr), windows=sum(len(r["windows"]) for r in rr),
                                 changes=max([sum(len(e) for e in r["edges"]) for r in rr] or [0]),
                                 trial_messages_seen=sum(1 for t in range(1, N_TRIALS + 1)
                                                         for m in trial_messages(c, R, t) if tuple(m) in seen))
    status, reason, prog = learner_result(os.path.join(learned_dir, "out"))
    res["learner"] = dict(status=status, reason=reason)
    res["description"] = _read(os.path.join(learned_dir, "out", "description.md"))
    res["passed"], res["trials"], res["words"], res["twin"], res["wrong"], res["changed"] = False, [], 0, [], None, None
    if status == "learned":
        ios = [] if io_dir else None
        r = check(c, prog, R, io_list=ios)
        if io_dir:
            write_io(ios, io_dir, "trial")
        res.update(passed=r["passed"], trials=r["trials"], words=r["words"])
        if r.get("error"):
            res["learner"]["error"] = r["error"]
        else:
            words = assemble_text(prog, c.CLK_HZ)
            for t in range(1, N_TRIALS + 1):          # diagnosis only: the program beside the speaker
                try:
                    res["twin"].append(twin(c, words, trial_messages(c, R, t), tol=2)[1])
                except Exception as e:
                    res["twin"].append("twin failed: %s" % e)
        if r["passed"]:
            # LEARN.md 8, the wrong program. held: True (failed all three), False (passed one), None (not testable)
            ios = [] if io_dir else None
            try:
                w = check(c, prog, R, wrong=True, io_list=ios)
                if w.get("error"):
                    res["wrong"] = dict(trials=[], held=None, note="not testable: with the added instruction the program " + w["error"])
                else:
                    res["wrong"] = dict(trials=w["trials"], held=not any(p for p, _ in w["trials"]))
            except ValueError as e:
                res["wrong"] = dict(trials=[], held=None, note="not testable: %s" % e)
            if io_dir and ios:
                write_io(ios, io_dir, "ctlwrong")
            ios = [] if io_dir else None
            res["changed"] = changed_message(c, assemble_text(prog, c.CLK_HZ), R, io_list=ios)
            if io_dir and ios:
                write_io(ios, io_dir, "ctlchg")
    s_status, s_reason, s_prog = learner_result(os.path.join(learned_dir, "out_shuffled"))
    sh = dict(status=s_status, reason=s_reason, trials=[])
    if s_status == "learned":
        ios = [] if io_dir else None
        r = check(c, s_prog, R, io_list=ios)
        sh["trials"] = r["trials"]
        if io_dir and ios:
            write_io(ios, io_dir, "ctlshuf")
    sh["held"] = not any(p for p, _ in sh["trials"])
    res["shuffled"] = sh
    return res


def _short(text, n=160):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 3] + "..."


def report(result_paths, rtl_paths=(), planned=None):
    """The results table of LEARN.md 11 (markdown) from verdict files and
    test/test_learn.py's result files (rtl-<id>-<shard>.json). `planned`:
    the ids of the run, in order; one with no verdict file is a fail."""
    by_id = {}
    for p in sorted(result_paths):
        with open(p) as f:
            r = json.load(f)
        by_id[r["id"]] = r
    order = list(planned) if planned else sorted(by_id)
    order += [j for j in sorted(by_id) if j not in order]
    rtl = {}
    for p in rtl_paths:
        jid = os.path.basename(p)[len("rtl-"):].rsplit("-", 1)[0]
        with open(p) as f:
            r = json.load(f)
        a = rtl.setdefault(jid, dict(shards=0, files=0, replayed=0, cycles=0, trials=0, trials_total=0, mismatch=None))
        a["shards"] += 1
        for k in ("files", "replayed", "cycles", "trials", "trials_total"):
            a[k] += r.get(k, 0)
        a["mismatch"] = a["mismatch"] or r.get("mismatch")
    out = ["| Protocol | Clock | Recorded | Learner | Words | Trials | Result | Shuffled labels | Wrong program | Changed message | On the RTL |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    n_pass = 0
    notes = []
    for jid in order:
        r = by_id.get(jid)
        if r is None:
            out.append("| %s | - | - | no verdict | - | - | fail | - | - | - | - |" % jid)
            notes += ["**%s**: fail" % jid, "", "- No verdict file: a job of this protocol failed or ran out of time. Counted as a fail.", ""]
            continue
        rec = r.get("recordings") or {}
        recs = "%d of %d runs, %d windows" % (rec.get("runs", 0), rec.get("planned", rec.get("runs", 0)), rec.get("windows", 0))
        trials = "%d of %d" % (sum(1 for p, _ in r["trials"] if p), N_TRIALS) if r["trials"] else "-"
        sh = r["shuffled"]
        shuf = ("declined" if sh["status"] == "declined" else sh["status"] if sh["status"] != "learned"
                else "program, %d of %d" % (sum(1 for p, _ in sh["trials"] if p), N_TRIALS))
        shuf += "" if sh["held"] else " (**control failed**)"
        w = r.get("wrong")
        wrong = "-" if w is None else ("not testable" if w["held"] is None else "rejected" if w["held"] else "**accepted**")
        ch = r.get("changed")
        changed = "-" if ch is None else ("rejected" if ch["held"] else "**accepted**")
        a = rtl.get(jid)
        if not a:
            on_rtl = "-"
        elif a["mismatch"]:
            on_rtl = "**mismatch**"
        else:
            on_rtl = "%d of %d runs, %d of %d trials, %.1fM cycles, equal%s" % (
                a["replayed"], a["files"], a["trials"], a["trials_total"], a["cycles"] / 1e6,
                "" if a["shards"] == 3 else " (%d of 3 shards reported)" % a["shards"])
        n_pass += bool(r["passed"])
        out.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            jid, ("%g MHz" % (r["clock_hz"] / 1e6)) if r["clock_hz"] >= 1e6 else ("%g kHz" % (r["clock_hz"] / 1e3)),
            recs, r["learner"]["status"], r["words"] or "-", trials, "**pass**" if r["passed"] else "fail",
            shuf, wrong, changed, on_rtl))
        notes.append("**%s**: %s" % (jid, "pass" if r["passed"] else "fail"))
        notes.append("")
        if r.get("accepted") is False:
            notes.append("- **The case file was not accepted in this job** (LEARN.md 6): the judge's verdicts here are in doubt.")
        if rec.get("trial_messages_seen"):
            notes.append("- %d of the trials' messages were also among the training messages." % rec["trial_messages_seen"])
        if r["learner"]["status"] != "learned":
            notes.append("- The learner %s: %s" % (r["learner"]["status"], _short(r["learner"]["reason"], 400)))
        if r["learner"].get("error"):
            notes.append("- The learned program %s" % _short(r["learner"]["error"], 300))
        for n, (p, text) in enumerate(r["trials"], 1):
            if not p:
                notes.append("- Trial %d, the judge: %s" % (n, _short(text, 300)))
        if not r["passed"]:
            for n, t in enumerate(r["twin"], 1):
                notes.append("- Trial %d beside the speaker: %s" % (n, _short(t, 300)))
        if w and w.get("note"):
            notes.append("- Wrong-program control %s" % _short(w["note"], 200))
        if w and w["held"] is False:
            notes.append("- Wrong-program control: the program with its first inbox byte complemented still passed (%s)." %
                         ("the changed-message control was rejected, so that byte is one the format does not send" if ch and ch["held"] else "and so did a changed message"))
        notes.append("")
    out.append("")
    out.append("**%d of %d pass.**" % (n_pass, len(order)))
    out.append("")
    return "\n".join(out + notes)


def ids(what):
    """`run`: the 20 drawn ids. `dev`: the development ids that have a case
    file, in the draw's development order."""
    if not lp.DRAW_R:
        raise SystemExit("no draw yet: learn_pool.DRAW_R is empty")
    o = lp.order(lp.DRAW_R)
    if what == "run":
        return o[:lp.N_DRAW]
    if what == "all":
        return [j for j in o if os.path.exists(os.path.join(HERE, "learn_cases", j + ".py"))]
    return [j for j in o[lp.N_DRAW:] if os.path.exists(os.path.join(HERE, "learn_cases", j + ".py"))]


# ---------------------------------------------------------------- command line

def guard(jid):
    """The drawn protocols are run once, by the run of LEARN.md 7
    (KEYER_LEARN_RUN=1, set by .github/workflows/learn.yaml), and not by
    hand before it."""
    if lp.DRAW_R and jid in lp.draw(lp.DRAW_R) and os.environ.get("KEYER_LEARN_RUN") != "1":
        raise SystemExit("%s is one of the 20 drawn protocols: only the run of LEARN.md 7 touches it "
                         "(KEYER_LEARN_RUN=1)" % jid)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("accept")
    a.add_argument("id", nargs="+")
    a = sub.add_parser("record")
    a.add_argument("id")
    a.add_argument("-R", required=True)
    a.add_argument("-o", required=True)
    a.add_argument("--case", type=int, default=0)
    a.add_argument("--shuffle", action="store_true")
    a.add_argument("--io", help="directory for the runs' io files (the RTL replay)")
    a.add_argument("--quick", action="store_true", help="development only: from one tile's pads, no capture engine")
    a = sub.add_parser("shuffle")
    a.add_argument("recordings")
    a.add_argument("-o", required=True)
    a = sub.add_parser("check")
    a.add_argument("id")
    a.add_argument("prog")
    a.add_argument("-R", required=True)
    a.add_argument("--wrong", action="store_true")
    a.add_argument("-o")
    a.add_argument("--io")
    a.add_argument("--quick", action="store_true", help="development only: one tile of the model, no host, about ten times faster")
    a.add_argument("--prefix", default="trial")
    a = sub.add_parser("verdict")
    a.add_argument("id")
    a.add_argument("-R", required=True)
    a.add_argument("--learned", required=True, help="directory with out/ and out_shuffled/")
    a.add_argument("--recordings")
    a.add_argument("--case", type=int, default=0)
    a.add_argument("--io")
    a.add_argument("--accept-file", help="the output of `accept` for this id in this job")
    a.add_argument("--learner-file", help="the learner file the learn job was given (its SHA-256 goes in the result)")
    a.add_argument("-o", required=True)
    a = sub.add_parser("report")
    a.add_argument("files", nargs="*", help="result-*.json and rtl-*.json")
    a.add_argument("--ids", help="JSON list of the ids of the run, in order: one without a verdict is a fail")
    a = sub.add_parser("ids")
    a.add_argument("what", choices=("run", "dev", "all"))
    a = sub.add_parser("listen")
    a.add_argument("id")
    a = sub.add_parser("learn")
    a.add_argument("recordings")
    a.add_argument("outdir")
    a = sub.add_parser("twin")
    a.add_argument("id")
    a.add_argument("prog")
    a.add_argument("-R", default=DEV_R)
    a.add_argument("--tol", type=int, default=0)
    a.add_argument("--quick", action="store_true", help="development only: one tile of the model")
    args = ap.parse_args(argv)
    if args.cmd == "accept":
        bad = [j for j in args.id if not accept(case(j))]
        print("accepted" if not bad else "NOT accepted: %s" % ", ".join(bad))
        return 1 if bad else 0
    if args.cmd == "learn":
        r = learn(args.recordings, args.outdir)
        print("%s in %.0f s%s" % (r["status"], r["seconds"], (": " + r["reason"]) if r["reason"] else ""))
        return 0 if r["status"] == "learned" else 1
    if args.cmd == "report":
        print(report([f for f in args.files if os.path.basename(f).startswith("result-")],
                     [f for f in args.files if os.path.basename(f).startswith("rtl-")],
                     json.loads(args.ids) if args.ids else None))
        return 0
    if args.cmd == "ids":
        print(json.dumps(ids(args.what)))
        return 0
    if args.cmd == "shuffle":
        with open(args.recordings) as fh:
            g = shuffled(json.load(fh))
        with open(args.o, "w") as fh:
            json.dump(g, fh, separators=(",", ":"))
        return 0
    if args.cmd != "accept":       # accepting a case file runs the speaker's own firmware against its judge: no learner, no recording kept
        guard(args.id)
    c = case(args.id)
    if args.cmd == "record":
        ios = [] if args.io else None
        if args.quick and (args.R != DEV_R or args.io or os.environ.get("KEYER_LEARN_RUN")):
            raise SystemExit("--quick is for development (-R dev) only")
        f = recordings_file(c, args.R, args.case, args.shuffle, log=print, io_list=ios, quick=args.quick)
        with open(args.o, "w") as fh:
            json.dump(f, fh, separators=(",", ":"))
        if args.io:
            write_io(ios, args.io, "rec")
        print("%s: %d recordings" % (args.o, len(f["recordings"])))
        return 0
    if args.cmd == "verdict":
        try:
            r = verdict(c, args.R, args.learned, args.recordings, args.io, args.case, args.accept_file, args.learner_file)
        except Exception:                  # whatever happens, the protocol keeps its row: a fail with the reason
            r = dict(id=c.ID, case=args.case, clock_hz=c.CLK_HZ, pads=list(c.TX), message_bytes=len(c.MESSAGE),
                     n_messages=c.N, learner_sha256=None, accepted=None, passed=False, trials=[], words=0, twin=[],
                     wrong=None, changed=None, description=None,
                     learner=dict(status="rig error", reason=traceback.format_exc()[-900:]),
                     shuffled=dict(status="-", reason="", trials=[], held=True))
        with open(args.o, "w") as fh:
            json.dump(r, fh, indent=1)
        print("%s: %s (learner %s; trials %s; shuffled control %s; wrong-program control %s; changed-message control %s)" % (
            c.ID, "PASS" if r["passed"] else "FAIL", r["learner"]["status"],
            [p for p, _ in r["trials"]], "held" if r["shuffled"]["held"] else "FAILED",
            "-" if r["wrong"] is None else {None: "not testable", True: "held", False: "FAILED"}[r["wrong"]["held"]],
            "-" if r["changed"] is None else ("held" if r["changed"]["held"] else "FAILED")))
        return 0
    if getattr(args, "quick", False) and args.cmd in ("check", "twin"):
        if args.R != DEV_R or getattr(args, "io", None) or os.environ.get("KEYER_LEARN_RUN"):
            raise SystemExit("--quick is for development (-R dev) only")
        global QUICK
        QUICK = True
    if args.cmd == "check":
        ios = [] if args.io else None
        with open(args.prog) as fh:
            r = check(c, fh.read(), args.R, args.wrong, io_list=ios)
        if args.io:
            write_io(ios, args.io, args.prefix)
        for n, (p, text) in enumerate(r["trials"], 1):
            print("trial %d: %s %s" % (n, "pass" if p else "fail", text))
        print("%s: %s (%d words)%s" % (c.ID, "PASS" if r["passed"] else "FAIL", r["words"],
                                       " " + r["error"] if r.get("error") else ""))
        if args.o:
            with open(args.o, "w") as fh:
                json.dump(r, fh)
        return 0 if r["passed"] else 1
    if args.cmd == "twin":
        with open(args.prog) as fh:
            words = assemble_text(fh.read(), c.CLK_HZ)
        ok = True
        for t in range(1, N_TRIALS + 1):
            msgs = trial_messages(c, args.R, t)
            same, text = twin(c, words, msgs, args.tol)
            print("trial %d %s: %s" % (t, " ".join(bytes(m).hex() for m in msgs), text))
            ok &= same
        return 0 if ok else 1
    if args.cmd == "listen":
        msgs = [random_message(c, random.Random(1))]
        r, rec = record(c, msgs)
        for ch, e in zip(route(c.TX)["chan"], r["edges"]):
            truth = [list(x) for x in rec.edges(ch["pad"])]
            got = [x for x in e if x[0] > 0]
            print("pad %d: %d changes recorded, %d on the pad after the start, %s" % (
                ch["pad"], len(got), len(truth) - 1, "equal" if got == truth[1:] else "DIFFERENT"))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
