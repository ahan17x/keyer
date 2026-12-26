#!/usr/bin/env python3
"""keyerlearn2.py: the second learner (docs/LEARN2.md).

  python3 keyerlearn2.py RECORDINGS.json OUTDIR

The same task, input and output as keyerlearn.py. It runs that learner
first, unchanged. If that learns the format its program is the answer,
unless the first reading below gives a shorter program that sends other
messages differently (second_look).
If it declines, the readings of this file are tried in turn, and one that
gives a program that reproduces every recording answers.

  chips   The wave lies on one time grid. It is cut into chips; the
          smallest repeating cell of chips that is a function of fewer
          bits is found by linear algebra over all recordings (a start and
          stop bit, a parity bit, a pulse code, a two-level code: all are
          the same thing here); what is left is the payload, every bit of
          it an affine function of the message bits. The program is
          written from that: a script of short runs of payload bits and
          one shared routine that sends a bit, timed by the tile's timer,
          so its size grows with the irregularity of the format and not
          with the length of the wave.
  events  The same for a wave whose bits set how long a pause or a
          burst lasts, on a carrier or not.
  stuffed The same for a wave with bits put in after a run of equal
          ones.
  table   Each byte is a sign from a list.
  steps   Each byte is a number of pulses or steps.
  paced   Characters whose pause depends on the bits in them.

It knows no protocol by name and reads nothing but its two arguments and
the chip's own tools.

SPDX-License-Identifier: Apache-2.0
"""
import copy
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import keyerlearn as k1     # noqa: E402  the frozen first learner

Decline, Late = k1.Decline, k1.Late
MAX_WORDS = k1.MAX_WORDS
BUDGET2 = 900.0             # seconds for the readings of this file, together
_T0 = [time.time()]


def tick():
    if time.time() - _T0[0] > BUDGET2:
        raise Decline("out of time")


def pin_name(pad):
    """The pad as the assembler writes it."""
    return "uio%d" % pad if pad < 8 else "uo%d" % (pad - 16)


# ---------------------------------------------------------------- the grid

LEAST = 12              # cycles in the shortest chip the readings below can send


def fit_period(times, tol=2, least=LEAST):
    """The largest T such that every t of `times` (lists that each start at
    0) is within tol of a multiple of it, or None."""
    diffs = set()
    top = 0
    for ts in times:
        top = max(top, ts[-1])
        for a, b in zip(ts, ts[1:]):
            diffs.add(b - a)
    diffs = [d for d in diffs if d > tol]
    if not diffs:
        return None
    small = min(diffs)
    allt = sorted(set(t for ts in times for t in ts))
    for m in range(1, 41):
        T = small / float(m)
        if T < least - 1:
            return None
        ok = True
        for _ in range(3):                      # the longest time that fits sharpens the estimate
            ok = True
            for t in allt:
                n = round(t / T)
                if abs(t - n * T) > tol:
                    ok = False
                    break
                if n:
                    lo, hi = (t - tol) / float(n), (t + tol) / float(n)
                    T = min(max(T, lo), hi)
            if ok:
                break
        if ok:
            T = int(round(T))
            if all(abs(t - round(t / float(T)) * T) <= tol + 1 for t in allt):
                return T
    return None


class Chips(object):
    events = False
    lead = 0
    ahead = 0
    own = {}
    """The wave on a grid: W[ch][i] is one int, bit r the level of channel
    ch in recording r during chip i. Chip i begins T * i cycles after the
    recording's first change; off[ch] is how late the channel is written."""


def to_chips(case, singles, skip=0, ahead=0):
    seqs = [k1.merged(r)[skip:] for r in singles]
    if any(not s for s in seqs):
        raise Decline("a recording shows no change")
    nch = len(case["pads"])
    t0 = [s[0][0] for s in seqs]
    # each channel on its own, from its own first change, gives the grid; its offset is common
    ts = [[t - z for t, _, _ in s] for s, z in zip(seqs, t0)]
    T = fit_period(ts, 6 if nch > 1 else 2)
    sure = whole_steps(ts, 4 if nch > 1 else 2, 24)
    if sure and sure[0] > (T or 0):
        T = sure[0]
    c = Chips()
    c.t0 = t0
    if T is None:
        return cut_chips(c, case, singles, seqs, t0, skip)
    c.T = T
    c.tol = 0
    c.off = []
    for ch in range(nch):
        ds = [t - z - int(round((t - z) / float(T))) * T for s, z in zip(seqs, t0) for t, x, _ in s if x == ch]
        c.off.append(k1._mode(ds) if ds else 0)
    low = min(c.off)
    c.off = [o - low for o in c.off]
    c.n = 1 + max(int(round((s[-1][0] - z) / float(T))) for s, z in zip(seqs, t0))
    c.init = list(singles[0].init)
    c.start = list(c.init)
    c.pre = k1.merged(singles[0])[:skip]        # done once, before the first message
    for t, ch, v in c.pre:
        c.init[ch] = v
    c.W = []
    for ch in range(nch):
        col = [0] * c.n
        for r, (s, z) in enumerate(zip(seqs, t0)):
            at = 0
            lvl = c.init[ch]
            for t, x, v in s:
                if x != ch:
                    continue
                i = int(round((t - z) / float(T)))
                if lvl:
                    for j in range(at, i):
                        col[j] |= 1 << r
                at, lvl = i, v
            if lvl:
                for j in range(at, c.n):
                    col[j] |= 1 << r
        c.W.append(col)
    if ahead:
        # the message may begin before its first change: with a level that was there already
        c.W = [[full_if(v, len(seqs))] * ahead + col for v, col in zip(c.init, c.W)]
        c.n += ahead
        c.ahead = ahead
    c.D = Steps([1] * c.n)
    c.E = 1
    return c


def full_if(v, R):
    return (1 << R) - 1 if v else 0


