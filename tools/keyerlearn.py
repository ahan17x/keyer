#!/usr/bin/env python3
"""keyerlearn: learn a wire format from labelled recordings of it and write a
Keyer program that sends any new message in that format (docs/LEARN.md).

  python3 keyerlearn.py RECORDINGS.json OUTDIR

It is given the recordings (each labelled with the message bytes that were
sent) and the chip's own tools (assembler, instruction table, simulator of
one tile), and nothing else: no protocol name, no source, no judge. It
writes OUTDIR/result.json, OUTDIR/description.md and, when it learned the
format, OUTDIR/program.s.

How it works, as a protocol analyst would (sections of this file, in order):

1. Recordings and simulator (Run, load, simulate, compare). The edges of
   every recording; a harness that runs a program on keyersim and returns
   its edges in the recordings' time base.
2. Dependence (Fitter). A value per recording is fitted as: constant, one
   message bit (or its complement), or an affine function of several bits.
3. Alignment (align_fixed, align_order). Kind F: every recording changes
   pins only at instants of one common grid and the levels carry the data.
   Kind V: every recording has the same changes in the same order and the
   durations carry the data. A message-dependent start delay is removed
   first when neither fits (learn).
4. Steps (build_steps). One step = a wait, then pin writes: a level, a
   level taken from a bit, a toggle, a toggle taken from a bit.
5. Constant message bits (absorb). Where neighbours show which message bit
   a fixed stretch carries, it is sent from the message.
6. Data layer (build_stream, build_fields, fit_checks). The uses of bits in
   step order are the stream; runs of it are fields of a message byte in
   either bit order; other bits are fitted as parity, XOR of fields, sum of
   bytes or a CRC of 3..16 bits whose taps are read from the data.
7. Timing (classify, fit_timing). The timer period that puts most steps on
   its grid; the rest are counted delays.
8. Loops (find_loops, find_byte_loops). Bit loops inside byte loops.
9. Generator (Gen, generate). Keyer assembly with a static schedule: the
   cycle of every write is known when it is written.
10. Model and driver (learn, plan, verify, describe, attempt, run). The
   program is run on the simulator with every training message and compared
   edge for edge; anything that differs is a decline with the reason. A
   second attempt without step 5 is made before declining.

Not done here (see the declines): carrier bursts are not collapsed, wait
constants are not repaired from differences, check fields wider than 16
bits, frames that repeat while no message is waiting.

Only the standard library and keyerasm, keyer_isa, keyersim are imported.

SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyerasm  # noqa: E402
import keyersim  # noqa: E402

T_START = time.time()
BUDGET_S = 10 * 60
TRIGGER_LEAD = 400          # cycles before the first change when the recordings do not say
SLACK = [0]                 # cycles of tolerance for recordings of a source with its own clock (0: exact)
JITTER_MAX = 64             # largest message-dependent start delay that is taken as preparation time          # stop improving after this long
LOG = []


def log(*a):
    LOG.append(" ".join(str(x) for x in a))


OPT = {}                    # switches of the attempt being made (see run)


class Decline(Exception):
    """No format found that the program can send faithfully."""


# ---------------------------------------------------------------- recordings

class Run:
    """One recording: the messages sent and, per channel, the level before
    the start and every change [(cycle, level)]."""

    def __init__(self, messages, end, complete, edges):
        self.msgs = [list(m) for m in messages]
        self.end = int(end)
        self.complete = bool(complete)
        self.init = tuple(int(e[0][1]) for e in edges)
        self.raw = [[(int(t), int(v)) for t, v in e[1:]] for e in edges]
        self.chan = [list(e) for e in self.raw]      # logical channels (carrier collapsed)
        last = max([e[-1][0] for e in self.raw if e] or [0])
        self.horizon = max(self.end, last) + 2        # nothing is known after the last capture entry
        self.ev = []
        self.shift = 0

    def shift_by(self, o):
        """Moves every change o cycles earlier (o may be negative)."""
        if o:
            self.raw = [[(t - o, v) for t, v in e] for e in self.raw]
            self.chan = [[(t - o, v) for t, v in e] for e in self.chan]
            self.end -= o
            self.horizon -= o
            self.shift += o
            self.merge()

    def merge(self):
        """self.ev: [(cycle, state)] with state the tuple of levels after
        every change at that cycle."""
        st = list(self.init)
        times = {}
        for c, e in enumerate(self.chan):
            for t, v in e:
                times.setdefault(t, []).append((c, v))
        ev = []
        for t in sorted(times):
            for c, v in times[t]:
                st[c] = v
            ev.append((t, tuple(st)))
        self.ev = ev


def load(path):
    with open(path) as f:
        d = json.load(f)
    pads = [int(c["pad"]) for c in d["channels"]]
    info = dict(clk=int(d["clock_hz"]), pads=pads, nbytes=int(d["message_bytes"]), case=d.get("case", 0),
                origin=d.get("origin"))
    recs = d["recordings"]
    if info["origin"] == "trigger":
        # Cycle 0 is each recording's first change and the level before it is the idle level. The time
        # from the start to the first change is not known: the program is given a lead of its own, in
        # which it first puts every pad at its idle level (from the level a pad has before any firmware).
        gaps = sorted(b[0] - a[0] for r in recs for e in r["edges"] for a, b in zip(e[1:], e[2:]))
        lead = min(20000, max(TRIGGER_LEAD, 4 * (gaps[len(gaps) // 2] if gaps else 0)))
        info["lead"] = lead
        out = []
        for r in recs:
            edges = []
            for c, e in enumerate(r["edges"]):
                rest = 1 if pads[c] < 8 else 0
                e2 = [[-1, rest]]
                if int(e[0][1]) != rest:
                    e2.append([8 + 4 * c, int(e[0][1])])
                edges.append(e2 + [[int(t) + lead, v] for t, v in e[1:]])
            out.append(dict(r, edges=edges, end=int(r["end"]) + lead))
        recs = out
    runs = [Run(r["messages"], r["end"], True, r["edges"]) for r in recs]
    return info, runs


# ---------------------------------------------------------------- the simulator

def assemble(src):
    words, syms, _ = keyerasm.assemble(src)
    if not words:
        raise ValueError("empty program")
    n = max(words) + 1
    return keyerasm.to_list(words)[:n], syms


def simulate(words, inbox, ncycles, pads, marks=None):
    """Run a program on one tile as the rig does (inbox filled, then thread
    0 started): per pad the list [(cycle, level)] of changes in the rig's
    cycle count, and the pads' levels before the start. Idle stretches
    (WAITD, DELAY) are skipped arithmetically. marks: a set of addresses;
    returns as third value [(cycle, address)] for each time thread 0
    completed the instruction at one of them."""
    m = keyersim.Machine()
    m.load(list(words))
    m.ext_uio = 0xFF
    for b in inbox:
        m.host_inbox_push(0, b)
    p0 = m.pad()
    m.host_run(0, True)
    th = m.threads
    imem = m.imem
    hits = []
    quiet = 0
    W_WAITD, W_DELAY, W_POP, W_HALT = 0xF300, 0xF400, None, 0xF100
    while m.cycle < ncycles:
        if quiet >= 6:
            # both threads blocked for a while: how long can nothing happen?
            skip = ncycles - m.cycle
            for t in th:
                if not t.running:
                    continue
                w = imem[t.pc & 0x1FF]
                hi = w & 0xFF00
                if hi == W_WAITD:
                    per = t.period
                    need = ((t.deadline + (w & 0xFF) - t.now) & 0xFFFF)
                    if need == 0 or need >= 0x8000:
                        skip = 0
                    elif per == 0:
                        pass
                    else:
                        skip = min(skip, t.prescale + (need - 1) * per - 4)
                elif hi == W_DELAY and t.delay_left > 3:
                    skip = min(skip, 2 * (t.delay_left - 3))
                elif (w & 0xF1F0) == 0xE020 and not t.inbox:      # POP on an empty inbox (major E, f = 1)
                    pass
                else:
                    skip = 0
            skip &= ~1
            if skip >= 8:
                for t in th:
                    if t.running and (imem[t.pc & 0x1FF] & 0xFF00) == W_DELAY and t.delay_left > 3:
                        t.delay_left -= skip // 2
                    per = t.period
                    if per:
                        if skip <= t.prescale:
                            t.prescale -= skip
                        else:
                            k = skip - (t.prescale + 1)
                            t.now = (t.now + 1 + k // per) & 0xFFFF
                            t.prescale = per - 1 - (k % per)
                pad = m.pad()
                m._pad2 = m._pad1 = pad
                lvl = (pad & 0xFFFF) | ((m.uo_out & 0xFC) << 16)
                m._lvl2 = m._lvl1 = lvl
                m.cycle += skip
                quiet = 0
                continue
        t = th[m.cycle & 1]
        pc = t.pc
        done = m.step()
        if m.executed and done:
            quiet = 0
            if marks is not None and t.tid == 0 and pc in marks:
                hits.append((m.cycle - 1, pc))
        else:
            quiet += 1
    edges = []
    for p in pads:
        lv = (p0 >> p) & 1
        e = []
        for when, uout, uoe, uo in m.pin_events:
            if p < 8:
                v = ((uout & uoe) | (0xFF & ~uoe)) >> p & 1
            else:
                v = (uo & 0xFC) >> (p - 16) & 1
            if v != lv:
                e.append((when + 1, v))
                lv = v
        edges.append(e)
    return edges, tuple((p0 >> p) & 1 for p in pads), hits


def merged(edges):
    out = [(t, c, v) for c, e in enumerate(edges) for t, v in e]
    out.sort()
    return out


def compare(got, want, horizon, tol=0):
    """First difference between two per-channel edge lists up to the cycle
    `horizon`: None, or (kind, channel, index, got, want) with kind 'time'
    (same change, another cycle), 'level', 'missing' or 'extra'. Also the
    largest time difference seen."""
    worst = 0
    first = None
    for c, (g, w) in enumerate(zip(got, want)):
        g = [x for x in g if x[0] <= horizon]
        w = [x for x in w if x[0] <= horizon]
        for i in range(max(len(g), len(w))):
            if i >= len(g):
                d = ("missing", c, i, None, w[i])
            elif i >= len(w):
                d = ("extra", c, i, g[i], None)
            elif g[i][1] != w[i][1]:
                d = ("level", c, i, g[i], w[i])
            elif abs(g[i][0] - w[i][0]) > tol:
                worst = max(worst, abs(g[i][0] - w[i][0]))
                d = ("time", c, i, g[i], w[i])
            else:
                worst = max(worst, abs(g[i][0] - w[i][0]))
                continue
            t = (d[3] or d[4])[0] if d[0] != "time" else min(d[3][0], d[4][0])
            if first is None or t < first[0]:
                first = (t, d)
            break
    return (first[1] if first else None), worst


# ---------------------------------------------------------------- fitting a column to the message bits

def parity(x):
    return bin(x).count("1") & 1


class Fitter:
    """Fits a 0/1 value per recording (a bit set over the recordings) to
    the message bits: constant, one bit or its complement, or an affine
    function over GF(2)."""

    def __init__(self, msgs):
        self.R = len(msgs)
        self.ALL = (1 << self.R) - 1
        nb = 8 * len(msgs[0]) if msgs else 0
        self.nb = nb
        self.col = []
        for j in range(nb):
            y = 0
            for r, m in enumerate(msgs):
                if (m[j >> 3] >> (j & 7)) & 1:
                    y |= 1 << r
            self.col.append(y)
        self.var = [j for j in range(nb) if self.col[j] not in (0, self.ALL)]
        self.single = {}
        for j in self.var:
            self.single.setdefault(self.col[j], j)
        # reduced echelon form of the rows (message bits | 1), each with the set of recordings it sums
        basis = {}                 # pivot -> (vec, comb)
        self.deps = []
        cst = 1 << nb
        for r, m in enumerate(msgs):
            v = cst
            for i, b in enumerate(m):
                v |= b << (8 * i)
            comb = 1 << r
            for p in sorted(basis, reverse=True):
                if (v >> p) & 1:
                    v ^= basis[p][0]
                    comb ^= basis[p][1]
            if v == 0:
                self.deps.append(comb)
                continue
            p = v.bit_length() - 1
            for q in list(basis):
                if (basis[q][0] >> p) & 1:
                    basis[q] = (basis[q][0] ^ v, basis[q][1] ^ comb)
            basis[p] = (v, comb)
        self.basis = basis
        self.cache = {}

    def fit(self, y):
        """('C', v) | ('B', j, inv) | ('A', mask, c) | ('U', y)"""
        d = self.cache.get(y)
        if d is None:
            d = self.cache[y] = self._fit(y)
        return d

    def _fit(self, y):
        if y == 0:
            return ("C", 0)
        if y == self.ALL:
            return ("C", 1)
        j = self.single.get(y)
        if j is not None:
            return ("B", j, 0)
        j = self.single.get(y ^ self.ALL)
        if j is not None:
            return ("B", j, 1)
        if len(self.deps) >= 6:
            for comb in self.deps:
                if parity(y & comb):
                    return ("U", y)
            a = 0
            for p, (v, comb) in self.basis.items():
                if parity(y & comb):
                    a |= 1 << p
            return ("A", a & ((1 << self.nb) - 1), (a >> self.nb) & 1)
        return ("U", y)

    def value(self, d, msg):
        """The value of a fitted description for a message (None: unknown)."""
        if d[0] == "C":
            return d[1]
        if d[0] == "B":
            return ((msg[d[1] >> 3] >> (d[1] & 7)) & 1) ^ d[2]
        if d[0] == "A":
            v = 0
            for i, b in enumerate(msg):
                v |= b << (8 * i)
            return parity(v & d[1]) ^ d[2]
        return None


# ---------------------------------------------------------------- alignment: the step table

class Table:
    """The single-message recordings as steps. kind 'F' (fixed timing: one
    grid of instants, the levels vary) or 'V' (fixed order of changes, the
    durations vary).
      t[k]        nominal cycle of step k (the base recording's)
      lev[k][c]   bit set over the recordings: level of channel c after step k
      dur[k]      per recording the cycles from step k - 1 (from the start for k = 0)
    """

    def __init__(self, kind, runs, t, lev, dur, init):
        self.kind, self.runs, self.t, self.lev, self.dur, self.init = kind, runs, t, lev, dur, init
        self.K = len(t)
        self.nch = len(init)


def cluster(times, gap):
    out = []
    for t in times:
        if out and t - out[-1][-1] <= gap:
            out[-1].append(t)
        else:
            out.append([t])
    return out


def align_fixed(runs, horizon):
    """Kind F, or None when the instants of change do not form one grid."""
    count = {}
    for r in runs:
        for t, _ in r.ev:
            if t <= horizon:
                count[t] = count.get(t, 0) + 1
    if not count:
        return None
    emax = max(sum(1 for t, _ in r.ev if t <= horizon) for r in runs)
    for gap in ((2, 0) if not SLACK[0] else (SLACK[0] + 1,)):
        cl = cluster(sorted(count), gap)
        if max(c[-1] - c[0] for c in cl) <= 4 + 3 * SLACK[0]:
            break
    else:
        return None
    if len(cl) > 3 * emax + 8:
        return None
    grid = [max(c, key=lambda t: (count[t], -t)) for c in cl]
    if SLACK[0]:
        grid = [(c[0] + c[-1]) // 2 for c in cl]
    hi = [c[-1] for c in cl]
    nch = len(runs[0].init)
    lev = [[0] * nch for _ in grid]
    for ri, r in enumerate(runs):
        i, st = 0, r.init
        ev = r.ev
        for k in range(len(grid)):
            while i < len(ev) and ev[i][0] <= hi[k]:
                st = ev[i][1]
                i += 1
            for c in range(nch):
                if st[c]:
                    lev[k][c] |= 1 << ri
    dur = [None] * len(grid)
    return Table("F", runs, grid, lev, dur, runs[0].init)


def align_order(runs, horizon):
    """Kind V, or None when the recordings do not share one order of changes."""
    seqs = [[e for e in r.ev if e[0] <= horizon] for r in runs]
    n = min(len(s) for s in seqs)
    if n == 0:
        return None
    if any(len(s) != n for s in seqs) and all(r.complete for r in runs):
        return None
    base = seqs[0]
    for s in seqs:
        for k in range(n):
            if s[k][1] != base[k][1]:
                return None
    nch = len(runs[0].init)
    ALL = (1 << len(runs)) - 1
    lev = [[ALL if base[k][1][c] else 0 for c in range(nch)] for k in range(n)]
    dur = [[s[k][0] - (s[k - 1][0] if k else 0) for s in seqs] for k in range(n)]
    return Table("V", runs, [base[k][0] for k in range(n)], lev, dur, runs[0].init)


# ---------------------------------------------------------------- steps: what changes, and on what it depends

class Step:
    """One step of the frame: after a wait, some pins are written.
      t       nominal cycle (base recording)
      wd      the wait before it: ('C', d) | ('R', key, pol, d0, d1) | ('U', n)
      writes  [[chan, op, key, pol]]: op 'L0' 'L1' (a level), 'Lb' (the level
              is the stream bit, complemented if pol), 'T1' (toggle), 'Tb'
              (toggle if the stream bit, complemented if pol)
      sidx    index of the stream bit it uses, or None
      kind    after the timing fit: ('D', d) ('DB', d0, d1) ('T', n) ('TB', n0, n1)
      anchor  None | 'direct' | 'pre': the timer grid starts here
    """
    __slots__ = ("t", "wd", "writes", "sidx", "kind", "anchor", "wpol")

    def __init__(self, t, wd, writes):
        self.t, self.wd, self.writes = t, wd, writes
        self.sidx = None
        self.kind = None
        self.anchor = None
        self.wpol = 0


def build_steps(tab, fit):
    """The steps of the table and the derived columns (values that are not
    one message bit): (steps, dcols)."""
    ALL = fit.ALL
    K, nch = tab.K, tab.nch
    dcols, dindex = [], {}

    def canon(y):
        return y ^ ALL if y & 1 else y

    def ref(d, y):
        if d[0] == "B":
            return ("m", d[1]), d[2]
        c = canon(y)
        i = dindex.get(c)
        if i is None:
            i = dindex[c] = len(dcols)
            dcols.append(c)
        return ("d", i), (1 if c != y else 0)

    prev = [ALL if v else 0 for v in tab.init]
    lev_b, tr_b = [0] * nch, [0] * nch
    descs = []
    for k in range(K):
        row = []
        for c in range(nch):
            y, p = tab.lev[k][c], prev[c]
            if y == p:
                row.append(None)
                continue
            ld, td = fit.fit(y), fit.fit(y ^ p)
            row.append((ld, td, y, y ^ p))
            if ld[0] == "B":
                lev_b[c] += 1
            elif ld[0] != "C" and td[0] == "B":
                tr_b[c] += 1
            prev[c] = y
        descs.append(row)
    dom = ["T" if tr_b[c] > lev_b[c] else "L" for c in range(nch)]
    steps = []
    for k in range(K):
        writes = []
        for c in range(nch):
            e = descs[k][c]
            if e is None:
                continue
            ld, td, y, ty = e
            if ld[0] == "C":
                w = [c, "L%d" % ld[1], None, 0]
            elif dom[c] == "L":
                if ld[0] == "B" or canon(y) in dindex:
                    w = [c, "Lb"] + list(ref(ld, y))
                elif td[0] == "C":
                    w = [c, "T1", None, 0]
                elif td[0] == "B":
                    w = [c, "Tb"] + list(ref(td, ty))
                else:
                    w = [c, "Lb"] + list(ref(ld, y))
            else:
                if td[0] == "C":
                    w = [c, "T1", None, 0]
                elif td[0] == "B" or canon(ty) in dindex:
                    w = [c, "Tb"] + list(ref(td, ty))
                elif ld[0] == "B":
                    w = [c, "Lb"] + list(ref(ld, y))
                else:
                    w = [c, "Tb"] + list(ref(td, ty))
            writes.append(w)
        if tab.kind == "V":
            vals = tab.dur[k]
            groups = cluster(sorted(set(vals)), 2 + SLACK[0])
            if len(groups) == 1:
                wd = ("C", vals[0])
            elif len(groups) == 2:
                hi = set(groups[1])
                y = 0
                for r, v in enumerate(vals):
                    if v in hi:
                        y |= 1 << r
                key, pol = ref(fit.fit(y), y)
                lo_v = max(groups[0], key=lambda v: vals.count(v))
                hi_v = max(groups[1], key=lambda v: vals.count(v))
                wd = ("R", key, pol, lo_v, hi_v)
            else:
                wd = ("U", len(groups))
        else:
            wd = ("C", tab.t[k] - (tab.t[k - 1] if k else 0))
        steps.append(Step(tab.t[k], wd, writes))
    return steps, dcols


# ---------------------------------------------------------------- message bits that never change

def step_keys(s):
    ks = [s.wd[1]] if s.wd[0] == "R" else []
    return ks + [w[2] for w in s.writes if w[2] is not None]


def entries_of(steps):
    """[key, first step] per run of steps that use one key; None when a step uses two."""
    E, cur = [], None
    for k, s in enumerate(steps):
        ks = step_keys(s)
        if not ks:
            continue
        if len(set(ks)) > 1:
            return None
        if ks[0] != cur:
            cur = ks[0]
            E.append((cur, k))
    return E


def rekey(tpl, key, t0, tt):
    out = []
    for s in tpl:
        wd = s.wd
        if wd[0] == "R":
            wd = ("R", key) + tuple(wd[2:])
        out.append(Step(t0 + s.t - tt, wd, [[w[0], w[1], key if w[2] is not None else None, w[3]] for w in s.writes]))
    return out


def timeline(steps, state, cval):
    """Per channel the changes [(t, level or 'T')] that the steps make from
    a state of known (0/1) and unknown (None) levels, every key constant."""
    st = list(state)
    out = [[] for _ in st]
    for s in steps:
        for c, op, key, pol in s.writes:
            if op in ("L0", "L1", "Lb"):
                v = int(op[1]) if key is None else cval(key) ^ pol
                if st[c] != v:
                    out[c].append((s.t, v))
                st[c] = v
            else:
                if key is not None and not (cval(key) ^ pol):
                    continue
                st[c] = None if st[c] is None else st[c] ^ 1
                out[c].append((s.t, "T" if st[c] is None else st[c]))
    return out


def absorb(steps, kind, fit, init, nbytes):
    """A message bit that never changes in the recordings leaves only fixed
    levels or times. Where the bits around it show which bit a place
    carries, or a whole such byte fits a place between its neighbours, the
    fixed steps are replaced by copies of a data symbol: the program then
    sends the bit from the message, and the bytes fold into loops."""
    ALL = fit.ALL
    F = kind == "F"

    def cval(key):
        y = fit.col[key[1]]
        return 1 if y == ALL else 0 if y == 0 else None

    failed = set()
    taken = []
    for _ in range(8 * nbytes + 4):
        check_time()
        E = entries_of(steps)
        if not E or len(E) < 2:
            break
        reg = {}
        for i in range(len(E) - 1):
            (k1, a1), (k2, a2) = E[i], E[i + 1]
            if k1[0] == "m" and k2[0] == "m" and k1[1] >> 3 == k2[1] >> 3 and abs(k1[1] - k2[1]) == 1:
                reg[i] = ((steps[a2].t - steps[a1].t) if F else (a2 - a1), k2[1] - k1[1])
        if not reg:
            break
        spans = sorted(v[0] for v in reg.values())
        T = spans[len(spans) // 2]
        reg = dict((i, v) for i, v in reg.items() if abs(v[0] - T) <= (2 if F else 0))
        dirs = [v[1] for v in reg.values()]
        mdir = 1 if dirs.count(1) >= dirs.count(-1) else -1
        # the known levels before every step
        states = []
        st = list(init)
        for s_ in steps:
            states.append(list(st))
            for c, op, key, pol in s_.writes:
                st[c] = int(op[1]) if op in ("L0", "L1") else (st[c] ^ 1 if op == "T1" and st[c] is not None else None)
        states.append(list(st))
        times = [s_.t for s_ in steps]

        def splice(new, t0, span, k1, need_event=False):
            """The steps with `new` in place of the fixed steps of its window, or None."""
            if F:
                lo = 0
                while lo < len(steps) and times[lo] < t0 - 2:
                    lo += 1
                hi = lo
                while hi < len(steps) and times[hi] < t0 + span - 2:
                    hi += 1
            else:
                lo, hi = k1, k1 + len(new)
                if lo < 0 or hi > len(steps):
                    return None
            old = steps[lo:hi]
            if any(step_keys(o) for o in old):
                return None
            if F:
                a, b = timeline(old, states[lo], cval), timeline(new, states[lo], cval)
                if need_event and not any(a):
                    return None
                for x, y in zip(a, b):
                    if len(x) != len(y) or any(u[1] != v[1] or abs(u[0] - v[0]) > 2 for u, v in zip(x, y)):
                        return None
                for n_ in new:
                    for o in old:
                        if abs(o.t - n_.t) <= 2:
                            n_.t = o.t
            else:
                for o, n_ in zip(old, new):
                    if [(w[0], w[1]) for w in o.writes] != [(w[0], w[1]) for w in n_.writes] or o.wd[0] != "C":
                        return None
                    if n_.wd[0] == "R":
                        d = n_.wd[4] if cval(n_.wd[1]) ^ n_.wd[2] else n_.wd[3]
                    else:
                        d = n_.wd[1]
                    if abs(d - o.wd[1]) > 2:
                        return None
                    n_.t = o.t
            return steps[:lo] + new + steps[hi:]

        def symbol(i):
            """The steps, start, span and direction of the regular symbol nearest entry i."""
            x = min(reg, key=lambda x: (abs(x - i), x))
            a1, a2 = E[x][1], E[x + 1][1]
            return steps[a1:a2], steps[a1].t, reg[x][0], reg[x][1]

        done = None
        # single bits beside a data bit of the same byte
        for i, (key, a) in enumerate(E):
            if key[0] != "m":
                continue
            tpl, tt, span, d = symbol(i)
            if i not in reg and (i - 1) not in reg:
                d = mdir
            for sgn in (1, -1):
                j2 = key[1] + sgn * d
                if j2 < 0 or j2 >> 3 != key[1] >> 3 or cval(("m", j2)) is None:
                    continue
                nb = E[i + sgn] if 0 <= i + sgn < len(E) else None
                if nb is not None and nb[0] == ("m", j2):
                    continue
                t0 = steps[a].t + sgn * span if F else 0
                k1 = a + sgn * len(tpl)
                tag = (j2, t0 if F else k1)
                if tag in failed:
                    continue
                got = splice(rekey(tpl, ("m", j2), t0, tt), t0, span, k1)
                if got is None:
                    failed.add(tag)
                    continue
                done = got
                taken.append(j2)
                break
            if done:
                break
        if done is None:
            # whole bytes: a byte none of whose bits is in the stream, placed like a complete one
            have = {}
            for i, (key, a) in enumerate(E):
                if key[0] == "m":
                    have.setdefault(key[1] >> 3, []).append(i)
            full = {}
            for b, idx in have.items():
                for i in idx:
                    if i + 7 < len(E) and all(x in reg and reg[x][1] == reg[i][1] for x in range(i, i + 7)) \
                            and all(E[i + m][0][0] == "m" and E[i + m][0][1] >> 3 == b for m in range(8)) \
                            and E[i][0][1] & 7 in (0, 7):
                        full.setdefault(b, i)
            pair = [x for x in full if x + 1 in full and E[full[x + 1]][1] > E[full[x]][1]]
            for b2 in range(nbytes):
                if b2 in have or not full or any(cval(("m", 8 * b2 + x)) is None for x in range(8)):
                    continue
                b = min(full, key=lambda x: (abs(x - b2), x))
                i = full[b]
                d = reg[i][1]
                tt = steps[E[i][1]].t
                unit = []
                for m in range(8):
                    m2 = min(m, 6)
                    a1 = E[i + m2][1]
                    unit.append((steps[a1:E[i + m2 + 1][1]], steps[a1].t, steps[E[i + m][1]].t - tt))
                span = unit[7][2] + reg[i + 6][0]
                nsteps = sum(len(u[0]) for u in unit)
                lower = [x for x in have if x < b2]
                upper = [x for x in have if x > b2]
                lo_k = (E[have[max(lower)][-1]][1] + 1) if lower else 0
                hi_k = E[have[min(upper)][0]][1] if upper else len(steps)
                cands = []
                # the place a regular continuation of a complete neighbour gives
                for nbyte, sgn in ((b2 - 1, 1), (b2 + 1, -1)):
                    if nbyte in full:
                        if pair:
                            x = min(pair, key=lambda x: abs(x - b2))
                            U = (steps[E[full[x + 1]][1]].t - steps[E[full[x]][1]].t) if F \
                                else (E[full[x + 1]][1] - E[full[x]][1])
                        else:
                            U = span if F else nsteps
                        a0 = E[full[nbyte]][1]
                        cands.append(((steps[a0].t + sgn * U) if F else 0, a0 + sgn * U, False))
                for k in range(lo_k, hi_k):
                    cands.append((steps[k].t, k, True))
                for t0, k1, need in cands:
                    tag = (-1 - b2, t0 if F else k1)
                    if tag in failed:
                        continue
                    new = []
                    for m, (tpl, t_tpl, off) in enumerate(unit):
                        bit = (0 if d > 0 else 7) + d * m
                        new += rekey(tpl, ("m", 8 * b2 + bit), t0 + off, t_tpl)
                    got = splice(new, t0, span, k1, need)
                    if got is None:
                        failed.add(tag)
                        continue
                    done = got
                    taken += [8 * b2 + x for x in range(8)]
                    break
                if done:
                    break
        if done is None:
            break
        steps = done
    if taken:
        if F:
            for k, s_ in enumerate(steps):
                s_.wd = ("C", s_.t - (steps[k - 1].t if k else 0))
        log("message bits that never change in the recordings, but whose place the bits around them show, are "
            "sent from the message and not as fixed levels: %s" % ", ".join(
                "%d.%d" % (j >> 3, j & 7) for j in sorted(set(taken))))
    return steps


class Field:
    """A run of stream bits with one source.
      kind 'msg': bits of message byte `byte`, from bit `bit0`, going up
           (dir 1) or down (dir -1), complemented if inv
      kind 'chk': not yet explained; 'par' 'xor' 'sum' 'crc': a check field
    """

    def __init__(self, kind, s0, n, **kw):
        self.kind, self.s0, self.n = kind, s0, n
        self.byte = self.bit0 = self.dir = self.inv = None
        self.a = None            # first stream bit (par, crc) or first field (xor, sum) of the range
        self.b = None
        self.c = 0               # constant
        self.p = {}              # other parameters
        self.accs = ()           # accumulators fed when it is loaded
        self.__dict__.update(kw)

    def sig(self):
        rel = None if self.a is None else self.s0 - self.a
        return (self.kind, self.n, self.bit0, self.dir, self.inv, rel, self.c, tuple(sorted(self.p.items())),
                self.accs)


def build_stream(steps):
    """Gives every step its stream index and makes the polarities relative
    to the first use: the list of entries [key, pol, first step, last step]."""
    stream = []
    cur = None
    for k, s in enumerate(steps):
        uses = []
        if s.wd[0] == "R":
            uses.append((s.wd[1], s.wd[2]))
        uses += [(w[2], w[3]) for w in s.writes if w[2] is not None]
        keys = set(u[0] for u in uses)
        if len(keys) > 1:
            raise Decline("two different message bits act in one step at cycle %d (data on several pins at once, "
                          "or a symbol that depends on two bits): not a format this learner writes" % s.t)
        if not keys:
            continue
        key = uses[0][0]
        if key != cur:
            stream.append([key, uses[0][1], k, k])
            cur = key
        e = stream[-1]
        e[3] = k
        s.sidx = len(stream) - 1
        if s.wd[0] == "R":
            s.wpol = s.wd[2] ^ e[1]
        for w in s.writes:
            if w[2] is not None:
                w[3] ^= e[1]
    return stream


def build_fields(stream):
    fields = []
    i = 0
    while i < len(stream):
        key, pol = stream[i][0], stream[i][1]
        n = 1
        if key[0] == "m":
            byte, d = key[1] >> 3, 0
            while i + n < len(stream):
                k2, p2 = stream[i + n][0], stream[i + n][1]
                if k2[0] != "m" or p2 != pol or (k2[1] >> 3) != byte:
                    break
                st = (k2[1] & 7) - (stream[i + n - 1][0][1] & 7)
                if st not in (1, -1) or (d and st != d):
                    break
                d = st
                n += 1
            fields.append(Field("msg", i, n, byte=byte, bit0=key[1] & 7, dir=d or 1, inv=pol))
        else:
            while i + n < len(stream) and stream[i + n][0][0] == "d":
                n += 1
            fields.append(Field("chk", i, n))
        i += n
    return fields


# ---------------------------------------------------------------- check fields

def stream_columns(stream, fit, dcols):
    """Per stream bit its value in every recording, as a bit set."""
    out = []
    for key, pol, _, _ in stream:
        y = fit.col[key[1]] if key[0] == "m" else dcols[key[1]]
        out.append(y ^ (fit.ALL if pol else 0))
    return out


def fit_checks(M):
    """Explains every 'chk' field (stream bits that are no single message
    bit) as parity, XOR, sum or CRC of what was sent before it; replaces it
    in M.fields. Declines when one cannot be explained."""
    fit, stream = M.fit, M.stream
    V = M.V = stream_columns(stream, fit, M.dcols)
    out = []
    for f in M.fields:
        if f.kind != "chk":
            out.append(f)
            continue
        s0, end = f.s0, f.s0 + f.n
        while s0 < end:
            g = None
            for n in range(end - s0, 1, -1):
                for fn in (fit_xor, fit_crc, fit_sum):
                    check_time()
                    g = fn(M, s0, n, V, out)
                    if g:
                        break
                if g:
                    break
            if not g:
                g = fit_parity(M, s0, V)
            if not g:
                d = fit.fit(V[s0])
                how = ("a linear function of %d message bits" % bin(d[1]).count("1")) if d[0] == "A" \
                    else "not a linear function of the message bits"
                raise Decline("stream bit %d of %d (step at cycle %d; in a run of %d such bits) is %s and fits no "
                              "check this learner knows: parity, XOR of fields, sum of bytes, or a CRC of 3 to 16 "
                              "bits over the bits sent before it"
                              % (s0, len(stream), M.steps[stream[s0][2]].t, f.n, how))
            for i in range(g.n):
                M.svalue[g.s0 + i] = (lambda msg, vals, g=g, i=i: g.value(msg, vals)[i])
            out.append(g)
            s0 += g.n
    M.fields = out


def fit_parity(M, s, V):
    ALL = M.fit.ALL
    acc = 0
    for a in range(s - 1, -1, -1):
        acc ^= V[a]
        if acc == V[s] or acc == V[s] ^ ALL:
            f = Field("par", s, 1, a=a, b=s, c=1 if acc != V[s] else 0)
            f.value = lambda msg, vals, f=f: [f.c ^ (sum(vals[f.a:f.b]) & 1)]
            return f
    return None


def fit_xor(M, s0, n, V, fields):
    """The field is the XOR, bit for bit as sent, of a run of fields of the
    same width before it."""
    ALL = M.fit.ALL
    prev = [g for g in fields if g.s0 + g.n <= s0]
    for b in range(len(prev), 0, -1):
        acc = [0] * n
        for a in range(b - 1, -1, -1):
            g = prev[a]
            if g.n != n:
                break
            for t in range(n):
                acc[t] ^= V[g.s0 + t]
            if b - a >= 2 and all(acc[t] in (V[s0 + t], V[s0 + t] ^ ALL) for t in range(n)):
                c = sum((1 << t) for t in range(n) if acc[t] != V[s0 + t])
                f = Field("xor", s0, n, a=a, b=b, c=c)
                f.srcs = [x.s0 for x in prev[a:b]]
                f.p = {"first": f.srcs[0], "count": b - a}
                f.value = lambda msg, vals, f=f: [((f.c >> t) & 1) ^ (sum(vals[x + t] for x in f.srcs) & 1)
                                                  for t in range(f.n)]
                return f
    return None


def crc_run(cols, a, e, gaps, P, n):
    """The register (list of n values, bit t first) after stream bits a..e-1
    went through a right-shifting CRC register with taps P, each followed
    by gaps[i] clocks with a 0 bit. The values are 0/1 or bit sets."""
    R = [0] * n
    taps = [t for t in range(n) if (P >> t) & 1]
    for i in range(a, e):
        for x in [cols[i]] + [0] * gaps.get(i, 0):
            fb = R[0] ^ x
            R = R[1:] + [0]
            if fb:
                for t in taps:
                    R[t] ^= fb
    return R


def fit_crc(M, s0, n, V, fields):
    """A CRC of n bits over stream bits before the field. The taps are read
    from how neighbouring message bits act on the field; bits of the frame
    that never change (and so are not in the stream) show as extra clocks
    between stream bits. Everything is then checked on every recording."""
    if n < 3 or n > 16:
        return None
    fit, stream = M.fit, M.stream
    ALL = fit.ALL
    descs = [fit.fit(V[s0 + t]) for t in range(n)]
    if any(d[0] not in ("A", "B", "C") for d in descs):
        return None
    top = 1 << (n - 1)

    def clock(R, P):
        return (R >> 1) ^ (P if R & 1 else 0)

    def dist(x, y, P, lo):
        """The smallest g >= lo with clock^g(x) == y."""
        for g in range(81):
            if g >= lo and x == y:
                return g
            x = clock(x, P)
        return None

    for order in ("up", "down"):
        ds = descs if order == "up" else descs[::-1]
        acts = []
        for i in range(s0):
            if stream[i][0][0] != "m":
                continue
            j = stream[i][0][1]
            pt = 0
            for t, d in enumerate(ds):
                if (d[0] == "A" and (d[1] >> j) & 1) or (d[0] == "B" and d[1] == j):
                    pt |= 1 << t
            if pt:
                acts.append((i, pt))
        if len(acts) < 4:
            continue
        cand = {}
        for (i, pi), (j, pj) in zip(acts, acts[1:]):
            if j == i + 1 and pj & 1:
                P = pi ^ (pj >> 1)
                cand[P] = cand.get(P, 0) + 1
        cand[acts[-1][1]] = cand.get(acts[-1][1], 0) + 1
        field_cols = [V[s0 + t] for t in range(n)]
        if order == "down":
            field_cols = field_cols[::-1]
        for P in sorted((P for P in cand if P & top), key=lambda P: -cand[P])[:4]:
            check_time()
            li, lp = acts[-1]
            g0 = dist(P, lp, P, 0)
            if g0 is None:
                continue
            gaps = {}
            pi_, pp = li, lp
            for i, pt in reversed(acts[:-1]):
                between = pi_ - i - 1
                g = dist(pp, pt, P, 1)
                if g is None or g - 1 - between < 0:
                    break
                if g - 1 - between:
                    gaps[i] = g - 1 - between
                pi_, pp = i, pt
            starts = [pi_]
            if pi_ != acts[0][0]:
                starts += sorted(set([0] + [g.s0 for g in fields if g.s0 < pi_]), reverse=True)
            tails = [(li + 1, g0)]
            if s0 - li - 1 and g0 - (s0 - li - 1) >= 0:
                tails.insert(0, (s0, g0 - (s0 - li - 1)))
            for e, z in tails:
                gp = dict(gaps)
                if z:
                    gp[e - 1] = gp.get(e - 1, 0) + z
                for a in starts[:12]:
                    R = crc_run(V, a, e, gp, P, n)
                    if all(R[t] in (field_cols[t], field_cols[t] ^ ALL) for t in range(n)):
                        cw = [int(R[t] != field_cols[t]) for t in range(n)]
                        if order == "down":
                            cw = cw[::-1]
                        f = Field("crc", s0, n, a=a, b=e, c=sum(cw[t] << t for t in range(n)))
                        f.p = {"order": order, "taps": P}
                        f.gaps = dict((i, g) for i, g in gp.items() if a <= i < e)

                        def value(msg, vals, f=f):
                            R = crc_run(vals, f.a, f.b, f.gaps, f.p["taps"], f.n)
                            if f.p["order"] == "down":
                                R = R[::-1]
                            return [R[t] ^ ((f.c >> t) & 1) for t in range(f.n)]
                        f.value = value
                        return f
    return None


def fit_sum(M, s0, n, V, fields):
    """An 8-bit field that is the sum of a run of message bytes: plain or
    negated, with or without the carries added back, plus a constant."""
    if n != 8:
        return None
    msgs = [r.msgs[0] for r in M.singles]
    nb = len(msgs[0])
    loaded = set(g.byte for g in fields if g.kind == "msg")
    const = set(b for b in range(nb) if len(set(m[b] for m in msgs)) == 1)
    for order in ("up", "down"):
        vals = []
        for r in range(len(msgs)):
            v = 0
            for t in range(8):
                if (V[s0 + t] >> r) & 1:
                    v |= 1 << (t if order == "up" else 7 - t)
            vals.append(v)
        for a in range(nb):
            if a not in loaded:
                continue
            for b in range(nb, a + 1, -1):
                if (b - 1) not in loaded or any(x not in loaded and x not in const for x in range(a, b)):
                    continue
                use = [x for x in range(a, b) if x in loaded]
                raw = [sum(m[x] for x in use) for m in msgs]
                for fold in (0, 1):
                    sums = raw
                    if fold:
                        sums = [(x & 0xFF) + (x >> 8) for x in sums]
                        sums = [(x & 0xFF) + (x >> 8) for x in sums]
                    for neg in (0, 1):
                        k = (vals[0] - (-sums[0] if neg else sums[0])) & 0xFF
                        if all(((-x if neg else x) + k) & 0xFF == v for x, v in zip(sums, vals)):
                            f = Field("sum", s0, 8, a=a, b=b, c=k)
                            f.p = {"order": order, "fold": fold, "neg": neg}
                            f.use = use

                            def value(msg, vals_, f=f):
                                x = sum(msg[i] for i in f.use)
                                if f.p["fold"]:
                                    x = (x & 0xFF) + (x >> 8)
                                    x = (x & 0xFF) + (x >> 8)
                                x = ((-x if f.p["neg"] else x) + f.c) & 0xFF
                                return [(x >> (t if f.p["order"] == "up" else 7 - t)) & 1 for t in range(8)]
                            f.value = value
                            return f
    return None


# ---------------------------------------------------------------- timing: the grid of the timer

FOLLOW_MAX = 1024       # an off-grid step this close (cycles) to the one before is timed by counting slots


def classify(steps, p, h):
    """Gives every step its kind for a timer period p (None: no timer
    grid): how the program waits before it. Returns the number of steps
    on the grid. A stretch of the grid starts at a step with an anchor."""
    K = len(steps)
    stretches = []
    tol = max(SLACK[0], (p or 0) // 100) if SLACK[0] else 1
    st = None            # [first step, cum, N, [tick steps], [(n, dev)], followers, followers since the last tick]

    def close():
        nonlocal st
        if st and st[3]:
            stretches.append(st)
        st = None

    for k, s in enumerate(steps):
        s.anchor = None
        wd = s.wd
        if wd[0] == "U":
            raise Decline("the time before the step at cycle %d takes %d different values over the recordings: "
                          "a duration that depends on more than one bit" % (s.t, wd[1]))
        if k == h:
            close()
        if wd[0] == "C":
            d = wd[1]
            if st is not None:
                c2 = st[1] + d
                n = (2 * c2 + p) // (2 * p)
                if n > st[2] and abs(c2 - n * p) <= tol and n - st[2] <= 2000:
                    s.kind = ("T", n - st[2])
                    st[4].append((n, c2 - n * p))
                    st[1], st[2] = c2, n
                    st[3].append(k)
                    st[5] += st[6]
                    st[6] = 0
                    continue
                if d <= FOLLOW_MAX:
                    s.kind = ("D", d)
                    st[1] = c2
                    st[6] += 1
                    continue
            close()
            s.kind = ("D", d)
        else:
            d0, d1 = (wd[3], wd[4]) if not s.wpol else (wd[4], wd[3])
            bd = s.t - steps[k - 1].t if k else s.t
            base1 = abs(bd - d1) < abs(bd - d0)
            if st is not None:
                cb, co = st[1] + (d1 if base1 else d0), st[1] + (d0 if base1 else d1)
                nb, no = (2 * cb + p) // (2 * p), (2 * co + p) // (2 * p)
                if nb > st[2] and no > st[2] and nb != no and abs(cb - nb * p) <= tol and abs(co - no * p) <= tol \
                        and max(nb, no) - st[2] <= 255:
                    n1, n0 = (nb, no) if base1 else (no, nb)
                    s.kind = ("TB", n0 - st[2], n1 - st[2])
                    st[1], st[2] = cb, nb
                    st[3].append(k)
                    st[5] += st[6]
                    st[6] = 0
                    continue
            close()
            s.kind = ("DB", d0, d1)
        if p:
            st = [k, 0, 0, [], [], 0, 0]
    close()
    score = 0
    for first, _, _, ticks, devs, fol, _ in stretches:
        score += len(ticks) - 0.5 * fol
        if p % 2 == 0:
            steps[first].anchor = "direct"
        else:
            direct = sum(1 for n, e in devs if e == -(n & 1))
            pre = sum(1 for n, e in devs if e == (n & 1))
            steps[first].anchor = "pre" if pre > direct else "direct"
    return score


def fit_timing(steps, h):
    """Chooses the timer period: the one that puts most steps on its grid."""
    count = {}

    def add(d, w=1):
        if d >= 8:
            count[d] = count.get(d, 0) + w

    prev = None
    for s in steps[1:]:
        if s.wd[0] == "C":
            add(s.wd[1])
            if prev is not None:
                add(prev + s.wd[1])
            prev = s.wd[1]
        elif s.wd[0] == "R":
            add(s.wd[3])
            add(s.wd[4])
            prev = None
    common = sorted(count, key=lambda d: -count[d])[:16]
    cands = set()
    for d in common:
        cands |= {d - 1, d, d + 1}
        if d % 2 == 0 and d >= 16:
            cands.add(d // 2)
    best = (2, None)
    for p in sorted(cands):
        if p < 8 or p > 65535:
            continue
        sc = classify(steps, p, h)
        if sc > best[0] or (sc == best[0] and best[1] is not None and sc > 0 and p > best[1]):
            best = (sc, p)
    classify(steps, best[1], h)
    return best[1]


# ---------------------------------------------------------------- loops

class Item:
    """'S': one step k0. 'L': n instances of q steps from k0 (a bit loop).
    'O': n instances of the items `body` (a byte loop), c bytes each."""

    def __init__(self, kind, k0, q=1, n=1, body=None, c=0, last=None):
        self.kind, self.k0, self.q, self.n, self.body, self.c, self.last = kind, k0, q, n, body, c, last

    def first(self):
        return self.k0

    def span(self):
        return self.q * self.n


def step_sig(M, k, lenient=False):
    s = M.steps[k]
    kind = s.kind
    if lenient:
        kind = (kind[0],)
    return (kind, s.anchor, tuple((w[0], w[1], w[3], w[2] is not None and w[2][0]) for w in s.writes),
            s.wpol, s.sidx is not None, M.accsig.get(s.sidx), tuple(M.resets.get(k, ())))


def find_loops(M, lo, hi):
    """Folds repeats of steps into bit loops: the items of steps lo..hi-1."""
    steps = M.steps
    sig = [step_sig(M, k) for k in range(hi)]
    len_sig = [step_sig(M, k, True) for k in range(hi)]

    def same(i, q, m):
        """Is instance m (at i + m q) the same as instance 1?"""
        a, b = i + q, i + m * q
        s0 = None
        for j in range(q):
            x, y = steps[a + j], steps[b + j]
            if m == 0 and j == 0:
                if len_sig[a] != len_sig[b]:
                    return False
                kx, ky = x.kind, y.kind
                if kx[0] in ("T", "TB") and kx != ky and not (kx[0] == "T" and ky[1] > kx[1]):
                    return False
                if kx[0] == "DB" and kx != ky:
                    return False
            elif sig[a + j] != sig[b + j]:
                return False
            if (x.sidx is None) != (y.sidx is None):
                return False
            if x.sidx is not None:
                if y.sidx - x.sidx != m - 1:
                    return False
                if s0 is None:
                    s0 = x.sidx
                elif s0 != x.sidx:
                    return False
        return True

    items = []
    i = lo
    while i < hi:
        best = None
        for q in range(1, min(40, (hi - i) // 2) + 1):
            if not same(i, q, 0):
                continue
            n = 2
            while i + (n + 1) * q <= hi and same(i, q, n):
                n += 1
            rot = steps[i + q].kind[0] in ("D", "DB")
            if n < (3 if rot else 2):
                continue
            gain = q * (n - 1) - (q + 4 if rot else 2)
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, q, n)
        if best:
            _, q, n = best
            items += split_loop(M, i, q, n)
            i += q * n
        else:
            items.append(Item("S", i))
            i += 1
    return items


def split_loop(M, i, q, n):
    """A loop may not run across the start of a field or of a check range."""
    steps = M.steps
    sx = [s.sidx for s in steps[i:i + q] if s.sidx is not None]
    if not sx:
        return [Item("L", i, q, n)]
    s0 = sx[0]
    cuts = sorted(set(b - s0 for b in M.bounds if s0 < b < s0 + n))
    out = []
    a = 0
    for b in cuts + [n]:
        m = b - a
        if m >= 3 or (m == 2 and q >= 4 and steps[i + a * q + q].kind[0] not in ("D", "DB")):
            out.append(Item("L", i + a * q, q, m))
        else:
            out += [Item("S", k) for k in range(i + a * q, i + b * q)]
        a = b
    return out


def item_sig(M, it, lenient=False):
    fs = tuple(M.field_at[k].sig() for k in range(it.k0, it.k0 + it.q) if k in M.field_at)
    if it.kind == "S":
        return ("S", step_sig(M, it.k0, lenient), fs)
    return ("L", it.n, it.q, step_sig(M, it.k0, lenient), fs,
            tuple(step_sig(M, k) for k in range(it.k0 + 1, it.k0 + 2 * it.q)))


def find_byte_loops(M, items):
    """Folds repeats of items into byte loops."""
    sig = [item_sig(M, it) for it in items]
    lsig = [item_sig(M, it, True) for it in items]

    def bytes_of(a, q):
        out = []
        for it in items[a:a + q]:
            for k in range(it.k0, it.k0 + it.span()):
                f = M.field_at.get(k)
                if f is not None and f.kind == "msg":
                    out.append(f.byte)
        return out

    def same(i, q, m):
        a, b = i + q, i + m * q
        for j in range(q):
            if m == 0 and j == 0:
                if lsig[a] != lsig[b]:
                    return False
                kx, ky = M.steps[items[a].k0].kind, M.steps[items[b].k0].kind
                if kx[0] != "D" and kx != ky:
                    return False
            elif sig[a + j] != sig[b + j]:
                return False
        return True

    out = []
    i = 0
    while i < len(items):
        best = None
        for q in range(1, (len(items) - i) // 2 + 1):
            if not same(i, q, 0):
                continue
            n = 2
            while i + (n + 1) * q <= len(items) and same(i, q, n):
                n += 1
            b0 = bytes_of(i, q)
            c = None
            ok = bool(b0)
            for m in range(1, n):
                bm = bytes_of(i + m * q, q)
                if len(bm) != len(b0) or len(set(y - x for x, y in zip(b0, bm))) != 1:
                    ok = False
                    break
                d = (bm[0] - b0[0])
                if d % m or d <= 0 or (c is not None and d // m != c):
                    ok = False
                    break
                c = d // m
            if not ok or c != len(set(b0)) or sorted(set(b0)) != list(range(min(b0), min(b0) + c)):
                continue
            first = M.steps[items[i + q].k0]
            rot = first.kind[0] == "D"
            if items[i].kind != "S" and rot:
                continue
            words = sum(3 * it.q + 3 for it in items[i:i + q])
            gain = words * (n - 1) - (words + 6 if rot else 3)
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, q, n, c)
        if best:
            _, q, n, c = best
            out.append(Item("O", items[i].k0, q=q, n=n, body=[items[i + m * q:i + (m + 1) * q] for m in range(n)], c=c))
            i += q * n
        else:
            out.append(items[i])
            i += 1
    return out


# ---------------------------------------------------------------- the generator

class Tight(Exception):
    """The program cannot be on time at some point; `hint` says what to try."""

    def __init__(self, msg, hint=None):
        Exception.__init__(self, msg)
        self.hint = hint


POOL = ("r5", "r6", "r7", "r3")


class Gen:
    """Writes the program of a model. The clock `clk` is the cycle, counted
    from the first write of the step before, at which a pin write emitted as
    the next instruction would show."""

    def __init__(self, M, opts):
        self.M, self.o = M, opts
        self.S = M.steps
        self.p = M.p
        self.out = []
        self.labs = []
        self.nlab = 0
        self.clk = 2
        self.skip = False
        self.entry = None
        self.flip = 0
        self.next_pop = 0
        self.shift = 0
        self.stash = {}
        self.free = [r for r in POOL if r not in M.regs.values()]
        self.done_setup = set()
        self.used = {}

    # -- lines
    def ins(self, text, n=1, comment=""):
        self.out.append([self.labs, text, comment])
        self.labs = []
        self.clk += 2 * n

    def label(self, prefix):
        self.nlab += 1
        name = "%s%d" % (prefix, self.nlab)
        return name

    def here(self, name):
        self.labs = self.labs + [name]

    def pin(self, c):
        return str(self.M.pads[c])

    # -- waiting
    def pad(self, slots, keep_timer=False):
        if slots <= 0:
            return
        if slots == 1:
            self.ins("nop")
        elif slots <= 256:
            self.ins("delay %d" % (slots - 1), slots)
        elif keep_timer or slots < 6:
            if slots > 2048:
                raise Tight("a wait of %d cycles inside a stretch of the timer grid" % (2 * slots))
            while slots > 256:
                self.ins("delay 255", 256)
                slots -= 256
            self.pad(slots)
        else:
            x = 2 * slots - 8
            k = 1 + (x - 1) // 65534
            rs = (x // k) & ~1
            rem = x - k * rs
            self.ins("ldw r4, %d" % rs, 2)
            self.ins("sett r4")
            self.ins("waitd %d" % k, (k * rs + 2) // 2)
            self.pad(rem // 2)

    def wait_until(self, T, after=0, keep_timer=False, hint=None):
        need = T - self.clk - 2 * after
        if need < 0:
            raise Tight("%d cycles late" % -need, hint)
        c = self.clk
        self.pad(need // 2, keep_timer)
        self.clk = c + 2 * (need // 2)

    def plain_wait(self, T, after=0, keep_timer=False, hint=None):
        """The wait before a step; at the top of the frame it is left out
        and noted: the caller places it before the frame's loop."""
        if self.skip:
            self.skip = False
            self.entry = self.clk + 2 * after
            self.clk = T - 2 * after
            return
        self.wait_until(T, after, keep_timer, hint)

    def anchor(self, k):
        s = self.S[k]
        a = self.o["anchor"].get(k, s.anchor)
        if a == "direct":
            return 4, ["sett r1", "nop"]
        if a == "pre":
            return self.p + (4 if self.p % 2 == 0 else 3), ["sett r1", "waitd 1"]
        if a == "late":
            return 2, ["sett r1"]
        return 0, []

    def wait_of(self, k, after=0):
        """The wait before step k up to its anchor code, for 'D' and 'DB'."""
        s = self.S[k]
        adj, tail = self.anchor(k)
        keep = self.M.in_stretch[k]
        hint = ("anchor", k) if s.anchor else None
        if s.kind[0] == "D":
            self.plain_wait(s.kind[1] - adj, after, keep, hint)
        else:
            d0, d1 = s.kind[1] - adj, s.kind[2] - adj
            lx, lj = self.label("x"), self.label("j")
            self.ins("bcs " + lx)
            c = self.clk
            self.wait_until(d0, after + 1, keep, hint)
            self.ins("bra " + lj)
            self.here(lx)
            self.clk = c
            self.wait_until(d1, after, keep, hint)
            self.here(lj)
            self.clk = max(d0, d1) - 2 * after
        return tail

    def tail(self, tail, k):
        for t in tail:
            self.ins(t)
        if tail:
            self.clk = 0

    # -- data
    def fetch(self, b):
        """Instructions that bring message byte b into r0."""
        M = self.M
        ops = []
        b += self.shift
        if b < self.next_pop:
            if b not in self.stash:
                raise Decline("message byte %d is needed again after it was dropped" % b)
            ops.append("mov r0, %s" % self.stash[b])
        else:
            while self.next_pop < b:
                j = self.next_pop
                if M.uses.get(j):
                    ops.append("pop %s" % self.reg_for(j))
                else:
                    ops.append("pop r4")
                self.next_pop += 1
            ops.append("pop r0")
            self.next_pop += 1
            if M.uses.get(b - self.shift, 0) > 1:
                ops.append("mov %s, r0" % self.reg_for(b))
        left = M.uses.get(b - self.shift, 0)
        self.used[b] = self.used.get(b, 0) + 1
        if self.used[b] >= left and b in self.stash:
            self.free.append(self.stash.pop(b))
        return ops

    def reg_for(self, b):
        if not self.free:
            raise Decline("the format needs more registers than a thread has (message bytes kept for later use)")
        r = self.free.pop(0)
        self.stash[b] = r
        return r

    def setup_ops(self, k):
        """Check-range resets and the load of the field that starts at step k."""
        M = self.M
        if k in self.done_setup:
            return []
        self.done_setup.add(k)
        ops = list(M.resets.get(k, []))
        f = M.field_at.get(k)
        if f is None:
            return ops
        if f.kind == "msg":
            ops += self.fetch(f.byte)
            ops += M.acc_load.get(id(f), {}).get("raw", [])
            if f.dir < 0:
                ops.append("rev8 r0")
                sh = 7 - f.bit0
            else:
                sh = f.bit0
            ops += ["shr r0"] * sh
            if f.inv:
                ops.append("xori r0, 0xFF")
            ops += M.acc_load.get(id(f), {}).get("wire", [])
        else:
            ops += M.chk_load[id(f)]
        self.flip = 0
        return ops

    def next_ops(self, sidx):
        ops = []
        if self.flip:
            ops.append("xori r0, 1")
            self.flip = 0
        ops += self.M.acc_bit.get(sidx, [])
        ops.append("shr r0")
        return ops

    def pre_ops(self, k, load=True):
        M, s = self.M, self.S[k]
        ops = self.setup_ops(k) if load else []
        if M.cconv and M.sym_first.get(k) is not None:
            ops += self.next_ops(s.sidx)
        direct = None
        for c, op, key, pol in s.writes:
            rl = M.regs.get(("lvl", c))
            if rl:
                if op in ("L0", "L1"):
                    ops.append("ldi %s, %s" % (rl, op[1]))
                elif op == "T1":
                    ops.append("xori %s, 1" % rl)
                elif op == "Lb":
                    ops.append("mov %s, r0" % rl)
                    if self.flip ^ pol:
                        ops.append("xori %s, 1" % rl)
                elif op == "Tb":
                    ops.append("xor %s, r0" % rl)
                    if self.flip ^ pol:
                        ops.append("xori %s, 1" % rl)
            elif op == "Lb" and not M.cconv:
                if direct is None:
                    if self.flip != pol:
                        ops.append("xori r0, 1")
                        self.flip = pol
                    direct = pol
                elif pol != direct:
                    rn = M.regs["neg"]
                    ops += ["mov %s, r0" % rn, "xori %s, 1" % rn]
        return ops

    def writes(self, k):
        M, s = self.M, self.S[k]
        direct = None
        first = True
        for c, op, key, pol in s.writes:
            rl = M.regs.get(("lvl", c))
            pin = self.pin(c)
            if op in ("L0", "L1") and M.oen.get(c) == k:
                t = "oen " + pin
            elif op == "L0":
                t = "clr " + pin
            elif op == "L1":
                t = "set " + pin
            elif rl:
                t = "outr %s, %s" % (pin, rl)
            elif M.cconv:
                if pol:
                    raise Decline("a level that is the complement of the bit, in a format whose durations depend on bits")
                t = "wrc " + pin
            else:
                if direct is None or pol == direct:
                    direct = pol
                    t = "outr %s, r0" % pin
                else:
                    t = "outr %s, %s" % (pin, M.regs["neg"])
            if first:
                self.clk = 0
                first = False
            self.ins(t)
        if first:
            self.clk = 0

    def post_ops(self, k):
        M, s = self.M, self.S[k]
        if not M.cconv and M.sym_last.get(k) is not None:
            return self.next_ops(s.sidx)
        return []

    def emit(self, ops):
        for t in ops:
            self.ins(t, 2 if t.startswith("ldw") else 1)

    # -- steps and loops
    def step(self, k, load=True, wait=True):
        s = self.S[k]
        self.emit(self.pre_ops(k, load))
        kind = s.kind
        if kind[0] in ("D", "DB"):
            if wait:
                tail = self.wait_of(k)
            else:
                tail = self.anchor(k)[1]
            self.tail(tail, k)
            self.writes(k)
        elif kind[0] == "T":
            self.tick(k, kind[1])
            self.writes(k)
        else:
            lx, lj = self.label("x"), self.label("j")
            self.ins("bcs " + lx)
            self.tick(k, kind[1], kind[2])
            self.writes(k)
            self.ins("bra " + lj)
            self.here(lx)
            self.ins("waitd %d" % kind[2])
            self.writes(k)
            self.ins("nop")
            self.here(lj)
        self.emit(self.post_ops(k))

    def nominal(self, k):
        return self.S[k].t - (self.S[k - 1].t if k else 0)

    def tick(self, k, n, n2=None):
        d = self.nominal(k)
        lim = d - 2 - (2 if self.p % 2 else 0)
        if n2 is not None:
            lim -= abs(n - n2) * self.p + 2
        if self.clk > lim:
            raise Tight("the work before the step at cycle %d does not fit in the time before it "
                        "(%d cycles too long)" % (self.S[k].t, self.clk - lim), ("late", k))
        while n > 255:
            self.ins("waitd 255")
            n -= 255
        self.ins("waitd %d" % n)
        self.clk = d

    def close_loop(self, lab, reg, start):
        words = sum(2 if l[1].startswith("ldw") else 1 for l in self.out[start:])
        if words <= 15:
            self.ins("djnz %s, %s" % (reg, lab))
        else:
            self.ins("addi %s, -1" % reg)
            self.ins("bne " + lab)
        return 1 if words <= 15 else 2

    def loop(self, it):
        S = self.S
        k0, q, n = it.k0, it.q, it.n
        rep = k0 + q
        for j in range(q):
            self.emit(self.setup_ops(k0 + j))
        f0, f1 = S[k0], S[rep]
        if f1.kind[0] in ("T", "TB"):
            self.ins("ldi r2, %d" % n)
            if f0.kind != f1.kind:
                extra = f0.kind[1] - f1.kind[1]
                d = self.nominal(k0) - self.nominal(rep)
                if self.clk > d - 4:
                    raise Tight("late before a loop", ("late", k0))
                while extra > 255:
                    self.ins("waitd 255")
                    extra -= 255
                self.ins("waitd %d" % extra)
                self.clk = 2
            lab = self.label("b")
            self.here(lab)
            start, c0 = len(self.out), self.clk
            self.first_wait = None
            for j in range(q):
                self.step(rep + j, load=False)
            self.close_loop(lab, "r2", start)
            pre = len(self.pre_ops_len(rep))
            lim = self.nominal(rep) - 2 - (2 if self.p % 2 else 0)
            if f1.kind[0] == "TB":
                lim -= abs(f1.kind[1] - f1.kind[2]) * self.p + 2
            if self.clk + 2 * pre > lim:
                raise Tight("the bit loop at cycle %d takes %d cycles longer than a bit"
                            % (S[rep].t, self.clk + 2 * pre - lim), ("late", rep))
        else:
            if n - 1 >= 2:
                self.ins("ldi r2, %d" % (n - 1))
            self.emit(self.pre_ops(k0, load=False))
            tail = self.wait_of(k0)
            if n - 1 >= 2:
                lab = self.label("b")
                self.here(lab)
                start = len(self.out)
                self.body(rep, q, tail)
                self.emit(self.pre_ops(rep, load=False))
                words = sum(2 if l[1].startswith("ldw") else 1 for l in self.out[start:])
                long = words + (14 if f1.kind[0] == "DB" else 6) > 15
                tail = self.wait_of(rep, after=2 if long else 1)
                if long:
                    self.ins("addi r2, -1")
                    self.ins("bne " + lab)
                else:
                    self.ins("djnz r2, " + lab)
            else:
                for m in range(n - 1):
                    self.body(k0 + m * q, q, tail)
                    self.emit(self.pre_ops(k0 + (m + 1) * q, load=False))
                    tail = self.wait_of(k0 + (m + 1) * q)
            self.body(k0 + (n - 1) * q, q, tail)

    def pre_ops_len(self, k):
        """The instructions before the wait of step k when it comes round in a loop (no state change)."""
        keep = (self.flip, self.next_pop, dict(self.stash), list(self.free), set(self.done_setup), dict(self.used))
        ops = self.pre_ops(k, load=False)
        self.flip, self.next_pop, self.stash, self.free, self.done_setup, self.used = keep
        return ops

    def body(self, k, q, tail):
        """An instance whose first step's wait has been done already."""
        self.tail(tail, k)
        self.writes(k)
        self.emit(self.post_ops(k))
        for j in range(1, q):
            self.step(k + j, load=False)

    def items(self, items):
        for it in items:
            if it.kind == "S":
                self.step(it.k0)
            elif it.kind == "L":
                self.loop(it)
            else:
                self.byte_loop(it)

    def byte_loop(self, it):
        S = self.S
        n, c = it.n, it.c
        b0, b1 = it.body[0], it.body[1]
        k0, rep = b0[0].k0, b1[0].k0
        f1 = S[rep]
        if f1.kind[0] in ("T", "TB"):
            if S[k0].kind != f1.kind:
                raise Tight("byte loop entry", ("noloop", k0))
            fb = min(self.M.field_at[k].byte for i2 in b0 for k in range(i2.k0, i2.k0 + i2.span())
                     if k in self.M.field_at and self.M.field_at[k].kind == "msg")
            while self.next_pop < fb:
                j = self.next_pop
                self.ins("pop %s" % (self.reg_for(j) if self.M.uses.get(j) else "r4"))
                self.next_pop += 1
            self.ins("ldi r3, %d" % n)
            lab = self.label("o")
            self.here(lab)
            start = len(self.out)
            self.shift = -c
            np0 = self.next_pop
            self.items(b1)
            self.shift = 0
            self.next_pop = np0 + n * c
            self.close_loop(lab, "r3", start)
            pre = len(self.pre_ops_len(rep))
            lim = self.nominal(rep) - 2 - (2 if self.p % 2 else 0)
            if self.clk + 2 * pre > lim:
                raise Tight("the byte loop at cycle %d does not come round in time" % S[rep].t, ("late", rep))
        else:
            self.ins("ldi r3, %d" % (n - 1))
            self.emit(self.pre_ops(k0))
            tail = self.wait_of(k0)
            lab = self.label("o")
            self.here(lab)
            start = len(self.out)
            np0 = self.next_pop
            self.inst(b0, tail)
            self.done_setup.discard(rep)
            self.emit(self.pre_ops(rep))
            tail = self.wait_of(rep, after=2)
            self.ins("addi r3, -1")
            self.ins("bne " + lab)
            self.next_pop = np0 + (n - 1) * c
            last = it.body[n - 1]
            self.done_setup.discard(last[0].k0)
            # the last instance's first byte was fetched by the loop's last round
            self.next_pop += self.entry_pops(last[0].k0)
            self.inst(last, tail)

    def entry_pops(self, k):
        f = self.M.field_at.get(k)
        self.done_setup.add(k)
        return 1 if f is not None and f.kind == "msg" else 0

    def inst(self, items, tail):
        """A byte-loop instance whose first step's wait has been done."""
        first = items[0]
        self.body(first.k0, 1, tail)
        self.items(items[1:])

    # -- the whole program
    def program(self):
        M = self.M
        h = M.h
        pro = list(M.prologue)
        defer = self.o["defer"]
        early = pro[:len(pro) - defer] if defer else pro
        late = pro[len(pro) - defer:] if defer else []
        for need, t in late:
            if need < h:
                raise Decline("no room before the first change at cycle %d to set up the pins" % self.S[0].t)
        self.emit([t for _, t in early])
        for k in range(h):
            try:
                self.step(k)
            except Tight as e:
                if e.hint is None:
                    e.hint = ("defer",)
                raise
        self.emit([t for _, t in late])
        head, clk_head = self.out, self.clk
        # the frame, from `main`
        self.out, self.clk = [], 0
        self.here("main")
        self.ins("bfe main")
        self.skip = True
        self.items(M.frame_items)
        if self.entry is None:
            raise Decline("internal: the frame has no first wait")
        nb = M.frame_bytes
        while self.next_pop < nb:
            self.ins("pop r4")
            self.next_pop += 1
        frame, clk_end = self.out, self.clk
        first = self.S[M.frame_items[0].first()]
        adj = self.anchor(M.frame_items[0].first())[0]
        self.out, self.clk = head, clk_head
        try:
            self.wait_until(first.kind[1] - adj, self.entry // 2)
        except Tight as e:
            e.hint = ("anchor", M.frame_items[0].first()) if first.anchor and adj > 2 else ("defer",)
            raise
        head = self.out
        self.out, self.clk = [], clk_end
        try:
            self.wait_until(M.gap - adj, 1 + self.entry // 2)
        except Tight:
            if M.gap_known:
                raise Decline("the next message starts %d cycles after the last change of the one before: "
                              "sooner than this program can come round" % M.gap)
        self.ins("jmp main")
        return head + frame + self.out


def render(lines, header):
    out = ["; " + h for h in header]
    for labs, text, comment in lines:
        for lb in labs:
            out.append("%s:" % lb)
        out.append("        %-22s%s" % (text, ("; " + comment) if comment else ""))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the model

class Model:
    pass


def check_time():
    if time.time() - T_START > BUDGET_S:
        raise Decline("the time budget of %d s ran out before a program was verified" % BUDGET_S)


def stream_values(M, msg):
    """The stream bits (as sent, polarity of the first use) for a message."""
    vals = []
    for i, (key, pol, _, _) in enumerate(M.stream):
        if key[0] == "m":
            v = ((msg[key[1] >> 3] >> (key[1] & 7)) & 1) ^ pol
        else:
            fn = M.svalue.get(i)
            if fn is not None:
                v = fn(msg, vals)
            else:
                v = M.fit.value(M.dfit[key[1]], msg)
                if v is not None:
                    v ^= pol
            if v is None:
                return None
        vals.append(v)
    return vals


def predict(M, msg, state=None, k0=0):
    """The steps k0.. for a message: [(cycles from the step before, state)]."""
    vals = stream_values(M, msg)
    if vals is None:
        return None
    st = list(state or M.init)
    out = []
    for k in range(k0, len(M.steps)):
        s = M.steps[k]
        b = vals[s.sidx] if s.sidx is not None else 0
        d = s.wd[1] if s.wd[0] == "C" else (s.wd[4] if b ^ s.wpol else s.wd[3])
        for c, op, key, pol in s.writes:
            if op == "L0":
                st[c] = 0
            elif op == "L1":
                st[c] = 1
            elif op == "Lb":
                st[c] = b ^ pol
            elif op == "T1":
                st[c] ^= 1
            else:
                st[c] ^= b ^ pol
        out.append((d, tuple(st)))
    return out


def walk(seq, ev, i, t, st, tol=2):
    """Follows predicted steps through recorded events from index i; the
    first step is at cycle t. Returns (i, t, state) or None at a difference."""
    first = True
    for d, s2 in seq:
        if not first:
            t += d
        first = False
        if s2 != st:
            if i >= len(ev):
                return (i, t, s2, True)
            if abs(ev[i][0] - t) > tol or ev[i][1] != s2:
                return None
            i += 1
            st = s2
    return (i, t, st, False)


def idle_h(M):
    steps = M.steps
    cur = list(M.init)
    hist = [list(cur)]
    for s in steps:
        for c, op, key, pol in s.writes:
            if op in ("L0", "L1"):
                cur[c] = int(op[1])
            elif op == "T1":
                cur[c] = None if cur[c] is None else cur[c] ^ 1
            else:
                cur[c] = None
        hist.append(list(cur))
    final = hist[-1]
    fk = min([k for k, s in enumerate(steps) if s.sidx is not None] or [len(steps)])
    cands = [h for h in range(fk + 1)
             if all(final[c] is None or hist[h][c] == final[c] for c in range(len(cur)))]
    return cands or [0]


def fit_gap(M, multis, h):
    """The cycles from the last step of a message to the first of the
    next, when the steps before step h happen once: the gap, or None."""
    gaps = []
    for r in multis:
        ev = [e for e in r.ev if e[0] <= r.horizon]
        seq = predict(M, r.msgs[0])
        if seq is None:
            return None
        w = walk(seq, ev, 0, seq[0][0], M.init)
        if w is None:
            return None
        i, t, st, cut = w
        for m in r.msgs[1:]:
            if cut or i >= len(ev):
                break
            seq = predict(M, m, st, h)
            off, cur, found = 0, st, None
            for j, (d, s2) in enumerate(seq):
                if j:
                    off += d
                if s2 != cur:
                    found = off
                    break
            if found is None:
                return None
            t0 = ev[i][0] - found
            gaps.append(t0 - t)
            w = walk(seq, ev, i, t0, st)
            if w is None:
                return None
            i, t, st, cut = w
        if not cut and i != len(ev) and r.complete:
            return None
    if not gaps or max(gaps) - min(gaps) > 2 + 2 * M.jitter:
        return None
    return sorted(gaps)[len(gaps) // 2]


def plan(M):
    """Registers, accumulators and the instructions around the data."""
    steps, stream = M.steps, M.stream
    M.cconv = any(s.wd[0] == "R" for s in steps)
    M.regs = {}
    pool = list(POOL)
    for s in steps:
        pols = set()
        for c, op, key, pol in s.writes:
            if op in ("T1", "Tb") and ("lvl", c) not in M.regs:
                M.regs[("lvl", c)] = pool.pop(0) if pool else None
            if op == "Lb":
                pols.add(pol)
        if len(pols) > 1 and "neg" not in M.regs:
            M.regs["neg"] = pool.pop(0) if pool else None
    M.field_at, M.sym_first, M.sym_last = {}, {}, {}
    for i, (key, pol, a, b) in enumerate(stream):
        M.sym_first[a] = i
        M.sym_last[b] = i
    M.uses = {}
    M.bounds = set()
    M.resets, M.acc_load, M.chk_load, M.acc_bit, M.accsig = {}, {}, {}, {}, {}
    M.consts = []

    def reset_at(sidx, text):
        k = stream[sidx][2]
        if k - 1 >= M.h and steps[k - 1].sidx is None:
            k -= 1
        M.resets.setdefault(k, []).append(text)

    busy = []          # (last stream bit, register)
    for f in M.fields:
        M.field_at[stream[f.s0][2]] = f
        M.bounds.add(f.s0)
        if f.kind == "msg":
            M.uses[f.byte] = M.uses.get(f.byte, 0) + 1
    for f in M.fields:
        if f.kind == "msg":
            continue
        if f.kind == "par":
            reg = None
            for e in busy:
                if e[0] < f.a:
                    reg, e[0] = e[1], f.s0
                    break
            if reg is None:
                reg = pool.pop(0) if pool else None
                busy.append([f.s0, reg])
            M.bounds.add(f.a)
            k = stream[f.a][2]
            M.resets.setdefault(k, []).append("ldi %s, %d" % (reg, f.c))
            for x in range(f.a, f.b):
                M.acc_bit.setdefault(x, []).append("xor %s, r0" % reg)
            M.chk_load[id(f)] = ["mov r0, %s" % reg]
            continue
        if not pool:
            raise Decline("the format needs more registers than a thread has (check fields)")
        reg = pool.pop(0)
        if f.kind == "xor":
            reset_at(f.srcs[0], "ldi %s, %d" % (reg, f.c) if f.c < 256 else "ldw %s, %d" % (reg, f.c))
            for g in M.fields:
                if g.s0 in f.srcs:
                    M.acc_load.setdefault(id(g), {}).setdefault("wire", []).append("xor %s, r0" % reg)
                    g.accs += (("xor", reg),)
            M.chk_load[id(f)] = ["mov r0, %s" % reg]
        elif f.kind == "sum":
            seen = set()
            firstg = None
            for g in M.fields:
                if g.kind == "msg" and g.byte in f.use and g.byte not in seen and g.s0 < f.s0:
                    seen.add(g.byte)
                    firstg = firstg or g
                    M.acc_load.setdefault(id(g), {}).setdefault("raw", []).append("add %s, r0" % reg)
                    g.accs += (("sum", reg),)
            reset_at(firstg.s0, "ldi %s, 0" % reg)
            ops = ["mov r0, %s" % reg]
            if f.p["fold"]:
                ops += ["mov r4, r0", "swap r4", "andi r4, 0xFF", "andi r0, 0xFF", "add r0, r4"] * 2
            if f.p["neg"]:
                ops.append("neg r0")
            if f.c:
                ops.append("addi r0, %d" % (f.c if f.c < 128 else f.c - 256))
            if f.p["order"] == "down":
                ops.append("rev8 r0")
            M.chk_load[id(f)] = ops
        elif f.kind == "crc":
            taps = f.p["taps"]
            if taps < 256:
                mask = "andi r4, %d" % taps
            else:
                if not pool:
                    raise Decline("the format needs more registers than a thread has (CRC)")
                rp = pool.pop(0)
                mask = "and r4, %s" % rp
                M.consts.append((stream[f.a][2], "ldw %s, %d" % (rp, taps)))
            M.bounds.add(f.a)
            M.bounds.add(f.b)
            reset_at(f.a, "ldi %s, 0" % reg)
            zero = ["shr %s" % reg, "sbc r4, r4", mask, "xor %s, r4" % reg]
            for x in range(f.a, f.b):
                M.acc_bit.setdefault(x, []).extend(
                    ["mov r4, r0", "xor r4, %s" % reg, "shr %s" % reg, "shr r4", "sbc r4, r4", mask,
                     "xor %s, r4" % reg] + zero * f.gaps.get(x, 0))
            ops = ["mov r0, %s" % reg]
            if f.p["order"] == "down":
                if f.n <= 8:
                    ops += ["rev8 r0"] + ["shr r0"] * (8 - f.n)
                else:
                    ops += ["rev8 r0", "swap r0", "rev8 r0"] + ["shr r0"] * (16 - f.n)
            if f.c:
                ops += ["xori r0, %d" % f.c] if f.c < 256 else ["ldw r4, %d" % f.c, "xor r0, r4"]
            M.chk_load[id(f)] = ops
    if None in M.regs.values() or any(e[1] is None for e in busy):
        raise Decline("the format needs more registers than a thread has")
    for x, ops in M.acc_bit.items():
        M.accsig[x] = tuple(ops)
    M.pool_left = pool
    # pin set-up and constants, in the order they are first needed
    pro = []
    M.oen = {}
    seen = set()
    for k, s in enumerate(steps):
        for c, op, key, pol in s.writes:
            if c not in seen:
                seen.add(c)
                if M.pads[c] < 8:
                    pro.append((k, "od %d" % M.pads[c]))
                if ("lvl", c) in M.regs:
                    pro.append((k, "ldi %s, %d" % (M.regs[("lvl", c)], M.init[c])))
    if M.p:
        k = min(k for k, s in enumerate(steps) if s.anchor)
        pro.append((k, "ldw r1, %d" % M.p))
    for k, t in M.consts:
        pro.append((k, t))
    pro.sort(key=lambda x: x[0])
    M.prologue = pro


def learn(info, runs):
    """The model and the program text for the recordings, or Decline."""
    M = Model()
    M.info = info
    M.pads = info["pads"]
    M.origin_trigger = info.get("origin") == "trigger"
    SLACK[0] = 3 if M.origin_trigger else 0
    carrier_collapse(M, runs)
    for r in runs:
        r.merge()
    singles = [r for r in runs if len(r.msgs) == 1]
    multis = [r for r in runs if len(r.msgs) > 1]
    if not runs:
        raise Decline("the file holds no recording: no run fits the capture memory")
    if len(singles) < 3:
        raise Decline("fewer than three recordings of a single message")
    if any(len(r.msgs[0]) != info["nbytes"] for r in singles):
        raise Decline("a message of another length than message_bytes")
    M.singles, M.multis = singles, multis
    H = max(r.horizon for r in singles)
    if not all(r.complete for r in singles):
        log("some recordings are cut short by the capture memory: only the first %d cycles are used" % H)
    M.horizon = H
    M.init = singles[0].init
    if any(r.init != M.init for r in runs):
        raise Decline("the pins do not start at the same levels in every recording")
    if not any(r.ev for r in singles):
        raise Decline("no pin changes in any recording")
    fit = M.fit = Fitter([r.msgs[0] for r in singles])
    M.jitter = 0
    if M.origin_trigger:
        log("the recordings start at their first change: the program sets the idle levels at once and waits "
            "%d cycles before the first message (a free choice); times are fitted with a tolerance" % info["lead"])
    tab = align_fixed(singles, H)
    if tab is None:
        tab = align_order(singles, H)
    if tab is None or (tab.kind == "V" and len(cluster(sorted(set(tab.dur[0])), 2)) > 2):
        # the same frame, begun a little earlier or later from one recording to the next?
        firsts = sorted(r.ev[0][0] for r in singles if r.ev)
        med, spread = firsts[len(firsts) // 2], firsts[-1] - firsts[0]
        if 0 < spread <= JITTER_MAX and all(r.ev for r in runs):
            for r in runs:
                r.shift_by(r.ev[0][0] - med)
            H = M.horizon = max(r.horizon for r in singles)
            tab2 = align_fixed(singles, H)
            if tab2 is None:
                tab2 = align_order(singles, H)
            if tab2 is not None:
                tab, M.jitter = tab2, spread
                log("the first change comes at cycle %d to %d depending on the message (the device takes a "
                    "varying time to prepare); the program always starts at cycle %d, and each recording is "
                    "compared from its own first change" % (firsts[0], firsts[-1], med))
            else:
                for r in runs:
                    r.shift_by(-r.shift)
                H = M.horizon = max(r.horizon for r in singles)
    if tab is None:
        raise Decline("the recordings share neither one grid of instants (levels carrying the data) nor one order "
                      "of changes (durations carrying the data): the number of changes and their times both "
                      "depend on the message")
    M.tab = tab
    M.kind = tab.kind
    steps, dcols = build_steps(tab, fit)
    if OPT.get("absorb", True):
        steps = absorb(steps, tab.kind, fit, M.init, info["nbytes"])
    M.steps, M.dcols = steps, dcols
    M.dfit = [fit.fit(y) for y in dcols]
    nun = sum(1 for d in M.dfit if d[0] == "U")
    stream = M.stream = build_stream(steps)
    nmsg = sum(1 for e in stream if e[0][0] == "m")
    if nun > max(2, nmsg // 2) and nun * 4 > len(dcols):
        raise Decline("the labels do not explain the recordings: %d of the %d values that differ between "
                      "recordings follow no message bit and no linear function of the message bits "
                      "(only %d follow one bit)" % (nun, len(dcols) + nmsg, nmsg))
    M.svalue = {}
    M.fields = build_fields(stream)
    fit_checks(M)
    check_time()
    # frames
    cands = idle_h(M)
    M.h, M.gap, M.gap_known = cands[0], None, False
    if multis:
        for h in cands + [x for x in range(cands[-1] + 1) if x not in cands]:
            g = fit_gap(M, multis, h)
            if g is not None:
                M.h, M.gap, M.gap_known = h, g, True
                break
        else:
            raise Decline("the runs with several messages are not the single-message frames one after another "
                          "with one gap: the format depends on what was sent before")
    M.p = fit_timing(steps, M.h)
    M.in_stretch = stretch_map(steps)
    plan(M)
    K = len(steps)
    items = find_byte_loops(M, find_loops(M, M.h, K))
    M.items = items
    M.frame_items, M.frame_bytes = items, info["nbytes"]
    M.unit = False
    if len(items) == 1 and items[0].kind == "O" and items[0].n * items[0].c == info["nbytes"] \
            and steps[items[0].body[1][0].k0].kind[0] == "D":
        g = steps[items[0].body[1][0].k0].kind[1]
        if not M.gap_known or abs(M.gap - g) <= 2:
            M.frame_items, M.frame_bytes = items[0].body[0], items[0].c
            M.gap, M.gap_known, M.unit = g, True, True
    if M.gap is None:
        M.gap = max(M.p or 0, 64)
    first = steps[M.frame_items[0].first()]
    if first.kind[0] != "D":
        raise Decline("the first step of a message is timed by a message bit")
    return M


def stretch_map(steps):
    m = [False] * len(steps)
    first = None
    last = None
    for k, s in enumerate(steps):
        if s.anchor:
            first, last = k, k
        elif s.kind[0] in ("T", "TB") and first is not None:
            for j in range(first + 1, k + 1):
                m[j] = True
        elif s.kind[0] == "DB":
            first = None
    # a 'D' step after the last tick of its stretch may use the timer: recompute per stretch
    out = [False] * len(steps)
    k = len(steps) - 1
    live = False
    while k >= 0:
        s = steps[k]
        if s.kind[0] in ("T", "TB"):
            live = True
        out[k] = live and m[k]
        if s.anchor:
            live = False
        k -= 1
    return out


def generate(M):
    opts = {"defer": 0, "anchor": {}}
    order = {"direct": ["pre", "late"], "pre": ["direct", "late"]}
    for _ in range(60):
        check_time()
        try:
            return Gen(M, opts).program()
        except Tight as e:
            hint = e.hint
            log("generator: %s (%s)" % (e, hint))
            if hint is None:
                raise Decline("the program cannot be on time: %s" % e)
            if hint[0] == "defer":
                opts["defer"] += 1
                if opts["defer"] > len(M.prologue):
                    raise Decline("the program cannot be on time for the first step: %s" % e)
            elif hint[0] == "anchor":
                k = hint[1]
                cur = opts["anchor"].get(k, M.steps[k].anchor)
                seq = order[M.steps[k].anchor]
                if cur == M.steps[k].anchor:
                    opts["anchor"][k] = seq[0]
                elif cur == seq[0]:
                    opts["anchor"][k] = seq[1]
                else:
                    raise Decline("the program cannot start its timer in time for the step at cycle %d: %s"
                                  % (M.steps[k].t, e))
            else:
                raise Decline("the program cannot be on time: %s" % e)
    raise Decline("the generator did not settle")


def verify(M, words, runs, limit=None):
    """Runs the program on the simulator for each recording's messages:
    (number equal, number run, worst time difference, first difference)."""
    ok = n = worst = 0
    first = None
    for i, r in enumerate(runs):
        if limit is not None and n >= limit:
            break
        if time.time() - T_START > BUDGET_S and n >= 3:
            break
        inbox = [b for m in r.msgs for b in m]
        end = r.horizon
        got, _, _ = simulate(words, inbox, end + 8, M.pads)
        d, w = compare(got, r.raw, end, tol=M.tol + M.jitter * (len(r.msgs) - 1))
        n += 1
        worst = max(worst, w)
        if d is None:
            ok += 1
        elif first is None:
            first = (i, d)
    return ok, n, worst, first


def carrier_collapse(M, runs):
    M.carrier = {}


def describe(M, res):
    info = M.info
    clk = info["clk"]
    L = []
    L.append("# What was learned")
    L.append("")
    L.append("- Clock %d Hz; %d recordings, %d of one message of %d bytes." % (
        clk, len(M.singles) + len(M.multis), len(M.singles), info["nbytes"]))
    for c, pad in enumerate(M.pads):
        name = ("uio%d" % pad) if pad < 8 else ("uo%d" % (pad - 16))
        L.append("- Pin %s (pad %d): level %d before the start%s." % (
            name, pad, M.init[c], ", driven open drain (low or released)" if pad < 8 else ""))
    L.append("- Kind of format: %s." % (
        "every change falls on one fixed grid of instants; the levels carry the data" if M.kind == "F"
        else "the changes come in one fixed order; the times between them carry the data"))
    if M.p:
        L.append("- Time unit: %d cycles (%.2f us, %.1f symbols/s), kept with the timer." % (
            M.p, M.p * 1e6 / clk, clk / M.p))
    else:
        L.append("- No common time unit: every wait is counted out.")
    L.append("- %d steps for one message; the first %d happen once after the start (idle levels)." % (
        len(M.steps), M.h))
    L.append("- Bit stream: %d bits in %d fields:" % (len(M.stream), len(M.fields)))
    for f in M.fields[:60]:
        t = M.steps[M.stream[f.s0][2]].t
        if f.kind == "msg":
            hi = f.bit0 + f.dir * (f.n - 1)
            L.append("  - at cycle %d: message byte %d, bits %d..%d (%s first)%s" % (
                t, f.byte, f.bit0, hi, "LSB" if f.dir > 0 else "MSB", ", complemented" if f.inv else ""))
        else:
            L.append("  - at cycle %d: %s" % (t, DESCRIBE.get(f.kind, lambda M, f: f.kind)(M, f)))
    if len(M.fields) > 60:
        L.append("  - ... (%d more)" % (len(M.fields) - 60))
    sym = symbol_text(M)
    if sym:
        L.append("- A bit on the wire: %s." % sym)
    if M.unit:
        L.append("- The message is sent as %d equal units of %d byte(s), %d cycles from the last change of one "
                 "to the first of the next; the program sends units for as long as bytes arrive." % (
                     info["nbytes"] // M.frame_bytes, M.frame_bytes, M.gap))
    elif M.gap_known:
        L.append("- The next message starts %d cycles after the last change of the one before." % M.gap)
    else:
        L.append("- No recording holds two messages: the gap between messages is not known; the program "
                 "leaves %d cycles." % M.gap)
    L.append("")
    L.append("## The program against the recordings")
    L.append("")
    L.append(res)
    if LOG:
        L.append("")
        L.append("## Notes")
        L.append("")
        L += ["- " + x for x in LOG[-40:]]
    return "\n".join(L) + "\n"


def crc_text(M, f):
    n, taps = f.n, f.p["taps"]
    poly = int(bin(taps)[2:].zfill(n)[::-1], 2)
    extra = sum(f.gaps.values())
    return ("CRC of %d bits over stream bits %d..%d%s: polynomial 0x%X (usual notation without the top bit; taps "
            "0x%X in the right-shifting register the program keeps), bits enter in the order sent, the register is "
            "sent %s, and start value and final XOR together amount to XOR 0x%X on the %d bits as sent" % (
                n, f.a, f.b - 1, (" and %d constant bits between them" % extra) if extra else "", poly, taps,
                "low bit first" if f.p["order"] == "up" else "high bit first", f.c, n))


DESCRIBE = {
    "par": lambda M, f: "parity bit: %s parity of stream bits %d..%d" % ("odd" if f.c else "even", f.a, f.b - 1),
    "xor": lambda M, f: "%d-bit check: XOR of the %d fields of %d bits from stream bit %d on, XOR 0x%X" % (
        f.n, f.p["count"], f.n, f.p["first"], f.c),
    "sum": lambda M, f: "8-bit check, %s first: %s of message bytes %s%s, plus 0x%02X" % (
        "LSB" if f.p["order"] == "up" else "MSB", "minus the sum" if f.p["neg"] else "the sum",
        ",".join(str(x) for x in f.use), " with the carries added back in" if f.p["fold"] else "", f.c),
    "crc": crc_text,
}


def symbol_text(M):
    """The steps of the most common bit shape, in words."""
    for s_i, (key, pol, a, b) in enumerate(M.stream):
        if key[0] != "m" or s_i == 0:
            continue
        parts = []
        for k in range(a, b + 1):
            s = M.steps[k]
            if s.kind[0] in ("T", "TB"):
                w = "%s ticks" % ("/".join(str(x) for x in s.kind[1:]))
            else:
                w = "%s cycles" % ("/".join(str(x) for x in s.kind[1:]))
            ws = []
            for c, op, kk, pl in s.writes:
                pad = M.pads[c]
                ws.append({"L0": "pad %d low", "L1": "pad %d high", "T1": "pad %d toggles"}.get(op, "") % pad if op in (
                    "L0", "L1", "T1") else ("pad %d = %sbit" % (pad, "not " if pl else "")) if op == "Lb"
                    else ("pad %d toggles if %sbit" % (pad, "not " if pl else "")))
            parts.append("after %s%s: %s" % (w, " (by the bit, 0/1)" if s.kind[0] in ("TB", "DB") else "", ", ".join(ws)))
        return "; ".join(parts)
    return ""


def attempt(path, opts):
    """One try with the switches `opts`: (result, description, program text or None)."""
    OPT.clear()
    OPT.update(opts)
    del LOG[:]
    desc = prog = None
    try:
        info, runs = load(path)
        M = learn(info, runs)
        lines = generate(M)
        header = ["Learned by keyerlearn from recordings; clock %d Hz." % info["clk"],
                  "Thread 0 from address 0; messages arrive in its inbox."]
        src = render(lines, header)
        words, _ = assemble(src)
        if len(words) > 256:
            raise Decline("the program is %d words, more than the 256 of a tile" % len(words))
        M.tol = 2 if not SLACK[0] else max(SLACK[0], (M.p or 0) // 100)
        order = M.singles[:1] + M.multis + M.singles[1:]
        ok, n, worst, first = verify(M, words, order)
        res = "%d of %d recordings reproduced (every change of every pin, within %d cycles; worst %d); %d words." % (
            ok, n, M.tol, worst, len(words))
        if first is not None:
            i, d = first
            res += " First difference: recording %d (messages %s), %s on pad %d, change %d: program %s, recording %s." % (
                i, " ".join(bytes(m).hex() for m in order[i].msgs), d[0], M.pads[d[1]], d[2], d[3], d[4])
        desc = describe(M, res)
        if ok != n:
            raise Decline("the program written from the model does not reproduce the recordings: " + res)
        prog = src
        result = {"status": "learned", "reason": res}
    except Decline as e:
        result = {"status": "declined", "reason": str(e)}
    except Exception as e:                      # never crash: a failure of the learner is a decline
        result = {"status": "declined",
                  "reason": "internal error: %s" % traceback.format_exc().strip().splitlines()[-1][:300],
                  "trace": traceback.format_exc()[-2000:]}
    if desc is None:
        desc = "# Nothing learned\n\n%s\n" % result["reason"]
        if LOG:
            desc += "\n" + "\n".join("- " + x for x in LOG[-40:]) + "\n"
    return result, desc, prog


ATTEMPTS = [{"absorb": True}, {"absorb": False}]


def run(path, outdir):
    """Tries the method with its refinements, then without them; the first
    program that reproduces the recordings is kept. Never raises."""
    os.makedirs(outdir, exist_ok=True)
    best = None
    for n, opts in enumerate(ATTEMPTS):
        if n and time.time() - T_START > BUDGET_S / 2:
            break
        got = attempt(path, opts)
        if got[0]["status"] == "learned":
            best = got
            break
        if best is None:
            best = got
        if "labels do not explain" in got[0]["reason"] or "no recording" in got[0]["reason"]:
            break
    result, desc, prog = best
    with open(os.path.join(outdir, "description.md"), "w") as f:
        f.write(desc)
    if prog is not None:
        with open(os.path.join(outdir, "program.s"), "w") as f:
            f.write(prog)
    with open(os.path.join(outdir, "result.json"), "w") as f:
        json.dump(result, f, indent=1)
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: keyerlearn.py RECORDINGS.json OUTDIR")
    r = run(sys.argv[1], sys.argv[2])
    print(r["status"], r.get("reason", ""))
