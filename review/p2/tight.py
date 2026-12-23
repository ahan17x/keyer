#!/usr/bin/env python3
"""How full the timed paths are: for every fw/*.s at $FW_REV (default origin/fw), the
WAITD whose worst path uses the largest share of its budget.

    python3 review/p2/tight.py             # writes tight.csv, prints those at 50 % and above

The numbers are the measured commit's own static timing check
(tools/keytiming.py, `keyerasm.py --check-timing`): for each WAITD, `slots`
is the longest path in thread slots from the instruction that last set the
deadline, `budget` the slots available (k periods / 2 cycles a slot). A
path at 50 % or more of its budget cannot run at twice the rate: that
program's rate is bound by instructions executed, not by the timer. Waived
verdicts (WAITS, LATE) are left out: their slot count includes an outside
wait. Run at the program's own CLK_HZ (60 MHz unless it says otherwise).
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402


def main():
    fwlib.tree()
    import keyerasm
    import keytiming
    rows = []
    for name, path in fwlib.programs():
        src = open(path).read()
        words, symbols, listing, lines = keyerasm.assemble_lines(src)
        prog, results = keytiming.analyse(words, lines)
        best = None
        n = 0
        for r in keytiming.worst(results):
            if r.waitd is None or r.slots is None or not r.budget or r.status not in ("ok", "MARGIN"):
                continue
            n += 1
            u = r.slots / float(r.budget)
            if best is None or u > best[0]:
                best = (u, r)
        if best:
            u, r = best
            k = prog.ins(r.waitd)[1].get("k")
            rows.append([name, prog.line.get(r.waitd), k, r.period, r.slots, r.budget, "%.0f" % (100 * u),
                         prog.line.get(r.anchor), n])
        else:
            rows.append([name, "", "", "", "", "", "", "", n])
    rows.sort(key=lambda r: -float(r[6] or -1))
    with open(os.path.join(fwlib.HERE, "tight.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "waitd_line", "k", "period_cycles", "slots", "budget_slots", "percent_of_budget",
                    "anchor_line", "waitd_with_a_budget"])
        w.writerows(rows)
    print("commit %s" % fwlib.rev_sha())
    print("| program | WAITD at line | k x period (cycles) | slots used / budget | share |")
    print("|---|---|---|---|---|")
    for r in rows:
        if r[6] and float(r[6]) >= 50:
            print("| %s | %s (from line %s) | %s x %s | %s / %s | %s%% |" % (r[0], r[1], r[7], r[2], r[3], r[4], r[5], r[6]))
    print("programs with a budgeted WAITD: %d; at 50%% or more: %d; at 75%% or more: %d; no budgeted WAITD: %d"
          % (sum(1 for r in rows if r[6]), sum(1 for r in rows if r[6] and float(r[6]) >= 50),
             sum(1 for r in rows if r[6] and float(r[6]) >= 75), sum(1 for r in rows if not r[6])))


if __name__ == "__main__":
    main()
