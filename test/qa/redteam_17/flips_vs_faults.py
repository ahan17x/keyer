"""The page's flip (start + width) for each rig entry vs docs/faults.md section 6.3's recorded flip and outcome."""
import json, re
reqs = json.load(open("req_rig.json")); pyo = json.load(open("out_rig.json"))["results"]
text = open("repo/docs/faults.md").read()
sec = text.split("\n### 6.3 ", 1)[1].split("\n### ", 1)[0]
rec = {}
for ln in sec.splitlines():
    c = [x.strip() for x in ln.strip().strip("|").split("|")]
    if len(c) >= 5 and c[0].startswith("`"):
        rec[c[0].strip("`")] = (c[2].strip("*"), c[4])
n = bad = 0
for q, r in zip(reqs, pyo):
    if not q["flip"]: continue
    n += 1
    f = r["flip"]; got = "%d + %d" % (f["start"], f["width"])
    out, want = rec[q["id"]]
    ok = got == want and out == r["outcome"]
    bad += not ok
    print("%-14s page %-13s faults.md %-13s outcome page %-7s faults.md %-7s %s" % (q["id"], got, want, r["outcome"], out, "" if ok else "<-- DIFF"))
print(n, "flips,", bad, "differ")
