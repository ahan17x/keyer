#!/usr/bin/env python3
"""Free encoding space in tools/keyer_isa.py at $FW_REV (default origin/fw), and a check
that no firmware word uses the encodings SECTION.md proposes to give a meaning.

    python3 review/p2/encoding_space.py

Every 16-bit word is put through the table's own decode():
  undefined  decode() names no instruction (a sub-opcode not in the table);
  canonical  the word is exactly encode(decode(word));
  alias      it decodes, but bits the table gives no field (the `x` bits of
             isa.md 3, or a field the instruction does not use, such as the
             timeout bit of SET or the offset bits of SHL) are not 0.
Undefined and alias words are both free for new instructions as far as the
table goes (SEMANTICS 2.2: an undefined encoding completes with no effect;
7.4: the T bit is ignored where it has no meaning), subject to the lineage
rule that no existing program uses them, which the second half checks for
the firmware.
"""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402

MAJ = {0x0: "ALU2", 0x1: "ALU1", 0x2: "ADDI", 0x3: "ANDI", 0x4: "ORI", 0x5: "XORI", 0x6: "LDI", 0x7: "LDIH",
       0x8: "CMPI", 0x9: "Bcc", 0xA: "BPIN", 0xB: "JMP/CALL", 0xC: "PIN", 0xD: "PINR", 0xE: "XFER", 0xF: "MISC"}


def canon(isa, word):
    ins, ops = isa.decode(word)
    if ins is None:
        return None
    return isa.encode(ins.name, **ops)


def proposed(word):
    """Name of the proposal (SECTION.md 2.6) this word would become, or None."""
    major = word >> 12
    if major == 0xC:
        f, t, xx = (word >> 8) & 15, (word >> 7) & 1, (word >> 5) & 3
        if f in (0, 1, 10) and (t or xx):
            return "A: SET/CLR/WRC with the T bit or bits 6:5 set"
    if major == 0xD:
        f, x = (word >> 6) & 7, (word >> 5) & 1
        if f == 0 and x:
            return "A: OUTR with bit 5 set"
        if f in (2, 3, 4, 5):
            return "B: PINR sub-opcodes 2 to 5"
    if major == 0x0 and ((word >> 2) & 15) == 10:
        return "C: ALU2 sub-opcode 10"
    if major == 0x1 and ((word >> 5) & 15) in (0, 1) and (word & 31):
        return "E: SHL/SHR with a count in bits 4:0"
    return None


def main():
    fwlib.tree()
    import keyer_isa as isa
    per = collections.defaultdict(collections.Counter)
    for w in range(65536):
        c = canon(isa, w)
        per[w >> 12]["undefined" if c is None else "canonical" if c == w else "alias"] += 1
    print("commit %s, ISA version %d, %d mnemonics" % (fwlib.rev_sha(), isa.ISA_VERSION, len(isa.INSTRUCTIONS)))
    print("| major | canonical | alias (unused bits set) | undefined |")
    print("|---|---|---|---|")
    tot = collections.Counter()
    for m in range(16):
        tot.update(per[m])
        print("| %X %s | %d | %d | %d |" % (m, MAJ[m], per[m]["canonical"], per[m]["alias"], per[m]["undefined"]))
    print("| all | %d | %d | %d |" % (tot["canonical"], tot["alias"], tot["undefined"]))
    print()
    # free sub-opcodes per major
    for m, f in sorted(isa.SUB_FIELD.items()):
        lsb, width, _ = isa.FIELDS[m][f]
        used = {i.sub for i in isa.INSTRUCTIONS if i.major == m}
        free = [s for s in range(1 << width) if s not in used]
        print("major %X %-8s sub-opcode field %s (%d bits): free %s" % (m, MAJ[m], f, width, free or "none"))
    g_used = set(isa.SER_G.values())
    print("major E sub-opcode 15 (serializer): function codes free %s" % [g for g in range(16) if g not in g_used])
    print()
    # firmware words against the proposals, and any non-canonical word at all
    hits = collections.Counter()
    noncanon = 0
    n = 0
    for name, path in fwlib.programs():
        ins, _, _ = fwlib.assemble(path)
        for x in ins:
            n += 1
            if canon(isa, x.word) != x.word:
                noncanon += 1
            p = proposed(x.word)
            if p:
                hits[(name, p)] += 1
    print("firmware: %d words; not canonical (undefined or alias): %d; words that hit a proposed encoding: %d %s"
          % (n, noncanon, sum(hits.values()), dict(hits) if hits else ""))


if __name__ == "__main__":
    main()
