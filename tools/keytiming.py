"""Static timing check of Keyer firmware: `keyerasm.py --check-timing`.

For every `WAITD k` the check finds the worst-case number of thread slots
the program can spend between the instruction that last set or advanced the
deadline (the **anchor**: a `SETT`, a `SETD` or a `WAITD`) and the first
evaluation of that `WAITD`, along any path, and compares it with the
deadline distance when that is a constant.

Slots. A thread executes one instruction slot every two core cycles
(SEMANTICS 2.1). Every instruction costs one slot, `DELAY n` costs 1 + n,
a taken and a not-taken branch both cost one. The count n for a path is
the slots of the instructions after the anchor, up to and including the
first evaluation of the `WAITD` (n = 1 when it follows the anchor directly).

Budget. With the timer period P cycles per tick (the constant a `SETT`
loaded, when the check can see it):

- anchor `WAITD` or `SETT`: the new target is k ticks after the anchor's
  own tick, so the `WAITD` is on time iff n <= floor(k P / 2);
- anchor `SETD j`: the target is j + k ticks after a `NOW` whose phase is
  not known, so between j + k - 1 and j + k periods away. n above
  floor((j + k) P / 2) is LATE; n above floor((j + k - 1) P / 2) is
  reported as MARGIN (on time or not depending on the tick phase), except
  for j + k = 1 (`SETD 0` then `WAITD 1`: a wait of 0 to 1 tick by design).

A late `WAITD` completes at once and the deadline still advances by k
(SEMANTICS 6.2), so LATE means the edge the wait was to time comes late,
not that the program stops.

Paths. The check interprets the assembled words: branches on Z and C are
followed in both directions unless the flag is a known constant, register
constants are tracked through `LDI LDIH MOV` and arithmetic on known
values (so a `DJNZ` on a register loaded with a constant runs exactly that
many times), `CALL`/`RET` are followed through the link register (a `RET`
with an unknown link register returns to every call site of the routines
it belongs to), and `JMPR rs` on a known register is followed (computed
jumps below). Too many states at one address in one segment (more than
PC_STATES): a register that has shown more than PC_VALUES values there is
taken as unknown there, so data the check can see does not multiply the
paths, while a loop count (few values) stays known. A loop that the check cannot bound makes every `WAITD` behind it
UNBOUNDED, unless the branch that closes it carries a bound:

    djnz  r3, again         ; bound 8
    bne   retry             ; bound 3

`; bound N` on a branch line: the branch is taken at most N times between
two deadline instructions (for a conditional branch: N times in a row).

Entries (BUGS 163). A thread can start at word 0 and at every label no
instruction of the program refers to, whether or not the instruction
before it falls into it: the host can set PC0 / PC1 to any of them. Each
entry is analysed on its own, from a state where every register, flag, LR
and the timer period are unknown (a label thread 0 falls into does not get
thread 0's values), and every anchor is checked from every entry that
reaches it; the report shows the worst. So a label that is only a name in
the middle of a thread's code is checked as a thread entry too: from it,
a `WAITD` whose period was set before the label shows `period?`, and a
`JMPR` that depends on a register set before it is not bounded (below).
Refer to the label (or turn it into a comment) where that is not meant.

Computed jumps (BUGS 162). Where the register of a `JMPR rs` is not a
known constant on the path, its targets are the values a second analysis
proves `rs` can hold there, over every path from every entry: per register
a set of at most SET_LIMIT values, or a range; exact on sets through the
ALU, `ADDI ANDI ORI XORI LDI LDIH MOV`, an `ANDI` mask bounds a register,
a `CMPI r, n` narrows r on the two edges of the `BCS BCC BEQ BNE` that
follows (until the flags or r change), and the state is kept apart per
value of LR and of the registers that hold a value `RDLR` read, so a
routine that saves LR with `RDLR`, calls others and returns with
`JMPR` returns to its own callers. So `ldi r5, tab; add r5, r6; jmpr r5`
with r6 masked to 0..3 goes to tab, tab + 1, tab + 2 and tab + 3, every
entry of the table. The targets are bounded when, from every entry, `rs`
holds one of at most SET_LIMIT values there and each (its low 8 or 9 bits,
as the `JMPR` takes them) is an instruction of the program. Otherwise the
`JMPR` is a fault of its own, reported with the entry from which `rs` is
not bounded:

    JMPR               line 9 (jmpr r5): computed jump, targets not bounded
                         from the entry address 0 (line 2): r5 may hold any value
                         followed to: line 10

and the check follows it to the targets the other entries prove and to
the labels the program loads into `rs` (`LDI`, `LDW`), which may not be
all of them. A target in program memory the program does not fill (a
table the host loads) is not bounded either: the check cannot see what
runs there. `; timing: reason` on the `JMPR` line waives the fault (the
reason says why the targets followed are the ones that matter); the report
still prints it, marked `waived`.

Waits. A blocking instruction on the path (a pin wait, `PUSH`, `POP`, a
serializer wait, with or without timeout) is counted as one slot, as if it
completed at once, and the report names it: the time from the anchor then
depends on an outside event. Such a `WAITD` is reported as WAITS and is a
fault until the source says why it is intended:

    waitd 1                 ; timing: the slave may stretch SCL here

`; timing: reason` on a `WAITD` line waives WAITS, MARGIN and UNBOUNDED
for that line; the report still prints the numbers, marked `waived`, with
the reason. LATE is waived only by a reason that speaks of it (it must
contain the word "late"): a waiver written for a blocking instruction says
nothing about a path that is too long at another divider, and used to hide
one (fw/spi_master.s at SPI_HALF = 10, BUGS 55).

Not modelled: the other thread (it has its own slots), a slot lost when a
thread is started in a cycle the capture or replay engine uses its fetch
(SEMANTICS 2.1), the values of registers the check cannot see, and a
thread started at an address that is not an entry (an unlabelled word, or
a label the program refers to).

Exit status of `keyerasm.py --check-timing`: 1 if any `WAITD` is LATE,
UNBOUNDED or WAITS, or any `JMPR` is not bounded, without a waiver, or a
segment has more than NODE_LIMIT states (LIMIT); else 0.

SPDX-License-Identifier: Apache-2.0
"""

