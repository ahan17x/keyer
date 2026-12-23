#!/usr/bin/env python3
"""Recurring instruction sequences in fw/*.s at $FW_REV (default origin/fw).

    python3 review/p2/ngrams.py            # writes review/p2/ngrams_*.csv, prints a summary

Method. Every program is assembled with the measured commit's own
assembler; the stream is the assembled words in address order. An n-gram
(n = 2..8) is n consecutive words such that no word but the last is an
unconditional transfer (BRA JMP JMPR RET HALT): after one of those the
next word is not its successor. Three normalisations:

  op    mnemonics only
  abs   mnemonic + operands with registers and pins renamed in order of
        first use inside the n-gram (rA, rB, ...; pA, pB, ...), immediates
        replaced by '#', branch targets by '>' (target outside the n-gram)
        or '>k' (the k-th word of the n-gram, 0-based: a local skip or loop)
  imm   as abs but immediates kept (so `XORI rA, 1` differs from `XORI rA, 160`)
  reg   literal registers and pins, immediates kept, targets as in abs

Per n-gram: programs containing it, occurrences (every position),
non-overlapping occurrences (greedy, left to right per program), words =
non-overlapping x n, saved = non-overlapping x (n - 1) (the words a single
new instruction would save), `clean` = non-overlapping occurrences with no
branch target from outside the n-gram on words 1..n-1 (only those could be
replaced by one instruction without moving a label), and `inloop` = the
occurrences that lie inside a backward-branch loop (static), with the sum
of the loop multipliers where the loop count is a constant the script can
see (`LDI rX, n` before a `DJNZ rX` / `DEC rX; BNE` loop), else counted 1.
"""
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402

UNCOND = {"BRA", "JMP", "JMPR", "RET", "HALT"}
BRANCH = {"BRA", "BEQ", "BNE", "BCS", "BCC", "BFE", "BFNE", "BDR", "BP0", "BP1", "DJNZ"}


def target(x):
    """Absolute target of a branch/jump/call word, or None."""
    if x.name in BRANCH:
        return x.addr + 1 + x.ops["off"]
    if x.name in ("JMP", "CALL"):
        return x.ops["addr"]
    return None


def fields(x):
    """[(kind, value)] in assembly operand order; kind in r p i t."""
    import keyer_isa as isa
    if x.name not in isa.BY_NAME:
        return []
    out = []
    for opname, fname in isa.BY_NAME[x.name].operands:
        v = x.ops[opname]
        if fname in ("rd", "rs", "r"):
            out.append(("r", v))
        elif fname == "pin":
            out.append(("p", v))
        elif fname in ("off8", "off6", "off5", "abs11"):
            out.append(("t", target(x)))
        else:
            out.append(("i", v))
    return out


def norm(gram, mode):
    base = gram[0].addr
    n = len(gram)
    if mode == "op":
        return " ; ".join(x.name for x in gram)
    regs, pins = {}, {}
    parts = []
    for x in gram:
        ops = []
        for kind, v in fields(x):
            if kind == "r":
                if mode == "reg":
                    ops.append("r%d" % v)
                else:
                    ops.append("r" + "ABCDEFGH"[regs.setdefault(v, len(regs))])
            elif kind == "p":
                if mode == "reg":
                    ops.append("p%d" % v)
                else:
                    ops.append("p" + "ABCDEFGHIJKLMNOPQRSTUVWX"[pins.setdefault(v, len(pins))])
            elif kind == "i":
                ops.append("#" if mode == "abs" else str(v))
            else:
                k = v - base
                # CALL targets are routines, never local
                ops.append(">%d" % k if (x.name != "CALL" and 0 <= k <= n) else ">")
        parts.append((x.name + " " + ",".join(ops)).strip())
    return " ; ".join(parts)


