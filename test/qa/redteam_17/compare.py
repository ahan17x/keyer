"""Compare Pyodide results (pyo.mjs output) with CLI results (cli_sweep.py output), field by field (core: no 'seconds')."""
import json, sys, hashlib
reqs = json.load(open(sys.argv[1])); pyo = json.load(open(sys.argv[2]))["results"]; cli = json.load(open(sys.argv[3]))
same = diff = 0
for q, a, b in zip(reqs, pyo, cli):
    a = {k: v for k, v in a.items() if k not in ("seconds", "_ms")}
    b = {k: v for k, v in b.items() if not k.startswith("_")}
    tag = "%s flip=%s bit=%s text=%r typed=%s" % (q["id"], q["flip"], q.get("bit"), q.get("text"), q.get("source") is not None)
    if a == b:
        same += 1
        h = hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest()[:12]
        print("SAME", tag, h, ("error: " + a["error"][:60]) if "error" in a else "")
    else:
        diff += 1
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        print("DIFF", tag, keys, {k: (str(a.get(k))[:100], str(b.get(k))[:100]) for k in keys})
print("same %d diff %d" % (same, diff))
