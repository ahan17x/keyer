"""Fill a round 2 brief (docs/ROUND2.md section 6):
  FACTORY_WORK=<folder> python3 scripts/round2/brief.py judge|writer ORDER [NOTE]
The protocol is the draw's; the brief is printed. The judge's source line
comes from the pool's row."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tools"))
import round2  # noqa: E402

work = os.environ.get("FACTORY_WORK") or sys.exit("brief.py: set FACTORY_WORK")
kind, order = sys.argv[1], int(sys.argv[2])
note = sys.argv[3] if len(sys.argv) > 3 else ""
e = round2.drawn()[order - 1]
base = "%s/r2-%02d-%s" % (work, order, e["pyid"])
row = re.search(r"(?m)^\| %d \| `[^`]+` \| [^|]+ \| (.*) \|$" % e["n"], round2.doc()).group(1)
with open(os.path.join(HERE, kind + "_brief.md")) as f:
    t = f.read()
src = "%s\n(the copy: `%s/sources/*/%s.*`)" % (row, work, e["id"])
for k, v in dict(order=order, id=e["id"], pyid=e["pyid"], name=e["name"], repo=REPO, J=base + "/judge",
                 S=base + "/sandbox", fw=e["pyid"] + ".s", source=src, note=note,
                 decoders=os.path.expanduser("~/.cache/keyer-sigrok/71f4514")).items():
    t = t.replace("{%s}" % k, str(v))
print(t)
