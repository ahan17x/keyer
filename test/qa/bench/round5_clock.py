"""How far off can the whole recording's clock be before a sweep row fails? (QA, 2026-12-28)
    python3 test/qa/bench/round5_clock.py ID ...        SPDX-License-Identifier: Apache-2.0"""
import sys
ids = sys.argv[1:]; sys.argv = ["x", "0/1", "none"]
import round5 as r
import json
plan = {x["id"]: x for x in json.load(open(r.bm.PLAN))["rows"]}
for pid in ids:
    row = plan[pid]; case = r.bm.case_of(pid); te, s = r.real("%s/cat_%s.vcd.gz" % (r.D, pid.replace("-", "_"))); rate = r.bm.row_settings(pid, row)[1]
    def ok(f):
        t2, s2 = r.d.scale(s, te, f); r.NOW[0] = (t2, s2)
        try: r.bm.judge_row(pid, row, "x", case=case); return True
        except Exception as e: ok.why = str(e)[:150]; return False
    out = []
    for sign in (-1, 1):
        lo, hi = 0.0, 0.05
        for _ in range(7):
            m = (lo + hi) / 2
            if ok(1 + sign * m): lo = m
            else: hi = m
        out.append("%+.2f %%" % (sign * lo * 100))
    print("%-9s passes from %s to %s; %.0f kHz, recording %.0f ms, longest line %.2f ms between first and last edge; %s" % (
        pid, out[0], out[1], rate / 1e3, te / 1e6, max((e[-1][0] - e[1][0]) / 1e6 for e in s.values() if len(e) > 2), ok.why), flush=True)
