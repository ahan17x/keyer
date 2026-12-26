#!/usr/bin/env python3
"""The practice table of the second learner (docs/LEARN2.md).

    python3 tools/learn2_practice.py DIR [ID ...] [--learner 1|2] [--compare OLD.json] [-j N]

For each practice case: record it once with the development seeds
(learn_rig's quick recorder, kept in DIR/rec/ID.json), run the learner as
the experiment does (a separate, isolated process in a directory that
holds the learner, the chip's three tools and the recordings), then the
three trials with the protocol's judge on one tile of the model, and the
twin comparison. Writes DIR/table<learner>.json.

The practice cases are uart, the made-up speakers, the 38 development
protocols and the 12 drawn protocols that the first test failed. The 8
that passed the first test are refused: they are not practice material,
and nothing here can say what the second learner does on them.

This is not a test and draws nothing. `--learner 1` is the frozen learner
(tools/keyerlearn.py), run only for the score before.

SPDX-License-Identifier: Apache-2.0
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import learn_pool as lp      # noqa: E402
import learn_regress as reg  # noqa: E402
import learn_rig as lr       # noqa: E402

# docs/LEARN.md 11: drawn, run once, failed. Known since, so practice only.
FAILED = ["arm_etmv3", "tlc5620", "dcf77", "sbus_futaba", "sipi", "graycode", "ir_nec", "em4305",
          "rc_encode", "spdif", "morse", "t55xx"]
FROZEN_SHA = "5eef85449c4dedab53a0bdc6a24f30db921948a85ff24736b3cde884c47d7a29"
FILES = {1: ["keyerlearn.py"], 2: ["keyerlearn2.py", "keyerlearn.py"]}
CHIP = ["keyerasm.py", "keyer_isa.py", "keyersim.py"]


def default_ids(synth=True):
    return reg.default_ids(synth) + FAILED


def allowed(jid):
    passed = set(lp.draw(lp.DRAW_R)) - set(FAILED)
    if jid in passed:
        raise SystemExit("%s passed the first test and is not practice material (docs/LEARN2.md)" % jid)


def learn(which, recordings, outdir, timeout, files=HERE):
    """The learner apart: learn_rig.learn() with the second learner's files,
    taken from `files` (a copy made when the run began)."""
    os.makedirs(outdir, exist_ok=True)
    for f in ("program.s", "description.md", "result.json"):
        if os.path.exists(os.path.join(outdir, f)):
            os.remove(os.path.join(outdir, f))
    t = time.time()
    with tempfile.TemporaryDirectory(prefix="keyerlearn_") as d:
        for f in FILES[which] + CHIP:
            shutil.copy(os.path.join(files, f), d)
        shutil.copy(recordings, os.path.join(d, "recordings.json"))
        try:
            p = subprocess.run([sys.executable, "-I", FILES[which][0], "recordings.json", "out"], cwd=d,
                               capture_output=True, text=True, timeout=timeout, env={"PATH": "/usr/bin:/bin"})
            log = p.stdout + p.stderr
            try:
                with open(os.path.join(d, "out", "result.json")) as f:
                    r = json.load(f)
            except (OSError, ValueError):
                r = dict(status="crashed", reason=log.strip()[-400:])
        except subprocess.TimeoutExpired:
            r, log = dict(status="timeout", reason="stopped at %d s" % timeout), ""
        for f in ("program.s", "description.md", "result.json"):
            src = os.path.join(d, "out", f)
            if os.path.exists(src):
                shutil.copy(src, outdir)
        with open(os.path.join(outdir, "learner.log"), "w") as f:
            f.write(log)
    prog = os.path.join(outdir, "program.s")
    r["program"] = open(prog).read() if r.get("status") == "learned" and os.path.exists(prog) else None
    r["seconds"] = round(time.time() - t, 1)
    return r


def one(jid, d, which, timeout, shuffle=False, files=HERE, seed=lr.DEV_R):
    lr.QUICK = True
    row = dict(id=jid, status="rig error", reason="", passed=False, words=0, twin="", seconds=0)
    t0 = time.time()
    try:
        c = lr.case(jid)
        rec = os.path.join(d, "rec", jid + ".json")
        if not os.path.exists(rec):
            f = lr.recordings_file(c, seed, quick=True)
            tmp = rec + ".%d" % os.getpid()
            with open(tmp, "w") as fh:
                json.dump(f, fh, separators=(",", ":"))
            os.replace(tmp, rec)
        if shuffle:
            with open(rec) as fh:
                g = lr.shuffled(json.load(fh))
            rec = os.path.join(d, "rec", jid + ".shuffled.json")
            with open(rec, "w") as fh:
                json.dump(g, fh, separators=(",", ":"))
        r = learn(which, rec, os.path.join(d, "out%d%s" % (which, "s" if shuffle else ""), jid), timeout, files)
        row.update(status=r["status"], reason=str(r.get("reason", ""))[:600], seconds=r["seconds"], by=r.get("by", ""))
        if r["program"]:
            ck = lr.check(c, r["program"], seed)
            row.update(passed=ck["passed"], words=ck["words"], trials=[p for p, _ in ck["trials"]],
                       judge=next((x for p, x in ck["trials"] if not p), "")[:300], error=ck.get("error"))
            if not ck.get("error"):
                w = lr.assemble_text(r["program"], c.CLK_HZ)
                row["twin"] = lr.twin(c, w, lr.trial_messages(c, seed, 1), tol=2)[1][:200]
                if ck["passed"] and not shuffle and not getattr(c, "SYNTH", False):
                    ch = lr.changed_message(c, w, seed)
                    row["changed_rejected"] = bool(ch["held"])
    except Exception as e:
        row["reason"] = "%s: %s" % (type(e).__name__, e)
    row["total"] = round(time.time() - t0, 1)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--learner", type=int, choices=(1, 2), default=2)
    ap.add_argument("--compare")
    ap.add_argument("--no-synth", action="store_true")
    ap.add_argument("--shuffle", action="store_true", help="the shuffled-labels control: every case must decline or fail")
    ap.add_argument("--seed", default=lr.DEV_R, help="other messages, for the recordings and the trials: any name that begins with `dev`; "
                    "use a directory of its own")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("-j", type=int, default=3)
    args = ap.parse_args()
    os.nice(15)                    # other sessions work on this computer
    if os.environ.get("KEYER_LEARN_RUN"):
        raise SystemExit("practice only")
    if not args.seed.startswith("dev"):
        raise SystemExit("practice only: the seed's name begins with `dev`")
    import hashlib
    with open(os.path.join(HERE, "keyerlearn.py"), "rb") as fh:
        if hashlib.sha256(fh.read()).hexdigest() != FROZEN_SHA:
            raise SystemExit("tools/keyerlearn.py is not the frozen learner")
    ids = args.ids or default_ids(not args.no_synth)
    for j in ids:
        allowed(j)
    os.makedirs(os.path.join(args.dir, "rec"), exist_ok=True)
    files = os.path.join(args.dir, "learner%d" % args.learner)
    shutil.rmtree(files, ignore_errors=True)
    os.makedirs(files)
    for f in FILES[args.learner] + CHIP:
        shutil.copy(os.path.join(HERE, f), files)
    # the longest cases first (as an earlier table timed them), so that none is left to run alone at the end
    took = {}
    if args.compare and os.path.exists(args.compare):
        with open(args.compare) as fh:
            took = dict((j, r.get("total", r["seconds"])) for j, r in json.load(fh).items())
    rows = {}
    with ProcessPoolExecutor(args.j) as ex:
        fs = [ex.submit(one, j, args.dir, args.learner, args.timeout, args.shuffle, files, args.seed)
              for j in sorted(ids, key=lambda j: -took.get(j, 0))]
        for f in as_completed(fs):
            r = f.result()
            rows[r["id"]] = r
            why = r.get("judge") or r.get("error") or (r["reason"] if r["status"] != "learned" else r["twin"])
            print("%-16s %-9s %-4s %4s words %6.1fs %s  %s" % (
                r["id"], r["status"], "PASS" if r["passed"] else "fail", r["words"] or "-", r["seconds"],
                "" if r.get("changed_rejected", True) else "CHANGED MESSAGE ACCEPTED", " ".join(str(why).split())[:150]), flush=True)
    rows = {j: rows[j] for j in ids}
    print("TOTAL: %d of %d pass" % (sum(r["passed"] for r in rows.values()), len(rows)))
    print("not passing: %s" % ", ".join(j for j in rows if not rows[j]["passed"]))
    if args.compare:
        with open(args.compare) as fh:
            old = json.load(fh)
        print("WORSE: %s" % (", ".join(j for j in rows if old.get(j, {}).get("passed") and not rows[j]["passed"]) or "none"))
        print("BETTER: %s" % (", ".join(j for j in rows if j in old and rows[j]["passed"] and not old[j]["passed"]) or "none"))
    name = "table%d%s%s.json" % (args.learner, "s" if args.shuffle else "", "_part" if args.ids else "")
    with open(os.path.join(args.dir, name), "w") as fh:
        json.dump(rows, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
