#!/usr/bin/env python3
"""Named idioms in fw/*.s at $FW_REV (default origin/fw): how often, where, what one
instruction would save.

    python3 review/p2/idioms.py            # prints the table, writes idioms.csv and idioms_by_program.csv

The idioms were read off the top of ngrams.py's lists. Each is a matcher over
consecutive assembled words. A match is counted only when no word but the first
is a branch target from outside the match (so one instruction could replace it
without moving a label), and matches do not overlap (left to right). Columns:

  programs  programs with at least one match
  matches   matches
  words     words the matches occupy
  saved     words saved if each match became `to` words (the column says how many)
  in_loops  matches inside a bit loop as classify.py defines it (loop body, callees
            one level deep): there every word saved is a slot saved per iteration
"""
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402
from ngrams import BRANCH, UNCOND, target  # noqa: E402
import classify  # noqa: E402

PINW = ("SET", "CLR", "WRC", "OUTR")
SH1 = ("SHL", "SHR", "RCL", "RCR")
CB = ("BEQ", "BNE", "BCS", "BCC")


def seq(*preds):
    """Matcher for a fixed sequence of per-word predicates; a predicate gets (word, env)."""
    def m(w, i):
        env = {}
        if i + len(preds) > len(w):
            return 0
        for k, p in enumerate(preds):
            x = w[i + k]
            if k and x.addr != w[i + k - 1].addr + 1:
                return 0
            if not p(x, env):
                return 0
        return len(preds)
    return m


def op(*names, **kw):
    """Predicate: mnemonic in names; kw: bind=field name to store, same=field must equal the stored one,
    eq={field: value}."""
    def p(x, env):
        if x.name not in names:
            return False
        for f, v in kw.get("eq", {}).items():
            if x.ops.get(f) != v:
                return False
        for key, f in kw.get("same", {}).items():
            if env.get(key) != x.ops.get(f):
                return False
        for key, f in kw.get("bind", {}).items():
            env[key] = x.ops.get(f)
        return True
    return p


def run(names, minlen, same_reg=True, distinct=False):
    """Matcher for a run of single-register shifts: same register (multi-bit shift) or,
    with distinct=True, a chain over different registers (multi-word shift)."""
    def m(w, i):
        if w[i].name not in names:
            return 0
        n = 1
        regs = [w[i].ops["rd"]]
        while i + n < len(w) and w[i + n].addr == w[i + n - 1].addr + 1 and w[i + n].name in names:
            r = w[i + n].ops["rd"]
            if distinct:
                if w[i + n].name not in ("RCL", "RCR") or r in regs:
                    break
            else:
                if r != regs[0] or w[i + n].name != w[i].name:
                    break
            regs.append(r)
            n += 1
        return n if n >= minlen else 0
    return m