import heapq
import itertools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402

M16 = 0xFFFF
NODE_LIMIT = 400000
PC_STATES = 256     # distinct states at one address in one segment before its busiest registers are forgotten
PC_VALUES = 16      # ... those that showed more values than this there

_BOUND = re.compile(r"[;#]\s*.*?\bbound\s+(\d+)\b", re.I)
_WAIVE = re.compile(r"[;#]\s*.*?\btiming:\s*(\S.*)$", re.I)

ANCHORS = ("SETT", "SETD", "WAITD")


class Program:
    """The assembled program with what the check needs per address."""

    def __init__(self, words, lines):
        self.words = words                      # addr -> word
        # Program counter width: 8 bits on keyer-s0's 256-word tile, 9 on a
        # 512-word tile (keyer-s1's tile 0); a program past word 255 needs 512.
        self.amask = 0x1FF if words and max(words) > 0xFF else 0xFF
        self.line = {}                          # addr -> source line number
        self.text = {}                          # addr -> source text
        self.code = set()                       # addresses assembled from instructions (not .word)
        self.bound = {}                         # addr -> N
        self.waive = {}                         # addr -> reason
        self.labels = {}
        names = {ln.label: ln.addr for ln in lines if ln.label}
        self.taken = set()                      # labels loaded into a register: the targets of JMPR
        self.taken_reg = {}                     # ... per register number
        self.referenced = set()                 # labels any instruction names
        for ln in lines:
            if ln.label:
                self.labels.setdefault(ln.addr, ln.label)
            if ln.op and not ln.op.startswith("."):
                for tok in re.findall(r"[A-Za-z_.$][\w.$]*", " ".join(ln.args)):
                    if tok in names:
                        self.referenced.add(names[tok] & self.amask)
                        if ln.op in ("LDI", "LDW"):
                            self.taken.add(names[tok] & self.amask)
                            m = re.match(r"\s*[rR]([0-7])\s*$", ln.args[0]) if ln.args else None
                            if m:
                                self.taken_reg.setdefault(int(m.group(1)), set()).add(names[tok] & self.amask)
            for i in range(len(ln.words)):
                a = ln.addr + i
                self.line[a], self.text[a] = ln.no, ln.text.strip()
                if ln.op != ".word":
                    self.code.add(a)
            if ln.words and ln.op != ".word":
                last = ln.addr + len(ln.words) - 1
                m = _BOUND.search(ln.text)
                if m:
                    self.bound[last] = int(m.group(1))
                m = _WAIVE.search(ln.text)
                if m:
                    self.waive[last] = m.group(1).strip()
        self.dec = {a: isa.decode(w) for a, w in words.items()}
        self.jtargets = {}                      # pc of a JMPR -> the addresses it can reach (values())
        self.jfault = {}                        # pc of a JMPR -> why its targets are not bounded

    def ins(self, pc):
        return self.dec.get(pc, (None, {}))


# ---------------------------------------------------------------- one instruction

class St:
    """Abstract machine state of one thread: None is 'not a known constant'."""
    __slots__ = ("pc", "regs", "z", "c", "lr", "period", "cnt")

    def __init__(self, pc, regs=(None,) * 8, z=None, c=None, lr=None, period=None, cnt=()):
        self.pc, self.regs, self.z, self.c, self.lr, self.period, self.cnt = pc, regs, z, c, lr, period, cnt

    def key(self):
        return (self.pc, self.regs, self.z, self.c, self.lr, self.period, self.cnt)

    def with_(self, **kw):
        s = St(self.pc, self.regs, self.z, self.c, self.lr, self.period, self.cnt)
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    def setreg(self, r, v):
        regs = list(self.regs)
        regs[r] = None if v is None else v & M16
        return regs


def _alu2(name, a, b, c):
    """(result or None for 'no write', z, c) on known operands; None if not modelled."""
    if name in ("ADD", "ADC"):
        if name == "ADC" and c is None:
            return None
        r = a + b + (c if name == "ADC" else 0)
        return r & M16, int(r & M16 == 0), r >> 16
    if name in ("SUB", "SBC", "CMP"):
        if name == "SBC" and c is None:
            return None
        bb = b + (c if name == "SBC" else 0)
        r = (a - bb) & M16
        return (None if name == "CMP" else r), int(r == 0), int(a < bb)
    if name in ("AND", "TST"):
        r = a & b
        return (None if name == "TST" else r), int(r == 0), "keep"
    if name == "OR":
        return a | b, int(a | b == 0), "keep"
    if name == "XOR":
        return a ^ b, int(a ^ b == 0), "keep"
    if name == "MOV":
        return b, int(b == 0), "keep"
    return None


def _alu1(name, a, c):
    if name == "SHL":
        r = (a << 1) & M16
        return r, int(r == 0), a >> 15
    if name == "SHR":
        return a >> 1, int(a >> 1 == 0), a & 1
    if name in ("RCL", "RCR"):
        if c is None:
            return None
        r = ((a << 1) | c) & M16 if name == "RCL" else (a >> 1) | (c << 15)
        return r, int(r == 0), (a >> 15) if name == "RCL" else a & 1
    if name == "NOT":
        return a ^ M16, int(a == M16), "keep"
    if name == "NEG":
        return (-a) & M16, int(a == 0), int(a != 0)
    if name == "INC":
        return (a + 1) & M16, int(a == M16), int(a == M16)
    if name == "DEC":
        return (a - 1) & M16, int(a == 1), int(a == 0)
    if name == "SWAP":
        r = ((a << 8) | (a >> 8)) & M16
        return r, int(r == 0), "keep"
    return None


