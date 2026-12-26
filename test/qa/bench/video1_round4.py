"""Round 4 (QA, Q-010): round3.py's bench-like damages on video 1's checks.

    DMG_FW=<fw checkout> DMG_REC=<fw worktree with captures/> python3 video1_round4.py [check ...]

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import round3 as r3
import video1 as v
import dmglib as d

for name in [a for a in sys.argv[1:] if a in v.CHECKS] or list(v.CHECKS):
    path, fn, used, _ = v.CHECKS[name]
    used = used or v.pins_of(name)
    r = d.load(path)
    x = dict(path=path, r=r, sample_ns=r["sample_ns"], plan="captures/song/n3_mine_plan.json")
    if name == "8.8":
        x["plan"] = os.path.join(os.path.dirname(os.path.dirname(path)), "song", "n3_mine_plan.json")
    if name == "8.11":
        x["p"] = v.bd.plan()
        sr = d.load(path.replace("devices_rec", "devices_stick"))
        x["stick_table"] = v.table(sr, sr["sigs"], 1)
    n = bad = 0
    for kind, what, s, te in r3.damages(r["sigs"], r["t_end"], used):
        ok, text = fn(x, s, te, 1)
        if kind == "control":
            print("%-15s control %s" % (name, "pass" if ok else "FAIL"), flush=True)
            continue
        n += 1
        bad += bool(ok)
        if ok:
            print("%-15s STILL PASSES  %-10s %s" % (name, kind, what), flush=True)
    print("%-15s %d damages, %d still pass" % (name, n, bad), flush=True)
print("finished")
