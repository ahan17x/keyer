"""Every line of every filmed sweep recording against the golden model,
edge by edge (QA, Q-010): what the rows' own checks do not look at.

    DMG_FW=... DMG_REC=... python3 against_model.py [ID ...]

The model runs the row's case; its pads after start-up (64 cycles) and the
recording are aligned on the first edge of the case's busiest line, then
each line's edges are paired in order. An edge is right within 2 samples
plus 50 ppm of the time since the first (the board's oscillator).
SPDX-License-Identifier: Apache-2.0
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sweep as sw  # noqa: E402
import dmglib as d  # noqa: E402

bm = sw.bm


def after(e, t0):
    lv = d.level(e, t0)
    return lv, [(t - t0, v) for t, v in e if t > t0]


def main(argv):
    with open(bm.PLAN) as f:
        rows = {r["id"]: r for r in json.load(f)["rows"] if r["mode"] == "record" or r["mode"] in bm.BUFFERS}
    good = 0
    for pid in [a for a in argv if a in rows] or sorted(rows):
        row, case = rows[pid], bm.case_of(pid)
        rate = bm.BUFFERS[row["mode"]][0] if row["mode"] in bm.BUFFERS else bm.RECORD_RATE
        step, ns = 1e9 / rate, 1e9 / int(case["clk_hz"])
        rig = bm.golden(case)
        r = d.load(sw.path_of(pid))
        m, a = {}, {}
        for n, p in case["pins"].items():
            m[n] = [(c * ns, v) for c, v in rig.edges(p)]
            a[n] = r["sigs"][d.name_of(r["sigs"], bm.DIO[p])]
        # the anchor: a line whose first edges after start-up match in gaps; tried in turn
        best = None
        for n in m:
            me = [x for x in m[n] if x[0] >= sw.bm.SKIP * ns]
            for k in range(0, min(4, len(me))):
                for j in range(1, min(5, len(a[n]))):
                    if me[k][1] != a[n][j][1]:
                        continue
                    off = a[n][j][0] - me[k][0]
                    bad, tot, txt = 0, 0, []
                    for q in m:
                        lo = max(sw.bm.SKIP * ns, -off) + 3 * step
                        hi = min(rig.cycle * ns, r["t_end"] - off) - 3 * step
                        em = [x for x in m[q] if lo < x[0] < hi]
                        ea = [(t - off, v) for t, v in a[q][1:] if lo < t - off < hi]
                        w = 0
                        for x, y in zip(em, ea):
                            if x[1] != y[1] or abs(x[0] - y[0]) > 2 * step + 50e-6 * abs(x[0] - me[k][0]):
                                w += 1
                        w += abs(len(em) - len(ea))
                        bad += w
                        tot += len(em)
                        if w:
                            txt.append("%s (DIO %d): %d of %d, recorded %d" % (q, bm.DIO[case["pins"][q]], w, len(em), len(ea)))
                    if best is None or bad < best[0]:
                        best = (bad, tot, txt)
                if best and best[0] == 0:
                    break
            if best and best[0] == 0:
                break
        good += bool(best and best[0] == 0)
        print("%-15s %s" % (pid, "equal: %d edges on %d lines" % (best[1], len(m)) if best and not best[0]
                            else "NOT equal: %s" % (best[2] if best else "no edge")), flush=True)
    print("%d rows equal to the model" % good)


if __name__ == "__main__":
    main(sys.argv[1:])