def step(prog, s, ret_sites=None):
    """Successors of state s: a list of (state, taken) where `taken` marks a
    branch that was taken (for the bound counters). An empty list ends the
    path. ret_sites: pc of a RET -> the return addresses to use when LR is
    unknown."""
    ins, ops = prog.ins(s.pc)
    nxt = (s.pc + 1) & prog.amask
    if ins is None:
        return [(s.with_(pc=nxt), False)]
    n = ins.name
    regs, z, c = s.regs, s.z, s.c

    def fall(**kw):
        return [(s.with_(pc=nxt, **kw), False)]

    def unknown_result():
        """Generic effect: the destination register and the flags the table
        names become unknown."""
        kw = {}
        for opname, _ in ins.operands:
            if opname == "rd":
                kw["regs"] = tuple(s.setreg(ops["rd"], None))
        if "Z" in ins.flags:
            kw["z"] = None
        if "C" in ins.flags:
            kw["c"] = None
        return kw

    if ins.major == 0x0:
        a, b = regs[ops["rd"]], regs[ops["rs"]]
        res = _alu2(n, a, b, c) if a is not None and b is not None else None
        if n == "MOV" and b is not None:
            res = _alu2(n, 0, b, c)
        if res is None:
            return fall(**unknown_result())
        r, zz, cc = res
        kw = {"z": zz}
        if cc != "keep":
            kw["c"] = cc
        if r is not None:
            kw["regs"] = tuple(s.setreg(ops["rd"], r))
        return fall(**kw)
    if n == "DJNZ":
        a = regs[ops["rd"]]
        tgt = (s.pc + 1 + ops["off"]) & prog.amask
        if a is not None:
            r = (a - 1) & M16
            st = s.with_(regs=tuple(s.setreg(ops["rd"], r)))
            return [(st.with_(pc=tgt), True)] if r else [(st.with_(pc=nxt), False)]
        return [(s.with_(pc=tgt), True), (s.with_(pc=nxt), False)]
    if ins.major == 0x1:
        a = regs[ops["rd"]]
        res = _alu1(n, a, c) if a is not None else None
        if res is None:
            return fall(**unknown_result())
        r, zz, cc = res
        kw = {"z": zz, "regs": tuple(s.setreg(ops["rd"], r))}
        if cc != "keep":
            kw["c"] = cc
        return fall(**kw)
    if n in ("ADDI", "ANDI", "ORI", "XORI"):
        a, imm = regs[ops["rd"]], ops["imm"]
        if n == "ANDI" and imm == 0:
            a = 0
        if a is None:
            return fall(**unknown_result())
        if n == "ADDI":
            t = a + (imm & M16)
            return fall(regs=tuple(s.setreg(ops["rd"], t)), z=int(t & M16 == 0), c=t >> 16)
        r = a & imm if n == "ANDI" else a | imm if n == "ORI" else a ^ imm
        return fall(regs=tuple(s.setreg(ops["rd"], r)), z=int(r == 0))
    if n == "LDI":
        return fall(regs=tuple(s.setreg(ops["rd"], ops["imm"])))
    if n == "LDIH":
        a = regs[ops["rd"]]
        return fall(regs=tuple(s.setreg(ops["rd"], None if a is None else (ops["imm"] << 8) | (a & 0xFF))))
    if n == "CMPI":
        a = regs[ops["rs"]]
        if a is None:
            return fall(z=None, c=None)
        return fall(z=int(a == ops["imm"]), c=int(a < ops["imm"]))
    if ins.major == 0x9:
        tgt = (s.pc + 1 + ops["off"]) & prog.amask
        cond = {"BRA": 1, "BEQ": z, "BNE": None if z is None else 1 - z,
                "BCS": c, "BCC": None if c is None else 1 - c}.get(n)
        if cond == 1:
            return [(s.with_(pc=tgt), True)]
        if cond == 0:
            return fall()
        return [(s.with_(pc=tgt), True), (s.with_(pc=nxt), False)]
    if ins.major == 0xA:
        return [(s.with_(pc=(s.pc + 1 + ops["off"]) & prog.amask), True), (s.with_(pc=nxt), False)]
    if n == "JMP":
        return [(s.with_(pc=ops["addr"] & prog.amask), True)]
    if n == "CALL":
        return [(s.with_(pc=ops["addr"] & prog.amask, lr=nxt), False)]
    if n == "RET":
        if s.lr is not None:
            return [(s.with_(pc=s.lr & prog.amask), False)]
        return [(s.with_(pc=a), False) for a in sorted((ret_sites or {}).get(s.pc, ()))]
    if n == "JMPR":
        a = regs[ops["rs"]]
        if a is None:
            # every value values() proves the register can hold here (where it
            # cannot bound them, a fault, see jumps(), also the labels the
            # program loads into this register); before jumps() has run, those
            # labels only, as the check did before BUGS 162
            t = prog.jtargets.get(s.pc)
            if t is None:
                t = sorted(prog.taken_reg.get(ops["rs"], prog.taken))
            return [(s.with_(pc=x), False) for x in t]
        return [(s.with_(pc=a & prog.amask), False)]
    if n == "RDLR":
        return fall(regs=tuple(s.setreg(ops["rd"], s.lr)))
    if n == "SETT":
        return fall(period=regs[ops["rs"]])
    if n == "HALT":
        return []
    if n == "SETC":
        return fall(c=1)
    if n == "CLC":
        return fall(c=0)
    return fall(**unknown_result())


def cost(prog, pc):
    ins, ops = prog.ins(pc)
    return 1 + ops["n"] if ins is not None and ins.name == "DELAY" else 1


def blocks(prog, pc):
    ins, _ = prog.ins(pc)
    return ins is not None and ins.blocking and ins.name not in ("WAITD", "DELAY")


