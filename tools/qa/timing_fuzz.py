#!/usr/bin/env python3
"""Fuzz the static timing check (`keyerasm.py --check-timing`,
tools/keytiming.py) against the golden model (tools/keyersim.py).

The claim under test (keytiming.py's docstring): for every `WAITD k` and
every anchor (the `SETT`, `SETD` or `WAITD` that last set the deadline)
the check finds the most thread slots n any path can take from the anchor
to the first evaluation of the `WAITD`, and the `WAITD` is on time iff
n <= floor(t P / 2) (t = k after a `WAITD`/`SETT`, t = j + k after `SETD j`,
with j + k - 1 for the unlucky tick phase, reported as MARGIN). Exit status
0 means no LATE, UNBOUNDED, WAITS or LIMIT; MARGIN and "period?" (period
not a constant) are not faults.

The oracle (model only observed, never changed). At the first evaluation
of a `WAITD k` by thread t in cycle c (not a re-evaluation of a blocked
one), with target = DEADLINE(c) + k, the `WAITD` is LATE iff the target had
already been reached at the thread's previous slot: reached(NOW(c - 2),
target). An on-time `WAITD` completes at the first slot of its thread at
which the target is reached, which is the edge it is there to time; a late
one completes at once, one slot or more after that edge. This is exactly
the checker's "on time" (its budget floor(t P / 2) is that inequality for
the worst tick phase). Also measured: n = (c - anchor completion cycle) / 2,
which must not exceed the checker's slot count for that (anchor, WAITD).

Per late event the verdict uses the checker's own result for that
(anchor, WAITD) pair:
  - the anchor was itself a late WAITD: cascade, not judged;
  - status ok: BUG (unless SETD j / WAITD k with j + k = 1, which the
    checker accepts by design as "0 to 1 tick": counted as `setd01`);
  - MARGIN: documented (`margin`);
  - period?: BUG if the thread's actual period >= the period the checker
    said is enough (`need`), else `cond` (the report said so);
  - LATE, UNBOUNDED, WAITS: the checker agrees.
and per first evaluation: n > the checker's count, or a pair the checker
never saw (`unseen`), is a BUG whatever the status.

Program classes: agree-pass (checker 0, model never late), BUG (checker 0,
a BUG event), pass-doc-late (checker 0, only margin/setd01/cond lateness),
agree-fail (checker 1, model late), pessimistic (checker 1, no lateness in
the cycles run; split by fault kind).

Usage:
  timing_fuzz.py run --seed S --n N [--save DIR] [-v] [--jtab] [--fallentry]
  timing_fuzz.py one --seed S [--jtab] [--fallentry]   (one program, verbose)
  timing_fuzz.py fold --seed S --n N              (keytiming.step vs the model, one instruction)
  timing_fuzz.py replay FILE.s                    (exit 1 if it is a BUG)

--jtab adds jump tables (`ldi r5, tab; add r5, r6; jmpr r5`), --fallentry
starts thread 1 at a label thread 0 falls into: both are outside what the
checker follows (BUGs; test/qa/timing/bug_*.s). The default generator
stays inside its rules.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import collections
import io
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyersim  # noqa: E402
import keytiming as kt  # noqa: E402

M16 = 0xFFFF
FILL_REGS = ("r0", "r1", "r2", "r5")       # filler writes only these (r3, r4 loop counters, r6 JMPR, r7 period)
IN_PINS = ["ui%d" % i for i in range(3, 8)]
OUT_PINS = ["uio%d" % i for i in range(0, 4)]
EDGE_VALUES = (0, 1, 2, 0x7F, 0x80, 0xFF, 0x100, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF)


# ------------------------------------------------------------------ generator

class Gen:
    def __init__(self, rng, jtab=False):
        self.rng = rng
        self.jtab = jtab
        self.n = 0
        self.subs = {}               # name -> list of lines
        self.features = set()

    def lab(self, base="L"):
        self.n += 1
        return "%s%d" % (base, self.n)

    def reg(self):
        return self.rng.choice(FILL_REGS)

    def filler(self):
        r = self.rng
        x, y = self.reg(), self.reg()
        c = r.randrange(24)
        if c == 0:
            return "nop"
        if c == 1:
            return "addi  %s, %d" % (x, r.randint(-8, 8))
        if c == 2:
            return "%s %s" % (r.choice(["inc", "dec", "shl", "shr", "not", "neg", "swap", "rev8", "rcl", "rcr"]), x)
        if c == 3:
            return "%s %s, %s" % (r.choice(["add", "sub", "and", "or", "xor", "mov", "cmp", "tst", "adc", "sbc"]), x, y)
        if c == 4:
            return "ldi   %s, %d" % (x, r.randrange(256))
        if c == 5:
            return "ldih  %s, %d" % (x, r.randrange(256))
        if c == 6:
            return "cmpi  %s, %d" % (x, r.randrange(256))
        if c == 7:
            return "%s r5" % r.choice(["rdt", "rds", "rdcyc", "inb", "inw"])
        if c == 8:
            return "inr   %s, %s" % (x, r.choice(IN_PINS))
        if c == 9:
            return "%s %s" % (r.choice(["set", "clr", "oen", "oef", "wrc"]), r.choice(OUT_PINS))
        if c == 10:
            return "%s %s" % (r.choice(["rdc", "tstp"]), r.choice(IN_PINS))
        if c == 11:
            return r.choice(["setc", "clc"])
        if c == 12:
            return r.choice(["pushnb r0", "popnb r0"])
        if c == 13:
            return "outr  %s, %s" % (r.choice(OUT_PINS), x)
        if c == 14:
            return "andi  %s, %d" % (x, r.randrange(256))
        if c == 15:
            return "ori   %s, %d" % (x, r.randrange(256))
        if c == 16:
            return "xori  %s, %d" % (x, r.randrange(256))
        return "nop"

    def body(self, depth, n, in_sub=False, small=False):
        out = []
        for _ in range(n):
            out += self.item(depth, in_sub, small)
        return out

    def item(self, depth, in_sub=False, small=False):
        r = self.rng
        kinds = [("waitd", 10), ("setd", 3), ("fill", 10), ("delay", 5)]
        if not small:
            kinds += [("if", 6 if depth < 2 else 0), ("loopc", 3 if depth < 2 else 0),
                      ("loopb", 2 if depth < 2 else 0), ("call", 0 if in_sub else 3),
                      ("tmo", 2), ("jmpr", 1 if depth < 2 else 0), ("cbr", 3), ("bdr", 1),
                      ("raw", 1), ("tmo_wd", 1), ("jtab", 1 if (self.jtab and depth < 1) else 0)]
        tot = sum(w for _, w in kinds)
        x = r.uniform(0, tot)
        for kind, w in kinds:
            x -= w
            if x <= 0:
                break
        return getattr(self, "i_" + kind)(depth, in_sub)

    # --- items
    def i_waitd(self, depth, in_sub):
        k = self.rng.choice([1] * 8 + [2, 2, 3] + ([0] if self.rng.random() < 0.15 else []))
        return ["waitd %d" % k]

    def i_setd(self, depth, in_sub):
        out = ["setd  %d" % self.rng.choice([0, 0, 1, 1, 2, 3])]
        if self.rng.random() < 0.6:
            out += [self.filler() for _ in range(self.rng.randrange(3))]
            out += self.i_waitd(depth, in_sub)
        return out

    def i_fill(self, depth, in_sub):
        return [self.filler() for _ in range(self.rng.randint(1, 3))]

    def i_delay(self, depth, in_sub):
        n = self.rng.choice([0, 1, 2, 3, 5, 8, 12, 20, 40]) if self.rng.random() < 0.8 else self.rng.randrange(256)
        return ["delay %d" % n]

    def i_if(self, depth, in_sub):
        r = self.rng
        L, E = self.lab(), self.lab()
        c = r.randrange(7)
        p = r.choice(IN_PINS)
        if c == 0:
            head = ["%s   %s, %s" % (r.choice(["bp0", "bp1"]), p, L)]
        elif c == 1:
            head = ["tstp  %s" % p, "%s   %s" % (r.choice(["beq", "bne"]), L)]
        elif c == 2:
            head = ["rdc   %s" % p, "%s   %s" % (r.choice(["bcs", "bcc"]), L)]
        elif c == 3:
            head = ["inr   r1, %s" % p, "%s   %s" % (r.choice(["beq", "bne"]), L)]
        elif c == 4:
            head = ["%s   %s" % (r.choice(["bfe", "bfne"]), L)]
        elif c == 5:
            head = ["cmpi  r0, %d" % r.randrange(4), "%s   %s" % (r.choice(["beq", "bne", "bcs", "bcc"]), L)]
        else:
            head = ["inb   r1", "andi  r1, %d" % r.choice([1, 2, 4, 8]), "%s   %s" % (r.choice(["beq", "bne"]), L)]
        then = self.body(depth + 1, r.randint(1, 3), in_sub)
        if r.random() < 0.4:
            els = self.body(depth + 1, r.randint(1, 2), in_sub)
            return head + then + ["bra   %s" % E, "%s:" % L] + els + ["%s:" % E]
        return head + then + ["%s:" % L]

    def i_loopc(self, depth, in_sub):
        r = self.rng
        cnt = "r3" if depth == 0 else "r4"
        L = self.lab()
        return (["ldi   %s, %d" % (cnt, r.randint(1, 5)), "%s:" % L] + self.body(depth + 1, r.randint(1, 2), in_sub, small=True)
                + ["djnz  %s, %s" % (cnt, L)])

    def i_loopb(self, depth, in_sub):
        r = self.rng
        self.features.add("bound")
        cnt = "r3" if depth == 0 else "r4"
        M = r.choice([1, 3, 7])
        L = self.lab()
        src = r.choice(["inb   %s" % cnt, "rdcyc %s" % cnt])
        return ([src, "andi  %s, %d" % (cnt, M), "addi  %s, 1" % cnt, "%s:" % L]
                + self.body(depth + 1, r.randint(1, 2), in_sub, small=True)
                + ["djnz  %s, %s          ; bound %d" % (cnt, L, M)])

    def i_call(self, depth, in_sub):
        r = self.rng
        self.features.add("call")
        names = [n for n in self.subs if n.startswith(self.prefix) or n.startswith("s_")]
        if names and r.random() < 0.5:
            name = r.choice(names)
        else:
            shared = r.random() < 0.15
            name = ("s_" if shared else self.prefix) + self.lab("sub")
            if shared:
                self.features.add("shared_sub")
            self.subs[name] = None                 # reserve; fill below
            self.subs[name] = self.body(1, r.randint(1, 3), in_sub=True) + ["ret"]
        return ["call  %s" % name]

    def i_tmo(self, depth, in_sub):
        """A blocking wait (timeout form or plain) with the deadline set
        again before any WAITD can follow: within the checker's rules."""
        r = self.rng
        self.features.add("tmo")
        p = r.choice(IN_PINS)
        out = ["setd  %d" % r.randint(0, 4)]
        w = r.choice(["wt0t %s" % p, "wt1t %s" % p, "wtrt %s" % p, "wtft %s" % p, "popt r0", "pusht r0",
                      "wt1 %s" % p, "pop r0", "push r0"])
        out.append(w)
        if w.split()[0].endswith("t") and r.random() < 0.6:
            L = self.lab()
            out += ["%s   %s" % (r.choice(["bcs", "bcc"]), L), self.filler(), "%s:" % L]
        out.append("setd  %d" % r.choice([0, 1, 1, 2]))
        return out

    def i_raw(self, depth, in_sub):
        """A blocking wait between an anchor and a WAITD: WAITS (a fault)."""
        self.features.add("raw_wait")
        p = self.rng.choice(IN_PINS)
        return [self.rng.choice(["wt1 %s" % p, "wt0t %s" % p, "pop r0", "wtr %s" % p])]

    def i_tmo_wd(self, depth, in_sub):
        """A timeout form straight after a WAITD: the deadline is reached, so
        it never blocks, but the checker counts it as a wait (WAITS)."""
        self.features.add("tmo_after_waitd")
        p = self.rng.choice(IN_PINS)
        return ["waitd 1", self.rng.choice(["wt1t %s" % p, "wtrt %s" % p, "popt r0"])]

    def i_jmpr(self, depth, in_sub):
        self.features.add("jmpr")
        L = self.lab()
        return ["ldi   r6, %s" % L, "jmpr  r6"] + self.body(depth + 1, self.rng.randint(1, 2), in_sub, small=True) + ["%s:" % L]

    def i_jtab(self, depth, in_sub):
        """A jump table: JMPR to a label plus an index. The checker follows
        JMPR on an unknown register to the labels loaded into it."""
        r = self.rng
        self.features.add("jtab")
        T, E = self.lab("tab"), self.lab()
        n = r.choice([2, 4])
        cases = [self.lab("case") for _ in range(n)]
        out = ["inb   r6", "andi  r6, %d" % (n - 1), "ldi   r5, %s" % T, "add   r5, r6", "jmpr  r5", "%s:" % T]
        out += ["bra   %s" % c for c in cases]
        for c in cases:
            out += ["%s:" % c] + self.body(depth + 1, r.randint(1, 2), in_sub, small=True) + ["bra   %s" % E]
        return out + ["%s:" % E]

    def i_cbr(self, depth, in_sub):
        """Known operands, an ALU op, a conditional branch over a long
        DELAY: the checker's constant folding decides which way it goes."""
        r = self.rng
        self.features.add("cbr")

        def val():
            return r.choice(EDGE_VALUES) if r.random() < 0.7 else r.randrange(65536)
        a, b = val(), val()
        out = ["ldw   r1, %d" % a, "ldw   r2, %d" % b]
        if r.random() < 0.5:
            out.append(r.choice(["setc", "clc"]))
        c = r.randrange(5)
        if c == 0:
            out.append("%s r1, r2" % r.choice(["add", "sub", "and", "or", "xor", "mov", "cmp", "tst", "adc", "sbc"]))
        elif c == 1:
            out.append("%s r1" % r.choice(["inc", "dec", "shl", "shr", "not", "neg", "swap", "rev8", "rcl", "rcr"]))
        elif c == 2:
            out.append("addi  r1, %d" % r.randint(-128, 127))
        elif c == 3:
            out.append("cmpi  r1, %d" % r.randrange(256))
        else:
            out.append("%s r1, %d" % (r.choice(["andi", "ori", "xori"]), r.randrange(256)))
        L = self.lab()
        out += ["%s   %s" % (r.choice(["beq", "bne", "bcs", "bcc"]), L), "delay %d" % r.choice([30, 60, 120]), "%s:" % L]
        return out

    def i_bdr(self, depth, in_sub):
        L = self.lab()
        return ["bdr   %s" % L] + self.body(depth + 1, 1, in_sub, small=True) + ["%s:" % L]

    # --- whole program
    def thread(self, prefix, entry_label, period_mode, fallentry=False):
        r = self.rng
        self.prefix = prefix
        out = []
        if fallentry:
            # thread 0 sets registers, then falls into the code that thread 1
            # is started at (PC1 = t1): both threads run one main loop
            self.features.add("fallentry")
            K = r.randint(1, 5)
            out += ["ldi   r3, %d" % K, "ldi   r4, %d" % r.randint(1, 5)]
        if entry_label:
            out.append("%s:" % entry_label)
        if period_mode == "pop":
            out += ["pop   r7", "nop"]
        else:
            out += ["ldw   r7, @P%s@" % prefix]
        out.append("sett  r7")
        if fallentry:
            L = self.lab()
            out += ["waitd 1", "cmpi  %s, %d" % (r.choice(["r3", "r4"]), K), "%s   %s" % (r.choice(["beq", "bne"]), L),
                    "delay %d" % r.choice([20, 60, 120]), "%s:" % L, "waitd 1"]
        if r.random() < 0.4:
            out.append("setd  %d" % r.choice([0, 1]))
        loop = prefix + "loop"
        out.append("%s:" % loop)
        out += self.body(0, r.randint(2, 7))
        if not any(re.match(r"\s*waitd", x) for x in out):
            out += ["waitd 1"]
        end = r.random()
        if end < 0.85:
            out.append("bra   %s" % loop)
        elif end < 0.95:
            out.append("jmp   %s" % loop)
        else:
            out += ["tstp  %s" % r.choice(IN_PINS), "bne   %s" % loop, "halt"]
        return out


