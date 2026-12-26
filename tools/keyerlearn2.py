#!/usr/bin/env python3
"""keyerlearn2.py: the second learner (docs/LEARN2.md).

  python3 keyerlearn2.py RECORDINGS.json OUTDIR

The same task, input and output as keyerlearn.py. It runs that learner
first, unchanged, and takes its answer whenever it learns the format; only
a case it declines goes on to the readings of this file. So whatever the
first learner learns, this one learns with the same program.

What is new here, in the order it is tried (class by class, as the rounds
of docs/LEARN2.md added it):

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

It knows no protocol by name and reads nothing but its two arguments and
the chip's own tools.

SPDX-License-Identifier: Apache-2.0
"""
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
    """The wave on a grid: W[ch][i] is one int, bit r the level of channel
    ch in recording r during chip i. Chip i begins T * i cycles after the
    recording's first change; off[ch] is how late the channel is written."""


def to_chips(case, singles, skip=0):
    seqs = [k1.merged(r)[skip:] for r in singles]
    if any(not s for s in seqs):
        raise Decline("a recording shows no change")
    nch = len(case["pads"])
    t0 = [s[0][0] for s in seqs]
    # each channel on its own, from its own first change, gives the grid; its offset is common
    T = fit_period([[t - z for t, _, _ in s] for s, z in zip(seqs, t0)], 6 if nch > 1 else 2)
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
    c.D = Steps([1] * c.n)
    c.E = 1
    return c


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


def find_cells(W, R, D, maxp=40):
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
                if prim and sendable(cell, nch):
                    key = (P, s % P, tuple(cell.D), tuple(sorted(rule.items())))
                    if key not in seen:
                        seen.add(key)
                        try:
                            parts = cover(W, cell, s, R, D)
                        except Decline:
                            parts = None
                        if parts:
                            cells = sum(x[2] for x in parts if x[0] == "cells")
                            if cells:
                                raw = sum(1 for x in parts if x[0] == "raw" for i in range(x[1], x[1] + x[2])
                                          for ch in range(nch) if i and W[ch][i] != W[ch][i - 1])
                                out.append((cells * cell.k + 4 * raw + 3 * len(parts) + (P if P > 1 else 0), P, s, cells, cell))
                while j < m and holds(W, cell, s + j * P, full, D):
                    j += 1
                j += 1
    out.sort(key=lambda x: x[:4])
    return out


def sendable(cell, nch):
    """Can bit_code or a frame send this cell?"""
    return cell.k == 1 or (nch == 1 and frame_shape(cell) is not None)


def cover(W, cell, start, R, D):
    """Cut the chips into stretches of cells and stretches of constant
    chips: [("cells", at, count) | ("raw", at, count)]."""
    n = len(W[0])
    full = (1 << R) - 1
    nch = len(W)

    def const(i):
        return all(W[ch][i] in (0, full) for ch in range(nch))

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


def split_words(exprs, lsb, mix=True):
    """The payload of one stretch as the cheapest list of words."""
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
            c = best[i] + w.cost + 2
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


def check_name(c):
    return "parity (%s)" % ("odd" if c.init else "even") if c.w == 1 else "a remainder of %d bits, polynomial 0x%X, begun at 0x%X, sent %s" % (
        c.w, c.poly, c.init, ORDERS[c.order])


def rev_bits(v, w):
    return int(format(v, "0%db" % w)[::-1], 2)


# ---------------------------------------------------------------- the program

class Regs2(object):
    def __init__(self, free):
        self.free = list(free)
        self.where = {}             # byte -> register that holds it

    def take(self):
        if not self.free:
            raise Late("out of registers")
        return self.free.pop(0)


def load_words(words, nbytes, pool):
    """Assembly that fills r0 for each word in turn. The bytes come from the
    inbox in order; one that is wanted once, next and alone goes straight
    into r0. Returns ([lines before each word], lines after the last)."""
    uses = {}
    for i, w in enumerate(words):
        for (b, _, _) in w.terms:
            uses.setdefault(b, [])
            if i not in uses[b]:
                uses[b].append(i)
    R = Regs2(pool)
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
            if b >= popped:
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


def raw_code(ch, pads, a, n, full, level):
    """Constant chips a .. a + n - 1, entered one chip early and left one
    chip before the next stretch begins. level: the pins' levels so far
    (updated)."""
    out = []
    pend = ch.E
    for i in range(a, a + n):
        wr = []
        for c in sorted(range(len(pads)), key=lambda c: ch.off[c]):
            v = 1 if ch.W[c][i] == full else 0
            if v != level[c]:
                wr.append((ch.off[c], "%s %s" % ("set" if v else "clr", pin_name(pads[c]))))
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
    pass