# ---------------------------------------------------------------- whole-program facts

def _meet(a, b):
    return a if a == b else None


def _meet_state(a, b):
    return St(a.pc, tuple(_meet(x, y) for x, y in zip(a.regs, b.regs)), _meet(a.z, b.z), _meet(a.c, b.c),
              _meet(a.lr, b.lr), _meet(a.period, b.period))


def return_sites(prog):
    """pc of each RET -> the addresses it can return to: the word after
    every CALL whose routine reaches that RET without passing another."""
    out = {}
    for a in sorted(prog.code):
        ins, ops = prog.ins(a)
        if ins is None or ins.name != "CALL":
            continue
        seen, todo = set(), [ops["addr"] & prog.amask]
        while todo:
            pc = todo.pop()
            if pc in seen or pc not in prog.words:
                continue
            seen.add(pc)
            i2, _ = prog.ins(pc)
            if i2 is not None and i2.name == "RET":
                out.setdefault(pc, set()).add((a + 1) & prog.amask)
                continue
            for st, _ in step(prog, St(pc)):
                if not (i2 is not None and i2.name == "CALL"):
                    todo.append(st.pc)
                else:
                    todo.append((pc + 1) & prog.amask)       # a nested call returns here
    return out


def entries(prog):
    """Address 0 and every label no instruction of the program refers to:
    the addresses a host may start a thread at with PC0 / PC1. A label the
    previous instruction falls into is an entry too (BUGS 163): the host can
    start a thread there, with registers the code before it never set."""
    out = {0} if 0 in prog.code else set()
    for a in prog.labels:
        if a in prog.code and a not in prog.referenced:
            out.add(a)
    return out


def constants(prog, rets, starts=None):
    """Forward constant propagation from the entry points `starts` (default:
    all of them), each with every register, flag, LR and the timer period
    unknown: the state that holds whenever control is at an address (None
    where it varies)."""
    at = {}
    todo = []
    for e in sorted(entries(prog) if starts is None else starts):
        at[e] = St(e)
        todo.append(e)
    while todo:
        pc = todo.pop()
        if pc not in prog.words:
            continue
        for st, _ in step(prog, at[pc], rets):
            old = at.get(st.pc)
            new = st if old is None else _meet_state(old, st)
            if old is None or new.key() != old.key():
                at[st.pc] = new
                todo.append(st.pc)
    return at


# ---------------------------------------------------------------- computed jumps

# Values a register can hold, for the targets of `JMPR`: a frozenset of at
# most SET_LIMIT values, else a range (lo, hi) of 16-bit values; TOP is any.
# An operation on two sets is done value by value up to PAIR_LIMIT pairs.
SET_LIMIT = 256
PAIR_LIMIT = 4096
TOP = (0, M16)
WIDEN = 16          # a register's value at an address that grows more often than this becomes TOP


def _norm(v):
    if isinstance(v, tuple):
        lo, hi = v
        return frozenset(range(lo, hi + 1)) if hi - lo < SET_LIMIT else v
    return v if len(v) <= SET_LIMIT else (min(v), max(v))


def _rng(v):
    return v if isinstance(v, tuple) else (min(v), max(v))


def _join(a, b):
    if a == b:
        return a
    if isinstance(a, frozenset) and isinstance(b, frozenset):
        return _norm(a | b)
    (alo, ahi), (blo, bhi) = _rng(a), _rng(b)
    return (min(alo, blo), max(ahi, bhi))


def _bits(x):
    return (1 << x.bit_length()) - 1


def _pairs(f, a, b, cs=(0,)):
    """f over every pair of values of two sets (and carry in cs), or None
    when there are too many pairs or f does not model the operation."""
    if not (isinstance(a, frozenset) and isinstance(b, frozenset)) or len(a) * len(b) * len(cs) > PAIR_LIMIT:
        return None
    out = set()
    for x in a:
        for y in b:
            for c in cs:
                r = f(x, y, c)
                if r is None:
                    return None
                out.add(r & M16)
    return _norm(frozenset(out))