def cut_chips(c, case, singles, seqs, t0, skip, near=5):
    """No one grid: the chips are the stretches between the instants at
    which any recording changes, each with a length of its own; a stretch
    that is a multiple of the commonest length is cut into that many."""
    count = {}
    for s, z in zip(seqs, t0):
        for t, _, _ in s:
            count[t - z] = count.get(t - z, 0) + 1
    ts = sorted(count)
    groups = [[ts[0]]]
    for t in ts[1:]:
        if t - groups[-1][-1] > near:
            groups.append([])
        groups[-1].append(t)
    if len(groups) > 3000 or max(g[-1] - g[0] for g in groups) > 2 * near:
        raise Decline("the changes lie on no common time grid of 16 cycles or more, and not at the same instants in every recording")
    at = [max(g, key=lambda t: count[t]) for g in groups]
    c.tol = max(g[-1] - g[0] for g in groups)
    gaps = [b - a for a, b in zip(at, at[1:])]
    if not gaps or min(gaps) < 16:
        raise Decline("the changes lie on no common time grid, and some are under 16 cycles apart")
    unit = max(sorted(set(gaps)), key=gaps.count)
    cuts = [at[0]]
    for a, b in zip(at, at[1:]):
        m = int(round((b - a) / float(unit)))
        if m > 1 and abs(b - a - m * unit) <= 3 + m // 4:
            cuts += [a + int(round((b - a) * k / float(m))) for k in range(1, m)]
        cuts.append(b)
    c.n = len(cuts)
    D = [b - a + (b - a) % 2 for a, b in zip(cuts, cuts[1:])]
    # a length seen a few times only is the common one it is close to
    names = {}
    for d in sorted(set(D), key=lambda d: -D.count(d)):
        names[d] = next((x for x in sorted(set(names.values()), key=lambda x: abs(x - d)) if abs(x - d) <= max(4, x // 40)
                         and D.count(d) < 3), d)
    D = [names[d] for d in D]
    t = far = 0
    for i, d in enumerate(D):
        t += d
        far = max(far, abs(t - (cuts[i + 1] - cuts[0])))
    if far > max(6, unit // 20):
        raise Decline("the lengths of the wave's steps wander")
    c.tol += far
    g = 0
    for d in set(D):
        g = k1._gcd(g, d)
    c.T = max(2, g)
    c.D = Steps([d // c.T for d in D] + [max(1, unit // c.T)])
    c.D.near = max(1, min(4, 4 // c.T))
    c.E = min(c.D)
    c.off = [0] * len(case["pads"])
    c.init = list(singles[0].init)
    c.start = list(c.init)
    c.pre = k1.merged(singles[0])[:skip]
    for t, ch, v in c.pre:
        c.init[ch] = v
    c.W = []
    import bisect
    mid = [(a + b) / 2.0 for a, b in zip(cuts, cuts[1:])]
    for ch in range(len(case["pads"])):
        col = [0] * c.n
        for r, (s, z) in enumerate(zip(seqs, t0)):
            lo, lvl = 0, c.init[ch]
            for t, x, v in s:
                if x != ch:
                    continue
                i = bisect.bisect(mid, t - z)
                if lvl:
                    for j in range(lo, i):
                        col[j] |= 1 << r
                lo, lvl = i, v
            if lvl:
                for j in range(lo, c.n):
                    col[j] |= 1 << r
        c.W.append(col)
    return c


# ---------------------------------------------------------------- cells

class Cell(object):
    events = False
    """P chips that are a function of k bits. prim: the (chip, channel) each
    bit is read from; rule[(chip, channel)] = (constant, mask of bits)."""


def relate(W, P, s, n, R):
    """Every (chip, channel) of the n cells from chip s on as an affine
    function of earlier ones: (prim, rule)."""
    full = (1 << (R * n)) - 1
    basis = {}
    prim, rule = [], {}

    def reduce(v, combo):
        while v:
            b = v.bit_length() - 1
            if b not in basis:
                return v, combo
            v ^= basis[b][0]
            combo ^= basis[b][1]
        return 0, combo

    v, _ = reduce(full, 1)
    basis[v.bit_length() - 1] = (v, 1)
    for p in range(P):
        for ch in range(len(W)):
            col = 0
            w = W[ch]
            for j in range(n):
                col |= w[s + j * P + p] << (R * j)
            v, combo = reduce(col, 0)
            if v:
                prim.append((p, ch))
                k = len(prim)
                basis[v.bit_length() - 1] = (v, combo ^ (1 << k))
                rule[(p, ch)] = (0, 1 << (k - 1))
            else:
                rule[(p, ch)] = (combo & 1, combo >> 1)
    return prim, rule


def same_steps(D, a, b, P):
    """Do P chips from a on have the lengths of those from b on? Where the
    lengths are measured ones (D.near ticks of wobble), instant by instant."""
    if not D.near:
        return D[a:a + P] == D[b:b + P]
    d = 0
    for p in range(P):
        d += D[a + p] - D[b + p]
        if abs(d) > D.near:
            return False
    return abs(d) * 2 <= D.near


class Steps(list):
    """Chip lengths in ticks; near: ticks by which equal ones may differ."""
    near = 0


def holds(W, cell, at, full, D=None):
    """Does the cell's rule hold for the chips from `at` on?"""
    P = cell.P
    if at + P > len(W[0]):
        return False
    if D is not None and not same_steps(D, at, cell.at, P):
        return False
    x = [W[ch][at + p] for p, ch in cell.prim]
    for (p, ch), (c, m) in cell.rule.items():
        v = full if c else 0
        k = 0
        while m:
            if m & 1:
                v ^= x[k]
            m >>= 1
            k += 1
        if v != W[ch][at + p]:
            return False
    return True


def find_cells(W, R, D, maxp=40, can=None):
    """Candidate cells, best first: the chips they save over sending every
    chip as a bit of its own."""
    n = len(W[0])
    full = (1 << R) - 1
    nch = len(W)
    vary = [i for i in range(n) if any(W[ch][i] not in (0, full) for ch in range(nch))]
    if not vary:
        raise Decline("nothing in the wave depends on the message")
    first, last = vary[0], vary[-1]
    out = []
    seen = set()
    for P in range(1, maxp + 1):
        for s in range(max(0, first - P + 1), first + 1):
            tick()
            m = (min(n, last + P) - s) // P
            k = 0
            while k < m and same_steps(D, s + k * P, s, P):
                k += 1
            m = k
            if m < 2:
                continue
            j = min(m, 3)
            while j <= m:
                # the rule of the first j cells, then as many more as keep it; where one breaks it
                # the rule is taken again with that cell in (more bits, or a stretch that ends)
                prim, rule = relate(W, P, s, j, R)
                if P > 1 and len(prim) >= P * nch:
                    break
                cell = Cell()
                cell.P, cell.prim, cell.rule, cell.k, cell.D, cell.at, cell.near = P, prim, rule, len(prim), list(D[s:s + P]), s, D.near
                if prim and (can or sendable)(cell, nch):
                    key = (P, s % P, tuple(cell.D), tuple(sorted(rule.items())))
                    if key not in seen:
                        seen.add(key)
                        try:
                            parts = cover(W, cell, s, R, D, can is None)
                        except Decline:
                            parts = None
                        if parts:
                            cells = sum(x[2] for x in parts if x[0] == "cells")
                            if cells:
                                raw = sum(1 for x in parts if x[0] == "raw" for i in range(x[1], x[1] + x[2])
                                          for ch in range(nch) if i and W[ch][i] != W[ch][i - 1])
                                out.append((cells * cell.k + 4 * raw + 3 * len(parts) + (P if P > 1 else 0)
                                            + 8 * sum(1 for x in parts if x[0] == "flag"), P, s, cells, cell))
                while j < m and holds(W, cell, s + j * P, full, D):
                    j += 1
                j += 1
    out.sort(key=lambda x: x[:4])
    return out


def sendable(cell, nch):
    """Can bit_code or a frame send this cell?"""
    return cell.k == 1 or (nch == 1 and frame_shape(cell) is not None)


def flag_of(W, i, full):
    """The first level at chip i that depends on the message and is not
    just the one before it held."""
    return [w[i] for w in W if w[i] not in (0, full) and not (i and w[i] == w[i - 1])][0]


def cover(W, cell, start, R, D, flags=False):
    """Cut the chips into stretches of cells and stretches of constant
    chips: [("cells", at, count) | ("raw", at, count)]. With flags also up
    to four stretches ("flag", at, count) outside the cells, in which one
    bit of the payload sets chips that are constant otherwise (a pulse that
    is there or not)."""
    n = len(W[0])
    full = (1 << R) - 1
    nch = len(W)

    def free(ch, i):
        # the same in every recording, or a line left at the level it has
        return W[ch][i] in (0, full) or (i and W[ch][i] == W[ch][i - 1])

    def const(i):
        return all(free(ch, i) for ch in range(nch))

    out = []
    i = 0
    if start:
        if not all(const(j) for j in range(start)):
            raise Decline("chips before the first cell depend on the message")
        out.append(("raw", 0, start))
        i = start
    while i < n:
        j = i
        while holds(W, cell, j, full, D):
            j += cell.P
        if j > i:
            out.append(("cells", i, (j - i) // cell.P))
            i = j
            continue
        # constant chips up to where the cells begin again
        j = i
        while j < n and const(j) and not (j > i and any(
                not const(x) for x in range(j, min(n, j + cell.P))) and holds(W, cell, j, full, D)):
            j += 1
        if j == i:
            # the wave ends inside a cell: the rest of the last cell is idle
            if n - i < cell.P and same_steps(D, i, cell.at, n - 1 - i):
                ext = [w + [w[-1]] * (cell.P - (n - i)) for w in W]
                if holds(ext, cell, i, full, None):
                    out.append(("cells", i, 1))
                    return out
            if flags and i and sum(1 for x in out if x[0] == "flag") < 4:
                v = flag_of(W, i, full)
                last = i
                while j < n and all(free(ch, j) or W[ch][j] == v for ch in range(nch)) and not (j > i and holds(W, cell, j, full, D)):
                    if any(W[ch][j] == v for ch in range(nch)):
                        last = j
                    j += 1
                if all(free(ch, i) or W[ch][i] == v for ch in range(nch)):
                    out.append(("flag", i, last + 1 - i))
                    i = last + 1
                    continue
            raise Decline("chip %d depends on the message and is in no cell" % i)
        out.append(("raw", i, j - i))
        i = j
    return out


# ---------------------------------------------------------------- payload bits as words

class Word(object):
    """n payload bits taken from one register: how the register is made."""
    __slots__ = ("n", "terms", "const", "cost", "rev", "sent", "pre", "check")


def make_word(exprs, lsb):
    """A run of payload bits (affine expressions of the message bits) as a
    register to shift out: LSB first from bit 0 up, or MSB first from bit
    15 down. terms: {(byte, shift, reversed): mask}; None: not possible."""
    n = len(exprs)
    w = Word()
    w.n, w.terms, w.const, w.rev, w.pre, w.check = n, {}, 0, False, [], None
    if all(e == 0 for e in exprs):
        w.cost = 1
        return w
    if n > 16:
        return None
    best = None
    for rev in (False, True):
        terms, const = {}, 0
        for t, e in enumerate(exprs):
            pos = t if lsb else 15 - t
            if e & 1:
                const |= 1 << pos
            x = e >> 1
            while x:
                k = x.bit_length() - 1
                x ^= 1 << k
                b = 7 - (k & 7) if rev else k & 7
                terms[(k >> 3, pos - b, rev)] = terms.get((k >> 3, pos - b, rev), 0) | 1 << pos
        used = sum(1 << (t if lsb else 15 - t) for t in range(n))
        cost = 0
        first = True
        for (byte, sh, rv), mask in sorted(terms.items()):
            have = ((0xFF << sh) if sh >= 0 else (0xFF >> -sh)) & 0xFFFF
            cost += 1 + (1 if rv else 0) + shift_cost(sh)
            if have & used & ~mask or (not first or len(terms) > 1) and have & ~mask & used:
                cost += 1 if mask < 256 and sh <= 0 else 3
            if not first:
                cost += 1
            first = False
        if const:
            cost += (1 if const < 128 or not terms else 3) + (1 if not terms and const > 255 else 0)
        if best is None or cost < best[0]:
            best = (cost, terms, const, rev)
    w.cost, w.terms, w.const, w.rev = best
    if len(w.terms) > 6:
        return None
    return w


def shift_cost(sh):
    a = abs(sh)
    return 1 + (a - 8 if a >= 8 else min(a, 9 - a if sh > 0 else a)) if a >= 8 else a


def shift_code(reg, sh):
    """reg holds a byte (high half 0): shift it left (sh > 0) or right."""
    out = []
    if sh >= 8:
        out.append("swap %s" % reg)
        sh -= 8
    out += ["shl %s" % reg] * sh if sh > 0 else ["shr %s" % reg] * -sh
    return out


def split_words(exprs, lsb, mix=True, each=2):
    """The payload of one stretch as the cheapest list of words; each: what
    one more word costs."""
    n = len(exprs)
    INF = 10 ** 9
    best = [INF] * (n + 1)
    how = [None] * (n + 1)
    best[0] = 0
    for i in range(n):
        if best[i] == INF:
            continue
        z = i
        while z < n and exprs[z] == 0 and z - i < 255:
            z += 1
        ends = set(range(i + 1, min(n, i + 16) + 1)) | set([z])
        for j in ends:
            if j <= i:
                continue
            w = make_word(exprs[i:j], lsb)
            if w is None or (not mix and len(w.terms) > 1 and j - i > 1):
                continue
            c = best[i] + w.cost + each
            if c < best[j]:
                best[j] = c
                how[j] = (i, w)
    if best[n] == INF:
        raise Late("the payload does not split into registers")
    out = []
    j = n
    while j:
        i, w = how[j]
        out.append(w)
        j = i
    return out[::-1]


# ---------------------------------------------------------------- check bits over the payload

class Check(object):
    """w payload bits from `at` on that are the remainder of the payload
    bits a .. at-1 (every one of them, constants too) divided by a
    polynomial, sent highest power first. w = 1, poly = 1 is a parity.
    poly: the powers below w, bit i that of x^i. init: the remainder's
    value before bit a (it also holds whatever is added at the end)."""
    __slots__ = ("at", "w", "poly", "a", "init", "order")


def crc_vecs(xs, w, poly, init, full):
    """The remainder's bits as vectors over the recordings, bit i that of
    x^i, after the payload vectors xs."""
    reg = [full if (init >> i) & 1 else 0 for i in range(w)]
    for x in xs:
        f = reg[w - 1] ^ x
        reg = [(reg[i - 1] if i else 0) ^ (f if (poly >> i) & 1 else 0) for i in range(w)]
    return reg


def unstep(v, w, poly):
    """The remainder one zero bit earlier (poly has its x^0)."""
    f = v & 1
    if f:
        v ^= poly
    return (v >> 1) | (f << (w - 1))


ORDERS = ("highest power first", "last byte first", "lowest power first", "each byte's bits turned round")


def natural(w, order):
    """For each check bit in the order of the powers (highest first), its
    place in the order sent."""
    if order == 0:
        return list(range(w))
    if order == 2:
        return list(range(w - 1, -1, -1))
    if w % 8:
        return None
    n = w // 8
    if order == 1:
        return [(n - 1 - i // 8) * 8 + i % 8 for i in range(w)]
    return [i // 8 * 8 + 7 - i % 8 for i in range(w)]


def find_parity(bits, at, starts, full):
    """The parity over a stretch that ends just before `at`: where the
    stretch can begin, given that every recording agrees. A stretch that
    begins where a check bit or the message's first bit ends is taken
    first, then the shortest."""
    acc = 0
    good = []
    vary = 0
    for a in range(at - 1, -1, -1):
        acc ^= bits[a]
        vary += bits[a] not in (0, full)
        if vary >= 2 and (acc ^ bits[at]) in (0, full):
            good.append((a, 1 if acc != bits[at] else 0))
    if not good:
        return None
    for a, c in good:
        if a in starts:
            return a, c
    return good[0]


def find_crc(bits, exprs, at, w, full):
    """A remainder of w bits at `at` over the bits before it, sent in one of
    the orders: (first bit, polynomial, initial value, order) or None."""
    if any(exprs[at + i] is None for i in range(w)):
        return None
    for order in range(4 if w > 8 else 1 if w < 5 else 3):
        ks = natural(w, order)
        if ks is None or (order == 1 and w == 8):
            continue
        f = find_crc_in(bits, exprs, at, w, full, [exprs[at + k] for k in ks], [bits[at + k] for k in ks])
        if f:
            return f + (order,)
    return None


def find_crc_in(bits, exprs, at, w, full, cexprs, cbits):
    where = {}
    for i in range(at):
        e = exprs[i]
        if e is not None and k1.weight(e) == 1:
            where.setdefault(e >> 1, []).append(i)
    col = {}
    for m, pos in where.items():
        if len(pos) == 1:
            v = 0
            for i in range(w):
                if cexprs[i] >> 1 & m:
                    v |= 1 << (w - 1 - i)
            col[pos[0]] = v
    polys = set()
    for i, v in col.items():
        u = col.get(i - 1)
        if u is None:
            continue
        if v >> (w - 1) & 1:
            polys.add(u ^ (v << 1) & ((1 << w) - 1))
        if i == at - 1:
            polys.add(v)
    lead = [i for i in sorted(col) if col[i]]
    if not lead:
        return None
    for poly in sorted(polys):
        if not poly & 1:
            continue
        # which bits are in it: from the first one with an effect on
        a = lead[0]
        got = crc_vecs(bits[a:at], w, poly, 0, full)
        c = 0
        for i in range(w):
            d = got[i] ^ cbits[w - 1 - i]
            if d == full:
                c |= 1 << i
            elif d:
                break
        else:
            for _ in range(at - a):
                c = unstep(c, w, poly)
            return a, poly, c
    return None


def find_checks(bits, exprs, R, log, least=3):
    """Every payload bit that is no plain message bit or constant, taken as
    a check over the bits before it where one fits: ([Check], positions
    covered)."""
    full = (1 << R) - 1
    hard = [e is None or k1.weight(e) >= least for e in exprs]
    out = []
    starts = set()
    for i, e in enumerate(exprs):
        if e is not None and k1.weight(e) == 1:
            starts.add(i)
            break
    i = 0
    n = len(bits)
    while i < n:
        if not hard[i]:
            i += 1
            continue
        j = i
        while j < n and (hard[j] or bits[j] not in (0, full) and False):
            j += 1
        got = None
        # a check field may hold a bit that looks plain by chance: widths a little past the stretch too
        for w in sorted(set([8, 16, 4, 5, 6, 7, 12, 15, 24, 32, j - i]), key=lambda w: (abs(w - (j - i)), -w)):
            if w < 3 or w > 32 or i + w > n:
                continue
            for back in range(0, 3):
                if i - back < 1 or i - back + w > n:
                    continue
                f = find_crc(bits, exprs, i - back, w, full)
                if f:
                    got = Check()
                    got.at, got.w = i - back, w
                    got.a, got.poly, got.init, got.order = f
                    break
            if got:
                break
        if got is None:
            f = find_parity(bits, i, starts, full)
            if f:
                got = Check()
                got.at, got.w, got.poly, got.a, got.init, got.order = i, 1, 1, f[0], f[1], 0
        if got is None:
            i += 1
            continue
        out.append(got)
        i = got.at + got.w
        starts.add(i)
    return out


class Sum(object):
    """w payload bits from `at` on: constant plus or minus the sum of the
    message bytes lo to hi; order[t] is the bit of it that goes out t-th."""
    __slots__ = ("at", "w", "lo", "hi", "less", "const", "order", "reg")

    def __str__(self):
        return "%d %s the sum of message bytes %d to %d, modulo %d" % (
            self.const, "less" if self.less else "plus", self.lo, self.hi, 1 << self.w)


def find_sums(bits, exprs, msgs):
    """Fields of 8 or 16 payload bits that are an arithmetic sum of
    neighbouring message bytes. Their bits are no affine functions, but for
    the lowest; found, they are set to 0 in exprs."""
    out = []
    n, nb = len(bits), len(msgs[0])
    i = 0
    while i < n:
        if exprs[i] is not None:
            i += 1
            continue
        got = None
        for w in (8, 16):
            orders = [list(range(w)), list(range(w))[::-1]]
            if w == 16:
                orders += [x[8:] + x[:8] for x in orders]
            for at in range(max(0, i - w + 1), min(i, n - w) + 1):
                tick()
                if sum(1 for x in range(at, at + w) if exprs[x] is None) < (3 if w == 8 else 4):
                    continue
                for order in orders:
                    v = [sum(((bits[at + t] >> r) & 1) << b for t, b in enumerate(order)) for r in range(len(msgs))]
                    for lo in range(nb):
                        for hi in range(lo + 1, nb):
                            for less in (False, True):
                                c = None
                                for m, x in zip(msgs, v):
                                    y = sum(m[lo:hi + 1])
                                    y = (x + y if less else x - y) & ((1 << w) - 1)
                                    if c is None:
                                        c = y
                                    elif c != y:
                                        break
                                else:
                                    got = got or (at, w, lo, hi, less, c, order)
                    if got:
                        break
                if got:
                    break
            if got:
                break
        if not got:
            i += 1
            continue
        f = Sum()
        f.at, f.w, f.lo, f.hi, f.less, f.const, f.order = got
        for x in range(f.at, f.at + f.w):
            exprs[x] = 0
        out.append(f)
        i = f.at + f.w
    return out


def sum_order(f, lsb):
    """The turns that bring the sum in r0 into the order it is sent in."""
    want = [(t if lsb else 15 - t, b) for t, b in enumerate(f.order)]
    todo = [(list(range(16)), [])]
    for x, code in todo:
        if all(x[a] == b for a, b in want):
            return code
        if len(code) < 4:
            todo.append((x[8:] + x[:8], code + ["swap r0"]))
            todo.append((x[:8][::-1] + x[8:], code + ["rev8 r0"]))
    raise Late("a sum in this order")


def add_up(sums, words, loads):
    """Each byte is added to its sums where it is taken from the inbox."""
    k = 0
    for i, code in enumerate(loads):
        for f in sums:
            if words[i].check and words[i].check[0] == "mov r0, %s" % f.reg and k <= f.hi:
                raise Late("a sum sent before the bytes it covers are taken")
        new = []
        for x in code:
            new.append(x)
            if x.startswith("pop "):
                new += ["add %s, %s" % (f.reg, x[4:]) for f in sums if f.lo <= k <= f.hi]
                k += 1
        loads[i] = new


def check_name(c):
    return "parity (%s)" % ("odd" if c.init else "even") if c.w == 1 else "a remainder of %d bits, polynomial 0x%X, begun at 0x%X, sent %s" % (
        c.w, c.poly, c.init, ORDERS[c.order])


def rev_bits(v, w):
    return int(format(v, "0%db" % w)[::-1], 2)


# ---------------------------------------------------------------- events: codes in which a bit sets a length

class Events(object):
    """The wave as a row of events, the same row in every recording: what
    differs is how long the wire rests before an event and how many pulses
    a burst has. It has the shape of Chips: "chip" i is event i, D[i] says
    what kind of event it is, and the rows W hold, one bit a recording,
    which of two lengths the rest and the burst have there."""
    events = True
    lead = 0


def carrier(recs, ch):
    """Is this channel a carrier: pulses of one width, one period, in
    bursts? (active level, width, mean period, highest number of pulses) or
    None."""
    diffs, widths = {}, {}
    act = None
    for r in recs:
        e = r.edges[ch]
        if len(e) < 2:
            continue
        a = 1 - r.init[ch]
        if act is None:
            act = a
        if a != act or len(e) % 2:
            return None
        for i in range(0, len(e), 2):
            d = e[i + 1][0] - e[i][0]
            widths[d] = widths.get(d, 0) + 1
            if i:
                d = e[i][0] - e[i - 2][0]
                diffs[d] = diffs.get(d, 0) + 1
    if not diffs:
        return None
    per = max(sorted(diffs), key=lambda d: sum(n for x, n in diffs.items() if abs(x - d) <= 1))
    near = dict((d, n) for d, n in diffs.items() if abs(d - per) <= 3)
    if sum(near.values()) < 0.8 * sum(diffs.values()) or max(widths) - min(widths) > 4:
        return None
    mean = sum(d * n for d, n in near.items()) / float(sum(near.values()))
    on = sum(d * n for d, n in widths.items()) / float(sum(widths.values()))
    return act, on, mean


def event_row(r, skip, cars, near=7):
    """The events of one recording: [(time, ((offset, channel, level or
    "burst"), ...), pulses)]."""
    items = []
    pre = k1.merged(r)[:skip]
    cut = pre[-1][0] if pre else -1
    for ch, e in enumerate(r.edges):
        e = [x for x in e if x[0] > cut]
        car = cars.get(ch)
        if not car:
            items += [(t, ch, v, 0) for t, v in e]
            continue
        _, _, per = car
        i = 0
        while i < len(e):
            j = i
            while j + 2 < len(e) and abs(e[j + 2][0] - e[j][0] - per) <= 4:
                j += 2
            items.append((e[i][0], ch, "burst", (j - i) // 2 + 1))
            i = j + 2
    items.sort(key=lambda x: (x[0], x[1]))
    out = []
    for t, ch, v, n in items:
        if out and t - out[-1][0] <= near and all(x[1] != ch for x in out[-1][1]) and not (n and out[-1][2]):
            out[-1][1].append((t - out[-1][0], ch, v))
            out[-1][2] += n
        else:
            out.append([t, [(0, ch, v)], n])
    return [(t, w, n) for t, w, n in out]


def to_events(case, singles, multis, skip, cars, endless=False):
    rows = [event_row(r, skip, cars) for r in singles]
    if any(not x for x in rows):
        raise Decline("a recording shows no change")
    c = Events()
    # a carrier still running when the recording ends has no last pulse
    c.tail = None
    if endless and not all(x[-1][2] > 4 and r.end - k1.merged(r)[-1][0] < 2 * max(cars[ch][2] for ch in cars) for x, r in zip(rows, singles)):
        raise Decline("no carrier runs on to the end")
    if endless:
        c.tail = next(ch for _, ch, v in rows[0][-1][1] if v == "burst")
        rows = [x[:-1] + [(x[-1][0], x[-1][1], 1)] for x in rows]
    kinds = [tuple(sorted((c, v) for _, c, v in w)) for _, w, _ in rows[0]]
    for x in rows[1:]:
        if [tuple(sorted((c, v) for _, c, v in w)) for _, w, _ in x] != kinds:
            raise Decline("the recordings do not show the same row of events")
    n = len(kinds)
    # the messages of the longer recordings, each a row of its own; how many went before it is one more byte of it
    c.msgs = [r.msgs[0] + [0] for r in singles]
    more = []
    for r in multis:
        x = event_row(r, skip, cars)
        for j, m in enumerate(r.msgs):
            y = x[j * n:(j + 1) * n]
            if len(x) != n * len(r.msgs) or [tuple(sorted((a, v) for _, a, v in w)) for _, w, _ in y] != kinds:
                more = None
                break
            more.append((m + [j], y))
        if more is None:
            break
    if more:
        c.msgs += [m for m, _ in more]
        rows += [y for _, y in more]
    R = len(rows)
    c.n, c.kinds, c.cars = n, kinds, cars
    per = max(cars[ch][2] for ch in cars) if cars else 0
    # the tick: the carrier's period is a whole number of them, and every event lies on one
    fit = None
    for m in range(1, 9) if cars else [0]:
        fit = event_ticks(rows, per, m)
        if fit:
            break
    if not fit:
        raise Decline("the events lie on no common time grid")
    c.T, c.m, ticks = fit
    c.tol = 1
    rest = [[0] * R for _ in range(n)]
    for r in range(R):
        for i in range(1, n):
            rest[i][r] = ticks[r][i] - ticks[r][i - 1] - rows[r][i - 1][2] * c.m
            if rest[i][r] < 0:
                raise Decline("an event during a burst")
    puls = [[rows[r][i][2] for r in range(R)] for i in range(n)]
    c.rests, rb = lengths(rest, kinds, "a pause")
    c.pulses, pb = lengths(puls, kinds, "a burst")
    # the writes of an event in the order and at the distances seen most
    c.writes = []
    for i in range(n):
        off = {}
        for r in range(R):
            for o, ch, v in rows[r][i][1]:
                off.setdefault((ch, v), []).append(o)
        w = sorted((k1._mode(v), k) for k, v in off.items())
        c.writes.append(tuple(sorted(((o - w[0][0], ch, v) for o, (ch, v) in w), key=lambda x: (x[2] == "burst", x[0]))))
    longer(c, rb, pb)
    n, kinds = c.n, c.kinds
    c.W = [w for w in rb + pb]
    c.rowof = [("rest", k) for k in range(len(rb))] + [("pulses", k) for k in range(len(pb))]
    sig = {}
    c.D = Steps([sig.setdefault((kinds[i], c.rests[i], c.pulses[i]), len(sig) + 1) for i in range(n)])
    c.E = 0
    c.off = [0] * len(case["pads"])
    c.start = list(singles[0].init)
    c.init = list(c.start)
    c.pre = k1.merged(singles[0])[:skip]
    return c


def longer(c, rb, pb):
    """The rest before the first bit is often longer than the one before the
    others, by the same time for either value of the bit. That time becomes
    an event of its own, one without writes, so that the first bit is like
    the others."""
    groups = {}
    for i in range(c.n):
        groups.setdefault((c.kinds[i], c.pulses[i], len(c.rests[i])), []).append(c.rests[i])
    i = 0
    while i < c.n:
        g = groups.get((c.kinds[i], c.pulses[i], len(c.rests[i])), [])
        usual = max(sorted(set(g)), key=g.count) if g else c.rests[i]
        d = c.rests[i][0] - usual[0]
        if d > 0 and g.count(usual) > 1 and tuple(x + d for x in usual) == c.rests[i]:
            c.rests[i] = usual
            c.rests.insert(i, (d,))
            c.pulses.insert(i, (0,))
            c.kinds.insert(i, ())
            c.writes.insert(i, ())
            for w in rb + pb:
                w.insert(i, 0)
            c.n += 1
            i += 1
        i += 1


def event_ticks(rows, per, m, tol=2.5):
    """(T, ticks of a carrier period, tick of each event) or None."""
    ts = [[t - x[0][0] for t, _, _ in x] for x in rows]
    if m:
        T = int(round(per / m))
        most = max(n for x in rows for _, _, n in x)
        if T < 8 or abs(per - m * T) * most > tol:
            return None
        good = [T]
    else:
        small = min(b - a for x in ts for a, b in zip(x, x[1:]))
        good = []
        for k in range(1, 41):
            lo, hi = int((small - 4) // k), int((small + 4) // k) + 1
            if lo < LEAST:
                break
            good += [T for T in range(hi, lo - 1, -1) if T not in good]
    for T in good:
        # the first event may itself lie a little off the grid of the others
        off = [t - round(t / float(T)) * T for x in ts for t in x]
        mid = (max(off) + min(off)) / 2.0
        if max(off) - min(off) <= 2 * tol and abs(mid) <= tol:
            return T, m, [[int(round((t - mid) / float(T))) for t in x] for x in ts]
    return None


def lengths(val, kinds, what):
    """val[i][r]: the length at event i in recording r. Where it varies it
    may take two or four values; events of the same kind with one of those
    values belong to the same choice. Returns the choice of each event (its
    values, sorted) and rows of bits that pick from it."""
    R = len(val[0])
    sets = {}
    for i, v in enumerate(val):
        have = set(v)
        if len(have) > 1:
            mine = sets.setdefault(kinds[i], [])
            for x in [x for x in mine if x & have]:
                have |= x
                mine.remove(x)
            mine.append(have)
    for k in sets:
        for x in sets[k]:
            if len(x) > 4:
                raise Decline("%s takes %d lengths" % (what, len(x)))
    choice, rows = [], []
    for i, v in enumerate(val):
        c = next((x for x in sets.get(kinds[i], []) if v[0] in x), None)
        choice.append(tuple(sorted(c)) if c else (v[0],))
    wide = max(len(c) for c in choice)
    for k in range(0 if wide < 2 else 1 if wide == 2 else 2):
        rows.append([sum((choice[i].index(v[r]) >> k & 1) << r for r in range(R)) for i, v in enumerate(val)])
    return choice, rows


def pick(ch, cell, p, what, i):
    """The length of event i (phase p of the cell) for the bit 0 and 1."""
    c = (ch.rests if what == "rest" else ch.pulses)[i]
    got = []
    for b in (0, 1):
        x = 0
        for row, (w, k) in enumerate(ch.rowof):
            if w == what:
                k0, m = cell.rule[(p, row)]
                x |= (k0 ^ (b if m else 0)) << k
        got.append(c[x] if x < len(c) else None)
    if None in got:
        raise Late("a length that was never seen")
    return got


def event_code(ch, pads, i, rest, puls, scratch):
    """Event i: the wait before it and its writes, for the bit in C."""
    out = []
    w = []
    a, b = rest
    if a != b:
        w += ["%s @>L" % ("bcc" if b > a else "bcs")] + wait(abs(a - b)) + ["@L:"]
    w += wait(min(a, b), scratch)
    load = []
    if puls[0]:
        def ld(n):
            return "%s r2, %d" % ("ldi" if n < 256 else "ldw", n)
        load = [ld(puls[0])] + (["bcc @>N", ld(puls[1]), "@N:"] if puls[1] != puls[0] else [])
    out += w + load if any("r2" in x for x in w) else load + w
    wr = [(o, "%s %s" % ("set" if v else "clr", pin_name(pads[c]))) for o, c, v in ch.writes[i] if v != "burst"]
    out += spaced(wr)
    for _, c, v in ch.writes[i]:
        if v == "burst":
            act, on, _ = ch.cars[c]
            pin = pin_name(pads[c])
            k = int(round(on / 2.0)) - 1
            out += ["@B:", "%s %s" % ("set" if act else "clr", pin)] + (["nop"] if k == 1 else ["delay %d" % (k - 1)] if k > 1 else [])
            out += ["%s %s" % ("clr" if act else "set", pin), "waitd %d" % ch.m, "djnz r2, @<B"]
    return out


def event_bit(ch, pads, cell):
    """One bit as the events of its cell; the bit is in C and stays there."""
    out = []
    for p in range(cell.P):
        i = cell.at + p
        out += event_code(ch, pads, i, pick(ch, cell, p, "rest", i), pick(ch, cell, p, "pulses", i), False)
    return out


def event_raw(ch, pads, a, n):
    """Events that are the same in every recording."""
    out = []
    for i in range(a, a + n):
        x = [ch.rests[i], ch.pulses[i]]
        for j, what in enumerate(("rest", "pulses")):
            k = 0
            for row, (w, b) in enumerate(ch.rowof):
                if w == what and ch.W[row][i]:
                    k |= 1 << b
            x[j] = [x[j][k]] * 2
        out.append(event_code(ch, pads, i, x[0], x[1], True))
    return out


def number_labels(lines):
    """@<X is the last label @X: before it, @>X the next one after it."""
    seen = {}
    out = []
    for x in lines:
        y = x.strip()
        if y.startswith("@") and y.endswith(":"):
            seen[y[1:-1]] = seen.get(y[1:-1], 0) + 1
            x = "%s_%d:" % (y[1:-1], seen[y[1:-1]])
        elif "@" in x:
            head, ref = x.split("@")
            x = "%s%s_%d" % (head, ref[1:], seen.get(ref[1:], 0) + (ref[0] == ">"))
        out.append(x)
    return out


# ---------------------------------------------------------------- stuffed bits

class Stuff(object):
    """After n bits in a row at one level (one: 0 or 1; None: at either) a
    bit of the other level is put in, from payload bit 0 on. diff: a
    payload bit is not a level: 1 leaves the line as it is, 0 turns it."""
    __slots__ = ("one", "n", "diff", "run", "level", "late")

    def __str__(self):
        return "after %d %s in a row a bit of the other level is put in%s" % (
            self.n, "equal levels" if self.one is None else "bits of level %d" % self.one,
            "; a payload bit says whether the level stays" if self.diff else "")


def whole_steps(ts, tol, least):
    """The largest whole number of cycles that every time is within tol of a
    multiple of, but for one common offset: (it, the offset), or None."""
    allt = sorted(set(t for x in ts for t in x), reverse=True)
    small = min([b - a for x in ts for a, b in zip(x, x[1:]) if b - a > 2 * tol] or [0])
    for k in range(1, 41):
        for T in range(int((small + 2 * tol) // k) + 1, int((small - 2 * tol) // k) - 1, -1):
            if T < least:
                continue
            lo = hi = 0                         # the first change may itself lie off the grid of the others
            for t in allt:
                d = t - round(t / float(T)) * T
                lo, hi = min(lo, d), max(hi, d)
                if hi - lo > 2 * tol:
                    break
            else:
                return T, (lo + hi) / 2.0
    return None


def levels(case, singles, skip):
    """One channel (or two that are each other's complement) as a level for
    every bit time: (T, tolerance, [levels of each recording, from its first
    change to its last])."""
    seqs = [k1.merged(r)[skip:] for r in singles]
    if any(len(s) < 2 for s in seqs):
        raise Decline("a recording shows no change")
    first = [[x for x in s if x[1] == 0] for s in seqs]
    if len(case["pads"]) > 2 or any(not f for f in first):
        raise Decline("stuffed bits on more than one line")
    if len(case["pads"]) == 2:
        for f, s in zip(first, seqs):
            o = [x for x in s if x[1] == 1]
            if len(o) != len(f) or any(abs(a[0] - b[0]) > 8 or a[2] == b[2] for a, b in zip(f, o)):
                raise Decline("stuffed bits on two lines that are not each other's complement")
    ts = [[t - f[0][0] for t, _, _ in f] for f in first]
    for tol in (2, 4, 7):
        fit = whole_steps(ts, tol, max(LEAST, 6 * tol))
        if fit:
            break
    if not fit:
        raise Decline("the changes lie on no common time grid")
    T, mid = fit
    # how late each change is on the grid that begins with the first one, by its place
    late = [dict((int(round((t - mid) / float(T))), int(t - round((t - mid) / float(T)) * T)) for t in x[1:]) for x in ts]
    out = []
    for f, t in zip(first, ts):
        row = []
        for i in range(len(f) - 1):
            row += [f[i][2]] * int(round((t[i + 1] - mid) / float(T)) - round((t[i] - mid) / float(T)))
        out.append(row + [f[-1][2]])
    return T, 2 * tol, late, out


def unstuff(row, at, one, n):
    """The bits of a row of levels without the ones put in, from place `at`
    on: (bits, place after each bit and what was put in after it, place after
    the bit alone). The line stays at its last level for ever."""
    bits, after, alone = [], [at], [at]
    i, run, last = at, 0, None
    while i < len(row) + n + 1:
        b = row[i] if i < len(row) else row[-1]
        i += 1
        bits.append(b)
        alone.append(i)
        if one is None:
            run = run + 1 if b == last else 1
        else:
            run = run + 1 if b == one else 0
        last = b
        if run == n:
            x = row[i] if i < len(row) else row[-1]
            if x == b:
                after.append(None)
                break
            i += 1
            last, run = x, 1 if one is None else 0
        after.append(i)
    return bits, after, alone


def find_stuffing(rows):
    """[(bits explained by moving, Stuff, first place, number of bits,
    whether a bit is put in after the last one, bits of each recording,
    tail)]."""
    same = 0
    while all(len(r) > same + 1 and r[same] == rows[0][same] for r in rows):
        same += 1
    out = []
    for at in range(0, min(same, 4) + 1):
        for one in (1, 0, None):
            for n in range(2, 9):
                tick()
                got = [unstuff(r, at, one, n) for r in rows]
                most = min(len(b) for b, _, _ in got)
                found = 0
                rest = rows[0][-1]
                if any(r[-1] != rest for r in rows):
                    raise Decline("the line does not come to rest at one level")
                for N in range(max(4, same - at), most):
                    if found >= 4:
                        break
                    for last in (True, False):
                        ends = [(a if last else z)[N] for _, a, z in got]
                        if None in ends or len(set(e - N for e in ends)) < 2:
                            continue
                        tails = set()
                        for r, e in zip(rows, ends):
                            t = r[e:]
                            while t and t[-1] == rest:
                                t.pop()
                            tails.add(tuple(t) + (rest,))
                        if len(tails) != 1:
                            continue
                        f = Stuff()
                        f.one, f.n, f.diff = one, n, False
                        out.append((sum(e - N - at for e in ends), f, at, N, last, [b[:N] for b, _, _ in got], tails.pop()))
                        found += 1
    return out


def learn_stuffed(case, log):
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    if len(singles) < 3:
        raise Decline("too few recordings of one message")
    aff = k1.Affine([r.msgs[0] for r in singles])
    errors = []
    for skip in range(0, common_start(singles) + 1):
        try:
            T, tol, late, rows = levels(case, singles, skip)
            plans = []
            for _, f, at, N, last, got, tail in find_stuffing(rows):
                for diff in (False, True):
                    try:
                        plans.append(stuffed_plan(case, singles, aff, skip, T, tol, f, at, N, last, got, tail, rows, diff, late))
                    except Decline as e:
                        errors.append(str(e))
            if not plans:
                raise Decline(errors[-1] if errors else "no rule for stuffed bits gives recordings of one length")
            plans.sort(key=lambda x: x[0])
            log("levels of %d cycles, %d readings with stuffed bits" % (T, len(plans)))
            return smallest(case, [(x[1], x[2], "%d bits from chip %d on, %s" % (len(x[1].exprs), x[1].parts[0][2] if x[1].parts[0][0] == "raw" else 0, x[1].stuff))
                                   for x in plans[:12]], singles, multis, log, errors)
        except Decline as e:
            log("the first %d changes made once: %s" % (skip, e) if skip else str(e))
            errors.append(str(e))
    raise Decline(errors[0])


def stuffed_plan(case, singles, aff, skip, T, tol, f, at, N, last, got, tail, rows, diff, late):
    """The recordings without the stuffed bits as chips, and the reading of
    them: (what it leaves to checks, Plan, Chips)."""
    R = len(singles)
    full = (1 << R) - 1
    ch = Chips()
    ch.T, ch.tol, ch.E, ch.full = T, tol + 1, 1, full
    ch.off = [0] * len(case["pads"])
    ch.start = list(singles[0].init)
    ch.init = list(ch.start)
    ch.pre = k1.merged(singles[0])[:skip]
    for t, c, v in ch.pre:
        ch.init[c] = v
    lv = [r[:at] + b + list(tail) for r, b in zip(rows, got)]
    ch.n = len(lv[0])
    ch.D = Steps([1] * ch.n)
    w = [sum(x[i] << r for r, x in enumerate(lv)) for i in range(ch.n)]
    ch.W = [w] + [[v ^ full for v in w]] * (len(case["pads"]) - 1)
    p = Plan()
    c = Cell()
    c.P, c.k, c.prim, c.D, c.at, c.near = 1, 1, [(0, 0)], [1], at, 0
    c.rule = dict(((0, q), (q, 1)) for q in range(len(case["pads"])))
    p.cell = p.inner = c
    p.frame = None
    # the bits put in may come a little sooner or later after their tick than the others
    extra = [set(a[k] - 1 for k in range(1, N + (1 if last else 0)) if a[k] is not None and a[k] - z[k] > 0 and a[k] - z[k] < 2)
             for a, z in ((x[1], x[2]) for x in (unstuff(r, at, f.one, f.n) for r in rows))]
    mine = [d for x, e in zip(late, extra) for i, d in x.items() if i in e]
    rest = [d for x, e in zip(late, extra) for i, d in x.items() if i not in e]
    a, b = k1._mode(rest) if rest else 0, k1._mode(mine) if mine else None
    b = a if b is None or abs(a - b) < 3 else b
    own = {}
    for x, r in zip(late, (unstuff(r, at, f.one, f.n) for r in rows)):
        e = (r[1] if last else r[2])[N]
        for i, d in x.items():
            if i >= e:
                own.setdefault(at + N + i - e, []).append(d)
    own = dict((i, k1._mode(d)) for i, d in own.items())
    low = min([a, b] + list(own.values()))
    ch.lead = max(0, low)
    ch.off = [a - low] * len(case["pads"])
    ch.own = dict((i, d - low) for i, d in own.items())
    ch.own[0] = 0
    stuff_off = (b - low) // 2
    p.parts = ([("raw", 0, at)] if at else []) + [("cells", at, N)] + ([("raw", at + N, len(tail))] if tail else [])
    p.stuff = Stuff()
    p.stuff.one, p.stuff.n, p.stuff.diff, p.stuff.late = f.one, f.n, diff, stuff_off
    p.last = last
    p.stuff.run, p.stuff.level = 0, None
    first = 0
    if at == 0 and all(x[0] == lv[0][0] for x in lv):
        # the first bit is counted but always the same: it can go out at once
        p.stuff.level = lv[0][0]
        p.stuff.run = 1 if f.one in (None, lv[0][0]) else 0
        at, N = 1, N - 1
        p.parts = [("raw", 0, 1), ("cells", 1, N)] + p.parts[1:]
        first += 1
    p.bits = w[at:at + N]
    if diff:
        if f.one is not None:
            raise Decline("a payload bit that turns the level, and stuffing after one level only")
        # against the level just before on the line, that of a bit put in too
        was = [z[first:] for z in (unstuff(r, at - first, f.one, f.n)[1] for r in rows)]
        def level(r, i):                    # a message may end with bits that leave the line at rest
            return rows[r][min(i, len(rows[r]) - 1)] if i >= 0 else ch.init[0]
        p.bits = [sum((1 ^ level(r, was[r][k]) ^ level(r, was[r][k] - 1)) << r for r in range(R)) for k in range(N)]
    p.exprs = [aff.solve(v) for v in p.bits]
    p.checks = find_checks(p.bits, p.exprs, R, lambda x: None)
    unexplained(p)
    of = set(i for c in p.checks for i in range(c.at, c.at + c.w))
    return len(p.checks) * 4 + sum(k1.weight(e) for i, e in enumerate(p.exprs) if e is not None and i not in of) + N, p, ch


def stuff_code(f, pads, regs):
    """What follows a bit: count, and put one in. A pin just written is
    read back as it is two slots later."""
    pin = pin_name(pads[0])
    rs, rp = regs
    ready = ["mov r2, %s" % rp, "not r2"] if len(pads) > 1 else []
    other = ["outr %s, r2" % pin_name(pads[1])] if len(pads) > 1 else []
    if f.one is not None:
        w = ["%s %s" % ("clr" if f.one else "set", pin)] + (["%s %s" % ("set" if f.one else "clr", pin_name(pads[1]))] if len(pads) > 1 else [])
        return ["nop", "nop", "bp%d %s, @>R" % (1 - f.one, pin), "djnz %s, @>X" % rs, "waitd 1"] + ["nop"] * f.late + w + ["@R:", "ldi %s, %d" % (rs, f.n), "@X:"]
    put = ["xori %s, 1" % rp] + ready + ["waitd 1"] + ["nop"] * f.late + ["outr %s, %s" % (pin, rp)] + other + ["ldi %s, %d" % (rs, f.n - 1), "@X:"]
    if f.diff:
        return ["djnz %s, @>X" % rs] + put
    return ["nop", "nop", "inr r2, %s" % pin, "cmp r2, %s" % rp, "beq @>Q", "mov %s, r2" % rp, "ldi %s, %d" % (rs, f.n), "@Q:",
            "djnz %s, @>X" % rs] + put


# ---------------------------------------------------------------- the program

class Regs2(object):
    def __init__(self, free, high=False):
        self.free, self.high = list(free), high
        self.where = {}             # byte -> register that holds it

    def take(self):
        if not self.free:
            raise Late("out of registers")
        if self.high:
            self.free.sort(reverse=True)
        return self.free.pop(0)


def load_words(words, nbytes, pool, state=None, high=False):
    """Assembly that fills r0 for each word in turn. The bytes come from the
    inbox in order; one that is wanted once, next and alone goes straight
    into r0. Returns ([lines before each word], lines after the last)."""
    uses = {}
    for i, w in enumerate(words):
        for (b, _, _) in w.terms:
            uses.setdefault(b, [])
            if i not in uses[b]:
                uses[b].append(i)
    R = Regs2(pool, high)
    if state:
        R.where[nbytes] = state         # the count of messages: a byte that is there from the start and stays
        uses[nbytes] = [len(words)]
    popped = 0
    out = []

    def fetch(b, i):
        nonlocal popped
        code = []
        while popped <= b:
            x = popped
            popped += 1
            if x in uses and not (x == b and False):
                r = R.take()
                R.where[x] = r
                code.append("pop %s" % r)
            else:
                code.append("pop r2")       # a byte the format does not send
        return code

    for i, w in enumerate(words):
        code = []
        if w.check:
            out.append(list(w.check))
            continue
        terms = sorted(w.terms.items())
        if not terms:
            code.append("ldi r0, %d" % (w.const & 255) if w.const < 256 else "ldw r0, %d" % w.const)
            out.append(code)
            continue
        need = sorted(set(b for (b, _, _), _ in terms))
        direct = None
        for b in need:
            if b >= popped and b not in R.where:
                last = b == need[-1]
                if last and uses[b] == [i] and sum(1 for (x, _, _), _ in terms if x == b) == 1:
                    while popped < b:
                        code += fetch(popped, i)
                    direct = b
                    popped = b + 1
                else:
                    code += fetch(b, i)
        used = sum(1 << p for p in range(16)) if len(terms) > 1 else 0
        first = True
        order = sorted(terms, key=lambda x: x[0][0] != direct)
        for (b, sh, rv), mask in order:
            reg = "r0" if first else "r2"
            if b == direct:
                code.append("pop %s" % reg)
            else:
                code.append("mov %s, %s" % (reg, R.where[b]))
            if rv:
                code.append("rev8 %s" % reg)
            have = ((0xFF << sh) if sh >= 0 else (0xFF >> -sh)) & 0xFFFF
            sent = w.sent
            bad = have & ~mask & (used or sent)
            if bad:
                m8 = (mask >> sh if sh >= 0 else mask << -sh) & 0xFF
                code.append("andi %s, %d" % (reg, m8))
            code += shift_code(reg, sh)
            if not first:
                code.append("xor r0, r2")
            first = False
        if w.const:
            if w.const < 256:
                code.append("xori r0, %d" % w.const)
            else:
                code += ["ldw r2, %d" % w.const, "xor r0, r2"]
        for b in need:
            if uses[b][-1] == i and b in R.where:
                R.free.insert(0, R.where.pop(b))
        out.append(code)
    tail = []
    while popped < nbytes:
        popped += 1
        tail.append("pop r2")
    return out, tail


def fold(items, counters):
    """items: a list of strings (each a piece of code that ends where the
    next begins). Runs of equal stretches become counted loops, the most
    saving first; loops may nest while there are counters."""
    items = list(items)
    n = 0
    for c in counters:
        words = [k1.count_words(x) for x in items]
        best = None
        L = len(items)
        for w in range(1, L // 2 + 1):
            a = 0
            while a + 2 * w <= L:
                r = 1
                while items[a + r * w:a + (r + 1) * w] == items[a:a + w]:
                    r += 1
                if r > 1:
                    save = (r - 1) * sum(words[a:a + w]) - 3
                    if save > 0 and r < 256 and (best is None or save > best[0]):
                        best = (save, a, w, r)
                    a += (r - 1) * w
                a += 1
        if best is None:
            break
        _, a, w, r = best
        body = "\n".join(items[a:a + w])
        size = k1.count_words(body)
        lab = "F%s_%d" % (c[1:], n)
        n += 1
        end = "djnz %s, %s" % (c, lab) if size <= 14 else "dec %s\nbne %s" % (c, lab)
        items[a:a + r * w] = ["ldi %s, %d\n%s:\n%s\n%s" % (c, r, lab, body, end)]
    return items


def wait(n, scratch=False):
    """Wait n ticks; with scratch, r2 may count."""
    out = []
    while n > 0:
        out.append("waitd %d" % min(n, 255))
        n -= 255
    if len(out) > 4 and scratch:
        total = sum(int(x.split()[1]) for x in out)
        k, rest = total // 255, total % 255
        lab = "W%d" % total
        out = ["ldi r2, %d" % k, "%s:" % lab, "waitd 255", "djnz r2, %s" % lab] + (["waitd %d" % rest] if rest else [])
    return out


class Shape(object):
    """How one payload bit is sent: the chips of a cell of one bit."""


def words_in(text):
    return k1.count_words("\n".join(x for x in text.split("\n") if not x.strip().startswith(";")))


def raw_code(ch, pads, a, n, full, level, flag=None):
    """Constant chips a .. a + n - 1, entered one chip early and left one
    chip before the next stretch begins. level: the pins' levels so far
    (updated). flag: the chips that depend on the message take the carry."""
    out = []
    pend = ch.E if a else 0                 # the message's first change comes as soon as it can
    for i in range(a, a + n):
        wr = []
        for c in sorted(range(len(pads)), key=lambda c: ch.off[c]):
            v = 1 if ch.W[c][i] == full else 0
            if flag and ch.W[c][i] == flag:
                wr.append((ch.own.get(i, ch.off[c]), "wrc %s" % pin_name(pads[c])))
                level[c] = None
            elif ch.W[c][i] not in (0, full):
                level[c] = None             # left at the last bit's level
            elif v != level[c]:
                wr.append((ch.own.get(i, ch.off[c]), "%s %s" % ("set" if v else "clr", pin_name(pads[c]))))
                level[c] = v
        if wr:
            out += wait(pend, True) + spaced(wr)
            pend = 0
        pend += ch.D[i]
    return out + wait(pend - ch.E, True)


def spaced(wr):
    """Writes of one chip, each at its channel's own delay after the tick."""
    out, at = [], 0
    for off, text in wr:
        n = (off - at) // 2
        if n > 0:
            out += ["nop"] * n
            at += 2 * n
        out.append(text)
        at += 2
    return out


def bit_code(cell, pads, off, E):
    """The chips of a one-bit cell; the bit is in C on entry."""
    P = cell.P
    nch = len(pads)
    pol = set()
    for (p, c), (k, m) in cell.rule.items():
        if m:
            pol.add(k)
    both = len(pol) > 1 or pol == set([1])
    out = ["rcl r2"] if both else []
    inv = 0
    pend = E
    last = {}
    for p in range(P):
        wr = []
        for c in sorted(range(nch), key=lambda c: off[c]):
            r = cell.rule[(p, c)]
            if p and last[c] == r:
                continue
            last[c] = r
            k, m = r
            pin = pin_name(pads[c])
            if not m:
                wr.append((off[c], "%s %s" % ("set" if k else "clr", pin)))
            elif not both:
                wr.append((off[c], "wrc %s" % pin))
            else:
                if k != inv:
                    out.append("not r2")
                    inv = k
                wr.append((off[c], "outr %s, r2" % pin))
        if wr:
            out += wait(pend) + spaced(wr)
            pend = 0
        pend += cell.D[p]
    return out + wait(pend - E)


def bit_steps(cell):
    """The length of a bit in a frame, in ticks."""
    ds = [cell.D[p] for p, _ in cell.prim]
    return max(sorted(set(ds)), key=ds.count)


def frame_shape(cell):
    """A cell of k > 1 bits as constant bits, k bits in a row, then a parity
    bit and constant bits: (lead, k, tail) with tail items 0, 1 or
    ("p", constant); None if it is another shape."""
    ps = [p for p, _ in cell.prim]
    if any(c for _, c in cell.prim) or ps != list(range(ps[0], ps[0] + cell.k)):
        return None
    allbits = (1 << cell.k) - 1
    lead, tail = [], []
    for p in range(cell.P):
        c, m = cell.rule[(p, 0)]
        if p < ps[0]:
            if m:
                return None
            lead.append(c)
        elif p >= ps[0] + cell.k:
            if m == 0:
                tail.append(c)
            elif m == allbits:
                tail.append(("p", c))
            else:
                return None
    bit = bit_steps(cell)
    if any(abs(cell.D[p] - bit) > cell.near for p in ps) or sum(cell.D[p] - bit for p in ps) < 0:
        return None
    return lead, cell.k, tail


class Plan(object):
    skips = None                            # see may_skip
    sums = ()                               # see find_sums


def reading(case, ch, singles, aff, cell, start, log, least=3):
    """One reading of the chips: stretches and, for the cells, the payload
    as affine expressions."""
    R = aff.R
    full = (1 << R) - 1
    parts = cover(ch.W, cell, start, R, ch.D, not ch.events)
    p = Plan()
    p.cell, p.parts, p.frame = cell, parts, None
    bits = []                              # all payload vectors, in order
    for kind, a, n in parts:
        if kind == "cells":
            for j in range(n):
                for q, c in cell.prim:
                    i = a + j * cell.P + q
                    bits.append(ch.W[c][i] if i < ch.n else ch.W[c][-1])
        elif kind == "flag":
            bits.append(flag_of(ch.W, a, full))
    p.bits = bits
    p.inner = cell
    if cell.k > 1:
        f = frame_shape(cell)
        if f is None or len(case["pads"]) > 1:
            raise Decline("a cell of %d chips with %d bits in it that is no frame of bits in a row" % (cell.P, cell.k))
        p.frame = f
        p.inner = Cell()
        p.inner.P, p.inner.k, p.inner.prim, p.inner.rule = 1, 1, [(0, 0)], {(0, 0): (0, 1)}
        p.inner.D = [bit_steps(cell)]
    p.exprs = [aff.solve(v) for v in bits]
    p.sums = find_sums(bits, p.exprs, [r.msgs[0] for r in singles])
    p.checks = find_checks(bits, p.exprs, R, log, least)
    for c in p.checks:                      # a parity over a sum is no affine function itself
        for i in range(c.at, c.at + c.w):
            p.exprs[i] = p.exprs[i] or 0
    return p


def may_skip(ch, p, full):
    """The level (full or none) of the last flagged line when its pulse is
    not there, if the message could then end before the pulse: nothing else
    happens from there on. None if not."""
    at = [x for x, q in enumerate(p.parts) if q[0] == "flag"]
    if not at or any(q[0] != "raw" for q in p.parts[at[-1] + 1:]):
        return None
    a = p.parts[at[-1]][1]
    v = flag_of(ch.W, a, full)
    was = None
    for w in ch.W:
        flagged = any(x == v for x in w[a:]) and w[a - 1] in (0, full)
        if flagged and was not in (None, w[a - 1]):
            return None
        if flagged:
            was = w[a - 1]
        if any(x != w[a - 1] and not (flagged and x == v) for x in w[a:]):
            return None
    return was


def frame_inside(case, p, aff, R):
    """A frame around the payload bits of one-bit cells (start and stop
    bits, parity): the payload read as a wave of its own."""
    if p.cell.k != 1 or sum(1 for x in p.parts if x[0] == "cells") != 1:
        return None
    if all(e is not None and k1.weight(e) <= 1 for e in p.exprs) and len(p.exprs) < 40:
        return None
    return None


def unexplained(p):
    of = set(i for c in p.checks for i in range(c.at, c.at + c.w))
    bad = [i for i, e in enumerate(p.exprs) if e is None and i not in of]
    if bad:
        raise Decline("%d of the %d payload bits are no affine function of the message bits (the first is bit %d)" % (
            len(bad), len(p.exprs), bad[0]))


def program(case, ch, p, how, full, pad_start=0, pad_gap=0, gap_ticks=8, quick=False):
    """The assembly for a reading. pad_start, pad_gap: slots added before
    the first message and between messages, set by measuring."""
    lsb, neg, mix = how
    exprs = [e ^ 1 for e in p.exprs] if neg else p.exprs
    inner, frame = p.inner, p.frame
    if neg:
        # the payload sent complemented: the cell undoes it
        inner = Cell()
        inner.P, inner.k, inner.prim, inner.D = p.inner.P, 1, p.inner.prim, p.inner.D
        inner.rule = dict((x, (c ^ (m & 1), m)) for x, (c, m) in p.inner.rule.items())
        inner.at, inner.events = getattr(p.inner, "at", None), ch.events
        if frame and frame[1] & 1:
            frame = (frame[0], frame[1], [("p", x[1] ^ 1) if isinstance(x, tuple) else x for x in frame[2]])
    pads = case["pads"]
    level = list(ch.start)
    init = []
    for c, pad in enumerate(pads):
        name = pin_name(pad)
        if pad < 8:
            init += ["%s %s" % ("set" if level[c] else "clr", name), "oen %s" % name]
        elif level[c]:
            init.append("set %s" % name)
    at = None
    for t, c, v in ch.pre:
        init += delay((t - at) // 2 - 1 if at is not None else min(400, t // 2 - 1 - len(init))) + ["%s %s" % ("set" if v else "clr", pin_name(pads[c]))]
        at = t if at is None else at + 2 * max(1, (t - at) // 2)
        level[c] = v
    if not ch.events:
        # a line that a message leaves at another level than it finds the first time
        level = [v if ch.W[c][-1] == (full if v else 0) else None for c, v in enumerate(level)]
    # registers
    pool = ["r5", "r6", "r7", "r3", "r4"]
    used2 = frame is not None
    parity = used2 and any(isinstance(x, tuple) for x in frame[2])
    if used2:
        pool.remove("r3")
        if parity:
            pool.remove("r4")
    creg = {}
    for w, poly in sorted(set((c.w, c.poly) for c in p.checks)):
        free = [r for r in ("r4", "r3", "r7", "r6", "r5") if r in pool][:2 if w > 16 else 1]
        if len(free) < (2 if w > 16 else 1):
            raise Late("out of registers for the check bits")
        creg[(w, poly)] = free              # the low half first
        for r in free:
            pool.remove(r)
    spare = None
    if len(creg) > 1 and pin_shows(inner) is not None:
        spare = "inr r2, %s" % pin_name(pads[0]), pin_shows(inner)      # the bit just sent is still on the pin
    elif len(creg) > 1:
        if not pool:
            raise Late("out of registers for two checks")
        spare = pool.pop()
    if any(c.w > 16 and c.order for c in p.checks):
        if not pool:
            raise Late("out of registers for the second half of a check")
        creg["hold"] = pool.pop()
    stuff = getattr(p, "stuff", None)
    if stuff:
        if len(pool) < 3:
            raise Late("out of registers for the stuffed bits")
        sregs = (pool.pop(), pool.pop() if stuff.one is None else None)
    state = None
    if any(e >> (1 + 8 * case["nbytes"]) for e in p.exprs if e is not None):
        if not pool:
            raise Late("out of registers for the count of messages")
        state = pool.pop()
    for f in p.sums:
        if not pool:
            raise Late("out of registers for a sum")
        f.reg = pool.pop()
    # the script
    pos = 0
    words_all = []
    marks = []
    for kind, a, n in p.parts:
        if kind == "cells":
            k = p.cell.k
            ws = words_with_checks(p, exprs, pos, pos + n * k, how, creg)
            pos += n * k
            for w in ws:
                w.sent = sum(1 << (t if lsb else 15 - t) for t in range(min(16, w.n)))
            if stuff:
                was = stuff.level if stuff.level is not None else 2
                if stuff.diff:
                    was = ch.W[0][a - 1] & 1 if a else ch.init[0]
                ws[0].pre = ["ldi %s, %d" % (sregs[0], stuff.n - stuff.run)] + (["ldi %s, %d" % (sregs[1], was)] if sregs[1] else []) + ws[0].pre
            marks.append(("words", len(words_all), len(ws)))
            words_all += ws
        elif kind == "flag":
            w = split_words(p.exprs[pos:pos + 1], lsb, False)[0]
            w.sent = 1 if lsb else 1 << 15
            w.pre = []
            pos += 1
            marks.append(("flag", len(words_all), a, n))
            words_all.append(w)
        else:
            marks.append(("raw", a, n))
    loads, tail = load_words(words_all, case["nbytes"], list(pool), state)
    if p.sums:
        add_up(p.sums, words_all, loads)
        for f in p.sums:
            c = (-f.const - 1 if f.less else f.const) & ((1 << f.w) - 1)
            words_all[0].pre = ["%s %s, %d" % ("ldi" if c < 256 else "ldw", f.reg, c)] + words_all[0].pre
    held = set()
    for code in loads:
        for x in code:
            for r in re.findall(r"r[3-7]", x):
                held.add(r)
    script = []
    flags = [m for m in marks if m[0] == "flag"]
    for m in marks:
        if m[0] == "flag":
            code = loads[m[1]] + ["shr r0" if lsb else "shl r0"]
            if p.skips and m is flags[-1]:
                code.append("%s SKIP" % ("bcs" if p.skips == full else "bcc"))
                even = k1.count_words("\n".join(code))
                v = flag_of(ch.W, m[2], full)
                before = [ch.off[c] for i in range(m[2] - 1, 0, -1) for c, w in enumerate(ch.W) if w[i] != w[i - 1]][:len(pads)]
                even += (max(before[:1] or [0]) - max(ch.off[c] for c, w in enumerate(ch.W) if v in w[m[2]:m[2] + m[3]])) // 2
            script.append("\n".join(code + raw_code(ch, pads, m[2], m[3], full, level, flag_of(ch.W, m[2], full))))
        elif m[0] == "raw":
            if ch.events:
                script += ["\n".join(x) for x in event_raw(ch, pads, m[1], m[2]) if x]
                continue
            c = raw_code(ch, pads, m[1], m[2], full, level)
            step = []
            for x in c:                     # a wait and the writes after it are one item
                if x.startswith(("waitd", "ldi")) and step and not step[-1].startswith(("ldi", "W")):
                    script.append("\n".join(step))
                    step = []
                step.append(x)
            if step:
                script.append("\n".join(step))
        else:
            for i in range(m[1], m[1] + m[2]):
                script.append("\n".join(words_all[i].pre + loads[i] + ["ldi r1, %d" % words_all[i].n, "call send"]))
            level = after_cells(ch, p, m, full)
    if p.skips:
        script.append("\n".join(delay(max(0, even)) + ["SKIP:"]))    # as long after the last change either way
    script += tail
    if state:
        script.append("inc %s" % state)
    counters = [r for r in ("r7", "r6", "r5", "r4", "r3") if r in pool and r not in held]
    script = fold(script, counters)
    # the routine that sends r1 bits from r0
    body = event_bit(ch, pads, inner) if ch.events else bit_code(inner, pads, ch.off, ch.E)
    shift = "shr r0" if lsb else "shl r0"
    s = ["send:"]
    if stuff and stuff.diff:
        pin = pin_name(pads[0])
        body = ["%s @>T" % ("bcc" if neg else "bcs"), "xori %s, 1" % sregs[1], "ldi %s, %d" % (sregs[0], stuff.n), "@T:"]
        if len(pads) > 1:
            body += ["mov r2, %s" % sregs[1], "not r2"]
        body += ["waitd 1", "outr %s, %s" % (pin, sregs[1])]
        if len(pads) > 1:
            body.append("outr %s, r2" % pin_name(pads[1]))
    body = body + check_steps(creg, body, lsb, neg, spare)
    if stuff:
        body += stuff_code(stuff, pads, sregs)
    if not used2:
        s += [shift] + body
    else:
        lead, k, tl = frame

        def const(v):
            return ["%s %s" % ("set" if v else "clr", pin_name(pads[0]))]
        s += ["cmpi r3, 0", "bne S1"]
        for q, v in enumerate(lead):
            s += wait(ch.E) + const(v) + wait(p.cell.D[q] - ch.E)
        s += ["ldi r3, %d" % k]
        if parity:
            s.append("ldi r4, %d" % [x for x in tl if isinstance(x, tuple)][0][1])
        s += ["S1:", shift] + body
        if parity:
            s += parity_step(body)
        s += ["djnz r3, S3"] + wait(sum(p.cell.D[q] - bit_steps(p.cell) for q, _ in p.cell.prim))
        for q, v in enumerate(tl):
            s += wait(ch.E) + (["outr %s, r4" % pin_name(pads[0])] if isinstance(v, tuple) else const(v))
            s += wait(p.cell.D[len(lead) + k + q] - ch.E)
        s += ["S3:"]
    size = k1.count_words("\n".join(s[1:]))
    s += ["djnz r1, send"] if size <= 14 else ["dec r1", "bne send"]
    s.append("ret")
    lines = ["; written by keyerlearn2.py from recordings; clock %d Hz" % case["clk"]]
    lines += init
    if used2:
        lines.append("ldi r3, 0")
    if state:
        lines.append("ldi %s, 0" % state)
    lines += delay(pad_start)
    lines += ["main:", "bfe main"]
    started = False
    if quick and p.parts[0][0] == "cells" and script[0].endswith("\ncall send") and ":" not in script[0]:
        # the first bit goes out without the wait that keeps the others apart
        k = next((i for i, y in enumerate(s) if y.startswith("waitd")), None)
        if k is not None and not any(":" in y or "@" in y for y in s[1:k]):
            clock = ["ldw r2, %d" % ch.T, "sett r2"]
            pre = s[1:k]
            script[0] = "\n".join([script[0][:-len("\ncall send")]] + (clock + pre if any("r2" in y for y in pre) else pre + clock) + ["call send1"])
            s.insert(k + 1, "send1:")
            started = True
    x = script[0].split("\n")
    while ch.lead >= 3 and x[0] == "nop":
        x.pop(0)
    if ch.lead >= 5 and x[0].startswith(("set", "clr")) and p.parts[0][0] == "raw":
        # the first change comes ahead of the grid of the others
        k = next((i for i, y in enumerate(x) if not y.startswith(("set", "clr", "nop"))), len(x))
        lines += ["ldw r2, %d" % ch.T] + x[:k] + delay(ch.lead // 2 - 3) + ["sett r2"]
        script[0] = "\n".join(x[k:])
    else:
        lines += [] if started else ["ldw r2, %d" % ch.T, "sett r2"]
    if not ch.events and not stuff and not started and script[0].startswith(("set", "clr")):
        lines.append("nop")                 # the timer's first tick is a slot later than its start
    lines += [x for x in script if x]
    if ch.events and ch.tail is not None:
        # the carrier goes on until there is another message
        x = event_code(ch, pads, ch.n - 1, (0, 0), (1, 1), False)
        at = x.index("@B:")
        lines += x[at:-1] + ["bfe @<B"]
    lines += wait(gap_ticks * ch.E, True) + delay(pad_gap) + ["jmp main"] + s
    return "\n".join(x if x.endswith(":") else "        " + x for x in number_labels(
        [y for x in lines for y in x.split("\n")])) + "\n"


def program_ahead(case, ch, p, how, full, pad_start=0, pad_gap=0, gap_ticks=8, quick=False):
    """The same message by another kind of program, for lines on which a bit
    lasts a few slots only: all of the message is taken into registers and
    its check is worked out before the first bit goes out; then every word
    is sent by a loop of its own. It begins later and holds no more than the
    registers do."""
    lsb, neg, _ = how
    if p.frame or getattr(p, "stuff", None) or ch.events or p.sums or len(p.checks) > 1 or any(c.w > 16 for c in p.checks):
        raise Late("nothing to be worked out ahead")
    exprs = [e ^ 1 for e in p.exprs] if neg else p.exprs
    inner = p.inner
    if neg:
        inner = Cell()
        inner.P, inner.k, inner.prim, inner.D = p.inner.P, 1, p.inner.prim, p.inner.D
        inner.rule = dict((x, (c ^ (m & 1), m)) for x, (c, m) in p.inner.rule.items())
    pads = case["pads"]
    level = list(ch.start)
    init = []
    for c, pad in enumerate(pads):
        name = pin_name(pad)
        if pad < 8:
            init += ["%s %s" % ("set" if level[c] else "clr", name), "oen %s" % name]
        elif level[c]:
            init.append("set %s" % name)
    if ch.pre:
        raise Late("changes made once before the first message")
    chk = p.checks[0] if p.checks else None
    P = p.cell.P
    # the pieces in the order sent: ("raw", chip, chips), ("bits", [payload places]), ("check",)
    pieces = []
    pos = 0
    for kind, a, n in p.parts:
        if kind == "flag":
            raise Late("a pulse that is there or not")
        if kind == "raw":
            pieces.append(("raw", a, n))
            continue
        i = 0
        while i < n:
            if chk and pos + i == chk.at:
                pieces.append(("check",))
                i += chk.w
                continue
            end = min(n, chk.at - pos) if chk and chk.at > pos + i else n
            j = i
            while j < end and exprs[pos + j] in (0, 1):
                j += 1
            if j - i >= 6 or (j == n and j > i):
                pieces.append(("raw", a + i * P, (j - i) * P))
                i = j
                continue
            j = i
            while j < end and not (all(exprs[pos + x] in (0, 1) for x in range(j, min(end, j + 6))) and (j + 6 <= end or end == n)):
                j += 1
            pieces.append(("bits", list(range(pos + i, pos + j))))
            i = j
        pos += n
    stream = [x for q in pieces if q[0] == "bits" for x in q[1]]
    ws = split_words([exprs[x] for x in stream], lsb, True, 40)
    regs = ["r3", "r4", "r5", "r6", "r7"]
    if len(ws) + (1 if chk else 0) > 6:
        raise Late("%d words of message and check are more than the registers hold" % (len(ws) + (1 if chk else 0)))
    home = dict((i, regs[i]) for i in range(len(ws) - 1))
    home[len(ws) - 1] = "r0"                # the last one made stays where it is made
    creg = "r7"
    for w in ws:
        w.sent = sum(1 << (t if lsb else 15 - t) for t in range(w.n))
    loads, tail = load_words(ws, case["nbytes"], regs, high=True)     # words fill them from the low end
    code = []
    for i, x in enumerate(loads):
        code += x + (["mov %s, r0" % home[i]] if i < len(ws) - 1 else [])
    code += tail
    where = {}                              # payload place -> (word, bit of the word in the order sent)
    k = 0
    for i, w in enumerate(ws):
        for t in range(w.n):
            where[stream[k]] = (i, t)
            k += 1
    sh = "shr" if lsb else "shl"
    if chk:
        w, poly = chk.w, placed(chk.poly, chk.w, lsb)
        # constants before the first bit of the message change the value it begins with
        val = chk.init
        i = chk.a
        while i < chk.at and p.exprs[i] in (0, 1):
            f = (val >> (w - 1) & 1) ^ p.exprs[i]
            val = (val << 1) & ((1 << w) - 1) ^ (chk.poly if f else 0)
            i += 1
        v = placed(val, w, lsb)
        code += ["ldi %s, %d" % (creg, v) if v < 256 else "ldw %s, %d" % (creg, v), "ldi r2, %d" % poly if poly < 256 else "ldw r2, %d" % poly]
        turned_by = dict((j, 0) for j in range(len(ws)))

        def rotate(j, n):
            """The word turned by n places as it stands, the bit in C."""
            if not n:
                return []
            r = home[j]
            turned_by[j] = (turned_by[j] + n) % 16
            if n == 8:
                return ["swap %s" % r]
            if lsb:
                raise Late("a word read twice from its low end")
            return ["ldi r1, %d" % n, "@Y:", "shl %s" % r, "bcc @>Z", "ori %s, 1" % r, "@Z:", "djnz r1, @<Y"]

        while i < chk.at:
            if i not in where:
                b = p.exprs[i]
                code += ["%s %s" % (sh, creg), "%s @>C" % ("bcs" if b else "bcc"), "xor %s, r2" % creg, "@C:"]
                i += 1
                continue
            j, t = where[i]
            n = 1
            while i + n < chk.at and where.get(i + n) == (j, t + n):
                n += 1
            code += rotate(j, (t - turned_by[j]) % 16)
            r = home[j]
            if lsb:
                raise Late("a word read twice from its low end")
            turned_by[j] = (turned_by[j] + n) % 16
            one, zero = ("@>O", "@>N")
            code += ["ldi r1, %d" % n, "@I:", "shl %s" % r]
            if neg:
                code += ["bcs @>J", "ori %s, 0" % r]
            else:
                code += ["bcc @>J", "ori %s, 1" % r]
            # C is still the bit sent; the check is over the payload
            code += ["shl %s" % creg, "bcs @>N", "xor %s, r2" % creg, "bra @>N", "@J:"]
            if neg:
                code += ["ori %s, 1" % r]
            code += ["shl %s" % creg, "bcc @>N", "xor %s, r2" % creg, "@N:", "djnz r1, @<I"]
            i += n
        for j in range(len(ws)):
            code += rotate(j, -turned_by[j] % 16)
        code += [x.replace("r0", creg) for x in turned(chk, lsb)] + (["not %s" % creg] if neg else [])
    body = bit_code(inner, pads, ch.off, ch.E)
    send = []
    k = 0
    for q in pieces:
        if q[0] == "raw":
            send += raw_code(ch, pads, q[1], q[2], full, level)
            continue
        level = [None] * len(pads)
        if q[0] == "check":
            todo = [(creg, chk.w)]
        else:
            todo = []
            for x in q[1]:
                j = where[x][0]
                if todo and todo[-1][0] == home[j]:
                    todo[-1] = (home[j], todo[-1][1] + 1)
                else:
                    todo.append((home[j], 1))
        for r, n in todo:
            send += ["ldi r1, %d" % n, "@S:", "%s %s" % (sh, r)] + body + ["djnz r1, @<S"]
    lines = ["; written by keyerlearn2.py from recordings; clock %d Hz" % case["clk"]] + init + delay(pad_start)
    lines += ["main:", "bfe main"] + code + ["ldw r1, %d" % ch.T, "sett r1"]
    lines += ["nop"] if send[0].startswith(("set", "clr")) else []      # the timer's first tick is a slot later than its start
    lines += send
    lines += wait(gap_ticks * ch.E, False) + delay(pad_gap) + ["jmp main"]
    return "\n".join(x if x.endswith(":") else "        " + x for x in number_labels(lines)) + "\n"


def words_with_checks(p, exprs, lo, hi, how, creg):
    """The payload bits lo .. hi - 1 as words, check bits taken from their
    register, which is set where the check begins."""
    lsb, neg, mix = how
    cuts = {}
    for c in p.checks:
        if lo <= c.a < hi:
            w = c.w
            v = placed(c.init, w, lsb)
            cuts[c.a] = cuts.get(c.a, []) + ["ldi %s, %d" % (r, x) if x < 256 else "ldw %s, %d" % (r, x)
                                             for r, x in zip(creg[(c.w, c.poly)], (v & 0xFFFF, v >> 16))]
    out = []
    at = lo
    sums = dict((f.at, f) for f in p.sums)
    marks = sorted(set([c for c in cuts] + [c.at for c in p.checks if lo <= c.at < hi] + [x for x in sums if lo <= x < hi] + [hi]))
    checks = dict((c.at, c) for c in p.checks)
    pre = []
    while at < hi:
        if at in cuts:
            pre = pre + cuts.pop(at)
        f = sums.get(at)
        if f:
            if at + f.w > hi or any(at < x < at + f.w for x in marks):
                raise Late("something begins within a sum")
            w = Word()
            w.n, w.terms, w.const, w.rev, w.cost = f.w, {}, 0, False, 1
            w.check = ["mov r0, %s" % f.reg] + sum_order(f, lsb) + (["not r0"] if neg != f.less else [])
            w.pre, pre = pre, []
            out.append(w)
            at += f.w
            continue
        c = checks.get(at)
        if c:
            regs = creg[(c.w, c.poly)]
            if (not lsb) != (c.order in (1, 2)):
                regs = regs[::-1]
            turn = turned(c, lsb)
            left = c.w
            if c.w > 16:
                # the remainder runs on while its first half goes out: in the order of the powers the
                # second half has then moved into the first's place, in another order it is kept aside
                if c.order:
                    pre = pre + ["mov %s, %s" % (creg["hold"], regs[1])]
                    regs = [regs[0], creg["hold"]]
                else:
                    regs = [regs[0], regs[0]]
            for r in regs:
                w = Word()
                w.n, w.terms, w.const, w.rev, w.cost = min(16, left), {}, 0, False, 1
                w.check = ["mov r0, %s" % r] + turn + (["not r0"] if neg else [])
                w.pre, pre = pre, []
                out.append(w)
                left -= 16
            at += c.w
            continue
        to = min(m for m in marks if m > at)
        ws = split_words(exprs[at:to], lsb, mix)
        ws[0].pre, pre = pre, []
        out += ws
        at = to
    return out


def placed(v, w, lsb):
    """A remainder as its register (or pair) holds it: next bit to go out at
    bit 0 (low bit first) or at the top bit."""
    return rev_bits(v, w) if lsb else v << ((32 if w > 16 else 16) - w)


def turned(c, lsb):
    """What brings a half of the remainder into the order it is sent in."""
    if c.order == 0:
        return []
    if c.w > 16 and c.w != 32:
        raise Late("a remainder of %d bits in this order" % c.w)
    if c.order == 1:
        return ["swap r0"]
    if c.w <= 8:
        if c.w < 8:
            raise Late("a remainder of %d bits turned round" % c.w)
        return ["rev8 r0"] if lsb else ["swap r0", "rev8 r0", "swap r0"]
    if c.w not in (16, 32):
        raise Late("a remainder of %d bits turned round" % c.w)
    return ["rev8 r0", "swap r0", "rev8 r0"] + (["swap r0"] if c.order == 3 else [])


def pin_shows(cell):
    """The constant to add to the first pin's level at the end of a bit to
    have the bit, or None where the level does not tell."""
    if getattr(cell, "events", False):
        return None
    c, m = cell.rule[(cell.P - 1, 0)]
    return c if m else None


def check_steps(creg, body, lsb, neg, spare=None):
    """The remainders' step for the bit just sent. In C is the bit as it was
    shifted out (complemented if neg), or in r2 where the bit's own code
    keeps it there."""
    creg = dict((k, v) for k, v in creg.items() if k != "hold")
    if not creg:
        return []
    inr2 = any(x.startswith("rcl r2") for x in body)
    flips = (sum(1 for x in body if x == "not r2") + (1 if neg else 0)) & 1
    out = []
    if len(creg) == 1 and list(creg)[0][0] == 1 and not inr2 and lsb:
        r = list(creg.values())[0][0]
        return ["bc%s K1" % ("s" if flips else "c"), "xori %s, 1" % r, "K1:"]
    if not inr2:
        out.append("rcl r2")
    if flips:
        out.append("not r2")
    if isinstance(spare, str):
        out.append("mov %s, r2" % spare)
    n = 0
    for (w, poly), regs in sorted(creg.items()):
        n += 1
        if n > 1 and isinstance(spare, str):
            out.append("mov r2, %s" % spare)
        elif n > 1:
            # the pin shows the bit as shifted out (complemented by the cell or not); neg undoes the payload's own
            out += [spare[0]] + (["not r2"] if (spare[1] + (1 if neg else 0)) & 1 else [])
        lab = "K%d" % n
        r, hi = regs[0], regs[-1]
        if w == 1:
            if not lsb:
                raise Late("a parity bit is kept low bit first")
            out.append("xor %s, r2" % r)
            continue
        if lsb:
            if w > 16:
                out += ["shr %s" % hi, "rcr %s" % r, "bcc %sa" % lab, "xori r2, 1", "%sa:" % lab]
            else:
                out += ["xor r2, %s" % r, "shr %s" % r]
        else:
            out += ["shl %s" % r] + (["rcl %s" % hi] if w > 16 else []) + ["bcc %sa" % lab, "xori r2, 1", "%sa:" % lab]
        out += ["shr r2", "bcc %s" % lab]
        g = placed(poly, w, lsb)
        for reg, x in zip(regs, (g & 0xFFFF, g >> 16)):
            if x:
                out += ["xori %s, %d" % (reg, x)] if x < 256 else ["ldw r2, %d" % x, "xor %s, r2" % reg]
        out.append("%s:" % lab)
    return out


def parity_step(body):
    """The bit just sent goes into the parity in r4: it is still in C, or in
    r2 where the bit's code complements it."""
    if any("K1" in x for x in body):
        # r2 is used by the remainders' step: the bit is in r0's place no more
        raise Late("a parity in every frame and a check over the message, in one bit")
    if not any(x.startswith("rcl r2") for x in body):
        return ["bcc S2", "xori r4, 1", "S2:"]
    return (["not r2"] if sum(1 for x in body if x == "not r2") & 1 else []) + ["xor r4, r2"]


def after_cells(ch, p, m, full):
    """The pins' levels after a stretch of cells: unknown (a cell ends at a
    level the data may pick), so the next constant chip writes every pin."""
    return [None] * len(ch.init)


_DELAYS = [0]
DEBUG = "--debug" in sys.argv


def delay(n):
    """n slots of waiting."""
    out = []
    if n > 1300:
        _DELAYS[0] += 1
        k = min(n // 256, 65535)
        lab = "D%d" % _DELAYS[0]
        if k * 257 + 2 > n:
            k = (n - 2) // 257
        out += (["ldi r2, %d" % k] if k < 256 else ["ldw r2, %d" % k]) + ["%s:" % lab, "delay 255", "djnz r2, %s" % lab]
        n -= 257 * k + (1 if k < 256 else 2)
    while n > 0:
        if n == 1:
            out.append("nop")
            n = 0
        else:
            m = min(n, 256)
            out.append("delay %d" % (m - 1))
            n -= m
    return out


# ---------------------------------------------------------------- check against the recordings

def run(case, words, r, extra=0):
    inbox = [b for m in r.msgs for b in m]
    horizon = r.end + 4096 + extra
    return k1.pad_edges(k1.simulate(words, inbox, horizon), case["pads"], horizon)


def first(edges, skip=0):
    ts = sorted(t for e in edges for t, _ in e)
    return ts[skip] if len(ts) > skip else None


SHORT = 12          # slots by which the pause between two messages may be longer than the device's


def by_message(case, words, r, sim, limit):
    """A recording of several messages against a program that takes a little
    longer between them: each message is compared from its own first change."""
    a, b = [sorted((t, ch, v) for ch, e in enumerate(x) for t, v in e) for x in (r.edges, sim)]
    at, prev = 0, None
    worst = 0
    for m in range(1, len(r.msgs) + 1):
        x = k1.Rec()
        x.msgs, x.end = r.msgs[:m], r.end + 2 * SHORT * m
        to = len(a) if m == len(r.msgs) else sum(len(e) for e in run(case, words, x))
        p, q = a[at:to], b[at:to]
        if len(q) < len(p) or not p:
            return False, 0, "the program makes %d changes where %d were recorded" % (len(q), len(p))
        off = q[0][0] - p[0][0]
        if prev is not None and not -limit <= off - prev <= 2 * SHORT:
            return False, abs(off - prev), "a message begins %d cycles away" % (off - prev)
        for c in range(len(r.edges)):
            pc, qc = [y for y in p if y[1] == c], [y for y in q if y[1] == c]
            if [y[2] for y in pc] != [y[2] for y in qc]:
                return False, 0, "the changes of a message differ"
            worst = max([worst] + [abs(y[0] - x[0] - off) for x, y in zip(pc, qc)])
        prev, at = off, to
    return worst <= limit, worst, "the program's changes are up to %d cycles away" % worst


def check_all(case, words, recs, limit, skip=0, short=False):
    """Every recording against the program, from the first change on."""
    worst = 0
    for r in recs:
        tick()
        sim = run(case, words, r)
        # a program that starts later than the device also ends later
        late = max(0, (first(sim) or 0) - (first(r.edges) or 0))
        ok, w, why = k1.compare(r, sim, 64 + late, 0, 0, True)
        if short and len(r.msgs) > 1:
            ok, w, why = by_message(case, words, r, run(case, words, r, 2 * SHORT * len(r.msgs)), limit)
        if not ok:
            return False, w, "message %s: %s" % (" ".join(bytes(m).hex() for m in r.msgs), why)
        worst = max(worst, w)
        if worst > limit:
            return False, worst, "message %s: the program's changes are up to %d cycles away" % (
                " ".join(bytes(m).hex() for m in r.msgs), worst)
    return True, worst, ""


class Slow(k1.Late):
    """The program needs more time than the device takes."""


def build(case, make, singles, multis, log, limit, skip=0):
    """The program with its pauses set; written tighter around the messages
    where the device leaves no time for the usual way."""
    for tight in (dict(), dict(gap_ticks=1), dict(gap_ticks=0, quick=True)):
        try:
            return build_as(case, lambda a, b: make(a, b, **tight), singles, multis, log, limit, skip, "quick" in tight)
        except Slow as e:
            err = e
    raise err


def build_as(case, make, singles, multis, log, limit, skip=0, last=False):
    """Set the two pauses by measuring, then hold the program against every
    recording. make(pad_start, pad_gap) gives the text."""
    recs = singles + multis

    def words_of(text):
        w = k1.assemble(text, case["clk"])
        if len(w) > MAX_WORDS:
            raise Late("the program has %d words, the tile holds %d" % (len(w), MAX_WORDS))
        return w

    ps, pg, short = 0, 0, False
    text = make(0, 0)
    words = words_of(text)
    r = singles[0]
    sim = run(case, words, r)
    f = first(sim, skip)
    if f is None:
        raise Late("the program makes no change")
    want = first(r.edges, skip)
    if skip:
        # from the last of the changes made once to the message's first
        ps = ((want - first(r.edges)) - (f - first(sim))) // 2
        if ps < 0:
            raise Slow("the program needs %d slots more before the first message than the device" % -ps)
        text = make(ps, 0)
        words = words_of(text)
    else:
        ps = max(0, (want - f) // 2)
    ok, w, why = check_all(case, words, singles[:3], limit)
    if not ok:
        raise Late(why)
    if multis:
        text = make(ps, 0)
        words = words_of(text)
        m = multis[0]
        sim = run(case, words, m)
        a = sorted(t for e in m.edges for t, _ in e)
        b = sorted(t for e in sim for t, _ in e)
        one = expected_changes(case, words, m)
        if len(b) > one and len(a) > one:
            pg = ((a[one] - a[0]) - (b[one] - b[0])) // 2
            if -SHORT <= pg < 0 and last:
                short, pg = True, 0
            if pg < 0:
                raise Slow("the program needs %d slots more between messages than the device" % -pg)
    text = make(ps, pg)
    words = words_of(text)
    ok, w, why = check_all(case, words, recs, limit, short=short)
    if not ok:
        raise Late(why)
    return text, words, w, dict(start=ps, gap=pg)


def expected_changes(case, words, m):
    """How many changes the first message of a run makes."""
    x = k1.Rec()
    x.msgs, x.end = m.msgs[:1], m.end
    return sum(len(e) for e in run(case, words, x))


# ---------------------------------------------------------------- the readings

def learn_chips(case, log):
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    if len(singles) < 3:
        raise Decline("too few recordings of one message")
    aff = k1.Affine([r.msgs[0] for r in singles])
    errors = []
    for skip, ahead in [(s, 0) for s in range(0, common_start(singles) + 1)] + ([(0, 1), (0, 2)] if len(case["pads"]) > 1 else []):
        try:
            return learn_chips_from(case, singles, multis, aff, skip, log, ahead=ahead)
        except Decline as e:
            log("the first %d changes made once: %s" % (skip, e) if skip else str(e))
            errors.append(str(e))
    raise Decline(max(errors, key=len))


def common_start(singles, most=4):
    """How many changes at the start are the same in every recording, at the
    same distance from the first."""
    seqs = [k1.merged(r) for r in singles]
    n = 0
    while n < most and all(len(s) > n + 1 and (s[n][0] - s[0][0], s[n][1:]) == (seqs[0][n][0] - seqs[0][0][0], seqs[0][n][1:]) for s in seqs):
        n += 1
    return n


def learn_events(case, log):
    """The same machinery over events in the place of chips."""
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    if len(singles) < 3:
        raise Decline("too few recordings of one message")
    cars = dict((c, x) for c in range(len(case["pads"])) for x in [carrier(singles, c)] if x)
    errors = []
    for skip in range(0, common_start(singles) + 1):
        for use, endless in ([(cars, False), (cars, True), ({}, False)] if cars else [({}, False)]):
            try:
                ch = to_events(case, singles, multis, skip, use, endless)
                aff = k1.Affine(ch.msgs)
                log("events: %d, on a tick of %d cycles%s, %d recordings" % (
                    ch.n, ch.T, "".join(", a carrier of %.1f cycles on %s" % (x[2], pin_name(case["pads"][c])) for c, x in use.items()), len(singles)))
                return learn_chips_from(case, singles, multis, aff, skip, log, ch)
            except Decline as e:
                log("the first %d changes made once: %s" % (skip, e) if skip else str(e))
                errors.append(str(e))
    raise Decline(errors[0])


def learn_chips_from(case, singles, multis, aff, skip, log, ch=None, ahead=0):
    R = aff.R
    full = (1 << R) - 1
    if ch is None:
        ch = to_chips(case, singles, skip, ahead)
        log("chips: %d of %s cycles, %d recordings" % (ch.n, " or ".join(str(d * ch.T) for d in sorted(set(ch.D))[:5]), R))
        cells = find_cells(ch.W, R, ch.D)
    else:
        if not ch.W:
            raise Decline("nothing in the wave depends on the message")
        cells = find_cells(ch.W, R, ch.D, can=lambda cell, nch: cell.k == 1)
        for x in cells:
            x[4].events = True
    errors, plans = [], []
    ch.full = full
    for _, P, s, j, cell, least in [x + (w,) for x in cells[:24] for w in (3, 2)]:
        name = "%d cells of %d %s with %d bits from %s %d on%s" % (j, P, "events" if ch.events else "chips", cell.k, "event" if ch.events else "chip", s, "" if least == 3 else ", sums of two bits as checks")
        try:
            p = reading(case, ch, singles, aff, cell, s, lambda x: None, least)
            if least == 2 and not any(c.w == 1 or c.w > 1 for c in p.checks if k1.weight(p.exprs[c.at] or 6) == 2):
                continue                    # the same reading again
            unexplained(p)
        except (Decline, Late) as e:
            log("%s: %s" % (name, e))
            errors.append(str(e))
            continue
        plans.append((p, ch, name))
        was = None if ch.events else may_skip(ch, p, full)
        if was is not None:
            q = copy.copy(p)
            q.skips = was or -1
            plans.append((q, ch, name + ", ended early without the last pulse"))
    return smallest(case, plans, singles, multis, log, errors)


CLOSE, MORE = 2, 12 # see smallest
FAST = 100          # cycles in a bit's shortest step below which the other kind of program is tried too


def smallest(case, plans, singles, multis, log, errors):
    """The smallest program of any of the readings that reproduces every
    recording. If it is more than CLOSE cycles off somewhere, up to MORE
    others are tried and the closest is taken: two readings may explain the
    same recordings, and the wrong one shows in its timing first."""
    todo, best, tried = [], None, 0
    for p, ch, name in plans:
        full = ch.full
        for how in [(l, g, m) for m in (False, True) for g in (False, True) for l in (True, False)]:
            tick()
            say = "%s, %s bit first%s%s" % (name, "low" if how[0] else "high", ", complemented" if how[1] else "",
                                            ", words of several bytes" if how[2] else "")
            try:
                size = words_in(program(case, ch, p, how, full))
                if size > MAX_WORDS:
                    raise Late("the program has %d words, the tile holds %d" % (size, MAX_WORDS))
                todo.append((size, len(todo), say, p, ch, how, program))
            except Late as e:
                log("%s: %s" % (say, e))
                errors.append(str(e))
            if how[2] and ch.T * ch.E < FAST:
                try:
                    size = words_in(program_ahead(case, ch, p, how, full))
                    if size <= MAX_WORDS:
                        todo.append((size + MAX_WORDS, len(todo), say + ", worked out ahead", p, ch, how, program_ahead))
                except Late as e:
                    log("%s, worked out ahead: %s" % (say, e))
    todo.sort(key=lambda x: x[:2])          # the smallest program that reproduces every recording is taken
    for size, _, name, p, ch, how, write in todo[:20] + [x for x in todo[20:] if x[0] > MAX_WORDS][:12]:
        if best and tried >= MORE:
            break
        tried += best is not None
        try:
            tick()
            text, words, worst, notes = build(
                case, lambda ps, pg, **kw: write(case, ch, p, how, ch.full, ps, pg, **kw), singles, multis, log,
                                             3 + ch.tol + (2 if len(case["pads"]) > 1 and ch.T * ch.E >= 60 else 0), len(ch.pre))
        except (Late, Decline) as e:
            if best:
                continue
            if not isinstance(e, Late):
                raise
            log("%s: %d words, %s" % (name, size, e))
            errors.append(str(e))
            if DEBUG:
                print(write(case, ch, p, how, ch.full))
            continue
        log("%s: %d words, reproduces the recordings (worst %d)" % (name, len(words), worst))
        if best and worst >= best["worst"]:
            continue
        for c in p.checks:
            log("payload bits %d to %d are a check over the bits from %d on: %s" % (c.at, c.at + c.w - 1, c.a, check_name(c)))
        best = dict(text=text, words=len(words), worst=worst, notes=notes, plan=p, chips=ch, how=how, name=name)
        if worst <= CLOSE:
            break
    if best is None:
        raise Decline("; ".join(sorted(set(errors), key=errors.index)[:4]) or "no cell fits the chips")
    best["description"] = describe_chips(case, best)
    return best


def bit_name(e, nbytes=None):
    if e == 0 or e == 1:
        return str(e)
    ks = [k for k in range(e.bit_length() - 1) if (e >> (k + 1)) & 1]
    return ("not " if e & 1 else "") + " xor ".join(
        ("bit %d of the count of messages sent" % (k & 7)) if k >> 3 == nbytes else "byte %d bit %d" % (k >> 3, k & 7) for k in ks)


def describe_chips(case, best):
    p, ch = best["plan"], best["chips"]
    out = ["# What was learned", "",
           "A row of %d events on a tick of %d cycles at %d Hz, on %s: a bit sets the length of a pause or a burst." % (
               ch.n, ch.T, case["clk"], ", ".join(pin_name(x) for x in case["pads"])) if ch.events else
           "A wave in steps of %s at %d Hz, on %s." % (
               " or ".join("%d cycles (%s)" % (d * ch.T, k1.fmt_time(d * ch.T, case["clk"])) for d in sorted(set(ch.D))[:5]), case["clk"], ", ".join(pin_name(x) for x in case["pads"])), "",
           "Read as %s." % best["name"], ""]
    if getattr(p, "stuff", None):
        out += ["Bits are put in that carry nothing: %s." % p.stuff, ""]
    if p.frame:
        out += ["Every %d bits are framed: before them %s, after them %s." % (
            p.frame[1], p.frame[0] or "nothing",
            ["parity (%s)" % ("odd" if x[1] else "even") if isinstance(x, tuple) else x for x in p.frame[2]] or "nothing"), ""]
    out += ["The payload bits, in the order sent:", ""]
    out += ["- %d: %s" % (i, bit_name(e, case["nbytes"])) for i, e in enumerate(p.exprs) if not any(f.at <= i < f.at + f.w for f in p.sums)]
    out += ["- bits %d to %d are %s; bit %d of it goes out first" % (f.at, f.at + f.w - 1, f, f.order[0]) for f in p.sums]
    out += ["- bits %d to %d are a check over the bits from %d on: %s" % (c.at, c.at + c.w - 1, c.a, check_name(c)) for c in p.checks]
    out += ["", "The program has %d words and reproduces every recording within %d cycles." % (best["words"], best["worst"]), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- signs looked up in a table

def groups(row, idle, g):
    """A row of levels cut at every rest of g chips or more: ([group of
    levels], [chips of rest after each])."""
    out, rests = [], []
    cur, run = [], 0
    for x in row:
        if x == idle:
            run += 1
            continue
        if run:
            if run >= g and cur:
                out.append(tuple(cur))
                rests.append(run)
                cur = []
            else:
                cur += [idle] * run
            run = 0
        cur.append(x)
    return out + [tuple(cur)], rests


def runs(x):
    """[(level, length)] of a row of levels."""
    out = []
    for v in x:
        if out and out[-1][0] == v:
            out[-1][1] += 1
        else:
            out.append([v, 1])
    return [tuple(r) for r in out]


def learn_table(case, log):
    """Signs of any length, each the image of one byte of the message, with
    rests between them that are longer than any within a sign."""
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    if len(singles) < 3 or len(case["pads"]) != 1:
        raise Decline("signs from a table on one line only")
    errors = []
    for skip in range(0, common_start(singles) + 1):
        try:
            T, tol, late, rows = levels(case, singles, skip)
            idle = rows[0][-1]
            if any(r[-1] != idle or r[0] == idle for r in rows):
                raise Decline("the line does not come back to the level it began at")
            longest = max(n for r in rows for v, n in runs(r[:-1]) if v == idle)
            for g in range(2, longest + 1):
                try:
                    t = table_plan(case, singles, rows, idle, g)
                except Decline as e:
                    errors.append(str(e))
                    continue
                t["T"], t["pre"], t["start"] = T, k1.merged(singles[0])[:skip], list(singles[0].init)
                log("%d signs apart by rests of %d chips of %d cycles; a table of %d signs" % (len(t["row"]), g, T, len(t["table"])))
                try:
                    text, words, worst, _ = build(case, lambda a, b, **kw: table_program(case, t, a, b, **kw), singles, multis, log, 3 + 2 * tol, skip)
                except Late as e:
                    errors.append(str(e))
                    log(str(e))
                    continue
                return dict(text=text, words=len(words), worst=worst, description=table_text(case, t, len(words), worst))
        except Decline as e:
            errors.append(str(e))
    raise Decline(max(errors, key=len))


def table_plan(case, singles, rows, idle, g):
    got = [groups(r[:-1], idle, g) for r in rows]
    n = len(got[0][0])
    if any(len(x) != n for x, _ in got) or n < 2:
        raise Decline("not the same number of signs in every recording")
    if any(r != got[0][1] for _, r in got):
        raise Decline("the rests between the signs are not the same in every recording")
    table = {}
    row = []
    for k in range(n):
        have = [x[k] for x, _ in got]
        used = [x[1] for x in row if x[0] == "byte"]
        for i in range(case["nbytes"]):
            m = {}
            if i in used or (used and i < used[-1]) or not all(m.setdefault(r.msgs[0][i], h) == h for r, h in zip(singles, have)):
                continue
            if len(m) < 2 or len(set(have)) < 2 or any(table.get(v, h) != h for v, h in m.items()):
                continue
            table.update(m)
            row.append(("byte", i))
            break
        else:
            if len(set(have)) > 1:
                raise Decline("sign %d is no image of one byte" % k)
            row.append(("same", have[0]))
    if not table:
        raise Decline("no sign depends on the message")
    # a sign as a row of bits: marks of two lengths with one rest between them, or its chips
    marks = sorted(set(n for x in table.values() for v, n in runs(x) if v != idle))
    rests = set(n for x in table.values() for v, n in runs(x) if v == idle)
    if len(marks) <= 2 and len(rests) <= 1 and max(len(runs(x)) for x in table.values()) <= 29:
        code = dict((v, [marks.index(n) for l, n in runs(x) if l != idle]) for v, x in table.items())
        how = ("marks", marks[0], marks[-1], (list(rests) + [1])[0])
    elif max(len(x) for x in table.values()) <= 15:
        code = dict((v, [1 if l != idle else 0 for l in x]) for v, x in table.items())
        how = ("chips",)
    else:
        raise Decline("signs too long for a table")
    return dict(row=row, rests=got[0][1], table=table, code=code, how=how, idle=idle)


def table_program(case, t, pad_start=0, pad_gap=0, gap_ticks=8, quick=False):
    pin = pin_name(case["pads"][0])
    idle = t["idle"]
    on, off = ("clr", "set") if idle else ("set", "clr")
    lvl = t["start"][0]
    init = []
    if case["pads"][0] < 8:
        init += ["%s %s" % ("set" if lvl else "clr", pin), "oen %s" % pin]
    at = None
    for x, _, v in t["pre"]:
        init += delay((x - at) // 2 - 1 if at is not None else min(400, x // 2 - 1 - len(init))) + ["%s %s" % ("set" if v else "clr", pin)]
        at = x if at is None else at + 2 * max(1, (x - at) // 2)
    how = t["how"]
    inner = how[3] if how[0] == "marks" else 0
    script = []
    popped = 0
    for k, (kind, x) in enumerate(t["row"]):
        rest = t["rests"][k - 1] if k else 1        # the first one starts on a tick too, however long its look-up
        w = wait(rest, True)
        if kind == "byte":
            item = []
            while popped <= x:
                item.append("pop r0" if popped == x else "pop r2")
                popped += 1
            # the rest a sign ends with is part of the next one's
            before = t["row"][k - 1][0] == "byte" if k else False
            script.append("\n".join(item + ["call look"] + (wait(rest - inner, True) if before else w) + ["call send"]))
        else:
            before = t["row"][k - 1][0] == "byte" if k else False
            item = wait(rest - inner, True) if before else w
            for i, (v, n) in enumerate(runs(x)):
                item += ["nop"] * 3 + ["%s %s" % (off if v == idle else on, pin)] + wait(n)
            script.append("\n".join(item + ["nop"] * 3 + ["%s %s" % (off, pin)]))
    script += ["pop r2"] * (case["nbytes"] - popped)
    script = fold(script, ["r7", "r6", "r5"])
    code = dict((v, 1 << len(b) | sum(x << i for i, x in enumerate(b))) for v, b in t["code"].items())
    lo, hi = min(code), max(code)
    wide = 3 if max(code.values()) > 255 else 2
    dense = (hi - lo + 1) * wide + 6 <= sum(6 if c > 255 else 5 for c in code.values())
    look = ["look:"]
    if dense:
        look += ["ldw r2, TAB - %d" % (wide * lo)] + ["add r2, r0"] * wide + ["jmpr r2", "TAB:"]
        for v in range(lo, hi + 1):
            c = code.get(v, 1)
            look += [("ldw r0, %d" if wide == 3 else "ldi r0, %d") % c, "ret"]
    else:
        for i, v in enumerate(sorted(code)):
            look += ["cmpi r0, %d" % v, "bne @>V", ("ldw r0, %d" if code[v] > 255 else "ldi r0, %d") % code[v], "ret", "@V:"]
        look += ["ldi r0, 1", "ret"]
    if how[0] == "marks":
        _, a, b, c = how
        send = ["send:", "shr r0", "beq @>E", "%s %s" % (on, pin)] + (["bcc @>S"] + wait(b - a) + ["@S:"] if b > a else []) + wait(a)
        send += ["nop"] * 3 + ["%s %s" % (off, pin)] + wait(c) + ["bra send", "@E:", "ret"]       # as long after its tick as a mark begins
    else:
        send = ["send:", "shr r0", "beq @>E", "wrc %s" % pin if not idle else "bcs @>H"]
        if idle:
            send += ["set %s" % pin, "bra @>G", "@H:", "clr %s" % pin, "@G:"]
        send += ["waitd 1", "bra send", "@E:", "%s %s" % (off, pin), "ret"]
    lines = ["; written by keyerlearn2.py from recordings; clock %d Hz" % case["clk"]] + init + delay(pad_start)
    lines += ["main:", "bfe main", "ldw r2, %d" % t["T"], "sett r2"] + [y for x in script for y in x.split("\n")]
    lines += wait(gap_ticks, True) + delay(pad_gap) + ["jmp main"] + send + look
    return "\n".join(x if x.endswith(":") else "        " + x for x in number_labels(lines)) + "\n"


def table_text(case, t, words, worst):
    out = ["# What was learned", "", "Signs on %s in steps of %s, each the image of one byte of the message; the message's bytes in the order sent: %s." % (
        pin_name(case["pads"][0]), k1.fmt_time(t["T"], case["clk"]), ", ".join("byte %d" % x if k == "byte" else "a sign that is always the same" for k, x in t["row"])), "",
        "The signs that were heard (1 is the level away from rest, one digit a step); a byte that was never heard is sent as nothing:", ""]
    out += ["- %d: %s" % (v, "".join("1" if x != t["idle"] else "0" for x in t["table"][v])) for v in sorted(t["table"])]
    return "\n".join(out + ["", "The program has %d words and reproduces every recording within %d cycles." % (words, worst), ""])


# ---------------------------------------------------------------- a byte as a number of steps

COUNTS = [("a signed number (two's complement)", lambda v: v - 256 if v > 127 else v),
          ("a signed number (bit 7 is the sign)", lambda v: 128 - v if v > 127 else v),
          ("a number", lambda v: v)]
RING = [(0, 0), (1, 0), (1, 1), (0, 1)]         # two lines that change in turn


def learn_steps(case, log):
    """Bytes that say how often something is done: pulses on one line, or
    steps forward and back on two lines that change in turn."""
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    nch = len(case["pads"])
    if len(singles) < 3 or nch > 2:
        raise Decline("steps on one line or two only")
    errors = []
    rows = [k1.merged(r) for r in singles]
    for what, f in COUNTS:
        for back in (0, 1) if nch == 2 else (0,):
            tick()
            try:
                t = steps_plan(case, singles, rows, f, back)
            except Decline as e:
                errors.append(str(e))
                continue
            t["what"], t["count"], t["back"] = what, [x[0] for x in COUNTS].index(what), back
            log("each byte is %s of %s, ticks of %d cycles" % (what, "steps" if nch == 2 else "pulses", t["T"]))
            try:
                text, words, worst, _ = build(case, lambda a, b, **kw: steps_program(case, t, a, b, **kw), singles, multis, log, 5, 0)
            except Late as e:
                errors.append(str(e))
                log(str(e))
                continue
            how = ("Steps on %s and %s, which change in turn" if nch == 2 else "Pulses on %s") % tuple(pin_name(x) for x in case["pads"])
            text2 = ["# What was learned", "", "%s, in ticks of %s. Each byte of the message, in order, is %s of them%s." % (
                how, k1.fmt_time(t["T"], case["clk"]), what, "" if nch == 1 else "; a positive one lets %s lead" % pin_name(case["pads"][back])), "",
                "The program has %d words and reproduces every recording within %d cycles." % (len(words), worst), ""]
            return dict(text=text, words=len(words), worst=worst, description="\n".join(text2))
    raise Decline(max(errors, key=len))


def steps_plan(case, singles, rows, f, back):
    """Every recording explained by the counts, and the time of one step."""
    nch = len(case["pads"])
    per = 1 if nch == 2 else 2                  # changes a step
    ups, downs, rests = [], [], []
    at = tuple(singles[0].init)
    if nch == 2 and at not in RING:
        raise Decline("not two lines")
    for r, row in zip(singles, rows):
        counts = [f(v) for v in r.msgs[0]]
        if nch == 1 and min(counts) < 0:
            raise Decline("a line cannot step back")
        if len(row) != per * sum(abs(c) for c in counts):
            raise Decline("the number of changes is not the sum of the bytes")
        i, pos = 0, RING.index(at) if nch == 2 else 0
        for c in counts:
            for j in range(abs(c)):
                if nch == 2:
                    was, pos = pos, (pos + (1 if (c > 0) != bool(back) else -1)) % 4
                    if row[i][2] != RING[pos][row[i][1]] or RING[was][row[i][1]] == row[i][2]:
                        raise Decline("the lines do not step as the bytes say")
                else:
                    ups.append(row[i + 1][0] - row[i][0])
                if i + per < len(row):
                    (downs if j + 1 < abs(c) else rests).append(row[i + per][0] - row[i + per - 1][0])
                i += per
    if not downs or not rests:
        raise Decline("too few steps")
    med = [sorted(x)[len(x) // 2] if x else 0 for x in (ups, downs, rests)]
    if any(abs(v - m) > 5 for x, m in zip((ups, downs, rests), med) for v in x):
        raise Decline("the steps do not follow one another at one pace")
    base = min(m for m in med if m)
    for q in range(1, 9):
        T = 2 * int(round(base / 2.0 / q))
        n = [int(round(m / float(T))) for m in med]
        if T >= 40 and all(abs(m - k * T) <= 3 for m, k in zip(med, n)):
            return dict(T=T, up=n[0], down=n[1], rest=n[2], init=at)
    raise Decline("no tick for the steps")


def steps_program(case, t, pad_start=0, pad_gap=0, gap_ticks=8, quick=False):
    pins = [pin_name(x) for x in case["pads"]]
    init, out = [], []
    for x, v in zip(case["pads"], t["init"]):
        if x < 8 or v:
            init.append("%s %s" % ("set" if v else "clr", pin_name(x)))
        if x < 8:
            init.append("oen %s" % pin_name(x))
    lines = ["; written by keyerlearn2.py from recordings; clock %d Hz" % case["clk"]] + init
    two = len(pins) == 2
    if two:
        lines += ["ldi r4, %d" % t["init"][0], "ldi r5, %d" % t["init"][1]]
    lines += delay(pad_start) + ["main:", "bfe main", "ldw r2, %d" % t["T"], "sett r2", "ldi r7, %d" % case["nbytes"]]
    body = ["next:", "pop r0"]
    if t["count"] < 2:                          # the size in r0, the direction in r6
        body += ["ldi r6, %d" % t["back"], "cmpi r0, 128", "bcs plus", "xori r6, 1"]
        body += ["neg r0", "andi r0, 255"] if t["count"] == 0 else ["andi r0, 127"]
        body += ["plus:"]
    elif two:
        body += ["ldi r6, %d" % t["back"]]
    body += ["cmpi r0, 0", "beq none"]
    if two:
        body += ["step:", "cmpi r6, 0", "bne minus",
                 "mov r2, r5", "not r2", "mov r5, r4", "mov r4, r2", "bra put",
                 "minus:", "mov r2, r4", "not r2", "mov r4, r5", "mov r5, r2", "put:"]
        body += wait(t["down"]) + ["outr %s, r4" % pins[0], "outr %s, r5" % pins[1], "djnz r0, step"] + wait(t["rest"] - t["down"])
    else:
        on, off = ("clr", "set") if t["init"][0] else ("set", "clr")
        body += ["step:"] + wait(t["down"]) + ["%s %s" % (on, pins[0])] + wait(t["up"]) + ["%s %s" % (off, pins[0]), "djnz r0, step"] + wait(t["rest"] - t["down"])
    body += ["none:", "djnz r7, next"]
    if k1.count_words("\n".join(body)) > 15:
        body[-1:] = ["dec r7", "bne next"]
    lines += body + wait(gap_ticks) + delay(pad_gap) + ["jmp main"]
    return "\n".join(x if x.endswith(":") else "        " + x for x in lines) + "\n"


# ---------------------------------------------------------------- characters with a pause that depends on them

def ones(v):
    return bin(v).count("1")


def learn_paced(case, log):
    """Characters of eight bits, each with a start bit, on one line; the
    pause before a character grows or shrinks with each one bit in it, as a
    sender does whose loop takes a branch for a one."""
    recs = case["recs"]
    singles = [r for r in recs if len(r.msgs) == 1 and r.complete]
    multis = [r for r in recs if len(r.msgs) > 1 and r.complete]
    if len(singles) < 3 or len(case["pads"]) != 1 or case["nbytes"] < 2:
        raise Decline("characters on one line only")
    rows = [k1.merged(r) for r in singles]
    idle = rows[0][-1][2] if rows[0] else 0
    once = singles[0].init[0] != idle           # the line goes to its rest level once, at the start
    rows = [r[1:] if once else r for r in rows]
    if any(len(r) < 2 or r[-1][2] != idle for r in rows):
        raise Decline("the line does not come back to rest")
    short = min(b[0] - a[0] for r in rows for a, b in zip(r, r[1:]))
    errors = []
    for T in range(max(LEAST, short - 6) // 2 * 2, short + 8, 2):
        for lsb in (True, False):
            for parity in (None, 0, 1):
                tick()
                pauses = {}
                try:
                    for r, row in zip(singles, rows):
                        paced_row(r.msgs[0], row, idle, T, lsb, parity, pauses)
                    t = dict(T=T, lsb=lsb, parity=parity, idle=idle, d=pace(pauses))
                except Decline as e:
                    errors.append(str(e))
                    continue
                log("characters with bits of %d cycles; the pause before one is %d cycles longer for each one in it" % (T, t["d"]))
                try:
                    text, words, worst = paced_build(case, t, singles, multis, rows, int(once), log)
                except Late as e:
                    errors.append(str(e))
                    log(str(e))
                    continue
                out = ["# What was learned", "",
                       "Characters on %s, one for each byte of the message in order: a start bit, 8 bits, %s first%s, each %s long." % (
                           pin_name(case["pads"][0]), "low" if lsb else "high",
                           "" if parity is None else ", and %s parity" % ("odd" if parity else "even"), k1.fmt_time(T, case["clk"])),
                       "The pause before a character is %d cycles %s for each one bit in it." % (abs(t["d"]), "longer" if t["d"] > 0 else "shorter"), "",
                       "The program has %d words and reproduces every recording within %d cycles." % (len(words), worst), ""]
                return dict(text=text, words=len(words), worst=worst, description="\n".join(out))
    raise Decline(max(errors, key=len) if errors else "no bit length fits")


def paced_build(case, t, singles, multis, rows, once, log):
    """The program with the constant part of the pause found by measuring
    where the second character starts; a stop bit is waited out in full if
    there is time for the counting after it."""
    late = None
    for t["stop"] in (1, 0):
        add = 0
        for _ in range(4):
            got = run(case, k1.assemble(paced_program(case, t, max(0, add)), case["clk"]), singles[0])
            have = paced_starts([got[0][once:]], singles[0], rows[0], t)
            if not have:
                break
            add = max(0, add) + have // 2
            if add < 0:
                break
        try:
            if add < 0:
                raise Late("the program needs %d slots more between characters than the device" % -add)
            return build(case, lambda a, b, **kw: paced_program(case, t, add, a), singles, multis, log, 3, once)[:3]
        except Late as e:
            late = e
    raise late


def paced_bits(v, t):
    out = [0] + [(v >> (i if t["lsb"] else 7 - i)) & 1 for i in range(8)]
    return out + ([ones(v) & 1 ^ t["parity"]] if t["parity"] is not None else [])


def paced_row(msg, row, idle, T, lsb, parity, pauses):
    """One recording as characters: the pause before each one but the first
    goes into pauses[number of ones]."""
    t = dict(lsb=lsb, parity=parity)
    i, end = 0, None
    for v in msg:
        if i >= len(row) or row[i][2] == idle:
            raise Decline("the line is not the characters of the message")
        at = row[i][0]
        if end is not None:
            pauses.setdefault(ones(v), []).append(at - end)
        lvl = 1
        for k, b in enumerate(paced_bits(v, t)):
            if b != lvl:
                if i >= len(row) or abs(row[i][0] - at - k * T) > 3 or row[i][2] != (idle if b else 1 - idle):
                    raise Decline("the line is not the characters of the message")
                lvl = b
                i += 1
        end = at + (k + 1) * T
        if not lvl:
            if i >= len(row) or abs(row[i][0] - end) > 3:
                raise Decline("the line is not the characters of the message")
            i += 1
    if i != len(row):
        raise Decline("more changes than the message has characters for")


def pace(pauses):
    """Cycles a one bit adds to the pause."""
    if len(pauses) < 3:
        raise Decline("too few pauses to compare")
    if any(max(v) - min(v) > 4 for v in pauses.values()):
        raise Decline("the pause is not set by the number of ones")
    mean = dict((k, sum(v) / float(len(v))) for k, v in pauses.items())
    lo, hi = min(mean), max(mean)
    d = 2 * int(round((mean[hi] - mean[lo]) / (hi - lo) / 2.0))
    if d == 0 or abs(d) > 40 or any(abs(mean[lo] + d * (k - lo) - m) > 3 for k, m in mean.items()):
        raise Decline("the pause is not set by the number of ones")
    return d


def paced_starts(got, r, row, t):
    """How much later the recording's second character starts after its
    first than the program's does."""
    def start(edges):
        i, lvl = 0, 1
        for b in paced_bits(r.msgs[0][0], t) + [1]:
            if b != lvl:
                i, lvl = i + 1, b
        return edges[i][0] - edges[0][0] if i < len(edges) else None
    mine = start([(x[0],) for x in got[0]])
    return None if mine is None else start(row) - mine


def paced_program(case, t, add, pad_start=0):
    pin = pin_name(case["pads"][0])
    on, off = ("clr", "set") if t["idle"] else ("set", "clr")
    init = ["%s %s" % (off, pin)] if case["pads"][0] < 8 or t["idle"] else []
    init += ["oen %s" % pin] if case["pads"][0] < 8 else []
    n = abs(t["d"]) // 2
    lines = ["; written by keyerlearn2.py from recordings; clock %d Hz" % case["clk"]] + init + delay(pad_start)
    lines += ["main:", "pop r0", "mov r2, r0", "ldi r1, 8", "count:", "shr r2", "%s even" % ("bcc" if t["d"] > 0 else "bcs")]
    lines += delay(n) + ["even:", "djnz r1, count"] + delay(add)
    if t["parity"] is not None:
        lines += ["ldi r4, %d" % t["parity"]]
    if not t["lsb"]:
        lines += ["swap r0"]
    sh = "shr r0" if t["lsb"] else "shl r0"
    lines += ["ldw r2, %d" % t["T"], "sett r2", "nop", "%s %s" % (on, pin), "ldi r1, 8", "bit:", sh]
    if t["idle"]:
        lines += ["waitd 1", "wrc %s" % pin]
        lines += ["bcc zero", "xori r4, 1", "zero:"] if t["parity"] is not None else []
    else:
        lines += ["bcc zero"] + (["xori r4, 1"] if t["parity"] is not None else []) + ["waitd 1", "clr %s" % pin, "bra more", "zero:", "waitd 1", "set %s" % pin, "more:"]
    lines += ["djnz r1, bit"]
    if t["parity"] is not None:
        lines += ([] if t["idle"] else ["xori r4, 1"]) + ["waitd 1", "outr %s, r4" % pin]
    lines += ["waitd 1", "%s %s" % (off, pin)] + wait(t["stop"]) + ["jmp main"]
    return "\n".join(x if x.endswith(":") else "        " + x for x in lines) + "\n"


READINGS = [("chips", learn_chips), ("events", learn_events), ("stuffed", learn_stuffed), ("table", learn_table), ("steps", learn_steps), ("paced", learn_paced)]


def mixed_messages(case, n, seed=1):
    """Messages put together from the values each byte had in the
    recordings."""
    import random
    rng = random.Random(seed)
    msgs = [m for r in case["recs"] for m in r.msgs]
    return [[rng.choice(msgs)[i] for i in range(case["nbytes"])] for _ in range(n)]


def differ(case, one, two, n=24):
    """How many of n messages that were not recorded two programs send
    differently."""
    end = max(r.end for r in case["recs"] if len(r.msgs) == 1)
    a, b = k1.assemble(one, case["clk"]), k1.assemble(two, case["clk"])
    bad = 0
    for m in mixed_messages(case, n):
        r = k1.Rec()
        r.msgs, r.end, r.init, r.complete = [m], end, case["recs"][0].init, True
        r.edges = run(case, a, r)
        ts = [t for e in r.edges for t, _ in e]
        r.end = max(ts) if ts else end
        ok, w, _ = k1.compare(r, run(case, b, r), 4096, 0, 0, True)
        bad += not ok or w > 40
    return bad


SECOND = 150.0          # seconds for the second look


def second_look(case, first, log):
    """The first learner's program reproduces the recordings; so may one of
    the first reading here. Where the two would send other messages
    differently at most one of them is right, and the recordings do not say
    which. The shorter program is the simpler account of them and is taken."""
    global BUDGET2
    _T0[0] = time.time()
    keep, BUDGET2 = BUDGET2, SECOND
    try:
        r = learn_chips(case, log)
        n = differ(case, first, r["text"])
    except Exception as e:
        log("no second reading: %s" % str(e)[:200])
        return None
    finally:
        BUDGET2 = keep
    size = len(k1.assemble(first, case["clk"]))
    log("a second reading of %d words; the first learner's has %d; they send %d of 24 other messages differently" % (r["words"], size, n))
    return r if n and r["words"] < size else None


def learn(case, log, only_new=False):
    """(text, description, by, how)."""
    why = ""
    if not only_new:
        try:
            k1._T0[0] = time.time()
            res = k1.learn(case, log)
            r = second_look(case, res["text"], log)
            if r:
                return r["text"], r["description"], "chips"
            return res["text"], k1.describe(case, res), "first learner"
        except Decline as e:
            why = k1.with_absent(case, str(e))
            log("the first learner declined: %s" % why)
        except Exception as e:
            why = "internal error: %s" % e
            log("the first learner failed: %s" % why)
    _T0[0] = time.time()
    reasons = []
    for name, f in READINGS:
        try:
            r = f(case, log)
            return r["text"], r["description"], name
        except Decline as e:
            reasons.append("%s: %s" % (name, e))
        except Exception as e:
            import traceback
            log(traceback.format_exc(limit=-4))
            reasons.append("%s: internal error %s: %s" % (name, type(e).__name__, e))
        log("reading %s" % reasons[-1])
    raise Decline(" || ".join(reasons + (["first learner: " + why] if why else [])))


def main(argv):
    only_new = "--only-new" in argv
    argv = [a for a in argv if a not in ("--only-new", "--debug")]
    if len(argv) != 3:
        sys.stderr.write("usage: keyerlearn2.py RECORDINGS.json OUTDIR [--only-new]\n")
        return 2
    out = argv[2]
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    logl = []

    def log(s):
        logl.append("[%6.1f s] %s" % (time.time() - t0, s))
        print(logl[-1])
        sys.stdout.flush()

    status, reason, desc, prog, by = "declined", "", "", None, ""
    try:
        prog, desc, by = learn(k1.load(argv[1]), log, only_new)
        status = "learned"
    except Decline as e:
        reason = str(e)
    except Exception:                           # never crash: an error is a decline with its text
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
        json.dump(dict(status=status, reason=reason, by=by), f)
    print("%s%s" % (status, (" by " + by) if by else (": " + reason) if reason else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
