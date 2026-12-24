"""Each page request -> `python3 tools/playground.py run ID ... --json` with a given Python.
usage: cli_sweep.py PYTHON REQUESTS.json OUT.json"""
import json, subprocess, sys, os, tempfile
W = os.path.dirname(os.path.abspath(__file__))
PG = os.path.join(W, "repo", "tools", "playground.py")
py, reqf, outf = sys.argv[1:4]
out = []
for r in json.load(open(reqf)):
    args = [r["id"]]
    if r.get("flip"): args.append("--flip")
    if r.get("bit") and r["bit"] != "stop": args += ["--bit", r["bit"]]
    if r.get("text") is not None: args += ["--text", r["text"]]
    if r.get("source") is not None:
        fd, p = tempfile.mkstemp(suffix=".s", dir=W); os.write(fd, r["source"].encode("utf-8")); os.close(fd)
        args += ["--source", p]
    p = subprocess.run(["nice", "-n", "19", py, PG, "run"] + args + ["--json"], capture_output=True, text=True)
    try:
        res = json.loads(p.stdout)
    except Exception:
        res = {"_unparsed": p.stdout[-500:]}
    res["_exit"] = p.returncode
    res["_stderr"] = p.stderr[-600:]
    res["_argv"] = args
    out.append(res)
    print(r["id"], r.get("flip"), r.get("bit"), repr(r.get("text")), p.returncode, file=sys.stderr, flush=True)
json.dump(out, open(outf, "w"))
