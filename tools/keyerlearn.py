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
    lis = d.get("listener") or {}
    case["cap"] = int(lis.get("entries", 511)) * int(lis.get("max_windows", 8))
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
        self.direct = direct_columns(cols, self.R) if self.free else {}

    def solve(self, v):
        if self.direct and v in self.direct:
            return self.direct[v]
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
        if dom == "T" and (sum(1 for e in T if e is not None and weight(e) == 1)
                           < sum(1 for e in L if e is not None and weight(e) == 1)):
            # fewer places that follow one message bit when read as transitions: the levels are the
            # bits (a two-level code followed by a long check field, whose bits are dense either way)
            dom = "L"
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
            num = number_time(tau, msgs, events, JITTER)
            got = additive_lengths(tau, msgs) if num is None else None
            if got is None and num is None:
                num = symbol_time(tau, msgs, JITTER)
            if num is not None:
                for r in range(R):
                    behind[r] += num_shift(num, msgs[r])
                events.append(dict(t=num.pop("t"), ch=ch, w="c", v=v, site=None, dsite=None, extra=0, num=num))
                tol = max(tol, JITTER)
                continue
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


def pad_code7(n, d=0):
    """pad_code with r7 alone, for programs that keep data in r6."""
    if n <= 512:
        return pad_code(n)
    if n <= 65538:
        return ["ldw r7, %d" % ((n - 2) & M16), "{W}: djnz r7, {W}"]
    a = min(65535, (n - 2) // 257)
    return ["ldw r7, %d" % a, "{V%d}: delay 255" % d, "djnz r7, {V%d}" % d] + pad_code7(n - 2 - 257 * a, d + 1)


def holds_r6(nodes):
    for nd in nodes:
        if nd["k"] == "loop":
            if holds_r6(nd["body"]):
                return True
        elif nd["k"] == "call":
            if holds_r6(nd["sub"]["body"]):
                return True
        elif "R6" in nd["text"]:
            return True
    return False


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
    def __init__(self, pool, ordered=False):
        self.pool = list(pool)
        self.used = {}
        self.given = set()
        # ordered: the free register that comes first in the pool is given out, whenever it was
        # given back, so that a frame's bytes each get the same registers and are one loop
        self.order = list(pool) if ordered else None
        self.now = 0               # the event the program generator is at
        self.open6 = None          # r6 as a data register: [first gap its value may be in]
        self.spans6 = []           # and the stretches of gaps it held one

    def get(self, what):
        if not self.pool:
            raise Late("out of registers (wanted one for %s)" % what)
        r = self.pool.pop(0)
        self.used[r] = what
        self.given.add(r)
        if r == "R6":
            self.open6 = [1 << 40]
        return r

    def put(self, r):
        if r in self.used:
            del self.used[r]
            self.pool.insert(0, r)
            if r == "R6" and self.open6:
                self.spans6.append((self.open6[0], self.now))
                self.open6 = None
            if self.order:
                self.pool.sort(key=self.order.index)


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
    text += ("; a final XOR or inversion of the device's, and fixed bits the CRC takes before the first message bit, "
             "are inside that start value")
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
            # the whole byte goes into the register at once (the bits above bit 0 wait their turn
            # there), then eight steps
            lines = (["mov r7, %s" % reg, "rev8 r7", "xor {A}, r7"] if msb else ["xor {A}, %s" % reg]) + ["ldi r6, 8"]
            body_ = _crc_code(poly, None, False, "{P}") + ["djnz r6, {B}"]
            body_[0] = "{B}: " + body_[0]
            return [("\n".join(lines + body_).replace("{A}", A), len(lines) + 8 * len(body_))]

        modes.append(dict(wants_byte=lambda bb, a=a, b=b: a <= bb <= b, on_byte=on_byte, need_preg=poly > 255,
                          wants_bit=lambda u: False, on_bit=None))
    if w > 16:
        return _crc_wide(fd, w, poly, c0, t_end, sent, body if "bit" in found else None,
                         (a, b, msb) if "byte" in found and found["byte"]["poly"] == poly else None)
    fd.update(modes[0])
    if len(modes) > 1:
        fd["alt"] = modes[1]
    return fd


# ---------------------------------------------------------------- check fields wider than a register

def _mask_xor(X, c, preg=None):
    """Instructions that XOR the 16-bit constant c into register X when the
    carry flag is set and leave the flag as it was (r7 is used)."""
    if not c:
        return []
    if c < 256:
        return ["sbc r7, r7", "andi r7, %d" % c, "xor %s, r7" % X]
    if preg:
        return ["sbc r7, r7", "and r7, %s" % preg, "xor %s, r7" % X]
    out = []
    if c & 255:
        out += ["sbc r7, r7", "andi r7, %d" % (c & 255), "xor %s, r7" % X]
    return out + ["sbc r7, r7", "andi r7, %d" % (c >> 8), "swap r7", "xor %s, r7" % X]


def _more_reg(fd, name):
    """A further register of a field, if the way it is computed now has one."""
    return fd.get(name) if any(n == name for n, _ in fd.get("more_regs", ())) else None


def _wide_step(fd, A):
    """One step, taking a 0, of a right-shifting CRC register of 17 to 32
    bits held in two registers: A the low 16 bits, fd["hreg"] the rest. The
    bit shifted out stays in the carry flag while the feedback is applied
    to both halves, so the step takes the same time whatever the data."""
    H = fd["hreg"]
    return (["shr %s" % H, "rcr %s" % A] + _mask_xor(A, fd["poly"] & M16, _more_reg(fd, "plreg"))
            + _mask_xor(H, fd["poly"] >> 16, _more_reg(fd, "phreg")))


def _crc_wide(fd, w, poly, c0, t_end, sent, body, bytewise):
    """The hooks of a CRC of 17 to 32 bits. Three ways to compute it: with
    the frame, a whole unit's bits XORed into the register when the unit
    starts and one step per bit sent (body: the bits in the order the
    register takes them); byte by byte when a byte is taken from the inbox
    (bytewise: first byte, last byte, MSB first); and either with the
    polynomial in registers (quick) or as immediates (two registers in all).
    The field is sent a byte of the value at a time."""
    pl, ph = poly & M16, poly >> 16
    quick = [("hreg", "the upper half of a check field")]
    if pl > 255:
        quick.append(("plreg", "the CRC polynomial"))
    if ph > 255:
        quick.append(("phreg", "the CRC polynomial"))

    def init(A):
        out = [("ldi %s, 0" % A, 1), ("ldi %s, 0" % fd["hreg"], 1)]
        for name, c in (("plreg", pl), ("phreg", ph)):
            if _more_reg(fd, name):
                out.append(("ldw %s, %d" % (fd[name], c), 2))
        return out

    def steps(A, n):
        code = _wide_step(fd, A)
        return [("\n".join(code), len(code))] * n

    def finish(ureg, A, fd_):
        u = fd["cur"]
        out = steps(A, t_end) if fd["left"] == len(fd["units"]) else []
        k = u.bits[0] >> 3
        out.append(("mov %s, %s" % (ureg, A if k < 2 else fd["hreg"]), 1))
        if k & 1:
            out.append(("swap %s" % ureg, 1))
        if (c0 >> (8 * k)) & 255:
            out.append(("xori %s, %d" % (ureg, (c0 >> (8 * k)) & 255), 1))
        return out

    def prep(u):
        return bit_order_prep(u.reg, u.bits[0] & 7, (u.bits[1] - u.bits[0]) if len(u.bits) > 1 else 1, 8)

    fd.update(wide=True, init=init, finish=finish, prep=prep, need_preg=False, more_regs=quick)
    modes = []
    if body is not None:
        where = dict((k, (u, gi)) for k, u, gi in sent)
        after, cover, groups = {}, {}, {}
        prev = head = None
        for k in body:
            if k is None:
                after[prev] += 1
                continue
            u, gi = where[k]
            after[k] = 0
            cover[(id(u), gi)] = k
            if (prev is not None and where[prev][0] is u and where[prev][1] == gi - 1 and not after[prev]
                    and groups[head] < 8):
                groups[head] += 1
            else:
                head = (id(u), gi)
                groups[head] = 1
            prev = k

        def on_bit(u, A, fd_):
            key = (id(u), u.gi)
            out = []
            if key in groups:
                # the bits of the unit that follow are above bit 0 of its register, in the order
                # the CRC takes them: all go into the CRC register at once
                mask = (1 << groups[key]) - 1
                flip = u.pol | ((mask & ~1) if u.base_inv else 0)
                code = (["mov r7, %s" % u.reg, "andi r7, %d" % mask] + (["xori r7, %d" % flip] if flip else [])
                        + ["xor %s, r7" % A])
                out.append(("\n".join(code), len(code)))
            return out + steps(A, 1 + after[cover[key]])

        modes.append(dict(wants_byte=lambda b: False, on_byte=None,
                          wants_bit=lambda u: (id(u), u.gi) in cover, on_bit=on_bit))
    if bytewise is not None:
        a, b, msb = bytewise

        def on_byte(bb, reg, A):
            lines = ["mov r7, %s" % reg] + (["rev8 r7"] if msb else []) + ["xor %s, r7" % A, "ldi r6, 8"]
            loop = _wide_step(fd, A)
            loop[0] = "{B}: " + loop[0]
            loop += ["djnz r6, {B}"] if len(loop) <= 15 else ["dec r6", "bne {B}"]
            return [("\n".join(lines + loop), len(lines) + 8 * len(loop))]

        modes.append(dict(wants_byte=lambda bb: a <= bb <= b, on_byte=on_byte, wants_bit=lambda u: False, on_bit=None))
    fd.update(modes[0])
    fd["alt"] = dict(modes[-1], more_regs=quick[:1])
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
    # the bits under the parity that are sent before it: each is taken as it goes out (a unit may
    # go on after the parity bit: a row of a matrix, a part of a frame)
    cover, left = set(), M
    for u in sorted(units, key=lambda u: u.first):
        if u.src[0] != "m":
            continue
        for gi, bit in enumerate(u.bits):
            k = 8 * u.src[1] + bit
            if (left >> k) & 1 and u.groups[gi][-1].ev < first_ev:
                cover.add((id(u), gi))
                left &= ~(1 << k)
    bytes_ = sorted({k >> 3 for k in range(8 * nbytes) if (M >> k) & 1})
    whole = all((M >> (8 * i)) & 0xFF == 0xFF for i in bytes_)
    text = "the parity (XOR) of %s" % ("message bytes %s" % _span(bytes_) if whole else "%d message bits (%s)" % (
        popcount(M), _mask_words(M)))
    fd = dict(kind="parity", width=1, bits=[0], inv=inv, value=value, text=text, mask=M, needs=bytes_,
              init=lambda A: [("ldi %s, 0" % A, 1)])
    by_byte = dict(wants_byte=lambda b, M=M: bool((M >> (8 * b)) & 0xFF),
                   on_byte=lambda b, reg, A, M=M: [("xor %s, %s" % (A, reg), 1)] if (M >> (8 * b)) & 0xFF == 0xFF else
                   [("mov r7, %s\nandi r7, %d\nxor %s, r7" % (reg, (M >> (8 * b)) & 0xFF, A), 3)],
                   wants_bit=lambda u: False, on_bit=None,
                   finish=lambda ureg, A, fd: [(FOLD.replace("{U}", ureg).replace("{A}", A), 14)])
    if left == 0 and cover:
        def on_bit(u, A, fd):
            fd["flips"] = fd.get("flips", 0) ^ u.pol
            return [("xor %s, %s" % (A, u.reg), 1)]

        fd.update(wants_byte=lambda b: False, on_byte=None, wants_bit=lambda u, cover=cover: (id(u), u.gi) in cover, on_bit=on_bit,
                  finish=lambda ureg, A, fd: [("mov %s, %s" % (ureg, A), 1)] + ([("xori %s, 1" % ureg, 1)] if fd.get("flips") else []),
                  alt=by_byte)
    else:
        fd.update(by_byte)
    return fd


def _mask_words(M):
    """A set of message bits in words: per byte a run of bits, or a mask."""
    out = []
    i = 0
    while M >> (8 * i):
        b = (M >> (8 * i)) & 0xFF
        if b:
            lo = (b & -b).bit_length() - 1
            hi = b.bit_length() - 1
            if b == 255:
                out.append("byte %d" % i)
            elif b == (1 << (hi + 1)) - (1 << lo):
                out.append("bit%s of byte %d" % (" %d" % lo if lo == hi else "s %d to %d" % (hi, lo), i))
            else:
                out.append("bits 0x%02X of byte %d" % (b, i))
        i += 1
    return ", ".join(out)


def explain(rows, msgs, aff, units, nbytes, depth=0, loose=False):
    """loose: also take a stretch of up to 16 bits as any XOR of masked and
    shifted message bytes (h_shift_xor), the reading for bits that follow
    several message bits each and have no other structure."""
    tick()
    w = len(rows)
    if w > 64:
        return None
    fd = explain_one(rows, msgs, aff, units, nbytes, loose)
    if fd is not None:
        return [(fd, rows)]
    if w >= 2 and depth < 2:
        # two fields one after the other
        for cut in ([16] if loose else []) + ([w // 2] if w % 2 == 0 else []) + [w - 1, 1, 8, w - 8, 16, w - 16]:
            if 0 < cut < w:
                a = explain(rows[:cut], msgs, aff, units, nbytes, depth + 1, loose) if cut > 1 else None
                if cut == 1:
                    one = explain_one(rows[:1], msgs, aff, units, nbytes)
                    a = [(one, rows[:1])] if one else None
                b = explain(rows[cut:], msgs, aff, units, nbytes, depth + 1, loose) if a else None
                if a and b:
                    return a + b
    return None


def explain_one(rows, msgs, aff, units, nbytes, loose=False):
    for h in (h_parity, h_xor_bytes, h_xor_fold, h_crc, h_sum_terms, h_sum, h_sum1c, h_sum_sent, h_fletcher) + (
            (h_shift_xor,) if loose else ()):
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


# ---------------------------------------------------------------- more check fields: pieces, sent bytes, pairs of sums

def h_xor_fold(rows, msgs, aff, units, nbytes):
    """The XOR of equal pieces of bytes that are narrower than a byte: half
    bytes (the column parities of a matrix of half bytes) or pairs of bits
    (one parity over the even bits and one over the odd ones). One register
    collects the XOR of the bytes; it is folded when the field is sent."""
    w = len(rows)
    if w not in (2, 4) or any(g["mask"] is None for g in rows):
        return None
    pm = (1 << w) - 1
    for bits in mappings(w):
        pieces, ok = [], True
        for p in range(0, 8 * nbytes, w):
            fr = sum(1 << j for j in range(w) if p + j in aff.free)
            sub = [(g["mask"] >> p) & pm & ~fr for g in rows]
            if not any(sub):
                continue
            if all(sub[r] == (1 << bits[r]) & ~fr for r in range(w)):
                pieces.append(p)
            else:
                ok = False
                break
        if not ok or len(pieces) < 2:
            continue

        def value(m, pieces=pieces):
            mb, v = msg_bits(m), 0
            for p in pieces:
                v ^= (mb >> p) & pm
            return v

        inv = check_value(rows, msgs, value, bits)
        if inv is None:
            continue
        bmask = {}
        for p in pieces:
            bmask[p >> 3] = bmask.get(p >> 3, 0) | (pm << (p & 7))
        S = sorted(bmask)
        whole = all(bmask[i] == 255 for i in S)
        name = "half bytes" if w == 4 else "pairs of bits"
        text = "the XOR of the %s of message bytes %s" % (name, _span(S)) if whole else "the XOR of %d %s: %s" % (
            len(pieces), name, ", ".join("bits %d to %d of byte %d" % ((p & 7) + w - 1, p & 7, p >> 3) for p in pieces))
        text += (" (four column parities: bit j of the field is the parity of bit j of every half byte)" if w == 4 else
                 " (two parities: bit 0 of the field over the even bits, bit 1 over the odd bits)")
        fold = ["mov r7, {U}", "shr r7", "shr r7", "shr r7", "shr r7", "xor {U}, r7"]
        if w == 2:
            fold += ["mov r7, {U}", "shr r7", "shr r7", "xor {U}, r7"]
        return dict(kind="xor", width=w, bits=bits, inv=inv, value=value, S=S, needs=S, text=text,
                    init=lambda A: [("ldi %s, 0" % A, 1)],
                    wants_byte=lambda b, bmask=bmask: b in bmask,
                    on_byte=lambda b, reg, A, bmask=bmask: [("xor %s, %s" % (A, reg), 1)] if bmask[b] == 255 else
                    [("mov r7, %s\nandi r7, %d\nxor %s, r7" % (reg, bmask[b], A), 3)],
                    wants_bit=lambda u: False,
                    finish=lambda ureg, A, fd, fold=fold: [("mov %s, %s" % (ureg, A), 1)] + [
                        ("\n".join(fold).replace("{U}", ureg), len(fold))])
    return None


def _shift_code(s):
    """Instructions that move a byte in r7 (upper half clear) s places up
    (down when s is below 0)."""
    if s < 0:
        return ["shr r7"] * -s
    if s >= 8:
        return ["swap r7"] + ["shl r7"] * (s - 8)
    if s >= 5:
        return ["swap r7"] + ["shr r7"] * (8 - s)
    return ["shl r7"] * s


def h_shift_xor(rows, msgs, aff, units, nbytes):
    """The loosest reading of a field of up to 16 bits: every bit is the XOR
    of some message bits, and the field is written as the XOR of message
    bytes, each masked and moved up or down some places (a value sent in
    Gray code is the value XORed with itself one place down). What each bit
    follows is what the fit over all recordings found; this only finds the
    cheapest way to compute it."""
    w = len(rows)
    if not 2 <= w <= 16 or any(not g["mask"] for g in rows):
        return None
    best = None
    for bits in mappings(w):
        terms = {}
        for r, g in enumerate(rows):
            mk, k = g["mask"], 0
            while mk:
                if mk & 1:
                    key = (k >> 3, bits[r] - (k & 7))
                    terms[key] = terms.get(key, 0) | (1 << (k & 7))
                mk >>= 1
                k += 1
        code = {}
        for (i, sft), mask in sorted(terms.items()):
            room = sum(1 << j for j in range(8) if 0 <= j + sft < w)
            if sft == 0 and mask == room == 255:
                code.setdefault(i, []).append("xor {A}, {R}")
            else:
                code.setdefault(i, []).extend(["mov r7, {R}"] + (["andi r7, %d" % mask] if mask != room else [])
                                              + _shift_code(sft) + ["xor {A}, r7"])
        cost = sum(len(c) for c in code.values())
        if best is None or cost < best[0]:
            best = (cost, bits, terms, code)
    cost, bits, terms, code = best
    if cost > 160:
        return None

    def value(m, terms=terms):
        v = 0
        for (i, sft), mask in terms.items():
            x = m[i] & mask
            v ^= (x << sft) if sft >= 0 else (x >> -sft)
        return v & ((1 << w) - 1)

    inv = check_value(rows, msgs, value, bits)
    if inv is None:
        return None
    S = sorted(code)
    words = []
    for (i, sft), mask in sorted(terms.items()):
        words.append("byte %d%s%s" % (i, "" if mask == 255 else " (bits 0x%02X)" % mask,
                                      "" if not sft else " moved %s %d" % ("up" if sft > 0 else "down", abs(sft))))
    shifts = {}
    for i, sft in terms:
        shifts.setdefault(i, []).append(sft)
    gray = all(len(v) == 2 and abs(v[0] - v[1]) == 1 for v in shifts.values())
    text = "every bit the XOR of %s message bits: in all, the XOR of %s%s" % (
        "two" if all(popcount(g["mask"]) == 2 for g in rows) else "several", ", ".join(words),
        " (the value XORed with itself one place down: a Gray code)" if gray else "")
    return dict(kind="xor", width=w, bits=bits, inv=inv, value=value, S=S, needs=S, text=text,
                init=lambda A: [("ldi %s, 0" % A, 1)],
                wants_byte=lambda b: b in code,
                on_byte=lambda b, reg, A: [("\n".join(code[b]).replace("{A}", A).replace("{R}", reg), len(code[b]))],
                wants_bit=lambda u: False,
                finish=lambda ureg, A, fd: [("mov %s, %s" % (ureg, A), 1)])


def _fold255(s):
    s = (s & 255) + (s >> 8)
    return (s & 255) + (s >> 8)


def h_sum_sent(rows, msgs, aff, units, nbytes):
    """A checksum over the bytes as they are sent, one of which holds
    computed bits (an address under parity bits): an arithmetic sum of
    message bytes and of bits of fields sent earlier, each such bit with
    the weight of the place it has in its byte (a power of two). Modulo
    256, or with every carry out of 8 bits added back in."""
    w = len(rows)
    if w != 8:
        return None
    first_ev = rows[0]["sites"][0].ev
    fbits = []
    for u in sorted(units, key=lambda u: u.first):
        if u.src[0] == "f" and u.lastev < first_ev and u.src[1]["width"] <= 4:
            for gi, bit in enumerate(u.bits):
                if not any(x[0] is u.src[1] and x[1] == bit for x in fbits):
                    fbits.append((u.src[1], bit, u, gi))
    if not 1 <= len(fbits) <= 3:
        return None
    R = len(msgs)
    F = [[(fd["value"](m) >> bit) & 1 for m in msgs] for fd, bit, _, _ in fbits]
    dirty = set()
    for fd, _, _, _ in fbits:
        dirty |= set(fd.get("needs") or ())
    base = msgs[0]
    varies = [i for i in range(nbytes) if any(m[i] != base[i] for m in msgs)]
    options = [None] + [(p, flip) for p in range(8) for flip in (0, 1)]
    for bits in mappings(8):
        for comp in (0, 1):
            V = []
            for k in range(R):
                v = 0
                for r, g in enumerate(rows):
                    v |= ((g["vec"] >> k) & 1) << bits[r]
                V.append(v ^ (255 if comp else 0))
            for mod in (256, 255):
                cand = {}
                for k, m in enumerate(msgs):
                    diff = [i for i in range(nbytes) if m[i] != base[i]]
                    if len(diff) != 1 or diff[0] in dirty:
                        continue
                    i = diff[0]
                    okc = {kc for kc in ((0, 1, -1) if mod == 256 else (0, 1)) if (kc * (m[i] - base[i]) - (V[k] - V[0])) % mod == 0}
                    cand[i] = cand.get(i, {0, 1, -1}) & okc
                if any(not c for c in cand.values()):
                    continue
                fixed, amb = {}, []
                for i in varies:
                    c = cand.get(i, {0, 1, -1} if mod == 256 else {0, 1})
                    if len(c) == 1:
                        fixed[i] = next(iter(c))
                    else:
                        amb.append((i, sorted(c, key=abs)))
                if len(amb) > 4:
                    continue
                combos = [dict(fixed)]
                for i, c in amb:
                    combos = [dict(list(co.items()) + [(i, x)]) for co in combos for x in c]
                for co in combos:
                    tick()
                    T = [sum(co[i] * m[i] for i in co) for m in msgs]
                    res = [(V[k] - T[k]) % mod for k in range(R)]
                    picks = [[]]
                    for f in range(len(fbits)):
                        picks = [x + [o] for x in picks for o in options]
                    for pick in picks:
                        if not any(pick):
                            continue
                        c0 = None
                        for k in range(R):
                            x = (res[k] - sum((F[f][k] ^ o[1]) << o[0] for f, o in enumerate(pick) if o)) % mod
                            if c0 is None:
                                c0 = x
                            elif x != c0:
                                break
                        else:
                            def value(m, co=co, c0=c0, pick=pick, mod=mod, comp=comp):
                                v = c0 + sum(co[i] * m[i] for i in co)
                                for f, o in enumerate(pick):
                                    if o:
                                        v += ((((fbits[f][0]["value"](m)) >> fbits[f][1]) & 1) ^ o[1]) << o[0]
                                if mod == 256:
                                    v %= 256
                                else:
                                    v = _fold255(v % 65536 if v >= 0 else v % 255)
                                return v ^ (255 if comp else 0)

                            if check_value(rows, msgs, value, bits) != [0] * 8:
                                continue
                            return _sum_sent_field(fbits, pick, co, c0, mod, comp, bits, value)
    return None


def _sum_sent_field(fbits, pick, co, c0, mod, comp, bits, value):
    plus = [i for i in sorted(co) if co[i] == 1]
    minus = [i for i in sorted(co) if co[i] == -1]
    parts = ["%d" % c0]
    if plus:
        parts.append("message bytes %s" % _span(plus))
    where = {}
    for f, o in enumerate(pick):
        if o:
            fd, bit, u, gi = fbits[f]
            where[(id(u), gi)] = o
            parts.append("%d times %sbit %d of check field %d" % (1 << o[0], "the complement of " if o[1] else "", bit, fd["index"]))
    text = "the arithmetic sum of " + ", ".join(parts)
    if minus:
        text += ", less message bytes %s" % _span(minus)
    text += (", modulo 256" if mod == 256 else ", with every carry out of 8 bits added back in") + (", complemented" if comp else "")
    text += " (a sum over the bytes as sent: the bits of the earlier fields count with the place they have in their byte)"

    def on_bit(u, A, fd):
        p, flip = where[(id(u), u.gi)]
        code = ["mov r7, %s" % u.reg, "andi r7, 1"] + (["xori r7, 1"] if u.pol ^ flip else [])
        if p:
            code += ["neg r7", "andi r7, %d" % (1 << p)]
        code.append("add %s, r7" % A)
        return [("\n".join(code), len(code))]

    def finish(ureg, A, fd):
        code = ["mov %s, %s" % (ureg, A)]
        if mod == 255:
            code += ["mov r7, %s" % ureg, "swap r7", "andi r7, 255", "andi %s, 255" % ureg, "add %s, r7" % ureg] * 2
        if comp:
            code.append("xori %s, 255" % ureg)
        return [("\n".join(code), len(code))]

    return dict(kind="sum", width=8, bits=bits, inv=[0] * 8, value=value, text=text, needs=[i for i in sorted(co) if co[i]],
                init=lambda A: [("ldi %s, %d" % (A, c0), 1)],
                wants_byte=lambda b: bool(co.get(b)),
                on_byte=lambda b, reg, A: [(("add %s, %s" if co[b] == 1 else "sub %s, %s") % (A, reg), 1)],
                wants_bit=lambda u: (id(u), u.gi) in where, on_bit=on_bit, finish=finish)


def h_fletcher(rows, msgs, aff, units, nbytes):
    """Two check bytes sent together: the sum of a run of message bytes and
    the sum of the running sums (the first byte counts once for every byte
    of the run, the last once), both modulo 256 or both modulo 255."""
    if len(rows) != 16:
        return None
    R = len(msgs)
    base = msgs[0]
    for bits in mappings(16):
        W = []
        for k in range(R):
            v = 0
            for r, g in enumerate(rows):
                v |= ((g["vec"] >> k) & 1) << bits[r]
            W.append(v)
        for swap in (0, 1):
            V1 = [(v >> 8) if swap else (v & 255) for v in W]
            V2 = [(v & 255) if swap else (v >> 8) for v in W]
            for mod, zero in ((256, 0), (255, 0), (255, 255)):
                if mod == 255 and (255 in V1 + V2) != (zero == 255):
                    continue
                S = []
                for i in range(nbytes):
                    d = [(V1[k] - V1[0] - (m[i] - base[i])) % mod == 0 for k, m in enumerate(msgs)
                         if [j for j in range(nbytes) if m[j] != base[j]] == [i]]
                    if d and all(d):
                        S.append(i)
                if len(S) < 2 or S != list(range(S[0], S[-1] + 1)):
                    continue
                a, b = S[0], S[-1]
                c1 = (V1[0] - sum(base[i] for i in S)) % mod
                c2 = (V2[0] - sum((b - i + 1) * base[i] for i in S)) % mod

                def red(x, mod=mod, zero=zero):
                    x %= mod
                    return zero if mod == 255 and x == 0 and zero else x

                def value(m, a=a, b=b, c1=c1, c2=c2, red=red, swap=swap):
                    s1 = red(c1 + sum(m[i] for i in range(a, b + 1)))
                    s2 = red(c2 + sum((b - i + 1) * m[i] for i in range(a, b + 1)))
                    return (s1 << 8 | s2) if swap else (s2 << 8 | s1)

                if any(value(m) != W[k] and not (mod == 255 and zero and 0 in (V1[k], V2[k])) for k, m in enumerate(msgs)):
                    continue
                if check_value(rows, msgs, value, bits) != [0] * 16:
                    continue
                fd = _fletcher_field(a, b, c1, c2, mod, zero, swap, bits, value)
                if fd is not None and mod == 255 and not any(v in (0, 255) for v in V1 + V2):
                    fd["text"] += (" (no recording has a sum that is a multiple of 255, so whether such a sum is "
                                   "sent as 0 or as 255 is not known: 0 is assumed)")
                return fd
    return None


def _fletcher_field(a, b, c1, c2, mod, zero, swap, bits, value):
    n = b - a + 1
    fd = {}
    # the sums are kept unreduced in 16 bits; where they could overflow, the second is brought
    # below 511 after every byte
    tight = mod == 255 and c2 + n * c1 + 255 * n * (n + 1) // 2 > 65535
    if mod == 255 and c1 + 255 * n > 65535:
        return None

    def on_byte(bb, reg, A):
        code = ["add %s, %s" % (A, reg), "add %s, %s" % (fd["sreg"], A)]
        if tight:
            code += ["mov r7, {S}", "swap r7", "andi r7, 255", "andi {S}, 255", "add {S}, r7"]
        return [("\n".join(code).replace("{S}", fd["sreg"]), len(code))]

    def finish(ureg, A, fd_):
        first = ((fd["cur"].bits[0] >> 3) == 0) != bool(swap)
        code = ["mov {U}, %s" % (A if first else fd["sreg"])]
        if mod == 255:
            code += ["mov r7, {U}", "swap r7", "andi r7, 255", "andi {U}, 255", "add {U}, r7"] * 2
            if not zero:
                # 255 is 0: one more than 255 carries into the upper half
                code += ["mov r7, {U}", "addi r7, 1", "swap r7", "andi r7, 255", "add {U}, r7", "andi {U}, 255"]
        return [("\n".join(code).replace("{U}", ureg), len(code))]

    def prep(u):
        return bit_order_prep(u.reg, u.bits[0] & 7, (u.bits[1] - u.bits[0]) if len(u.bits) > 1 else 1, 8)

    text = ("two check bytes over message bytes %d to %d: the sum of %d and the bytes, and the sum of %d and the "
            "running sums after each byte (the first byte counts %d times, the last once), both modulo %d%s; the %s is "
            "sent first" % (a, b, c1, (c2 - n * c1) % mod, n, mod, " with 255 for 0" if zero else "",
                            "sum of sums" if swap == (bits[0] < 8) else "plain sum"))
    fd.update(kind="sum", width=16, bits=bits, inv=[0] * 16, value=value, text=text, needs=list(range(a, b + 1)),
              wide=True, prep=prep, more_regs=[("sreg", "the sum of the sums")],
              init=lambda A: [("ldi %s, %d" % (A, c1), 1), ("ldi %s, %d" % (fd["sreg"], (c2 - n * c1) % mod), 1)],
              wants_byte=lambda bb: a <= bb <= b, on_byte=on_byte, wants_bit=lambda u: False, finish=finish)
    return fd


def learn_model(case, model, singles, aff, log):
    recs = case["recs"]
    multis = [r for r in recs if len(r.msgs) > 1]
    P = find_continuous(model, singles)
    for P in ([P] if P else []) + [x for x in case.get("periods", ()) if x != P]:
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
    enough_runs(case, aff, sites, fields)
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
            if getattr(model, "grid", None):
                gap = grid_gap(model, q, sorted(gaps)[len(gaps) // 2])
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
        gap, guessed_gap = safe_gap(case, model, singles, q, gap)
    log("a message starts at change %d of %d; gap %s" % (q, len(model.events), gap))
    shape_tail_check(model, multis)
    header = ["; written by keyerlearn.py from recordings; clock %d Hz" % case["clk"]]
    errors = []
    # from a frame's first change to the next frame's, on the timeline where every length is the short one
    period = None if gap is None else model.events[-1]["t"] - model.events[q]["t"] + gap
    loose, snaps = self_check_tolerance(model)
    dead = set()
    cands = []
    fails = []
    plain_only = False
    with_k = const_units(case, model, units, q)
    with_k2 = const_units(case, model, units, q, True)
    if with_k2 is not None and with_k is not None and \
            [(u.src, len(u.groups)) for u in with_k2[1]] == [(u.src, len(u.groups)) for u in with_k[1]]:
        with_k2 = None
    def check_all():
        """An arrangement is written with the means that make a program smaller
        and without: the smallest program that reproduces the recordings is
        taken (None: none does)."""
        nonlocal plain_only
        renumber(model, units)
        built = len(cands)
        cands.sort(key=lambda x: x[:2])
        failed = 0
        best = None
        for _, _, opts, text, words, notes in cands:
            if (failed or best) and not opts.get("plain"):
                continue                   # after a variant that does not reproduce them, the arrangement as it is
            notes["quiet"] = max(1, (gap or 0) - 2 * case.get("wobble", 0))
            limit = max(max(2, tol, opts.get("skew", 0)) + opts["snap"], loose)
            ok, worst, why = verify(case, words, notes, limit)
            log("attempt %s: %d words, %s" % (opts["name"], len(words), "reproduces the recordings (worst %d)" % worst if ok else why))
            if ok:
                notes["skew"] = opts.get("skew", 0)
                notes["limit"] = limit
                notes["how"] = written_how(opts, text)
                res = dict(model=model, units=units, fields=fields, q=q, gap=gap, guessed_gap=guessed_gap, text=text, words=len(words),
                           worst=worst, notes=notes, sites=sites, aff=aff, singles=singles, multis=multis)
                if best is None:
                    best = res
                    if worst == 0 or opts.get("plain"):
                        break
                    continue               # a smaller program that is not to the cycle: is the plain one closer?
                if worst < best["worst"]:
                    best = res
                break
            if why not in errors:
                errors.append(why)
            failed += 1
            if opts.get("plain") and best is None:
                plain_only = True          # the reading is at fault, not the way the program is written
        if best is None:
            # what the arrangement ended at, for hopeless: the size of its smallest program if none was
            # small enough, and where the arrangement as it is ended
            sizes = [re.match(r"the program has (\d+) words", w) for o, w in fails]
            if not built and fails and all(sizes):
                hopeless(fails[0][0], fields, dead, "the program has %d words" % min(int(m.group(1)) for m in sizes), len(model.events))
            for o, w in fails:
                if o.get("plain") and not w.startswith("the program has"):
                    hopeless(o, fields, dead, w, len(model.events))
        del cands[:]
        del fails[:]
        return best

    for opts in with_merge(with_variants(attempts(snaps))):
        if time.time() - _T0[0] > BUDGET / 4:
            plain_only = True              # time is short: the arrangements as they are
        if hopeless(opts, fields, dead) or (opts.get("consts") is True and with_k is None) or \
                (plain_only and not opts.get("plain")):
            if opts.get("last", True):
                best = check_all()
                if best is not None:
                    return best
            continue
        m_, units_ = ((opts["consts"] == 2 and with_k2) or with_k or (model, units)) if opts.get("consts") else (model, units)
        opts["fixed"] = None if m_ is model else "bits" if opts["consts"] == 2 and with_k2 else "bytes"
        try:
            tick()
            renumber(m_, units_)
            for u in units_:
                u.started = False
            opts["gap"] = gap
            opts["skew"] = 0
            init_nodes, frame_nodes = linearise(case, m_, units_, fields, q, opts)
            init_nodes = compress(init_nodes, snap=opts["snap"])
            frame_nodes = compress(frame_nodes, snap=opts["snap"])
            if opts.get("merge"):
                frame_nodes = merge_loops(frame_nodes, opts["snap"], opts)
            if opts.get("share"):
                share([frame_nodes], opts["snap"], depth=opts["depth"])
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
            cands.append((len(words), len(cands), opts, text, words, notes))
        except Late as e:
            if str(e) not in errors:
                errors.append(str(e))
            log("attempt %s: %s" % (opts["name"], e))
            fails.append((opts, str(e)))
        if not opts.get("last", True):
            continue
        best = check_all()
        if best is not None:
            return best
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
        if "R6" in text and regs.open6:
            regs.open6[0] = min(regs.open6[0], ready)
        if "r6" in text:
            scratch6.append((ready, deadline))
        w = count_words(text)
        F.append(dict(k="f", text=text, ready=ready, deadline=deadline, slots=w if slots is None else slots, words=w))
        return ready

    regs = Regs(opts["pool"], opts.get("live"))
    scratch6 = []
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
    streams = []
    for u in order:
        active = [a for a in active if a.lastev >= u.first]
        taken = {a.reg for a in active}
        idle = [a.reg for a in order if a.reg not in taken and a.reg != "r0" and a.lastev < u.first and a.first < u.first]
        if "r0" not in taken:
            u.reg = "r0"
        elif idle and opts.get("reuse"):
            u.reg = idle[-1]
        elif opts.get("live"):
            u.reg = None               # taken when the unit starts, given back after its last bit
        else:
            STREAM_IDLE[0] = STREAM_IDLE[0] or bool(idle)
            # a register of an earlier second stream that has ended serves again
            u.reg = next((r for r in streams if r not in taken), None)
            if u.reg is None:
                u.reg = regs.get("a second stream of bits")
                streams.append(u.reg)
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
        fd["lent"] = False
        if opts.get("alt") and fd.get("alt"):
            fd.update(fd["alt"])
    hold = {}
    popped = [0]
    regfree = {}
    number_users(ev, by_byte)

    def fd_reg(fd, i):
        if fd["width"] > 16 and not fd.get("wide"):
            raise Decline("check field %d is %s; a register of the chip holds 16 bits and the program generator "
                          "does not compute a wider field" % (fd["index"], fd["text"]))
        if fd["reg"] is None:
            fd["reg"] = regs.get("a check field")
            for name, what in fd.get("more_regs", ()):
                fd[name] = regs.get(what)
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
        sc = "r7" if "R6" in opts["pool"] else "r6"         # where r6 holds data, r7 is the scratch register
        if R is not None and src is None and hooks and sc == "r7":
            R = None                                        # the hooks' own scratch register is r7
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
            text = "\n".join(["pop %s" % sc if src is None else "mov %s, %s" % (sc, src), "swap %s" % sc] + clean(R) + ["or %s, %s" % (R, sc)])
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
        if u.reg is None and u.src[0] == "f" and u.src[1]["left"] == 1 and u.src[1]["reg"] is not None:
            # the last sending of a check field: where its value is only moved to the register it
            # is sent from, it is sent from the register it was computed in
            u.src[1]["cur"] = u
            code = [t for t, _ in u.src[1]["finish"]("rU", "rA", u.src[1])]
            k = code.index("mov rU, rA") if "mov rU, rA" in code else None
            if k is not None and not any("rU" in t for t in code[:k]) and not any("rA" in t for t in code[k + 1:]):
                u.reg = u.src[1]["reg"]
                u.src[1]["lent"] = True
                lent.setdefault(u.lastev, []).append(u)
        if u.reg is None:
            u.reg = regs.get("a second stream of bits")
            lent.setdefault(u.lastev, []).append(u)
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
        elif u.src[0] == "k":
            val = u.src[1] ^ (((1 << u.src[2]) - 1) if u.base_inv else 0)
            ready = chain(("ldi %s, %d" if val < 256 else "ldw %s, %d") % (u.reg, val), (u.reg,), ready, i)
            width = u.src[2]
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
            fd["cur"] = u
            for text, slots in fd["finish"](u.reg, A, fd):
                if text != "mov %s, %s" % (A, A):
                    ready = chain(text, (u.reg, A), ready, i, slots)
            fd["left"] -= 1
            if fd["left"] == 0:
                if not fd.get("lent"):
                    regs.put(A)
                if fd["preg"]:
                    regs.put(fd["preg"])
                for name, _ in fd.get("more_regs", ()):
                    regs.put(fd[name])
            width = fd["width"]
        step = (u.bits[1] - u.bits[0]) if len(u.bits) > 1 else 1
        prep = bit_order_prep(u.reg, u.bits[0], step, width)
        if u.src[0] == "f" and u.src[1].get("prep"):
            prep = u.src[1]["prep"](u)
        if u.base_inv and u.src[0] != "k":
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

    def port_write(i0, idxs, img):
        """Pins of the uio port that change in one cycle: one OUTB. The byte
        is put together in r7 in the slots just before the write."""
        ilast = idxs[-1]
        byu = []
        for j in idxs:
            x = ev[j]
            if x["w"] == "c":
                img |= x["v"] << pads[x["ch"]]
                if x["ch"] in lvlreg:
                    fix[x["ch"]] = (x["v"], ilast + 1)
            else:
                for it in byu:
                    if it[0] is x["site"].unit:
                        it[1].append((x["site"], pads[x["ch"]]))
                        break
                else:
                    byu.append((x["site"].unit, [(x["site"], pads[x["ch"]])]))
            chan_free[x["ch"]] = ilast + 1
        code = []
        flip = 0
        for _, ss in byu:
            ss.sort(key=lambda x: x[0].gi)
            u, _ = use(ss[0][0], i0)
            g0 = ss[0][0].gi
            up, down = {}, {}
            turned = [s.inv != (u.pol if s.gi == g0 else u.base_inv) for s, _ in ss]
            dmax = ss[-1][0].gi - g0
            if len(ss) == 2 and dmax == 0 and abs(ss[0][1] - ss[1][1]) == 1 and turned[0] != turned[1]:
                # one bit, upright on one pin and inverted on its neighbour: 1 or 2, moved to the pair's place
                r = "r6" if code else "r7"
                low = min(ss[0][1], ss[1][1])
                code += ["mov %s, %s" % (r, u.reg), "andi %s, 1" % r]
                code += ["addi %s, 1" % r] if turned[0 if ss[0][1] == low else 1] else ["neg %s" % r, "addi %s, 2" % r]
                code += ["shl %s" % r] * low + (["or r7, r6"] if r == "r6" else [])
                ss = []
            for (s, pad), tv in zip(ss, turned):
                d = s.gi - g0
                if tv:
                    flip |= 1 << pad
                up.setdefault(pad - d, []).append(pad)
                down.setdefault(pad + d, []).append(pad)
            rising = len(up) <= len(down) or dmax > 7
            for k, pds in sorted((up if rising else down).items()):
                r = "r6" if code else "r7"
                code.append("mov %s, %s" % (r, u.reg))
                if rising:
                    code += ["shl %s" % r] * k + ["shr %s" % r] * -k
                else:
                    code.append("rev8 %s" % r)                      # bit d of the register is now bit 7 - d
                    code += ["shr %s" % r] * (7 - k) + ["shl %s" % r] * (k - 7)
                code.append("andi %s, %d" % (r, sum(1 << x for x in pds)))
                if r == "r6":
                    code.append("or r7, r6")
            u.last_site = ilast
            regfree[u.reg] = ilast + 1
            later = [x.ev for g in u.groups for x in g if x.ev > ilast]
            if dmax and (later or any(fd["wants_bit"](u) and fd["left"] > 0 for fd in fields)):
                # the bits that went out together are shifted away one by one afterwards
                D = min(later) if later else ilast + 1
                for _ in range(dmax):
                    flush_bit(u, D)
                    u.ready = chain("shr %s" % u.reg, (u.reg,), ilast + 1, D)
                    u.gi += 1
                    u.pol = u.base_inv
                    u.shifted = False
                    u.pending = True
        if not code:
            code = ["ldi r7, %d" % img]
        else:
            code += (["xori r7, %d" % flip] if flip else []) + (["ori r7, %d" % img] if img else [])
        return dict(k="w", t=ev[i0]["t"], text="\n".join(code + ["outb r7"]), words=len(code) + 1, lead=len(code),
                    slots=len(code) + 1)

    par = {} if opts.get("noport") or case.get("noport") else port_groups(ev, pads, model.init, q)
    if par:
        PORT_SEEN[0] = True
    par_rest = set(j for idxs, _ in par.values() for j in idxs[1:])
    timed = []
    lent = {}
    for i, e in enumerate(ev):
        regs.now = i
        for u in lent.get(i - 1, ()):
            # a second stream of bits has ended: its register is free again, unless a check
            # field still has to take its last bit from it
            if not (u.pending and any(fd["wants_bit"](u) and fd["left"] > 0 for fd in fields)):
                regs.put(u.reg)
                regfloor[u.reg] = max(regfloor.get(u.reg, 0), i)
        if i in par:
            timed.append(port_write(i, *par[i]))
            continue
        if i in par_rest:
            timed.append(dict(k="w", t=e["t"], text="", words=0, slots=1, null=True))     # written with the one before
            continue
        ch = e["ch"]
        pad = pads[ch]
        if e.get("num") is not None:
            number_wait(e["num"], i, by_byte, hold, pop_through, chain, unkeep, opts)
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
            if e.get("numc") is not None:
                code = number_pulses(e, i, by_byte, hold, pop_through, regfloor, unkeep, opts)
            elif cs is None:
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
            if code[-1] == "beq {BZ}":
                node["text"] += "\n{BZ}:"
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
    if opts.get("late"):
        place_late(F, caps, gaps, reserve)
        if opts.get("fold"):
            fold_runs(gaps, caps, reserve, timed)
        p = len(byready)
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
    if "R6" in regs.given:
        # r6 holds data in this arrangement: nothing may use it as scratch while it does
        spans = regs.spans6 + ([(regs.open6[0], n)] if regs.open6 else [])
        uses = scratch6 + [(g, g) for g, x in enumerate(timed) if "r6" in x["text"]]
        if any(a <= hi and lo <= b for a, b in uses for lo, hi in spans):
            raise Late("r6 cannot hold data: the program needs it as scratch at the same time")
    init_nodes, frame_nodes = list(setup), []
    for g in range(n + 1):
        dst = init_nodes if g < q else frame_nodes
        dst += gaps[g]
        if g < n and not timed[g].get("null"):
            dst.append(timed[g])
    return init_nodes, frame_nodes


def place_late(F, caps, gaps, reserve):
    """The register work, each piece in the last gap that has room for it
    before the write that needs it (linearise's own placing takes the
    first): what a byte needs is then done just before that byte, the
    first as the others, and the bytes of a frame are one loop."""
    n = len(gaps) - 1
    bydead = sorted(range(len(F)), key=lambda j: (-F[j]["deadline"], -j))
    heap = []
    p = 0
    for g in range(n, -1, -1):
        while p < len(bydead) and F[bydead[p]]["deadline"] >= g:
            j = bydead[p]
            heapq.heappush(heap, (-F[j]["ready"], -j))
            p += 1
        used = 0
        while heap:
            r, j = -heap[0][0], -heap[0][1]
            f = F[j]
            fits = used + f["slots"] <= caps[g] - reserve
            if not fits and r < g and used + f["slots"] <= caps[g]:
                # room is kept free for loop control only while an earlier gap can still take this
                fits = not any(caps[h] - reserve >= f["slots"] for h in range(max(r, g - 64), g))
            if r >= g or fits:
                heapq.heappop(heap)
                gaps[g].insert(0, f)
                used += f["slots"]
            else:
                break


def fold_runs(gaps, caps, reserve, timed):
    """The same one-word register operation four or more times in a row (a
    byte shifted to its place) becomes a counted loop of three words, where
    the wave leaves room for the slots that takes (2 a round and 1, for 1 a
    round) at every place the same run stands, and r7, the counter, holds
    nothing: the next operation that names r7 after the run must load it."""
    flat = []
    for g, lst in enumerate(gaps):
        flat += [(g, k) for k in range(len(lst))]
        if g < len(timed):
            flat.append((g, None))

    def text_at(x):
        return timed[x[0]]["text"] if x[1] is None else gaps[x[0]][x[1]]["text"]

    def dead7(p):
        for x in flat[p:]:
            m = re.search(r"^.*\br7\b.*$", text_at(x), re.M)
            if m:
                return re.match(r"\s*(\{\w+\}:\s*)?(mov|ldi|ldw|pop) r7\b", m.group(0)) is not None
        return True

    runs = {}
    p = 0
    while p < len(flat):
        g, k = flat[p]
        nd = None if k is None else gaps[g][k]
        if nd is None or nd["words"] != 1 or nd["slots"] != 1 or "\n" in nd["text"] or "{" in nd["text"] or \
                re.search(r"\br7\b|\b(pop|push|call|ret|jmp|bra|delay)\b", nd["text"]):
            p += 1
            continue
        e = p
        while e < len(flat) and flat[e][0] == g and flat[e][1] is not None and gaps[g][flat[e][1]]["text"] == nd["text"]:
            e += 1
        if e - p >= 4:
            runs.setdefault((nd["text"], e - p), []).append((g, k, dead7(e)))
        p = e
    room = {}
    todo = []
    for (text, n), places in sorted(runs.items()):
        for g, k, dead in places:
            room[g] = room.get(g, caps[g] - reserve - sum(f["slots"] for f in gaps[g])) - (n + 1)
        if all(dead and room[g] >= 0 for g, k, dead in places):
            todo += [(g, k, n) for g, k, dead in places]
        else:
            for g, k, dead in places:
                room[g] += n + 1
    for g, k, n in sorted(todo, key=lambda x: (x[0], -x[1])):      # from the back: the places before stay
        gaps[g][k:k + n] = [dict(gaps[g][k], text="ldi r7, %d\n{X}: %s\ndjnz r7, {X}" % (n, gaps[g][k]["text"]),
                                 words=3, slots=2 * n + 1)]


# ---------------------------------------------------------------- code: folding repeats into loops

def node_time(nd):
    return nd.get("t")


def node_key(nd):
    """What a node does, without its times."""
    if nd["k"] == "loop":
        return ("loop", nd["n"], nd["sig"])
    if nd["k"] == "call":
        return ("call", nd["sub"]["name"])
    return (nd["k"], nd["text"])


def node_words(nd):
    if nd["k"] == "loop":
        return sum(node_words(x) for x in nd["body"]) + 3
    if nd["k"] == "call":
        return 1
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
        self.subs = {}             # shared stretches called so far: name -> [sub, slots]
        self.keep6 = False         # r6 holds data: waits count in r7 only

    def fork(self):
        e = Emit(True)
        e.now, e.shift, e.nlab = self.now, self.shift, [0]
        e.subs = self.subs
        e.keep6 = self.keep6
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
            self.put("\n".join(self.pad_code(n)), n)

    def pad_code(self, n):
        return pad_code7(n) if self.keep6 else pad_code(n)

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
        elif nd["k"] == "call":
            x = 0 if call_inline(nd) else 1 + nd["sub"]["outer"]
            if nd["t"] is not None:
                return n + x + lead_slots(nd["sub"]["body"])
            n += lead_slots(nd["sub"]["body"]) + (x + 1 if x else 0)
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
        if nd["k"] == "call" and nd["t"] is not None:
            return last_time(nd["sub"]["body"]) + nd["D"]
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
            elif nd["k"] == "call":
                emit_call(E, nd, depth)
                prev = nd
            else:
                emit_loop(E, nd, depth)
                prev = nd
        except Late as e:
            c = getattr(e, "culprits", None)
            if c is None:
                c = e.culprits = []
            for x in (prev, nd if nd["k"] in ("loop", "call") else None):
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
    E.keep6 = holds_r6(init_nodes) or holds_r6(frame_nodes)
    notes = {}
    if shift:
        notes["start_late"] = shift
    emit_nodes(E, init_nodes, 0)
    lead = 1 + lead_slots(frame_nodes)
    tf = first_time(frame_nodes)
    if tf is None:
        raise Decline("the frame has no pin change")
    try:
        E.pad_to(tf - RIG_OFF + E.shift - 2 * lead, "the first change of a message")
    except Late as e:
        # a call that the frame begins with costs a slot: written out in place it does not;
        # a loop's first round written out straight may fit
        e.culprits = first_call(frame_nodes) or leading_loop(frame_nodes)
        raise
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
    emit_subs(E)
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
        if e.get("num") is not None:
            shift += num_shift(e["num"], msg)
        if e["w"] == "B":
            n = e["n"]
            if e.get("numc") is not None:
                n += num_shift(e["numc"], msg)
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
        if e.get("num") is not None or e.get("numc") is not None:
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
                          "the message alone (change %d at cycle %d)%s" % (pos, E[pos][0], state_hint(model, fields, msg, lv, E, pos, k, tol)))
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
    _STUFF_LOG[:] = [log]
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
    cut = pause_inside(singles)
    if cut:
        # the same, where the device first does something that is the same every time (clock
        # pulses, a wake-up) and only then stops to think: laid on each other at the first
        # change after that
        k, tk = cut
        ref = sorted(tk)[len(tk) // 2]
        head = merged(singles[0])[:k]
        moved = []
        for r in recs:
            m = merged(r)
            moved.append(shifted_from(r, m[k][0], m[k][0] - ref) if m[:k] == head and len(m) > k else r)
        case3 = dict(case, recs=moved, wobble=max(tk) - min(tk), wobble_at=(min(tk), ref, max(tk)), wobble_after=k)
        plans.append((case3, [r for r in moved if len(r.msgs) == 1 and r.complete],
                      ", recordings laid on each other at the first change after their first %d" % k))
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
                res = learn_model(cs, model, sg, aff, log)
                res.setdefault("how", dict((k, cs[k]) for k in ("wobble", "wobble_at", "wobble_after") if k in cs))
                return res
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
    if not case.get("nofree") and time.time() - _T0[0] <= BUDGET:
        # lines that never stop, made by the second thread; the rest learned without them
        try:
            res = learn_free(case, log)
            if res is not None:
                return res
        except Decline as e:
            log("with a second thread for the lines that never stop, given up: %s" % e)
            errors.append((2, str(e)))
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
    if getattr(model, "grid", None):
        return 0, (2, 0)       # on a fitted grid the times are the fit's: repeats within a slot of it are one loop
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


def written_how(opts, text):
    """What the program does that the wave does not show, for the description."""
    how = []
    if re.search(r"^\s*call ", text, re.M):
        how.append("a stretch of the wave that comes more than once is written once and called")
    if opts.get("fixed"):
        how.append("fixed %s are loaded and sent with the operations of a data byte, so the program also writes a pin "
                   "with the level it already has (nothing changes on the wire)" % opts["fixed"])
    if "R6" in text:
        how.append("r6 holds data and the waits count in r7 alone")
    return how


def with_variants(arrangements):
    """Every arrangement first with the means that make a program smaller,
    then as it is (`plain`); `last` marks the last of an arrangement's
    variants. After them all, every arrangement with r6 as one more data
    register (written R6: the waits then count in r7 alone, and the
    arrangement is given up where the program needs r6 as scratch).
    The arrangements may come from a generator that sets module flags for
    each as it gives it out (attempts): the variants of one are given out
    before the next is asked for, and the flags are put back for the r6
    round."""
    seen = []
    for x in arrangements:
        seen.append((x, PORT_ON_TIME[0], PEEL_LEAD[0]))
        out = []
        out.append(dict(x, name=x["name"] + ", work placed late, repeated stretches written once, fixed bytes sent as data bytes are",
                        share=True, late=True, live=True, consts=True, last=False))
        out.append(dict(x, name=x["name"] + ", work placed late, repeated stretches written once, runs of fixed bits sent as data bits "
                        "are, runs of one operation counted", share=True, late=True, live=True, consts=2, fold=True, last=False))
        out.append(dict(x, name=x["name"] + ", work placed late, repeated stretches written once", share=True, late=True, live=True,
                        last=False))
        out.append(dict(x, name=x["name"] + ", work placed late", late=True, live=True, last=False))
        out.append(dict(x, last=True, plain=True))
        for o in out:
            yield o
    for x, on_time, peel in seen:
        PORT_ON_TIME[0], PEEL_LEAD[0] = on_time, peel
        out = []
        for consts in (True, 2, False):
            out.append(dict(x, name=x["name"] + " and r6, work placed late, repeated stretches written once"
                            + (", runs of fixed bits sent as data bits are, runs of one operation counted" if consts == 2 else
                               ", fixed bytes sent as data bytes are" if consts else ""),
                            pool=x["pool"] + ["R6"], share=True, late=True, live=True, consts=consts, fold=consts == 2,
                            last=not consts))
        for o in out:
            yield o
    PEEL_LEAD[0] = False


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
            got = explain(run, msgs, aff, units, case["nbytes"]) or explain(run, msgs, aff, units, case["nbytes"], 0, True)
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
                    elif fd.get("wide") and bits[r] >> 3 != u.bits[-1] >> 3:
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
    case = dict(case, **res.get("how", {}))        # how the recordings were laid on each other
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
        if ch in res.get("free", {}).get("pins", {}):
            role = free_words(res["free"]["pins"][ch], clk)
        elif not mine:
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
        L += length_words(model, pads, clk)
    else:
        L.append("Every pin change sits at a fixed time after the start of the message; whether the pin changes "
                 "there depends on the message.")
        for ch, p in enumerate(pads):
            if any(e["ch"] == ch and e["site"] is not None for e in ev):
                L.append("On %s %s." % (pad_name(p), "a bit is a transition made or not made (the level itself carries nothing)"
                                        if model.domains[ch] == "T" else "a bit is the level of the pin"))
    if getattr(model, "grid", None):
        L.append(grid_words(model, clk))
    elif model.tol:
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
            if not ex:
                rate = ""
        elif len(per) == 1 and per[0] > 0:
            rate = "; one bit every %s, %.6g bit/s" % (fmt_time(per[0], clk), clk / float(per[0]))
        elif len(per) == 1:
            rate = "; all its bits at once, one to a pin"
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
                 "%s after the last change of a message, %s." % (fmt_time(res["gap"], clk), GAP_WORDS.get(
                     res["guessed_gap"], "four times the longest quiet stretch inside one")))
    else:
        L.append("After the last change of a message the next message's first change comes %s later." % fmt_time(res["gap"], clk))
    _, endl, _ = predict(model, fields, res["singles"][0].msgs[0])
    L.append("Lines after a message: %s." % ", ".join("%s %s" % (pad_name(p), "high" if endl[ch] else "low") for ch, p in enumerate(pads)
                                                      if ch not in res.get("free", {}).get("pins", {})))
    if res.get("free"):
        L += free_between(res["free"], pads, clk)
    L.append("")
    L.append("## How sure")
    L.append("")
    free = sorted(res["aff"].free)
    found = [k for k in free if res["aff"].direct.get(res["aff"].cols[1 + k]) == 1 << (1 + k)]
    free = [k for k in free if k not in found]
    if found:
        L.append("%d message bit(s) never changed on their own in the recordings; a place of the wave that carries one "
                 "was found by its values alone (no other bit has the same in every recording), with no recording "
                 "left over as a check: %s." % (len(found), ", ".join("byte %d bit %d" % (k >> 3, k & 7) for k in found[:24])
                                                + (" and %d more" % (len(found) - 24) if len(found) > 24 else "")))
    if free:
        L.append("Message bits that never changed on their own in the recordings, so that their effect is not known "
                 "(the program sends them as the model guesses): %s." % ", ".join("byte %d bit %d" % (k >> 3, k & 7) for k in free[:24])
                 + (" and %d more" % (len(free) - 24) if len(free) > 24 else ""))
    if free and fields:
        L.append("Whether a check field also covers such a bit cannot be told from the recordings either; the program "
                 "computes every field as it is described above.")
    if absent_runs(case)[0]:
        L.append(absent_text(case) + ".")
    L.append("Every bit's place was fitted on %d recordings with %d left over as a check." % (
        len(res["singles"]), res["aff"].checks))
    notes = res["notes"]
    L.append("The program (%d of %d words) was run on the chip's simulator with every recorded message list: all %d "
             "recordings are reproduced change for change, the largest difference in time being %d cycle(s)." % (
                 res["words"], MAX_WORDS, len(case["recs"]), res["worst"]))
    if notes.get("how"):
        L.append("To keep the program small, %s." % "; ".join(notes["how"]))
    if case.get("wobble_after"):
        a, ref, b = case["wobble_at"]
        L.append("The device does not always take the same time: its first %d changes come at the same cycles in every "
                 "recording, the next one %d to %d cycles after the start, depending on the message (time it takes to "
                 "prepare, it seems), and the rest follows that one. The recordings were laid on each other there, and "
                 "the program always takes %d cycles." % (case["wobble_after"], a, b, ref))
    elif case.get("wobble"):
        a, ref, b = case["wobble_at"]
        L.append("The device does not begin every message at the same time: the first change came %d to %d cycles after "
                 "the start, depending on the message (time it takes to prepare, it seems). The recordings were laid on "
                 "each other by their first change, and the program always takes %d cycles." % (a, b, ref))
    if notes.get("skew"):
        L.append("Pins that the device changes in the same cycle are written one after the other, up to %d cycles apart "
                 "(one thread of the chip writes one pin per slot)." % notes["skew"])
    if re.search(r"^\s+outb r7$", res["text"], re.M):
        L.append("Pins of the uio port that the device changes in the same cycle are written in the same cycle, with "
                 "one write of the whole port.")
    if notes.get("start_late"):
        L.append("The program's first change comes %d cycles later after reset than the device's (its setup does "
                 "not fit in the time the device takes)." % notes["start_late"])
    if notes.get("gap_late"):
        L.append("The gap between messages is %d cycles longer than the device's." % notes["gap_late"])
    if case.get("origin") == "trigger":
        L.append("The recordings were triggered by the line, so the time from reset to the first change is not "
                 "known; the program puts every pad at its idle level at once and waits about %d cycles." % TRIGGER_LEAD)
    if getattr(model, "grid", None):
        L.append("The recordings do not agree to the cycle among themselves (their changes lie up to %d cycles from "
                 "the fitted grid), so the program was accepted with every change within %d cycles of each recording%s."
                 % (model.grid["spread"], notes.get("limit", 0),
                    ", the two laid on each other by their first change" if case.get("origin") == "trigger" else ""))
    elif model.tol:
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
        elif nd["k"] == "call":
            print("%s %6s  call %s%s" % ("  " * ind, nd["t"], nd["sub"]["name"], " (in place)" if call_inline(nd) else ""))
            if not nd["sub"].get("dumped"):
                nd["sub"]["dumped"] = True
                dump(nd["sub"]["body"], ind + 2)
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
        e.short = -wrap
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
        E.put("\n".join(E.pad_code(a)), 0)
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
    for _ in range(80 + count_calls(frame_nodes)):
        try:
            got = emit_program(case, init_nodes, frame_nodes, gap, header, shift, idle_nodes)
            if tidy_subs(frame_nodes):
                continue
            return got
        except Late as e:
            done = False
            u = getattr(e, "unroll", None)
            t = u["body"][-1] if u is not None and u["body"] and getattr(e, "short", 9) <= 2 else None
            if t is not None and t["k"] == "loop" and not t.get("peel_last") and not t.get("unroll"):
                # a slot or two short for the loop's own count, and the stretch ends in an inner loop:
                # that one's last round written out straight gives its count's slot back
                t["peel_last"] = True
                done = True
            elif u is not None and not u.get("unroll") and u["n"] * sum(node_words(x) for x in u["body"]) <= 200:
                u["unroll"] = True
                done = True
            for c in getattr(e, "culprits", []):
                if done:
                    break
                if c["k"] == "call":
                    # no slot for the call or for the return: this one is written out in place
                    if not call_inline(c):
                        c["inline"] = True
                        done = True
                    continue
                for flag in ("peel_first", "peel_last"):
                    if not c.get(flag) and not c.get("unroll"):
                        c[flag] = True
                        done = True
                        break
            if not done:
                raise
    raise Late("no arrangement of the loops fits")

# ---------------------------------------------------------------- code: fixed bytes sent the way data bytes are

def renumber(model, units):
    """Sites and units know their events by index: set them for this model."""
    for i, e in enumerate(model.events):
        for s in [e["dsite"]] + [x for x, _ in e.get("more", ())] + [e.get("csite"), e["site"]]:
            if s is not None:
                s.ev = i
    for u in units:
        _number(u)


def const_units(case, model, units, q, wide=False):
    """Where the wave between two fixed changes looks as it does around a
    data byte (the same changes of the other pins at the same times, and
    the data pin changing only where a data bit would be written), the
    fixed levels are taken as the bits of a fixed byte: the program loads
    it and sends it with the operations of a data byte, also where the
    level stays (a write of the level a pin has changes nothing). The
    stretch is then the same as a data byte's and one loop, or one shared
    stretch, serves both. Returns (model, units) with those units added,
    or None when there is none. The model given is not changed.
    wide: also runs of fixed bits that are not framed as a data byte is:
    fewer bits than a byte's, bits placed at the step of a byte's later
    bits, and such runs joined to units of up to 16 bits; a change of the
    data pin gives the place whatever its level."""
    ev = model.events
    n = len(ev)
    owner = {}
    for u in units:
        for g in u.groups:
            for s in g:
                owner[s.ev] = u

    def plain(e):
        return e["w"] == "c" and e["dsite"] is None and not e.get("more") and e.get("csite") is None \
            and e.get("num") is None and e.get("numc") is None

    templates = []
    for u in units:
        if any(x.role != "L" for g in u.groups for x in g) or len(u.groups) < 2:
            continue
        a = u.first - 1
        if a < 0 or not plain(ev[a]) or a in owner:
            continue
        A = ev[a]
        ch = ev[u.first]["ch"]
        ents = []
        for i in range(a + 1, u.lastev + 1):
            e = ev[i]
            if plain(e) and e["ch"] != ch:
                ents.append((e["t"] - A["t"], e["ch"], e["v"], None, None))
            elif e["w"] == "L" and owner.get(i) is u and e["ch"] == ch and e["dsite"] is None:
                ents.append((e["t"] - A["t"], ch, None, e["site"].gi, e["site"].inv))
            else:
                ents = None
                break
        if not ents:
            continue
        tail = None
        if u.lastev + 1 < n:
            e = ev[u.lastev + 1]
            if plain(e) and e["ch"] == ch:
                tail = (e["t"] - A["t"], e["v"])
        T = (A["ch"], A["v"], ch, tuple(ents), tail)
        if T not in templates:
            templates.append(T)
    templates.sort(key=lambda T: -sum(1 for x in T[3] if x[2] is None))
    if wide:
        templates = const_prefixes(templates)
    # the level of every channel before each event, where it is fixed
    before = []
    lv = list(model.init)
    for e in ev:
        before.append(list(lv))
        lv[e["ch"]] = e["v"] if plain(e) else None
    before.append(list(lv))
    repl, extra, found_units = {}, [], []
    busy = [(ev[u.first]["t"], ev[u.lastev]["t"]) for u in units]
    joined = None
    i = max(q, 0)
    while i < n:
        hit = None
        A = ev[i]
        if plain(A) and i not in owner:
            for ach, av, ch, ents, tail in templates:
                if A["ch"] != ach or (A["v"] != av and not (wide and ach == ch)):
                    continue
                want = dict(((x[0], x[1]), x[2]) for x in ents)
                tend = A["t"] + ents[-1][0]
                seen = {}
                j = i + 1
                while j < n and ev[j]["t"] <= tend:
                    e = ev[j]
                    key = (e["t"] - A["t"], e["ch"])
                    if j in owner or not plain(e) or key not in want or want[key] not in (None, e["v"]):
                        seen = None
                        break
                    seen[key] = j
                    j += 1
                if seen is None or any(x[2] is not None and (x[0], x[1]) not in seen for x in ents):
                    continue
                level = before[i + 1][ch]
                bits = {}
                for dt, c, v, gi, inv in ents:
                    if v is None:
                        k = seen.get((dt, c))
                        if k is not None:
                            level = ev[k]["v"]
                        if level is None or bits.setdefault(gi, level ^ inv) != level ^ inv:
                            bits = None                # no value of the bit gives these levels
                            break
                if bits is None or not any(x[2] is None and (x[0], x[1]) in seen for x in ents):
                    continue
                hit = (ch, ents, tail, seen, bits, j, level)
                break
        if hit is None:
            i += 1
            continue
        ch, ents, tail, seen, bits, j, level = hit
        u = Unit()
        u.src = ("k", sum(b << k for k, b in bits.items()), len(bits))
        u.bits = list(range(len(bits)))
        u.groups = [[] for _ in bits]
        for dt, c, v, gi, inv in ents:
            if v is not None:
                continue
            s = Site("L", None, 0)
            s.inv = inv
            u.groups[gi].append(s)
            e = dict(t=A["t"] + dt, ch=ch, w="L", v=None, site=s, dsite=None, extra=0)
            if (dt, c) in seen:
                repl[seen[(dt, c)]] = e
            else:
                extra.append(e)
        tail_e = None
        if tail is not None and level == tail[1]:
            # the fixed change that follows a data byte, written here too although the level stays:
            # only where the data pin does nothing up to then
            k = j
            while k < n and ev[k]["t"] <= A["t"] + tail[0] and ev[k]["ch"] != ch:
                k += 1
            if k == n or ev[k]["t"] > A["t"] + tail[0]:
                tail_e = dict(t=A["t"] + tail[0], ch=ch, w="c", v=tail[1], site=None, dsite=None, extra=0)
                extra.append(tail_e)
        busy.append((A["t"] + ents[0][0], A["t"] + ents[-1][0]))
        chained = (ents[-1][0], ents[-1][1]) in seen and j - 1 > i
        # fixed bits that go on at the same step from the change the last ones ended with are one
        # unit with them, up to the 16 bits of a register
        form = const_form(ents) if wide else None
        if form is not None:
            form = (ch,) + form[:2] + (A["t"] + form[2],)
        if joined is not None and form is not None and joined[1] == i and joined[2][:3] == form[:3] and \
                joined[3] == form[3] and joined[0].src[2] + u.src[2] <= 16:
            v = joined[0]
            if joined[4] is not None:
                extra[:] = [x for x in extra if x is not joined[4]]
            v.src = ("k", v.src[1] | (u.src[1] << v.src[2]), v.src[2] + u.src[2])
            v.bits = list(range(v.src[2]))
            v.groups += u.groups
            u = v
        else:
            found_units.append(u)
        joined = (u, j - 1, form, form[3] + len(bits) * form[2], tail_e) if chained and form is not None else None
        # the last change of this stretch may be what the next one starts from
        i = j - 1 if chained else j
    const_chains(ev, units, owner, plain, before, q, repl, extra, found_units, busy)
    if not found_units:
        return None
    extra.sort(key=lambda e: (e["t"], e["ch"]))
    events = []
    p = 0
    for i, e in enumerate(ev):
        while p < len(extra) and (extra[p]["t"], extra[p]["ch"]) < (e["t"], e["ch"]):
            events.append(extra[p])
            p += 1
        events.append(repl.get(i, e))
    events += extra[p:]
    m2 = Model()
    m2.__dict__.update(model.__dict__)
    m2.events = events
    return m2, list(units) + found_units


def const_form(ents):
    """How one bit of a template is written and how far the next is: (the
    data pin's writes of a bit from the bit's first, the step, the first
    bit's time), or None where the bits differ in that."""
    starts = {}
    for dt, c, v, gi, inv in ents:
        if v is None:
            starts.setdefault(gi, dt)
    if len(starts) < 2 or sorted(starts) != list(range(len(starts))):
        return None
    shapes = set(tuple((dt - starts[g], inv) for dt, c, v, gi, inv in ents if v is None and gi == g) for g in starts)
    steps = set(starts[g + 1] - starts[g] for g in range(len(starts) - 1))
    if len(shapes) != 1 or len(steps) != 1:
        return None
    return shapes.pop(), steps.pop(), starts[0]


def const_prefixes(templates):
    """More templates from every template: its first bits (two at least),
    since fixed bits before a data byte need not be as many as its bits;
    and its bits from the second on, placed from the data pin's last write
    of the bit before (the first bit of a byte is often a little later
    than the others are from each other), and the first of those. Returns
    them all in the order to try them: the most bits first; before all,
    the ones from the second bit on of templates whose first bit is placed
    unlike the others (fixed bits then make one run at the others' step)."""
    out = []
    ahead = []
    for ach, av, ch, ents, tail in templates:
        starts = {}
        for dt, c, v, gi, inv in ents:
            if v is None:
                starts.setdefault(gi, dt)
        if sorted(starts) != list(range(len(starts))):
            continue
        sites = [x for x in ents if x[2] is None]
        ends = dict((g, max(x[0] for x in sites if x[3] == g)) for g in starts)
        if any(ends[g] >= starts[g + 1] for g in range(len(starts) - 1)):
            continue
        for first in (0, 1):
            base = ends[0] if first else 0
            for m in range(len(starts) - (0 if first else 1), first + 1, -1):
                cut = tuple((x[0] - base, x[1], x[2], None if x[3] is None else x[3] - first, x[4])
                            for x in ents if base < x[0] <= ends[m - 1])
                P = (ch, None, ch, cut, None) if first else (ach, av, ch, cut, None)
                if P not in templates and P not in out and P not in ahead:
                    (ahead if first and const_form(ents) is None and const_form(cut) is not None else out).append(P)
    size = lambda T: -sum(1 for x in T[3] if x[2] is None)
    return sorted(ahead, key=size) + sorted(templates + out, key=size)


def const_chains(ev, units, owner, plain, before, q, repl, extra, found_units, busy):
    """const_units' second pass, for fixed bits that are no whole byte: the
    step from one data bit to the next (its length and what the other pins
    do in it) is taken from the data bytes; a run of such steps in which
    the data pin has fixed levels becomes a unit of fixed bits."""
    n = len(ev)
    count = {}
    for u in units:
        if any(len(g) != 1 or g[0].role != "L" for g in u.groups):
            continue
        for g1, g2 in zip(u.groups, u.groups[1:]):
            a, b = g1[0].ev, g2[0].ev
            ch = ev[a]["ch"]
            if ev[b]["ch"] != ch or ev[b]["t"] <= ev[a]["t"]:
                continue
            mid = ev[a + 1:b]
            if any(not plain(e) or e["ch"] == ch for e in mid):
                continue
            key = (ch, ev[b]["t"] - ev[a]["t"], tuple((e["t"] - ev[a]["t"], e["ch"], e["v"]) for e in mid))
            count[key] = count.get(key, 0) + 1
    if not count:
        return
    (ch, P, others), k = max(count.items(), key=lambda x: x[1])
    if k < 2:
        return
    others = set(others)
    times = [e["t"] for e in ev]
    tq = ev[q]["t"] if q < n else 0

    def index_at(t):
        lo, hi = 0, n
        while lo < hi:
            mid = (lo + hi) // 2
            if times[mid] <= t:
                lo = mid + 1
            else:
                hi = mid
        return lo               # the first event after t

    def free(j):
        return plain(ev[j]) and j not in owner and j not in repl

    def cell_ok(c):
        """Is (c, c + P] one step: the other pins do what they do in a data bit's, the data pin nothing before its end?"""
        if any(a < c + P and c <= b for a, b in busy) or c < tq:
            return False
        got = 0
        for j in range(index_at(c), index_at(c + P)):
            e = ev[j]
            if not free(j):
                return False
            if e["ch"] == ch:
                if e["t"] != c + P:
                    return False
            elif (e["t"] - c, e["ch"], e["v"]) in others:
                got += 1
            else:
                return False
        return got == len(others)

    def real(c):
        for j in range(index_at(c - 1), index_at(c)):
            if ev[j]["ch"] == ch and free(j):
                return j
        return None

    i = q
    while i < n:
        e = ev[i]
        if e["ch"] != ch or not free(i) or any(a <= e["t"] <= b for a, b in busy):
            i += 1
            continue
        cells = [e["t"]]
        while cell_ok(cells[-1]) and len(cells) < 4096:
            cells.append(cells[-1] + P)
            # steps that nothing shows (no other pin moves in them) count only up to a change of the data pin
            if not others and real(cells[-1]) is None and not any(real(cells[-1] + k * P) is not None for k in range(1, 17)):
                break
        while len(cells) > 1 and real(cells[-1]) is None and (not others or not cell_ok(cells[-1])):
            cells.pop()
        nreal = sum(1 for c in cells if real(c) is not None)
        level = before[i][ch]
        while others and level is not None and cell_ok(cells[0] - P) and real(cells[0] - P) is None and not any(
                ev[j]["ch"] == ch for j in range(index_at(cells[0] - P), i)):
            cells.insert(0, cells[0] - P)
        if nreal < (2 if others else 3) or len(cells) < 4:
            i += 1
            continue
        bits = []
        for c in cells:
            j = real(c)
            if j is not None:
                level = ev[j]["v"]
            bits.append(level)
        if None in bits:
            i += 1
            continue
        for a in range(0, len(cells), 16):
            u = Unit()
            part = bits[a:a + 16]
            u.src = ("k", sum(b << k for k, b in enumerate(part)), len(part))
            u.bits = list(range(len(part)))
            for c in cells[a:a + 16]:
                s = Site("L", None, 0)
                u.groups.append([s])
                x = dict(t=c, ch=ch, w="L", v=None, site=s, dsite=None, extra=0)
                j = real(c)
                if j is not None:
                    repl[j] = x
                else:
                    extra.append(x)
            found_units.append(u)
        busy.append((cells[0], cells[-1]))
        i += 1


# ---------------------------------------------------------------- code: a stretch that comes more than once is written once

def call_inline(nd):
    return nd.get("inline") or nd["sub"].get("inline")


def count_calls(nodes):
    n = 0
    for nd in nodes:
        if nd["k"] == "call":
            n += 1
        elif nd["k"] == "loop":
            n += count_calls(nd["body"])
    return n


def first_call(nodes):
    """The call that a node list begins with, if it does: [node] or []."""
    for nd in nodes:
        if nd["k"] == "call":
            if not call_inline(nd):
                return [nd]
            return first_call(nd["sub"]["body"])
        if nd["k"] == "loop":
            return first_call(nd["body"])
        if nd["k"] == "w":
            break
    return []


def tidy_subs(nodes):
    """A shared stretch that is called from too few places to pay for its
    call and return words (the others were written out in place) is written
    out everywhere. True if one was found."""
    live = {}

    def walk(lst):
        for nd in lst:
            if nd["k"] == "loop":
                walk(nd["body"])
            elif nd["k"] == "call":
                x = live.setdefault(nd["sub"]["name"], [nd["sub"], 0])
                if not call_inline(nd):
                    x[1] += 1
                if "seen" not in nd["sub"] or nd["sub"]["seen"] is not live:
                    nd["sub"]["seen"] = live
                    walk(nd["sub"]["body"])

    walk(nodes)
    for sub, k in live.values():
        if not sub.get("inline") and (k - 1) * (sum(est_words(x) for x in sub["body"]) - 1) - k - 1 - 2 * sub["outer"] <= 0:
            sub["inline"] = True
            return True
    return False


def slack_for_call(lst, a, w, need):
    """Is there room for a call before nodes a..a+w-1 of a list and for the
    return after them? Judged from the times of the pin writes around;
    where a loop is the neighbour it is taken to be so."""
    seg = lst[a:a + w]
    tw = [j for j in range(a, a + w) if lst[j].get("t") is not None]

    def free(i, j, lead):
        # slots free between the writes of nodes i and j (both timed "w" nodes)
        x, y = lst[i], lst[j]
        return ((y["t"] - x["t"]) // 2 - (x.get("slots", 1) - x.get("lead", 0)) - y.get("lead", 0) - lead
                - sum(nd["slots"] for nd in lst[i + 1:j] if nd["k"] == "f"))

    def before(j):
        return next((i for i in range(j - 1, -1, -1) if lst[i]["k"] != "f"), None)

    def after(j):
        return next((i for i in range(j + 1, len(lst)) if lst[i]["k"] != "f"), None)

    if not tw:
        i, j = before(a), after(a + w - 1)
        if i is None or j is None or lst[i]["k"] != "w" or lst[j]["k"] != "w":
            return True
        return free(i, j, 0) >= need + 1
    if any(nd["k"] != "f" and nd.get("t") is None for nd in seg):
        return True
    i = before(tw[0])
    if i is not None and lst[i]["k"] == "w" and lst[tw[0]]["k"] == "w" and free(i, tw[0], 0) < need:
        return False
    j = after(tw[-1])
    if j is not None and lst[j]["k"] == "w" and lst[tw[-1]]["k"] == "w" and free(tw[-1], j, 0) < 1:
        return False
    return True


def node_shape(nd, t0):
    """The times of a node, and of what is inside it, from t0."""
    if nd["k"] == "loop":
        out = [nd["t"] - t0, nd["period"]]
        for x in nd["body"]:
            out += node_shape(x, nd["t"])
        return out
    if nd.get("t") is None:
        return []
    return [nd["t"] - t0]


def call_level(nd):
    """0: the node calls nothing; 1: it calls stretches that call nothing; 2: more."""
    if nd["k"] == "call":
        return 2 if nd["sub"]["outer"] else 1
    if nd["k"] == "loop":
        return max([call_level(x) for x in nd["body"]] or [0])
    return 0


def est_words(nd):
    """Words a node takes when written, a wait before every pin write counted."""
    if nd["k"] == "loop":
        return 3 + sum(est_words(x) for x in nd["body"])
    if nd["k"] == "f":
        return nd["words"]
    return node_words(nd) + 1


def loop_depth(nodes):
    """Counters the loops of a node list need, the register a shared stretch keeps its return address in counted."""
    d = 0
    for nd in nodes:
        if nd["k"] == "loop":
            d = max(d, 1 + loop_depth(nd["body"]))
        elif nd["k"] == "call":
            d = max(d, nd["sub"]["outer"] + loop_depth(nd["sub"]["body"]))
    return d


def share(lists, snap=0, maxw=48, depth=len(COUNTERS)):
    """Stretches of operations that come more than once with the same times
    between their pin writes (the bits of a byte, a frame that is said
    twice) are written once and called (CALL and RET take one slot each).
    lists: node lists, changed in place. Loops are looked into. A shared
    stretch may call others that call nothing: it then keeps the return
    address in a register that no loop around it counts in."""
    nsub = 0
    while True:
        tick()
        L = []          # (list, the places it sits in: [(index of the outer list in L, position there)])

        def walk(lst, path):
            me = len(L)
            L.append((lst, path))
            for p, nd in enumerate(lst):
                if nd["k"] == "loop":
                    walk(nd["body"], path + [(me, p)])

        for lst in lists:
            walk(lst, [])
        keys = [[node_key(nd) for nd in lst] for lst, _ in L]
        wds = [[est_words(nd) for nd in lst] for lst, _ in L]
        lvl = [[call_level(nd) for nd in lst] for lst, _ in L]
        best = None
        for w in range(1, maxw + 1):
            groups = {}
            for li, ks in enumerate(keys):
                lv = lvl[li]
                for a in range(len(ks) - w + 1):
                    if 2 not in lv[a:a + w]:
                        groups.setdefault(tuple(ks[a:a + w]), []).append((li, a))
            if not groups:
                break
            for key, occ in groups.items():
                if len(occ) < 2:
                    continue
                li, a = occ[0]
                seg = L[li][0][a:a + w]
                outer = 1 if 1 in lvl[li][a:a + w] else 0
                words = sum(wds[li][a:a + w]) - (1 if first_time(seg) is not None else 0)
                if (len(occ) - 1) * words - len(occ) - 1 - 2 * outer <= (best[0] if best else 0):
                    continue
                shapes = []
                for li, a in occ:
                    seg = L[li][0][a:a + w]
                    t0 = first_time(seg)
                    sh = []
                    for nd in seg:
                        sh += node_shape(nd, t0)
                    shapes.append(sh)
                left = list(range(len(occ)))
                while len(left) > 1:
                    ref = shapes[left[0]]
                    cls, rest = [], []
                    for o in left:
                        sh = shapes[o]
                        if len(sh) == len(ref) and all(abs(x - y) <= snap for x, y in zip(sh, ref)):
                            cls.append(o)
                        else:
                            rest.append(o)
                    left = rest
                    # occurrences that overlap, or lie inside one already taken, are left out
                    taken = []
                    for o in cls:
                        li, a = occ[o]
                        clash = not slack_for_call(L[li][0], a, w, 1 + outer)
                        for lj, b in taken:
                            if li == lj and abs(a - b) < w:
                                clash = True
                            for x, y in ((li, a), (lj, b)), ((lj, b), (li, a)):
                                if any(pl == y[0] and y[1] <= pp < y[1] + w for pl, pp in L[x[0]][1]):
                                    clash = True
                        if not clash:
                            taken.append((li, a))
                    gain = (len(taken) - 1) * words - len(taken) - 1 - 2 * outer
                    if outer and taken and max(len(L[li][1]) for li, _ in taken) + 1 + loop_depth(seg) > depth:
                        continue               # no register left to keep the return address in
                    if len(taken) >= 2 and gain > (best[0] if best else 0):
                        best = (gain, w, taken, outer)
        if best is None or best[0] < 2:
            return
        _, w, taken, outer = best
        nsub += 1
        li, a = taken[0]
        body = L[li][0][a:a + w]
        t0 = first_time(body)
        sub = dict(name="S%d" % nsub, body=body, t0=t0, outer=outer)
        # from the back of every list, so that the places before stay where they are
        for li, a in sorted(taken, key=lambda x: (x[0], -x[1])):
            lst = L[li][0]
            t = first_time(lst[a:a + w])
            lst[a:a + w] = [dict(k="call", sub=sub, t=t, D=0 if t is None else t - t0)]


def sub_slots(E, sub):
    """Slots a shared stretch takes from its first instruction to its last."""
    got = E.subs.get(sub["name"])
    if got is None:
        body = sub["body"]
        t = first_time(body)
        if t is None:
            U = lead_slots(body)
        else:
            d = Emit(True)
            d.subs = E.subs
            d.keep6 = E.keep6
            start = d.now = t - RIG_OFF - 2 * lead_slots(body)
            emit_nodes(d, body, 0)
            U = (d.now - start) // 2
        got = E.subs[sub["name"]] = [sub, U, 0]
    return got


def emit_call(E, nd, depth):
    sub = nd["sub"]
    if call_inline(nd):
        E.shift += nd["D"]
        try:
            emit_nodes(E, sub["body"], depth)
        finally:
            E.shift -= nd["D"]
        return
    got = sub_slots(E, sub)
    got[2] = max(got[2], depth)
    x = sub["outer"]
    if nd["t"] is not None:
        E.pad_to(nd["t"] - RIG_OFF + E.shift - 2 * lead_slots(sub["body"]) - 2 - 2 * x, "a shared stretch at cycle %d" % nd["t"])
    E.put("call %s" % sub["name"], got[1] + 2 + x)


def emit_subs(E):
    """The shared stretches, after the program: each ends with RET. One
    that calls others keeps its return address in the register a loop at
    its depth would count in."""
    done = set()
    for outer in (1, 0):
        for name in sorted(E.subs, key=lambda x: int(x[1:])):
            sub, U, depth = E.subs[name]
            if sub["outer"] != outer or name in done:
                continue
            done.add(name)
            body = sub["body"]
            E.mark(name)
            if outer:
                if depth >= len(COUNTERS):
                    raise Late("loops and shared stretches nested deeper than %d" % len(COUNTERS))
                E.maxdepth = max(E.maxdepth, depth + 1)
                E.put("rdlr %s" % COUNTERS[depth])
            t = first_time(body)
            if t is not None:
                E.now = t - RIG_OFF - 2 * lead_slots(body)
                E.shift = 0
            emit_nodes(E, body, depth + outer)
            E.put("jmpr %s" % COUNTERS[depth] if outer else "ret")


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
        if tight_numbers(lambda: build_bursts(case, singles, aff)):
            out.append(("lengths carry the data, trains of equal pulses taken as one symbol, numbers counted from a "
                        "value that leaves the program time", lambda: with_room(lambda: build_bursts(case, singles, aff))))
    rest = rest_levels(singles)
    if rest != idles and any(find_carrier(singles, ch, rest[ch]) for ch in range(len(case["pads"]))):
        out.append(("lengths carry the data, trains of equal pulses away from the level the line rests at taken as "
                    "one symbol", lambda: build_bursts(case, singles, aff, rest)))
    # a source on its own clock wobbles more: up to a quarter of the shortest pulse (at most 32 cycles)
    gaps = [e[i + 1][0] - e[i][0] for r in singles for e in r.edges for i in range(len(e) - 1)]
    wide = min(32, min(gaps or [0]) // 4)
    same = all(s == seqs[0] for s in seqs)
    if same:
        times = [[t for t, _, _ in merged(r)] for r in singles]
        if any(t != times[0] for t in times):
            out.append(("lengths carry the data", lambda: build_dur(case, singles, aff)))
            if tight_numbers(lambda: build_dur(case, singles, aff)):
                out.append(("lengths carry the data, numbers counted from a value that leaves the program time",
                            lambda: with_room(lambda: build_dur(case, singles, aff))))
    elif warp_pins(singles)[0]:
        out.append(("lengths carry the data on some pins, levels at times that move with them on the others",
                    lambda: build_warp(case, singles, aff)))
        if tight_numbers(lambda: build_warp(case, singles, aff)):
            out.append(("lengths carry the data on some pins, levels on the others, numbers counted from a value that "
                        "leaves the program time", lambda: with_room(lambda: build_warp(case, singles, aff))))
    out.append(("levels carry the data", lambda: build_grid(case, singles, aff)))
    # a source on its own clock: the changes clustered and put on a grid of a fitted unit. Recordings
    # triggered by the line come from such a source, so that reading is tried before the plain
    # clustered ones; for recordings from the start it comes after them
    fitted = [("levels carry the data, changes up to %d cycles apart taken as one and put on a fitted grid" % j,
               lambda j=j: build_fitted(case, singles, aff, j))
              for j in [GRID_JITTER] + ([wide] if wide > GRID_JITTER else [])]
    if case.get("origin") == "trigger":
        out += fitted
    out.append(("levels carry the data, changes up to %d cycles apart taken as one" % GRID_JITTER,
                lambda: build_grid(case, singles, aff, GRID_JITTER)))
    if wide > GRID_JITTER:
        out.append(("levels carry the data, changes up to %d cycles apart taken as one" % wide,
                    lambda: build_grid(case, singles, aff, wide)))
        if same:
            out.append(("lengths carry the data, lengths up to %d cycles apart taken as one" % wide,
                        lambda: build_dur(case, singles, aff, wide)))
    if case.get("origin") != "trigger":
        out += fitted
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
        if e.get("numc") is not None:
            n = "%d and as many more as a number in the message says," % e["n"] if e["n"] else "as many as a number in the message says,"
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
    if u.src[0] == "f" and u.src[1].get("kind") == "crc":
        # a CRC is described the usual way (register shifting left): its first bit out is the top one
        b = [width - 1 - x for x in b]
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
            if r.init[ch] == idle:
                return None
            e = e[1:]                   # a line brought to its rest level first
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


def build_bursts(case, singles, aff, idles=None):
    """Lengths carry the data and one pin sends trains of equal pulses (a
    carrier): a train is one symbol whose number of pulses, and the time
    before it, may each take two values chosen by a message bit."""
    idles = list(singles[0].init) if idles is None else list(idles)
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
            msgs = [r.msgs[0] for r in singles]
            num = None
            if max(short) - min(short) > JITTER or max(long_) - min(long_) > JITTER:
                num = number_time(tau, msgs, events, JITTER) or symbol_time(tau, msgs, JITTER)
                if num is None:
                    raise Decline("pulse train or change %d comes at more than two different times after the one before "
                                  "it, and they are no number in the message and not chosen by two of its bits" % i)
                for r in range(R):
                    behind[r] += num_shift(num, msgs[r])
                e["t"] = num.pop("t")
                e["num"] = num
                tau = [e["t"]] * R
                short = long_ = tau
                mid = e["t"] + 1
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
            if num is None:
                e["dsite"] = Site("D", aff.solve(vec), vec)
                e["extra"] = extra
        if kind == "B":
            W, P = carriers[ch]
            ns = sorted(set(s[i][3] for s in seqs))
            e.update(w="B", v=1 - idles[ch], n=ns[0], dn=0, W=W, P=P)
            if len(ns) > 2:
                msgs = [r.msgs[0] for r in singles]
                numc = number_count([s[i][3] for s in seqs], msgs)
                if numc is None:
                    raise Decline("a pulse train has more than two different lengths (%s ... pulses) and they are no "
                                  "number in the message" % ns[:5])
                e["n"] = numc.pop("t")
                e["numc"] = numc
                for r in range(R):
                    behind[r] += num_shift(numc, msgs[r]) * P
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
    m.init = list(singles[0].init)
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
    """_stuff_find_rules, which must not stop the other readings: a fault
    in it (a pin that one recording never changes once made it index an
    empty list) means no stuffing rule is found, and the log says so."""
    try:
        return _stuff_find_rules(case, singles, aff)
    except Exception as e:  # noqa: BLE001 - a finder's fault ends that finder only
        log_line = "looking for bit stuffing failed (%s: %s); no stuffing rule taken" % (type(e).__name__, e)
        _STUFF_LAST[:] = [singles, []]
        if _STUFF_LOG:
            _STUFF_LOG[0](log_line)
        return []


_STUFF_LOG = []          # set by learn(): where _stuff_find reports a fault


def _stuff_find_rules(case, singles, aff):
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
                    vec |= (x[j] if j < len(x) else (x[-1] if x and fill is None else (fill or 0))) << r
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
        if max(ev[-1]["t"] + 2 * max([b["t"] - a["t"] for a, b in zip(ev[j1:], ev[j1 + 1:])] or [0]),
               min(r.end for r in singles) if case.get("periods") else 0) < tq + 2 * P:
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
        for opts in with_variants(attempts()):
            if opts.get("consts"):
                continue                   # fixed bytes as data bytes: only for messages with an end
            try:
                tick()
                for u in units:
                    u.started = False
                opts["gap"] = cont_room(opts, ev[:j1], idle, tq + P)
                opts["skew"] = 0
                init_nodes, frame_nodes = linearise(case, m2, units, fields, q, opts)
                init_nodes = compress(init_nodes, snap=opts["snap"])
                frame_nodes = compress(frame_nodes, snap=opts["snap"])
                if opts.get("share"):
                    share([frame_nodes], opts["snap"], depth=opts["depth"])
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


# ---------------------------------------------------------------- pins that change in the same cycle: the port write

PORT_SEEN = [False]     # linearise wrote pins together since attempts() was last called
STREAM_IDLE = [False]   # linearise took a new register for a stream while that of a stream that had ended lay idle
CONT_SHORT = [False]    # a device that never stops: the work before a period did not fit behind the period before
LEAD_SHORT = [False]    # the work before a message's first change did not fit behind what is done once at the start
PEEL_LEAD = [False]     # this round of attempts writes out the first round of a loop at the head of a frame for that


def cont_room(opts, frame_ev, idle_ev, t_next):
    """For a device that never stops: the cycles between the last change of
    a period (with or without a message) and the first of the next, which
    is all the room there is for the work before a frame; None (no limit,
    as it always was) unless the attempt asks for it."""
    if not opts.get("leadcap"):
        return None
    return t_next - max([e["t"] for e in frame_ev[-1:]] + [e["t"] for e in idle_ev[-1:]])
PORT_ON_TIME = [0]      # cycles a program that writes pins together may start late for it; None: any (see attempts)


def port_groups(ev, pads, init, q):
    """Changes that fall in the same cycle and can be made by one write of
    the whole uio port (OUTB): all on uio pads, each a fixed level or a bit
    of the message, while every other watched uio pad is at a level that is
    known without the message. Returns {first event: (events, the levels
    of the other pads as a byte)}."""
    nch = len(pads)

    def after(known, e):
        if e["w"] == "c":
            known[e["ch"]] = e["v"]
        elif e["w"] == "B":
            known[e["ch"]] = 1 - e["v"]
        else:
            known[e["ch"]] = None

    final = list(init)
    for e in ev:
        after(final, e)
    known = list(init)
    touched = set()
    out = {}
    i = 0
    while i < len(ev):
        k = i
        while k < len(ev) and ev[k]["t"] == ev[i]["t"]:
            k += 1
        run = ev[i:k]
        ok = k - i >= 2 and (i >= q or k <= q)
        for e in run:
            if (pads[e["ch"]] >= 8 or e["w"] not in ("c", "L") or e["dsite"] is not None or e.get("more")
                    or (e["w"] == "L" and e["site"].unit is None)):
                ok = False
        img = 0
        if ok:
            mine = set(e["ch"] for e in run)
            for ch in range(nch):
                if pads[ch] >= 8 or ch in mine:
                    continue
                # in a second message the pin is where the first one left it
                if known[ch] is None or (i >= q and ch not in touched and final[ch] != known[ch]):
                    ok = False
                    break
                img |= known[ch] << pads[ch]
        if ok:
            out[i] = (list(range(i, k)), img)
        for j in range(i, k):
            after(known, ev[j])
            if j >= q:
                touched.add(ev[j]["ch"])
        i = k
    return out


_attempts_one_by_one = attempts


def attempts(snaps=(0, 2)):       # noqa: F811
    """The attempts as before, pins that change in the same cycle written
    together where the port allows, as long as the program is on time;
    then, if that was done anywhere, all of them again with those pins
    written one after the other (for waves too fast to put the port's byte
    together), and last with the pins together and the program late. Before
    the pins are given up for one-after-the-other, which is itself up to 2
    cycles a pin off, a start that is 2 cycles late is tried."""
    PORT_SEEN[0] = False
    STREAM_IDLE[0] = False
    CONT_SHORT[0] = False
    LEAD_SHORT[0] = False
    PEEL_LEAD[0] = False
    base = _attempts_one_by_one(snaps)
    for o in base:
        PORT_ON_TIME[0] = 0
        yield o
    if PORT_SEEN[0]:
        for o in base:
            PORT_ON_TIME[0] = 2
            yield dict(o, name=o["name"] + ", pins written together and the program up to 2 cycles late for it")
        for o in base:
            yield dict(o, noport=1, name=o["name"] + ", pins that change together written one after the other")
        for o in base:
            PORT_ON_TIME[0] = None
            yield dict(o, name=o["name"] + ", pins written together even if that makes the program late")
    if STREAM_IDLE[0]:
        # two data lines at once, word after word: the register of a stream that has ended serves the next
        for o in base:
            PORT_ON_TIME[0] = 0
            yield dict(o, reuse=1, name=o["name"] + ", the register of a stream that has ended used for the next")
    if CONT_SHORT[0]:
        # a device that never stops: only as much work before a period's first change as the period before leaves room for
        for o in base:
            PORT_ON_TIME[0] = 0
            yield dict(o, reuse=1, leadcap=1, name=o["name"] + ", work before a period kept to the room the period before leaves")
    if LEAD_SHORT[0]:
        # a first message that follows what is done once at the start so closely that a loop's set-up does not fit
        for o in base:
            PORT_ON_TIME[0] = 0
            PEEL_LEAD[0] = True
            yield dict(o, name=o["name"] + ", the first round of a frame's first loop written out straight")
        PEEL_LEAD[0] = False


def peel_lead(nodes):
    """The first loop a frame runs into, before any pin write, that still
    has its first round inside the loop: mark that round to be written out
    straight, which saves the loop's own set-up before the first change.
    False when there is none left."""
    for nd in nodes:
        if nd["k"] in ("w", "call"):
            return False                # (a shared stretch is not changed for one of its places)
        if nd["k"] == "loop":
            if nd.get("unroll") or nd.get("peel_first"):
                return peel_lead(nd["body"])
            nd["peel_first"] = True
            return True
    return False


def uses_port(nodes):
    return any(uses_port(nd["body"]) if nd["k"] == "loop" else uses_port(nd["sub"]["body"]) if nd["k"] == "call" else
               nd["text"].endswith("outb r7") for nd in nodes)


_emit_fixing_any = emit_fixing


def emit_fixing(case, init_nodes, frame_nodes, gap, header, shift, idle_nodes=None):      # noqa: F811
    """emit_fixing as before, but a program that writes pins together is
    not allowed to run late for it: putting the port's byte together takes
    slots, and where they are not there the pins are better written one
    after the other on time (the later attempts)."""
    port = PORT_ON_TIME[0] is not None and (uses_port(init_nodes) or uses_port(frame_nodes))
    if port and shift > PORT_ON_TIME[0]:
        raise Late("no room to put the port's byte together before the first change")
    while True:
        try:
            text, notes = _emit_fixing_any(case, init_nodes, frame_nodes, gap, header, shift, idle_nodes)
            break
        except Late as e:
            if "the end of the idle period" in str(e) or "must take exactly" in str(e):
                CONT_SHORT[0] = True
            if "before the first change of a message" in str(e):
                LEAD_SHORT[0] = True
                if PEEL_LEAD[0] and not shift and peel_lead(frame_nodes):
                    continue
            raise
    if port and notes.get("gap_late"):
        raise Late("no room to put the port's byte together between two messages")
    return text, notes


# ---------------------------------------------------------------- lines that never stop: the second thread

T1_PROLOGUE = ["start", "rds r7", "andi r7, 64", "bne t1"]   # both threads begin at word 0; thread 1 goes its own way
T1_LEAD = 2 * len(T1_PROLOGUE)      # cycles the prologue takes in thread 0
T1_FIRST = T1_LEAD + 1              # the cycle of thread 1's first slot of its own
FREE_MIN_AFTER = 4                  # changes a pin must still make after every other pin has ended, to be running free
FREE_MAX_PRE = 4       # changes at the start of a line that never stops that need not be in step with the rest
FREE_MAX_EVENTS = 4096              # changes in one period of all the lines that run free


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def free_running(case, recs):
    """Pins that never stop and do not care about the messages: in every
    recording the pin makes the same changes, they repeat with a fixed
    period from the first to the recording's end, and they go on after
    every other pin has gone quiet. Returns {channel: dict(period, pattern
    of one period [(t, level)])}."""
    recs = [r for r in recs if r.complete]
    nch = len(case["pads"])
    cand = {}
    for ch in range(nch):
        ref = max((r.edges[ch] for r in recs), key=len)
        if len(ref) < 8 or any(r.edges[ch] != ref[:len(r.edges[ch])] for r in recs):
            continue
        whole = ref
        for j0 in range(0, FREE_MAX_PRE + 1, 2):
            # after the first few changes, where a device may not yet be in step with itself
            ref = whole[j0:]
            if j0 and (len(ref) < 6 or any(len(r.edges[ch]) < j0 + 6 for r in recs)):
                continue
            for k in range(2, len(ref) // 3 + 1, 2):
                p = ref[k][0] - ref[0][0]
                if all(ref[i + k] == (ref[i][0] + p, ref[i][1]) for i in range(len(ref) - k)):
                    break
            else:
                continue
            break
        else:
            continue
        if any(not r.edges[ch] or r.end - r.edges[ch][-1][0] >= p for r in recs):
            continue                    # it stops before the recording does
        cand[ch] = dict(period=p, pattern=list(ref[:k]), pre=list(whole[:j0]))
    while cand:
        rest = [ch for ch in range(nch) if ch not in cand]
        if not any(r.edges[ch] for r in recs for ch in rest):
            return {}                   # nothing is left that could carry a message
        bad = None
        for r in recs:
            quiet = quiet_time(r, rest)
            for ch in cand:
                if sum(1 for t, _ in r.edges[ch] if t > quiet) < FREE_MIN_AFTER:
                    bad = ch
        if bad is None:
            break
        del cand[bad]
    return cand


def quiet_time(r, rest):
    """The cycle of the last change of the pins `rest` in a recording that
    is not just the same thing over again: where the recording ends in a
    stretch, more than one period long, in which every change repeats one
    that came a fixed time before (a device that sends an idle pattern when
    it has no message), the change before that stretch; else the last."""
    M = sorted((t, ch, v) for ch in rest for t, v in r.edges[ch] if t >= 0)
    if not M:
        return 0
    have = set(M)
    last = M[-1]
    tried = 0
    for j in range(len(M) - 2, -1, -1):
        if M[j][1:] != last[1:]:
            continue
        Q = last[0] - M[j][0]
        tried += 1
        if tried > 16 or Q <= 0:
            break
        i = len(M)
        while i > 0 and (M[i - 1][0] - Q, M[i - 1][1], M[i - 1][2]) in have:
            i -= 1
        if i < len(M) and last[0] - M[i][0] >= Q and i > 0:
            return M[i - 1][0]
    return last[0]


def free_nodes(case, free, init, back, skip=0):
    """The lines that run free as timed pin writes for the second thread:
    (what is done once, one period that repeats, its length in cycles).
    back: the period is begun before each line's first change, with the
    write that leaves the line as it is; otherwise the changes before all
    lines have begun are done once."""
    pads = case["pads"]
    Pt = 1
    for f in free.values():
        Pt = Pt * f["period"] // _gcd(Pt, f["period"])
    if sum(len(f["pattern"]) * (Pt // f["period"]) for f in free.values()) > FREE_MAX_EVENTS:
        raise Decline("the lines that never stop repeat together only every %d cycles: too long a pattern" % Pt)

    def at(ch, j):
        f = free[ch]
        k = len(f["pattern"])
        t, v = f["pattern"][j % k]
        return t + (j // k) * f["period"], v

    first = min(at(ch, 0)[0] for ch in free)
    pre = [(t, ch, v) for ch in free for t, v in free[ch].get("pre", ()) if t >= 0]
    if back and pre:
        raise Late("a line that never stops is not in step with itself at the start")
    if back:
        tb = max(at(ch, -2)[0] for ch in free) + 1
        if tb > first:
            raise Late("the lines that never stop do not begin together")
    else:
        tb = max(at(ch, 0)[0] for ch in free)
        if skip:
            # the period may as well begin a few changes later, where there is room to begin it
            later = set()
            for ch in free:
                j = 0
                while at(ch, j)[0] <= tb + Pt and len(later) < FREE_MAX_EVENTS:
                    later.add(at(ch, j)[0])
                    j += 1
            later = sorted(t for t in later if t > tb)
            if len(later) < skip:
                raise Late("the lines that never stop leave no room to begin their period")
            tb = later[skip - 1]
    once, body = [], []
    for ch in free:
        j = -1 if back else 0
        while True:
            t, v = at(ch, j)
            if t >= tb + Pt:
                break
            (once if t < tb else body).append((t, ch, v))
            j += 1
    setup = [dict(k="f", text="od %d" % pads[ch], ready=0, deadline=0, slots=1, words=1) for ch in sorted(free) if pads[ch] < 8]
    for ch in sorted(free):
        if init[ch] != (1 if pads[ch] < 8 else 0):
            setup.append(dict(k="f", text="%s %d" % ("set" if init[ch] else "clr", pads[ch]), ready=0, deadline=0, slots=1, words=1))
    out = []
    odd = (T1_FIRST + RIG_OFF) % 2
    for seq in (once, body):
        nodes = []
        seq = sorted([x for x in seq if x[0] >= tb or x[0] >= at(x[1], 0)[0]] + (pre if seq is once else []))
        taken = set(x[0] for x in seq if x[0] % 2 == odd)
        for t, ch, v in seq:
            if t % 2 != odd:
                # the second thread's writes show on every other cycle only: a cycle earlier if that one is free, else later
                t = t - 1 if t - 1 not in taken and (not nodes or t - 1 >= nodes[-1]["t"] + 2) else t + 1
                while t in taken:
                    t += 2
                taken.add(t)
            if nodes and t < nodes[-1]["t"] + 2:
                t = nodes[-1]["t"] + 2          # one thread writes one pin every 2 cycles
            nodes.append(dict(k="w", t=t, text=("set %d" if v else "clr %d") % pads[ch], words=1))
        out.append(nodes)
    return setup + out[0], out[1], Pt


class EmitT1(object):
    pass


def emit_free(case, free, init, shift):
    """The second thread's part of the program: lines of assembly from the
    label t1 on. Raises Late when the lines change faster than one thread
    can write them."""
    err = None
    for back, skip in [(True, 0)] + [(False, k) for k in range(6)]:
        try:
            once, body, Pt = free_nodes(case, free, init, back, skip)
        except Late as e:
            err = err or e
            continue
        once, body = compress(once), compress(body)
        for _ in range(80):
            E = Emit()
            E.label = lambda E=E: _t1_label(E)
            E.now = T1_FIRST
            E.shift = shift
            try:
                E.mark("t1")
                emit_nodes(E, once, 0)
                lead = lead_slots(body)
                tf = first_time(body)
                E.pad_to(tf - RIG_OFF + E.shift - 2 * lead, "the first change of the lines that never stop")
                E.mark("t1loop")
                emit_nodes(E, body, 0)
                E.pad_to(tf + Pt - RIG_OFF + E.shift - 2 * lead - 2, "the end of a period of the lines that never stop")
                E.put("jmp t1loop")
                return E.lines, Pt
            except Late as e:
                err = e
                if not _loosen(e):
                    break
    raise err


def _t1_label(E):
    E.nlab[0] += 1
    return "T%d" % E.nlab[0]


def _loosen(e):
    """After a Late: write out one more loop's first or last round, or the
    whole loop, as emit_fixing does. False when nothing is left to try."""
    u = getattr(e, "unroll", None)
    if u is not None and not u.get("unroll") and u["n"] * sum(node_words(x) for x in u["body"]) <= 200:
        u["unroll"] = True
        return True
    for c in getattr(e, "culprits", []):
        for flag in ("peel_first", "peel_last"):
            if not c.get(flag) and not c.get("unroll"):
                c[flag] = True
                return True
    return False


def free_words(f, clk):
    """A line that runs free, for the description's list of pins."""
    k = len(f["pattern"])
    t0 = f["pattern"][0][0]
    if k == 2:
        a = f["pattern"][1][0] - t0
        v = f["pattern"][0][1]
        shape = "%s for %d cycles, %s for %d" % ("high" if v else "low", a, "low" if v else "high", f["period"] - a)
    else:
        shape = "%d changes" % k
    pre = [x for x in f.get("pre", ()) if x[0] >= 0]
    return ("never stops and does not depend on the message: %sfrom cycle %d on it repeats every %s (%.6g Hz), %s"
            % ("after %d change(s) at the start (cycle %s), " % (len(pre), ", ".join(str(t) for t, _ in pre)) if pre else "",
               t0, fmt_time(f["period"], clk), clk / float(f["period"]), shape))


def free_between(fr, pads, clk):
    """What the description says about the lines that run free."""
    names = " and ".join(pad_name(pads[ch]) for ch in sorted(fr["pins"]))
    L = ["%s %s on whether or not a message is sent; the program's second thread does nothing else, and the "
         "first thread sends the messages on the other lines, counted in cycles from the same start so that the two "
         "stay in step." % (names, "go" if len(fr["pins"]) > 1 else "goes")]
    if fr["poll"]:
        L.append("With no message waiting the first thread looks for one every %s, so a message that comes late "
                 "still starts in step with %s." % (fmt_time(fr["poll"], clk), names))
    elif fr["F"] is None:
        L.append("No recording showed two messages, so it is not known where a later message may start against %s: "
                 "a message that is not waiting when the one before ends may be sent out of step with them." % names)
    else:
        L.append("A message that is not waiting when the one before ends is sent as soon as it comes, in step with "
                 "%s only if it comes a whole number of their periods later." % names)
    return L


def learn_free(case, log):
    """Lines that never stop are given to the chip's second thread, which
    does nothing else; the other lines are learned as if those were not
    there, and the two parts are put together and checked against the
    recordings as one program. None when no line runs free."""
    free = free_running(case, case["recs"])
    if not free:
        return None
    pads = case["pads"]
    log("pad(s) %s never stop and do not depend on the message (period %s cycles): the second thread makes them" % (
        ", ".join(str(pads[ch]) for ch in sorted(free)), ", ".join(str(free[ch]["period"]) for ch in sorted(free))))
    recs = []
    for r in case["recs"]:
        x = shifted(r, T1_LEAD)
        x.edges = [[] if ch in free else e for ch, e in enumerate(x.edges)]
        recs.append(x)
    # a message may take exactly one period of those lines, or the time between two of their changes
    periods = set()
    for f in free.values():
        periods.add(f["period"])
        k = len(f["pattern"])
        if f["period"] % k == 0 and all(f["pattern"][i + 1][0] - f["pattern"][i][0] == f["period"] // k for i in range(k - 1)):
            periods.add(f["period"] // k)
    Pt = 1
    for f in free.values():
        Pt = Pt * f["period"] // _gcd(Pt, f["period"])
    p0 = min(f["period"] for f in free.values())
    if Pt % p0 == 0:
        # a slot of a frame: so many periods of the fastest line (a bit clock) as go evenly into the common period
        periods |= set(p0 * m for m in (8, 16, 24, 32) if Pt % (p0 * m) == 0)
    periods = sorted(x for x in periods | {Pt} if x % 2 == 0 and x >= 16)
    # one write of the whole uio port by the first thread would also write a pin the second thread drives
    res = learn(dict(case, recs=recs, nofree=True, periods=periods, noport=any(pads[ch] < 8 for ch in free)), log)
    notes = res["notes"]
    if notes.get("gap_late"):
        raise Decline("pad(s) %s never stop, and the program for the other lines needs %d cycles more between two messages "
                      "than the device: the second message would be out of step with them" % (
                          ", ".join(str(pads[ch]) for ch in sorted(free)), notes["gap_late"]))
    try:
        t1, Pt = emit_free(case, free, res["model"].init, notes.get("start_late", 0))
    except Late as e:
        raise Decline("pad(s) %s never stop and the second thread cannot make them: %s" % (
            ", ".join(str(pads[ch]) for ch in sorted(free)), e))
    lines = res["text"].rstrip("\n").split("\n")
    nhead = 0
    while nhead < len(lines) and lines[nhead].startswith(";"):
        nhead += 1
    body = lines[nhead:]
    # where the first thread waits for a message it looks once every `poll` cycles, so that a
    # message that comes late is still sent in step with the lines that never stop
    F = None
    if res.get("cont"):
        F = res["cont"]["P"]
    elif res["gap"] is not None and not res.get("guessed_gap"):
        ev = res["model"].events
        F = ev[-1]["t"] - ev[res["q"]]["t"] + res["gap"]
    poll = _gcd(F, Pt) if F else None
    wait = "        bfe main"
    if poll and poll >= 4 and not res.get("cont") and body.count(wait) == 1 and "frame:" not in body:
        k = body.index(wait)
        pad = [x.replace("{W}", "PW").replace("{V}", "PV").replace("{U}", "PU") for x in pad_code(poll // 2 - 2)]
        body[k:k + 1] = ["        bfne frame"] + [("%-7s %s" % tuple(x.split(" ", 1)) if re.match(r"^\w+:", x) else "        " + x)
                                                  for x in pad] + ["        jmp main", "frame:"]
    elif not res.get("cont"):
        poll = None
    text = "\n".join(lines[:nhead] + ["        " + x for x in T1_PROLOGUE] + body
                     + ["; the second thread: the lines that never stop"]
                     + [x if x.endswith(":") else ("%-7s %s" % (x.split(":", 1)[0] + ":", x.split(":", 1)[1].strip())
                                                   if re.match(r"^\w+:", x) else "        " + x) for x in t1 if x]) + "\n"
    try:
        words = assemble(text, case["clk"])
    except Late as e:
        raise Decline("with a second thread for the lines that never stop: %s" % e)
    if len(words) > MAX_WORDS:
        raise Decline("with a second thread for the lines that never stop the program has %d words, the tile holds %d" % (
            len(words), MAX_WORDS))
    limit = max(2, notes.get("limit", 0), notes.get("skew", 0))
    ok, worst, why = verify(case, words, notes, limit)
    log("two threads: %d words, %s" % (len(words), "reproduces the recordings (worst %d)" % worst if ok else why))
    if not ok:
        raise Decline("pad(s) %s never stop; with the second thread making them no program reproduced the recordings: %s" % (
            ", ".join(str(pads[ch]) for ch in sorted(free)), why))
    # the description counts cycles as the recordings do
    for e in res["model"].events:
        e["t"] += T1_LEAD
    res.update(text=text, words=len(words), worst=max(worst, res["worst"]),
               free=dict(pins=free, Pt=Pt, poll=poll, F=F))
    return res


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


# ---------------------------------------------------------------- family f1: a source that is not on the chip's clock

def _even(x):
    """The even cycle nearest to x (a thread writes a pin every second cycle)."""
    return 2 * int(x / 2.0 + 0.5) if x >= 0 else -2 * int(-x / 2.0 + 0.5)


def _grid_walk(T, U, lim):
    """Lay the times T (rising) on a grid of U: [(segment, units from the
    segment's first time)]. A time that is no whole number of units after
    the one before it, within lim, starts a new segment with its own
    origin. The unit is fitted again as the walk goes, so that an estimate
    from the first short stretch does not have to hold over the whole wave."""
    place = [(0, 0)]
    seg, n = 0, 0
    sxx = sxy = 0.0
    for i in range(1, len(T)):
        d = T[i] - T[i - 1]
        k = int(d / U + 0.5)
        if abs(d - k * U) <= lim and (k or d <= lim):
            n += k
            if k:
                sxx += k * k
                sxy += k * d
                U = sxy / sxx
        else:
            seg, n = seg + 1, 0
        place.append((seg, n))
    return place


def _grid_solve(T, place):
    """Least squares for T = origin of the segment + units * U: (U, the
    origins, U's standard error)."""
    nseg = place[-1][0] + 1
    cnt, sn, st = [0] * nseg, [0.0] * nseg, [0.0] * nseg
    for t, (s, n) in zip(T, place):
        cnt[s] += 1
        sn[s] += n
        st[s] += t
    sxx = sxy = 0.0
    for t, (s, n) in zip(T, place):
        dn = n - sn[s] / cnt[s]
        sxx += dn * dn
        sxy += dn * (t - st[s] / cnt[s])
    if sxx <= 0:
        return None
    U = sxy / sxx
    org = [st[s] / cnt[s] - U * sn[s] / cnt[s] for s in range(nseg)]
    res = sum((t - org[s] - n * U) ** 2 for t, (s, n) in zip(T, place))
    dof = len(T) - nseg - 1
    se = (res / dof / sxx) ** 0.5 if dof > 0 else None
    return U, org, se


def fit_grid(model, singles, jitter):
    """A wave whose changes do not sit at the same cycle in every recording
    (a source with a clock of its own): is there one unit of time, a real
    number of cycles, such that every change is a whole number of units
    after the one before? Then the model's times are put on that grid, each
    at the even cycle nearest to it, so that the program's error does not
    grow along the message. Returns the fit or None."""
    raw = {}
    for ch in range(len(model.init)):
        rep, where, _ = cluster_bounds(singles, ch, jitter)
        for r in singles:
            for t, _ in r.edges[ch]:
                raw.setdefault((ch, rep[where[t]]), []).append(t)
    pts = []
    for e in model.events:
        xs = raw.get((e["ch"], e["t"]))
        if not xs or e["w"] == "B":
            return None
        pts.append((sum(xs) / float(len(xs)), e, xs))
    pts.sort(key=lambda p: p[0])
    T = [p[0] for p in pts]
    lim = 2.0 * model.tol + 2
    steps = sorted(b - a for a, b in zip(T, T[1:]) if b - a > lim)
    if len(steps) < 4:
        return None
    best = None
    for div in (1, 2, 3, 4):                  # the shortest stretch seen may be several units long
        U = steps[0] / div
        if U < 4 * lim:
            break
        place = _grid_walk(T, U, lim)
        got = _grid_solve(T, place)
        if got is None:
            continue
        U, org, se = got
        nseg = len(org)
        if nseg > 1 + len(T) // 8 or any(abs(t - org[s] - n * U) > lim for t, (s, n) in zip(T, place)):
            continue
        best = (U, org, se, place)
        break
    if best is None:
        return None
    U, org, se, place = best
    spread = 0
    last = {}
    for (mean, e, xs), (s, n) in zip(pts, place):
        t = _even(org[s] + n * U)
        if e["ch"] in last and t <= last[e["ch"]]:
            return None
        last[e["ch"]] = t
        spread = max(spread, max(abs(x - t) for x in xs))
        e["t"] = t
    model.events.sort(key=lambda e: (e["t"], e["ch"]))
    return dict(unit=U, se=se, origins=org, spread=spread, places=len(T),
                units=max(n for _, n in place), edges=sum(len(p[2]) for p in pts))


def build_fitted(case, singles, aff, jitter):
    """build_grid with the changes clustered, then put on a fitted grid."""
    model = build_grid(case, singles, aff, jitter)
    if not model.tol:
        raise Decline("the recordings agree to the cycle: nothing to fit")
    fit = fit_grid(model, singles, jitter)
    if fit is None:
        raise Decline("the changes wobble between recordings and lie on no single grid of a fixed unit")
    model.grid = fit
    # a change is matched to the model within the wobble seen, and a little more for the
    # recordings the fit did not see (those of several messages)
    model.tol = fit["spread"] + 2
    return model


def grid_gap(model, q, gap):
    """The time from a message's last change to the next message's first,
    put on the model's grid where the next message begins a whole number of
    units after this one began."""
    g = model.grid
    span = model.events[-1]["t"] - model.events[q]["t"]
    k = int((span + gap) / g["unit"] + 0.5)
    if k and abs(span + gap - k * g["unit"]) <= model.tol + 1:
        g["period_units"] = k
        return _even(k * g["unit"]) - span
    return gap - gap % 2


def _same_round(body, nodes, shift, snap):
    """Are `nodes` one more round of a loop's body, `shift` cycles later?"""
    if len(nodes) != len(body) or _sig(nodes) != _sig(body):
        return False
    for x, y in zip(body, nodes):
        if node_time(x) is not None and abs(node_time(y) - node_time(x) - shift) > snap:
            return False
        if not _close(x, y, snap):
            return False
    return True


def merge_loops(seq, snap=0, note=None):
    """compress folds the repeat that saves most first, which can leave one
    long repeat in pieces: a loop of loops of the same stretch, two loops
    of it side by side, a loop and one more round written out before or
    after it. The pieces are put together where the rounds then still
    start within `snap` cycles of their times. note: a dict that gets
    merged=True when anything was put together."""
    seq = [dict(nd, body=merge_loops(nd["body"], snap, note)) if nd["k"] == "loop" else nd for nd in seq]
    for nd in seq:
        if nd["k"] == "loop":
            nd["sig"] = _sig(nd["body"])
    again = True
    while again:
        again = False
        tick()
        for i, nd in enumerate(seq):
            if nd["k"] != "loop":
                continue
            body, n, P = nd["body"], nd["n"], nd["period"]
            if len(body) == 1 and body[0]["k"] == "loop" and (n - 1) * abs(P - body[0]["n"] * body[0]["period"]) <= snap:
                seq[i] = dict(body[0], n=n * body[0]["n"])
                again = True
                break
            w = len(body)
            nxt = seq[i + 1] if i + 1 < len(seq) else None
            if (nxt is not None and nxt["k"] == "loop" and nxt["period"] == P and nxt["sig"] == nd["sig"]
                    and _same_round(body, nxt["body"], n * P, snap)):
                seq[i:i + 2] = [dict(nd, n=n + nxt["n"])]
                again = True
                break
            if i + w < len(seq) and _same_round(body, seq[i + 1:i + 1 + w], n * P, snap):
                seq[i:i + 1 + w] = [dict(nd, n=n + 1)]
                again = True
                break
            if i - w >= 0 and _same_round(seq[i - w:i], body, P, 0):
                first = seq[i - w:i]
                seq[i - w:i + 1] = [dict(nd, n=n + 1, body=first, t=first_time(first))]
                again = True
                break
        if again and note is not None:
            note["merged"] = True
    return seq


def with_merge(seq):
    """Every attempt first with the pieces of a repeat put together
    (merge_loops), then, if that changed anything, as it was."""
    for o in seq:
        m = dict(o, merge=True)
        yield m
        if m.get("merged"):
            yield dict(o, name=o["name"] + ", repeats left as first folded")


def grid_words(model, clk):
    """The fitted grid, for the description."""
    g = model.grid
    text = ("The device is not on the chip's clock: the same change comes up to %d cycles earlier or later from one "
            "recording to the next. All changes lie on one grid, a whole number of units after the one before: "
            "one unit is %.2f cycles%s (%.3f us, %.6g units a second), fitted over %d changes in the recordings, "
            "the longest stretch %d units." % (
                g["spread"], g["unit"], "" if g["se"] is None else ", give or take %.2g" % max(g["se"], 0.001),
                g["unit"] * 1e6 / clk, clk / g["unit"], g["edges"], g["units"]))
    if len(g["origins"]) > 1:
        text += (" The wave is in %d parts, each on that grid from its own first change; the time between two parts is "
                 "no whole number of units." % len(g["origins"]))
    text += (" The chip counts whole cycles and writes a pin every second cycle: the program writes each change in the "
             "slot nearest to the grid, and a repeat that is folded into a loop within 2 cycles of it, so its error "
             "does not grow along a message.")
    if g.get("period_units"):
        text += " A message that follows another begins %d units after it began." % g["period_units"]
    return text


def first_change(r):
    return min([e[0][0] for e in r.edges if e] or [None], key=lambda t: (t is None, t))


def shifted(r, d):
    """A recording moved d cycles earlier."""
    x = Rec()
    x.msgs, x.complete, x.init = r.msgs, r.complete, r.init
    x.edges = [[(t - d, v) for t, v in e] for e in r.edges]
    x.end = r.end - d
    return x





def rest_levels(singles):
    """Per pin, the level every recording ends at (the level before the
    first change where they do not agree)."""
    out = []
    for ch, lvl in enumerate(singles[0].init):
        ends = set(r.edges[ch][-1][1] if r.edges[ch] else r.init[ch] for r in singles)
        out.append(ends.pop() if len(ends) == 1 else lvl)
    return out


# ---------------------------------------------------------------- lengths on some pins, levels on the others

def warp_pins(singles):
    """(pins whose changes are the same sequence in every recording, the
    other pins that change at all)."""
    same, other = [], []
    for ch in range(len(singles[0].init)):
        seqs = [[v for _, v in r.edges[ch]] for r in singles]
        if not any(seqs):
            continue
        (same if all(s == seqs[0] for s in seqs) else other).append(ch)
    return (same, other) if same and other else ([], [])


def build_warp(case, singles, aff, JITTER=2):
    """Some pins make the same changes in every recording at times that
    move with the message (lengths carry data); the other pins change, or
    not, at a fixed time after or before those changes (levels carry
    data). The first are read as lengths; the others' changes are then put
    on the timeline of a message whose lengths are all the shortest and
    read as levels there."""
    same, other = warp_pins(singles)
    if not same:
        raise Decline("no pin makes the same changes in every recording while another does not")
    proj = []
    for r in singles:
        x = shifted(r, 0)
        x.edges = [e if ch in same else [] for ch, e in enumerate(r.edges)]
        proj.append(x)
    base = build_dur(case, proj, aff, JITTER)
    bt = [e["t"] for e in base.events]
    act = [[t for t, _, _ in merged(x)] for x in proj]
    n = len(bt)
    moves = [e["dsite"] is not None or e.get("num") is not None or bool(e.get("more")) for e in base.events]
    # in a stretch whose length moves, the other pins' changes keep their distance from the change
    # before it or from the one after it: whichever gives the fewer different distances
    late = [False] * (n + 1)              # late[i]: in the stretch before change i they are counted back from it
    for i in range(1, n):
        if not moves[i]:
            continue
        before, after = set(), set()
        for k, r in enumerate(singles):
            for ch in other:
                for t, _ in r.edges[ch]:
                    if act[k][i - 1] <= t < act[k][i]:
                        before.add((ch, (t - act[k][i - 1]) // (2 * JITTER + 1)))
                        after.add((ch, (act[k][i] - t) // (2 * JITTER + 1)))
        late[i] = len(after) < len(before)
    warped = []
    for k, r in enumerate(singles):
        x = shifted(r, 0)
        x.edges = []
        for ch, e in enumerate(r.edges):
            if ch in same:
                pos = [j for j, (_, c, _) in enumerate(merged(proj[k])) if c == ch]
                x.edges.append([(bt[j], v) for j, (_, v) in zip(pos, e)])
                continue
            out = []
            for t, v in e:
                i = 0
                while i < n and act[k][i] <= t:
                    i += 1                  # i: the first change of the steady pins after t
                if i < n and late[i]:
                    tb = bt[i] - (act[k][i] - t)
                elif i == 0:
                    tb = t
                else:
                    tb = bt[i - 1] + (t - act[k][i - 1])
                if out and tb <= out[-1][0]:
                    raise Decline("on the timeline of the shortest lengths two changes of a pin fall together")
                out.append((tb, v))
            x.edges.append(out)
        warped.append(x)
    g = build_grid(case, warped, aff, JITTER)
    # the lengths go to the same changes of the steady pins; where the other pins' changes are
    # counted back from such a change, to the first of them (the wait comes before it)
    nth = {}
    k_of = []
    for e in base.events:
        nth[e["ch"]] = nth.get(e["ch"], 0) + 1
        k_of.append((e["ch"], nth[e["ch"]]))
    where = {}
    nth = {}
    for j, e in enumerate(g.events):
        if e["ch"] in same:
            if e["w"] != "c":
                raise Decline("a pin that makes the same changes in every recording does not, on the timeline of the shortest lengths")
            nth[e["ch"]] = nth.get(e["ch"], 0) + 1
            where[(e["ch"], nth[e["ch"]])] = j
    if len(where) != n:
        raise Decline("the changes of the steady pins do not keep their order on the timeline of the shortest lengths")
    for i, e in enumerate(base.events):
        j = where[k_of[i]]
        if moves[i]:
            if late[i]:
                lo = where[k_of[i - 1]]
                first = [x for x in range(lo + 1, j) if g.events[x]["ch"] in other]
                j = first[0] if first else j
            dst = g.events[j]
            for key in ("dsite", "extra", "more", "num"):
                if key in e:
                    dst[key] = e[key]
    g.kind = "D"
    g.tol = max(g.tol, base.tol)
    g.init = list(singles[0].init)
    return g


# ---------------------------------------------------------------- lengths and pulse counts that carry a number

def number_fields(msgs):
    """The parts of a message that may be a number, most natural first:
    whole bytes, two bytes (low first, high first), then runs of bits of
    one byte and of two."""
    nbytes = len(msgs[0])
    vary = [any(m[i] != msgs[0][i] for m in msgs) for i in range(nbytes)]
    out = [dict(byte=i, nb=1, le=True, lo=0, width=8) for i in range(nbytes) if vary[i]]
    pairs = [i for i in range(nbytes - 1) if vary[i] and vary[i + 1]]
    out += [dict(byte=i, nb=2, le=le, lo=0, width=16) for i in pairs for le in (True, False)]
    for width in range(7, 1, -1):
        out += [dict(byte=i, nb=1, le=True, lo=lo, width=width) for i in range(nbytes) if vary[i] for lo in range(9 - width)]
    for width in range(15, 8, -1):
        out += [dict(byte=i, nb=2, le=le, lo=lo, width=width) for i in pairs for le in (True, False) for lo in range(17 - width)]
    return out


def field_raw(f, msg):
    b = f["byte"]
    if f["nb"] == 1:
        v = msg[b]
    elif f["le"]:
        v = msg[b] | (msg[b + 1] << 8)
    else:
        v = (msg[b] << 8) | msg[b + 1]
    return (v >> f["lo"]) & ((1 << f["width"]) - 1)


def num_units(nu, msg):
    """What a number site counts for one message: the field's value (or,
    where the length falls as the value rises, its distance from the top),
    less the value the site's fixed part already holds."""
    v = field_raw(nu["f"], msg)
    if nu.get("table") is not None:
        return v
    if nu["neg"]:
        v = nu["top"] - v
    return max(0, v - nu["f0"])


def num_shift(nu, msg):
    """Cycles (pulses, for a train) a number site adds for one message."""
    v = num_units(nu, msg)
    if nu.get("table") is not None:
        if v not in nu["table"]:
            raise Decline("a symbol value that no recording showed")
        return nu["table"][v]
    return nu["a"] * v


def number_fit(y, msgs, tol):
    """y (one value a recording) = c + a * field for some part of the
    message: (field, a, c) or None. The fit is a straight line through
    every recording, to within tol."""
    R = len(y)
    lo_r = min(range(R), key=lambda r: y[r])
    hi_r = max(range(R), key=lambda r: y[r])
    if y[hi_r] - y[lo_r] <= tol:
        return None
    for f in number_fields(msgs):
        F = [field_raw(f, m) for m in msgs]
        d = F[hi_r] - F[lo_r]
        if d == 0:
            continue
        a0 = (y[hi_r] - y[lo_r]) // d
        for a in (a0, a0 + 1):
            if a == 0:
                continue
            res = [y[r] - a * F[r] for r in range(R)]
            if max(res) - min(res) > 2 * tol:
                continue
            c = _mode(res)
            if any(abs(x - c) > tol for x in res):
                c = (max(res) + min(res)) // 2
            if len(set(F)) >= 3:
                return f, a, c
    return None


def _number_site(f, a, c, floor, msgs):
    """A number site from a fit: its fixed part is never below `floor`."""
    top = (1 << f["width"]) - 1
    neg = a < 0
    if neg:
        c, a = c + a * top, -a
    nu = dict(f=f, a=a, neg=neg, top=top, f0=0)
    if c - floor < NUMBER_ROOM[0]:
        # the line reaches below what can be, or leaves the program no time to work out the count
        # before the shortest length: the program counts from the least value that does
        nu["f0"] = -(-(floor + NUMBER_ROOM[0] - c) // a)
        NUMBER_ROOM[1] += 1
    c += a * nu["f0"]
    nu["t"] = c
    return nu


NUMBER_ROOM = [0, 0]     # cycles a number's fixed part is to leave after the change before it; times it was used


def tight_numbers(build, room=48):
    """Does a reading hold a number whose shortest length leaves the
    program less than `room` cycles?"""
    try:
        with_room(build, room)
    except Exception:
        return False
    return True


def with_room(build, room=48):
    """A reading in which numbers are counted from a value that leaves the
    program time to work; declined where that changes nothing."""
    NUMBER_ROOM[:] = [room, 0]
    try:
        model = build()
    finally:
        used = NUMBER_ROOM[1]
        NUMBER_ROOM[:] = [0, 0]
    if not used:
        raise Decline("every number's shortest length leaves the program time already")
    return model


def number_time(tau, msgs, events, tol):
    """A change whose time takes many values: a fixed time plus so many
    cycles for every unit of a number in the message."""
    got = number_fit(tau, msgs, tol)
    if got is None:
        return None
    f, a, c = got
    if a % 2:
        return None                     # not a whole number of slots a unit: left to the other readings
    return _number_site(f, a, c, events[-1]["t"] if events else 0, msgs)


def number_count(ns, msgs):
    """A train whose number of pulses takes many values: a fixed number
    plus one for every unit of a number in the message."""
    got = number_fit(ns, msgs, 0)
    if got is None or abs(got[1]) != 1:
        return None
    return _number_site(got[0], got[1], got[2], 0, msgs)


def symbol_time(tau, msgs, tol):
    """A change whose time takes more than two values that are no number:
    one length for each value of two (or three) neighbouring bits of a
    byte, looked up."""
    nbytes = len(msgs[0])
    for width in (2, 3):
        for i in range(nbytes):
            for lo in sorted(range(9 - width), key=lambda x: (x % width != 0, x)):
                groups = {}
                for r, m in enumerate(msgs):
                    groups.setdefault((m[i] >> lo) & ((1 << width) - 1), []).append(tau[r])
                if len(groups) < 1 << width or any(max(g) - min(g) > 2 * tol for g in groups.values()):
                    continue
                table = dict((v, _mode(g)) for v, g in groups.items())
                base = min(table.values())
                if len(set(table.values())) < 3 or any((x - base) % 2 for x in table.values()):
                    continue
                return dict(f=dict(byte=i, nb=1, le=True, lo=lo, width=width), t=base,
                            table=dict((v, x - base) for v, x in table.items()))
    return None


class NumberUse(object):
    """A number site as a user of its message bytes (beside the units)."""

    def __init__(self, first):
        self.first = first
        self.src = ("n", None)


def number_bytes(nu):
    b = nu["f"]["byte"]
    return [b] if nu["f"]["nb"] == 1 else [b, b + 1]


def number_users(ev, by_byte):
    """Enter every number site among the users of its bytes, in the order
    of first use, so that the bytes are kept until the last of them. The
    symbols of one byte, taken in order by nobody else, use it up."""
    mine = {}
    for i, e in enumerate(ev):
        for nu in (e.get("num"), e.get("numc")):
            if nu is not None:
                nu["use"] = NumberUse(i)
                nu["stream"] = 0
                for b in number_bytes(nu):
                    by_byte.setdefault(b, []).append(nu["use"])
                    mine.setdefault(b, []).append(nu)
    for b, nus in mine.items():
        by_byte[b].sort(key=lambda u: u.first)
        w = nus[0]["f"]["width"]
        los = [nu["f"]["lo"] for nu in nus]
        if (len(by_byte[b]) == len(nus) and 8 % w == 0 and len(nus) == 8 // w
                and all(nu.get("table") is not None and nu["f"]["width"] == w for nu in nus)):
            if los == list(range(0, 8, w)):
                for nu in nus:
                    nu["stream"] = 1
            elif los == list(range(8 - w, -1, -w)):
                for nu in nus:
                    nu["stream"] = -1


def _fetch(dst, src, pack):
    R, half = src
    out = ["mov %s, %s" % (dst, R)]
    if half:
        out += ["swap %s" % dst, "andi %s, 255" % dst]
    elif pack:
        out.append("andi %s, 255" % dst)
    return out


def number_text(nu, srcs, pack):
    """Instructions that leave what a number site counts in r7, with Z set
    when it is 0. srcs: where each of its bytes is kept, (register, high
    half?)."""
    f = nu["f"]
    if f["nb"] == 1:
        lines = _fetch("r7", srcs[0], pack)
    else:
        hi, lo = (srcs[1], srcs[0]) if f["le"] else (srcs[0], srcs[1])
        lines = _fetch("r7", hi, pack) + ["swap r7"]
        if lo[1] or pack:
            lines += _fetch("r6", lo, pack) + ["or r7, r6"]
        else:
            lines.append("or r7, %s" % lo[0])
    lines += ["shr r7"] * f["lo"]
    if f["lo"] + f["width"] < 8 * f["nb"]:
        mask = (1 << f["width"]) - 1
        lines += ["andi r7, %d" % mask] if mask < 256 else ["ldw r6, %d" % mask, "and r7, r6"]
    if nu.get("table") is not None:
        return lines
    if nu["neg"]:
        top = nu["top"]
        lines += ["xori r7, %d" % top] if top < 256 else ["not r7"] if top == M16 else ["ldw r6, %d" % top, "xor r7, r6"]
    if 0 < nu["f0"] < 128:
        lines += ["addi r7, %d" % -nu["f0"], "bcc {NS}"]
    elif nu["f0"]:
        lines += ["ldw r6, %d" % nu["f0"], "sub r7, r6", "bcs {NS}"]
    return lines


def case_code(table):
    """Slot-exact instructions that wait table[r7] slots more than the
    least: (lines, slots the case with nothing added takes)."""
    cases = sorted(table.items(), key=lambda kv: (kv[1], kv[0]))
    m = len(cases)
    lines = []
    tests, bra = [], []
    for j, (v, x) in enumerate(cases):
        if j < m - 1:
            lines += ["cmpi r7, %d" % v, "beq {K%d}" % j]
        tests.append(2 * min(j + 1, m - 1))
        bra.append(0 if j == 0 else 1)
    N = max(tests[j] + bra[j] - cases[j][1] for j in range(m))
    for j in [m - 1] + list(range(m - 2, -1, -1)):
        block = [x.replace("{", "{k%d" % j) for x in pad_code(N + cases[j][1] - tests[j] - bra[j])]
        if j:
            block.append("bra {KE}")
        if j < m - 1:
            block = ["{K%d}:" % j] + block
        lines += block
    lines.append("{KE}:")
    return lines, N


def number_keep(nu, i, by_byte, hold, pop_through, pack):
    bs = number_bytes(nu)
    pop_through(max(bs), i)
    if any(b not in hold for b in bs):
        raise Late("a message byte that carries a number is taken from the inbox before it can be kept")
    return bs, [hold[b] for b in bs]


def number_wait(nu, i, by_byte, hold, pop_through, chain, unkeep, opts):
    """The wait of a number site before event i, as one stretch of
    instructions: so many slots for every unit, or the looked-up amount."""
    bs, srcs = number_keep(nu, i, by_byte, hold, pop_through, opts.get("pack"))
    regs_ = tuple(R for R, _ in srcs)
    if nu.get("table") is not None:
        table = dict((v, x // 2) for v, x in nu["table"].items())
        R, half = srcs[0]
        w = nu["f"]["width"]
        if nu["stream"] and not half and not opts.get("pack"):
            # the byte's symbols in order: each takes the low bits and shifts the byte on
            if nu["stream"] < 0:
                if nu["f"]["lo"] == 8 - w:
                    chain("rev8 %s" % R, (R,), i, i)
                table = dict((int(("{:0%db}" % w).format(v)[::-1], 2), x) for v, x in table.items())
            lines = ["mov r7, %s" % R, "andi r7, %d" % ((1 << w) - 1)] + ["shr %s" % R] * w
        else:
            lines = number_text(nu, srcs, opts.get("pack"))
        code, n = case_code(table)
        slots = count_words("\n".join(lines)) + n
        lines += code
    else:
        lines = number_text(nu, srcs, opts.get("pack"))
        a2 = nu["a"] // 2
        if a2 - 1 > 65538:
            raise Decline("a number's unit is %d cycles: longer than the wait loop counts" % nu["a"])
        body = pad_code(a2 - 1) + ["djnz r7, {NL}"]
        body[0] = "{NL}: " + body[0]
        slots = count_words("\n".join(lines)) + 1
        lines += ["beq {NS}"] + body + ["{NS}:"]
    chain("\n".join(lines), regs_, i, i, slots)
    for b in bs:
        if by_byte[b][-1] is nu["use"]:
            unkeep(b, i)


def number_pulses(e, i, by_byte, hold, pop_through, regfloor, unkeep, opts):
    """The instructions that put a train's number of pulses in r7."""
    nu = e["numc"]
    bs, srcs = number_keep(nu, i, by_byte, hold, pop_through, opts.get("pack"))
    lines = number_text(nu, srcs, opts.get("pack"))
    if "{NS}" in lines[-1]:
        raise Decline("a pulse count that starts above the least value of its number is not modelled")
    n = e["n"]
    if n >= 128:
        lines += ["ldw r6, %d" % n, "add r7, r6"]
    elif n:
        lines.append("addi r7, %d" % n)
    else:
        lines.append("beq {BZ}")
    for (R, _), b in zip(srcs, bs):
        regfloor[R] = max(regfloor.get(R, 0), i + 1)
        if by_byte[b][-1] is nu["use"]:
            unkeep(b, i)
    return lines


def field_words(f):
    if f["nb"] == 1:
        what = "message byte %d" % f["byte"]
    else:
        what = "message bytes %d and %d as one number, the %s the high half" % (
            f["byte"], f["byte"] + 1, "second" if f["le"] else "first")
    if f["width"] < 8 * f["nb"]:
        what = "bits %d to %d of %s" % (f["lo"], f["lo"] + f["width"] - 1, what)
    return what


def length_words(model, pads, clk):
    """The description's lines on how lengths carry the data."""
    ev = model.events
    first = "Every message makes the same sequence of pin changes"
    if any(e["site"] is not None for e in ev):
        first = ("Some pins make the same sequence of changes in every message, at times that move with the message; "
                 "the other pins take levels that depend on the message, at fixed distances from those changes. "
                 "On the first")
    if any(e["dsite"] is not None or e.get("csite") is not None for e in ev):
        first += ("; the time between some of them takes one of two values, chosen by one bit each (pulse width or "
                  "pulse distance coding).")
    else:
        first += "; the times between some of them carry the data."
    return [first] + number_words(model, pads, clk)


def number_words(model, pads, clk):
    """The description's lines for lengths and counts that are numbers."""
    out = []
    for e in model.events:
        for key in ("num", "numc"):
            nu = e.get(key)
            if nu is None:
                continue
            p = pad_name(pads[e["ch"]])
            where = "the change of %s at cycle %d (%s)" % (p, e["t"], "to high" if e["v"] else "to low") if e["w"] != "B" \
                else "the pulse train of %s at cycle %d" % (p, e["t"])
            if nu.get("table") is not None:
                out.append("A length looked up: %s comes later by %s cycles for the values 0 to %d of %s." % (
                    where, ", ".join(str(nu["table"][v]) for v in sorted(nu["table"])), len(nu["table"]) - 1, field_words(nu["f"])))
                continue
            unit = "%d cycles" % nu["a"] if key == "num" else "%d pulse(s)" % nu["a"]
            count = "every unit of %s" % field_words(nu["f"])
            if nu["neg"]:
                count = "every unit that %s is below %d" % (field_words(nu["f"]), nu["top"])
            if nu["f0"]:
                count += " above %d (the program has no time for a shorter one: a smaller value is sent as %d)" % (nu["f0"], nu["f0"])
            if key == "num":
                out.append("A length that is a number: %s comes later by %s for %s." % (where, unit, count))
            else:
                out.append("A pulse count that is a number: %s has %d pulses and %s more for %s." % (where, e["n"], unit, count))
    if len(out) > 12:
        out = out[:12] + ["... and %d more lengths or counts that are numbers." % (len(out) - 12)]
    return out


def state_hint(model, fields, msg, lv, E, pos, k, tol):
    """Why a later message of a back-to-back run is not the message alone,
    where that can be said: the same changes with a few of the times
    between them different is something kept from message to message."""
    for q in range(k, -1, -1):
        try:
            pr = predict(model, fields, msg, q, lv)[0]
        except Decline:
            return ""
        seg = E[pos:pos + len(pr)]
        if len(pr) < 4 or [(c, v) for _, c, v in pr] != [(c, v) for _, c, v in seg]:
            continue
        off = [j for j in range(1, len(pr)) if abs((pr[j][0] - pr[j - 1][0]) - (seg[j][0] - seg[j - 1][0])) > tol]
        if 0 < len(off) <= 4:
            return (": it makes the same changes as the message alone, and the time before %d of them (change %s of a "
                    "message) is another: a part of the wave that depends on the messages sent before (a toggle bit, a "
                    "counter). What a device keeps from one message to the next is not modelled" % (
                        len(off), ", ".join(str(q + j) for j in off)))
    return ""


def leading_loop(nodes):
    """The loop a list of nodes begins with, before any timed write."""
    for nd in nodes:
        if nd["k"] == "loop":
            return [nd]
        if nd["k"] in ("w", "call"):
            break
    return []


def hopeless(opts, fields, dead, why=None, events=0):
    """Attempts that differ only in registers do not shrink a program that
    is far too long, and one that takes check fields byte by byte is the
    same program when no field has that choice: such attempts are left out.
    So is the rest of a reading of very many changes (each attempt takes
    seconds there) once six attempts have ended at the same place."""
    key = (opts["snap"], opts["alt"])
    if why is None:
        return "all" in dead or key in dead or (opts["alt"] and not any(fd.get("alt") for fd in fields))
    m = re.match(r"the program has (\d+) words", why)
    if m and int(m.group(1)) >= MAX_WORDS + MAX_WORDS // 4:
        dead.add(key)
    if events > LONG_READING and "slot(s) short" in why:
        dead.add(("at", why, opts["name"]))
        if sum(1 for d in dead if d[:2] == ("at", why)) >= 6:
            dead.add("all")
    return False


LONG_READING = 1000     # changes in a message past which a reading's attempts are cut short


# ---------------------------------------------------------------- runs that are not in the file

N_RANDOM, N_MULTI = 16, 4      # the training rule: one message, its one-bit flips, 16 more, 4 runs of several


def absent_runs(case):
    """How many runs of the training rule are not in the file. The rule makes
    one run for a first message, one for each of its bits that may change,
    16 more of one message and 4 of several (of one, where the device takes
    one message a run); the bits that may change are counted as those that
    differ somewhere among the labels in the file. Returns (absent, runs
    the rule makes, the most changes one recorded run has); absent is 0
    unless the recorded runs are long enough for the capture memory to be
    the reason (bits that may not change alone make the count too high)."""
    recs = case["recs"]
    labels = [m for r in recs for m in r.msgs]
    vary = 0
    for i in range(case["nbytes"]):
        d = 0
        for m in labels:
            d |= m[i] ^ labels[0][i]
        vary += popcount(d)
    total = 1 + vary + N_RANDOM + N_MULTI
    big = max(sum(len(e) for e in r.edges) for r in recs)
    absent = max(0, total - len(recs))
    cap = case.get("cap", 4088)
    several = any(len(r.msgs) > 1 for r in recs)
    # the capture memory is the reason only where the recorded runs are long: one near the limit,
    # or no run of several messages and two messages past it
    if not (10 * big >= 8 * cap or (not several and 20 * big > 9 * cap)):
        absent = 0
    return absent, total, big


def absent_text(case):
    absent, total, big = absent_runs(case)
    recs = case["recs"]
    ones = sum(1 for r in recs if len(r.msgs) == 1)
    cap = case.get("cap", 4088)
    return ("%d of %d runs do not fit the capture memory (about %d changes of the watched pins a run; the file holds %d "
            "run(s) of one message and %d of several, the longest with %d changes)" % (
                absent, total, cap - cap // 12, ones, len(recs) - ones, big))


def with_absent(case, reason):
    """A decline's reason, with the runs that are absent named first."""
    if case is None or not case.get("recs") or " runs do not fit the capture memory" in reason:
        return reason
    if not absent_runs(case)[0]:
        return reason
    return "%s; from the runs that are there: %s" % (absent_text(case), reason)


def direct_columns(cols, R):
    """Where the recordings cannot tell every message bit from combinations
    of the others, a place of the wave that is in every recording equal to
    one message bit (or its complement, or constant) is that: {vector:
    expression}, for the vectors that only one such reading gives."""
    full = (1 << R) - 1
    out, twice = {0: 0, full: 1}, set()
    for idx in range(1, len(cols)):
        for inv in (0, 1):
            v = cols[idx] ^ (full if inv else 0)
            if v in (0, full):
                continue
            if v in out:
                twice.add(v)
            out[v] = (1 << idx) | inv
    for v in twice:
        del out[v]
    return out


def enough_runs(case, aff, sites, fields):
    """With runs absent, a fit that the recorded runs leave open is not
    taken as learned: two message bits that were never different, or a
    computed field over bits whose effect cannot be told apart."""
    if not absent_runs(case)[0]:
        return
    full = (1 << aff.R) - 1
    vary = [k for k in range(aff.nbits) if aff.cols[1 + k] not in (0, full)]
    seen = {}
    for k in vary:
        v = min(aff.cols[1 + k], aff.cols[1 + k] ^ full)
        if v in seen:
            raise Decline("%s, and in those that are there bit %d of byte %d and bit %d of byte %d are never different, "
                          "so what each of them does cannot be told" % (absent_text(case), seen[v] & 7, seen[v] >> 3, k & 7, k >> 3))
        seen[v] = k
    open_bits = [k for k in aff.free if k in vary]
    if open_bits and (fields or any(s.expr is not None and weight(s.expr) > 1 for s in sites)):
        raise Decline("%s, and those that are there are too few to tell which message bits a computed part of the "
                      "message covers (%d message bits vary, %d recordings of one message)" % (
                          absent_text(case), len(vary), aff.R))


GAP_WORDS = {
    "quiet": "four times the longest quiet stretch inside one",
    "trail": "as long as the recordings of one message go on without a change after it",
    "twice": "twice the longest quiet stretch inside one (the recordings of one message end sooner than four times)",
}


def safe_gap(case, model, singles, q, gap):
    """No recording shows two messages (the device takes one a run, or runs
    of several do not fit the capture memory): the time to leave after a
    message. Long enough for a listener to see the message end (four times
    the longest stretch without a change inside one), but no longer than
    the recordings of one message go on after its last change, so that as
    many messages as the device sends fit in the time the device takes.
    Returns (cycles from a message's last event to the next message's
    first, the words that say which)."""
    ev = model.events[q:]

    def length(e):
        if e["w"] != "B":
            return 0
        return (e["n"] + (e["dn"] if e.get("csite") is not None else 0)) * e["P"]

    quiet = 0
    for a, b in zip(ev, ev[1:]):
        quiet = max(quiet, b["t"] + (b["extra"] if b["dsite"] is not None else 0) - a["t"] - length(a))
    if quiet <= 0:
        return gap, "quiet"
    trail = min(r.end - max([e[-1][0] for e in r.edges if e] or [0]) for r in singles)
    last = length(ev[-1])
    if trail >= 4 * quiet:
        return last + 4 * quiet, "quiet"
    if trail >= 2 * quiet:
        return last + trail - trail % 2, "trail"
    return last + 2 * quiet, "twice"


def pause_inside(singles):
    """Recordings that begin the same, change for change, and then go on
    the same way but a little sooner or later from one to the next (the
    device took a different time over something): (number of changes that
    agree, [time of the next one in each recording]), or None."""
    seqs = [merged(r) for r in singles]
    n = min(len(x) for x in seqs)
    k = 0
    while k < n and all(x[k] == seqs[0][k] for x in seqs):
        k += 1
    if k == 0 or k >= n or any(x[k][1:] != seqs[0][k][1:] for x in seqs):
        return None
    tk = [x[k][0] for x in seqs]
    if not 0 < max(tk) - min(tk) <= MAX_WOBBLE:
        return None
    return k, tk


def shifted_from(r, t0, d):
    """A recording with everything from cycle t0 on moved d cycles earlier."""
    x = Rec()
    x.msgs, x.complete, x.init = r.msgs, r.complete, r.init
    x.edges = [[(t - d if t >= t0 else t, v) for t, v in e] for e in r.edges]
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
    case = None
    try:
        case = load(argv[1])
        res = learn(case, log)
        desc = describe(case, res)
        prog = res["text"]
        status = "learned"
    except Decline as e:
        reason = with_absent(case, str(e))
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
