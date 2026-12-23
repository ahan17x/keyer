#!/usr/bin/env python3
"""Words and slots by function, for every fw/*.s at $FW_REV (default origin/fw).

    python3 review/p2/classify.py                 # writes classes.csv, loops.csv; prints totals
    python3 review/p2/classify.py --show modbus.s # listing with the class of every word

Classification rules, in this order (first match wins):

 1. review/p2/tags.csv (hand-checked line ranges): crc, checksum, parity, bitrev.
 2. REV8 -> bitrev.
 3. timing: WAITD DELAY SETT SETD RDT RDCYC NOP BDR; the LDI/LDIH/MOV that
    loads the register of a SETT (the words directly before it that write
    that register); a counted loop whose body is only NOP/DELAY/WAITD (its
    DJNZ, and the LDI/LDIH of its counter directly before the loop).
 4. io: every pin instruction (SET CLR OEN OEF OD PP WRC RDC TSTP OUTR INR
    OUTB INB INW OUTOE and the pin waits WT0 WT1 WTR WTF with their timeout
    forms), the FIFO instructions (PUSH POP, T and NB forms), every
    serializer instruction (SER*), CAPC.
 5. shift (shifting and packing bits): SHL SHR RCL RCR SWAP SETC CLC and the
    logic instructions AND OR XOR NOT ANDI ORI XORI.
 6. state (protocol state and branching): every branch, jump, call and
    return (Bcc BP0 BP1 DJNZ JMP CALL RET JMPR RDLR), the compares (CMP CMPI
    TST), HALT START STOP RDS.
 7. data (constants, moves and arithmetic): LDI LDIH MOV ADD SUB ADC SBC
    ADDI INC DEC NEG. Not one of the brief's classes; kept apart so the
    other classes are not padded with it.

Slots. A thread has one slot every two core cycles (SEMANTICS 1, 2.1) and
every instruction costs one slot (DELAY n: 1 + n; a blocking instruction:
one per slot until it completes). loops.csv lists every innermost loop
that touches a pin or the serializer ("bit loop"), with its body's words
by class: the loop's own words plus, for each CALL in it, the words of the
called routine up to its first RET (one level). `slots` is that word count
plus the DELAY operands: the slots one iteration costs if every word runs
once and nothing blocks. `paced` says what sets the iteration's period:
`timer` (a WAITD in the body), `pin` (a pin wait: the other side's clock),
or `free` (the instruction count itself).
"""
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402
from ngrams import BRANCH, target  # noqa: E402

CLASSES = ["crc", "checksum", "parity", "bitrev", "shift", "timing", "state", "io", "data"]
TIMING = {"WAITD", "DELAY", "SETT", "SETD", "RDT", "RDCYC", "NOP", "BDR"}
PINOPS = {"SET", "CLR", "OEN", "OEF", "OD", "PP", "WRC", "RDC", "TSTP", "OUTR", "INR", "OUTB", "INB",
          "INW", "OUTOE", "WT0", "WT1", "WTR", "WTF", "WT0T", "WT1T", "WTRT", "WTFT"}
PINWAIT = {"WT0", "WT1", "WTR", "WTF", "WT0T", "WT1T", "WTRT", "WTFT"}
IO = PINOPS | {"PUSH", "POP", "PUSHT", "POPT", "PUSHNB", "POPNB", "CAPC",
               "SERCFG", "SERTX", "SERTXC", "SERRX", "SERST", "SERWT", "SERTXT", "SERTXCT",
               "SERRXT", "SERWTT", "SERI", "SERIC"}
SER = {n for n in IO if n.startswith("SER")}
SHIFT = {"SHL", "SHR", "RCL", "RCR", "SWAP", "SETC", "CLC", "AND", "OR", "XOR", "NOT", "ANDI", "ORI", "XORI"}
STATE = BRANCH | {"JMP", "CALL", "RET", "JMPR", "RDLR", "CMP", "CMPI", "TST", "HALT", "START", "STOP", "RDS"}
DATA = {"LDI", "LDIH", "MOV", "ADD", "SUB", "ADC", "SBC", "ADDI", "INC", "DEC", "NEG"}


def load_tags():
    tags = collections.defaultdict(list)
    with open(os.path.join(fwlib.HERE, "tags.csv")) as f:
        for row in csv.reader(l for l in f if not l.startswith("#")):
            if not row or row[0] == "file":
                continue
            tags[row[0]].append((int(row[1]), int(row[2]), row[3]))
    return tags


