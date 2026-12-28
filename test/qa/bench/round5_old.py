"""F18, F19, F25: the first reproductions again, on the fourth filmed sweep's recordings.
    python3 test/qa/bench/round5_old.py stuck | speed ID...      SPDX-License-Identifier: Apache-2.0"""
import json, random, sys
a = sys.argv[1:]; sys.argv = ["x", "0/1", "none"]
import round5 as r
plan = {x["id"]: x for x in json.load(open(r.bm.PLAN))["rows"]}
def judge(pid, what, s, te):
    r.NOW[0] = (te, s)
    try: r.bm.judge_row(pid, plan[pid], "x", case=r.bm.case_of(pid)); v = "PASS"
    except Exception as e: v = "fail"; w = str(e)[:90]
    print("%-4s %-14s %s%s" % (v, pid, what, "" if v == "PASS" else "  | " + w), flush=True)
def load(pid): return r.real("%s/cat_%s.vcd.gz" % (r.D, pid.replace("-", "_")))
if a[0] == "stuck":
    for pid in "flexray ad5626 spi_master mrf24j40 ssi32 st7735 jtag_master".split():
        te, s = load(pid); judge(pid, "as recorded", s, te)
        for x in r.used_of(r.bm.case_of(pid)):
            n = r.d.name_of(s, x)
            if n is None or len(s[n]) < 3: continue
            for v in (0, 1): judge(pid, "DIO %d stuck at %d" % (x, v), dict(s, **{n: [(0, v)]}), te)
            if pid == "jtag_master":
                e = s[n]; k = random.Random(1).randrange(2, len(e) - 2); judge(pid, "DIO %d, one level inverted" % x, dict(s, **{n: r.d.invert(e, e[k][0], e[k + 1][0])}), te)
else:
    for pid in a[1:]:
        te, s = load(pid)
        for f in (0.5, 2, 0.97, 1.03):
            t2, s2 = r.d.scale(s, te, f); judge(pid, "time x%g" % f, s2, t2)
