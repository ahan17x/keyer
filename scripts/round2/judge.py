"""Judge one hand-in of round 2, its tests in parallel, one process a test:
  python3 scripts/round2/judge.py JUDGE_DIR FW_DIR [-j 4] [-k WORD]
JUDGE_DIR holds test_judge_<id>.py; FW_DIR holds round2/<id>.s (KEYER_FW_DIR).
Every test of the file is run. Prints one line per test and the failing
tests' last lines, and exits 1 if one did not pass."""
import argparse
import concurrent.futures as cf
import glob
import os
import re
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, ".venv", "bin", "python")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_dir")
    ap.add_argument("fw_dir")
    ap.add_argument("-j", type=int, default=4)       # the machine is shared: 4 of its 8 cores
    ap.add_argument("-k", default="")
    a = ap.parse_args()
    env = dict(os.environ, KEYER_FW_DIR=os.path.abspath(a.fw_dir), KEYER_JUDGES="judges_r2",
               KEYER_REQUIRE_SIGROK="1", PYTHONPATH=os.path.join(REPO, "tools"))
    path, = glob.glob(os.path.join(a.judge_dir, "test_judge_*.py"))
    base = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    d = os.path.dirname(os.path.abspath(path))
    p = subprocess.run(base + ["--collect-only", os.path.basename(path)], cwd=d, env=env, capture_output=True, text=True)
    ids = [l for l in p.stdout.splitlines() if "::" in l and a.k in l]
    if p.returncode or not ids:
        sys.exit("no tests collected:\n" + p.stdout + p.stderr)

    def one(t):
        t0 = time.time()
        r = subprocess.run(base + ["-rs", t], cwd=d, env=env, capture_output=True, text=True, timeout=1200)
        ok = r.returncode == 0 and re.search(r"\b1 passed", r.stdout) is not None      # a skip is not a pass
        return t, ok, time.time() - t0, r.stdout + r.stderr
    t0, bad = time.time(), []
    with cf.ThreadPoolExecutor(a.j) as ex:
        for t, ok, s, out in ex.map(one, ids):
            print("%-4s %5.1f s  %s" % ("pass" if ok else "FAIL", s, t.split("::", 1)[1]))
            if not ok:
                bad.append((t, out))
    for t, out in bad:
        e = [l for l in out.splitlines() if l.startswith(("E ", "FAILED", "SKIPPED"))]
        print("\n== %s\n%s" % (t.split("::", 1)[1], "\n".join(l[:400] for l in e[:12]) or out[-1500:]))
    print("\n%d of %d passed, %.0f s" % (len(ids) - len(bad), len(ids), time.time() - t0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