def _vstep(prog, pc, v, lr):
    """The register values after the instruction at pc executes on values v
    (8 registers) with LR = lr (None: unknown)."""
    ins, ops = prog.ins(pc)
    if ins is None:
        return v
    n, v = ins.name, list(v)
    rd = ops.get("rd")
    if n == "RDLR":
        v[rd] = TOP if lr is None else frozenset([lr])
        return tuple(v)
    if not any(o == "rd" for o, _ in ins.operands) or n in ("CMP", "TST"):
        return tuple(v)
    a = v[rd]
    res = None
    if ins.major == 0x0:
        b = v[ops["rs"]]
        cs = (0, 1) if n in ("ADC", "SBC") else (0,)
        res = _pairs(lambda x, y, c: (_alu2(n, x, y, c) or (None,))[0], a, b, cs)
        if res is None:
            (alo, ahi), (blo, bhi) = _rng(a), _rng(b)
            k = 1 if n in ("ADC", "SBC") else 0
            if n == "MOV":
                res = b
            elif n in ("ADD", "ADC") and ahi + bhi + k <= M16:
                res = (alo + blo, ahi + bhi + k)
            elif n in ("SUB", "SBC") and alo - bhi - k >= 0:
                res = (alo - bhi - k, ahi - blo)
            elif n == "AND":
                res = (0, min(ahi, bhi))
            elif n in ("OR", "XOR"):
                res = (0, _bits(max(ahi, bhi)))
    elif n == "DJNZ":
        res = _pairs(lambda x, y, c: x - 1, a, frozenset([0]))
        if res is None and _rng(a)[0] > 0:
            res = (_rng(a)[0] - 1, _rng(a)[1] - 1)
    elif ins.major == 0x1:
        cs = (0, 1) if n in ("RCL", "RCR") else (0,)
        res = _pairs(lambda x, y, c: (_alu1(n, x, c) or (None,))[0], a, frozenset([0]), cs)
        if res is None:
            lo, hi = _rng(a)
            if n == "SHR":
                res = (lo >> 1, hi >> 1)
            elif n == "SHL" and hi << 1 <= M16:
                res = (lo << 1, hi << 1)
            elif n == "INC" and hi < M16:
                res = (lo + 1, hi + 1)
            elif n == "DEC" and lo > 0:
                res = (lo - 1, hi - 1)
            elif n == "NOT":
                res = (M16 - hi, M16 - lo)
    elif n in ("ADDI", "ANDI", "ORI", "XORI", "LDIH"):
        imm = ops["imm"]
        f = {"ADDI": lambda x, y, c: x + (imm & M16), "ANDI": lambda x, y, c: x & imm,
             "ORI": lambda x, y, c: x | imm, "XORI": lambda x, y, c: x ^ imm,
             "LDIH": lambda x, y, c: (imm << 8) | (x & 0xFF)}[n]
        res = _pairs(f, a, frozenset([0]))
        if res is None:
            lo, hi = _rng(a)
            d = ((imm + 0x8000) & M16) - 0x8000
            if n == "ADDI" and 0 <= lo + d and hi + d <= M16:
                res = (lo + d, hi + d)
            elif n == "ANDI":
                res = (0, min(hi, imm))
            elif n in ("ORI", "XORI"):
                res = (0, _bits(max(hi, imm)))
            elif n == "LDIH":
                res = ((imm << 8) | (lo & 0xFF), (imm << 8) | (hi & 0xFF)) if lo >> 8 == hi >> 8 \
                    else (imm << 8, (imm << 8) | 0xFF)
    elif n == "LDI":
        res = frozenset([ops["imm"]])
    v[rd] = TOP if res is None else _norm(res)
    return tuple(v)


def _meetv(v, lo, hi):
    """v restricted to lo..hi, or None if that leaves no value."""
    if isinstance(v, frozenset):
        r = frozenset(x for x in v if lo <= x <= hi)
        return r or None
    lo, hi = max(lo, v[0]), min(hi, v[1])
    return _norm((lo, hi)) if lo <= hi else None


def _refine(n, cmp, taken, v):
    """After `CMPI r, imm` (cmp = (r, imm); C = r < imm, Z = r == imm), the
    values of r on the taken or not-taken edge of branch n; None: the edge
    cannot be followed."""
    r, imm = cmp
    x = v[r]
    if n in ("BCS", "BCC"):
        below = (n == "BCS") == taken
        x = _meetv(x, 0, imm - 1) if below else _meetv(x, imm, M16)
    elif n in ("BEQ", "BNE"):
        if (n == "BEQ") == taken:
            x = _meetv(x, imm, imm)
        elif isinstance(x, frozenset):
            x = frozenset(x - {imm}) or None
    if x is None:
        return None
    v = list(v)
    v[r] = x
    return tuple(v)


def _vtargets(prog, pc, val):
    """The addresses a JMPR at pc can reach with register values val, or
    (None, why) when the check cannot bound them."""
    if not isinstance(val, frozenset):
        lo, hi = _rng(val)
        return None, ("may hold any value" if val == TOP else "may hold any value from %d to %d" % (lo, hi))
    t = sorted({x & prog.amask for x in val})
    bad = [x for x in t if x not in prog.code]
    if bad:
        return None, "may jump to address %d, which is not an instruction of the program" % bad[0]
    return t, None


def _live(prog, rets):
    """Per address: whether a RET or RDLR may read LR before a CALL sets it,
    and the registers a JMPR may read (directly or through MOVs) before
    they are written. ({address: bool}, {address: set of registers})."""
    succ = {}
    for pc in prog.code:
        succ[pc] = [st.pc for st, _ in step(prog, St(pc), rets)]
    lr = {pc: False for pc in prog.code}
    regs = {pc: set() for pc in prog.code}
    changed = True
    while changed:
        changed = False
        for pc in sorted(prog.code, reverse=True):
            ins, ops = prog.ins(pc)
            n = ins.name if ins is not None else None
            after_lr = any(lr.get(q, False) for q in succ[pc])
            after = set().union(*(regs.get(q, set()) for q in succ[pc])) if succ[pc] else set()
            if n in ("RET", "RDLR"):
                l = True
            elif n == "CALL":
                l = False
            else:
                l = after_lr
            r = set(after)
            if ins is not None and any(o == "rd" for o, _ in ins.operands) and n not in ("CMP", "TST"):
                r.discard(ops["rd"])
                if n == "MOV" and ops["rd"] in after:
                    r.add(ops["rs"])
            if n == "JMPR":
                r.add(ops["rs"])
            if l != lr[pc] or r != regs[pc]:
                lr[pc], regs[pc] = l, r
                changed = True
    return lr, regs


