"""Which of the inverted bits a sweep row still passes change what sigrok reads
(QA, Q-010 round 2).

    DMG_FW=... DMG_REC=... python3 sweep_decoded.py ROUND1.tsv [--part i/n] [ID ...]

round1.tsv names every inverted bit that passed. Each is applied again and
sigrok's annotations (their texts, in order, for every decoder call of the
row's check) are compared with those of the undamaged recording. Equal: the
bit carries no data there (not sampled). Different and still a pass: the
check looks away from something the decoder saw; printed with the first
difference.
SPDX-License-Identifier: Apache-2.0
"""

import csv
import json
import re
import sys

import sweep as sw
import dmglib as d

LOG = []
real = sw.bc.pj.decode


def decode(vcd, stack, *a, **k):
    out = real(vcd, stack, *a, **k)
    LOG.append([" ".join(str(x) for x in ann[2:]) if isinstance(ann, (tuple, list)) else str(ann) for ann in out])
    return out


sw.bc.pj.decode = decode
for m in list(sys.modules.values()):                    # judges that took the name at import
    if getattr(m, "decode", None) is real:
        m.decode = decode


def seen(row, t_end, sigs):
    del LOG[:]
    ok, why = sw.judge(row, t_end, sigs)
    return ok, [t for call in LOG for t in call]


def main(argv):
    part = argv[argv.index("--part") + 1] if "--part" in argv else "0/1"
    with open(sw.bm.PLAN) as f:
        rows = {r["id"]: r for r in json.load(f)["rows"]}
    todo = {}
    with open(argv[0]) as f:
        for x in csv.DictReader(f, delimiter="\t"):
            c = x["check"].split(" ", 1)
            if c[0] == "sweep" and x["result"] == "PASSES" and x["kind"] in ("one bit", "clocked bit"):
                todo.setdefault(c[1], []).append(x["damage"])
    want = [a for a in argv[1:] if a in todo] or sorted(todo)
    i, n = (int(x) for x in part.split("/"))
    for pid in want[i::n]:
        r = d.load(sw.path_of(pid))
        ok, base = seen(rows[pid], r["t_end"], r["sigs"])
        same = diff = 0
        for dmg in todo[pid]:
            m = re.match(r"DIO (\d+) inverted .*?([\d.]+) to ([\d.]+) us", dmg)
            nm = d.name_of(r["sigs"], int(m.group(1)))
            s = dict(r["sigs"])
            s[nm] = d.invert(r["sigs"][nm], int(round(float(m.group(2)) * 1e3)), int(round(float(m.group(3)) * 1e3)))
            ok, now = seen(rows[pid], r["t_end"], s)
            if now == base:
                same += 1
                continue
            diff += 1
            k = next((j for j, (a, b) in enumerate(zip(base, now)) if a != b), min(len(base), len(now)))
            print("%-14s %s %s | reads %d texts for %d; first difference: %r for %r" % (
                pid, "PASSES" if ok else "fails now", dmg, len(now), len(base),
                now[k][:70] if k < len(now) else "nothing", base[k][:70] if k < len(base) else "nothing"), flush=True)
        print("%-14s %d flips passed: %d read the same, %d read differently (%d texts, %d calls)" % (
            pid, same + diff, same, diff, len(base), len(LOG)), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
