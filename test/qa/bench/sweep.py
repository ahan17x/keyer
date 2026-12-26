"""The 60 sweep rows' checks on damaged copies of their recordings (QA, Q-010).

    DMG_FW=<fw checkout> DMG_REC=<fw worktree with captures/> python3 sweep.py [--part i/n] [--out FILE] [ID ...]

The judge is called as tools/bench_marathon.py's run calls it (rate, reset
mark, settling), on the recording captures/bench/marathon.jsonl names
(flexray: the second sweep's, its last pass). Damages: every line of the
case stuck at 0 and at 1; each line carrying another's signal; one bit
inverted, by the line's own shortest level and across one edge of each other
line; the whole recording at another rate; cut short; another row's
recording under this row's name.

SPDX-License-Identifier: Apache-2.0
"""

import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FW, REC = os.environ["DMG_FW"], os.environ["DMG_REC"]
os.chdir(FW)
for p in (HERE, os.path.join(FW, "tools"), os.path.join(FW, "tools", "judges")):
    sys.path.insert(0, p)

import ad3_capture  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import bench_marathon as bm  # noqa: E402
import dmglib as d  # noqa: E402

NOW = [None]
ad3_capture.read_capture = lambda path: NOW[0]
RATES = (0.5, 2.0, 0.9, 1.1, 0.98, 1.02)


class Slow(Exception):
    pass


def alarm(*_):
    raise Slow()


signal.signal(signal.SIGALRM, alarm)


def path_of(pid):
    n = "cat_%s.csv" % pid.replace("-", "_")
    if pid == "flexray":
        return os.path.join(REC, "captures/bench_1225/sweep_20261225_214922_film/captures/wf", n)
    return os.path.join(REC, "captures", "wf", n)


def judge(row, t_end, sigs):
    pid = row["id"]
    case = bm.case_of(pid)
    buffered = row["mode"] in bm.BUFFERS
    rate = bm.BUFFERS[row["mode"]][0] if buffered else bm.RECORD_RATE
    settle = bm.MIN_SAMPLES * 1e9 / rate if row["min_pulse_us"] * 1e-6 * rate < bm.MIN_SAMPLES else None
    mark = bm.RESET_MARK if pid in bm.FROM_RESET and not buffered else None
    NOW[0] = (t_end, sigs)
    signal.alarm(120)
    try:
        bc.judge_csv(case, "x.csv", int(case["clk_hz"]), dio=bm.DIO, rate_hz=rate,
                     mark_dio=bm.DIO[mark[1]] if mark else None, settle_ns=settle)
        return True, ""
    except Slow:
        return False, "over 120 s"
    except Exception as e:  # noqa: BLE001: the sweep counts any exception as the row's fail
        return False, "%s: %s" % (type(e).__name__, str(e)[:200])
    finally:
        signal.alarm(0)


def damages(sigs, t_end, used, pid):
    yield "control", "as recorded", sigs, t_end
    for v in (0, 1):
        yield "flat", "every line %d" % v, d.flat(sigs, range(16), v), t_end
        for x in used:
            yield "flat", "DIO %d stuck at %d" % (x, v), d.flat(sigs, [x], v), t_end
    for x in used:
        for y in range(16):
            ex, ey = sigs[d.name_of(sigs, x)], sigs[d.name_of(sigs, y)]
            if x == y or ex == ey or (len(ey) == 1 and y not in used):
                continue
            if len(ey) > 1:
                yield "wrong pin", "DIO %d carries DIO %d's line" % (x, y), d.move(sigs, x, y), t_end
            if y in used and x < y:
                yield "wrong pin", "DIO %d and DIO %d swapped" % (x, y), d.swap(sigs, x, y), t_end
    for x in used:
        n = d.name_of(sigs, x)
        for a, b in d.flips(sigs[n], 8, "%s/%d" % (pid, x)):
            s = dict(sigs)
            s[n] = d.invert(sigs[n], a, b)
            yield "one bit", "DIO %d inverted %.3f to %.3f us" % (x, a / 1e3, b / 1e3), s, t_end
        for y in used:
            if y == x:
                continue
            for a, b, pol in d.across(sigs[n], sigs[d.name_of(sigs, y)], 4, "%s/%d/%d" % (pid, x, y)):
                s = dict(sigs)
                s[n] = d.invert(sigs[n], a, b)
                yield "clocked bit", "DIO %d inverted across a %s of DIO %d, %.3f to %.3f us" % (
                    x, "rise" if pol else "fall", y, a / 1e3, b / 1e3), s, t_end
    for k in RATES:
        te, s = d.scale(sigs, t_end, k)
        yield "wrong rate", "all lines, time x%g" % k, s, te
    es = sorted(t for x in used for t, _ in sigs[d.name_of(sigs, x)][1:])
    for q in (0.25, 0.5, 0.9, 0.99):
        if es:
            yield "cut", "ends after %d %% of the edges, then nothing" % (q * 100), \
                d.cut(sigs, es[int(len(es) * q)]), t_end


def main(argv):
    part = argv[argv.index("--part") + 1] if "--part" in argv else "0/1"
    out = open(argv[argv.index("--out") + 1], "a") if "--out" in argv else None
    with open(bm.PLAN) as f:
        rows = {r["id"]: r for r in json.load(f)["rows"] if r["mode"] == "record" or r["mode"] in bm.BUFFERS}
    ids = [a for a in argv if a in rows] or sorted(rows)
    i, n = (int(x) for x in part.split("/"))
    allids = sorted(rows)
    for pid in ids[i::n]:
        t0 = time.time()
        row = rows[pid]
        r = d.load(path_of(pid))
        used = sorted({bm.DIO[p] for p in bm.case_of(pid)["pins"].values()})
        total = still = 0

        def do(kind, what, s, te):
            nonlocal total, still
            ok, why = judge(row, te, s)
            total += 1
            if kind == "control" and not ok or kind != "control" and ok:
                still += 1
                print("%-15s %s %-11s %s %s" % (pid, "CONTROL FAILS" if kind == "control" else "STILL PASSES", kind,
                                                what, why), flush=True)
            if out:
                out.write(json.dumps(dict(check=pid, kind=kind, damage=what, passed=ok, text=why)) + "\n")
                out.flush()
        for x in damages(r["sigs"], r["t_end"], used, pid):
            do(*x)
        k = allids.index(pid)
        for other in (allids[k - 1], allids[(k + 1) % len(allids)], allids[(k + 7) % len(allids)]):
            o = d.load(path_of(other))
            do("other row", "%s's recording" % other, o["sigs"], o["t_end"])
        print("%-15s lines %s: %d damages, %d still pass, %.0f s" % (pid, used, total - 1, still, time.time() - t0),
              flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