def generate(seed, jtab=False, fallentry=False):
    """(source with @Pa@/@Pb@ placeholders, info) for a seed. jtab: also
    generate jump tables (JMPR to a loaded label plus an index), which the
    checker does not follow (see the report)."""
    rng = random.Random(seed)
    for attempt in range(50):
        g = Gen(rng, jtab)
        two = rng.random() < 0.5
        modes = {"a": "pop" if rng.random() < 0.08 else "ldw", "b": "pop" if rng.random() < 0.08 else "ldw"}
        if fallentry:
            modes["a"] = "ldw"
            lines = g.thread("a", "t1", "ldw", fallentry=True)
            two = False
        else:
            lines = g.thread("a", None, modes["a"])
        if two:
            lines += g.thread("b", "t1", modes["b"])
        for name, body in g.subs.items():
            lines += ["%s:" % name] + body
        src = "\n".join(x if x.endswith(":") else "        " + x for x in lines) + "\n"
        try:
            keyerasm.assemble_lines(src.replace("@Pa@", "1000").replace("@Pb@", "1001"))
        except keyerasm.AsmError:
            continue
        words = keyerasm.assemble_lines(src.replace("@Pa@", "1000").replace("@Pb@", "1001"))[0]
        if max(words) > 250:
            continue
        info = {"two": two, "modes": modes, "features": sorted(g.features), "shared_t1": fallentry}
        if not two:
            info["modes"] = {"a": modes["a"]}
        return src, info
    raise RuntimeError("seed %d: no program assembled" % seed)


