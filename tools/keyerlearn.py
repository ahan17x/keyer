#!/usr/bin/env python3
"""keyerlearn.py: learn a wire format from labelled recordings of it and
write a Keyer program that speaks it (docs/LEARN.md).

  python3 keyerlearn.py RECORDINGS.json OUTDIR

Input: recordings of an unknown device's pins made by the chip's capture
engine, each labelled with the message bytes that were sent. Output, in
OUTDIR: result.json (learned or declined, with the reason), description.md
(what was learned, in words) and, when learned, program.s: Keyer assembly
that sends any message in the learned format.

The learner knows the chip (its assembler, its instruction table and the
simulator of one tile) and general line coding: levels or transitions that
carry bits, symbols whose length carries bits, bit order, framing, parity,
XOR and arithmetic checksums, CRCs. It knows no protocol by name and reads
nothing but its two arguments.

How it works, in order:
  1. the recordings of single messages are laid side by side; either every
     pin change sits at the same instant in all of them (levels carry the
     data), or all show the same sequence of changes and the times between
     them differ (lengths carry the data);
  2. every level, transition or length that varies is explained as an
     affine function over GF(2) of the message bits (one bit, a parity, a
     CRC bit), or as a bit of an arithmetic sum;
  3. bits are grouped into units sent in order (a byte LSB or MSB first, a
     check field);
  4. the wave is written out as a list of pin writes at exact cycles with
     the register work between them, repeating stretches are folded into
     loops, and the result is emitted as slot-exact assembly;
  5. the program is run on the chip's simulator with every training message
     and compared with the recordings edge for edge.

SPDX-License-Identifier: Apache-2.0
"""
import heapq
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import keyerasm     # noqa: E402  the chip's assembler
import keyersim     # noqa: E402  the chip's single-tile simulator

RIG_OFF = 2          # an instruction run in the slot at cycle c shows on the pad at recorded cycle c + 2
MAX_WORDS = 256
M16 = 0xFFFF
TRIGGER_LEAD = 4096  # cycles a program waits before its first change when the recordings do not say


class Decline(Exception):
    """The learner found no format it can send faithfully; the text says why."""


BUDGET = 600.0       # seconds one case may take; past it the learner declines
_T0 = [time.time()]


def tick():
    if time.time() - _T0[0] > BUDGET:
        raise Decline("out of time: the recordings are too long or too irregular for the search (%d s)" % BUDGET)


class Late(Exception):
    """A generated program cannot do its work in the time the wave leaves."""


# ---------------------------------------------------------------- recordings

class Rec(object):
    __slots__ = ("msgs", "end", "complete", "init", "edges")


def load(path):
    with open(path) as f:
        d = json.load(f)
    case = dict(clk=int(d["clock_hz"]), pads=[int(c["pad"]) for c in d["channels"]],
                nbytes=int(d["message_bytes"]), recs=[], origin=d.get("origin"))
    # a capture triggered by the line: cycle 0 is the first change, the time before it is unknown
    lead = TRIGGER_LEAD if case["origin"] == "trigger" else 0
    for r in d["recordings"]:
        x = Rec()
        x.msgs = [[int(b) & 0xFF for b in m] for m in r["messages"]]
        x.end = int(r["end"]) + lead
        x.complete = bool(r.get("complete", True))
        x.init, x.edges = [], []
        for ch in r["edges"]:
            ch = [(int(t), int(v) & 1) for t, v in ch]
            if not ch:
                raise Decline("a recording has a channel with no starting level")
            lvl = ch[0][1]
            e = []
            for t, v in ch[1:]:
                if t < 0:
                    lvl = v
                elif v != (e[-1][1] if e else lvl):
                    e.append((t + lead, v))
            x.init.append(lvl)
            x.edges.append(e)
        case["recs"].append(x)
    if not case["recs"]:
        raise Decline("no recordings: no run fits the capture memory")
    return case


def merged(rec):
    """All changes of a recording in time order: [(t, channel, level)]."""
    out = []
    for ch, e in enumerate(rec.edges):
        out += [(t, ch, v) for t, v in e]
    out.sort()
    return out


# ---------------------------------------------------------------- the chip: assemble and run

def assemble(src, clk):
    try:
        words, _, _ = keyerasm.assemble(src, symbols={"CLK_HZ": int(clk)})
    except Exception as e:
        raise Late("the program does not assemble (%s)" % str(e).split("\n")[0])
    if not words:
        raise Decline("the generated program is empty")
    top = max(words)
    return [words.get(a, 0) for a in range(top + 1)]


