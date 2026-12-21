"""Fill the FACTORY.md briefs (docs/FACTORY.md, "Resuming"): python3 scripts/factory/brief.py judge|writer ORDER ID 'NAME' [first5 | tier2:LOWER]"""
import re, sys
import os
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Work folder for briefs, judges and sandboxes (outside the repo; set FACTORY_WORK).
# FB-019: no default. A brief built without it pointed two judge writers at
# $TMPDIR, away from the hand-ins and sandboxes.
F = os.environ.get("FACTORY_WORK")
if not F:
    sys.exit("brief.py: set FACTORY_WORK (docs/FACTORY.md, status block)")
DEC = os.environ.get("KEYER_SIGROK_DECODERS", os.path.expanduser("~/.cache/keyer-sigrok/71f4514"))
kind, order, pid, name = sys.argv[1:5]
extra = sys.argv[5] if len(sys.argv) > 5 else ""
first5 = extra == "first5"
lower = extra.split(":", 1)[1] if extra.startswith("tier2:") else ""
pyid = pid.replace("-", "_")
fwname = pyid + ".s"
pre = "t2-" if lower else ""
J = "%s/%s%02d-%s/judge" % (F, pre, int(order), pyid)
S = "%s/%s%02d-%s/sandbox" % (F, pre, int(order), pyid)
text = open(REPO + "/docs/FACTORY.md").read()
sec = "### Judge writer" if kind == "judge" else "### Writer"
body = text.split(sec, 1)[1]
body = re.split(r"\n### |\n## ", body, 1)[0]
lines = [l[2:] if l.startswith("> ") else ("" if l == ">" else None) for l in body.splitlines()]
brief = "\n".join(l for l in lines if l is not None).strip()
model = ""
if first5:
    m = re.search(r'The first five add: \*"(.*?)"\*', text, re.S)
    model = m.group(1).replace("\n", " ")
if lower:
    m = re.search(r'Tier 2 \(catalogue.md section 6\) adds: \*"(.*?)"\*', text, re.S)
    model = m.group(1).replace("\n", " ")
brief = brief.replace("{model}", model)
if lower:
    brief = brief.replace("catalogue: **{order}. `{id}`**", "catalogue, tier 2: **T2-{order}. `{id}`**")
if lower:  # tier 2's fact ids must not clash with the pool's (SK33 is rc_encode's)
    brief = brief.replace("`SK{order}", "`SKT{order}").replace("`K{order}", "`KT{order}")
for k, v in dict(order=order, id=pid, name=name, repo=REPO, decoders=DEC, J=J, S=S, fw=fwname, pyid=pyid, lower=lower).items():
    brief = brief.replace("{%s}" % k, v)
print(brief)