IDIOMS = [
    # key, description, matcher, words it could become, single instruction (or why not)
    ("timed_pin_write", "WAITD k ; SET|CLR|WRC|OUTR p: change a pin on the tick",
     seq(op("WAITD"), op(*PINW)), 1, "write-at-tick: pin op with a `wait one tick first` form"),
    ("timed_pin_write_k1", "... of which WAITD 1",
     seq(op("WAITD", eq={"k": 1}), op(*PINW)), 1, "as above with k = 1 only"),
    ("timed_pin_write_enc", "... of which fit the proposed encoding (2.6 A): SET|CLR|WRC with k = 1..4, OUTR with k = 1",
     lambda w, i: 2 if (i + 1 < len(w) and w[i].name == "WAITD" and w[i + 1].addr == w[i].addr + 1
                        and ((w[i + 1].name in ("SET", "CLR", "WRC") and 1 <= w[i].ops["k"] <= 4)
                             or (w[i + 1].name == "OUTR" and w[i].ops["k"] == 1))) else 0, 1,
     "SETW/CLRW/WRCW p, k and OUTRW"),
    ("shift_then_timed_wrc", "SHL|SHR r ; WAITD k ; WRC p: next data bit out on the tick",
     seq(op("SHL", "SHR"), op("WAITD"), op("WRC")), 1, "shift-out: C = top/bottom bit of r, pin = C, on the tick"),
    ("timed_wrc_then_shift", "WAITD k ; WRC p ; SHL|SHR r (same idiom, other phase)",
     seq(op("WAITD"), op("WRC"), op("SHL", "SHR")), 1, "shift-out"),
    ("shift_wrc", "SHL|SHR r ; WRC p (no wait between)",
     seq(op("SHL", "SHR"), op("WRC")), 1, "shift-out, untimed form"),
    ("sample_shift_in", "RDC p ; RCL|RCR r: sample a pin into a register",
     seq(op("RDC"), op("RCL", "RCR")), 1, "shift-in: r = {r, pin} or {pin, r}"),
    ("clock_pulse", "SET p ; CLR p or CLR p ; SET p on one pin: a one-slot pulse",
     lambda w, i: 2 if (i + 1 < len(w) and w[i + 1].addr == w[i].addr + 1
                        and {w[i].name, w[i + 1].name} == {"SET", "CLR"}
                        and w[i].ops["pin"] == w[i + 1].ops["pin"]) else 0, 1, "pulse/toggle a pin"),
    ("ldw", "LDI r,lo ; LDIH r,hi: a 16-bit constant (the assembler's LDW)",
     seq(op("LDI", bind={"r": "rd"}), op("LDIH", same={"r": "rd"})), 2, "none: 16 bits do not fit a 16-bit word"),
    ("ldw_sett", "LDW r ; SETT r: timer period from a constant",
     seq(op("LDI", bind={"r": "rd"}), op("LDIH", same={"r": "rd"}), op("SETT", same={"r": "rs"})), 3,
     "none (a 16-bit period)"),
    ("ldi_sett", "LDI r ; SETT r: timer period below 256",
     seq(op("LDI", bind={"r": "rd"}), op("SETT", same={"r": "rs"})), 1, "SETT with an 8-bit immediate"),
    ("cmpi_branch", "CMPI r,# ; BEQ|BNE|BCS|BCC: compare with a constant and branch",
     seq(op("CMPI"), op(*CB)), 2, "none: 3 + 8 + 8 bits do not fit beside a major opcode"),
    ("cmpi0_branch", "... of which CMPI r,0 (a zero test)",
     seq(op("CMPI", eq={"imm": 0}), op("BEQ", "BNE")), 1, "branch on register zero / non-zero"),
    ("andi_branch", "ANDI r,# ; BEQ|BNE: test bits (destroying r) and branch",
     seq(op("ANDI"), op("BEQ", "BNE")), 2, "none in 16 bits; a TSTI r,# would only save the copy before it"),
    ("mov_andi", "MOV a,b ; ANDI a,#: copy and mask a field",
     seq(op("MOV", bind={"a": "rd"}), op("ANDI", same={"a": "rd"})), 2, "none"),
    ("mov_swap", "MOV a,b ; SWAP a: take the other byte of a 16-bit register",
     seq(op("MOV", bind={"a": "rd"}), op("SWAP", same={"a": "rd"})), 1, "move-swapped (MOVS a,b)"),
    ("swap_andi255", "SWAP r ; ANDI r,255: high byte to a clean low byte",
     seq(op("SWAP", bind={"a": "rd"}), op("ANDI", same={"a": "rd"}, eq={"imm": 255})), 1, "shift right by 8"),
    ("pop_word", "POP a ; POP b ; SWAP b ; OR a,b (or SWAP first): a 16-bit value from the inbox",
     lambda w, i: (seq(op("POP", bind={"a": "rd"}), op("POP", bind={"b": "rd"}), op("SWAP", same={"b": "rd"}),
                       op("OR", same={"a": "rd", "b": "rs"}))(w, i)
                   or seq(op("POP", bind={"a": "rd"}), op("SWAP", same={"a": "rd"}), op("POP", bind={"b": "rd"}),
                          op("OR", same={"a": "rd", "b": "rs"}))(w, i)
                   or seq(op("POP", bind={"a": "rd"}), op("SWAP", same={"a": "rd"}), op("POP", bind={"b": "rd"}),
                          op("OR", same={"b": "rd", "a": "rs"}))(w, i)), 1,
     "POPW (two pops: a two-slot blocking instruction), or POP into the high byte (POPH) for 4 -> 2"),
    ("pop_swap", "POP r ; SWAP r: a popped byte to the high half (MSB-first send)",
     seq(op("POP", bind={"a": "rd"}), op("SWAP", same={"a": "rd"})), 1, "POPH: pop into bits 15:8"),
    ("ldi_call", "LDI r,# ; CALL: a constant byte to a send routine",
     seq(op("LDI"), op("CALL")), 2, "none (a table read would replace runs of these, see ldw_call)"),
    ("ldw_call", "LDI r ; LDIH r ; CALL: a 16-bit constant to a send routine (data tables as code)",
     seq(op("LDI", bind={"r": "rd"}), op("LDIH", same={"r": "rd"}), op("CALL")), 1,
     "a program-memory read (one word of data per item, sent from a loop)"),
    ("multibit_shift", "the same SHL|SHR on one register 2 or more times in a row",
     run(("SHL", "SHR"), 2), 1, "shift by n (SHLI/SHRI r,n)"),
    ("multiword_shift", "SHL|SHR|RCL|RCR r ; RCL|RCR r' ...: a shift across 2 or more registers",
     run(SH1, 2, distinct=True), None, "none (wider registers)"),
    ("carry_to_reg", "LDI r,0 ; RCL r: the carry into a register",
     seq(op("LDI", bind={"r": "rd"}, eq={"imm": 0}), op("RCL", same={"r": "rd"})), 1, "MOVC r"),
    ("setd_wait_bcs", "SETD k ; (pin wait or POP/SERRX with timeout) ; BCS: a wait with a timeout branch",
     seq(op("SETD"), op("WT0T", "WT1T", "WTRT", "WTFT", "POPT", "PUSHT", "SERRXT", "SERTXT", "SERTXCT", "SERWTT"),
         op("BCS", "BCC")), 3, "none (three fields)"),
    ("dec_bne", "DEC r ; BNE back: a counted loop not written with DJNZ",
     lambda w, i: 2 if (i + 1 < len(w) and w[i].name == "DEC" and w[i + 1].name == "BNE"
                        and w[i + 1].addr == w[i].addr + 1 and w[i + 1].ops["off"] < 0) else 0, 1,
     "DJNZ exists; its 5-bit offset (-16..+15) or the flags stop it here"),
    ("nop_delay", "NOP or DELAY words (padding)",
     lambda w, i: 1 if w[i].name in ("NOP", "DELAY") else 0, 1, "-"),
]