# ------------------------------------------------------------------ checker

def check(src):
    words, symbols, _, lines = keyerasm.assemble_lines(src)
    prog, results = kt.analyse(words, lines)
    text, faults = kt.report(prog, results, verbose=False)
    return words, symbols, prog, results, text, faults


def _ticks(prog, r):
    ins, ops = prog.ins(r.anchor)
    t = r.k + (ops["k"] if ins.name == "SETD" else 0)
    return t, (t - 1 if ins.name == "SETD" else t)


def choose_periods(src, info, rng):
    """Pick each thread's period near the smallest one the checker accepts
    (slack -1, 0, +1 at the tightest WAITD), or anywhere above it."""
    probe = src.replace("@Pa@", "4000").replace("@Pb@", "4002")
    words, symbols, prog, results, _, _ = check(probe)
    pmin = {"a": 2, "b": 2}
    for r in results:
        if r.waitd is None or r.slots is None:
            continue
        t, tmin = _ticks(prog, r)
        use = tmin if tmin > 0 else t
        if use <= 0:
            continue
        need = -(-2 * r.slots // use)
        who = {4000: ["a"], 4002: ["b"]}.get(r.period, ["a", "b"])
        for w in who:
            pmin[w] = max(pmin[w], need)
    periods = {}
    for th in info["modes"]:
        d = rng.choice([-2, -1, -1, 0, 0, 0, 1, 1, 2, 3, "far"])
        p = pmin[th] + (rng.randint(4, 3 * pmin[th] + 10) if d == "far" else d)
        cap = 255 if info["modes"][th] == "pop" else 1500
        periods[th] = max(1, min(cap, p))
    return periods, pmin


def concretise(src, periods):
    for th, p in periods.items():
        src = src.replace("@P%s@" % th, str(p))
    return src


# ------------------------------------------------------------------ model and oracle

Ev = collections.namedtuple("Ev", "cycle tid anchor waitd n late anchor_late")


def run_model(words, t1, inbox_first, cycles, in_seed):
    """Run both threads with random pins and FIFO traffic; return the first
    evaluation of every WAITD that has an anchor, as Ev records."""
    m = keyersim.Machine(trace=True)
    m.load(keyerasm.to_list(words))
    if t1 is not None:
        m.host_set_pc(1, t1)
    for tid, b in inbox_first:
        m.host_inbox_push(tid, b)
    m.host_run(0, True)
    if t1 is not None:
        m.host_run(1, True)
    rng = random.Random(in_seed)
    hist = [[0] * 4, [0] * 4]
    anchor = [None, None]               # (pc, cycle, name, late)
    blocked_at = [None, None]
    cur_late = [False, False]
    events = []
    th = m.threads
    trace = m.trace
    reached = keyersim.reached
    outside = []
    for c in range(cycles):
        if c > 4:
            x = rng.random()
            if x < 0.03:
                m.ext_ui = rng.randrange(256)
            elif x < 0.045:
                m.ext_uio = rng.randrange(256)
            elif x < 0.065:
                m.host_inbox_push(rng.randrange(2), rng.randrange(256))
            elif x < 0.09:
                m.host_outbox_pop(rng.randrange(2))
        hist[0][c & 3] = th[0].now
        hist[1][c & 3] = th[1].now
        tid = c & 1
        dl = th[tid].deadline
        n0 = len(trace)
        m.step()
        if len(trace) == n0:
            continue
        rec = trace[-1]
        if rec.pc not in words and not outside:
            outside.append(rec.cycle)
        if len(trace) > 64:
            del trace[:-2]
        ins, ops = isa.decode(rec.word)
        name = ins.name if ins is not None else None
        first = blocked_at[tid] != rec.pc
        blocked_at[tid] = None if rec.done else rec.pc
        if name == "WAITD" and first and anchor[tid] is not None:
            apc, acyc, aname, alate = anchor[tid]
            target = (dl + ops["k"]) & M16
            before = 0 if (aname == "SETT" and acyc >= c - 2) else hist[tid][(c - 2) & 3]
            late = reached(before, target)
            cur_late[tid] = late
            events.append(Ev(c, tid, apc, rec.pc, (c - acyc) // 2, late, alate))
        if rec.done and name in kt.ANCHORS:
            anchor[tid] = (rec.pc, c, name, cur_late[tid] if name == "WAITD" else False)
    return events, (outside[0] if outside else None)


def judge(prog, results, events, periods_by_tid):
    """List of (kind, event, detail) per noteworthy event."""
    by = collections.defaultdict(list)
    for r in results:
        if r.waitd is not None:
            by[(r.anchor, r.waitd)].append(r)
    out = []
    for ev in events:
        rs = by.get((ev.anchor, ev.waitd))
        if not rs:
            out.append(("unseen", ev, None))
            continue
        P = periods_by_tid.get(ev.tid)
        mine = [r for r in rs if r.period == P] or [r for r in rs if r.period is None] or rs
        slots = None if any(r.slots is None for r in mine) else max(r.slots for r in mine)
        if slots is not None and ev.n > slots:
            # a blocking instruction on the path is counted as one slot (WAITS, documented)
            out.append(("count-waits" if any(r.waits for r in mine) else "count", ev, mine[0]))
        if not ev.late:
            continue
        if ev.anchor_late:
            out.append(("cascade", ev, None))
            continue
        r = max(mine, key=lambda x: x.slots or 0)
        st = r.status
        if st == "ok":
            t, tmin = _ticks(prog, r)
            out.append(("setd01" if tmin == 0 and prog.ins(r.anchor)[0].name == "SETD" else "late", ev, r))
        elif st == "MARGIN":
            out.append(("margin", ev, r))
        elif st == "period?":
            out.append(("late" if (r.need is not None and P is not None and P >= r.need) else "cond", ev, r))
        else:
            out.append(("agree", ev, r))
    return out


BUG_KINDS = ("late", "count", "unseen")
DOC_KINDS = ("margin", "setd01", "cond")


def cycles_for(periods):
    return max(4000, min(24000, 40 * max(periods.values())))


def evaluate(src, run):
    """Checker and model on a concrete program. run = dict(cycles, in_seed,
    periods {tid: P}, inbox_first). Returns a dict with the class."""
    words, symbols, prog, results, text, faults = check(src)
    t1 = symbols.get("t1")
    events, outside = run_model(words, t1, run["inbox_first"], run["cycles"], run["in_seed"])
    notes = judge(prog, results, events, run["periods"])
    # first evaluations at which the model ran the checker's worst path with
    # zero slack (n = slots = budget, WAITD or SETT anchor, status ok)
    by = {(r.anchor, r.waitd): r for r in results if r.status == "ok" and r.budget is not None}
    edge = 0
    for ev in events:
        r = by.get((ev.anchor, ev.waitd))
        if r is not None and ev.n == r.slots == r.budget and r.budget == r.budget_min:
            edge += 1
    kinds = collections.Counter(k for k, _, _ in notes)
    passed = faults == 0
    any_late = any(ev.late for ev in events)
    if passed:
        if any(k in BUG_KINDS for k in kinds):
            cls = "BUG"
        elif any_late:
            cls = "pass-doc-late"
        else:
            cls = "agree-pass"
    else:
        cls = "agree-fail" if any_late else "pessimistic"
    fault_kinds = sorted({r.status for r in kt.worst(results) if r.status in kt.FAULTS})
    statuses = collections.Counter(r.status for r in kt.worst(results))
    slack = None
    for r in results:
        if r.budget is not None and r.slots is not None:
            t, tmin = _ticks(prog, r)
            b = r.budget_min if (tmin > 0 and r.budget_min is not None) else r.budget
            s = b - r.slots
            slack = s if slack is None else min(slack, s)
    return {"cls": cls, "passed": passed, "faults": faults, "fault_kinds": fault_kinds, "statuses": statuses,
            "notes": notes, "kinds": kinds, "n_events": len(events), "text": text, "prog": prog,
            "slack": slack, "edge": edge, "outside": outside, "bug_kinds_in_fail": (not passed) and any(k in BUG_KINDS for k in kinds)}


def make_run(seed, jtab=False, fallentry=False):
    """The concrete program and the run parameters of a seed."""
    src, info = generate(seed, jtab, fallentry)
    rng = random.Random(seed * 1000003 + 17)
    periods, pmin = choose_periods(src, info, rng)
    csrc = concretise(src, periods)
    inbox_first = []
    by_tid = {}
    for th, p in periods.items():
        tid = 0 if th == "a" else 1
        by_tid[tid] = p
        if info["modes"][th] == "pop":
            inbox_first.append((tid, p))
    if info.get("shared_t1"):
        by_tid[1] = by_tid[0]
    run = {"cycles": cycles_for(periods), "in_seed": seed * 7919 + 1, "periods": by_tid,
           "inbox_first": inbox_first}
    return csrc, run, info, pmin


# ------------------------------------------------------------------ minimise and save

def bug_key(res):
    """What a reproducer must keep: a BUG event in which the WAITD is late
    (the deadline missed) if there is one, else any BUG event."""
    bugs = [(k, ev) for k, ev, _ in res["notes"] if k in BUG_KINDS]
    late = [(k, ev) for k, ev in bugs if ev.late]
    return (late[0][0], True) if late else (bugs[0][0], False)


def _is_bug(src, run, key):
    try:
        res = evaluate(src, run)
    except (keyerasm.AsmError, KeyError, ValueError):
        return False
    kind, late = key
    return (res["cls"] == "BUG" and res["outside"] is None
            and any(k == kind and (ev.late or not late) for k, ev, _ in res["notes"]))


def minimise(src, run, kind):
    lines = src.splitlines()
    changed = True
    while changed:
        changed = False
        i = 0
        while i < len(lines):
            if re.match(r"\s*(ldw\s+r7|pop\s+r7|sett)", lines[i]):
                i += 1
                continue
            trial = lines[:i] + lines[i + 1:]
            if _is_bug("\n".join(trial) + "\n", run, kind):
                lines = trial
                changed = True
            else:
                i += 1
    return "\n".join(lines) + "\n"


HEADER = re.compile(r"^; fuzz-run: (.*)$", re.M)


def save_bug(path, seed, src, run, res=None):
    """Write the reproducer; the note names the first late BUG event,
    with line numbers of the file as written."""
    hdr = 6
    body = src
    full = "\n" * hdr + body
    res = evaluate(full, run)
    notes = [(k, ev, r) for k, ev, r in res["notes"] if k in BUG_KINDS]
    notes.sort(key=lambda x: (not x[1].late, x[1].cycle))
    k, ev, r = notes[0]
    prog = res["prog"]
    where = lambda pc: "line %d (%s)" % (prog.line.get(pc, 0), prog.text.get(pc, "?").split(";")[0].strip())
    head = ["; timing_fuzz BUG, seed %d: the checker passes this program (exit 0) and the" % seed,
            "; golden model misses a deadline.",
            "; kind %s: thread %d, cycle %d, WAITD at %s, anchor %s," % (k, ev.tid, ev.cycle, where(ev.waitd), where(ev.anchor)),
            ";   %d slots from the anchor observed; checker: %s slots, budget %s, status %s."
            % (ev.n, r.slots if r else "-", r.budget if r else "-", r.status if r else "no result for this pair"),
            "; Reproduce: python3 tools/qa/timing_fuzz.py replay %s" % os.path.relpath(path, os.path.dirname(TOOLS)),
            "; fuzz-run: cycles=%d in_seed=%d periods=%s inbox_first=%s"
            % (run["cycles"], run["in_seed"], ",".join("%d:%d" % kv for kv in sorted(run["periods"].items())),
               ",".join("%d:%d" % kv for kv in run["inbox_first"]) or "-"),
            ""]
    head[2] = head[2] + (" missed (late)" if ev.late else " not late")
    assert len(head) == hdr + 1
    with open(path, "w") as f:
        f.write("\n".join(head) + body)


def load_run(path):
    src = open(path).read()
    m = HEADER.search(src)
    kv = dict(x.split("=", 1) for x in m.group(1).split())
    periods = {int(a): int(b) for a, b in (x.split(":") for x in kv["periods"].split(","))}
    inbox = [] if kv["inbox_first"] == "-" else [tuple(int(y) for y in x.split(":")) for x in kv["inbox_first"].split(",")]
    run = {"cycles": int(kv["cycles"]), "in_seed": int(kv["in_seed"]), "periods": periods, "inbox_first": inbox}
    return src, run


# ------------------------------------------------------------------ one instruction

def fold(seed, n):
    """Differential check of keytiming.step (the checker's abstract
    interpreter) against the model on single instructions with every
    register, flag and LR known: wherever the checker keeps a value as a
    known constant, the model must agree, and the model's next PC must be
    one of the checker's successors. Returns a list of mismatches."""
    rng = random.Random(seed)
    bad = []
    at = 200
    for _ in range(n):
        word = rng.randrange(65536)
        regs = tuple(rng.choice(EDGE_VALUES) if rng.random() < 0.5 else rng.randrange(65536) for _ in range(8))
        z, c, lr = rng.randrange(2), rng.randrange(2), rng.randrange(512)
        m = keyersim.Machine(trace=True)
        m.load([word], base=at)
        t = m.threads[0]
        t.regs, t.z, t.c, t.lr = list(regs), z, c, lr
        m.host_set_pc(0, at)
        m.host_run(0, True)
        for _ in range(4):
            m.step()
            if m.trace:
                break
        recs = [x for x in m.trace if x.tid == 0]
        if not recs or not recs[0].done:
            continue
        prog = kt.Program.__new__(kt.Program)
        prog.words, prog.amask = {at: word}, 0x1FF
        prog.dec = {at: isa.decode(word)}
        prog.taken, prog.taken_reg = set(), {}
        succ = kt.step(prog, kt.St(at, regs, z, c, lr, None), {})
        ins = isa.decode(word)[0]
        name = ins.name if ins else "undefined"
        if name == "HALT":
            continue
        cand = [s for s, _ in succ if s.pc == t.pc]
        if not cand:
            bad.append((name, "%04X" % word, "pc", t.pc, [s.pc for s, _ in succ]))
            continue
        s = cand[0]
        for i in range(8):
            if s.regs[i] is not None and s.regs[i] != t.regs[i]:
                bad.append((name, "%04X" % word, "r%d" % i, t.regs[i], s.regs[i], regs, z, c))
        for nm, mv, cv in (("z", t.z, s.z), ("c", t.c, s.c), ("lr", t.lr, s.lr)):
            if cv is not None and cv != mv:
                bad.append((name, "%04X" % word, nm, mv, cv, regs, z, c))
        if s.period is not None and s.period != t.period:
            bad.append((name, "%04X" % word, "period", t.period, s.period))
    return bad


# ------------------------------------------------------------------ batch

def batch(seed0, n, save=None, verbose=False, out=sys.stdout, jtab=False, fallentry=False, save_max=1):
    cls = collections.Counter()
    kinds = collections.Counter()
    pess = collections.Counter()
    slack = collections.Counter()
    feats_bug = collections.Counter()
    bugs = []
    fail_bugs = []
    evs = 0
    edge = edge_progs = 0
    saved = 0
    t0 = time.time()
    for seed in range(seed0, seed0 + n):
        src, run, info, _ = make_run(seed, jtab, fallentry)
        res = evaluate(src, run)
        cls[res["cls"]] += 1
        kinds.update(res["kinds"])
        evs += res["n_events"]
        if res["passed"]:
            edge += res["edge"]
            edge_progs += bool(res["edge"])
        if res["passed"] and res["slack"] is not None:
            slack[max(-1, min(res["slack"], 3))] += 1
        if res["cls"] == "pessimistic":
            pess["+".join(res["fault_kinds"])] += 1
        if res["bug_kinds_in_fail"]:
            fail_bugs.append(seed)
        if res["cls"] == "BUG":
            feats_bug.update(info["features"])
            kind = bug_key(res)
            bugs.append((seed, kind[0] + ("/late" if kind[1] else "")))
            if verbose:
                print("BUG seed %d kind %s features %s" % (seed, kind, info["features"]), file=out)
            if save and saved < save_max and kind[1]:
                saved += 1
                small = minimise(src, run, kind)
                os.makedirs(save, exist_ok=True)
                save_bug(os.path.join(save, "bug_%d.s" % seed), seed, small, run)
    dt = time.time() - t0
    passed = cls["agree-pass"] + cls["BUG"] + cls["pass-doc-late"]
    print("programs %d (seeds %d..%d), %.0f s, %d WAITD first evaluations" % (n, seed0, seed0 + n - 1, dt, evs), file=out)
    print("checker passed %d (%.0f%%)" % (passed, 100.0 * passed / n), file=out)
    print("classes: %s" % dict(cls), file=out)
    print("late-event kinds: %s" % dict(kinds), file=out)
    print("pessimistic by fault kind: %s" % dict(pess), file=out)
    print("passed programs that ran a worst path at slack 0: %d (%d such first evaluations, none late)"
          % (edge_progs, edge) if not bugs else "passed programs that ran a worst path at slack 0: %d" % edge_progs, file=out)
    print("passed programs by tightest slack (slots; 3 = 3 or more): %s" % dict(sorted(slack.items())), file=out)
    if bugs:
        print("BUG seeds: %s" % bugs[:40], file=out)
        print("BUG features: %s" % dict(feats_bug), file=out)
    if fail_bugs:
        print("unsound results inside failing programs, seeds: %s" % fail_bugs[:40], file=out)
    return cls, bugs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("run")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--n", type=int, default=200)
    a.add_argument("--save")
    a.add_argument("-v", action="store_true")
    a.add_argument("--jtab", action="store_true", help="also generate jump tables")
    a.add_argument("--fallentry", action="store_true", help="thread 1 starts at a label thread 0 falls into")
    a = sub.add_parser("one")
    a.add_argument("--seed", type=int, required=True)
    a.add_argument("--jtab", action="store_true")
    a.add_argument("--fallentry", action="store_true")
    a = sub.add_parser("fold")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--n", type=int, default=20000)
    a = sub.add_parser("replay")
    a.add_argument("file")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        cls, bugs = batch(args.seed, args.n, args.save, args.v, jtab=args.jtab, fallentry=args.fallentry)
        return 1 if bugs else 0
    if args.cmd == "one":
        src, run, info, pmin = make_run(args.seed, args.jtab, args.fallentry)
        res = evaluate(src, run)
        print(src)
        print(res["text"])
        print("run", run, "pmin", pmin, "features", info["features"])
        print("class", res["cls"], "slack", res["slack"], "events", res["n_events"])
        for k, ev, r in res["notes"]:
            print("  ", k, ev, r and (r.status, r.slots, r.budget))
        return 1 if res["cls"] == "BUG" else 0
    if args.cmd == "fold":
        bad = fold(args.seed, args.n)
        print("%d instructions, %d mismatches" % (args.n, len(bad)))
        for b in bad[:30]:
            print("  ", b)
        return 1 if bad else 0
    if args.cmd == "replay":
        src, run = load_run(args.file)
        res = evaluate(src, run)
        print(res["text"])
        for k, ev, r in res["notes"]:
            if k in BUG_KINDS:
                print("  %s %s" % (k, ev))
        print("class", res["cls"])
        return 1 if res["cls"] == "BUG" else 0


if __name__ == "__main__":
    sys.exit(main())
