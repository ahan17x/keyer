#!/usr/bin/env python3
"""Compare the instruction tables of docs/isa.md with tools/keyer_isa.py.

Usage (from the repo root):  python3 review/p4/check_isa_md.py [docs/isa.md]
Reads only; prints every mismatch and a summary.
"""
import re, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import keyer_isa as K

path = sys.argv[1] if len(sys.argv) > 1 else "docs/isa.md"
text = open(path).read()
sec4 = text.split("## 4. Instruction list")[1].split("## 5. Timing recipes")[0]

doc = {}          # mnemonic -> (section, f or None, row)
section = None
for line in sec4.splitlines():
    m = re.match(r"### (.*)", line)
    if m:
        section = m.group(1)
        continue
    if not line.startswith("|") or line.startswith("|---"):
        continue
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    for c in cells[:2]:
        for span in re.findall(r"`([^`]*)`", c):
            for name in re.findall(r"\b([A-Z][A-Z0-9]+)\b", span):
                if name not in ("NOW", "DEADLINE", "PC", "LR"):
                    doc.setdefault(name, (section, cells[0], line))
        for name in re.findall(r"/ `?([A-Z][A-Z0-9]+)`?", c):   # aliases "/ `BZ`"
            doc.setdefault(name, (section, cells[0], line))

names = set(K.BY_NAME)
aliases = set(K.ALIASES)
docnames = set(doc)
print("keyer_isa.py: %d instructions, %d aliases" % (len(names), len(aliases)))
print("isa.md section 4: %d mnemonics found" % len(docnames))
print("in the table, not in isa.md :", sorted(names - docnames))
print("aliases not in isa.md       :", sorted(aliases - docnames))
print("in isa.md, not in the table :", sorted(docnames - names - aliases - {"LDW"}))

# sub-opcode check where the doc row starts with a number
bad = 0
for n in sorted(names & docnames):
    ins = K.BY_NAME[n]
    first = doc[n][1]
    m = re.match(r"^(\d+)(?:,|$)", first)
    if m and ins.sub is not None and int(m.group(1)) != ins.sub:
        print("SUB MISMATCH", n, "doc", first, "table", ins.sub); bad += 1
    row = doc[n][2]
    # blocking column
    if ins.blocking and "blocking" not in row and n not in ("DELAY",):
        print("BLOCKING not stated in row:", n); bad += 1
    if not ins.blocking and "blocking" in row:
        print("row says blocking, table does not:", n); bad += 1
print("sub-opcode/blocking mismatches:", bad)

# the list of blocking instructions in section 1 against the table
blk = sorted(i.name for i in K.INSTRUCTIONS if i.blocking)
intro = text.split("## 1. Machine model")[1].split("### Pin space")[0]
print("blocking in the table (%d): %s" % (len(blk), " ".join(blk)))
print("blocking instructions section 1 does not name:",
      [b for b in blk if not re.search(r"\b%s\b" % b, intro)
       and not (b.endswith("T") and b[:-1] in blk and "timeout forms" in intro and not b.startswith("SER"))])
print("ISA_VERSION in the table:", K.ISA_VERSION, "| isa.md title:", text.splitlines()[0])
