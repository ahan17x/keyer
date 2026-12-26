"""Round 3 (QA, Q-010): what a real bench does wrong, on the 60 rows' recordings.

    DMG_FW=<fw checkout> DMG_REC=<fw worktree with captures/> python3 round3.py [--part i/n] [--out FILE] [ID ...]

u is the shortest level of the case's lines. Damages: a stretch of samples
lost (the times after it close up) or frozen; the start lost; a stretch
recorded twice; one line late by u/2 or by 2u against the others; one line
upside down; every rise of one line late by 40 % of u (a weak pull-up); a
0.4 u glitch in the middle of every tenth level of one line; the whole
recording followed by its second half again.

SPDX-License-Identifier: Apache-2.0
"""
import json
import sys
import time

import sweep as sw
import dmglib as d

bm = sw.bm


def lose(e, a, b):
    """Samples from a to b gone; what follows moves up."""
    return d.norm([x for x in e if x[0] < a] + [(a, d.level(e, b))] + [(t - (b - a), v) for t, v in e if t > b])


def freeze(e, a, b):
    return d.norm([x for x in e if x[0] < a] + [(b, d.level(e, b))] + [x for x in e if x[0] > b])


def twice(e, a, b):
    return d.norm([x for x in e if x[0] < b] + [(b, d.level(e, a))]
                  + [(t + b - a, v) for t, v in e if t > a])


def late(e, by):
    return [e[0]] + [(t + by, v) for t, v in e[1:]]


def rises(e, by):
    return d.norm([e[0]] + [(t + by if v else t, v) for t, v in e[1:]])


def glitches(e, w):
    out = [e[0]]
    for i in range(1, len(e)):
        t, v = e[i]
        out.append((t, v))
        nxt = e[i + 1][0] if i + 1 < len(e) else None
        if i % 10 == 5 and nxt and nxt - t > 3 * w:
            m = t + (nxt - t) // 2
            out += [(m, 1 - v), (m + int(w), v)]
    return out


def damages(sigs, t_end, used):
    names = [d.name_of(sigs, x) for x in used]
    es = sorted(t for n in names for t, _ in sigs[n][1:])
    if len(es) < 8:
        return
    gaps = [b[0] - a[0] for n in names for a, b in zip(sigs[n][1:], sigs[n][2:])]
    u = min(gaps)
    yield "control", "as recorded", sigs, t_end

    def every(f, *a):
        return {n: (f(e, *a) if len(e) > 1 else e) for n, e in sigs.items()}
    for q in (0.2, 0.5, 0.8):
        a = es[int(len(es) * q)] + u // 3
        for k, w in ((3, "3 u"), (30, "30 u")):
            b = a + k * u
            if not any(a < t <= b for t in es):
                continue
            yield "lost", "%s of samples lost after %d %% of the edges" % (w, q * 100), every(lose, a, b), t_end
            yield "frozen", "all lines frozen for %s after %d %% of the edges" % (w, q * 100), every(freeze, a, b), t_end
    for q in (0.05, 0.3):
        a = es[int(len(es) * q)] + u // 3
        yield "late start", "the first %d %% of the edges missing" % (q * 100), \
            {n: d.norm([(0, d.level(e, a))] + [x for x in e if x[0] > a]) for n, e in sigs.items()}, t_end
    a, b = es[len(es) * 2 // 5] + u // 3, es[len(es) * 3 // 5] + u // 3
    yield "twice", "the middle fifth of the edges recorded twice", every(twice, a, b), t_end + b - a
    a, b = es[len(es) // 2] + u // 3, es[-1] + 40 * u
    yield "twice", "the second half again at the end", every(twice, a, b), t_end + b - a
    for x, n in zip(used, names):
        e = sigs[n]
        if len(e) < 2:
            continue
        for what, f in (("late by u/2", late(e, u // 2)), ("late by 2 u", late(e, 2 * u)),
                        ("upside down", [(t, 1 - v) for t, v in e]),
                        ("rises late by 0.4 u", rises(e, u * 2 // 5)),
                        ("a 0.4 u glitch in every tenth level", glitches(e, u * 2 // 5))):
            if f == e or len(used) == 1 and what.startswith("late by"):
                continue                                # one line alone: a shift in time is no damage
            s = dict(sigs)
            s[n] = f
            yield "one line", "DIO %d %s" % (x, what), s, t_end


def main(argv):
    part = argv[argv.index("--part") + 1] if "--part" in argv else "0/1"
    out = open(argv[argv.index("--out") + 1], "a") if "--out" in argv else None
    with open(bm.PLAN) as f:
        rows = {r["id"]: r for r in json.load(f)["rows"] if r["mode"] == "record" or r["mode"] in bm.BUFFERS}
    ids = [a for a in argv if a in rows] or sorted(rows)
    i, n = (int(x) for x in part.split("/"))
    for pid in ids[i::n]:
        t0, row, r = time.time(), rows[pid], d.load(sw.path_of(pid))
        used = sorted({bm.DIO[p] for p in bm.case_of(pid)["pins"].values()})
        total = still = 0
        for kind, what, s, te in damages(r["sigs"], r["t_end"], used):
            ok, why = sw.judge(row, te, s)
            total += kind != "control"
            if (kind == "control") != ok:
                still += kind != "control"
                print("%-15s %s %-10s %s %s" % (pid, "CONTROL FAILS" if kind == "control" else "STILL PASSES", kind,
                                                what, why), flush=True)
            if out:
                out.write(json.dumps(dict(check=pid, kind=kind, damage=what, passed=ok, text=why)) + "\n")
                out.flush()
        print("%-15s lines %s: %d damages, %d still pass, %.0f s" % (pid, used, total, still, time.time() - t0), flush=True)
    print("finished")


if __name__ == "__main__":
    main(sys.argv[1:])
