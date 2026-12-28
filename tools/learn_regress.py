#!/usr/bin/env python3
"""Regression table for the learner on development material (docs/LEARN.md):
uart, the made-up speakers (synth_*) and the development protocols that
have a case file here. Never the drawn 20 (learn_rig refuses them).

    python3 tools/learn_regress.py DIR [ID ...] [--compare OLD.json] [--rerecord] [--no-synth] [--jobs-note]

For each id: record with `--quick` once (kept in DIR/rec/ID.json), run
the learner as the experiment does (isolated process, learn_rig.learn),
then the three trials on the fast single-tile check (`check --quick`) and
the twin comparison. Writes DIR/table.json and prints one line an id.
With --compare, ends with the ids whose result got worse or better.
Development only: the experiment's own run goes through the capture
engine and the three-tile model on GitHub.

SPDX-License-Identifier: Apache-2.0
"""
import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import learn_rig as lr  # noqa: E402


def default_ids(synth=True):
    ids = ["uart"]
    if synth:
        ids += sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(HERE, "learn_cases", "synth_*.py")))
    return ids + lr.ids("dev")


def one(jid, d, rerecord=False):
    c = lr.case(jid)
    rec = os.path.join(d, "rec", jid + ".json")
    os.makedirs(os.path.dirname(rec), exist_ok=True)
    if rerecord or not os.path.exists(rec):
        f = lr.recordings_file(c, lr.DEV_R, quick=True)
        with open(rec, "w") as fh:
            json.dump(f, fh, separators=(",", ":"))
    out = os.path.join(d, "out", jid)
    t = time.time()
    r = lr.learn(rec, out, timeout=900)
    row = dict(id=jid, status=r["status"], reason=r["reason"][:300], seconds=round(time.time() - t, 1), passed=False, words=0, twin="")
    if r["status"] == "learned":
        ck = lr.check(c, r["program"], lr.DEV_R)
        row.update(passed=ck["passed"], words=ck["words"], trials=[p for p, _ in ck["trials"]],
                   judge=next((x for p, x in ck["trials"] if not p), "")[:300], error=ck.get("error"))
        if not ck.get("error"):
            try:
                w = lr.assemble_text(r["program"], c.CLK_HZ)
                row["twin"] = lr.twin(c, w, lr.trial_messages(c, lr.DEV_R, 1), tol=2)[1][:200]
            except Exception as e:
                row["twin"] = "twin failed: %s" % e
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--compare")
    ap.add_argument("--rerecord", action="store_true")
    ap.add_argument("--no-synth", action="store_true")
    args = ap.parse_args()
    if os.environ.get("KEYER_LEARN_RUN"):
        raise SystemExit("development only")
    lr.QUICK = True
    ids = args.ids or default_ids(not args.no_synth)
    rows = {}
    for jid in ids:
        try:
            row = one(jid, args.dir, args.rerecord)
        except SystemExit as e:
            row = dict(id=jid, status="refused", reason=str(e), passed=False, words=0, seconds=0, twin="")
        except Exception as e:
            row = dict(id=jid, status="rig error", reason="%s: %s" % (type(e).__name__, e), passed=False, words=0, seconds=0, twin="")
        rows[jid] = row
        why = row.get("judge") or row.get("error") or (row["reason"] if row["status"] != "learned" else row["twin"])
        print("%-16s %-9s %-4s %4s words %5.1fs  %s" % (jid, row["status"], "PASS" if row["passed"] else "fail",
                                                      row["words"] or "-", row["seconds"], " ".join(str(why).split())[:120]), flush=True)
    print("TOTAL: %d of %d pass" % (sum(1 for r in rows.values() if r["passed"]), len(rows)))
    old = {}
    if args.compare and os.path.exists(args.compare):
        with open(args.compare) as fh:
            old = json.load(fh)
        worse = [j for j in rows if j in old and old[j]["passed"] and not rows[j]["passed"]]
        better = [j for j in rows if j in old and rows[j]["passed"] and not old[j]["passed"]]
        print("WORSE than %s: %s" % (args.compare, ", ".join(worse) or "none"))
        print("BETTER: %s" % (", ".join(better) or "none"))
    with open(os.path.join(args.dir, "table.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
