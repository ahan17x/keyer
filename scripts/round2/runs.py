#!/usr/bin/env python3
"""Fill the gate-level and SDF columns of round 2 from a finished GitHub run.

    runs.py gl RUN     a gl_catalogue run (judges=judges_r2)
    runs.py sdf RUN    a gl_sdf_ext run (judges=judges_r2), three corners

Reads the run's own result files (cocotb's XML), not its summary. A result
counts only if the firmware and the judge at the run's commit are the ones
docs/round2_results.json names. A protocol the run did not reach is left
alone and named; a failure is written as one."""
import glob, hashlib, json, os, subprocess, sys, tempfile
import xml.etree.ElementTree as ET

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools"))
import round2  # noqa: E402

CORNERS = ("fast", "typ", "slow")


def at(commit, path):
    b = subprocess.run(["git", "show", "%s:%s" % (commit, path)], cwd=REPO, capture_output=True, check=True).stdout
    return hashlib.sha256(b).hexdigest()[:16]


def passed(path):
    cases = ET.parse(path).getroot().findall(".//testcase")
    return bool(cases) and not any(c.find(t) is not None for c in cases for t in ("failure", "error", "skipped"))


def verdicts(directory, pyid, kind):
    """{corner or "": passed} for one protocol, from the downloaded artifacts."""
    out = {}
    pre = "gl_catalogue_shard_" if kind == "gl" else "gl_sdf_ext_"
    for p in glob.glob(os.path.join(directory, pre + "*", "**", "results_%s.xml" % pyid), recursive=True):
        art = os.path.relpath(p, directory).split(os.sep)[0]
        out["" if kind == "gl" else art[len(pre):].split("_")[0]] = passed(p)
    return out


def main(kind, run):
    info = json.loads(subprocess.check_output(["gh", "run", "view", run, "--json", "status,headSha,workflowName"], cwd=REPO))
    want = {"gl": "gl_catalogue", "sdf": "gl_sdf_ext"}[kind]
    if info["status"] != "completed" or info["workflowName"] != want:
        sys.exit("run %s: %s, %s" % (run, info["workflowName"], info["status"]))
    res = round2.results()
    with tempfile.TemporaryDirectory() as d:
        subprocess.check_call(["gh", "run", "download", run, "-D", d], cwd=REPO)
        for e in res:
            if e["status"] != "pass":
                continue
            v = verdicts(d, e["pyid"], kind)
            if not v:
                print("%2d %-14s not in this run" % (e["order"], e["pyid"]))
                continue
            for f, key in (("fw/round2/%s.s", "fw_sha256"), ("tools/judges_r2/test_judge_%s.py", "judge_sha256")):
                if at(info["headSha"], f % e["pyid"]) != e[key]:
                    sys.exit("%s: the run's %s is not the recorded one" % (e["pyid"], f % e["pyid"]))
            if kind == "gl":
                e["gl"] = "pass" if v[""] else "FAIL"
            else:
                bad = [c for c in CORNERS if not v.get(c)]
                e["sdf"] = "pass" if not bad else "FAIL (%s)" % ", ".join(
                    c if c in v else c + ": no result" for c in bad)
            e[kind + "_run"] = int(run)
            print("%2d %-14s %s" % (e["order"], e["pyid"], e[kind]))
    with open(round2.RESULTS, "w") as f:
        f.write(json.dumps(res, indent=1) + "\n")
    subprocess.check_call([sys.executable, os.path.join(REPO, "tools", "round2.py"), "write"])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("gl", "sdf"):
        sys.exit(__doc__)
    main(*sys.argv[1:])
