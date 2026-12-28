"""Recordings as edges, and ways to damage them (QA, Q-010).

`load` reads a WaveForms Logic CSV as tools/ad3_capture.py's
read_waveforms_csv does, only faster (numpy; `same_as_theirs` compares the
two on a file). The damages work on that form: {name: [(t_ns, level), ...]}.

SPDX-License-Identifier: Apache-2.0
"""

import hashlib
import os
import pickle
import random

import numpy as np

CACHE = os.environ.get("DMG_CACHE", "/tmp/dmg_cache")
CHUNK = 64 << 20


def key(d):
    return "DIO %2d" % d


def load(path):
    """dict(t_end, sigs, n, rate, idx): `idx` {name: [(sample, level)]}."""
    st = os.stat(path)
    os.makedirs(CACHE, exist_ok=True)
    tag = hashlib.sha1(("%s %d %d" % (os.path.realpath(path), st.st_size, st.st_mtime_ns)).encode()).hexdigest()[:16]
    c = os.path.join(CACHE, tag + ".pkl")
    if os.path.exists(c):
        with open(c, "rb") as f:
            return pickle.load(f)
    comments, header = [], None
    with open(path, "rb") as f:
        while header is None:
            ln = f.readline()
            if not ln:
                raise ValueError("no header in %s" % path)
            s = ln.strip()
            if not s:
                continue
            if s.startswith(b"#"):
                comments.append(s.decode())
            else:
                header = [h.strip() if i == 0 else h.rstrip("\r\n") for i, h in enumerate(ln.decode().split(","))]
        names = [h.strip() for h in header[1:]]
        w = 2 * len(names)
        rest, n, last, t0, t1, tl = b"", 0, None, None, None, None
        out = []                                  # (sample, time, word)
        while True:
            b = f.read(CHUNK)
            if not b:
                if rest.strip():
                    b, rest = rest.rstrip(b"\r\n") + b"\n", b""
                else:
                    break
            else:
                b = rest + b
            cut = b.rfind(b"\n")
            if cut < 0:
                rest = b
                continue
            buf, rest = b[:cut + 1], b[cut + 1:]
            a = np.frombuffer(buf, dtype=np.uint8)
            nl = np.flatnonzero(a == 10)
            if a[nl[0] - 1] == 13:
                raise ValueError("CRLF file: not handled")
            word = np.zeros(len(nl), dtype=np.uint32)
            for j in range(len(names)):           # column j's digit, from the right
                col = a[nl - 1 - 2 * (len(names) - 1 - j)]
                word |= (col - 48).astype(np.uint32) << j
            starts = np.concatenate(([0], nl[:-1] + 1))

            def tm(i):
                s = int(starts[i])
                return float(buf[s:int(nl[i]) - w])
            ch = list(np.flatnonzero(word[1:] != word[:-1]) + 1)
            if last is None or int(word[0]) != last:
                ch = [0] + ch
            for i in ch:
                out.append((n + int(i), tm(int(i)), int(word[i])))
            if t0 is None:
                t0 = tm(0)
                t1 = tm(1) if len(nl) > 1 else None
            tl = tm(len(nl) - 1)
            last = int(word[-1])
            n += len(nl)
    sigs, idx = {nm: [] for nm in names}, {nm: [] for nm in names}
    for k, t, wd in out:
        tn = int(round((t - t0) * 1e9))
        for j, nm in enumerate(names):
            v = (wd >> j) & 1
            if not sigs[nm] or sigs[nm][-1][1] != v:
                sigs[nm].append((tn, v))
                idx[nm].append((k, v))
    dt = (t1 - t0) * 1e9
    r = dict(t_end=int(round((tl - t0) * 1e9 + dt)), sigs=sigs, idx=idx, n=n, comments=comments, header=header,
             t_first=t0, sample_ns=(t1 - t0) * 1e9)
    r["rate"] = float(next(c for c in comments if c.startswith("#Sample rate:")).split(":")[1].strip()[:-2])
    with open(c + ".tmp%d" % os.getpid(), "wb") as f:
        pickle.dump(r, f)
    os.replace(c + ".tmp%d" % os.getpid(), c)
    return r