def classify(name, ins, tags):
    by = {x.addr: x for x in ins}
    cls = {}
    for x in ins:
        n = x.name
        cls[x.addr] = ("bitrev" if n == "REV8" else "timing" if n in TIMING else "io" if n in IO else
                       "shift" if n in SHIFT else "state" if n in STATE else "data" if n in DATA else "state")
    # loads that feed a SETT
    for x in ins:
        if x.name == "SETT":
            r = x.ops["rs"]
            a = x.addr - 1
            while a in by and by[a].name in ("LDI", "LDIH", "MOV") and by[a].ops.get("rd") == r:
                cls[a] = "timing"
                a -= 1
    # pure delay loops
    for x in ins:
        t = target(x)
        if x.name == "DJNZ" and t is not None and t <= x.addr:
            body = [by[a] for a in range(t, x.addr) if a in by]
            if all(b.name in ("NOP", "DELAY", "WAITD") for b in body):
                cls[x.addr] = "timing"
                a = t - 1
                while a in by and by[a].name in ("LDI", "LDIH") and by[a].ops.get("rd") == x.ops["rd"]:
                    cls[a] = "timing"
                    a -= 1
    for lo, hi, c in tags.get(name, []):
        hit = False
        for x in ins:
            if lo <= x.line <= hi:
                cls[x.addr] = c
                hit = True
        if not hit:
            sys.stderr.write("tags.csv: %s lines %d-%d match no word\n" % (name, lo, hi))
    return cls


def bit_loops(ins, cls):
    by = {x.addr: x for x in ins}
    spans = []
    for x in ins:
        t = target(x)
        if x.name in BRANCH and t is not None and t <= x.addr:
            spans.append((t, x.addr))
    # innermost: no other span strictly inside
    out = []
    for h, t in sorted(set(spans)):
        if any((h2, t2) != (h, t) and h <= h2 and t2 <= t for h2, t2 in spans):
            continue
        body = [by[a] for a in range(h, t + 1) if a in by]
        ext = list(body)
        for b in body:
            if b.name == "CALL":
                a = b.ops["addr"]
                seen = 0
                while a in by and seen < 64:
                    ext.append(by[a])
                    seen += 1
                    if by[a].name in ("RET", "JMP", "JMPR", "BRA", "HALT"):
                        break
                    a += 1
        names = {b.name for b in ext}
        if not names & (PINOPS | SER | {"BP0", "BP1"}):
            continue
        cnt = collections.Counter(cls[b.addr] for b in ext)
        slots = len(ext) + sum(b.ops["n"] for b in ext if b.name == "DELAY")
        paced = "timer" if "WAITD" in names else "pin" if names & PINWAIT else "free"
        out.append((by[h].line, by[t].line, len(body), len(ext), slots, paced, cnt))
    return out


def main():
    tags = load_tags()
    show = sys.argv[sys.argv.index("--show") + 1] if "--show" in sys.argv else None
    rows, loops = [], []
    tot = collections.Counter()
    for name, path in fwlib.programs():
        ins, syms, lines = fwlib.assemble(path)
        cls = classify(name, ins, tags)
        if show == name:
            for x in ins:
                print("%03X %-8s %4d %s" % (x.addr, cls[x.addr], x.line, x.text.strip()[:100]))
        c = collections.Counter(cls.values())
        tot.update(c)
        rows.append([name, len(ins)] + [c[k] for k in CLASSES])
        for (l0, l1, nb, ne, slots, paced, cnt) in bit_loops(ins, cls):
            loops.append([name, l0, l1, nb, ne, slots, paced] + [cnt[k] for k in CLASSES])
    if show:
        return
    with open(os.path.join(fwlib.HERE, "classes.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "words"] + CLASSES)
        w.writerows(rows)
        w.writerow(["TOTAL", sum(r[1] for r in rows)] + [tot[k] for k in CLASSES])
    with open(os.path.join(fwlib.HERE, "loops.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "first_line", "last_line", "loop_words", "words_with_callees", "slots_per_iteration",
                    "paced_by"] + CLASSES)
        w.writerows(loops)
    n = sum(tot.values())
    print("commit %s: %d programs, %d words" % (fwlib.rev_sha(), len(rows), n))
    print("| class | words | share | programs with any |")
    print("|---|---|---|---|")
    for i, k in enumerate(CLASSES):
        print("| %s | %d | %.1f%% | %d |" % (k, tot[k], 100.0 * tot[k] / n, sum(1 for r in rows if r[2 + i])))
    print("\nprograms with the most words in crc / checksum / parity / bitrev:")
    for i, k in enumerate(CLASSES[:4]):
        top = sorted(rows, key=lambda r: -r[2 + i])[:25]
        print("  %s: %s" % (k, ", ".join("%s %d" % (r[0][:-2], r[2 + i]) for r in top if r[2 + i])))
    lt = collections.Counter()
    for r in loops:
        for i, k in enumerate(CLASSES):
            lt[k] += r[7 + i]
    ln = sum(lt.values())
    print("\nbit loops: %d loops in %d programs, %d words (with callees); by paced_by: %s"
          % (len(loops), len({r[0] for r in loops}), ln, dict(collections.Counter(r[6] for r in loops))))
    print("| class | words in bit loops | share |")
    print("|---|---|---|")
    for k in CLASSES:
        print("| %s | %d | %.1f%% |" % (k, lt[k], 100.0 * lt[k] / ln))


if __name__ == "__main__":
    main()
