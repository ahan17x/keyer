"""One protocol of round 2 through its steps (docs/ROUND2.md section 4):
  FACTORY_WORK=<folder> python3 scripts/round2/r2.py CMD ORDER [...]
  brief ORDER            write the judge writer's brief to <base>/judge_brief.md
  seal ORDER [WHY]       record the judge's and TASK.md's SHA-256 in
                         docs/round2_sealed.tsv; build the sandbox and the
                         writer's brief if there is none. Commit and push
                         before the writer starts. A judge fixed later is
                         sealed again with WHY.
  handin ORDER N         keep hand-in N, judge it, append to <base>/results.log
  land ORDER [fail]      copy judge, task sheet, facts and firmware to the repo
  rtl ORDER              the judge's rtl_case on the RTL in lockstep
  record ORDER JSON      add or change the protocol's entry in
                         docs/round2_results.json; rewrite docs/ROUND2.md
<base> is <folder>/r2-<NN>-<pyid>."""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PY = os.path.join(REPO, ".venv", "bin", "python")
SEALED = os.path.join(REPO, "docs", "round2_sealed.tsv")
FACTS = os.path.join(REPO, "docs", "FACTS_PROTOCOLS.md")
sys.path.insert(0, os.path.join(REPO, "tools"))
import round2  # noqa: E402

work = os.path.expanduser(os.environ.get("FACTORY_WORK") or sys.exit("r2.py: set FACTORY_WORK"))
if len(sys.argv) < 3:
    sys.exit(__doc__)
cmd, k, rest = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
e = round2.drawn()[k - 1]
pyid = e["pyid"]
base = "%s/r2-%02d-%s" % (work, k, pyid)
judge, sandbox = base + "/judge", base + "/sandbox"
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
jfile = "%s/test_judge_%s.py" % (judge, pyid)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def landed():
    """The firmware and judge now in the repo, by SHA-256."""
    return "firmware %s judge %s" % (sha("%s/fw/round2/%s.s" % (REPO, pyid))[:16],
                                     sha("%s/tools/judges_r2/test_judge_%s.py" % (REPO, pyid))[:16])


def brief(kind, out):
    with open(out, "w") as f:
        subprocess.check_call([PY, HERE + "/brief.py", kind, str(k)] + rest[:0], stdout=f)
    print(out)


if cmd == "brief":
    os.makedirs(judge, exist_ok=True)
    brief("judge", base + "/judge_brief.md")
elif cmd == "seal":
    new = not os.path.exists(SEALED)
    with open(SEALED, "a") as f:
        if new:
            f.write("utc\torder\tid\tjudge_sha256\ttask_sha256\twhy\n")
        f.write("\t".join([now(), str(k), e["id"], sha(jfile), sha(judge + "/TASK.md"), " ".join(rest) or "before the writer"]) + "\n")
    if not os.path.exists(sandbox):
        subprocess.check_call(["bash", REPO + "/scripts/factory_sandbox.sh", sandbox, judge + "/TASK.md"], stdout=subprocess.DEVNULL)
        brief("writer", base + "/writer_brief.md")
    print("%d lines in TASK.md, %d in the judge" % tuple(sum(1 for _ in open(p)) for p in (judge + "/TASK.md", jfile)))
elif cmd == "handin":
    n = int(rest[0])
    d = "%s/handins/%d/round2" % (base, n)
    os.makedirs(d, exist_ok=True)
    fw = "%s/%s.s" % (d, pyid)
    if not os.path.exists(fw):                       # a kept hand-in is never overwritten
        shutil.copy("%s/work/%s.s" % (sandbox, pyid), fw)
    p = subprocess.run([PY, HERE + "/judge.py", judge, os.path.dirname(d)], capture_output=True, text=True)
    with open(sandbox + "/runs.log") as f:
        runs = sum(1 for _ in f)
    out = "== hand-in %d judged %s, firmware %s, judge %s, %d simulator runs so far\n%s%s" % (
        n, now(), sha(fw)[:16], sha(jfile)[:16], runs, p.stdout, p.stderr)
    print(out)
    with open(base + "/results.log", "a") as f:
        f.write(out + "\n")
    sys.exit(p.returncode)
elif cmd == "land":
    failed = rest[:1] == ["fail"]
    for d in ("tools/judges_r2/tasks", "fw/round2" + ("/fail" if failed else "")):
        os.makedirs(os.path.join(REPO, d), exist_ok=True)
    shutil.copy(jfile, os.path.join(REPO, "tools/judges_r2"))
    shutil.copy(judge + "/TASK.md", os.path.join(REPO, "tools/judges_r2/tasks", pyid + ".md"))
    last = sorted(glob.glob(base + "/handins/*/round2/%s.s" % pyid))[-1]
    shutil.copy(last, os.path.join(REPO, "fw/round2" + ("/fail" if failed else ""), pyid + ".s"))
    with open(FACTS) as f:
        t = f.read()
    head = "## Round 2 order %d: `%s`" % (k, e["id"])
    if head not in t:
        with open(judge + "/facts.md") as f:
            body = f.read().strip().split("\n", 1)[1].replace("\n## ", "\n### ")
        with open(FACTS, "w") as f:
            f.write(t.rstrip("\n") + "\n\n%s\n%s\n" % (head, body.rstrip()))
    print("landed", last)
elif cmd == "rtl":
    env = dict(os.environ, KEYER_JUDGES="judges_r2", KEYER_CATALOGUE=pyid, PWD=REPO + "/test",   # the makefile reads PWD
               PATH=os.path.join(REPO, ".venv", "bin") + ":" + os.environ["PATH"])
    xml = "sim_build/round2_%s/results.xml" % pyid
    os.makedirs(os.path.join(REPO, "test", os.path.dirname(xml)), exist_ok=True)
    p = subprocess.run(["make", "SIM_BUILD=sim_build/round2_" + pyid, "COCOTB_RESULTS_FILE=" + xml,
                        "COCOTB_TEST_MODULES=test_catalogue"], cwd=REPO + "/test", env=env, capture_output=True, text=True)
    c = subprocess.run([PY, "-m", "cocotb_tools.check_results", xml], cwd=REPO + "/test", capture_output=True, text=True)
    print("\n".join((p.stdout + p.stderr).splitlines()[-14:]))
    ok = p.returncode == 0 and c.returncode == 0 and "PASS=1" in p.stdout
    print("RTL %s %s" % (pyid, "pass" if ok else "FAIL\n" + c.stdout[-600:]))
    with open(base + "/rtl.log", "a") as f:
        f.write("%s %s %s\n" % (now(), "pass" if ok else "FAIL", landed()))
    sys.exit(0 if ok else 1)
elif cmd == "record":
    if json.loads(rest[0]).get("rtl") == "pass":             # FB-073
        with open(base + "/rtl.log") as f:
            last = f.read().splitlines()[-1]
        if not last.endswith("pass " + landed()):
            sys.exit("the last RTL run is not a pass of what is in the repo: " + last)
    res = round2.results()
    old = [x for x in res if x["order"] == k]
    x = old[0] if old else {"order": k, "id": e["id"], "pyid": pyid}
    if not old:
        res.append(x)
    x.update(json.loads(rest[0]))
    with open(round2.RESULTS, "w") as f:
        f.write(json.dumps(sorted(res, key=lambda y: y["order"]), indent=1) + "\n")
    subprocess.check_call([PY, REPO + "/tools/round2.py", "write"])
else:
    sys.exit(__doc__)