def reading(case, ch, singles, aff, cell, start, log, least=3):
    """One reading of the chips: stretches and, for the cells, the payload
    as affine expressions."""
    R = len(singles)
    full = (1 << R) - 1
    parts = cover(ch.W, cell, start, R, ch.D)
    p = Plan()
    p.cell, p.parts, p.frame = cell, parts, None
    bits = []                              # all payload vectors, in order
    for kind, a, n in parts:
        if kind == "cells":
            for j in range(n):
                for q, c in cell.prim:
                    i = a + j * cell.P + q
                    bits.append(ch.W[c][i] if i < ch.n else ch.W[c][-1])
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
    p.checks = find_checks(bits, p.exprs, R, log, least)
    return p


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


def program(case, ch, p, how, full, pad_start=0, pad_gap=0, gap_ticks=8):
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
        init += (delay((t - at) // 2 - 1) if at is not None else []) + ["%s %s" % ("set" if v else "clr", pin_name(pads[c]))]
        at = t if at is None else at + 2 * max(1, (t - at) // 2)
        level[c] = v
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
            marks.append(("words", len(words_all), len(ws)))
            words_all += ws
        else:
            marks.append(("raw", a, n))
    loads, tail = load_words(words_all, case["nbytes"], list(pool))
    held = set()
    for code in loads:
        for x in code:
            for r in re.findall(r"r[3-7]", x):
                held.add(r)
    script = []
    for m in marks:
        if m[0] == "raw":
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
    script += tail
    counters = [r for r in ("r7", "r6", "r5", "r4", "r3") if r in pool and r not in held]
    script = fold(script, counters)
    # the routine that sends r1 bits from r0
    body = bit_code(inner, pads, ch.off, ch.E)
    shift = "shr r0" if lsb else "shl r0"
    s = ["send:"]
    body = body + check_steps(creg, body, lsb, neg, spare)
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
    lines += delay(pad_start)
    lines += ["main:", "bfe main", "ldw r2, %d" % ch.T, "sett r2"]
    lines += script
    lines += wait(gap_ticks * ch.E, True) + delay(pad_gap) + ["jmp main"] + s
    return "\n".join(x if x.endswith(":") else "\n".join(
        y if y.endswith(":") else "        " + y for y in x.split("\n")) for x in lines) + "\n"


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
    marks = sorted(set([c for c in cuts] + [c.at for c in p.checks if lo <= c.at < hi] + [hi]))
    checks = dict((c.at, c) for c in p.checks)
    pre = []
    while at < hi:
        if at in cuts:
            pre = pre + cuts.pop(at)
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


def check_all(case, words, recs, limit, skip=0):
    """Every recording against the program, from the first change on."""
    worst = 0
    for r in recs:
        tick()
        ok, w, why = k1.compare(r, run(case, words, r), 64, 0, 0, True)
        if not ok:
            return False, w, "message %s: %s" % (" ".join(bytes(m).hex() for m in r.msgs), why)
        worst = max(worst, w)
        if worst > limit:
            return False, worst, "message %s: the program's changes are up to %d cycles away" % (
                " ".join(bytes(m).hex() for m in r.msgs), worst)
    return True, worst, ""


def build(case, make, singles, multis, log, limit, skip=0):
    """Set the two pauses by measuring, then hold the program against every
    recording. make(pad_start, pad_gap) gives the text."""
    recs = singles + multis

    def words_of(text):
        w = k1.assemble(text, case["clk"])
        if len(w) > MAX_WORDS:
            raise Late("the program has %d words, the tile holds %d" % (len(w), MAX_WORDS))
        return w

    ps, pg = 0, 0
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
            raise Late("the program needs %d slots more before the first message than the device" % -ps)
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
            if pg < 0:
                raise Late("the program needs %d slots more between messages than the device" % -pg)
    text = make(ps, pg)
    words = words_of(text)
    ok, w, why = check_all(case, words, recs, limit)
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
    for skip in range(0, common_start(singles) + 1):
        try:
            return learn_chips_from(case, singles, multis, aff, skip, log)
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


def learn_chips_from(case, singles, multis, aff, skip, log):
    ch = to_chips(case, singles, skip)
    R = len(singles)
    full = (1 << R) - 1
    log("chips: %d of %s cycles, %d recordings" % (ch.n, " or ".join(str(d * ch.T) for d in sorted(set(ch.D))[:5]), R))
    cells = find_cells(ch.W, R, ch.D)
    errors, best = [], None
    todo = []
    for _, P, s, j, cell, least in [x + (w,) for x in cells[:24] for w in (3, 2)]:
        name = "%d cells of %d chips with %d bits from chip %d on%s" % (j, P, cell.k, s, "" if least == 3 else ", sums of two bits as checks")
        try:
            p = reading(case, ch, singles, aff, cell, s, lambda x: None, least)
            if least == 2 and not any(c.w == 1 or c.w > 1 for c in p.checks if k1.weight(p.exprs[c.at] or 6) == 2):
                continue                    # the same reading again
            unexplained(p)
        except (Decline, Late) as e:
            log("%s: %s" % (name, e))
            errors.append(str(e))
            continue
        for how in [(l, g, m) for m in (False, True) for g in (False, True) for l in (True, False)]:
            tick()
            say = "%s, %s bit first%s%s" % (name, "low" if how[0] else "high", ", complemented" if how[1] else "",
                                            ", words of several bytes" if how[2] else "")
            try:
                size = words_in(program(case, ch, p, how, full))
                if size > MAX_WORDS:
                    raise Late("the program has %d words, the tile holds %d" % (size, MAX_WORDS))
                todo.append((size, len(todo), say, p, how))
            except Late as e:
                log("%s: %s" % (say, e))
                errors.append(str(e))
    todo.sort(key=lambda x: x[:2])          # the smallest program that reproduces every recording is taken
    for size, _, name, p, how in todo[:40]:
        tick()
        try:
            text, words, worst, notes = build(
                case, lambda ps, pg: program(case, ch, p, how, full, ps, pg), singles, multis, log, 3 + ch.tol, len(ch.pre))
        except Late as e:
            log("%s: %d words, %s" % (name, size, e))
            errors.append(str(e))
            if DEBUG:
                print(program(case, ch, p, how, full))
            continue
        log("%s: %d words, reproduces the recordings (worst %d)" % (name, len(words), worst))
        for c in p.checks:
            log("payload bits %d to %d are a check over the bits from %d on: %s" % (c.at, c.at + c.w - 1, c.a, check_name(c)))
        best = dict(text=text, words=len(words), worst=worst, notes=notes, plan=p, chips=ch, how=how, name=name)
        break
    if best is None:
        raise Decline("; ".join(sorted(set(errors), key=errors.index)[:4]) or "no cell fits the chips")
    best["description"] = describe_chips(case, best)
    return best


def bit_name(e, lsb=True):
    if e == 0 or e == 1:
        return str(e)
    ks = [k for k in range(e.bit_length() - 1) if (e >> (k + 1)) & 1]
    return ("not " if e & 1 else "") + " xor ".join("byte %d bit %d" % (k >> 3, k & 7) for k in ks)


def describe_chips(case, best):
    p, ch = best["plan"], best["chips"]
    out = ["# What was learned", "",
           "A wave in steps of %s at %d Hz, on %s." % (
               " or ".join("%d cycles (%s)" % (d * ch.T, k1.fmt_time(d * ch.T, case["clk"])) for d in sorted(set(ch.D))[:5]), case["clk"], ", ".join(pin_name(x) for x in case["pads"])), "",
           "Read as %s." % best["name"], ""]
    if p.frame:
        out += ["Every %d bits are framed: before them %s, after them %s." % (
            p.frame[1], p.frame[0] or "nothing",
            ["parity (%s)" % ("odd" if x[1] else "even") if isinstance(x, tuple) else x for x in p.frame[2]] or "nothing"), ""]
    out += ["The payload bits, in the order sent:", ""]
    out += ["- %d: %s" % (i, bit_name(e)) for i, e in enumerate(p.exprs)]
    out += ["- bits %d to %d are a check over the bits from %d on: %s" % (c.at, c.at + c.w - 1, c.a, check_name(c)) for c in p.checks]
    out += ["", "The program has %d words and reproduces every recording within %d cycles." % (best["words"], best["worst"]), ""]
    return "\n".join(out)


READINGS = [("chips", learn_chips)]


def learn(case, log, only_new=False):
    """(text, description, by, how)."""
    why = ""
    if not only_new:
        try:
            k1._T0[0] = time.time()
            res = k1.learn(case, log)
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
