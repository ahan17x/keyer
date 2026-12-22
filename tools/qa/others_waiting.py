#!/usr/bin/env python3
"""Exit 0 if a workflow run of another branch has a job waiting for a
runner, 1 if none, 2 on an API error (treated as "none" by callers).

QA's farm yields to the other sessions (Ahan, 2026-12-22: the hardware
session's evidence runs first, then the firmware session's CI, then the
farm). A run whose jobs are all running, or that waits on its own
concurrency group, does not count: only a job in state `queued` for more
than --grace seconds, in a run whose branch is not --own.

    python3 tools/qa/others_waiting.py --repo OWNER/NAME --own qa [--grace 120] [-v]
Needs `gh` with a token (GH_TOKEN).
"""
import argparse
import datetime as dt
import json
import subprocess
import sys


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--own", default="qa")
    ap.add_argument("--grace", type=int, default=120)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    try:
        runs = []
        for st in ("queued", "in_progress"):
            runs += api("repos/%s/actions/runs?status=%s&per_page=50" % (a.repo, st))["workflow_runs"]
        for r in runs:
            if r["head_branch"] == a.own:
                continue
            for j in api("repos/%s/actions/runs/%d/jobs?filter=latest&per_page=100" % (a.repo, r["id"]))["jobs"]:
                if j["status"] != "queued":
                    continue
                t = dt.datetime.fromisoformat((j.get("created_at") or r["created_at"]).replace("Z", "+00:00"))
                if (now - t).total_seconds() >= a.grace:
                    if a.v:
                        print("waiting: %s %s (%s) job %s since %s" % (r["name"], r["head_branch"], r["id"], j["name"], t))
                    return 0
    except (subprocess.CalledProcessError, KeyError, ValueError) as e:
        if a.v:
            print("error: %r" % e, file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