def norm(e):
    """No zero-length or repeated levels; time rising."""
    out = []
    for t, v in e:
        if out and out[-1][0] == t:
            out[-1] = (t, v)
            if len(out) > 1 and out[-2][1] == v:
                out.pop()
        elif not out or out[-1][1] != v:
            out.append((t, v))
    return out


def level(e, t):
    v = e[0][1]
    for x, w in e:
        if x > t:
            break
        v = w
    return v


def invert(e, a, b):
    """The line inverted over [a, b)."""
    la, lb = level(e, a), level(e, b)
    pre = [x for x in e if x[0] < a]
    mid = [(t, v ^ 1) for t, v in e if a < t < b]
    return norm(pre + [(a, la ^ 1)] + mid + [(b, lb)] + [x for x in e if x[0] > b])


def name_of(sigs, d):
    for n in sigs:
        if n.replace(" ", "").lower() == "dio%d" % d:
            return n
    raise KeyError(d)


def flat(sigs, dios, v):
    s = dict(sigs)
    for d in dios:
        s[name_of(sigs, d)] = [(0, v)]
    return s


def move(sigs, d, src):
    s = dict(sigs)
    s[name_of(sigs, d)] = sigs[name_of(sigs, src)]
    return s


def swap(sigs, a, b):
    s = dict(sigs)
    s[name_of(sigs, a)], s[name_of(sigs, b)] = sigs[name_of(sigs, b)], sigs[name_of(sigs, a)]
    return s


def scale(sigs, t_end, k, dios=None):
    s = dict(sigs)
    for n, e in sigs.items():
        if dios is None or n in [name_of(sigs, d) for d in dios]:
            s[n] = [(int(round(t * k)), v) for t, v in e]
    return int(round(t_end * k)), s


def cut(sigs, t, only=None):
    """Nothing changes from t on (every line, or the DIO `only`)."""
    o = None if only is None else name_of(sigs, only)
    return {n: [x for x in e if x[0] < t] or e[:1] if o in (None, n) else e for n, e in sigs.items()}


def flips(e, n, seed, window=None):
    """Up to n places to flip one bit: (a, b) with b - a the line's shortest
    level (the 5th percentile, so one glitch does not set it), starting at an
    edge or inside a longer level."""
    es = [t for t, _ in e[1:]]
    if window:
        es = [t for t in es if window[0] <= t <= window[1]]
    if len(es) < 2:
        return []
    gaps = sorted(b - a for a, b in zip(es, es[1:]))
    w = gaps[len(gaps) // 20]
    r = random.Random(seed)
    out = set()
    for _ in range(20 * n):
        i = r.randrange(len(es) - 1)
        k = max(1, int(round((es[i + 1] - es[i]) / w)))
        j = r.randrange(min(k, 40))
        out.add((es[i] + j * w, min(es[i] + (j + 1) * w, es[i + 1])))
        if len(out) >= n:
            break
    return sorted(x for x in out if x[1] > x[0])


def same_as_theirs(path, ad3):
    r = load(path)
    t, s = ad3.read_waveforms_csv(path)
    return t == r["t_end"] and s == r["sigs"]


def across(e, clk, n, seed):
    """Up to n windows (a, b, polarity) around one edge of the line `clk`:
    from half-way to its neighbour before to half-way to the one after. A
    data line inverted there has the other value at that clock edge."""
    c = clk[1:]
    if len(c) < 4 or len(e) < 2:
        return []
    r = random.Random(seed)
    lo, hi = e[1][0], e[-1][0]
    cand = [i for i in range(1, len(c) - 1) if lo <= c[i][0] <= hi]
    r.shuffle(cand)
    out = []
    for pol in (0, 1):
        out += [((c[i - 1][0] + c[i][0]) // 2, (c[i][0] + c[i + 1][0]) // 2, pol)
                for i in [i for i in cand if c[i][1] == pol][:n]]
    return out