def _advance(m, n):
    """Move the machine n cycles ahead through a stretch in which no thread
    does anything but wait: only the cycle count and the timers change."""
    m.cycle += n
    for x in m.threads:
        per = x.period
        if per:
            if n <= x.prescale:
                x.prescale -= n
            else:
                n2 = n - (x.prescale + 1)
                x.now = (x.now + 1 + n2 // per) & M16
                x.prescale = per - 1 - (n2 % per)
    pad = m.pad()
    m._pad2 = m._pad1 = pad
    lvl = (pad & 0xFFFF) | ((m.uo_out & 0xFC) << 16)
    m._lvl2 = m._lvl1 = lvl


def simulate(words, inbox, end, fast=True):
    """Run a program as the check does: thread 0 from PC 0 with the bytes in
    its inbox. Returns the machine's pin events. Waits (WAITD, DELAY, a DJNZ
    onto itself) are stepped over arithmetically; the result is the same as
    stepping every cycle (tools/test_keyerlearn.py compares the two)."""
    m = keyersim.Machine()
    m.load(words)
    m.ext_uio = 0xFF
    for b in inbox:
        m.host_inbox_push(0, b)
    m.host_run(0, True)
    t0, t1 = m.threads
    dec = keyersim.decode
    imem = m.imem
    while m.cycle < end:
        m.step()
        m.step()
        if not fast or t1.running:
            continue
        if not t0.running:
            break
        ins, ops = dec(imem[t0.pc & 0x1FF])
        if ins is None:
            continue
        name = ins.name
        c = m.cycle
        if name == "DELAY":
            left = t0.delay_left
            if left > 2:
                s = left - 1
                t0.delay_left -= s
                _advance(m, 2 * s)
        elif name == "WAITD":
            need = ((t0.deadline + ops["k"]) - t0.now) & M16
            if 0 < need < 0x8000:
                if not t0.period:
                    break
                e = c + t0.prescale + (need - 1) * t0.period
                n = ((e - 1 - c) // 2) * 2
                if n >= 4:
                    _advance(m, n)
        elif name == "DJNZ":
            if ops["off"] == -1:
                v = t0.regs[ops["rd"]] or 0x10000
                if v > 3:
                    s = v - 2
                    t0.regs[ops["rd"]] = (v - s) & M16
                    _advance(m, 2 * s)
        elif name == "POP":
            if not t0.inbox:
                break
        elif name == "BFE":
            if ops["off"] == -1 and not t0.inbox:
                break
    return m.pin_events


def pad_edges(events, pads, end):
    """Per pad, the changes [(recorded cycle, level)] of a simulated run."""
    out = []
    for p in pads:
        lvl = 1 if p < 8 else 0
        e = []
        for when, uio_out, uio_oe, uo_out in events:
            if p < 8:
                v = ((uio_out >> p) & 1) if (uio_oe >> p) & 1 else 1
            else:
                v = (uo_out >> (p - 16)) & 1
            if v != lvl:
                if when + 1 > end:
                    break
                e.append((when + 1, v))
                lvl = v
        out.append(e)
    return out


def compare(rec, sim, slack=0, wobble=0, quiet=0, anchor=False):
    """A recording against a simulated run: (same, worst deviation in cycles,
    text of the first difference). The recording is known up to its last
    capture entry (rec.end). With wobble, a message may begin that much
    earlier or later than the program's: the comparison is taken up again
    after every quiet stretch of at least `quiet` cycles. With anchor, the
    first change is where the comparison starts, whenever it comes."""
    worst = 0
    pairs = []
    slack += wobble * len(rec.msgs)
    lim = rec.end
    for ch, (a, b) in enumerate(zip(rec.edges, sim)):
        a = [x for x in a if x[0] <= lim]
        b = [x for x in b if x[0] <= lim + slack + 2]
        for i, (x, y) in enumerate(zip(a, b)):
            if x[1] != y[1]:
                return False, worst, "channel %d change %d: recorded to %d at %d, the program to %d at %d" % (
                    ch, i, x[1], x[0], y[1], y[0])
            pairs.append((x[0], y[0]))
        if len(b) < len(a):
            return False, worst, "channel %d: %d changes recorded, the program makes %d (next recorded at %d)" % (
                ch, len(a), len(b), a[len(b)][0])
        if len(b) > len(a) and b[len(a)][0] <= lim - slack - 8:
            return False, worst, "channel %d: %d changes recorded, the program makes more (the next at %d)" % (
                ch, len(a), b[len(a)][0])
    pairs.sort()
    off = 0
    prev = None
    for x, y in pairs:
        if prev is None and anchor:
            off = y - x
        elif wobble and (prev is None or x - prev >= quiet) and abs(y - x - off) <= 2 * wobble:
            off = y - x
        worst = max(worst, abs(y - x - off))
        prev = x
    return True, worst, ""


# ---------------------------------------------------------------- GF(2): affine functions of the message bits

def popcount(x):
    return bin(x).count("1")


class Affine(object):
    """Solves v = c xor (a . m) over the recordings: v is one bit per
    recording (bit r of an int), the unknowns are a constant c and one
    coefficient per message bit. An expression is an int: bit 0 the
    constant, bit 1 + k the coefficient of message bit k (k = 8 * byte +
    bit)."""

    def __init__(self, msgs):
        self.R = len(msgs)
        self.nbits = 8 * len(msgs[0])
        cols = [(1 << self.R) - 1]
        for k in range(self.nbits):
            v = 0
            for r, m in enumerate(msgs):
                v |= ((m[k >> 3] >> (k & 7)) & 1) << r
            cols.append(v)
        self.cols = cols
        self.basis = {}
        self.free = []                 # message bits whose effect cannot be told apart from earlier ones
        for idx, v in enumerate(cols):
            combo = 1 << idx
            while v:
                pb = v.bit_length() - 1
                if pb in self.basis:
                    bv, bc = self.basis[pb]
                    v ^= bv
                    combo ^= bc
                else:
                    self.basis[pb] = (v, combo)
                    break
            else:
                if idx:
                    self.free.append(idx - 1)
        self.checks = self.R - len(self.basis)   # independent recordings left over to test a fit

    def solve(self, v):
        combo = 0
        while v:
            pb = v.bit_length() - 1
            if pb not in self.basis:
                return None
            bv, bc = self.basis[pb]
            v ^= bv
            combo ^= bc
        return combo


def weight(e):
    return popcount(e >> 1)


def expr_value(e, mbits):
    return (e & 1) ^ (popcount((e >> 1) & mbits) & 1)


def msg_bits(msg):
    v = 0
    for i, b in enumerate(msg):
        v |= b << (8 * i)
    return v


# ---------------------------------------------------------------- the model: events with sources

class Site(object):
    """One place where the wave depends on the message: a level written
    (role L), a transition made or not (T) or a length chosen (D)."""
    __slots__ = ("ev", "role", "expr", "vec", "k", "inv", "unit", "gi", "last", "fbit", "win")

    def __init__(self, role, expr, vec):
        self.role, self.expr, self.vec = role, expr, vec
        self.ev = None
        self.k = None
        self.inv = 0
        self.unit = None
        self.gi = 0
        self.last = False
        self.fbit = None
        self.win = None            # a change that depends on this bit and the one before (fit_windows)


class Model(object):
    pass


def build_grid(case, singles, aff, jitter=0):
    """Levels carry the data: every pin change is at the same cycle in every
    recording that has it. Per channel the wave is cut at every cycle where
    any recording changes, and each piece's level (or the transition into
    it) is fitted as an affine function of the message bits."""
    R = len(singles)
    full = (1 << R) - 1
    events = []
    domains = []
    tol = 0
    for ch in range(len(case["pads"])):
        bounds, where, spread = cluster_bounds(singles, ch, jitter)
        tol = max(tol, spread)
        idx = [0] * R
        lvl = [r.init[ch] for r in singles]
        initv = sum(v << k for k, v in enumerate(lvl))
        if initv not in (0, full):
            raise Decline("channel %d starts at different levels in different recordings" % ch)
        vecs = []
        for ci, b in enumerate(bounds):
            v = 0
            for k, r in enumerate(singles):
                e = r.edges[ch]
                i = idx[k]
                if i < len(e) and where[e[i][0]] == ci:
                    lvl[k] = e[i][1]
                    idx[k] = i + 1
                v |= lvl[k] << k
            vecs.append(v)
        L = [aff.solve(v) for v in vecs]
        T = [aff.solve(v ^ (vecs[i - 1] if i else initv)) for i, v in enumerate(vecs)]
        dense_l = sum(1 for e in L if e is None or weight(e) >= 2)
        dense_t = sum(1 for e in T if e is None or weight(e) >= 2)
        dom = "T" if dense_t < dense_l else "L"
        domains.append(dom)
        last = initv & 1
        for i, b in enumerate(bounds):
            e = L[i]
            if dom == "L" or (e is not None and weight(e) == 0):
                if e is not None and e == last:
                    last = e
                    continue
                if e is not None and weight(e) == 0:
                    events.append(dict(t=b, ch=ch, w="c", v=e & 1, site=None, dsite=None, extra=0))
                else:
                    s = Site("L", e, vecs[i])
                    events.append(dict(t=b, ch=ch, w="L", v=None, site=s, dsite=None, extra=0))
            else:
                te = T[i]
                tv = vecs[i] ^ (vecs[i - 1] if i else initv)
                if te == 1:
                    events.append(dict(t=b, ch=ch, w="Tc", v=None, site=None, dsite=None, extra=0))
                elif te == 0:
                    pass
                else:
                    s = Site("T", te, tv)
                    events.append(dict(t=b, ch=ch, w="T", v=None, site=s, dsite=None, extra=0))
            last = e
    events.sort(key=lambda e: (e["t"], e["ch"]))
    m = Model()
    m.kind = "G"
    m.events = events
    m.domains = domains
    m.init = list(singles[0].init)
    m.tol = tol
    return m


JITTER = 2
GRID_JITTER = 4         # changes this close in different recordings may be one change that wobbles
MAX_WOBBLE = 256        # cycles by which the start of a message may differ between recordings of one wave
MAX_SKEW = 16           # cycles a pin may be written late because others change in the same cycle
MAX_START_LATE = 32     # cycles a program may start behind the recordings (it says so)


def build_dur(case, singles, aff, JITTER=2):
    """Lengths carry the data: every recording shows the same sequence of
    pin changes and the times between them differ. Each change's time is
    taken on the timeline of a message whose lengths are all the short
    ones; a change that comes at one of two times there is a length chosen
    by the message, fitted as an affine function of its bits."""
    seqs = [merged(r) for r in singles]
    msgs = [r.msgs[0] for r in singles]
    n = len(seqs[0])
    R = len(seqs)
    behind = [0] * R
    events = []
    tol = 0
    for i in range(n):
        ch, v = seqs[0][i][1], seqs[0][i][2]
        tau = [s[i][0] - behind[r] for r, s in enumerate(seqs)]
        lo, hi = min(tau), max(tau)
        if hi - lo <= JITTER:
            t = _mode(tau)
            tol = max(tol, hi - t, t - lo)
            events.append(dict(t=t, ch=ch, w="c", v=v, site=None, dsite=None, extra=0))
            continue
        mid = (lo + hi) / 2.0
        short = [d for d in tau if d < mid]
        long_ = [d for d in tau if d >= mid]
        if max(short) - min(short) > JITTER or max(long_) - min(long_) > JITTER:
            got = additive_lengths(tau, msgs)
            if got is None:
                raise Decline("change %d comes at more than two different times after the one before it (%s ... cycles) "
                              "and they are not one fixed amount per message bit: symbols with several lengths that "
                              "are looked up, not added up, are not modelled" % (
                                  i, sorted(set(s[i][0] - (s[i - 1][0] if i else 0) for s in seqs))[:6]))
            t, parts = got
            sites = []
            for k, c in parts:
                vec = 0
                for r, m in enumerate(msgs):
                    if ((m[k >> 3] >> (k & 7)) & 1) ^ (1 if c < 0 else 0):
                        vec |= 1 << r
                        behind[r] += abs(c)
                sites.append((Site("D", (1 << (1 + k)) | (1 if c < 0 else 0), vec), abs(c)))
            events.append(dict(t=t, ch=ch, w="c", v=v, site=None, dsite=sites[0][0], extra=sites[0][1], more=sites[1:]))
            tol = max(tol, JITTER)
            continue
        t = _mode(short)
        extra = _mode(long_) - t

        def distinct(x):
            return len(set(behind[r] + (x if tau[r] >= mid else 0) for r in range(R)))

        # two lengths that make up for each other (a long low then a short high) may differ by a
        # slot of the device's own wobble: take the value that brings the recordings level again
        extra = min((extra, extra - 2, extra + 2), key=lambda x: (distinct(x), abs(x - extra)))
        tol = max(tol, max(short) - t, t - min(short), max(long_) - t - extra, t + extra - min(long_))
        vec = 0
        for r, d in enumerate(tau):
            if d >= mid:
                vec |= 1 << r
                behind[r] += extra
        s = Site("D", aff.solve(vec), vec)
        events.append(dict(t=t, ch=ch, w="c", v=v, site=None, dsite=s, extra=extra))
    m = Model()
    m.kind = "D"
    m.events = events
    m.domains = ["L"] * len(case["pads"])
    m.init = list(singles[0].init)
    m.tol = tol
    return m


# ---------------------------------------------------------------- units: bits sent in order

class Unit(object):
    """A run of sites that take consecutive bits of one value: a message
    byte (or part of it), or a computed field."""

    def __init__(self):
        self.src = None            # ("m", byte) or ("f", field)
        self.bits = []             # the bit index of each group, in sending order
        self.groups = []           # each a list of sites
        self.reg = "r0"
        self.started = False
        self.first = 0             # index of the event of the first site
        self.lastev = 0


def find_units(model, nbytes, R, aff=None):
    """Group the sites: consecutive sites that depend on the same thing are
    one bit; bits of one message byte in rising or falling order are a
    unit; runs of bits that depend on several message bits are left for
    find_fields."""
    full = (1 << R) - 1
    fit_blocks(model, R, aff)
    fit_windows(model, R)
    sites = []
    for i, e in enumerate(model.events):
        for s in [e["dsite"]] + [x for x, _ in e.get("more", ())] + [e.get("csite"), e["site"]] + list(e.get("rsites", ())):
            if s is not None:
                s.ev = i
                s.fbit = None
                sites.append(s)
    groups = []
    for s in sites:
        if s.expr is not None and weight(s.expr) == 1:
            s.k = (s.expr >> 1).bit_length() - 1
            s.inv = s.expr & 1
            key = ("m", s.k)
        elif s.expr is not None:
            key = ("x", s.expr >> 1)
        else:
            key = ("n", min(s.vec, s.vec ^ full))
        if groups and groups[-1]["key"] == key:
            g = groups[-1]
            g["sites"].append(s)
            if key[0] != "m":
                s.inv = 0 if s.vec == g["vec"] else 1
        else:
            if key[0] != "m":
                s.inv = 0
            groups.append(dict(key=key, sites=[s], vec=s.vec, mask=(s.expr >> 1) if key[0] == "x" else None))
    groups = split_twins(groups, aff, full)
    # two bits of a check field that happen to be equal (or opposite) in every recording were
    # taken as one above: within a stretch of computed bits a group is as long as its neighbours
    out = []
    k = 0
    while k < len(groups):
        j = k
        while j < len(groups) and groups[j]["key"][0] != "m":
            j += 1
        if j == k:
            out.append(groups[k])
            k += 1
            continue
        sizes = [len(g["sites"]) for g in groups[k:j]]
        size = min(sizes)
        for g in groups[k:j]:
            m = len(g["sites"])
            if m > size and m % size == 0 and sizes.count(size) * 2 >= len(sizes):
                for a in range(0, m, size):
                    part = g["sites"][a:a + size]
                    for x in part:
                        x.inv = 0 if x.vec == part[0].vec else 1
                    out.append(dict(key=g["key"], sites=part, vec=part[0].vec, mask=g["mask"]))
            else:
                out.append(g)
        k = j
    groups = out
    units, runs = [], []
    open_units = {}
    prev_other = False
    for g in groups:
        if g["key"][0] != "m":
            if prev_other:
                runs[-1].append(g)
            else:
                runs.append([g])
            prev_other = True
            continue
        prev_other = False
        k = g["key"][1]
        byte, bit = k >> 3, k & 7
        u = open_units.get(byte)
        ok = False
        if u is not None:
            step = bit - u.bits[-1]
            if abs(step) == 1 and (len(u.bits) == 1 or step == u.bits[-1] - u.bits[-2]):
                ok = True
        if not ok:
            u = Unit()
            u.src = ("m", byte)
            units.append(u)
            open_units[byte] = u
        u.bits.append(bit)
        u.groups.append(g["sites"])
    for u in units:
        _number(u)
    return sites, units, runs


def split_twins(groups, aff, full):
    """Two bits of a byte that were equal (or opposite) in every recording
    cannot be told apart by the fit, which then reads both places as the
    same bit. Where a byte's bits go out in order and the bit at one end
    takes twice the room of the others, the outer half is taken as the
    next bit in that order, if the recordings allow it."""
    if aff is None:
        return groups
    out = list(groups)
    for rev in (False, True):
        seq = out[::-1] if rev else out
        res = []
        i = 0
        while i < len(seq):
            g = seq[i]
            done = False
            if i + 2 < len(seq) and all(x["key"][0] == "m" for x in seq[i:i + 3]):
                k1, k2, k3 = (x["key"][1] for x in seq[i:i + 3])
                step = k2 - k1
                n = len(seq[i + 1]["sites"])
                j = k1 - step
                if (abs(step) == 1 and k3 - k2 == step and k1 >> 3 == k2 >> 3 == k3 >> 3 == j >> 3 and j >= 0
                        and len(seq[i + 2]["sites"]) == n and len(g["sites"]) == 2 * n and j in aff.free):
                    d = aff.cols[1 + j] ^ aff.cols[1 + k1]
                    if d in (0, full):
                        part = g["sites"][n:] if rev else g["sites"][:n]
                        rest = g["sites"][:n] if rev else g["sites"][n:]
                        for x in part:
                            x.k = j
                            x.inv ^= 1 if d else 0
                            x.expr = (1 << (1 + j)) | x.inv
                        a = dict(key=("m", j), sites=part, vec=part[0].vec, mask=None)
                        b = dict(key=g["key"], sites=rest, vec=rest[0].vec, mask=None)
                        res += [a, b]
                        done = True
            if not done:
                res.append(g)
            i += 1
        out = res[::-1] if rev else res
    return out


def _number(u):
    for gi, g in enumerate(u.groups):
        for s in g:
            s.unit = u
            s.gi = gi
            s.last = False
        g[-1].last = True
    u.first = u.groups[0][0].ev
    u.lastev = u.groups[-1][-1].ev
    u.base_inv = u.groups[0][0].inv if u.groups[0][0].role != "D" else 0


# ---------------------------------------------------------------- code: exact waits

def pad_code(n):
    """Instructions that occupy exactly n slots and change nothing but the
    scratch registers r6 and r7 (flags stay). {..} are label places."""
    if n < 0:
        raise Late("negative wait")
    if n == 0:
        return []
    if n <= 256:
        return ["delay %d" % (n - 1)]
    if n <= 512:
        return ["delay 255", "delay %d" % (n - 257)]
    if n <= 65538:
        return ["ldw r6, %d" % ((n - 2) & M16), "{W}: djnz r6, {W}"]
    a = (n - 2) // 65536
    if a > 65535:
        raise Decline("a wait of %d slots is longer than the program can count" % n)
    rest = n - 2 - a * 65536
    return (["ldw r7, %d" % a, "{V}: ldw r6, 65533", "{U}: djnz r6, {U}", "djnz r7, {V}"] + pad_code(rest))


def count_words(text):
    n = 0
    for line in text.split("\n"):
        line = line.split(";")[0].strip()
        if ":" in line:
            line = line.split(":", 1)[1].strip()
        if not line:
            continue
        n += 2 if line.split()[0].lower() == "ldw" else 1
    return n


# ---------------------------------------------------------------- code: from events to a list of operations

class Regs(object):
    def __init__(self, pool):
        self.pool = list(pool)
        self.used = {}

    def get(self, what):
        if not self.pool:
            raise Late("out of registers (wanted one for %s)" % what)
        r = self.pool.pop(0)
        self.used[r] = what
        return r

    def put(self, r):
        if r in self.used:
            del self.used[r]
            self.pool.insert(0, r)


def bit_order_prep(reg, first_bit, step, width=8):
    """Instructions after which bit 0 of reg is `first_bit` of the value and
    shifting right brings the following ones."""
    out = []
    if step >= 0:
        sh = first_bit
    else:
        if width <= 8:
            out.append("rev8 %s" % reg)
            sh = 7 - first_bit
        else:
            out += ["rev8 %s" % reg, "swap %s" % reg, "rev8 %s" % reg]
            sh = 15 - first_bit
    if sh >= 8:
        out.append("swap %s" % reg)
        sh -= 8
    out += ["shr %s" % reg] * sh
    return out


def mappings(w):
    """Orders in which the bits of a w-bit value may be sent."""
    out = [list(range(w)), list(range(w - 1, -1, -1))]
    if w in (16, 24, 32):
        nb = w // 8
        out.append([8 * (nb - 1 - i) + j for i in range(nb) for j in range(8)])            # high byte first, bits low first
        out.append([8 * i + 7 - j for i in range(nb) for j in range(8)])                    # low byte first, bits high first
    return out


def check_value(rows, msgs, value, bits):
    """Per row, the constant inversion with which bit bits[r] of value(msg)
    is the row in every recording; None if some row is neither the bit nor
    its complement."""
    vals = [value(m) for m in msgs]
    full = (1 << len(msgs)) - 1
    inv = []
    for r, g in enumerate(rows):
        x = 0
        for k, v in enumerate(vals):
            x |= ((v >> bits[r]) & 1) << k
        if x == g["vec"]:
            inv.append(0)
        elif x == g["vec"] ^ full:
            inv.append(1)
        else:
            return None
    return inv


def h_xor_bytes(rows, msgs, aff, units, nbytes):
    w = len(rows)
    if w > 8 or w < 2 or any(g["mask"] is None for g in rows):
        return None
    free = [sum(1 << j for j in range(8) if 8 * i + j in aff.free) for i in range(nbytes)]
    for bits in mappings(w):
        S = []
        ok = True
        for i in range(nbytes):
            sub = [(g["mask"] >> (8 * i)) & 0xFF for g in rows]
            if not any(sub):
                continue
            if all(sub[r] & ~free[i] == (1 << bits[r]) & ~free[i] for r in range(w)):
                S.append(i)
            else:
                ok = False
                break
        if not ok or not S:
            continue
        mask = (1 << w) - 1

        def value(m, S=S, mask=mask):
            v = 0
            for i in S:
                v ^= m[i]
            return v & mask

        inv = check_value(rows, msgs, value, bits)
        if inv is None:
            continue
        return dict(kind="xor", width=w, bits=bits, inv=inv, value=value, S=S, needs=S,
                    text="the XOR of message bytes %s" % _span(S),
                    init=lambda A: [("ldi %s, 0" % A, 1)],
                    wants_byte=lambda b, S=S: b in S,
                    on_byte=lambda b, reg, A: [("xor %s, %s" % (A, reg), 1)],
                    wants_bit=lambda u: False,
                    finish=lambda ureg, A, fd: [("mov %s, %s" % (ureg, A), 1)])
    return None


def _span(S):
    S = sorted(S)
    if len(S) > 2 and S == list(range(S[0], S[-1] + 1)):
        return "%d to %d" % (S[0], S[-1])
    return ", ".join(str(i) for i in S)


def h_sum(rows, msgs, aff, units, nbytes):
    w = len(rows)
    if w not in (8, 16):
        return None
    M = 1 << w
    base = msgs[0]
    for bits in mappings(w):
        for comp in (0, 1):
            V = []
            for k in range(len(msgs)):
                v = 0
                for r, g in enumerate(rows):
                    v |= ((g["vec"] >> k) & 1) << bits[r]
                V.append(v ^ (M - 1 if comp else 0))
            cand = {}
            for k, m in enumerate(msgs):
                diff = [i for i in range(nbytes) if m[i] != base[i]]
                if len(diff) != 1:
                    continue
                i = diff[0]
                dm = m[i] - base[i]
                dv = (V[k] - V[0]) % M
                ok = {kc for kc in (0, 1, -1) if (kc * dm - dv) % M == 0}
                cand[i] = cand.get(i, {0, 1, -1}) & ok
            if any(not c for c in cand.values()):
                continue
            unknown = [i for i in range(nbytes) if i not in cand]
            if len(unknown) > 6:
                continue
            fixed = {}
            amb = list(unknown)
            for i, c in cand.items():
                if len(c) == 1:
                    fixed[i] = next(iter(c))
                else:
                    amb.append(i)
            if len(amb) > 7:
                continue
            found = None
            for combo in range(3 ** len(amb)):
                co = dict(fixed)
                x = combo
                for i in amb:
                    co[i] = (0, 1, -1)[x % 3]
                    x //= 3
                c0 = (V[0] - sum(co[i] * base[i] for i in co)) % M
                if all((c0 + sum(co[i] * m[i] for i in co)) % M == V[k] for k, m in enumerate(msgs)):
                    found = (co, c0)
                    break
            if found is None:
                continue
            co, c0 = found
            if sum(1 for i in co if co[i]) < 1:
                continue

            def value(m, co=co, c0=c0, M=M, comp=comp):
                v = (c0 + sum(co[i] * m[i] for i in co)) % M
                return v ^ (M - 1 if comp else 0)

            inv = check_value(rows, msgs, value, bits)
            if inv is None:
                continue
            plus = [i for i in sorted(co) if co[i] == 1]
            minus = [i for i in sorted(co) if co[i] == -1]
            text = "%d" % c0
            if plus:
                text += " plus message bytes %s" % _span(plus)
            if minus:
                text += " minus message bytes %s" % _span(minus)
            text = "the arithmetic sum (%s) modulo %d%s" % (text, M, ", complemented" if comp else "")
            return dict(kind="sum", width=w, bits=bits, inv=inv, value=value, text=text, needs=[i for i in co if co[i]],
                        init=lambda A, c0=c0: [("ldi %s, %d" % (A, c0) if c0 < 256 else "ldw %s, %d" % (A, c0), 1 if c0 < 256 else 2)],
                        wants_byte=lambda b, co=co: bool(co.get(b)),
                        on_byte=lambda b, reg, A, co=co: [(("add %s, %s" if co[b] == 1 else "sub %s, %s") % (A, reg), 1)],
                        wants_bit=lambda u: False,
                        finish=lambda ureg, A, fd, comp=comp: [("mov %s, %s" % (ureg, A), 1)] + ([("not %s" % ureg, 1)] if comp else []))
    return None


def crc_run(m, a, b, msb, poly, v):
    """A right-shifting CRC register over message bytes a..b."""
    for i in range(a, b + 1):
        byte = m[i]
        for j in range(8):
            d = (byte >> (7 - j if msb else j)) & 1
            fb = (v ^ d) & 1
            v >>= 1
            if fb:
                v ^= poly
    return v


def h_crc(rows, msgs, aff, units, nbytes):
    w = len(rows)
    if w < 3 or w > 32 or any(g["mask"] is None for g in rows):
        return None
    free = set(aff.free)
    first_ev = rows[0]["sites"][0].ev
    sent, seen = [], set()
    for u in sorted(units, key=lambda u: u.first):
        if u.src[0] != "m":
            continue
        for gi, bit in enumerate(u.bits):
            k = 8 * u.src[1] + bit
            if k not in seen and u.groups[gi][-1].ev < first_ev:
                seen.add(k)
                sent.append((k, u, gi))
    orders = [("sent", [k for k, _, _ in sent]),
              ("lsb", [8 * i + j for i in range(nbytes) for j in range(8)]),
              ("msb", [8 * i + 7 - j for i in range(nbytes) for j in range(8)])]
    mb0 = msg_bits(msgs[0])
    found = {}
    for bits in mappings(w):
        cols = [0] * (8 * nbytes)
        for r, g in enumerate(rows):
            mk = g["mask"]
            k = 0
            while mk:
                if mk & 1:
                    cols[k] |= 1 << bits[r]
                mk >>= 1
                k += 1
        v0 = 0
        for r, g in enumerate(rows):
            v0 |= (g["vec"] & 1) << bits[r]
        for name, K in orders:
            kind = "bit" if name == "sent" else "byte"
            if kind in found or (found and found[list(found)[0]]["bits"] != bits):
                continue
            got = _crc_chain(cols, K, free, w)
            if not got:
                continue
            poly, stream = got
            body = list(stream)
            t_end = 0
            while body and body[-1] is None:
                body.pop()
                t_end += 1
            if kind == "byte" and (None in body or K.index(body[0]) % 8 or len(body) % 8):
                continue
            c0 = v0 ^ crc_stream(stream, mb0, poly)

            def value(m, stream=stream, poly=poly, c0=c0):
                return crc_stream(stream, msg_bits(m), poly) ^ c0

            if check_value(rows, msgs, value, bits) != [0] * w:
                continue
            found[kind] = dict(bits=bits, poly=poly, stream=stream, body=body, t_end=t_end, c0=c0, name=name, value=value)
    if not found:
        return None
    f = found.get("bit") or found["byte"]
    poly, stream, body, t_end, c0, bits = f["poly"], f["stream"], f["body"], f["t_end"], f["c0"], f["bits"]
    init = c0
    for _ in stream:
        if (init >> (w - 1)) & 1:
            init = (((init ^ poly) << 1) | 1) & ((1 << w) - 1)
        else:
            init = (init << 1) & ((1 << w) - 1)
    whole = None
    for name in ("lsb", "msb"):
        K = orders[1 if name == "lsb" else 2][1]
        if None not in body and len(body) % 8 == 0 and body == K[K.index(body[0]):K.index(body[0]) + len(body)] and body[0] in (K[0::8]):
            whole = (name, body[0] >> 3, body[-1] >> 3)
            break
    if whole:
        over = "message bytes %d to %d, each taken %s first" % (whole[1], whole[2], "MSB" if whole[0] == "msb" else "LSB")
    else:
        nb = sum(1 for k in body if k is not None)
        over = "%d message bits in the order sent, from bit %d of byte %d to bit %d of byte %d" % (
            nb, body[0] & 7, body[0] >> 3, body[-1] & 7, body[-1] >> 3)
        if None in body:
            over += ", with %d fixed bit(s) between them" % body.count(None)
    if t_end:
        over += ", then %d more fixed bit(s)" % t_end
    text = ("a %d-bit CRC over %s: polynomial 0x%X (written the usual way, the x^%d term left out), start value 0x%X "
            "and no final XOR (the same thing: start value 0 and final XOR 0x%X)" % (
                w, over, _revbits(poly, w), w, _revbits(init, w), _revbits(c0, w)))
    zstep = ("\n".join(_crc_code(poly)), len(_crc_code(poly)) + (1 if poly > 255 else 0))

    def finish(ureg, A, fd, t_end=t_end, c0=c0):
        out = [(zstep[0].replace("{A}", A), zstep[1])] * t_end + [("mov %s, %s" % (ureg, A), 1)]
        if 0 < c0 < 256:
            out.append(("xori %s, %d" % (ureg, c0), 1))
        elif c0:
            out.append(("ldw r7, %d\nxor %s, r7" % (c0, ureg), 3))
        return out

    fd = dict(kind="crc", width=w, bits=bits, inv=[0] * w, value=f["value"], text=text, poly=poly,
              needs=sorted(set(k >> 3 for k in stream if k is not None)),
              init=lambda A: [("ldi %s, 0" % A, 1)], finish=finish, need_preg=False)
    modes = []
    if "bit" in found:
        after = {}
        prev = None
        for k in body:
            if k is None:
                after[prev] += 1
            else:
                after[k] = 0
                prev = k
        cover = dict(((id(u), gi), k) for k, u, gi in sent if k in after)

        def on_bit(u, A, fd, cover=cover, after=after):
            code = _crc_code(poly, u.reg, u.pol)
            out = [("\n".join(code).replace("{A}", A), len(code) + (1 if poly > 255 else 0))]
            return out + [(zstep[0].replace("{A}", A), zstep[1])] * after[cover[(id(u), u.gi)]]

        modes.append(dict(wants_byte=lambda b: False, on_byte=None, need_preg=False,
                          wants_bit=lambda u, cover=cover: (id(u), u.gi) in cover, on_bit=on_bit))
    if "byte" in found and found["byte"]["poly"] == poly:
        fb = found["byte"]
        a, b = fb["body"][0] >> 3, fb["body"][-1] >> 3
        msb = fb["name"] == "msb"

        def on_byte(bb, reg, A, msb=msb):
            lines = ["mov r6, %s" % reg, "ldih r6, 1"] + (["rev8 r6"] if msb else [])
            body_ = _crc_code(poly, "r6", False, "{P}") + ["shr r6", "cmpi r6, 1", "bne {B}"]
            body_[0] = "{B}: " + body_[0]
            return [("\n".join(lines + body_).replace("{A}", A), len(lines) + 8 * len(body_))]

        modes.append(dict(wants_byte=lambda bb, a=a, b=b: a <= bb <= b, on_byte=on_byte, need_preg=poly > 255,
                          wants_bit=lambda u: False, on_bit=None))
    fd.update(modes[0])
    if len(modes) > 1:
        fd["alt"] = modes[1]
    return fd


def h_parity(rows, msgs, aff, units, nbytes):
    if len(rows) != 1 or rows[0]["mask"] is None:
        return None
    M = rows[0]["mask"]
    first_ev = rows[0]["sites"][0].ev

    def value(m, M=M):
        return popcount(M & msg_bits(m)) & 1

    inv = check_value(rows, msgs, value, [0])
    if inv is None:
        return None
    cover, left = [], M
    for u in sorted(units, key=lambda u: u.first):
        if u.src[0] != "m" or u.lastev >= first_ev:
            continue
        bset = 0
        for bit in u.bits:
            bset |= 1 << (8 * u.src[1] + bit)
        if bset and not bset & ~left:
            cover.append(u)
            left &= ~bset
    bytes_ = sorted({k >> 3 for k in range(8 * nbytes) if (M >> k) & 1})
    whole = all((M >> (8 * i)) & 0xFF == 0xFF for i in bytes_)
    text = "the parity (XOR) of %s" % ("message bytes %s" % _span(bytes_) if whole else "%d message bits (mask 0x%X)" % (popcount(M), M))
    fd = dict(kind="parity", width=1, bits=[0], inv=inv, value=value, text=text, mask=M, needs=bytes_,
              init=lambda A: [("ldi %s, 0" % A, 1)])
    by_byte = dict(wants_byte=lambda b, M=M: bool((M >> (8 * b)) & 0xFF),
                   on_byte=lambda b, reg, A, M=M: [("xor %s, %s" % (A, reg), 1)] if (M >> (8 * b)) & 0xFF == 0xFF else
                   [("mov r7, %s\nandi r7, %d\nxor %s, r7" % (reg, (M >> (8 * b)) & 0xFF, A), 3)],
                   wants_bit=lambda u: False, on_bit=None,
                   finish=lambda ureg, A, fd: [(FOLD.replace("{U}", ureg).replace("{A}", A), 14)])
    if left == 0 and cover:
        ids = set(id(u) for u in cover)

        def on_bit(u, A, fd):
            fd["flips"] = fd.get("flips", 0) ^ u.pol
            return [("xor %s, %s" % (A, u.reg), 1)]

        fd.update(wants_byte=lambda b: False, on_byte=None, wants_bit=lambda u, ids=ids: id(u) in ids, on_bit=on_bit,
                  finish=lambda ureg, A, fd: [("mov %s, %s" % (ureg, A), 1)] + ([("xori %s, 1" % ureg, 1)] if fd.get("flips") else []),
                  alt=by_byte)
    else:
        fd.update(by_byte)
    return fd


def explain(rows, msgs, aff, units, nbytes, depth=0):
    tick()
    w = len(rows)
    if w > 64:
        return None
    fd = explain_one(rows, msgs, aff, units, nbytes)
    if fd is not None:
        return [(fd, rows)]
    if w >= 2 and depth < 2:
        # two fields one after the other
        for cut in ([w // 2] if w % 2 == 0 else []) + [w - 1, 1, 8, w - 8, 16, w - 16]:
            if 0 < cut < w:
                a = explain(rows[:cut], msgs, aff, units, nbytes, depth + 1) if cut > 1 else None
                if cut == 1:
                    one = explain_one(rows[:1], msgs, aff, units, nbytes)
                    a = [(one, rows[:1])] if one else None
                b = explain(rows[cut:], msgs, aff, units, nbytes, depth + 1) if a else None
                if a and b:
                    return a + b
    return None


def explain_one(rows, msgs, aff, units, nbytes):
    for h in (h_parity, h_xor_bytes, h_crc, h_sum_terms, h_sum, h_sum1c):
        fd = h(rows, msgs, aff, units, nbytes)
        if fd is not None:
            return fd
    return None


def _lfsr(v, poly):
    return (v >> 1) ^ (poly if v & 1 else 0)


def crc_stream(stream, mb, poly):
    """A right-shifting CRC register, started at 0, over a stream of
    message bits (None: a bit that is always 0)."""
    v = 0
    for k in stream:
        if k is not None and (mb >> k) & 1:
            v ^= 1
        v = (v >> 1) ^ (poly if v & 1 else 0)
    return v


def _crc_chain(cols, K, free, w):
    """cols[k]: how message bit k changes the field. If, taken in the order
    K, they are what a shift register with feedback does, returns (poly,
    stream): the feedback and the bits in the order the register takes
    them (None where it is stepped without a message bit)."""
    nz = [x for x, k in enumerate(K) if k not in free and cols[k]]
    if len(nz) < 7:
        return None
    votes = {}
    for x in nz:
        if x + 1 < len(K) and K[x + 1] not in free and cols[K[x + 1]] & 1:
            p = cols[K[x]] ^ (cols[K[x + 1]] >> 1)
            votes[p] = votes.get(p, 0) + 1
    if not votes:
        return None
    poly = max(votes, key=votes.get)
    if votes[poly] < 3 or not (poly >> (w - 1)) & 1:
        return None
    maxgap = min(64, (1 << w) // 4)
    e = nz[-1]
    v, t = poly, 0
    while v != cols[K[e]]:
        v = _lfsr(v, poly)
        t += 1
        if t > maxgap:
            return None
    rev = [None] * t + [K[e]]
    x = e - 1
    while x >= 0:
        k = K[x]
        if k in free:
            v = _lfsr(v, poly)
            rev.append(k)
            x -= 1
            continue
        if cols[k] == 0:
            break
        v = _lfsr(v, poly)
        d = 1
        while v != cols[k]:
            v = _lfsr(v, poly)
            d += 1
            if d > maxgap:
                return None
        rev += [None] * (d - 1) + [k]
        x -= 1
    if any(cols[K[y]] and K[y] not in free for y in range(0, x + 1)):
        return None
    while rev and (rev[-1] is None or rev[-1] in free) and len(rev) % 8:
        rev.pop()
    return poly, rev[::-1]


def _crc_code(poly, src=None, flip=False, preg=None):
    """One step of the register {A}, taking bit 0 of src (or a 0)."""
    out = []
    if src is not None:
        out += ["mov r7, %s" % src, "andi r7, 1"] + (["xori r7, 1"] if flip else []) + ["xor {A}, r7"]
    out += ["shr {A}", "sbc r7, r7"]
    if poly < 256:
        out.append("andi r7, %d" % poly)
    elif preg:
        out.append("and r7, %s" % preg)
    else:
        out += ["ldw r6, %d" % poly, "and r7, r6"]
    out.append("xor {A}, r7")
    return out


def _revbits(x, w):
    return int(("{:0%db}" % w).format(x)[::-1], 2)


FOLD = ("mov {U}, {A}\nmov r7, {U}\nshr r7\nshr r7\nshr r7\nshr r7\nxor {U}, r7\nmov r7, {U}\nshr r7\nshr r7\n"
        "xor {U}, r7\nmov r7, {U}\nshr r7\nxor {U}, r7")


def h_sum1c(rows, msgs, aff, units, nbytes):
    """An 8-bit sum with the carries added back in (end-around carry)."""
    if len(rows) != 8:
        return None

    def fold(s):
        s = (s & 255) + (s >> 8)
        return (s & 255) + (s >> 8)

    for bits in mappings(8):
        for comp in (0, 1):
            V = []
            for k in range(len(msgs)):
                v = 0
                for r, g in enumerate(rows):
                    v |= ((g["vec"] >> k) & 1) << bits[r]
                V.append(v ^ (255 if comp else 0))
            base = msgs[0]
            sure, maybe = [], []
            for i in range(nbytes):
                d = [(V[k] - V[0] - (m[i] - base[i])) % 255 == 0 for k, m in enumerate(msgs)
                     if [j for j in range(nbytes) if m[j] != base[j]] == [i]]
                if d and all(d):
                    sure.append(i)
                elif not d:
                    maybe.append(i)             # no recording differs from the first in this byte alone
            inv = None
            for S in ([sorted(sure + maybe)] if maybe else []) + [sure]:
                if not S:
                    continue
                c0 = (V[0] - sum(base[i] for i in S)) % 255

                def value(m, S=S, c0=c0, comp=comp):
                    return fold(c0 + sum(m[i] for i in S)) ^ (255 if comp else 0)

                inv = check_value(rows, msgs, value, bits)
                if inv == [0] * 8:
                    break
            if inv != [0] * 8:
                continue
            code = "mov {U}, {A}\n" + "mov r7, {U}\nswap r7\nandi r7, 255\nandi {U}, 255\nadd {U}, r7\n" * 2
            code = code.strip() + ("\nxori {U}, 255" if comp else "")
            return dict(kind="sum1c", width=8, bits=bits, inv=inv, value=value, needs=S,
                        text="the sum of %d and message bytes %s with every carry out of 8 bits added back in%s" % (
                            c0, _span(S), ", complemented" if comp else ""),
                        init=lambda A, c0=c0: [("ldi %s, %d" % (A, c0), 1)],
                        wants_byte=lambda b, S=S: b in S,
                        on_byte=lambda b, reg, A: [("add %s, %s" % (A, reg), 1)],
                        wants_bit=lambda u: False, on_bit=None,
                        finish=lambda ureg, A, fd, code=code: [(code.replace("{U}", ureg).replace("{A}", A), count_words(code))])
    return None


def learn_model(case, model, singles, aff, log):
    recs = case["recs"]
    multis = [r for r in recs if len(r.msgs) > 1]
    P = find_continuous(model, singles)
    if P:
        try:
            return learn_continuous(case, model, singles, aff, log, P)
        except Decline as e:
            if time.time() - _T0[0] > BUDGET:
                raise
            log("read as a device that never stops, given up: %s; read as messages with an end" % e)
    sites, units, runs = find_units(model, case["nbytes"], len(singles), aff)
    varying = [s for s in sites if s.expr is None or weight(s.expr)]
    lost = [s for s in varying if s.expr is None]
    if len(varying) >= 8 and 2 * len(lost) > len(varying):
        raise Decline("the message bytes given with the recordings do not explain how the recordings differ: %d of the %d "
                      "places where the wave varies follow no message bit, parity or CRC (wrong labels, or a code that "
                      "is looked up in a table)" % (len(lost), len(varying)))
    fields = find_fields(case, model, singles, aff, units, runs, log)
    tol = model.tol
    # every single recording must be what the model says
    for r in singles:
        pr, _, _ = predict(model, fields, r.msgs[0])
        E = merged(r)
        if [(c, v) for _, c, v in pr] != [(c, v) for _, c, v in E] or any(abs(a[0] - b[0]) > tol for a, b in zip(pr, E)):
            raise Decline("the model does not reproduce the recording of message %s" % bytes(r.msgs[0]).hex())
    # where a frame starts and how far apart frames are
    q, gap = None, None
    if multis:
        for attempt in (0, 1):
            qs, gaps = [], []
            try:
                for r in multis:
                    for qq, g in frames_in(model, fields, r, tol):
                        qs.append(qq)
                        gaps.append(g)
                break
            except Decline:
                if attempt or not as_toggles(model):
                    raise
                log("a second message does not start from the same level: fixed changes are taken as toggles")
        if qs:
            q = min(qs)
            gaps = [g + (model.events[q]["t"] - model.events[qq]["t"]) for qq, g in zip(qs, gaps)]
            gap = max(sorted(set(gaps)), key=gaps.count)
            if case.get("wobble"):
                gap = sorted(gaps)[len(gaps) // 2]
                gap -= gap % 2
            if max(gaps) - min(gaps) > tol:
                log("the gap between messages varies: %s" % sorted(set(gaps)))
    if q is None:
        q = split_guess(model, fields, singles[0].msgs[0])
    guessed_gap = False
    if gap is None and len(model.events) > q + 1:
        # no recording shows two messages: leave four times the longest quiet stretch inside a
        # message, so that a listener sees the message end before the next begins
        ts = [(e["t"], e["extra"] if e["dsite"] is not None else 0) for e in model.events[q:]]
        gap = 4 * max(ts[k + 1][0] + ts[k + 1][1] - ts[k][0] for k in range(len(ts) - 1))
        guessed_gap = True
    log("a message starts at change %d of %d; gap %s" % (q, len(model.events), gap))
    shape_tail_check(model, multis)
    header = ["; written by keyerlearn.py from recordings; clock %d Hz" % case["clk"]]
    errors = []
    # from a frame's first change to the next frame's, on the timeline where every length is the short one
    period = None if gap is None else model.events[-1]["t"] - model.events[q]["t"] + gap
    loose, snaps = self_check_tolerance(model)
    for opts in attempts(snaps):
        try:
            tick()
            for u in units:
                u.started = False
            opts["gap"] = gap
            opts["skew"] = 0
            init_nodes, frame_nodes = linearise(case, model, units, fields, q, opts)
            init_nodes = compress(init_nodes, snap=opts["snap"])
            frame_nodes = compress(frame_nodes, snap=opts["snap"])
            if DEBUG:
                print("---- attempt %s" % opts["name"])
                dump(init_nodes)
                print("  main:")
                dump(frame_nodes)
            text = None
            for shift in range(0, MAX_START_LATE + 2, 2):
                try:
                    text, notes = emit_fixing(case, init_nodes, frame_nodes, period, header, shift)
                    break
                except Late as e:
                    err = e
            if text is None:
                raise err
            if notes["depth"] > opts["depth"]:
                raise Late("loop counters collide with data registers")
            words = assemble(text, case["clk"])
            if len(words) > MAX_WORDS:
                raise Late("the program has %d words, the tile holds %d" % (len(words), MAX_WORDS))
            tick()
        except Late as e:
            if str(e) not in errors:
                errors.append(str(e))
            log("attempt %s: %s" % (opts["name"], e))
            continue
        notes["quiet"] = max(1, (gap or 0) - 2 * case.get("wobble", 0))
        limit = max(max(2, tol, opts.get("skew", 0)) + opts["snap"], loose)
        ok, worst, why = verify(case, words, notes, limit)
        log("attempt %s: %d words, %s" % (opts["name"], len(words), "reproduces the recordings (worst %d)" % worst if ok else why))
        if ok:
            notes["skew"] = opts.get("skew", 0)
            notes["limit"] = limit
            return dict(model=model, units=units, fields=fields, q=q, gap=gap, guessed_gap=guessed_gap, text=text, words=len(words),
                        worst=worst, notes=notes, sites=sites, aff=aff, singles=singles, multis=multis)
        if why not in errors:
            errors.append(why)
    raise Decline("no program reproduced the recordings: " + "; ".join(errors))


def linearise(case, model, units, fields, q, opts):
    """The wave as operations: one timed pin write per event, and between
    them the register work each needs, placed where the wave leaves room.
    Returns (init nodes, frame nodes)."""
    ev = model.events
    n = len(ev)
    pads = case["pads"]
    nch = len(pads)
    F = []
    regfloor = {}

    def chain(text, rs, ready, deadline, slots=None):
        for r in rs:
            ready = max(ready, regfloor.get(r, 0))
        for r in rs:
            regfloor[r] = ready
        w = count_words(text)
        F.append(dict(k="f", text=text, ready=ready, deadline=deadline, slots=w if slots is None else slots, words=w))
        return ready

    regs = Regs(opts["pool"])
    first_on = {}
    for i, e in enumerate(ev):
        first_on.setdefault(e["ch"], i)
    # pin modes are set once, before anything else: OD also releases the pin
    setup = [dict(k="f", text="od %d" % pads[ch], ready=0, deadline=0, slots=1, words=1)
             for ch in range(nch) if pads[ch] < 8 and (ch in first_on or not model.init[ch])]
    # a pad that idles at the level it does not have after reset is put there first (recordings
    # triggered by the line show the idle level, not how the device got there)
    for ch in range(nch):
        if model.init[ch] != (1 if pads[ch] < 8 else 0):
            setup.append(dict(k="f", text="%s %d" % ("set" if model.init[ch] else "clr", pads[ch]),
                              ready=0, deadline=0, slots=1, words=1))
    lvlreg = {}
    fix = {}
    chan_free = [0] * nch
    for ch in range(nch):
        if model.domains[ch] == "T":
            lvlreg[ch] = regs.get("the level of pad %d" % pads[ch])
            if model.init[ch]:
                fix[ch] = (1, 0)
    hreg = regs.get("the bit sent before") if any(e["site"] is not None and e["site"].win is not None for e in ev) else None
    sreg = regs.get("the last levels sent (bit stuffing)") if any(e["w"] == "U" for e in ev) else None
    hs = dict(owner={})
    order = sorted(units, key=lambda u: u.first)
    active = []
    for u in order:
        active = [a for a in active if a.lastev >= u.first]
        taken = {a.reg for a in active}
        if "r0" not in taken:
            u.reg = "r0"
        else:
            u.reg = regs.get("a second stream of bits")
        active.append(u)
        u.started = False
        u.pending = False
    by_byte = {}
    for u in order:
        if u.src[0] == "m":
            by_byte.setdefault(u.src[1], []).append(u)
    for fd in fields:
        fd["reg"] = None
        fd["preg"] = None
        fd["flips"] = 0
        fd["left"] = len(fd["units"])
        if opts.get("alt") and fd.get("alt"):
            fd.update(fd["alt"])
    hold = {}
    popped = [0]
    regfree = {}

    def fd_reg(fd, i):
        if fd["width"] > 16:
            raise Decline("check field %d is %s; a register of the chip holds 16 bits and the program generator "
                          "does not compute a wider field" % (fd["index"], fd["text"]))
        if fd["reg"] is None:
            fd["reg"] = regs.get("a check field")
            if fd.get("need_preg"):
                fd["preg"] = regs.get("the CRC polynomial")
                chain("ldw %s, %d" % (fd["preg"], fd["poly"]), (fd["preg"],), q, i, 2)
            for text, slots in fd["init"](fd["reg"]):
                chain(text, (fd["reg"],), q, i, slots)
        return fd["reg"]

    def byte_hooks(b, reg, i):
        for fd in fields:
            if fd["wants_byte"](b) and fd["left"] > 0:
                A = fd_reg(fd, i)
                for text, slots in fd["on_byte"](b, reg, A):
                    chain(text.replace("{P}", fd["preg"] or ""), (A, reg), q, i, slots)

    def flush_bit(u, i):
        if not u.pending:
            return
        u.pending = False
        for fd in fields:
            if fd["wants_bit"](u) and fd["left"] > 0:
                A = fd_reg(fd, i)
                for text, slots in fd["on_bit"](u, A, fd):
                    chain(text, (A, u.reg), u.ready, i, slots)

    packs = {}      # hold register -> the halves in use; with "pack" a register keeps two bytes

    dirty = set()

    def clean(R):
        if R in dirty:
            dirty.discard(R)
            return ["andi %s, 255" % R]
        return []

    def keep(b, i, why, src=None, ready=None):
        """Keep message byte b for later: from register src, or from the inbox."""
        ready = q if ready is None else ready
        hooks = []
        if src is None:
            for fd in fields:
                if fd["wants_byte"](b) and fd["left"] > 0:
                    hooks.append(fd)
        R = None
        if opts.get("pack"):
            R = next((r for r in sorted(packs) if packs[r] == {0}), None)
        if R is not None and src is None and hooks:
            texts = []
            for fd in hooks:
                A = fd_reg(fd, i)
                texts += [t.replace("{P}", fd["preg"] or "") for t, _ in fd["on_byte"](b, "r6", A)]
            if any("{" in t for t in texts):
                R = None
            else:
                text = "\n".join(["pop r6"] + texts + ["swap r6"] + clean(R) + ["or %s, r6" % R])
                chain(text, (R, "inbox") + tuple(fd["reg"] for fd in hooks), ready, i)
                packs[R].add(1)
                hold[b] = (R, 1)
                return
        if R is not None:
            text = "\n".join(["pop r6" if src is None else "mov r6, %s" % src, "swap r6"] + clean(R) + ["or %s, r6" % R])
            chain(text, (R, "inbox") if src is None else (R, src), ready, i)
            packs[R].add(1)
            hold[b] = (R, 1)
            return
        R = regs.get("message byte %d, %s" % (b, why))
        packs[R] = {0}
        hold[b] = (R, 0)
        if src is None:
            chain("pop %s" % R, (R, "inbox"), ready, i)
            byte_hooks(b, R, i)
        else:
            chain("mov %s, %s" % (R, src), (R, src), ready, i)

    def kept(b, dst, ready, i, last):
        """Bring a kept byte to register dst; give its place back after the last use."""
        R, half = hold[b]
        if half:
            text = "mov %s, %s\nswap %s\nandi %s, 255" % (dst, R, dst, dst)
        elif opts.get("pack"):
            text = "mov %s, %s\nandi %s, 255" % (dst, R, dst)
        else:
            text = "mov %s, %s" % (dst, R)
        ready = chain(text, (dst, R), ready, i)
        if last:
            unkeep(b, i)
        return ready

    def unkeep(b, i):
        R, half = hold.pop(b)
        packs[R].discard(half)
        if not packs[R]:
            del packs[R]
            dirty.discard(R)
            regs.put(R)
        elif half:
            dirty.add(R)

    def pop_through(byte, i, into=None):
        """Take the message's bytes from the inbox up to `byte`; that one
        goes to `into` when given. Bytes that are sent later are kept."""
        ready = None
        while popped[0] <= byte:
            b = popped[0]
            popped[0] += 1
            uses = by_byte.get(b, [])
            if b == byte and into is not None:
                ready = chain("pop %s" % into, (into, "inbox"), max(q, regfree.get(into, 0)), i)
                byte_hooks(b, into, i)
                if len(uses) > 1:
                    keep(b, i, "used again later", into, ready)
            elif uses or any(fd["wants_byte"](b) and fd["left"] > 0 for fd in fields):
                keep(b, i, "sent later")
                if not uses:
                    unkeep(b, i)
            else:
                chain("pop r7", ("r7", "inbox"), q, i)
        return ready

    def start_unit(u, i):
        win_start(hs, hreg, u, chain, i)
        for x in units:
            if x.started and x.pending and x.reg == u.reg:
                flush_bit(x, i)
        ready = max(q, regfree.get(u.reg, 0))
        if u.src[0] == "m":
            byte = u.src[1]
            got = pop_through(byte, i, u.reg)
            if got is not None:
                ready = got
            else:
                ready = kept(byte, u.reg, ready, i, by_byte[byte][-1] is u)
            width = 8
        else:
            fd = u.src[1]
            need = fd.get("needs") or [0]
            if popped[0] <= max(need):
                if not any(fd["wants_byte"](b) for b in need):
                    raise Late("a check field is sent before the bits it covers: they have to be taken byte by byte")
                pop_through(max(need), i)
            for x in units:
                if x.started:
                    flush_bit(x, i)
            A = fd_reg(fd, i)
            for text, slots in fd["finish"](u.reg, A, fd):
                ready = chain(text, (u.reg, A), ready, i, slots)
            fd["left"] -= 1
            if fd["left"] == 0:
                regs.put(A)
                if fd["preg"]:
                    regs.put(fd["preg"])
            width = fd["width"]
        step = (u.bits[1] - u.bits[0]) if len(u.bits) > 1 else 1
        prep = bit_order_prep(u.reg, u.bits[0], step, width)
        if u.base_inv:
            prep.append("not %s" % u.reg)
        for line in prep:
            ready = chain(line, (u.reg,), ready, i)
        u.started = True
        u.pol = u.base_inv
        u.gi = 0
        u.shifted = False
        u.ready = ready
        u.last_site = None
        u.pending = True

    def use(s, i):
        """Make bit 0 of the unit's register the value site s needs."""
        u = s.unit
        if not u.started:
            start_unit(u, i)
        elif s.gi != u.gi:
            flush_bit(u, i)
            if not u.shifted:
                u.ready = chain(win_keep(hs, hreg, u, s) + "shr %s" % u.reg, (u.reg,), u.last_site + 1, i)
            u.gi = s.gi
            u.pol = u.base_inv
            u.shifted = False
            u.pending = True
        rdy = u.ready if u.last_site is None else max(u.ready, u.last_site + 1)
        if s.role != "D" and s.inv != u.pol:
            rdy = chain("xori %s, 1" % u.reg, (u.reg,), rdy, i)
            u.pol = s.inv
        u.last_site = i
        regfree[u.reg] = i + 1
        return u, rdy

    timed = []
    for i, e in enumerate(ev):
        ch = e["ch"]
        pad = pads[ch]
        for s, extra in ([(e["dsite"], e["extra"])] if e["dsite"] is not None else []) + list(e.get("more", ())):
            u, rdy = use(s, i)
            if extra % 2:
                raise Decline("a length differs by an odd number of cycles (%d): not a whole number of slots" % extra)
            cond = "bcc" if (u.pol ^ s.inv) == 0 else "bcs"
            body = "\n".join(pad_code(extra // 2))
            if s.last:
                flush_bit(u, i)
                text = "shr %s\n%s {S}\n%s\n{S}:" % (u.reg, cond, body)
                u.shifted = True
                slots = 2
            else:
                text = "mov r7, %s\nshr r7\n%s {S}\n%s\n{S}:" % (u.reg, cond, body)
                slots = 3
            u.ready = max(u.ready, chain(text, (u.reg,), max(i, rdy), i, slots))
        node = None
        if e["w"] == "B":
            cs = e.get("csite")
            if cs is None:
                code = ["ldi r7, %d" % e["n"] if e["n"] < 256 else "ldw r7, %d" % e["n"]]
            else:
                u, rdy = use(cs, i)
                if e["dn"] > 255 or e["n"] > 65535:
                    raise Decline("a pulse train's two lengths differ by more than 255 pulses")
                code = (["mov r7, %s" % u.reg, "andi r7, 1"] + (["xori r7, 1"] if u.pol ^ cs.inv else [])
                        + ["neg r7", "andi r7, %d" % e["dn"]]
                        + (["addi r7, %d" % e["n"]] if e["n"] < 128 else
                           ["ldi r6, %d" % e["n"] if e["n"] < 256 else "ldw r6, %d" % e["n"], "add r7, r6"]))
                u.last_site = i
            node = burst_node(e, pad, e["t"], code)
            text = node["text"]
        elif e["w"] == "c":
            text = ("set %d" if e["v"] else "clr %d") % pad
            if ch in lvlreg:
                fix[ch] = (e["v"], i + 1)
        elif e["w"] == "U":
            b = e["bit"]
            if e.get("first"):
                chain("ldi %s, %d" % (sreg, model.stuff["init"]), (sreg,), q, i)
            if b is not None and b["site"] is not None and b["site"].win is not None:
                raise Decline("bit stuffing on a code where a change depends on the bit before it is not written")
            node = stuff_node(model, e, pad, sreg,
                              None if b is None else lvlreg[ch] if ch in lvlreg else b["v"] if b["w"] == "c" else b["wreg"],
                              lvlreg.get(ch), fix.pop(ch)[0] if ch in fix else None)
            text = node["text"]
        elif e["w"] == "L":
            u, rdy = use(e["site"], i)
            text = "outr %d, %s" % (pad, u.reg)
            e["wreg"] = u.reg
            node = win_node(hs, hreg, e, u, pad, None)
        elif e["w"] == "S":
            u, rdy = use(e["site"], i)
            node = shape_node(e, u, pads, fields)
            u.gi, u.shifted, u.pol = e["rsites"][-1].gi if e["rsites"] else u.gi, True, u.base_inv
            text = node["text"]
        else:
            rl = lvlreg[ch]
            rdy = chan_free[ch]
            if ch in fix:
                v, r0 = fix.pop(ch)
                rdy = chain("ldi %s, %d" % (rl, v), (rl,), max(rdy, r0), i)
            if e["w"] == "Tc":
                chain("xori %s, 1" % rl, (rl,), rdy, i)
            else:
                u, r1 = use(e["site"], i)
                node = win_node(hs, hreg, e, u, pad, rl)
                if node is None:
                    chain("xor %s, %s" % (rl, u.reg), (rl, u.reg), max(rdy, r1), i)
            text = "outr %d, %s" % (pad, rl)
        chan_free[ch] = i + 1
        t = e["t"]
        if timed and t <= timed[-1]["t"]:
            # pins that change at once: one thread writes one pin per slot, so they are written
            # one after the other, with a slot between when the register has to be worked on
            a, b = ev[i - 1]["site"], e["site"]
            related = a is not None and b is not None and a.unit is b.unit
            if (related and a.gi == b.gi and a.inv != b.inv and timed[-1]["t"] == e["t"] == ev[i - 1]["t"]
                    and (len(timed) < 2 or timed[-2]["t"] < e["t"] - 4)):
                # the same bit, upright on one pin and inverted on the other: the register is
                # turned over in the slot between, so one write is a slot early and one a slot late
                timed[-1]["t"] -= 2
                t = e["t"] + 2
            else:
                t = timed[-1]["t"] + (4 if related and (a.gi != b.gi or a.inv != b.inv) else 2)
            opts["skew"] = max(opts.get("skew", 0), t - e["t"], 2)
            if t - e["t"] > MAX_SKEW:
                raise Decline("several pins change in the same cycle (%d) and one thread writes one pin per slot: "
                              "written one after the other the last would be %d cycles late" % (e["t"], t - e["t"]))
        if node is not None:
            node["t"] = t
            timed.append(node)
        else:
            timed.append(dict(k="w", t=t, text=text, words=1))
    while popped[0] < case["nbytes"]:
        chain("pop r7", ("r7", "inbox"), q, n)
        popped[0] += 1
    caps = []
    for g in range(n + 1):
        if g == 0:
            caps.append((ev[0]["t"] - RIG_OFF) // 2 - timed[0].get("lead", 0) - len(setup) if n else 0)
        elif g == n:
            caps.append(1 << 40)
        else:
            a, b = timed[g - 1], timed[g]
            caps.append((b["t"] - a["t"]) // 2 - (a.get("slots", 1) - a.get("lead", 0)) - b.get("lead", 0))
    caps[q] -= 1
    if opts.get("gap") is not None:
        caps[q] = max(0, min(caps[q], opts["gap"] // 2 - 3))
    reserve = opts.get("reserve", 1)
    byready = sorted(range(len(F)), key=lambda j: (F[j]["ready"], j))
    gaps = [[] for _ in range(n + 1)]
    heap = []
    p = 0
    for g in range(n + 1):
        while p < len(byready) and F[byready[p]]["ready"] <= g:
            j = byready[p]
            heapq.heappush(heap, (F[j]["deadline"], j))
            p += 1
        used = 0
        while heap:
            d, j = heap[0]
            f = F[j]
            fits = used + f["slots"] <= caps[g] - reserve
            if not fits and d > g and used + f["slots"] <= caps[g]:
                # room is kept free for loop control only while a later gap can still take this
                fits = not any(caps[h] - reserve >= f["slots"] for h in range(g + 1, min(d, g + 64) + 1))
            if d <= g or fits:
                heapq.heappop(heap)
                gaps[g].append(f)
                used += f["slots"]
            else:
                break
    init_nodes, frame_nodes = list(setup), []
    for g in range(n + 1):
        dst = init_nodes if g < q else frame_nodes
        dst += gaps[g]
        if g < n:
            dst.append(timed[g])
    return init_nodes, frame_nodes


# ---------------------------------------------------------------- code: folding repeats into loops

def node_time(nd):
    return nd.get("t")


def node_key(nd):
    """What a node does, without its times."""
    if nd["k"] == "loop":
        return ("loop", nd["n"], nd["sig"])
    return (nd["k"], nd["text"])


def node_words(nd):
    if nd["k"] == "loop":
        return sum(node_words(x) for x in nd["body"]) + 3
    return nd["words"]


def _sig(body):
    return tuple(node_key(nd) for nd in body)


def compress(seq, widths=(6, 24, 96), snap=0):
    """Replace runs of identical stretches (same operations, every timed one
    a fixed period later) by loop nodes, innermost first. snap: cycles a
    repeat may be off the fixed period (the device's own wobble); the loop
    then runs on the exact period."""
    seq = list(seq)
    for maxw in widths:
        while True:
            tick()
            table = {}
            keys = [table.setdefault(node_key(nd), len(table)) for nd in seq]
            times = [node_time(nd) for nd in seq]
            wds = [node_words(nd) for nd in seq]
            L = len(seq)
            best = None
            for w in range(1, min(maxw, L // 2) + 1):
                a = 0
                while a + 2 * w <= L:
                    if keys[a:a + w] != keys[a + w:a + 2 * w]:
                        a += 1
                        continue
                    timed = [i for i in range(a, a + w) if times[i] is not None]
                    if not timed:
                        a += 1
                        continue
                    P0 = times[timed[0] + w] - times[timed[0]]
                    got = None
                    for P in [P0] + [P0 + d * k for k in range(2, snap + 1, 2) for d in (-1, 1)]:
                        if P <= 0 or P % 2:
                            continue
                        r = 1
                        while (a + (r + 1) * w <= L and keys[a + r * w:a + (r + 1) * w] == keys[a:a + w]
                               and all(abs(times[i + r * w] - times[i] - r * P) <= snap for i in timed)
                               and all(_close(seq[i], seq[i + r * w], snap) for i in timed)):
                            r += 1
                        if r >= 2 and (got is None or r > got[0]):
                            got = (r, P)
                    if got is None:
                        a += 1
                        continue
                    r, P = got
                    saving = (r - 1) * sum(wds[a:a + w]) - 3
                    if saving > 0 and (best is None or saving > best[0]):
                        best = (saving, a, w, r, P)
                    a += 1
            if best is None:
                break
            _, a, w, r, P = best
            body = seq[a:a + w]
            loop = dict(k="loop", n=r, body=body, period=P, t=next(node_time(x) for x in body if node_time(x) is not None))
            loop["sig"] = _sig(body)
            seq[a:a + r * w] = [loop]
    for nd in seq:
        if nd["k"] == "loop" and not nd.get("done"):
            nd["body"] = compress(nd["body"], widths, snap)
            nd["sig"] = _sig(nd["body"])
            nd["done"] = True
    return seq


# ---------------------------------------------------------------- code: emitting slot-exact assembly

COUNTERS = ("r1", "r2", "r3")


class Emit(object):
    def __init__(self, dry=False):
        self.lines = []
        self.now = 0               # the cycle of the slot the next instruction runs in
        self.shift = 0             # cycles the program runs behind the recordings
        self.words = 0
        self.nlab = [0]
        self.dry = dry
        self.maxdepth = 0

    def fork(self):
        e = Emit(True)
        e.now, e.shift, e.nlab = self.now, self.shift, [0]
        return e

    def label(self):
        self.nlab[0] += 1
        return "L%d" % self.nlab[0]

    def put(self, text, slots=None):
        names = {}

        def sub(m):
            if m.group(1) not in names:
                names[m.group(1)] = self.label()
            return names[m.group(1)]

        text = re.sub(r"\{(\w+)\}", sub, text)
        self.words += count_words(text)
        if slots is None:
            slots = count_words(text)
        if not self.dry:
            self.lines += text.split("\n")
        self.now += 2 * slots

    def mark(self, name):
        if not self.dry:
            self.lines.append("%s:" % name)

    def pad(self, n):
        if n:
            self.put("\n".join(pad_code(n)), n)

    def pad_to(self, slot, what=""):
        if slot < self.now:
            raise Late("%d slot(s) short before %s" % ((self.now - slot) // 2, what or "a pin write"))
        self.pad((slot - self.now) // 2)


def lead_slots(nodes):
    """Slots of work before the first timed write of a node list."""
    n = 0
    for nd in nodes:
        if nd["k"] == "f":
            n += nd["slots"]
        elif nd["k"] == "w":
            return n + nd.get("lead", 0)
        elif nd.get("unroll") or nd.get("peel_first") or nd["n"] - (1 if nd.get("peel_last") else 0) < 2:
            return n + lead_slots(nd["body"])
        else:
            return n + (1 if nd["n"] <= 255 else 2) + 1 + lead_slots(nd["body"])
    return n


def first_time(nodes):
    for nd in nodes:
        t = node_time(nd)
        if t is not None:
            return t
    return None


def last_time(nodes):
    for nd in reversed(nodes):
        if nd["k"] == "w":
            return nd["t"]
        if nd["k"] == "loop":
            return last_time(nd["body"]) + (nd["n"] - 1) * nd["period"]
    return None


def emit_nodes(E, nodes, depth):
    prev = None
    for nd in nodes:
        try:
            if nd["k"] == "f":
                E.put(nd["text"], nd["slots"])
            elif nd["k"] == "w":
                E.pad_to(nd["t"] - RIG_OFF + E.shift - 2 * nd.get("lead", 0), "%s at cycle %d" % (nd["text"].split("\n")[0], nd["t"]))
                E.put(nd["text"], nd.get("slots", 1))
                prev = None
            else:
                emit_loop(E, nd, depth)
                prev = nd
        except Late as e:
            c = getattr(e, "culprits", None)
            if c is None:
                c = e.culprits = []
            for x in (prev, nd if nd["k"] == "loop" else None):
                if x is not None and not any(x is y for y in c):
                    c.append(x)
            raise


def emit_loop(E, nd, depth):
    """A loop node, possibly with its first or last round written out
    straight (peeled) where the loop's own bookkeeping does not fit."""
    body, r, P = nd["body"], nd["n"], nd["period"]
    if nd.get("unroll"):
        for k in range(r):
            E.shift += k * P
            try:
                emit_nodes(E, body, depth)
            finally:
                E.shift -= k * P
        return
    k0 = 1 if nd.get("peel_first") else 0
    k1 = r - (1 if nd.get("peel_last") else 0)
    for k in range(k0):
        emit_nodes(E, body, depth)
    if k1 - k0 >= 2:
        E.shift += k0 * P
        try:
            emit_loop_core(E, nd, body, k1 - k0, P, depth)
        finally:
            E.shift -= k0 * P
    else:
        k1 = k0
    for k in range(k1, r):
        E.shift += k * P
        try:
            emit_nodes(E, body, depth)
        finally:
            E.shift -= k * P


def emit_program(case, init_nodes, frame_nodes, gap, header, shift=0, idle_nodes=None):
    """The whole program: what is done once, then for every message the
    frame, then the wait until the next may start. Returns (text, notes).
    gap: cycles from a frame's first change to the next frame's (None: not
    known). shift: cycles the whole program runs behind the recordings.
    idle_nodes: what the device does, for the same time as a frame, when
    it has no message (a device that never stops)."""
    E = Emit()
    E.shift = shift
    notes = {}
    if shift:
        notes["start_late"] = shift
    emit_nodes(E, init_nodes, 0)
    lead = 1 + lead_slots(frame_nodes)
    tf = first_time(frame_nodes)
    if tf is None:
        raise Decline("the frame has no pin change")
    E.pad_to(tf - RIG_OFF + E.shift - 2 * lead, "the first change of a message")
    E.mark("main")
    if idle_nodes is None:
        E.put("bfe main")
    else:
        E.put("bfne frame")
        back = E.now
        emit_nodes(E, idle_nodes, 0)
        target = tf + gap - RIG_OFF + E.shift - 2 * lead
        E.pad_to(target - 2, "the end of the idle period")
        E.put("jmp main")
        E.mark("frame")
        E.now = back
    emit_nodes(E, frame_nodes, 0)
    if gap is not None:
        target = tf + gap - RIG_OFF + E.shift - 2 * lead
        padn = (target - E.now) // 2 - 1
        if padn < 0:
            if idle_nodes is not None:
                raise Late("%d slot(s) short at the end of a message that must take exactly %d cycles" % (-padn, gap))
            notes["gap_late"] = -2 * padn
            padn = 0
        E.pad(padn)
    E.put("jmp main")
    notes["depth"] = E.maxdepth
    out = list(header)
    for x in E.lines:
        if not x:
            continue
        if x.endswith(":"):
            out.append(x)
        elif re.match(r"^\w+:", x):
            out.append("%-7s %s" % (x.split(":", 1)[0] + ":", x.split(":", 1)[1].strip()))
        else:
            out.append("        " + x)
    return "\n".join(out) + "\n", notes


# ---------------------------------------------------------------- what the model says a message looks like

def predict(model, fields, msg, q=0, levels=None):
    """The changes the model expects for one message from event q on:
    [(t, channel, level)] with model times, and the levels at the end."""
    mb = msg_bits(msg)
    lv = list(model.init if levels is None else levels)
    out = []
    shift = 0
    hist = [0]
    for i, e in enumerate(model.events):
        if e["w"] == "U":
            shift += stuff_predict(model, e, lv, hist, out if i >= q else None, shift)
            continue
        if e["dsite"] is not None:
            v = site_value(e["dsite"], mb, msg, fields)
            if v:
                shift += e["extra"]
            for s, extra in e.get("more", ()):
                if site_value(s, mb, msg, fields):
                    shift += extra
        if e["w"] == "B":
            n = e["n"]
            if e.get("csite") is not None and site_value(e["csite"], mb, msg, fields):
                n += e["dn"]
            if i >= q:
                for k in range(n):
                    out.append((e["t"] + shift + k * e["P"], e["ch"], e["v"]))
                    out.append((e["t"] + shift + k * e["P"] + e["W"], e["ch"], 1 - e["v"]))
            shift += (n - e["n"]) * e["P"]
            continue
        if e["w"] == "S":
            shift += shape_predict(e, mb, msg, fields, lv, out if i >= q else None, shift)
            continue
        if e["w"] == "c":
            v = e["v"]
        elif e["w"] == "L":
            v = site_value(e["site"], mb, msg, fields)
        elif e["w"] == "Tc":
            v = lv[e["ch"]] ^ 1
        else:
            v = lv[e["ch"]] ^ site_value(e["site"], mb, msg, fields)
        if i < q and levels is not None:
            continue
        if v != lv[e["ch"]]:
            lv[e["ch"]] = v
            if i >= q:
                out.append((e["t"] + shift, e["ch"], v))
    return out, lv, shift


def site_value(s, mb, msg, fields):
    if s.win is not None:
        return s.win["tab"][(site_value(s.win["p"], mb, msg, fields), site_value(s.win["c"], mb, msg, fields))]
    if s.fbit is not None:
        fd, j = s.fbit
        return ((fd["value"](msg) >> j) & 1) ^ s.inv
    if s.expr is not None:
        return expr_value(s.expr, mb)
    raise Decline("a data-dependent piece of the wave is not explained")


def first_data_event(model):
    for i, e in enumerate(model.events):
        if e["dsite"] is not None or e["site"] is not None or e.get("csite") is not None:
            return i
    return len(model.events)


def split_guess(model, fields, base_msg):
    """Without back-to-back recordings: the leading constant writes that
    bring the pins to the levels the frame ends at are done once."""
    k = first_data_event(model)
    _, endl, _ = predict(model, fields, base_msg)
    lv = list(model.init)
    if lv == endl:
        return 0
    for i in range(k):
        e = model.events[i]
        if e["w"] != "c":
            return 0
        lv[e["ch"]] = e["v"]
        if lv == endl:
            return i + 1
    return 0


def frames_in(model, fields, rec, tol):
    """Locate every message of a back-to-back recording. Returns a list of
    (q, offset) per message after the first and the gap (cycles from the
    last event of a frame to event q of the next), or raises Decline."""
    E = merged(rec)
    k = first_data_event(model)
    pr, lv, sh = predict(model, fields, rec.msgs[0])
    if [(c, v) for _, c, v in pr] != [(c, v) for _, c, v in E[:len(pr)]] or any(
            abs(a[0] - b[0]) > tol for a, b in zip(pr, E)):
        raise Decline("the first message of a back-to-back recording does not look like the same message alone")
    pos = len(pr)
    last_t = model.events[-1]["t"] + sh
    found = []
    for msg in rec.msgs[1:]:
        if pos >= len(E):
            if not rec.complete:
                break
            raise Decline("a back-to-back recording shows fewer messages than were sent")
        hit = None
        for q in range(k, -1, -1):
            pr, lv2, sh = predict(model, fields, msg, q, lv)
            if not pr:
                continue
            off = E[pos][0] - pr[0][0]
            seg = E[pos:pos + len(pr)]
            if len(seg) < len(pr):
                if rec.complete:
                    continue
                pr = pr[:len(seg)]
            if [(c, v) for _, c, v in pr] == [(c, v) for _, c, v in seg] and all(
                    abs(a[0] + off - b[0]) <= tol for a, b in zip(pr, seg)):
                hit = (q, off, len(seg), lv2, sh)
                break
        if hit is None:
            raise Decline("the second and later messages of a back-to-back recording do not look like "
                          "the message alone (change %d at cycle %d)" % (pos, E[pos][0]))
        q, off, used, lv, sh = hit
        gap = model.events[q]["t"] + off - last_t
        found.append((q, gap))
        last_t = model.events[-1]["t"] + off + sh
        pos += used
    if rec.complete and pos < len(E) - 0:
        raise Decline("a back-to-back recording has %d changes after the last message" % (len(E) - pos))
    return found


# ---------------------------------------------------------------- putting it together

def learn(case, log):
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    if len(singles) < 3:
        raise Decline("%s recording(s) of a single message: too few to tell what depends on the message (runs that do "
                      "not fit the capture memory are left out of the file)" % (len(singles) or "no"))
    if any(len(r.msgs) == 1 and not r.complete for r in recs):
        log("some single-message recordings are incomplete and were left out")
    aff = Affine([r.msgs[0] for r in singles])
    errors = []
    STUFF_WHY[0] = None
    plans = [(case, singles, "")]
    # the same wave, begun a little earlier or later from message to message (time the device
    # takes to think before it sends): the recordings are laid on each other by their first change
    t0 = [first_change(r) for r in singles]
    if None not in t0 and 0 < max(t0) - min(t0) <= MAX_WOBBLE:
        ref = sorted(t0)[len(t0) // 2]
        moved = []
        for r in recs:
            f = first_change(r)
            moved.append(r if f is None else shifted(r, f - ref))
        case2 = dict(case, recs=moved, wobble=max(t0) - min(t0), wobble_at=(min(t0), ref, max(t0)))
        plans.append((case2, [r for r in moved if len(r.msgs) == 1 and r.complete],
                      ", recordings laid on each other by their first change"))
    for cs, sg, how in plans:
        for name, build in model_variants(cs, sg, aff):
            far = 0
            name += how
            try:
                tick()
                model = build()
                model.name = name
                far = 1
                log("reading: %s; %d events, %d recordings, %d spare checks per fit" % (
                    name, len(model.events), len(sg), aff.checks))
                return learn_model(cs, model, sg, aff, log)
            except Exception as e:
                if isinstance(e, Decline):
                    why = str(e)
                else:
                    import traceback
                    why = "internal error (%s)" % " / ".join(traceback.format_exc(limit=-3).strip().split("\n")[-5:])
                log("reading '%s' given up: %s" % (name, why))
                if "bits that are not data" in name and STUFF_WHY[0] is None:
                    STUFF_WHY[0] = why
                if why not in [x for _, x in errors]:
                    errors.append((far, why))
                if time.time() - _T0[0] > BUDGET:
                    break
    why = stuffing_seen(case, singles, aff)
    if why:
        raise Decline(why)
    # the reading that got furthest first
    errors.sort(key=lambda x: -x[0])
    raise Decline("; or, read another way: ".join(x for _, x in errors[:3]))


def self_check_tolerance(model):
    """How far the program's changes may be from the recorded ones, and the
    wobble a repeat may have and still be folded into a loop. Recordings
    that agree to the cycle are held to the cycle; where they wobble among
    themselves (a source on its own clock) the program is accepted within
    1% of the shortest time between two changes of a pin, or 3 cycles."""
    if not model.tol:
        return 0, (0, 2)
    last = {}
    unit = None
    for e in model.events:
        if e["ch"] in last and e["t"] > last[e["ch"]]:
            d = e["t"] - last[e["ch"]]
            unit = d if unit is None else min(unit, d)
        last[e["ch"]] = e["t"]
    more = max(3, (unit or 0) // 100)
    snap = more + more % 2
    return model.tol + more, (0, 2) + ((snap,) if snap > 2 else ())


def attempts(snaps=(0, 2)):
    out = []
    for snap in snaps:
        for alt in (False, True):
            for pool, depth, pack in ((["r4", "r5"], 3, 0), (["r4", "r5", "r3"], 2, 0), (["r4", "r5", "r3", "r2"], 1, 0),
                                      (["r4", "r5", "r3"], 2, 1), (["r4", "r5", "r3", "r2"], 1, 1)):
                for reserve in (2, 1, 0):
                    out.append(dict(name="reserve %d, %d data registers%s%s%s" % (
                        reserve, len(pool), ", two kept bytes to a register" if pack else "",
                        ", check fields byte by byte" if alt else "",
                        ", repeats up to %d cycles off their period folded" % snap if snap else ""),
                        pool=pool, depth=depth, reserve=reserve, alt=alt, snap=snap, pack=pack))
    return out


def verify(case, words, notes, limit=2):
    worst = 0
    late = notes.get("start_late", 0)
    wobble = case.get("wobble", 0)
    trigger = case.get("origin") == "trigger"
    for r in case["recs"]:
        tick()
        inbox = [b for m in r.msgs for b in m]
        horizon = r.end + 80 + 2 * wobble * len(r.msgs)
        sim = pad_edges(simulate(words, inbox, horizon), case["pads"], horizon)
        if late:
            sim = [[(t - late, v) for t, v in e] for e in sim]
        if trigger:
            # what the program does long before the first change only sets the idle levels
            first = min([e[0][0] for e in r.edges if e] or [0])
            cut = first - TRIGGER_LEAD // 2
            for ch, e in enumerate(sim):
                lvl = 1 if case["pads"][ch] < 8 else 0
                for t, v in e:
                    if t < cut:
                        lvl = v
                if lvl != r.init[ch]:
                    return False, worst, "the program does not hold pad %d at its idle level before the first message" % case["pads"][ch]
                sim[ch] = [x for x in e if x[0] >= cut]
        ok, w, why = compare(r, sim, 64 if trigger else 0, wobble, notes.get("quiet", 0), trigger)
        if not ok:
            return False, worst, "message %s: %s" % (" ".join(bytes(m).hex() for m in r.msgs), why)
        worst = max(worst, w)
    limit += notes.get("gap_late", 0)
    if worst > limit:
        return False, worst, "the program's changes are up to %d cycles away from the recorded ones" % worst
    return True, worst, ""


def find_fields(case, model, singles, aff, units, runs, log):
    """Explain every run of bits that depend on several message bits as a
    computed field, and make it a unit of its own."""
    msgs = [r.msgs[0] for r in singles]
    fields = []
    full = (1 << len(msgs)) - 1
    seen = []
    for run in runs:
        # the same field sent again (a message that repeats itself): no second computation
        got, pos = [], 0
        while pos < len(run):
            hit = None
            for fd, rows, _ in seen:
                seg = run[pos:pos + len(rows)]
                if len(seg) == len(rows) and all(a["vec"] in (b["vec"], b["vec"] ^ full) for a, b in zip(seg, rows)):
                    hit = (fd, seg, [int(a["vec"] != b["vec"]) for a, b in zip(seg, rows)])
                    break
            if hit is None:
                got = None
                break
            got.append(hit)
            pos += len(hit[1])
        if got is None:
            got = explain(run, msgs, aff, units, case["nbytes"])
            if got is not None:
                got = [(fd, rows, None) for fd, rows in got]
        if got is None:
            t = model.events[run[0]["sites"][0].ev]["t"]
            if all(g["mask"] is not None for g in run):
                raise Decline("%d bit(s) sent from cycle %d on depend on several message bits at once and are no "
                              "parity, XOR of bytes or CRC that I could identify" % (len(run), t))
            raise Decline("%d bit(s) sent from cycle %d on are no linear function of the message bits and no "
                          "sum of bytes that I could identify (a table, a count or a code I do not model)" % (len(run), t))
        for fd, rows, flip in got:
            if flip is None:
                fd["index"] = len(fields)
                fields.append(fd)
                seen.append((fd, rows, None))
                log("field %d: %d bit(s), %s" % (fd["index"], fd["width"], fd["text"]))
                fd["units"] = []
            else:
                log("field %d is sent again" % fd["index"])
            bits = fd["bits"]
            u = None
            for r, g in enumerate(rows):
                for s in g["sites"]:
                    s.fbit = (fd, bits[r])
                    s.inv ^= fd["inv"][r] ^ (flip[r] if flip else 0)
                if u is not None:
                    step = bits[r] - u.bits[-1]
                    if not (abs(step) == 1 and (len(u.bits) == 1 or step == u.bits[-1] - u.bits[-2])):
                        u = None
                if u is None:
                    u = Unit()
                    u.src = ("f", fd)
                    fd["units"].append(u)
                    units.append(u)
                u.bits.append(bits[r])
                u.groups.append(g["sites"])
            for u in fd["units"]:
                _number(u)
    return fields


def describe(case, res):
    """What was learned, in words."""
    model, units, fields = res["model"], res["units"], res["fields"]
    clk, pads = case["clk"], case["pads"]
    ev = model.events
    n = len(ev)
    L = ["# What the recordings show", ""]
    L.append("Learned from %d recordings of one message each and %d of several messages back to back; "
             "clock %d Hz, a message is %d byte(s)." % (len(res["singles"]), len(res["multis"]), clk, case["nbytes"]))
    L.append("")
    L.append("## Pins")
    L.append("")
    for ch, p in enumerate(pads):
        mine = [e for e in ev if e["ch"] == ch]
        nd = sum(1 for e in mine if e["site"] is not None or e["dsite"] is not None or e.get("csite") is not None)
        if not mine:
            role = "never changes"
        elif nd == 0:
            role = "%d changes per message, none depends on the message (a clock, a select or a strobe)" % len(mine)
        else:
            role = "%d changes per message, %d depend on the message" % (len(mine), nd)
        L.append("- pad %d, %s: %s before the first message%s; %s" % (
            p, pad_name(p), "high" if model.init[ch] else "low",
            " (driven open drain against the pull-up)" if p < 8 else "", role))
    L.append("")
    L.append("## How bits are carried")
    L.append("")
    if model.kind == "G" and any(e["w"] == "S" for e in model.events):
        L.append("Some levels are no function of one bit: two neighbouring bits of a byte together pick one of four "
                 "fixed patterns of levels (a block code). Where a step below says that 2 bits pick a piece of wave, "
                 "the time it gives for a bit is the time of such a pair.")
    if getattr(model, "stuff", None):
        L.append(model.stuff["words"])
    if getattr(model, "shapes", None):
        L.append(model.shapes)
    elif model.kind == "D":
        L.append("Every message makes the same sequence of pin changes; the time between some of them takes one of "
                 "two values, chosen by one bit each (pulse width or pulse distance coding).")
    else:
        L.append("Every pin change sits at a fixed time after the start of the message; whether the pin changes "
                 "there depends on the message.")
        for ch, p in enumerate(pads):
            if any(e["ch"] == ch and e["site"] is not None for e in ev):
                L.append("On %s %s." % (pad_name(p), "a bit is a transition made or not made (the level itself carries nothing)"
                                        if model.domains[ch] == "T" else "a bit is the level of the pin"))
    if model.tol:
        L.append("The same change is up to %d cycles earlier or later from one recording to the next; "
                 "the program uses the commonest time." % model.tol)
    L.append("")
    L.append("## A message, in order")
    L.append("")
    # every change belongs to a unit's bit or is a fixed change between units
    owner = [None] * n
    for i, e in enumerate(ev):
        s = e["site"] or e["dsite"] or e.get("csite")
        if s is not None:
            owner[i] = (s.unit, s.gi)
    nxt = [None] * n
    last = None
    for i in range(n - 1, -1, -1):
        if owner[i] is not None:
            last = owner[i]
        nxt[i] = last
    last = None
    for i in range(n):
        if owner[i] is not None:
            last = owner[i]
        elif last is not None and nxt[i] is not None and nxt[i][0] is last[0]:
            owner[i] = last if model.kind == "G" else nxt[i]
        elif model.kind == "D" and nxt[i] is not None and last is not None and i + 1 < n and owner[i + 1] is not None:
            owner[i] = nxt[i]
    parts = []
    i = 0
    while i < n:
        j = i
        u = owner[i][0] if owner[i] else None
        while j + 1 < n and (owner[j + 1][0] if owner[j + 1] else None) is u:
            j += 1
        parts.append((u, i, j))
        i = j + 1
    q = res["q"]
    shown = 0
    for u, a, b in parts:
        shown += 1
        if shown > 40:
            L.append("%d. ... and %d more parts of the same kinds." % (shown, len(parts) - 40))
            break
        t0 = ev[a]["t"]
        if u is None:
            evs = ev[a:b + 1]
            if len(evs) <= 6:
                what = "; ".join(_event_words(e, pads, e["t"] - t0, clk) for e in evs)
            else:
                gaps = [evs[k + 1]["t"] - evs[k]["t"] for k in range(len(evs) - 1)]
                what = "%d fixed changes on %s, %d to %d cycles apart" % (
                    len(evs), ", ".join(sorted(set(pad_name(pads[e["ch"]]) for e in evs))), min(gaps), max(gaps))
            L.append("%d. cycle %d%s: fixed: %s." % (shown, t0, "" if a == b else " to %d" % ev[b]["t"], what))
            continue
        starts = {}
        for k in range(a, b + 1):
            starts.setdefault(owner[k][1], ev[k]["t"])
        gis = sorted(starts)
        per = sorted(set(starts[gis[k + 1]] - starts[gis[k]] for k in range(len(gis) - 1)))
        if getattr(model, "shapes", None):
            rate = "; a piece of wave starts every %s cycles when each is the shortest of its kind" % (
                " or ".join(str(x) for x in per[:4]) if per else "?")
        elif model.kind == "D":
            ex = sorted(set(e["extra"] for e in ev[a:b + 1] if e["dsite"] is not None))
            rate = "; a bit takes %s cycles, and %s more when its length is the long one" % (
                " or ".join(str(x) for x in per[:4]) if per else "?", " or ".join(str(x) for x in ex[:4]))
        elif len(per) == 1:
            rate = "; one bit every %s, %.6g bit/s" % (fmt_time(per[0], clk), clk / float(per[0]))
        elif per:
            rate = "; bits %d to %d cycles apart" % (per[0], per[-1])
        else:
            rate = ""
        g = gis[1] if len(gis) > 2 else gis[0]
        shape = [_event_words(ev[k], pads, ev[k]["t"] - starts[g], clk) for k in range(a, b + 1) if owner[k][1] == g]
        L.append("%d. cycle %d: %s%s. Each bit, from its start: %s." % (shown, t0, _unit_words(u), rate, "; ".join(shape[:12])))
    L.append("")
    if fields:
        L.append("## Check fields")
        L.append("")
        for fd in fields:
            L.append("- check field %d, %d bit(s): %s." % (fd["index"], fd["width"], fd["text"]))
        L.append("")
    L.append("## Between messages")
    L.append("")
    if q:
        L.append("The first %d change(s) happen once, when the device starts; a message is the rest." % q)
    if res.get("cont"):
        c = res["cont"]
        L.append("The device never stops. A message takes exactly %s; when there is no message the device spends the "
                 "same time on an idle period with %d fixed changes (%s), and the program does the same." % (
                     fmt_time(c["P"], clk), len(c["idle"]),
                     ", ".join("%d on %s" % (sum(1 for e in c["idle"] if e["ch"] == ch), pad_name(p))
                               for ch, p in enumerate(pads) if any(e["ch"] == ch for e in c["idle"]))))
    elif res["gap"] is None:
        L.append("No recording showed two messages, so the time between messages is not known; the program starts "
                 "the next message as soon as it is in the inbox.")
    elif res.get("guessed_gap"):
        L.append("No recording showed two messages, so the time between messages is not known; the program leaves "
                 "%s after the last change of a message, four times the longest quiet stretch inside one." % fmt_time(res["gap"], clk))
    else:
        L.append("After the last change of a message the next message's first change comes %s later." % fmt_time(res["gap"], clk))
    _, endl, _ = predict(model, fields, res["singles"][0].msgs[0])
    L.append("Lines after a message: %s." % ", ".join("%s %s" % (pad_name(p), "high" if endl[ch] else "low") for ch, p in enumerate(pads)))
    L.append("")
    L.append("## How sure")
    L.append("")
    free = sorted(res["aff"].free)
    if free:
        L.append("Message bits that never changed on their own in the recordings, so that their effect is not known "
                 "(the program sends them as the model guesses): %s." % ", ".join("byte %d bit %d" % (k >> 3, k & 7) for k in free[:24])
                 + (" and %d more" % (len(free) - 24) if len(free) > 24 else ""))
    L.append("Every bit's place was fitted on %d recordings with %d left over as a check." % (
        len(res["singles"]), res["aff"].checks))
    notes = res["notes"]
    L.append("The program (%d of %d words) was run on the chip's simulator with every recorded message list: all %d "
             "recordings are reproduced change for change, the largest difference in time being %d cycle(s)." % (
                 res["words"], MAX_WORDS, len(case["recs"]), res["worst"]))
    if case.get("wobble"):
        a, ref, b = case["wobble_at"]
        L.append("The device does not begin every message at the same time: the first change came %d to %d cycles after "
                 "the start, depending on the message (time it takes to prepare, it seems). The recordings were laid on "
                 "each other by their first change, and the program always takes %d cycles." % (a, b, ref))
    if notes.get("skew"):
        L.append("Pins that the device changes in the same cycle are written one after the other, up to %d cycles apart "
                 "(one thread of the chip writes one pin per slot)." % notes["skew"])
    if notes.get("start_late"):
        L.append("The program's first change comes %d cycles later after reset than the device's (its setup does "
                 "not fit in the time the device takes)." % notes["start_late"])
    if notes.get("gap_late"):
        L.append("The gap between messages is %d cycles longer than the device's." % notes["gap_late"])
    if case.get("origin") == "trigger":
        L.append("The recordings were triggered by the line, so the time from reset to the first change is not "
                 "known; the program puts every pad at its idle level at once and waits about %d cycles." % TRIGGER_LEAD)
    if model.tol:
        L.append("The recordings do not agree to the cycle among themselves (changes of one place lie up to %d cycles "
                 "from its middle), so the program was accepted with every change within %d cycles of each recording."
                 % (model.tol, notes.get("limit", 0)))
    return "\n".join(L) + "\n"


DEBUG = []


def dump(nodes, ind=0):
    for nd in nodes:
        if nd["k"] == "loop":
            print("%s loop x%d period %d first %d" % ("  " * ind, nd["n"], nd["period"], nd["t"]))
            dump(nd["body"], ind + 1)
        elif nd["k"] == "w":
            print("%s %6d  %s" % ("  " * ind, nd["t"], nd["text"]))
        else:
            print("%s         %s  [%d]" % ("  " * ind, nd["text"].replace("\n", " / "), nd["slots"]))


def emit_loop_core(E, nd, body, r, P, depth):
    if depth >= len(COUNTERS):
        raise Late("loops nested deeper than %d" % len(COUNTERS))
    E.maxdepth = max(E.maxdepth, depth + 1)
    rc = COUNTERS[depth]
    lead = lead_slots(body)
    t_lf = first_time(body) - RIG_OFF + E.shift - 2 * lead
    dry = E.fork()
    dry.now = t_lf
    emit_nodes(dry, body, depth + 1)
    E.maxdepth = max(E.maxdepth, dry.maxdepth)
    U = (dry.now - t_lf) // 2
    dj = 1 if dry.words + 3 <= 15 else 2
    wrap = P // 2 - U - dj
    if wrap < 0:
        e = Late("a repeating stretch of %d cycles needs %d slots of work and has %d" % (P, U + dj, P // 2))
        e.unroll = nd
        raise e
    E.put("ldi %s, %d" % (rc, r) if r <= 255 else "ldw %s, %d" % (rc, r))
    avail = (t_lf - E.now) // 2
    if t_lf < E.now:
        raise Late("%d slot(s) short before a repeating stretch at cycle %d" % ((E.now - t_lf) // 2, first_time(body)))
    top, lf = E.label(), E.label()
    if avail >= wrap:
        a, b = wrap, 0
        E.pad(avail - wrap)
        E.mark(top)
        E.pad(a)
    elif avail >= 1:
        a, b = wrap, 0
        E.pad(avail - 1)
        E.put("bra %s" % lf)
        E.mark(top)
        E.put("\n".join(pad_code(a)), 0)
    else:
        a, b = 0, wrap
        E.mark(top)
    E.mark(lf)
    emit_nodes(E, body, depth + 1)
    E.pad(b)
    if dj == 1:
        E.put("djnz %s, %s" % (rc, top))
    else:
        E.put("djnz %s, {K}\nbra {X}\n{K}: jmp %s\n{X}:" % (rc, top), 2)
    E.now = t_lf + r * P - 2 * a


def emit_fixing(case, init_nodes, frame_nodes, gap, header, shift, idle_nodes=None):
    """emit_program, and where a loop's bookkeeping does not fit, with that
    loop's first or last round written out straight."""
    for _ in range(80):
        try:
            return emit_program(case, init_nodes, frame_nodes, gap, header, shift, idle_nodes)
        except Late as e:
            done = False
            u = getattr(e, "unroll", None)
            if u is not None and not u.get("unroll") and u["n"] * sum(node_words(x) for x in u["body"]) <= 200:
                u["unroll"] = True
                done = True
            for c in getattr(e, "culprits", []):
                if done:
                    break
                for flag in ("peel_first", "peel_last"):
                    if not c.get(flag) and not c.get("unroll"):
                        c[flag] = True
                        done = True
                        break
            if not done:
                raise
    raise Late("no arrangement of the loops fits")


def cluster_bounds(singles, ch, jitter):
    """The cycles at which channel ch changes in any recording, with
    changes at most `jitter` cycles apart taken as one place when no
    recording changes twice there. Returns (representative cycles,
    {cycle: index}, widest spread)."""
    times = {}
    for k, r in enumerate(singles):
        for t, _ in r.edges[ch]:
            times.setdefault(t, set()).add(k)
    clusters = []
    for t in sorted(times):
        if clusters and jitter and t - clusters[-1][0] <= jitter:
            have = set()
            for x in clusters[-1]:
                have |= times[x]
            if not have & times[t]:
                clusters[-1].append(t)
                continue
        clusters.append([t])
    rep = []
    for c in clusters:
        n = sum(len(times[x]) for x in c)
        top = max(c, key=lambda x: (len(times[x]), -x))
        if 2 * len(times[top]) > n:
            rep.append(top)                     # one time most of the time
        else:
            allt = sorted(x for x in c for _ in times[x])
            rep.append(allt[len(allt) // 2])    # a source on its own clock: the middle
    where = dict((t, i) for i, c in enumerate(clusters) for t in c)
    spread = max([max(abs(t - rep[i]) for t in c) for i, c in enumerate(clusters)] or [0])
    return rep, where, spread


def _mode(xs):
    return max(sorted(set(xs)), key=xs.count)


def additive_lengths(tau, msgs):
    """A time that takes several values: is it a fixed time plus one fixed
    amount for every message bit that is set (a pulse whose length counts
    a number)? The amounts are read off the recordings that differ from the
    first in one bit. Returns (time with nothing added, [(bit, amount)]),
    an amount below zero meaning it is added when the bit is 0."""
    base = msgs[0]
    nb = 8 * len(base)
    mb0 = msg_bits(base)
    c = {}
    for r, m in enumerate(msgs):
        d = msg_bits(m) ^ mb0
        if d and d & (d - 1) == 0:
            k = d.bit_length() - 1
            x = tau[r] - tau[0]
            if abs(x) > JITTER:
                c[k] = x if not (mb0 >> k) & 1 else -x
    if not c or len(c) > 16:
        return None
    for r, m in enumerate(msgs):
        mb = msg_bits(m)
        want = tau[0] + sum(x * (((mb >> k) & 1) - ((mb0 >> k) & 1)) for k, x in c.items())
        if abs(want - tau[r]) > JITTER:
            return None
    t = tau[0] - sum(abs(x) for k, x in c.items() if ((mb0 >> k) & 1) ^ (1 if x < 0 else 0))
    parts = sorted(c.items())
    ks = [k for k, _ in parts]
    if any(x % 2 for _, x in parts) or len(set(k >> 3 for k in ks)) != 1:
        return None
    return t, parts


def model_variants(case, singles, aff):
    """The ways to read the recordings, most exact first; each is a function
    that builds a model or declines."""
    seqs = [[(c, v) for _, c, v in merged(r)] for r in singles]
    out = []
    idles = list(singles[0].init)
    if any(find_carrier(singles, ch, idles[ch]) for ch in range(len(case["pads"]))):
        out.append(("lengths carry the data, trains of equal pulses taken as one symbol",
                    lambda: build_bursts(case, singles, aff)))
    # a source on its own clock wobbles more: up to a quarter of the shortest pulse (at most 32 cycles)
    gaps = [e[i + 1][0] - e[i][0] for r in singles for e in r.edges for i in range(len(e) - 1)]
    wide = min(32, min(gaps or [0]) // 4)
    same = all(s == seqs[0] for s in seqs)
    if same:
        times = [[t for t, _, _ in merged(r)] for r in singles]
        if any(t != times[0] for t in times):
            out.append(("lengths carry the data", lambda: build_dur(case, singles, aff)))
    out.append(("levels carry the data", lambda: build_grid(case, singles, aff)))
    out.append(("levels carry the data, changes up to %d cycles apart taken as one" % GRID_JITTER,
                lambda: build_grid(case, singles, aff, GRID_JITTER)))
    if wide > GRID_JITTER:
        out.append(("levels carry the data, changes up to %d cycles apart taken as one" % wide,
                    lambda: build_grid(case, singles, aff, wide)))
        if same:
            out.append(("lengths carry the data, lengths up to %d cycles apart taken as one" % wide,
                        lambda: build_dur(case, singles, aff, wide)))
    for last in (True, False) if _stuff_find(case, singles, aff) else ():
        for jit in (0, GRID_JITTER):
            out.append(("levels carry the data, bits that are not data put in after a run of equal bits%s%s" % (
                "" if last else " but not after the last", ", changes up to %d cycles apart taken as one" % jit if jit else ""),
                lambda last=last, jit=jit: build_stuffed(case, singles, aff, jit, last)))
    for w in (1, 2):
        for tail in (True, False):
            out.append(("%s picks one of %d fixed pieces of wave%s" % (
                "each bit" if w == 1 else "each pair of bits", 1 << w, "" if tail else ", the last within a fixed time"),
                lambda w=w, tail=tail: build_shapes(case, singles, w, tail)))
    return out


def as_toggles(model):
    """The same model with every fixed change on a channel that is read as
    transitions made a toggle: after a message that leaves the line the
    other way up, the next one is sent upside down."""
    changed = False
    for e in model.events:
        if e["w"] == "c" and model.domains[e["ch"]] == "T":
            e["w"] = "Tc"
            e["v"] = None
            changed = True
    return changed


def pad_name(p):
    return "uio[%d]" % p if p < 8 else "uo[%d]" % (p - 16)


def fmt_time(cycles, clk):
    s = cycles / float(clk)
    if s >= 1e-3:
        return "%d cycles (%.3g ms)" % (cycles, s * 1e3)
    return "%d cycles (%.3g us)" % (cycles, s * 1e6)


def _event_words(e, pads, rel, clk):
    """One change of the model in words; rel: its time after the start of its bit."""
    p = pad_name(pads[e["ch"]])
    at = "+%d" % rel
    if e["w"] == "S":
        return "%s: %s" % (at, shape_words(e, pads))
    if e["w"] == "U":
        return "%s: a stuffed bit follows if the rule asks for one" % at
    if e["dsite"] is not None:
        s = e["dsite"]
        which = ("1" if not s.inv else "0") if s.fbit is None else "set"
        at = "+%d, or +%d when the bit is %s" % (rel, rel + e["extra"], which)
    if e["w"] == "B":
        n = "%d" % e["n"] if e.get("csite") is None else "%d or, when the bit is %s, %d" % (
            e["n"], "0" if e["csite"].inv else "1", e["n"] + e["dn"])
        return "%s: %s sends %s pulses %s for %d cycles, one every %d cycles (%.6g Hz)" % (
            at, p, n, "high" if e["v"] else "low", e["W"], e["P"], clk / float(e["P"]))
    if e["w"] == "c":
        return "%s: %s goes %s" % (at, p, "high" if e["v"] else "low")
    if e["w"] == "Tc":
        return "%s: %s changes" % (at, p)
    s = e["site"]
    if s.win is not None:
        return "%s: %s %s" % (at, p, _win_words(s, e["w"]))
    if e["w"] == "L":
        return "%s: %s takes the bit%s" % (at, p, " inverted" if s.inv else "")
    return "%s: %s changes when the bit is %s" % (at, p, "0" if s.inv else "1")


def _unit_words(u):
    if u.src[0] == "m":
        what = "message byte %d" % u.src[1]
        width = 8
    else:
        what = "check field %d" % u.src[1]["index"]
        width = u.src[1]["width"]
    b = u.bits
    if len(b) == 1:
        order = "bit %d" % b[0]
    else:
        order = "bits %d to %d" % (b[0], b[-1])
        if len(b) == width:
            order += " (%s significant first)" % ("least" if b[0] < b[-1] else "most")
    return "%s, %s" % (what, order)


def find_carrier(singles, ch, idle):
    """A train of equal pulses on channel ch (a carrier): (width, period)
    in cycles, or None."""
    pairs = {}
    total = 0
    for r in singles:
        e = r.edges[ch]
        if e and e[0][1] == idle:
            return None
        for i in range(0, len(e) - 2, 2):
            k = (e[i + 1][0] - e[i][0], e[i + 2][0] - e[i][0])
            pairs[k] = pairs.get(k, 0) + 1
        total += len(e) // 2
    if not pairs:
        return None
    best = max(sorted(pairs), key=lambda k: pairs[k])
    W, P = best
    near = sum(c for (w, p), c in pairs.items() if abs(w - W) <= JITTER and abs(p - P) <= JITTER)
    if near < 16 or 2 * near < total or P - W < 6 or W < 2 or P % 2:
        return None
    return W, P


def burst_tokens(rec, carriers, idles):
    """A recording as tokens in time order: (t, channel, 'B', pulses) for a
    run of carrier pulses, (t, channel, 'E', level) for any other change."""
    out = []
    for ch, e in enumerate(rec.edges):
        car = carriers[ch]
        i = 0
        while i < len(e):
            if car and e[i][1] != idles[ch] and i + 1 < len(e) and abs(e[i + 1][0] - e[i][0] - car[0]) <= JITTER:
                n = 1
                j = i
                while (j + 3 < len(e) and abs(e[j + 2][0] - e[j][0] - car[1]) <= JITTER
                       and abs(e[j + 3][0] - e[j + 2][0] - car[0]) <= JITTER):
                    n += 1
                    j += 2
                out.append((e[i][0], ch, "B", n))
                i = j + 2
            else:
                out.append((e[i][0], ch, "E", e[i][1]))
                i += 1
    out.sort()
    return out


def build_bursts(case, singles, aff):
    """Lengths carry the data and one pin sends trains of equal pulses (a
    carrier): a train is one symbol whose number of pulses, and the time
    before it, may each take two values chosen by a message bit."""
    idles = list(singles[0].init)
    carriers = [find_carrier(singles, ch, idles[ch]) for ch in range(len(case["pads"]))]
    if not any(carriers):
        raise Decline("no pin sends trains of equal pulses")
    seqs = [burst_tokens(r, carriers, idles) for r in singles]
    shape = [(c, k) if k == "B" else (c, k, x) for _, c, k, x in seqs[0]]
    for s in seqs:
        if [(c, k) if k == "B" else (c, k, x) for _, c, k, x in s] != shape:
            raise Decline("the recordings do not show the same sequence of pulse trains and changes")
    n = len(shape)
    R = len(seqs)
    behind = [0] * R
    events = []
    tol = JITTER
    for i in range(n):
        ch, kind = seqs[0][i][1], seqs[0][i][2]
        tau = [s[i][0] - behind[r] for r, s in enumerate(seqs)]
        lo, hi = min(tau), max(tau)
        e = dict(ch=ch, w="c", v=seqs[0][i][3], site=None, dsite=None, csite=None, extra=0)
        if hi - lo <= JITTER:
            e["t"] = _mode(tau)
        else:
            mid = (lo + hi) / 2.0
            short = [d for d in tau if d < mid]
            long_ = [d for d in tau if d >= mid]
            if max(short) - min(short) > JITTER or max(long_) - min(long_) > JITTER:
                raise Decline("pulse train or change %d comes at more than two different times after the one before it: "
                              "symbols with more than two lengths are not modelled" % i)
            e["t"] = _mode(short)
            extra = _mode(long_) - e["t"]

            def distinct(x):
                return len(set(behind[r] + (x if tau[r] >= mid else 0) for r in range(R)))

            extra = min((extra, extra - 2, extra + 2), key=lambda x: (distinct(x), abs(x - extra)))
            vec = 0
            for r, d in enumerate(tau):
                if d >= mid:
                    vec |= 1 << r
                    behind[r] += extra
            e["dsite"] = Site("D", aff.solve(vec), vec)
            e["extra"] = extra
        if kind == "B":
            W, P = carriers[ch]
            ns = sorted(set(s[i][3] for s in seqs))
            if len(ns) > 2:
                raise Decline("a pulse train has more than two different lengths (%s ... pulses)" % ns[:5])
            e.update(w="B", v=1 - idles[ch], n=ns[0], dn=0, W=W, P=P)
            if len(ns) == 2:
                vec = 0
                for r, s in enumerate(seqs):
                    if s[i][3] == ns[1]:
                        vec |= 1 << r
                        behind[r] += (ns[1] - ns[0]) * P
                e["csite"] = Site("D", aff.solve(vec), vec)
                e["dn"] = ns[1] - ns[0]
        events.append(e)
    m = Model()
    m.kind = "D"
    m.events = events
    m.domains = ["L"] * len(case["pads"])
    m.init = idles
    m.tol = tol
    m.carriers = carriers
    return m


def burst_node(e, pad, t, count_code):
    """A train of equal pulses as one timed operation: r7 counts the pulses."""
    P2, W2 = e["P"] // 2, e["W"] // 2
    on, off = ("set", "clr") if e["v"] else ("clr", "set")
    if W2 < 1 or P2 - W2 < 2:
        raise Decline("the pulses of a train are too close together for a loop (%d of %d cycles)" % (e["W"], e["P"]))
    body = (["{T}: %s %d" % (on, pad)] + [x.replace("{", "{a") for x in pad_code(W2 - 1)] + ["%s %d" % (off, pad)]
            + [x.replace("{", "{b") for x in pad_code(P2 - W2 - 2)] + ["djnz r7, {T}"])
    text = "\n".join(count_code + body)
    lead = count_words("\n".join(count_code))
    return dict(k="w", t=t, text=text, words=count_words(text), lead=lead, slots=lead + e["n"] * P2)


def _close(a, b, snap):
    """Two nodes that do the same: are their inner times the same to
    within `snap` cycles?"""
    if a["k"] != "loop":
        return True
    if abs(a["period"] - b["period"]) > snap:
        return False
    ta, tb = a["t"], b["t"]
    for x, y in zip(a["body"], b["body"]):
        if x.get("t") is not None and abs((x["t"] - ta) - (y["t"] - tb)) > snap:
            return False
        if not _close(x, y, snap):
            return False
    return True

# ---------------------------------------------------------------- codes with memory: a change that depends on two bits in a row

def _obs(s):
    """What the recordings show at a site, one bit per recording."""
    return s.win["vec"] if s.win is not None else s.vec


def _stream_bits(model):
    """The bits of a grid model in the order they are sent: each a run of
    sites that follow the same expression of the message bits."""
    bits = []
    for i, e in enumerate(model.events):
        s = e["site"]
        if s is None or s.win is not None or s.expr is None or not weight(s.expr):
            continue
        m = s.expr >> 1
        if bits and bits[-1]["mask"] == m:
            bits[-1]["last"] = i
            continue
        bits.append(dict(mask=m, ref=s, vec=s.vec, t=e["t"], first=i, last=i))
    return bits


def _table2(W, x, y, full):
    """W as a function of x and y where the recordings allow: {(x, y): W}
    for the combinations that occur, None if W is no function of the two."""
    tab = {}
    for a in (0, 1):
        for b in (0, 1):
            m = (x if a else x ^ full) & (y if b else y ^ full)
            if not m:
                continue
            w = W & m
            if w and w != m:
                return None
            tab[(a, b)] = 1 if w else 0
    return tab


def _apply2(tab, x, y, full):
    out = 0
    for (a, b), v in tab.items():
        if v:
            out |= (x if a else x ^ full) & (y if b else y ^ full)
    return out


def _make_window(s, p, c, tab):
    """Site s is read as a function of the bit before (stream bit p) and
    the bit it belongs to (c); for grouping it then counts as a place of
    c, with c's expression."""
    s.win = dict(p=p["ref"], c=c["ref"], tab=dict(tab), vec=s.vec)
    s.expr, s.vec = c["ref"].expr, c["ref"].vec


def _levels_before(model, ch, t, full):
    """The level of a channel just before time t, one bit per recording."""
    lv = full if model.init[ch] else 0
    for e in model.events:
        if e["ch"] != ch or e["t"] >= t:
            continue
        if e["w"] == "c":
            lv = full if e["v"] else 0
        elif e["w"] == "L":
            lv = _obs(e["site"])
        elif e["w"] == "Tc":
            lv ^= full
        elif e["w"] == "T":
            lv ^= _obs(e["site"])
    return lv


def fit_windows(model, R):
    """Codes with memory. A change that no affine function of the message
    explains is tried as a function of two bits sent one after the other
    (the bit it belongs to and the bit before): a truth table read off the
    recordings. Where the same place of every other bit carries such a
    table and a pair of bits never took one of its four combinations in
    the recordings, that pair's place is read with the same table (the
    recordings alone would allow a simpler, wrong rule there)."""
    if model.kind != "G":
        return
    full = (1 << R) - 1
    ev = model.events
    todo = [(i, e) for i, e in enumerate(ev) if e["site"] is not None and e["site"].expr is None
            and e["site"].win is None and e["site"].role in ("L", "T")]
    if not todo:
        return
    bits = _stream_bits(model)
    members = {}
    for i, e in todo:
        s = e["site"]
        idx = next((k for k, b in enumerate(bits) if b["last"] > i), len(bits))
        for a, b in ((idx - 1, idx), (idx - 2, idx - 1)):
            if a < 0 or b >= len(bits) or (b == idx - 1 and idx < len(bits) and bits[idx]["first"] < i):
                continue
            tab = _table2(s.vec, bits[a]["vec"], bits[b]["vec"], full)
            if tab is None or len(tab) < 4:
                continue
            key = (e["ch"], s.role, e["t"] - bits[b]["t"], bits[b]["t"] - bits[a]["t"])
            members.setdefault(key, []).append((e, tuple(sorted(tab.items()))))
            _make_window(s, bits[a], bits[b], tab)
            break
    # the same place of the other bits: the bits whose changes were read this way stand one bit
    # time apart; that row of bits is followed as far as it goes, and every pair in it is read
    # with the same table
    where = dict((id(e["site"]), e) for e in ev if e["site"] is not None)
    for key in sorted(members, key=lambda k: -len(members[k])):
        ch, role, dt, sp = key
        tabs = set(t for _, t in members[key])
        mem = [e for e, _ in members[key] if e["site"].win is not None]
        if len(tabs) != 1 or len(mem) < 2 or sp <= 0:
            continue
        tab = dict(members[key][0][1])
        refs = [where[id(r)] for e in mem for r in (e["site"].win["p"], e["site"].win["c"])]
        rch, rrole = refs[0]["ch"], refs[0]["site"].role
        if any(r["ch"] != rch or r["site"].role != rrole for r in refs):
            continue
        row = dict((r["t"], r) for r in refs)
        plain = dict((e["t"], e) for e in ev if e["ch"] == rch and e["site"] is not None and e["site"].win is None
                     and e["site"].role == rrole and e["site"].expr is not None and weight(e["site"].expr))
        grew = True
        while grew:
            grew = False
            for t in list(row):
                for t2 in (t - sp, t + sp):
                    if t2 not in row and t2 in plain:
                        row[t2] = plain[t2]
                        grew = True
        # what follows such a place on the same pin, when it is always the same fixed change
        follow = set()
        for e0 in mem:
            nx = next((x for x in ev if x["ch"] == ch and x["t"] > e0["t"]), None)
            follow.add((nx["t"] - e0["t"], nx["v"]) if nx is not None and nx["w"] == "c" else None)
        follow = follow.pop() if len(follow) == 1 else None
        plan = []
        uniform = True
        for t0 in sorted(row):
            if t0 + sp not in row:
                continue
            pa = dict(ref=row[t0]["site"], vec=row[t0]["site"].vec)
            pb = dict(ref=row[t0 + sp]["site"], vec=row[t0 + sp]["site"].vec)
            t = t0 + sp + dt
            short = len(_table2(0, pa["vec"], pb["vec"], full)) < 4
            want = _apply2(tab, pa["vec"], pb["vec"], full)
            # the place itself may sit a few cycles off (the device's own work between bytes)
            near = sorted((abs(x["t"] - t), k) for k, x in enumerate(ev) if x["ch"] == ch and abs(x["t"] - t) <= sp // 8
                          and (x["t"] == t or (x["site"] is not None and x["site"].role == role and x is not row.get(x["t"]))))
            e1 = ev[near[0][1]] if near else None
            if e1 is None:
                if want == (0 if role == "T" else _levels_before(model, ch, t, full)) and short:
                    plan.append(("new", t, pa, pb))
                elif not short:
                    uniform = False
            elif e1["site"] is not None:
                s1 = e1["site"]
                if s1.role == role and _obs(s1) == want:
                    if s1.win is None and not short:
                        uniform = False         # an affine place that happens to agree: not this code
                    elif s1.win is None or s1.win["p"] is not pa["ref"] or s1.win["c"] is not pb["ref"] or s1.win["tab"] != tab:
                        plan.append(("site", e1, pa, pb))
                elif not short:
                    uniform = False
            elif short and ((role == "T" and e1["w"] == "Tc" and want == full)
                            or (role == "L" and e1["w"] == "c" and want == (full if e1["v"] else 0))):
                plan.append(("fixed", e1, pa, pb))
            elif not short:
                uniform = False
        if not uniform:
            continue
        for what, x, pa, pb in plan:
            want = _apply2(tab, pa["vec"], pb["vec"], full)
            if what == "site":
                x["site"].vec = _obs(x["site"])
                _make_window(x["site"], pa, pb, tab)
                continue
            s1 = Site(role, None, want)
            _make_window(s1, pa, pb, tab)
            if what == "fixed":
                x.update(w=role, v=None, site=s1)
                continue
            ev.append(dict(t=x, ch=ch, w=role, v=None, site=s1, dsite=None, extra=0))
            if follow is not None and not any(y["ch"] == ch and x < y["t"] <= x + follow[0] for y in ev):
                ev.append(dict(t=x + follow[0], ch=ch, w="c", v=follow[1], site=None, dsite=None, extra=0))
        ev.sort(key=lambda e: (e["t"], e["ch"]))


def win_start(hs, hreg, u, chain, i):
    """linearise, when a unit's register is loaded: if the unit's first bit
    has a change that depends on the bit before, that bit (the last of the
    unit sent before) is copied to the history register first."""
    need = next((s for s in u.groups[0] if s.win is not None), None)
    if need is not None:
        p = need.win["p"]
        pu = p.unit
        if pu is None or pu is u or not pu.started or hs["owner"].get(pu.reg) is not pu or pu.gi != p.gi or pu.shifted:
            raise Late("a change depends on the bit before it, and that bit is no longer in a register")
        chain("mov %s, %s" % (hreg, pu.reg), (hreg, pu.reg), max(pu.ready, pu.last_site + 1), i)
        hs["pol"], hs["src"] = pu.pol, (pu, pu.gi)
    hs["owner"][u.reg] = u


def win_keep(hs, hreg, u, s):
    """linearise, when a unit goes on to its next bit: the instruction that
    keeps the bit just sent, if a change of the next bit depends on it."""
    if s.gi != u.gi + 1 or not any(x.win is not None for x in u.groups[s.gi]):
        return ""
    hs["pol"], hs["src"] = u.pol, (u, u.gi)
    return "mov %s, %s\n" % (hreg, u.reg)


def win_node(hs, hreg, e, u, pad, rl):
    """The timed write of a change that depends on two bits: the bit
    before is in bit 0 of the history register, the bit itself in bit 0 of
    the unit's register; the table is computed with AND and XOR in the
    slots before the write. rl: the register that holds the pin's level
    when the change is a transition, None when it is the level itself."""
    s = e["site"]
    w = s.win
    if w is None:
        return None
    p, c = w["p"], w["c"]
    if hs.get("src") != (p.unit, p.gi) or c.unit is not u:
        raise Late("a change depends on the bit before it, and that bit was not kept")
    xi, yi = hs["pol"] ^ p.inv, u.pol ^ c.inv
    g = lambda a, b: w["tab"][(a ^ xi, b ^ yi)]
    c0 = g(0, 0)
    a1, b1 = g(1, 0) ^ c0, g(0, 1) ^ c0
    d = g(1, 1) ^ a1 ^ b1 ^ c0
    if d:
        code = ["mov r7, %s" % hreg, "and r7, %s" % u.reg] + (["xor r7, %s" % hreg] if a1 else []) + (["xor r7, %s" % u.reg] if b1 else [])
    elif a1:
        code = ["mov r7, %s" % hreg] + (["xor r7, %s" % u.reg] if b1 else [])
    elif b1:
        code = ["mov r7, %s" % u.reg]
    else:
        code = ["ldi r7, 0"]
    if c0:
        code.append("xori r7, 1")
    if rl is None:
        code.append("outr %d, r7" % pad)
    else:
        code += ["xor %s, r7" % rl, "outr %d, %s" % (pad, rl)]
    return dict(k="w", t=e["t"], text="\n".join(code), words=len(code), lead=len(code) - 1, slots=len(code))


def _win_words(s, role):
    w = s.win
    on = sorted((a ^ w["p"].inv, b ^ w["c"].inv) for (a, b), v in w["tab"].items() if v)
    both = w["p"].fbit is None and w["c"].fbit is None and w["p"].k is not None and w["c"].k is not None
    what = "the bit before and the bit are" if both else "the bit sent before and this one (as sent) are"
    return "%s when %s %s" % ("changes" if role == "T" else "is high", what,
                              " or ".join("%d, %d" % ab for ab in on) or "never")


# ---------------------------------------------------------------- shapes: a bit or a pair of bits picks one of several fixed pieces of wave

SHAPE_BITS = 3           # at most this many bits pick a shape together (8 shapes)


def _diff(B, F, moved=True):
    """Two recordings whose messages differ in one bit: (changes they have
    in common at the start, changes in common at the end, cycles by which
    the end comes later in F); None when they are the same. moved: the
    end may be the same changes at another time."""
    n = min(len(B), len(F))
    P = 0
    while P < n and B[P] == F[P]:
        P += 1
    if P == len(B) == len(F):
        return None
    delta = F[-1][0] - B[-1][0] if n and moved else 0
    S = 0
    while S < n - P and B[-1 - S][1:] == F[-1 - S][1:] and F[-1 - S][0] - B[-1 - S][0] == delta:
        S += 1
    return P, S, delta if S else 0


def _shape_parse(B, regs, seq, mb):
    """Reads one recording with the regions known so far. ("ok",), or
    ("bad", region, change) where it is not what the regions say, or
    ("new", region, changes of the unknown shape, its extra time) when
    exactly its shape in one region is not known yet, or ("wait",)."""
    pos, shift, prev = 0, 0, 0
    for j, reg in enumerate(regs):
        for b in B[prev:reg["lo"]]:
            if pos >= len(seq) or seq[pos] != (b[0] + shift, b[1], b[2]):
                return ("bad", j, pos)
            pos += 1
        prev = reg["hi"]
        key = tuple((mb >> k) & 1 for k in reg["bits"])
        if key not in reg["var"]:
            tail, sh = [], 0
            for r2 in regs[j + 1:]:
                tail += [(b[0] + sh, b[1], b[2]) for b in B[prev:r2["lo"]]]
                prev = r2["hi"]
                k2 = tuple((mb >> k) & 1 for k in r2["bits"])
                if k2 not in r2["var"]:
                    return ("wait",)
                tail += [(r2["X"] + sh + dt, ch, v) for dt, ch, v in r2["var"][k2][0]]
                sh += r2["var"][k2][1]
            tail += [(b[0] + sh, b[1], b[2]) for b in B[prev:]]
            n = len(tail)
            if n > len(seq) - pos:
                return ("bad", j, pos)
            off = seq[-1][0] - tail[-1][0] if n else shift
            if any(seq[len(seq) - n + i] != (t + off, ch, v) for i, (t, ch, v) in enumerate(tail)):
                return ("bad", j, pos)
            return ("new", j, key, [(t - reg["X"] - shift, ch, v) for t, ch, v in seq[pos:len(seq) - n]], off - shift)
        for dt, ch, v in reg["var"][key][0]:
            if pos >= len(seq) or seq[pos] != (reg["X"] + shift + dt, ch, v):
                return ("bad", j, pos)
            pos += 1
        shift += reg["var"][key][1]
    for b in B[prev:]:
        if pos >= len(seq) or seq[pos] != (b[0] + shift, b[1], b[2]):
            return ("bad", len(regs), pos)
        pos += 1
    return ("ok",) if pos == len(seq) else ("bad", len(regs), pos)


def _shape_canon(var, keys=None):
    """The shapes of a region with the changes all of them share at the
    start and at the end taken off, times counted from the earliest change
    left and extra times from the shortest: (table, changes taken off at
    the start, at the end, cycles the times were moved, the shortest's
    extra time)."""
    keys = sorted(var if keys is None else keys)
    ed = dict((k, list(var[k][0])) for k in keys)
    dl = dict((k, var[k][1]) for k in keys)
    a = b = 0
    while all(ed[k] for k in keys) and len(set(ed[k][0] for k in keys)) == 1:
        for k in keys:
            ed[k].pop(0)
        a += 1
    while all(ed[k] for k in keys) and len(set((ed[k][-1][0] - dl[k],) + ed[k][-1][1:] for k in keys)) == 1:
        for k in keys:
            ed[k].pop()
        b += 1
    t0 = min([e[0][0] for e in ed.values() if e] or [0])
    d0 = min(dl.values())
    return dict((k, (tuple((dt - t0, ch, v) for dt, ch, v in ed[k]), dl[k] - d0)) for k in keys), a, b, t0, d0


def build_shapes(case, singles, w, tail=True):
    """A bit (w = 1) or w bits of a byte pick one of several fixed pieces of
    wave, which may have different numbers of changes and different
    lengths. tail: whether the last piece of a message may make the
    message longer (True), or only looks different within the same time
    (False); recordings of one message cannot tell, those of several can.
    The recording with the most one-bit neighbours is the base;
    each neighbour shows where its bit acts (a region of the base's
    changes) and what stands there instead; bits whose regions overlap,
    and with w > 1 the bits of one group of w, act together. Shapes for
    combinations that no neighbour shows are read off the other
    recordings, or taken from the regions that have them all when the
    shapes are the same there. Every recording must then be what the
    regions say."""
    R = len(singles)
    nb = 8 * len(singles[0].msgs[0])
    mbs = [msg_bits(r.msgs[0]) for r in singles]
    seqs = [merged(r) for r in singles]
    index = {}
    for r, mb in enumerate(mbs):
        index.setdefault(mb, r)
    b0 = max(range(R), key=lambda r: (sum(1 for k in range(nb) if mbs[r] ^ (1 << k) in index), -r))
    B, mb0 = seqs[b0], mbs[b0]
    flips = {}
    for k in range(nb):
        r = index.get(mb0 ^ (1 << k))
        if r is not None:
            d = _diff(B, seqs[r])
            if d is not None:
                flips[k] = d + (seqs[r],)
    if not flips:
        raise Decline("no recording differs from another in one message bit only and in its wave")
    # the bits that act last: nothing after them has to keep its place, so a last piece that ends
    # later may make the message longer or may only look different within the same time
    end = max(len(B) - d[1] for d in flips.values())
    last = [k for k, d in flips.items() if len(B) - d[1] == end]
    doubt = None
    if not tail:
        if not any(flips[k][2] for k in last):
            raise Decline("the last piece of a message has the same length whatever it is: read that way already")
        try:
            doubt = build_shapes(case, singles, w, True).tail_doubt
        except Decline:
            pass                    # the other reading does not hold at all: nothing to doubt
        for k in last:
            flips[k] = _diff(B, flips[k][3], False) + (flips[k][3],)
    regs = {}
    for k in sorted(flips):
        P, S, delta, F = flips[k]
        g = regs.setdefault(k // w, dict(bits=[], lo=P, hi=len(B) - S))
        g["bits"].append(k)
        g["lo"], g["hi"] = min(g["lo"], P), max(g["hi"], len(B) - S)
    regs = sorted(regs.values(), key=lambda g: (g["lo"], g["hi"], g["bits"]))
    j = 0
    while j + 1 < len(regs):
        a, b = regs[j], regs[j + 1]
        if b["lo"] < a["hi"] or a["lo"] == a["hi"] == b["lo"] == b["hi"]:
            a["bits"] = sorted(a["bits"] + b["bits"])
            a["hi"] = max(a["hi"], b["hi"])
            del regs[j + 1]
            j = max(j - 1, 0)
        else:
            j += 1
    if any(len(g["bits"]) > SHAPE_BITS for g in regs):
        g = max(regs, key=lambda g: len(g["bits"]))
        raise Decline("%d message bits act on the same stretch of the wave (from change %d on): more than %d bits that "
                      "pick a shape together are not modelled" % (len(g["bits"]), g["lo"], SHAPE_BITS))
    for g in regs:
        g["X"] = B[g["lo"] - 1][0] if g["lo"] else 0
        base = tuple((mb0 >> k) & 1 for k in g["bits"])
        g["base"] = base
        g["var"] = {base: ([(t - g["X"], ch, v) for t, ch, v in B[g["lo"]:g["hi"]]], 0)}
        for n, k in enumerate(g["bits"]):
            P, S, delta, F = flips[k]
            key = base[:n] + (1 - base[n],) + base[n + 1:]
            g["var"][key] = ([(t - g["X"], ch, v) for t, ch, v in F[g["lo"]:len(F) - (len(B) - g["hi"])]], delta)
    # the shapes no neighbour shows
    bad = None
    for _ in range(4 * len(regs) + 4):
        grew = False
        bad = None
        for r in range(R):
            got = _shape_parse(B, regs, seqs[r], mbs[r])
            if got[0] == "new":
                regs[got[1]]["var"][got[2]] = (got[3], got[4])
                grew = True
            elif got[0] == "bad":
                bad = (r,) + got[1:]
        full = [g for g in regs if len(g["var"]) == 1 << len(g["bits"])]
        part = [g for g in regs if len(g["var"]) < 1 << len(g["bits"])]
        if not grew and full and part and bad is None:
            # a region that shows every shape lends them to a region whose own shapes are the
            # same as far as they are known (all such regions must lend the same)
            tabs = [_shape_canon(g["var"])[0] for g in full]
            for g in part:
                k = regs.index(g)
                mine, _, _, t0, d0 = _shape_canon(g["var"])
                found = []
                for G in tabs:
                    if len(next(iter(G))) != len(g["bits"]):
                        continue
                    theirs, a, b, s0, e0 = _shape_canon(G, sorted(g["var"]))
                    lo, hi = g["lo"] - a, g["hi"] + b
                    if mine != theirs or lo < (regs[k - 1]["hi"] if k else 0) or hi > (regs[k + 1]["lo"] if k + 1 < len(regs) else len(B)):
                        continue
                    X = g["X"] + t0 - s0
                    db = G[g["base"]][1]
                    var = dict((key, ([(X - g["X"] + dt, ch, v) for dt, ch, v in ed], d - db)) for key, (ed, d) in G.items())
                    if [(g["X"] + dt, ch, v) for dt, ch, v in var[g["base"]][0]] != B[lo:hi]:
                        continue
                    if (lo, hi, var) not in found:
                        found.append((lo, hi, var))
                if len(found) == 1:
                    g.update(lo=found[0][0], hi=found[0][1], var=found[0][2])
                    grew = True
        if not grew:
            break
    if bad is not None:
        r, j, pos = bad
        raise Decline("the recording of message %s is not the base recording with the piece of each %s exchanged "
                      "(at its change %d)" % (bytes(singles[r].msgs[0]).hex(), "bit" if w == 1 else "group of %d bits" % w, pos))
    for r in range(R):
        if _shape_parse(B, regs, seqs[r], mbs[r])[0] != "ok":
            raise Decline("the recording of message %s needs shapes that the recordings do not show alone" % bytes(singles[r].msgs[0]).hex())
    notes = []
    for g in regs:
        missing = [key for key in _keys(len(g["bits"])) if key not in g["var"]]
        if not missing:
            continue
        peers = [h for h in regs if len(h["bits"]) == len(g["bits"])]
        # a value no place ever shows is one the messages do not take (given several places); at a
        # single place it may be chance
        if len(peers) < 2 or any(key in h["var"] for h in peers for key in missing):
            raise Decline("the bits %s never took the values %s together in a recording that shows what is sent then, "
                          "and the other places do not show it either" % (
                              ", ".join("%d of byte %d" % (k & 7, k >> 3) for k in g["bits"]),
                              " or ".join("".join(str(x) for x in key) for key in missing)))
        for key in missing:
            g["var"][key] = g["var"][g["base"]]
        notes.append("bits %s never took the values %s together in any recording; the program then sends what it sends "
                     "for %s" % (", ".join("%d of byte %d" % (k & 7, k >> 3) for k in g["bits"]),
                                 " or ".join("".join(str(x) for x in key) for key in missing), "".join(str(x) for x in g["base"])))
    # the timeline on which every shape is the shortest of its region
    events = []
    cum, prev = 0, 0
    order = {}
    for j, g in enumerate(regs):
        order.setdefault(g["bits"][0] >> 3, []).append(j)
    for j, g in enumerate(regs):
        events += [dict(t=t + cum, ch=ch, w="c", v=v, site=None, dsite=None, extra=0) for t, ch, v in B[prev:g["lo"]]]
        prev = g["hi"]
        dmin = min(d for _, d in g["var"].values())
        t0 = min([ed[0][0] for ed, _ in g["var"].values() if ed] or [4 * len(g["bits"]) + 4])
        if any(d % 2 for _, d in g["var"].values()) or any(dt % 2 for ed, _ in g["var"].values() for dt, _, _ in ed):
            raise Decline("the pieces of wave a bit picks differ by an odd number of cycles: not a whole number of slots")
        # the bits in the order of the byte's regions, so that they are one run of a register
        mine = order[g["bits"][0] >> 3]
        n = mine.index(j)
        other = regs[mine[n + 1]] if n + 1 < len(mine) else (regs[mine[n - 1]] if n else None)
        down = other is not None and ((other["bits"][0] < g["bits"][0]) == (n + 1 < len(mine)))
        bits = sorted(g["bits"], reverse=down)
        perm = [g["bits"].index(k) for k in bits]
        var = dict((tuple(key[x] for x in perm), (tuple((dt - t0, ch, v) for dt, ch, v in ed), d - dmin))
                   for key, (ed, d) in g["var"].items())
        sites = []
        for k in bits:
            vec = 0
            for r, mb in enumerate(mbs):
                vec |= ((mb >> k) & 1) << r
            sites.append(Site("S", 1 << (1 + k), vec))
        ch0 = next((ed[0][1] for ed, _ in var.values() if ed), 0)
        events.append(dict(t=g["X"] + cum + t0, ch=ch0, w="S", v=None, site=sites[0], rsites=sites[1:], dsite=None, extra=0, var=var))
        cum += dmin
        if tail and set(g["bits"]) & set(last) and len(set(d for _, d in var.values())) > 1:
            doubt = (bits, dict((key, d) for key, (_, d) in var.items()))
    events += [dict(t=t + cum, ch=ch, w="c", v=v, site=None, dsite=None, extra=0) for t, ch, v in B[prev:]]
    events.sort(key=lambda e: e["t"])
    m = Model()
    m.kind = "D"
    m.events = events
    m.domains = ["L"] * len(case["pads"])
    m.init = list(singles[0].init)
    m.tol = 0
    m.tail_doubt = doubt
    widths = sorted(set(len(g["bits"]) for g in regs))
    m.shapes = ("The wave is a row of fixed pieces. At %d places %s of the message %s one of %s pieces, which may have "
                "different numbers of pin changes and different lengths; what follows comes that much later.%s" % (
                    len(regs), " or ".join("%d bit%s" % (x, "" if x == 1 else "s") for x in widths),
                    "picks" if widths == [1] else "pick", " or ".join(str(1 << x) for x in widths),
                    "".join(" Not seen: %s." % x for x in notes)))
    return m


def _keys(n):
    return [tuple((x >> (n - 1 - i)) & 1 for i in range(n)) for x in range(1 << n)]


def shape_tail_check(model, multis):
    """Whether a longer last piece makes the message longer shows only where
    another message follows. If the recordings of several messages never
    follow two messages whose last pieces differ in that way, the two
    readings cannot be told apart and neither is taken."""
    doubt = getattr(model, "tail_doubt", None)
    if not doubt or not any(len(r.msgs) > 1 for r in multis):
        return
    bits, extras = doubt
    ends = set()
    for r in multis:
        for m in r.msgs[:-1]:
            mb = msg_bits(m)
            ends.add(extras.get(tuple((mb >> k) & 1 for k in bits)))
    if len(ends - {None}) < 2:
        raise Decline("the last piece of a message ends at different times in different messages, and no recording of "
                      "several messages follows two messages that differ there: whether the next message then starts "
                      "later cannot be told from the recordings")


def shape_predict(e, mb, msg, fields, lv, out, shift):
    """predict() for a shape event: applies the changes of the piece the
    message picks (to out when given) and returns its extra time."""
    key = tuple(site_value(s, mb, msg, fields) for s in [e["site"]] + e["rsites"])
    if key not in e["var"]:
        raise Decline("a message picks a piece of wave that no recording shows")
    ed, extra = e["var"][key]
    for dt, ch, v in ed:
        if v != lv[ch]:
            lv[ch] = v
            if out is not None:
                out.append((e["t"] + shift + dt, ch, v))
    return extra


def shape_node(e, u, pads, fields):
    """The timed code of a shape event: the bits are shifted out of the
    unit's register one by one, a branch on each; every leaf writes its
    piece of wave at exact slots and takes exactly its own time."""
    sites = [e["site"]] + e["rsites"]
    n = len(sites)
    if any(s.unit is not u or s.gi != sites[0].gi + k for k, s in enumerate(sites)):
        raise Late("the bits that pick a piece of wave together are not next to each other in one byte")
    if any(fd["wants_bit"](u) and fd["left"] > 0 for fd in fields):
        raise Late("a check field takes these bits one by one while they pick a piece of wave together")
    flip = [u.pol ^ sites[0].inv] + [u.base_inv ^ s.inv for s in sites[1:]]
    var = e["var"]
    tot = max([ed[-1][0] // 2 + 2 - extra // 2 for ed, extra in var.values() if ed] + [1])
    count = [0]

    def leaf(key, last):
        ed, extra = var[tuple(key)]
        count[0] += 1
        tag = "{s%d" % count[0]
        out, cur = [], 0
        for dt, ch, v in ed:
            if dt // 2 < cur:
                raise Late("two changes of a piece of wave are closer than one slot")
            out += [x.replace("{", tag) for x in pad_code(dt // 2 - cur)] + ["%s %d" % ("set" if v else "clr", pads[ch])]
            cur = dt // 2 + 1
        end = tot + extra // 2
        if last:
            return out + [x.replace("{", tag) for x in pad_code(end - cur)]
        return out + [x.replace("{", tag) for x in pad_code(end - 1 - cur)] + ["bra {J}"]

    def tree(k, key, last):
        if k == n:
            return leaf(key, last)
        lab = "{b%s}" % "".join(str(x) for x in key + [1])
        return (["shr %s" % u.reg, "bcs %s" % lab] + tree(k + 1, key + [flip[k]], False)
                + ["%s:" % lab] + tree(k + 1, key + [1 ^ flip[k]], last))

    lines = tree(0, [], True) + ["{J}:"]
    # a label on a line of its own goes to the next instruction
    text, hold = [], ""
    for x in lines:
        if x.endswith(":"):
            hold += x + " "
        else:
            text.append(hold + x)
            hold = ""
    text = "\n".join(text) + ("\n" + hold.strip() if hold else "")
    return dict(k="w", t=e["t"], text=text, words=count_words(text), lead=2 * n, slots=2 * n + tot)


def shape_words(e, pads):
    sites = [e["site"]] + e["rsites"]
    parts = []
    for key in sorted(e["var"]):
        ed, extra = e["var"][key]
        what = ", ".join("%s %s at +%d" % (pad_name(pads[ch]), "high" if v else "low", dt) for dt, ch, v in ed) or "nothing"
        parts.append("%s: %s%s" % ("".join(str(x ^ s.inv) for x, s in zip(key, sites)), what,
                                   " (%d cycles longer)" % extra if extra else ""))
    return "the %s one of %d pieces of wave; %s" % ("bit picks" if len(sites) == 1 else "%d bits pick" % len(sites),
                                                     len(e["var"]), "; ".join(parts))


# ---------------------------------------------------------------- block codes on the time grid: two bits pick a pattern of levels

def fit_blocks(model, R, aff):
    """Levels on the time grid that are no affine function of the message
    but a function of two neighbouring bits of a byte: the levels that
    depend on that pair, one after the other on a pin, are one piece of
    wave picked by the pair (a table of four patterns), sent like the
    pieces of the shapes reading. Where such pieces stand one period
    apart and all have the same table, a place in the row whose pair
    never took one of its four values in the recordings is read with
    that table; if it cannot be, the reading is given up."""
    if model.kind != "G" or aff is None:
        return
    full = (1 << R) - 1
    ev = model.events
    nbits = aff.nbits
    cols = aff.cols
    found = {}
    for e in ev:
        s = e["site"]
        if s is None or s.expr is not None or s.win is not None or s.role != "L" or model.domains[e["ch"]] != "L":
            continue
        fits = []
        for a in range(nbits - 1):
            if a % 8 == 7:
                continue
            tab = _table2(s.vec, cols[1 + a], cols[2 + a], full)
            if tab is not None and len(tab) == 4:
                fits.append((a, tab))
        if fits:
            found[id(e)] = fits
    # a level that two pairs explain (bits that go together in the recordings): the pair that
    # lies like the pairs of the levels with one explanation; none if that does not settle it
    lie = set(f[0][0] % 2 for f in found.values() if len(f) == 1)
    for key in list(found):
        fits = [f for f in found[key] if len(found[key]) == 1 or (len(lie) == 1 and f[0] % 2 in lie)]
        if len(fits) == 1:
            found[key] = fits[0]
        else:
            del found[key]
    if not found:
        return

    def level(x, a, xa, xb):
        if x["site"] is None:
            return x["v"]
        if id(x) in found:
            return found[id(x)][1][(xa, xb)]
        return expr_value(x["site"].expr, (xa << a) | (xb << (a + 1)))

    fields, used = [], set()
    for ch in range(len(model.init)):
        mine = [e for e in ev if e["ch"] == ch]

        def dep(x, a):
            st = x["site"]
            if st is None:
                return 0 if x["w"] == "c" else -1
            if st.win is not None or st.role != "L":
                return -1
            if st.expr is None:
                return 1 if found.get(id(x), (None,))[0] == a else -1
            m = st.expr >> 1
            return 1 if m and not m & ~(3 << a) else (0 if not m else -1)

        for n, e in enumerate(mine):
            if id(e) not in found or id(e) in used:
                continue
            a = found[id(e)][0]
            lo = hi = n
            k = n - 1
            while k >= 0 and dep(mine[k], a) >= 0 and id(mine[k]) not in used:
                if dep(mine[k], a) == 1:
                    lo = k
                k -= 1
            k = n + 1
            while k < len(mine) and dep(mine[k], a) >= 0:
                if dep(mine[k], a) == 1:
                    hi = k
                k += 1
            run = mine[lo:hi + 1]
            used |= set(id(x) for x in run)
            var = dict(((xa, xb), tuple((x["t"] - run[0]["t"], ch, level(x, a, xa, xb)) for x in run))
                       for xa in (0, 1) for xb in (0, 1))
            fields.append(dict(a=a, ch=ch, t=run[0]["t"], run=run, var=var))
    fields.sort(key=lambda f: (f["ch"], f["t"]))
    added = []
    # pairs that share a bit are no blocks: a change that depends on the bit before it (a code with memory)
    pairs = sorted(f["a"] for f in fields)
    if any(b - a < 2 for a, b in zip(pairs, pairs[1:])):
        return
    # the row: the same table one period apart
    for ch in sorted(set(f["ch"] for f in fields)):
        row = [f for f in fields if f["ch"] == ch]
        if len(row) < 2 or any(f["var"] != row[0]["var"] for f in row):
            continue
        var = row[0]["var"]
        span = max(dt for dt, _, _ in var[(0, 0)])
        per = min(b["t"] - a["t"] for a, b in zip(row, row[1:]))
        if per <= span:
            continue
        taken = set()
        for f in row:
            taken |= {f["a"], f["a"] + 1}
        # the fixed changes that go with a place of the row (the same after every place that has
        # a whole period to itself): a place read with the row's table gets them too
        inrun = set(id(x) for f in row for x in f["run"])
        comp = None
        for f, g in zip(row, row[1:]):
            if g["t"] - f["t"] != per:
                continue
            c = sorted((x["t"] - f["t"], x["v"]) for x in ev if x["ch"] == ch and x["w"] == "c"
                       and f["t"] <= x["t"] < g["t"] and id(x) not in inrun)
            if comp is None:
                comp = c
            elif c != comp:
                comp = False
                break

        def fill(t, must):
            """The place at time t read with the row's table, for the one pair of bits that fits."""
            there = [x for x in ev if x["ch"] == ch and t <= x["t"] <= t + span and id(x) not in used]
            if not must and not any(x["site"] is not None for x in there):
                return None
            fits = []
            for a in range(nbits - 1):
                if a % 8 == 7 or a in taken or a + 1 in taken:
                    continue
                ok = True
                for n in range(len(var[(0, 0)])):
                    dt = var[(0, 0)][n][0]
                    want = 0
                    for (xa, xb), wr in var.items():
                        if wr[n][2]:
                            want |= (cols[1 + a] if xa else cols[1 + a] ^ full) & (cols[2 + a] if xb else cols[2 + a] ^ full)
                    if want != _levels_before(model, ch, t + dt + 1, full):
                        ok = False
                        break
                if ok:
                    fits.append(a)
            if len(fits) != 1:
                if must:
                    raise Decline("pairs of bits pick one of four patterns of levels, one every %d cycles; at cycle %d the "
                                  "row has a place that %s" % (per, t, "no pair of bits explains with the same table" if not fits
                                                               else "more than one pair of bits would explain"))
                return None
            if comp is False:
                raise Decline("pairs of bits pick one of four patterns of levels, one every %d cycles; the place at cycle "
                              "%d shows only some of the four, and the fixed changes between the places are not the same "
                              "everywhere, so what it sends for the others cannot be read off its neighbours" % (per, t))
            for off, v in comp or ():
                if not any(x["ch"] == ch and abs(x["t"] - (t + off)) <= 1 for x in ev):
                    added.append(dict(t=t + off, ch=ch, w="c", v=v, site=None, dsite=None, extra=0))
            used.update(id(x) for x in there)
            taken.update({fits[0], fits[0] + 1})
            return dict(a=fits[0], ch=ch, t=t, run=there, var=var)

        extra = []
        for a, b in zip(row, row[1:]):
            gap = b["t"] - a["t"]
            if gap % per:
                continue
            extra += [fill(a["t"] + k * per, True) for k in range(1, gap // per)]
        for step, t in ((-per, row[0]["t"]), (per, row[-1]["t"])):
            while True:
                t += step
                f = fill(t, False)
                if f is None:
                    break
                extra.append(f)
        fields += extra
        # a level left over that follows only the bits of a pair lying like the row's pairs: that
        # pair never took all four values and its place was not found; an affine fit there would
        # say the wrong thing for the value not seen
        odd = set(f["a"] % 2 for f in row + extra)
        for x in ev:
            st = x["site"]
            if x["ch"] != ch or id(x) in used or st is None or st.expr is None or st.win is not None or len(odd) != 1:
                continue
            bits = [k for k in range(nbits) if st.expr >> (1 + k) & 1]
            a = bits[0] - ((bits[0] - min(odd)) % 2) if bits else None
            if bits and a not in taken and all(k in (a, a + 1) for k in bits) and a % 8 != 7:
                raise Decline("pairs of bits pick one of four patterns of levels on %s; bits %d and %d of byte %d never took "
                              "all four values in the recordings and their place (near cycle %d) could not be read with "
                              "the table of the other pairs" % ("this pin", a & 7, (a & 7) + 1, a >> 3, x["t"]))
    fields.sort(key=lambda f: (f["t"], f["ch"]))
    gone = set(id(x) for f in fields for x in f["run"])
    new = [e for e in ev if id(e) not in gone] + added
    by = {}
    for f in fields:
        by.setdefault((f["ch"], f["a"] >> 3), []).append(f)
    for f in fields:
        mine = by[(f["ch"], f["a"] >> 3)]
        n = mine.index(f)
        other = mine[n + 1] if n + 1 < len(mine) else (mine[n - 1] if n else None)
        down = other is not None and ((other["a"] < f["a"]) == (n + 1 < len(mine)))
        bits = [f["a"] + 1, f["a"]] if down else [f["a"], f["a"] + 1]
        var = {}
        for (xa, xb), wr in f["var"].items():
            out, lvl = [], None
            for dt, ch, v in wr:
                if v != lvl:            # the first level of a piece is always written
                    out.append((dt, ch, v))
                lvl = v
            var[(xb, xa) if down else (xa, xb)] = (tuple(out), 0)
        sites = [Site("S", 1 << (1 + k), cols[1 + k]) for k in bits]
        new.append(dict(t=f["t"], ch=f["ch"], w="S", v=None, site=sites[0], rsites=sites[1:], dsite=None, extra=0, var=var))
    new.sort(key=lambda e: (e["t"], e["ch"]))
    ev[:] = new


# ---------------------------------------------------------------- bit stuffing: seen and named, not sent

STUFF_RUNS = (3, 4, 5, 6, 7, 8)
STUFF_TAIL = 12          # at most this many bit times at the end of a message are a mark that may break the rule


def _destuff(sym, n, which, carry, where=None):
    """sym without the symbol that follows every run of n equal symbols
    (which: only runs of that symbol; None: of either, and carry says
    whether the symbol taken out starts the next run). (the rest, how
    many were taken out); None when a run is followed by the same symbol
    again, which the rule forbids. where: a list that gets the places of
    the symbols taken out."""
    out, run, prev, took, i = [], 0, None, 0, 0
    while i < len(sym):
        x = sym[i]
        i += 1
        out.append(x)
        if which is None:
            run = run + 1 if x == prev else 1
            prev = x
        else:
            run = run + 1 if x == which else 0
        if run == n and i < len(sym):
            if sym[i] == x:
                return None
            took += 1
            if where is not None:
                where.append(i)
            if which is None and carry:
                run, prev = 1, sym[i]
            else:
                run, prev = 0, None
            i += 1
    return out, took


def _stuff_find(case, singles, aff):
    """Looks for bit stuffing: a pin whose changes are whole bit times
    apart, where after every run of N equal bits (levels, or changes and
    rests) the next bit is always the other one, and where the bits follow
    the message once those are taken out although they do not as
    recorded. Returns the rules that hold, the best first, each a dict."""
    if _STUFF_LAST and _STUFF_LAST[0] is singles:
        return _STUFF_LAST[1]
    R = len(singles)
    full = (1 << R) - 1
    hits = []
    for ch in range(len(case["pads"])):
        gaps = [b[0] - a[0] for r in singles for a, b in zip(r.edges[ch], r.edges[ch][1:])]
        if len(gaps) < 4 * R:
            continue
        # the bit time: the shortest distance between changes that is common (a tenth of all), all
        # but a few distances (a pin set up before the first message) being whole multiples of it
        per = None
        for m in sorted(set(gaps)):
            if m >= 8 and 10 * sum(1 for d in gaps if 10 * abs(d - m) <= m) >= len(gaps):
                per = sorted(float(d) / max(1, int(round(float(d) / m))) for d in gaps)[len(gaps) // 2]
                break
        if per is None or 10 * sum(1 for d in gaps if abs(d - round(d / per) * per) > per / 4) > len(gaps):
            continue
        lev, tog = [], []
        for r in singles:
            e = r.edges[ch]
            a, b = [], []
            for k, (t, v) in enumerate(e):
                n = int(round((e[k + 1][0] - t) / per)) if k + 1 < len(e) else 1
                if n:                      # a change less than half a bit time before the next is no bit
                    a += [v] * n
                    b += [1] + [0] * (n - 1)
            lev.append(a)
            tog.append(b)

        def score(seqs, fill):
            L = max(len(x) for x in seqs)
            var = fit = 0
            for j in range(L):
                vec = 0
                for r, x in enumerate(seqs):
                    vec |= (x[j] if j < len(x) else (x[-1] if fill is None else fill)) << r
                if vec not in (0, full):
                    var += 1
                    fit += aff.solve(vec) is not None
            return var, fit

        for dom, seqs, fill in (("L", lev, None), ("T", tog, 0)):
            raw = score(seqs, fill)
            for n in STUFF_RUNS:
                for which, carry in ((1, 0), (0, 0), (None, 1), (None, 0)):
                    for tail in range(STUFF_TAIL + 1):
                        where = [[] for _ in seqs]
                        got = [_destuff(x[:len(x) - tail], n, which, carry, w) for x, w in zip(seqs, where)]
                        if None in got:
                            continue
                        if not any(g[1] for g in got):
                            break
                        var, fit = score([g[0] + x[len(x) - tail:] for g, x in zip(got, seqs)], fill)
                        if (fit >= 8 and 4 * fit >= 3 * var and fit > raw[1] and var - fit < raw[0] - raw[1]
                                and aff.checks >= 8):
                            lens = sorted(set(len(g[0]) + tail for g in got))
                            hits.append(dict(key=(len(lens) == 1, fit - (var - fit), -tail, -n), ch=ch, per=per, dom=dom,
                                             n=n, which=which, carry=carry, tail=tail, var=var, fit=fit, raw=raw,
                                             where=where, seen=sum(1 for g in got if g[1]), lens=lens, lev=lev))
                            if len(lens) == 1:
                                break
                        else:
                            break
    hits.sort(key=lambda h: h["key"], reverse=True)
    _STUFF_LAST[:] = [singles, hits]
    return hits


_STUFF_LAST = []         # the recordings looked at last and what was found (several readings ask)


def _stuff_rule(h):
    n, which = h["n"], h["which"]
    if h["dom"] == "L":
        return ("after %d equal levels in a row the next level is always the other one, which %s" % (
                    n, "counts as the first of the next run" if h["carry"] else "is not counted into the next run")
                if which is None else "after %d bit times %s in a row the next is always %s" % (
                    n, "high" if which else "low", "low" if which else "high"))
    return ("after %d equal bits in a row (a bit being a change of the line or none) the next is always the other "
            "kind" % n if which is None
            else "after %d bit times without a change the line always changes" % n if which == 0
            else "after %d changes one bit time apart the line always rests one bit time" % n)


def stuffing_seen(case, singles, aff):
    """Called when no reading holds, the one that sends stuffed bits
    included: the reason to decline with when the recordings show bit
    stuffing, or None."""
    hits = _stuff_find(case, singles, aff)
    if not hits:
        return None
    h = hits[0]
    return ("the positions of the bits move with the data in the way bit stuffing does: on %s a bit takes %d cycles, and "
            "%s%s (seen in %d of %d recordings). With those bits taken out %d of the %d places that vary follow the "
            "message (%d of %d as recorded). Not sent: %s" % (
                pad_name(case["pads"][h["ch"]]), int(round(h["per"])), _stuff_rule(h),
                " (the last %d bit times of a message apart)" % h["tail"] if h["tail"] else "", h["seen"], len(singles),
                h["fit"], h["var"], h["raw"][1], h["raw"][0],
                STUFF_WHY[0] or "no program that counts equal bits while it sends reproduced the recordings"))


STUFF_WHY = [None]       # why the reading that sends stuffed bits gave up, for the decline


def _stuff_rule_sent(h):
    """The rule as the program keeps it: the last levels in a register,
    a bit put in when the last N are all ones (and/or all zeros). A rest
    of N bit times and then a change is N + 1 equal levels and then the
    other one."""
    if h["dom"] == "L" and h["which"] is not None:
        return dict(n=h["n"], ones=h["which"] == 1, zeros=h["which"] == 0)
    if h["dom"] == "L" and h["carry"]:
        return dict(n=h["n"], ones=True, zeros=True)
    if h["dom"] == "T" and h["which"] == 0:
        return dict(n=h["n"] + 1, ones=True, zeros=True)
    raise Decline("this kind of bit stuffing (%s) is not one the program generator writes" % _stuff_rule(h))


def _stuff_scan(lev, st, Z, after_last):
    """The places of the bits put in, by the rule as the program keeps it
    (stuff_predict): lev are the levels of one recording, a bit time each,
    from its first change; the rule is kept for the first Z bits that are
    not put in, and a bit may follow the last of them only if after_last.
    None when a run is not followed by the other level."""
    hh, j, k, where = st["init"], 0, 0, []
    while j < len(lev) and k < Z:
        hh = ((hh << 1) | lev[j]) & st["mask"]
        j += 1
        k += 1
        comp = 0 if (hh == st["mask"] and st["ones"]) else 1 if (hh == 0 and st["zeros"]) else None
        if comp is not None and (k < Z or after_last):
            if j >= len(lev) or lev[j] != comp:
                return None
            where.append(j)
            hh = (hh << 1) | comp
            j += 1
    return where


def build_stuffed(case, singles, aff, jitter=0, after_last=True):
    """Bit stuffing. The recordings with the bits that are not data taken
    out (and what follows moved up by a bit time each) are read as levels
    on a fixed grid; the model then gets, one slot after every bit time of
    the stuffed stretch, a place where the program looks at the last
    levels and puts a bit in. The stuffed stretch ends where the levels
    are the same in every recording to the end of the message (an end
    mark). after_last: whether a bit is put in after the last bit of the
    stretch when the run ends there. Declines unless one rule alone
    explains the recordings."""
    hits = _stuff_find(case, singles, aff)
    if not hits:
        raise Decline("no bit stuffing seen")
    h = hits[0]
    rule = _stuff_rule_sent(h)
    for o in hits[1:]:
        try:
            other = _stuff_rule_sent(o)
        except Decline:
            other = None
        if (o["ch"] != h["ch"] or other != rule) and o["key"][:2] >= h["key"][:2]:
            raise Decline("the recordings fit more than one rule of bit stuffing equally well (%s; or %s)" % (
                _stuff_rule(h), _stuff_rule(o)))
    if rule["n"] > 8:
        raise Decline("bit stuffing after a run longer than 8 levels is not written")
    if len(h["lens"]) != 1:
        raise Decline("with the stuffed bits taken out the messages still differ in length")
    ch, lev = h["ch"], h["lev"]
    P = 2 * int(round(h["per"] / 2.0))
    L = h["lens"][0]
    if len(set(x[0] for x in lev)) != 1:
        raise Decline("the first change of a stuffed message depends on the message")
    mask = (1 << rule["n"]) - 1
    st = dict(ch=ch, P=P, mask=mask, ones=rule["ones"], zeros=rule["zeros"],
              init=0 if not rule["zeros"] else mask if not rule["ones"] else (0xAA if lev[0][0] else 0x55) & mask)
    # the end mark: the levels every recording ends with
    rest = [[v for j, v in enumerate(x) if j not in set(w)] for x, w in zip(lev, h["where"])]
    Z = L
    while Z > 0 and len(set(x[Z - 1] for x in rest)) == 1:
        Z -= 1
    Z = min(Z, L - h["tail"])
    if Z < 8:
        raise Decline("no stretch of a stuffed message depends on the message")
    where = [_stuff_scan(x, st, Z, after_last) for x in lev]
    if None in where:
        raise Decline("a run of equal bits %s is not followed by a bit put in" % (
            "at the end of the stuffed stretch" if after_last else "within the stuffed stretch"))
    if any(len(x) - len(w) != L for x, w in zip(lev, where)):
        raise Decline("with the stuffed bits taken out the messages still differ in length")
    # where the bit put in changes the line, counted in whole bit times from the first bit of the message
    offs = []
    marks = []
    for r, x, w in zip(singles, lev, where):
        e = r.edges[ch]
        starts = []                       # the change each bit time starts with, or None
        for k, (t, v) in enumerate(e):
            n = int(round((e[k + 1][0] - t) / h["per"])) if k + 1 < len(e) else 1
            if n:
                starts += [k] + [None] * (n - 1)
            elif starts:
                raise Decline("two changes less than half a bit time apart within a stuffed message")
        for j in w:
            if starts[j] is None:
                raise Decline("a stuffed bit does not start with a change of the line")
            offs.append(e[starts[j]][0] - e[starts[0]][0] - j * P)
        marks.append(starts)
    if not offs:
        raise Decline("no recording shows a bit put in")
    d = sorted(offs)[len(offs) // 2]
    if d % 2 or any(abs(o - d) > 2 for o in offs):
        raise Decline("the bits put in do not come a fixed time after the bit before them (%s cycles off the bit time)" % (
            sorted(set(offs))[:6],))
    st["d"] = d
    # the recordings without those bits: (place among the bits left, level, time of its change if it has one)
    rows = []
    seen_at = {}
    for r, x, w, starts in zip(singles, lev, where, marks):
        e = r.edges[ch]
        gone = set(w)
        row, rm, k = [], 0, 0
        cuts = []
        for j in range(len(x)):
            if j in gone:
                cuts.append(e[starts[j]][0])
                rm += 1
                continue
            # a change taken out turns every later level over, as far as the bits are changes
            v = x[j] ^ (rm & 1 if h["dom"] == "T" and k < Z else 0)
            t = None if starts[j] is None else e[starts[j]][0] - rm * P
            if t is not None:
                seen_at.setdefault(k, []).append(t)
            row.append((k, v, t))
            k += 1
        rows.append((row, cuts, rm))
    virt = []
    for r, starts, (row, cuts, rm) in zip(singles, marks, rows):
        e = r.edges[ch]
        new = list(e[:starts[0]])         # changes before the first bit (a pin set up) stay
        lvl = new[-1][1] if new else r.init[ch]
        t0 = e[starts[0]][0]
        for k, v, t in row:
            if v != lvl:
                if t is None:
                    # a change that the bit taken out leaves behind: at the time other recordings change there
                    near = sorted(seen_at.get(k, []))
                    t = near[len(near) // 2] if near else t0 + k * P
                new.append((t, v))
                lvl = v
        y = Rec()
        y.msgs, y.complete, y.init = r.msgs, r.complete, r.init
        y.edges = []
        for c2, e2 in enumerate(r.edges):
            if c2 == ch:
                y.edges.append(new)
                continue
            if any(c <= t < c + P for t, _ in e2 for c in cuts):
                raise Decline("another pin changes during a stuffed bit")
            y.edges.append([(t - P * sum(1 for c in cuts if c <= t), v) for t, v in e2])
        y.end = r.end - rm * P
        virt.append(y)
    m = build_grid(dict(case, recs=virt), virt, aff, jitter)
    T0 = singles[0].edges[ch][marks[0][0]][0]
    mine = [e for e in m.events if e["ch"] == ch]
    first = min(range(len(mine)), key=lambda k: abs(mine[k]["t"] - T0)) if mine else 0
    mine = mine[first:]
    if not mine or mine[0]["w"] != "c" or abs(mine[0]["t"] - T0) > P // 4:
        raise Decline("the first change of a stuffed message depends on the message")
    extra = []
    t = T0 = mine[0]["t"]
    for j in range(Z if after_last else Z - 1):
        t = t + P if j else T0            # a bit time without a change: one bit time after the one before
        near = [e for e in mine if abs(e["t"] - t) <= P // 4]
        if len(near) > 1:
            raise Decline("two changes within one bit time of a stuffed stretch")
        if near:
            t = near[0]["t"]
        extra.append(dict(t=t + 2, ch=ch, w="U", v=None, site=None, dsite=None, extra=0,
                          first=j == 0, bit=near[0] if near else None, at=T0 + (j + 1) * P + d))
    m.events = sorted(m.events + extra, key=lambda e: (e["t"], e["w"] == "U"))
    # was a run that ends with the last bit of the stretch ever seen?
    seen_end = any(_stuff_scan(x, st, Z, True) != _stuff_scan(x, st, Z, False) for x in lev)
    st["words"] = ("On %s a bit takes %d cycles and bits that are not data are put in (bit stuffing): %s; the bit put in "
                   "takes one bit time of its own and makes everything after it %d cycles later. The rule is kept for "
                   "the first %d bit times of a message (bits put in not counted)%s.%s" % (
                       pad_name(case["pads"][ch]), P, _stuff_rule(h), P, Z,
                       "" if after_last else ", and no bit is put in after the last of them",
                       "" if seen_end or not after_last else " No recording has a run that ends with the last of them; "
                       "the program would put a bit in there too."))
    m.stuff = st
    return m


def stuff_predict(model, e, lv, hist, out, shift):
    """predict() at a place where the program looks at the last levels:
    returns the cycles by which what follows comes later."""
    st = model.stuff
    if e.get("first"):
        hist[0] = st["init"]
    hh = ((hist[0] << 1) | lv[e["ch"]]) & st["mask"]
    comp = 0 if (hh == st["mask"] and st["ones"]) else 1 if (hh == 0 and st["zeros"]) else None
    hist[0] = hh
    if comp is None:
        return 0
    if out is not None:
        out.append((e["at"] + shift, e["ch"], comp))
    lv[e["ch"]] = comp
    hist[0] = (hh << 1) | comp
    return st["P"]


def stuff_node(model, e, pad, hreg, src, rl, fix):
    """The timed code of such a place, one slot after the bit's write: the
    level just sent goes into the register of the last levels; when the
    last N are all equal (as the rule has it) the other level is written
    one bit time after the bit and the code takes exactly one bit time
    longer. src: where the level is ("rX": bit 0 of a register, 0 or 1: a
    fixed level, None: the level before). rl: the register that holds the
    pin's level for a pin whose bits are changes; fix: a level to load
    into it first."""
    st = model.stuff
    P2, at = st["P"] // 2, (e["at"] - e["t"]) // 2          # the slot of the node at which the bit put in is written
    head = ["ldi %s, %d" % (rl, fix)] if fix is not None else []
    head += ["mov r7, %s" % (hreg if src is None else src) if not isinstance(src, int) else "ldi r7, %d" % src,
             "shr r7", "rcl %s" % hreg, "andi %s, %d" % (hreg, st["mask"])]
    if st["ones"] and st["zeros"]:
        head += ["beq {z}", "cmpi %s, %d" % (hreg, st["mask"]), "bne {d}"]
    elif st["ones"]:
        head += ["cmpi %s, %d" % (hreg, st["mask"]), "bne {d}"]
    else:
        head += ["bne {d}"]
    common = len(head)

    def branch(level, before, last, tag):
        """before: slots of the node gone when the branch begins."""
        after = ["shl %s" % hreg] + (["ori %s, 1" % hreg] if level else []) + (["xori %s, 1" % rl] if rl else [])
        a = at - before
        b = common + P2 - before - a - 1 - len(after) - (0 if last else 1)
        if a < 0 or b < 0:
            raise Late("a bit time of %d cycles leaves no room to put a stuffed bit in" % st["P"])
        return ([x.replace("{", tag) for x in pad_code(a)] + ["%s %d" % ("set" if level else "clr", pad)] + after
                + [x.replace("{", tag) for x in pad_code(b)] + ([] if last else ["bra {d}"]))

    if st["ones"] and st["zeros"]:
        lines = head + branch(0, common, False, "{p") + ["{z}:"] + branch(1, common - 2, True, "{q")
    elif st["ones"]:
        lines = head + branch(0, common, True, "{p")
    else:
        lines = head + branch(1, common, True, "{q")
    lines += ["{d}:"]
    text, hold = [], ""
    for x in lines:
        if x.endswith(":"):
            hold += x + " "
        else:
            text.append(hold + x)
            hold = ""
    text = "\n".join(text) + ("\n" + hold.strip() if hold else "")
    return dict(k="w", t=e["t"], text=text, words=count_words(text), lead=0, slots=common)


def find_continuous(model, singles):
    """A device that never stops: after the message the pins go on changing
    to the end of every recording, the same way every P cycles. Returns P
    or None."""
    ev = model.events
    if model.kind != "G":
        return None
    ls = max([i for i, e in enumerate(ev) if e["site"] is not None] or [-1])
    tail = ev[ls + 1:]
    if len(tail) < 16 or any(e["w"] != "c" for e in tail):
        return None
    end = min(r.end for r in singles)
    gaps = [tail[k + 1]["t"] - tail[k]["t"] for k in range(len(tail) - 1)]
    if end - tail[-1]["t"] > 2 * max(gaps) + 16:
        return None                       # the wave goes quiet: an ordinary message
    # from tc on, no pin's level depends on the message any more
    nch = len(model.init)
    tc = tail[0]["t"]
    for ch in range(nch):
        if any(e["ch"] == ch and e["site"] is not None for e in ev):
            first = next((e["t"] for e in tail if e["ch"] == ch), None)
            if first is None:
                return None
            tc = max(tc, first)
    by = {}
    for e in tail:
        by.setdefault((e["ch"], e["v"]), []).append(e["t"])
    keys = [k for k in by if len(by[k]) >= 2]
    if not keys:
        return None
    key = min(keys, key=lambda k: len(by[k]))
    t_last = tail[-1]["t"]

    def wave(ch, a, b):
        """The level of a channel at a and its changes in (a, b], times from a."""
        lvl = model.init[ch]
        out = []
        for e in ev:
            if e["ch"] != ch or e["w"] != "c":
                continue
            if e["t"] <= a:
                lvl = e["v"]
            elif e["t"] <= b:
                out.append((e["t"] - a, e["v"]))
        return lvl, out

    for t in by[key][1:]:
        P = t - by[key][0]
        if P % 2 or tc + P > t_last:
            continue
        if all(wave(ch, tc, t_last - P) == wave(ch, tc + P, t_last) for ch in range(nch)):
            return P
    return None


def learn_continuous(case, model, singles, aff, log, P):
    """A device that never stops. The recordings of one message show the
    message's period and then idle periods; the program sends a message's
    period when one is in the inbox and an idle period when not."""
    ev = model.events
    k = first_data_event(model)
    tol = model.tol
    header = ["; written by keyerlearn.py from recordings; clock %d Hz" % case["clk"]]
    errors = []
    for q in range(0, min(k, 8) + 1):
        tick()
        tq = ev[q]["t"]
        j1 = next((i for i, e in enumerate(ev) if e["t"] >= tq + P), len(ev))
        idle = [dict(e, t=e["t"] - P) for e in ev[j1:] if e["t"] < tq + 2 * P]
        if any(e["site"] is not None for e in ev[j1:]) or any(e["w"] != "c" for e in idle):
            continue
        if ev[-1]["t"] < tq + 2 * P - 2 * max(b["t"] - a["t"] for a, b in zip(ev[j1:], ev[j1 + 1:])):
            errors.append("the recordings end before one whole idle period after the message")
            continue
        m2 = Model()
        m2.__dict__.update(model.__dict__)
        m2.events = ev[:j1]
        try:
            sites, units, runs = find_units(m2, case["nbytes"], len(singles), aff)
            fields = find_fields(case, m2, singles, aff, units, runs, log)
        except Decline as e:
            errors.append(str(e))
            break
        inodes = []
        for e in idle:
            t = e["t"]
            if inodes and t <= inodes[-1]["t"]:
                t = inodes[-1]["t"] + 2
            inodes.append(dict(k="w", t=t, text=("set %d" if e["v"] else "clr %d") % case["pads"][e["ch"]], words=1))
        log("the device never stops: one period is %d cycles; a message starts at change %d" % (P, q))
        for opts in attempts():
            try:
                tick()
                for u in units:
                    u.started = False
                opts["gap"] = None
                opts["skew"] = 0
                init_nodes, frame_nodes = linearise(case, m2, units, fields, q, opts)
                init_nodes = compress(init_nodes, snap=opts["snap"])
                frame_nodes = compress(frame_nodes, snap=opts["snap"])
                idle_nodes = compress([dict(x) for x in inodes], snap=opts["snap"])
                text = None
                for shift in range(0, MAX_START_LATE + 2, 2):
                    try:
                        text, notes = emit_fixing(case, init_nodes, frame_nodes, P, header, shift, idle_nodes)
                        break
                    except Late as e:
                        err = e
                if text is None:
                    raise err
                if notes["depth"] > opts["depth"]:
                    raise Late("loop counters collide with data registers")
                words = assemble(text, case["clk"])
                if len(words) > MAX_WORDS:
                    raise Late("the program has %d words, the tile holds %d" % (len(words), MAX_WORDS))
            except Late as e:
                if str(e) not in errors:
                    errors.append(str(e))
                log("attempt %s: %s" % (opts["name"], e))
                continue
            ok, worst, why = verify(case, words, notes, max(2, tol, opts.get("skew", 0)) + opts["snap"])
            log("attempt %s: %d words, %s" % (opts["name"], len(words), "reproduces the recordings (worst %d)" % worst if ok else why))
            if ok:
                notes["skew"] = opts.get("skew", 0)
                return dict(model=m2, units=units, fields=fields, q=q, gap=None, text=text, words=len(words),
                            worst=worst, notes=notes, sites=sites, aff=aff, singles=singles,
                            multis=[r for r in case["recs"] if len(r.msgs) > 1], cont=dict(P=P, idle=idle))
            if why not in errors:
                errors.append(why)
            if opts["reserve"] == 0 and not opts["alt"] and opts["snap"] == 0 and len(opts["pool"]) == 2 and "changes recorded" in why:
                break                      # the wrong place for the message's start: try the next
    raise Decline("the device never stops (it repeats every %d cycles) and no program reproduced the recordings: %s" % (
        P, "; ".join(errors) or "no place for the start of a message fits"))


def h_sum_terms(rows, msgs, aff, units, nbytes):
    """An arithmetic sum of equal pieces of the message (bytes, half bytes):
    the lowest bit of a sum is the XOR of the lowest bits of what is summed,
    so the row that carries it tells which pieces are in the sum. Any bit of
    the field may be sent inverted."""
    w = len(rows)
    if not 2 <= w <= 16:
        return None
    M = 1 << w
    nbits = 8 * nbytes
    R = len(msgs)
    full = (1 << R) - 1
    for bits in mappings(w):
        low = rows[bits.index(0)]
        if low["mask"] is None or not low["mask"]:
            continue
        pos = [p for p in range(nbits) if (low["mask"] >> p) & 1]
        g = 8
        for p in pos:
            while p % g:
                g //= 2
        if g < 4:
            continue
        piece = lambda m, p: (m[p // 8] >> (p % 8)) & (2 ** g - 1)
        # pieces whose lowest bit never changed alone may be in the sum too
        maybe = [p for p in range(0, nbits, g) if p not in pos and p in aff.free
                 and any(piece(m, p) != piece(msgs[0], p) for m in msgs)]
        if len(maybe) > 10:
            continue
        vec = [0] * w
        for r, row in enumerate(rows):
            vec[bits[r]] = row["vec"]
        for combo in range(1 << len(maybe)):
            tick()
            terms = sorted(pos + [p for i, p in enumerate(maybe) if (combo >> i) & 1])
            T = [sum(piece(m, p) for p in terms) for m in msgs]
            sols = []
            for sign in (1, -1):
                # bit by bit: with the lower bits of the constant known, the carries into bit j are
                # known, and bit j of the field must be the sum's bit or its complement throughout
                found = None
                stack = [(0, 0, [])]
                while stack and found is None:
                    j, c0, inv = stack.pop()
                    if j == w:
                        found = (c0, inv)
                        break
                    x = 0
                    for k in range(R):
                        x |= (((c0 + sign * T[k]) >> j) & 1) << k
                    d = x ^ vec[j]
                    if d == 0:
                        stack.append((j + 1, c0 | (1 << j), inv + [1]))
                        stack.append((j + 1, c0, inv + [0]))
                    elif d == full:
                        stack.append((j + 1, c0, inv + [1]))
                        stack.append((j + 1, c0 | (1 << j), inv + [0]))
                if found is not None:
                    sols.append((0 if all(found[1]) else sum(found[1]), sign == -1, sign, found))
            # the reading with the fewest inverted bits
            for _, _, sign, found in sorted(sols)[:1]:
                c0, invb = found
                comp = 0
                if all(invb):
                    comp, invb = 1, [0] * w

                def value(m, c0=c0, terms=terms, sign=sign, comp=comp, M=M, piece=piece):
                    return ((c0 + sign * sum(piece(m, p) for p in terms)) % M) ^ (M - 1 if comp else 0)

                inv = check_value(rows, msgs, value, bits)
                if inv is None:
                    continue
                what = "message bytes %s" % _span(sorted({p // 8 for p in terms})) if g == 8 else \
                    "the half bytes " + ", ".join("%s of byte %d" % ("low" if p % 8 == 0 else "high", p // 8) for p in terms)
                op = "add" if sign == 1 else "sub"

                def on_byte(b, reg, A, terms=terms, g=g, op=op):
                    code = []
                    for p in terms:
                        if p // 8 != b:
                            continue
                        if g == 8:
                            code.append("%s %s, %s" % (op, A, reg))
                        elif p % 8 == 0:
                            code += ["mov r7, %s" % reg, "andi r7, 15", "%s %s, r7" % (op, A)]
                        else:
                            code += ["mov r7, %s" % reg] + ["shr r7"] * 4 + ["andi r7, 15", "%s %s, r7" % (op, A)]
                    return [("\n".join(code), len(code))]

                return dict(kind="sum", width=w, bits=bits, inv=inv, value=value, needs=sorted({p // 8 for p in terms}),
                            text="the arithmetic sum, modulo %d, of %d %s %s%s%s" % (
                                M, c0, "and" if sign == 1 else "less", what, ", complemented" if comp else "",
                                "; bit(s) %s of it sent inverted" % ", ".join(str(bits[r]) for r in range(w) if inv[r]) if any(inv) else ""),
                            init=lambda A, c0=c0: [("ldi %s, %d" % (A, c0) if c0 < 256 else "ldw %s, %d" % (A, c0), 1 if c0 < 256 else 2)],
                            wants_byte=lambda b, terms=terms: any(p // 8 == b for p in terms),
                            on_byte=on_byte,
                            wants_bit=lambda u: False,
                            finish=lambda ureg, A, fd, comp=comp: [("mov %s, %s" % (ureg, A), 1)] + ([("not %s" % ureg, 1)] if comp else []))
    return None


def first_change(r):
    return min([e[0][0] for e in r.edges if e] or [None], key=lambda t: (t is None, t))


def shifted(r, d):
    """A recording moved d cycles earlier."""
    x = Rec()
    x.msgs, x.complete, x.init = r.msgs, r.complete, r.init
    x.edges = [[(t - d, v) for t, v in e] for e in r.edges]
    x.end = r.end - d
    return x


def main(argv):
    if len(argv) == 4 and argv[3] == "--debug":
        DEBUG.append(1)
        argv = argv[:3]
    if len(argv) != 3:
        sys.stderr.write("usage: keyerlearn.py RECORDINGS.json OUTDIR\n")
        return 2
    out = argv[2]
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    _T0[0] = t0
    logl = []

    def log(s):
        logl.append("[%6.1f s] %s" % (time.time() - t0, s))
        print(logl[-1])
        sys.stdout.flush()

    status, reason, desc, prog = "declined", "", "", None
    try:
        case = load(argv[1])
        res = learn(case, log)
        desc = describe(case, res)
        prog = res["text"]
        status = "learned"
    except Decline as e:
        reason = str(e)
    except Exception as e:                      # never crash: an error is a decline with its text
        import traceback
        reason = "internal error: %s" % traceback.format_exc(limit=6)
    if status == "declined":
        desc = "# Declined\n\n%s\n\n## What was tried\n\n%s\n" % (
            reason, "\n".join("- " + x.split("] ", 1)[-1] for x in logl[-40:]))
    with open(os.path.join(out, "description.md"), "w") as f:
        f.write(desc)
    if prog is not None:
        with open(os.path.join(out, "program.s"), "w") as f:
            f.write(prog)
    with open(os.path.join(out, "result.json"), "w") as f:
        json.dump(dict(status=status, reason=reason), f)
    print("%s%s" % (status, (": " + reason) if reason else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