def values(prog, rets, starts=None):
    """The values each register can hold at each address, over every path
    from every entry with all registers and LR unknown. The state at an
    address is kept apart per context: the value of LR (a CALL sets it to
    its return address, RDLR reads it) and of the registers that hold a
    value RDLR read (or a MOV copied from one), so a routine that saves LR
    with RDLR, calls others and returns with JMPR returns to its own
    callers only. A register compared with CMPI is narrowed on the two
    edges of the branch on C or Z that follows. At a JMPR, the values of
    its register are its targets. Returns {pc of a JMPR: (targets or None,
    why)}."""
    live, live_regs = _live(prog, rets)
    at, todo, queued, grown, tick = {}, [], set(), {}, itertools.count(1000)
    for e in sorted(entries(prog) if starts is None else starts):
        k = (e, None, (None,) * 8)
        at[k] = ((TOP,) * 8, None)
        heapq.heappush(todo, (e, len(queued), k))
        queued.add(k)
    jumps = {}
    while todo:
        key = heapq.heappop(todo)[2]           # lowest address first: fewer passes round a loop
        queued.discard(key)
        pc, lr, sv = key
        if pc not in prog.words:
            continue
        v, cmp = at[key]
        ins, ops = prog.ins(pc)
        n = ins.name if ins is not None else None
        out = _vstep(prog, pc, v, lr)
        rd = ops.get("rd") if ins is not None and any(o == "rd" for o, _ in ins.operands) else None
        if rd is not None and n not in ("CMP", "TST"):
            sv = list(sv)
            sv[rd] = lr if n == "RDLR" else sv[ops["rs"]] if n == "MOV" else None
            sv = tuple(sv)
        # a compare that later branches can use: CMPI, until the flags or its register change
        if n == "CMPI":
            ncmp = (ops["rs"], ops["imm"])
        elif ins is not None and (ins.flags or ins.name in ("CALL", "RET", "JMPR")) \
                or (cmp is not None and rd == cmp[0] and n not in ("CMP", "TST")):
            ncmp = None
        else:
            ncmp = cmp
        succ = []                               # (pc, lr, values)
        if n == "JMPR":
            t, why = _vtargets(prog, pc, v[ops["rs"]])
            succ = [(x, lr, out) for x in (t if t is not None else sorted(prog.taken_reg.get(ops["rs"], prog.taken)))]
            t0, why0 = jumps.get(pc, ((), None))    # over all contexts
            jumps[pc] = (sorted(set(t) | set(t0)), None) if t is not None and t0 is not None else \
                (None, why if t is None else why0)
        elif n == "RET":
            succ = [(x, lr, out) for x in ([lr] if lr is not None else sorted(rets.get(pc, ())))]
        elif n == "CALL":
            succ = [(ops["addr"] & prog.amask, (pc + 1) & prog.amask, out)]
        elif n == "DJNZ":
            r, x = ops["rd"], out[ops["rd"]]
            tk = x if not isinstance(x, frozenset) else (frozenset(x - {0}) or None)
            if tk is not None:
                succ.append(((pc + 1 + ops["off"]) & prog.amask, lr, out[:r] + (tk,) + out[r + 1:]))
            if not isinstance(x, frozenset) or 0 in x:
                succ.append(((pc + 1) & prog.amask, lr, out[:r] + (frozenset([0]),) + out[r + 1:]))
        else:
            tgt = (pc + 1 + ops["off"]) & prog.amask if ins is not None and ins.major == 0x9 else None
            for st, taken in step(prog, St(pc, lr=lr), rets):
                w = out
                if cmp is not None and n in ("BCS", "BCC", "BEQ", "BNE") and tgt != (pc + 1) & prog.amask:
                    w = _refine(n, cmp, taken, out)
                    if w is None:
                        continue
                succ.append((st.pc, lr, w))
        for q, qlr, w in succ:
            # an LR no RET or RDLR reads, a saved one no JMPR reads: not kept apart
            lv = live_regs.get(q, ())
            k = (q, qlr if live.get(q) else None, tuple(x if r in lv else None for r, x in enumerate(sv)))
            old = at.get(k)
            if old is None:
                at[k] = (w, ncmp)
                if k not in queued:
                    heapq.heappush(todo, (q, next(tick), k))
                    queued.add(k)
                continue
            regs = []
            for r, (x, y) in enumerate(zip(old[0], w)):
                j = _join(x, y)
                if j != x:
                    # a value that keeps growing (a counter in a loop) becomes TOP
                    grown[(k, r)] = grown.get((k, r), 0) + 1
                    if isinstance(x, tuple) or grown[(k, r)] > WIDEN:
                        j = TOP
                regs.append(j)
            new = (tuple(regs), old[1] if old[1] == ncmp else None)
            if new != old:
                at[k] = new
                if k not in queued:
                    heapq.heappush(todo, (q, next(tick), k))
                    queued.add(k)
    return jumps


def jumps(prog):
    """Find the targets of every JMPR (prog.jtargets) and the JMPRs whose
    targets cannot be bounded from some entry (prog.jfault); return the RET
    sites to use. Each entry is analysed on its own, so the report can name
    the entry that leaves the register unknown. An unbounded JMPR is
    followed to the targets the other entries prove and to the labels the
    program loads into its register."""
    rets, last = return_sites(prog), None
    for _ in range(8):
        good, bad = {}, {}
        for e in sorted(entries(prog)):
            for pc, (t, why) in values(prog, rets, [e]).items():
                if t is None:
                    bad.setdefault(pc, []).append((e, why))
                else:
                    good.setdefault(pc, set()).update(t)
        prog.jtargets, prog.jfault = {}, {}
        for pc in set(good) | set(bad):
            t = set(good.get(pc, ()))
            if pc in bad:
                t |= prog.taken_reg.get(prog.ins(pc)[1]["rs"], prog.taken)
                prog.jfault[pc] = bad[pc]
            prog.jtargets[pc] = tuple(sorted(t))
        # a routine may reach a RET only through a JMPR, and which registers
        # hold a saved LR worth keeping apart depends on where JMPRs go: again
        # until neither changes
        again = return_sites(prog)
        if again == rets and prog.jtargets == last:
            break
        rets, last = again, dict(prog.jtargets)
    return rets


# ---------------------------------------------------------------- segments

class Result:
    """One WAITD seen from one anchor."""

    def __init__(self, anchor, waitd, k, slots, period, waits, loop, path):
        self.anchor, self.waitd, self.k, self.slots, self.period = anchor, waitd, k, slots, period
        self.waits, self.loop, self.path = waits, loop, path
        self.status = self.budget = self.budget_min = self.need = None


