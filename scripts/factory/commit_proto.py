"""Fill the docs for one judged protocol: python3 scripts/factory/commit_proto.py '<json>' (docs/FACTORY.md, "Resuming")."""
import re, sys, json
import os
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The facts file to take sections from: by default the repo's own, after the
# judge's facts.md has been appended to it (docs/FACTORY.md, "Resuming").
FULL = os.environ.get("FACTS_FULL", REPO + "/docs/FACTS_PROTOCOLS.md")
a = json.loads(sys.argv[1])
k, pid = a["order"], a["id"]
# FACTS_PROTOCOLS: everything up to and including section "Order k"
full = open(FULL).read()
SPLIT = r"(?m)^(?=## (?:Order \d+|Brief item|Tier 2 order|Upstream drafts)[^\n]*\n)"
def num(t):
    m = re.match(r"## Order (\d+):", t)
    return int(m.group(1)) if m else None
parts = re.split(SPLIT, full)
head, secs = parts[0], parts[1:]
cur = open(REPO + "/docs/FACTS_PROTOCOLS.md").read()
cparts = re.split(SPLIT, cur)
have = {num(t) for t in cparts[1:] if num(t) is not None}
have_other = {t.split("\n", 1)[0] for t in cparts[1:] if num(t) is None}
k_other = a.get("section") or ("## Tier 2 order T%d:" % k if a.get("tier") == 2 else None)      # a section header for a protocol outside the pool
keep = [t for t in secs if num(t) is not None and num(t) in have | ({k} if isinstance(k, int) else set())]
keep.sort(key=num)
keep += [t for t in secs if num(t) is None and (t.split("\n", 1)[0] in have_other or (k_other is not None and t.split("\n", 1)[0].startswith(k_other)))]
new = head + "".join(t if t.endswith("\n\n") else t.rstrip("\n") + "\n\n" for t in keep)
open(REPO + "/docs/FACTS_PROTOCOLS.md", "w").write(new.rstrip("\n") + "\n")
# PROTOCOLS.md row
p = REPO + "/docs/PROTOCOLS.md"; s = open(p).read()
tier = a.get("tier", 1)
if tier == 2:
    pat = re.compile(r"^\| T%d \| (\d+) \| `%s` \| (`[^`]+`) \|.*$" % (k, re.escape(pid)), re.M)
    m = pat.search(s); assert m, pid
    row = "| T%d | %s | `%s` | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
        k, m.group(1), pid, m.group(2), a["status"], a.get("reason", ""), a["judge"], a["clock"], a["words"], a["rate"], a["runs"], a["handins"], a["tag"])
else:
    pat = re.compile(r"^\| %d \| (\d+) \| `%s` \|.*$" % (k, re.escape(pid)), re.M)
    m = pat.search(s); assert m, pid
    row = "| %d | %s | `%s` | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
        k, m.group(1), pid, a["status"], a.get("reason", ""), a["judge"], a["clock"], a["words"], a["rate"], a["runs"], a["handins"], a["tag"])
s = s[:m.start()] + row + s[m.end():]
open(p, "w").write(s)
# heldout.md row (first five)
if a.get("tier", 1) == 1 and k <= 5:
    p = REPO + "/docs/heldout.md"; s = open(p).read()
    pat = re.compile(r"^\| %d \| (\d+) \| `%s` \|.*$" % (k, re.escape(pid)), re.M)
    m = pat.search(s); assert m
    h = a["heldout"]
    row = "| %d | %s | `%s` | %s | %s | %s | %s | %s | %s | %s | %s |" % (k, m.group(1), pid, h["fw"], h["model"], h["sigrok"], h["rtl"], h["fpga"], a["tag"], h["result"], h["time"])
    s = s[:m.start()] + row + s[m.end():]
    open(p, "w").write(s)
# FACTORY_LOG worklog line. FACTORY_LOG.md is a development process file,
# not in the public repository (repo move Q3, P5): skipped when absent.
p = REPO + "/docs/FACTORY_LOG.md"
if os.path.exists(p):
    s = open(p).read()
    s = s.rstrip("\n") + "\n" + a["log"].rstrip("\n") + "\n"
    open(p, "w").write(s)
else:
    print("docs/FACTORY_LOG.md absent: log line skipped")
# FACTORY tally: passes +1 in tier 1
p = REPO + "/docs/FACTORY.md"; s = open(p).read()
def bump(s, label, col):
    """Add 1 to column col (1, 2 or 3: the tier) of the tally line `label`."""
    m = re.search(r"^(%s.*?)(\d+)(\s+)(\d+)(\s+)(\d+)$" % re.escape(label), s, re.M)
    v = [int(m.group(2)), int(m.group(4)), int(m.group(6))]
    w = [len(m.group(2)), len(m.group(4)), len(m.group(6))]
    v[col - 1] += 1
    cells = [str(x) for x in v]
    line = m.group(1) + cells[0] + " " * max(1, len(m.group(3)) + w[1] - len(cells[1])) + cells[1] + " " * max(1, len(m.group(5)) + w[2] - len(cells[2])) + cells[2]
    return s[:m.start()] + line + s[m.end():]
if a["status"] == "pass":
    s = bump(s, "Passes", tier)
elif a["status"] == "fail":
    s = bump(s, a["reason"] + " ", tier)
    s = bump(s, "Fails", tier)
# The status block's pool line. The public repository's FACTORY.md has no
# status block (repo move Q3): skipped when the line is absent.
label = "Tier 2:" if tier == 2 else "Pool:"
m = re.search(r"^%s.*$" % re.escape(label), s, re.M)
if m:
    s = s[:m.start()] + "%-10s%s" % (label, a["pool_line"]) + s[m.end():]
else:
    print("FACTORY.md has no '%s' status line: skipped" % label)
open(p, "w").write(s)
print("ok", pid)