def main():
    tags = classify.load_tags()
    res = {k[0]: {"progs": collections.Counter(), "n": 0, "words": 0, "saved": 0, "loops": 0} for k in IDIOMS}
    for name, path in fwlib.programs():
        ins, syms, lines = fwlib.assemble(path)
        cls = classify.classify(name, ins, tags)
        by = {x.addr: x for x in ins}
        tgt_from = collections.defaultdict(list)
        for x in ins:
            t = target(x)
            if t is not None:
                tgt_from[t].append(x.addr)
        # addresses inside bit loops (with callees)
        inloop = set()
        spans = [(target(x), x.addr) for x in ins if x.name in BRANCH and target(x) is not None and target(x) <= x.addr]
        for h, t in set(spans):
            if any((h2, t2) != (h, t) and h <= h2 and t2 <= t for h2, t2 in spans):
                continue
            body = [by[a] for a in range(h, t + 1) if a in by]
            ext = list(body)
            for b in body:
                if b.name == "CALL":
                    a, seen = b.ops["addr"], 0
                    while a in by and seen < 64:
                        ext.append(by[a])
                        seen += 1
                        if by[a].name in ("RET", "JMP", "JMPR", "BRA", "HALT"):
                            break
                        a += 1
            if {b.name for b in ext} & (classify.PINOPS | classify.SER | {"BP0", "BP1"}):
                inloop |= {b.addr for b in ext}
        for key, desc, m, to, single in IDIOMS:
            i = 0
            while i < len(ins):
                n = m(ins, i)
                if n:
                    lo, hi = ins[i].addr, ins[i + n - 1].addr
                    clean = not any(src < lo or src > hi for a in range(lo + 1, hi + 1) for src in tgt_from.get(a, []))
                    mid_uncond = any(ins[i + k].name in UNCOND for k in range(n - 1))
                    if clean and not mid_uncond:
                        r = res[key]
                        r["progs"][name] += 1
                        r["n"] += 1
                        r["words"] += n
                        r["saved"] += (n - to) if to is not None else 0
                        if lo in inloop:
                            r["loops"] += 1
                        i += n
                        continue
                i += 1
    with open(os.path.join(fwlib.HERE, "idioms.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["idiom", "what", "programs", "matches", "words", "becomes_words_each", "words_saved", "in_bit_loops",
                    "single_instruction"])
        for key, desc, m, to, single in IDIOMS:
            r = res[key]
            w.writerow([key, desc, len(r["progs"]), r["n"], r["words"], to if to is not None else "-", r["saved"],
                        r["loops"], single])
    with open(os.path.join(fwlib.HERE, "idioms_by_program.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program"] + [k[0] for k in IDIOMS])
        for name, _ in fwlib.programs():
            w.writerow([name] + [res[k[0]]["progs"].get(name, 0) for k in IDIOMS])
    print("commit %s" % fwlib.rev_sha())
    print("| idiom | programs | matches | words | saved | in bit loops |")
    print("|---|---|---|---|---|---|")
    for key, desc, m, to, single in IDIOMS:
        r = res[key]
        print("| %s: %s | %d | %d | %d | %d | %d |" % (key, desc, len(r["progs"]), r["n"], r["words"], r["saved"], r["loops"]))


if __name__ == "__main__":
    main()