def _explore(prog, start, rets):
    """State graph from `start` (the state after an anchor) to the next
    deadline instruction. Returns (nodes, edges, terminals): edges[i] = list
    of (j, slots, wait_pc or None); terminals[i] = (waitd pc, period)."""
    index, nodes, edges, term = {start.key(): 0}, [start], [[]], {}
    per_pc, busy = {start.pc: [start]}, {}  # address -> its states; -> the values each register showed
    todo = [0]
    while todo:
        i = todo.pop()
        s = nodes[i]
        ins, _ = prog.ins(s.pc)
        if s.pc not in prog.words:
            continue
        if ins is not None and ins.name in ANCHORS:
            if ins.name == "WAITD":
                term[i] = (s.pc, s.period)
            continue
        w = s.pc if blocks(prog, s.pc) else None
        for st, taken in step(prog, s, rets):
            if s.pc in prog.bound:
                cnt = dict(s.cnt)
                if taken:
                    if cnt.get(s.pc, 0) >= prog.bound[s.pc]:
                        continue
                    cnt[s.pc] = cnt.get(s.pc, 0) + 1
                else:
                    cnt.pop(s.pc, None)
                st = st.with_(cnt=tuple(sorted(cnt.items())))
            k = st.key()
            j = index.get(k)
            if j is None and len(per_pc.get(st.pc, ())) >= PC_STATES:
                # too many states at this address (data the check can see):
                # a register that has shown more than PC_VALUES values here
                # is not known here from now on (a loop count shows few)
                seen = busy.get(st.pc)
                if seen is None:
                    seen = busy[st.pc] = [{x.regs[r] for x in per_pc[st.pc]} for r in range(8)]
                st = st.with_(regs=tuple(None if len(seen[r]) > PC_VALUES else x for r, x in enumerate(st.regs)))
                k = st.key()
                j = index.get(k)
            if j is None:
                if len(nodes) >= NODE_LIMIT:
                    return None
                if st.pc in busy:
                    for r, x in enumerate(st.regs):
                        busy[st.pc][r].add(x)
                else:
                    per_pc.setdefault(st.pc, []).append(st)
                j = index[k] = len(nodes)
                nodes.append(st)
                edges.append([])
                todo.append(j)
            edges[i].append((j, cost(prog, s.pc), w))
    return nodes, edges, term