def loops(ins):
    """addr -> (head, tail, multiplier or None) of the innermost static loop."""
    by = {x.addr: x for x in ins}
    spans = []
    for x in ins:
        t = target(x)
        if x.name in BRANCH and t is not None and t <= x.addr:
            mult = None
            creg = None
            if x.name == "DJNZ":
                creg = x.ops["rd"]
            elif x.name == "BNE" and x.addr - 1 in by and by[x.addr - 1].name == "DEC":
                creg = by[x.addr - 1].ops["rd"]
            if creg is not None:
                for a in range(t - 1, t - 7, -1):
                    y = by.get(a)
                    if y is None:
                        break
                    if y.name == "LDI" and y.ops["rd"] == creg:
                        mult = y.ops["imm"]
                        break
            spans.append((t, x.addr, mult))
    out = {}
    for x in ins:
        best = None
        for h, t, m in spans:
            if h <= x.addr <= t and (best is None or t - h < best[1] - best[0]):
                best = (h, t, m)
        if best:
            out[x.addr] = best
    return out


def main():
    progs = []
    for name, path in fwlib.programs():
        ins, syms, lines = fwlib.assemble(path)
        progs.append((name, ins))
    total_words = sum(len(i) for _, i in progs)
    print("commit %s: %d programs, %d words" % (fwlib.rev_sha(), len(progs), total_words))

    for mode in ("op", "abs", "imm", "reg"):
        stat = collections.defaultdict(lambda: {"progs": set(), "occ": 0, "nov": 0, "clean": 0,
                                                "inloop": 0, "mult": 0, "ex": None})
        for name, ins in progs:
            by = {x.addr: x for x in ins}
            # addresses that are the target of some branch/jump/call
            tgt_from = collections.defaultdict(list)
            for x in ins:
                t = target(x)
                if t is not None:
                    tgt_from[t].append(x.addr)
            lp = loops(ins)
            last_end = {}
            for i, x in enumerate(ins):
                gram = [x]
                for n in range(2, 9):
                    prev = gram[-1]
                    nxt = by.get(prev.addr + 1)
                    if nxt is None or prev.name in UNCOND or nxt.is_data or prev.is_data:
                        break
                    gram.append(nxt)
                    key = (n, norm(gram, mode))
                    s = stat[key]
                    s["progs"].add(name)
                    s["occ"] += 1
                    if last_end.get(key, -1) < x.addr:
                        last_end[key] = gram[-1].addr
                        s["nov"] += 1
                        lo, hi = x.addr, gram[-1].addr
                        if not any(src < lo or src > hi for g in gram[1:] for src in tgt_from.get(g.addr, [])):
                            s["clean"] += 1
                        if x.addr in lp and lp[x.addr][1] >= hi:
                            s["inloop"] += 1
                            s["mult"] += lp[x.addr][2] or 1
                        if s["ex"] is None:
                            s["ex"] = "%s:%d" % (name, x.line)
        rows = []
        for (n, key), s in stat.items():
            if s["nov"] < 3:
                continue
            rows.append((n, key, len(s["progs"]), s["occ"], s["nov"], s["nov"] * n, s["nov"] * (n - 1),
                         s["clean"], s["clean"] * (n - 1), s["inloop"], s["mult"], s["ex"]))
        rows.sort(key=lambda r: (-r[8], -r[6], r[0], r[1]))
        with open(os.path.join(fwlib.HERE, "ngrams_%s.csv" % mode), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["n", "ngram", "programs", "occurrences", "nonoverlap", "words", "saved_if_one_word",
                        "clean", "clean_saved", "in_loop", "loop_executions", "example"])
            w.writerows(rows[:4000])
        print("\n== %s: top 40 by clean_saved (of %d n-grams with >= 3 occurrences) ==" % (mode, len(rows)))
        for r in rows[:40]:
            print("n=%d progs=%3d occ=%4d nov=%4d words=%4d saved=%4d clean=%4d csaved=%4d loop=%3d x%4d %-18s %s"
                  % (r[0], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[1]))


if __name__ == "__main__":
    main()
