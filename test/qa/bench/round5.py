"""Round 5 (QA, 2026-12-28): the sweep's rows after F18, F19, F23 and F25,
on damage the fixes and their tests have not seen. The rows are judged by
bench_marathon.judge_row on the fourth filmed sweep's recordings (in git).

    python3 test/qa/bench/round5.py I/N [ID ...]      (part I of N)

SPDX-License-Identifier: Apache-2.0
"""
import glob, json, os, random, signal, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
os.chdir(ROOT)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), os.path.join(ROOT, "tools", "judges")]
import ad3_capture, bench_catalogue as bc, bench_marathon as bm, dmglib as d
D = "captures/bench_1225/sweep_20261226_105022_film/captures/wf"
real = ad3_capture.read_capture
NOW = [None]
ad3_capture.read_capture = lambda p: NOW[0]

def used_of(case):
    return sorted({bm.DIO[p] for p in case["pins"].values() if p in bm.DIO})

def damages(s, te, used, rng, step):
    yield "control", "as recorded", s, te
    live = [x for x in used if len(s[d.name_of(s, x)]) > 6]
    for x in live:
        n = d.name_of(s, x); e = s[n]; gaps = sorted(b[0] - a[0] for a, b in zip(e[1:], e[2:])); u = gaps[len(gaps) // 10]
        def w(new): r = dict(s); r[n] = d.norm(sorted(new)); return r
        k = rng.randrange(2, len(e) - 3)
        # a clean extra pulse in the middle of the line's longest level
        g = max(range(1, len(e) - 1), key=lambda i: e[i + 1][0] - e[i][0])
        m = (e[g][0] + e[g + 1][0]) / 2
        yield "extra pulse", "DIO %d, %.2f us long in its longest level" % (x, u / 1e3), w(e + [(m, e[g][1] ^ 1), (m + min(u, (e[g + 1][0] - m) / 2), e[g][1])]), te
        # one whole period cut out and the rest of that line moved up
        c = e[k + 2][0] - e[k][0]
        yield "period gone", "DIO %d at %.1f us, the rest early" % (x, e[k][0] / 1e3), w(e[:k] + [(t - c, v) for t, v in e[k + 2:]]), te
        yield "edge moved", "DIO %d, one edge by 6 samples + 1 %%" % x, w(e[:k] + [(min(e[k][0] + 6 * step + .01 * (e[k + 1][0] - e[k][0]), (e[k][0] + e[k + 1][0]) / 2 if e[k+1][0]-e[k][0] < 12*step else 1e18), e[k][1])] + e[k + 1:]), te
        yield "line early", "DIO %d, all of it by 8 samples" % x, w([e[0]] + [(max(t - 8 * step, 1), v) for t, v in e[1:]]), te
        yield "last pulse", "DIO %d without its last two edges" % x, w(e[:-2]), te
        yield "first pulse", "DIO %d without its first two edges" % x, w([e[0]] + e[3:]), te
        h = e[len(e) * 3 // 4][0]
        yield "stuck late", "DIO %d holds its level for the last quarter of its edges" % x, w([q for q in e if q[0] <= h]), te
        yield "inverted late", "DIO %d upside down for the last quarter" % x, dict(s, **{n: d.invert(e, h + 1, te)}), te
    for f in (0.992, 1.008):
        t2, s2 = d.scale(s, te, f)
        yield "clock", "all lines, time x%g" % f, s2, t2
    if len(live) > 1:
        a, b = rng.sample(live, 2); na, nb = d.name_of(s, a), d.name_of(s, b)
        t1 = s[na][len(s[na]) // 2][0]
        cut = lambda p, q: d.norm([z for z in p if z[0] < t1] + [(t1, d.level(q, t1))] + [z for z in q if z[0] > t1])
        yield "swap midway", "DIO %d and %d change places halfway" % (a, b), dict(s, **{na: cut(s[na], s[nb]), nb: cut(s[nb], s[na])}), te

class Slow(Exception): pass
def boom(*_): raise Slow()
signal.signal(signal.SIGALRM, boom)

def main(a):
    i, n = map(int, a.pop(0).split("/"))
    rows = [r for r in json.load(open(bm.PLAN))["rows"] if os.path.exists("%s/cat_%s.vcd.gz" % (D, r["id"].replace("-", "_")))]
    rows = [r for r in rows if r["id"] in a] if a else rows[i::n]
    for r in rows:
        pid = r["id"]; case = bm.case_of(pid); t0 = time.time()
        te, s = real("%s/cat_%s.vcd.gz" % (D, pid.replace("-", "_")))
        rate = bm.row_settings(pid, r)[1]; res = {}
        for kind, what, s2, t2 in damages(s, te, used_of(case), random.Random(pid), 1e9 / rate):
            NOW[0] = (t2, s2); signal.alarm(int(os.environ.get("ALARM", "60")))
            try: ne = bm.judge_row(pid, r, "x.vcd.gz", case=case); ok = True
            except Slow: ok = None; ne = "?"
            except Exception as x: ok = False; ne = str(x)[:100]
            finally: signal.alarm(0)
            res.setdefault(kind, []).append(ok)
            if (kind == "control") != bool(ok) or ok is None:
                print("%-16s %-13s %s  %s %s" % (pid, kind, "PASSES" if ok else "over time" if ok is None else "CONTROL FAILS", what, ne if kind == "control" else ""), flush=True)
            if kind == "control": nm = ne
            if kind == "control" and ok is None: break          # too long for this ALARM: run the row by itself
        print("ROW %-16s model edges %s, %d damages, %d pass, %.0f s" % (pid, nm, sum(map(len, res.values())) - 1, sum(x is True for k, v in res.items() if k != "control" for x in v), time.time() - t0), flush=True)
if __name__ == "__main__":
    main(sys.argv[1:])