def _sccs(n, edges):
    """Tarjan, iterative; components in reverse topological order."""
    idx, low, on, stack, out = [None] * n, [0] * n, [False] * n, [], []
    counter = 0
    for root in range(n):
        if idx[root] is not None:
            continue
        work = [(root, 0)]
        while work:
            v, ei = work.pop()
            if ei == 0:
                idx[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on[v] = True
            recurse = False
            while ei < len(edges[v]):
                w = edges[v][ei][0]
                ei += 1
                if idx[w] is None:
                    work.append((v, ei))
                    work.append((w, 0))
                    recurse = True
                    break
                if on[w]:
                    low[v] = min(low[v], idx[w])
            if recurse:
                continue
            if low[v] == idx[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on[w] = False
                    comp.append(w)
                    if w == v:
                        break
                out.append(comp)
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
    return out


def _longest(prog, nodes, edges, term):
    """Per node: {terminal key: (slots or None when unbounded, waits, loop pc, next node)}."""
    best = [None] * len(nodes)
    comp_of = {}
    comps = _sccs(len(nodes), edges)
    for ci, comp in enumerate(comps):
        for v in comp:
            comp_of[v] = ci
    for ci, comp in enumerate(comps):
        cyclic = len(comp) > 1 or any(j == comp[0] for j, _, _ in edges[comp[0]])
        if not cyclic:
            v = comp[0]
            d = {}
            if v in term:
                d[term[v]] = (1, frozenset(), None, None)
            for j, c, w in edges[v]:
                for key, (sl, waits, loop, _) in best[j].items():
                    waits = waits | {w} if w is not None else waits
                    cand = (None if sl is None else sl + c, waits, loop, j)
                    old = d.get(key)
                    if old is None or (old[0] is not None and (cand[0] is None or cand[0] > old[0])):
                        d[key] = (cand[0], waits | old[1] if old else waits, cand[2], j)
                    else:
                        d[key] = (old[0], old[1] | waits, old[2], old[3])
            best[v] = d
            continue
        # a loop the check cannot bound: everything behind it is unbounded
        loop_pc = min((nodes[v].pc for v in comp
                       if any(comp_of[j] == ci and nodes[j].pc <= nodes[v].pc for j, _, _ in edges[v])),
                      default=nodes[comp[0]].pc)
        d = {}
        for v in comp:
            for j, c, w in edges[v]:
                if comp_of[j] == ci:
                    continue
                for key, (sl, waits, loop, _) in best[j].items():
                    old = d.get(key)
                    d[key] = (None, (old[1] if old else frozenset()) | waits | ({w} if w is not None else set()),
                              loop_pc, None)
        for v in comp:
            best[v] = d
    return best


def _path(prog, nodes, best, key, limit=400):
    out, i = [], 0
    while i is not None and len(out) < limit:
        out.append(nodes[i].pc)
        ent = best[i].get(key)
        i = ent[3] if ent else None
    return out


def analyse(words, lines):
    """All (anchor, WAITD) results of a program, worst first per WAITD."""
    prog = Program(words, lines)
    rets = jumps(prog)
    # each entry on its own, from an unknown state: a meet over all of them
    # would lose the timer period an entry set and pass a late WAITD as
    # `period?`
    ats = [constants(prog, rets, [e]) for e in sorted(entries(prog))]
    results = []
    for a in sorted(prog.code):
        ins, ops = prog.ins(a)
        if ins is None or ins.name not in ANCHORS:
            continue
        bases = {}
        for at in ats:
            if a in at:
                bases.setdefault(at[a].key(), at[a])
        for start, _ in [x for base in (list(bases.values()) or [St(a)]) for x in step(prog, base.with_(cnt=()), rets)]:
            g = _explore(prog, start, rets)
            if g is None:
                results.append(Result(a, None, None, None, None, frozenset(), a, []))
                continue
            nodes, edges, term = g
            best = _longest(prog, nodes, edges, term)
            for key, (slots, waits, loop, _) in sorted(best[0].items(), key=lambda kv: kv[0][0]):
                w, period = key
                k = prog.ins(w)[1]["k"]
                results.append(Result(a, w, k, slots, period, waits, loop,
                                      _path(prog, nodes, best, key) if slots is not None else []))
    for r in results:
        _judge(prog, r)
    return prog, results


def _judge(prog, r):
    if r.waitd is None:
        r.status = "LIMIT"
        return
    ins, ops = prog.ins(r.anchor)
    ticks = r.k + (ops["k"] if ins.name == "SETD" else 0)
    ticks_min = ticks - 1 if ins.name == "SETD" else ticks
    if r.slots is None:
        r.status = "UNBOUNDED"
    else:
        if r.period:
            r.budget = ticks * r.period // 2
            r.budget_min = ticks_min * r.period // 2
            # `SETD 0` directly before `WAITD 1` waits 0 to 1 tick by design
            r.status = ("LATE" if r.slots > r.budget else
                        "MARGIN" if r.slots > r.budget_min and ticks_min > 0 else "ok")
        else:
            r.need = -(-2 * r.slots // ticks_min) if ticks_min > 0 else None
            r.status = "period?"
        if r.waits and r.status != "LATE":
            r.status = "WAITS"


FAULTS = ("LATE", "UNBOUNDED", "WAITS", "LIMIT")


def worst(results):
    """One result per WAITD: the most serious, then the one with most slots."""
    rank = {"LIMIT": 6, "UNBOUNDED": 5, "LATE": 4, "WAITS": 3, "MARGIN": 2, "period?": 1, "ok": 0}
    out = {}
    for r in results:
        if r.waitd is None:
            out[("limit", r.anchor)] = r
            continue
        o = out.get(r.waitd)
        margin = lambda x: (rank[x.status], -(x.budget - x.slots) if x.budget is not None and x.slots is not None
                            else (x.slots or 0))
        if o is None or margin(r) > margin(o):
            out[r.waitd] = r
    return [out[k] for k in sorted(out, key=lambda k: (isinstance(k, tuple), k if not isinstance(k, tuple) else k[1]))]


def report(prog, results, verbose=False, name=""):
    """(text, number of faults that carry no waiver)."""
    lines, faults = [], 0

    def where(pc):
        return "line %d (%s)" % (prog.line.get(pc, 0), " ".join(prog.text.get(pc, "?").split(";")[0].split()))

    def entry(pc):
        return "%s (line %d)" % (prog.labels.get(pc, "address %d" % pc), prog.line.get(pc, 0))

    for pc in sorted(prog.jfault):
        waiver = prog.waive.get(pc)
        if not waiver:
            faults += 1
        r = prog.ins(pc)[1]["rs"]
        lines.append("  %-18s %s: computed jump, targets not bounded" % ("JMPR" + (" (waived)" if waiver else ""), where(pc)))
        for e, why in prog.jfault[pc]:
            lines.append("  %-18s   from the entry %s: r%d %s" % ("", entry(e), r, why))
        lines.append("  %-18s   followed to: %s" % ("", " ".join("line %d" % prog.line.get(t, 0) for t in prog.jtargets[pc])
                                                       or "nothing"))
        if waiver:
            lines.append("  %-18s   waiver: %s" % ("", waiver))
    shown = worst(results)
    for r in shown:
        if r.waitd is None:
            lines.append("  LIMIT      from %s: more than %d states; add `; bound N` to its loops"
                         % (where(r.anchor), NODE_LIMIT))
            faults += 1
            continue
        waiver = prog.waive.get(r.waitd)
        unheard = None
        if r.status == "LATE" and waiver and not re.search(r"\blate\b", waiver, re.I):
            waiver, unheard = None, waiver         # that reason is about something else
        fault = r.status in FAULTS or r.status == "MARGIN"
        tag = r.status + (" (waived)" if waiver and fault else "")
        if r.status in FAULTS and not waiver:
            faults += 1
        if r.slots is None:
            what = "no bound: the loop at %s has none" % where(r.loop)
        else:
            what = "%d slot%s" % (r.slots, "" if r.slots == 1 else "s")
            if r.budget is not None:
                what += " of %d" % r.budget
                if r.budget_min != r.budget:
                    what += " (%d if the tick phase is against it)" % r.budget_min
                what += ", period %d" % r.period
            elif r.need is not None:
                what += ", period unknown: on time for a period of at least %d cycles" % r.need
            else:
                what += ", period unknown"
        lines.append("  %-18s %s: %s, from %s" % (tag, where(r.waitd), what, where(r.anchor)))
        for w in sorted(r.waits):
            lines.append("  %-18s   waits at %s" % ("", where(w)))
        if waiver and fault:
            lines.append("  %-18s   waiver: %s" % ("", waiver))
        if unheard:
            lines.append("  %-18s   the waiver on this line does not mention lateness and does not cover it: %s" % ("", unheard))
        if verbose and r.path:
            ls = []
            for pc in r.path:
                if not ls or ls[-1] != prog.line.get(pc):
                    ls.append(prog.line.get(pc))
            lines.append("  %-18s   path (source lines): %s" % ("", " ".join(str(x) for x in ls)))
    n = len([r for r in shown if r.waitd is not None])
    head = "%s%d WAITD checked, %d fault%s" % (name + ": " if name else "", n, faults, "" if faults == 1 else "s")
    if prog.jtargets:
        head += " (%d computed jump%s, %d not bounded)" % (len(prog.jtargets), "" if len(prog.jtargets) == 1 else "s",
                                                         len(prog.jfault))
    return "\n".join([head] + lines), faults
