#!/usr/bin/env python3
"""The concurrency matrix (docs/concurrency.md, F-015 b): three catalogue
protocols on the three tiles of one Keyer-N golden model at the same time,
each judged by its own judge's check() while the other two run.

  concurrency.py pool                      the 108 pool numbers and names
  concurrency.py draw R [N]                the first N triples (default 150) for randomness R
  concurrency.py run R --shard I/N -o F    run shard I (0-based) of N of the draw, results as JSON
  concurrency.py dev --shard I/N -o F      the development set (R = 64 zeros, 10 triples)
  concurrency.py report F...               merge result files into the section 10 tables

The rule (sections 4 and 5, with the 2026-12-22 amendment of section 10):
- The pool is every judge in tools/judges/ but the UART reference judge,
  sorted by name; pool number n is the n-th (from 1).
- A member needs tile 0 when its case asks for more than 256 words (the
  512-word tile; the three serializer-mode-3 versions and
  usb_hid_keyboard). Two such members: not possible (tile 0).
- One chip, one clock: the triple runs at the highest of its members'
  clocks (each judge's RTL_CLK_HZ, else 60 MHz), every member's case is
  its rtl_case(that clock), and the run is at most BUDGET cycles; past it,
  or a member whose solo run fails at that clock: not possible (clock).
- Footprint: the case's pins, the pins its firmware's .equ lines name
  (value a pin name), the uo pins that change, the uio pins its tile ever
  enables, and the ui and uio pins whose outside level its models change,
  in its solo run. The host interface (ui0 to ui2, uo0, uo1) is no one's.
- Members placed in tile order; a later member whose footprint meets the
  placed ones has each shared pin moved: every .equ symbol that names the
  pin (its value is the pin's name, or the pin's number with the pin's
  name in the line's comment) is predefined (-D) to the lowest free pin of
  the same kind, the judge sees the pin it knows through a view, and the
  moved solo run must pass with a footprint clear of the placed ones;
  otherwise not possible (pins).
- The run: all three loaded, each tile owning its member's uio and uo
  footprint, inboxes filled, one CTRL write starting all three tiles in
  the same cycle (SEMANTICS 16.2). Each member's recording, outbox and
  models stop at its own case's cycle count (as in its solo run); the run
  lasts until the longest. Each judge's check() then runs on its member's
  view.

Needs sigrok (the judges' checks decode with it): refuses to run without.
SPDX-License-Identifier: Apache-2.0
"""
import argparse
import glob
import hashlib
import importlib
import inspect
import itertools
import json
import os
import re
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import keyer_isa as isa  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

run = kh.run_sync
N_DRAW = 150
N_DEV = 10
ZEROS = "0" * 64
DRAW_R = "4ec16474f9252c39e347f1aa49f1bb60f337ddac9849b4b619a19a2385157247"   # round 35041012's randomness (docs/concurrency.md section 10)
RESULTS = os.path.join(ROOT, "docs", "concurrency_results.json")   # the draw on the model, merged
FIRST_NIGHT = "2026-12-23"
BUDGET = 8_000_000                     # cycles of the longest case at the triple's clock
HOST_PINS = {8, 9, 10, 16, 17}
KINDS = {"uio": range(0, 8), "ui": range(11, 16), "uo": range(18, 24)}
PIN_NAME = {v: k for k, v in isa.PIN_NAMES.items()}


def kind(p):
    return next(k for k, r in KINDS.items() if p in r)


# ---------------------------------------------------------------- pool and draw

def pool():
    names = sorted(os.path.basename(p)[len("test_judge_"):-3]
                   for p in glob.glob(os.path.join(HERE, "judges", "test_judge_*.py")))
    return [n for n in names if n != "uart"]


def key(R, t):
    return hashlib.sha256(("keyer-concurrency|%s|%d,%d,%d" % ((R,) + tuple(t))).encode("ascii")).hexdigest()


def draw(R, n=N_DRAW):
    """The first n triples of pool numbers (a < b < c) by key (section 3)."""
    if not re.fullmatch(r"[0-9a-f]{64}", R):
        raise ValueError("R must be 64 lowercase hex characters")
    size = len(pool())
    return sorted(itertools.combinations(range(1, size + 1), 3), key=lambda t: key(R, t))[:n]


# ---------------------------------------------------------------- cases

def judge(pid):
    return importlib.import_module("test_judge_" + pid)


def judge_clock(pid):
    return int(getattr(judge(pid), "RTL_CLK_HZ", pj.CLOCKS[0]))


def case_at(pid, clk_hz):
    """A fresh rtl_case at clk_hz (its line models keep state), or None if
    the judge's rtl_case takes no clock and its own is another."""
    mod = judge(pid)
    if inspect.signature(mod.rtl_case).parameters:
        c = mod.rtl_case(clk_hz)
    else:
        c = mod.rtl_case()
    if int(c["clk_hz"]) != int(clk_hz):
        return None
    return c


def needs_tile0(case):
    return case.get("max_words", 256) > 256


_IDENT = re.compile(r"[A-Za-z_]\w*")


def pin_symbols(case, clk_hz=None):
    """{symbol: pin} for the firmware's .equ symbols that name a pin: those
    an instruction uses in a pin operand (keyer_isa's "pin" fields), with
    their values at the case's clock and symbols."""
    import keyerasm
    with open(pj.fw_path(case["fw"])) as f:
        src = f.read()
    lines = keyerasm.parse(src)
    equ = {ln.args[0] for ln in lines if ln.op == ".equ"}
    used = set()
    for ln in lines:
        if not ln.op or ln.op.startswith("."):
            continue
        ins = isa.BY_NAME.get(isa.ALIASES.get(ln.op, ln.op))
        if ins is None or len(ln.args) != len(ins.operands):
            continue
        for (_, kind_), arg in zip(ins.operands, ln.args):
            if kind_ == "pin":
                used |= {w for w in _IDENT.findall(arg) if w in equ}
    syms = {"CLK_HZ": int(clk_hz or case["clk_hz"])}
    syms.update(case.get("symbols") or {})
    _, values, _ = keyerasm.assemble(src, symbols=syms)
    return {s: int(values[s]) for s in sorted(used) if 0 <= int(values[s]) < 24}


# ---------------------------------------------------------------- views

class TileView:
    """What a member's line models and check see as rig.m: the chip's pads
    and outside levels through the member's pin map, its own tile's
    machine for everything else, and the cycle count stopped at the end
    of its case."""

    def __init__(self, member, chip):
        object.__setattr__(self, "_mb", member)
        object.__setattr__(self, "_k", chip)

    def pad(self):
        return self._mb.to_view(self._k.pad())

    @property
    def cycle(self):
        mb = self._mb
        if mb.t0 is not None and mb.stopped:
            return mb.t0 + mb.n_cycles
        return self._k.cycle

    @property
    def uio_oe(self):
        return self._mb.to_view(self._k.tiles[self._mb.tile].uio_oe) & 0xFF

    def __getattr__(self, name):
        if name == "ext_uio":
            return self._mb.to_view(self._k.ext_uio) & 0xFF
        if name == "ext_ui":
            return (self._mb.to_view(self._k.ext_ui << 8) >> 8) & 0xFF
        return getattr(self._k.tiles[self._mb.tile], name)

    def __setattr__(self, name, v):
        mb, k = self._mb, self._k
        if name == "ext_uio":
            old = self.ext_uio
            for b in range(8):
                if (old ^ v) >> b & 1:
                    mb.set_ext(b, (v >> b) & 1)
        elif name == "ext_ui":
            old = self.ext_ui
            for b in range(8):
                if (old ^ v) >> b & 1:
                    mb.set_ext(8 + b, (v >> b) & 1)
        else:
            setattr(k.tiles[mb.tile], name, v)


class Member:
    """One protocol on one tile: proto_judge.Rig's interface for its judge
    (models and check), through its pin map."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, pid, tile, clk_hz, moves=None):
        self.pid, self.tile, self.clk_hz = pid, tile, int(clk_hz)
        self.moves = dict(moves or {})                  # logical pin -> physical pin
        self.case = case_at(pid, clk_hz)
        if self.case is None:
            raise ValueError("%s: rtl_case takes no clock" % pid)
        self.n_cycles = int(self.case["cycles"])
        self.syms = pin_symbols(self.case)
        sym = dict(self.case.get("symbols") or {})
        for s, p in self.syms.items():
            if p in self.moves:
                sym[s] = self.moves[p]
        self.symbols = sym
        self.chip = None
        self.t0 = None
        self.stopped = False
        self.trace = []
        self.out = {0: [], 1: []}
        self.out_at = {0: [], 1: []}
        self.models = list(self.case["models"])
        self.seen_uo = 0          # physical bits that changed
        self.seen_oe = 0
        self.seen_ext = 0
        self._pad0 = self._ext0 = None

    # pin maps
    def phys(self, pin):
        return self.moves.get(pin, pin)

    def to_view(self, v):
        for lp, pp in self.moves.items():
            v = (v & ~(1 << lp)) | (((v >> pp) & 1) << lp)
        return v

    # Rig interface
    @property
    def cycle(self):
        return 0 if self.t0 is None else min(self.chip.cycle - self.t0, self.n_cycles)

    def level(self, pin):
        return (self.chip.pad() >> self.phys(pin)) & 1

    def set_ext(self, pin, v):
        k, p = self.chip, self.phys(pin)
        if p < 8:
            k.ext_uio = (k.ext_uio & ~(1 << p)) | ((1 if v else 0) << p)
        elif p < 16:
            if p < 11:
                raise ValueError("pin %d is the host interface" % p)
            k.ext_ui = (k.ext_ui & ~(1 << (p - 8))) | ((1 if v else 0) << (p - 8))
        else:
            raise ValueError("pin %d is an output (uo)" % p)

    def driven(self, pin):
        return pin >= 16 or bool((self.m.uio_oe >> pin) & 1)

    def add(self, model):
        self.models.append(model)
        return model

    def attach(self, chip):
        self.chip = chip
        self.m = TileView(self, chip)

    def pre(self, k):
        """Before each step once the tiles run: recording, models, outbox
        (test/test_catalogue.py's order), until its own case ends."""
        if self.stopped:
            return
        c = k.cycle - self.t0
        if c >= self.n_cycles:
            self.stopped = True
            return
        p = self.to_view(k.pad())
        if not self.trace or self.trace[-1][1] != p:
            self.trace.append((c, p))
        phys = k.pad()
        ext = (k.ext_ui << 8) | k.ext_uio
        if self._pad0 is None:
            self._pad0, self._ext0 = phys, ext
        self.seen_uo |= (phys ^ self._pad0) & 0xFC0000
        self.seen_oe |= k.tiles[self.tile].uio_oe & 0xFF
        for f in self.models:
            f(self)
        ext = (k.ext_ui << 8) | k.ext_uio
        self.seen_ext |= (ext ^ self._ext0) & 0xF8FF
        t = k.tiles[self.tile]
        for tid in (0, 1):
            b = t.host_outbox_pop(tid)
            if b is not None:
                self.out[tid].append(b)
                self.out_at[tid].append(k.cycle)

    def footprint(self):
        """Physical pins: the case's, the firmware's pin symbols', and what the
        run showed. Host pins left out."""
        fp = {self.phys(p) for p in self.case["pins"].values()}
        fp |= {self.symbols.get(s, p) for s, p in self.syms.items()}
        fp |= {i for i in range(24) if (self.seen_uo >> i) & 1}
        fp |= {i for i in range(8) if (self.seen_oe >> i) & 1}
        fp |= {i for i in range(16) if (self.seen_ext >> i) & 1}
        return fp - HOST_PINS

    def check(self):
        """(passed, message) from the judge's check() on this member's view."""
        try:
            if self.t0 is None:
                return False, "the firmware never started"
            self.case["check"](self)
            return True, ""
        except Exception as e:     # an AssertionError is a fail; anything else too, with its text
            tb = traceback.format_exception_only(type(e), e)[-1].strip()
            return False, tb[:400]


# ---------------------------------------------------------------- one chip

def run_chip(members, own_all=False, io=None):
    """Load, own, fill and start the members together; run until the longest
    case ends. own_all: the (only) member's tile owns every uio and uo pin
    (the solo run, where the footprint is not known yet). io: a dict that
    receives, as tools/faults.py's io_log, every cycle's inputs and pads
    from the chip's cycle 0 (test/test_concurrency.py replays them into
    the RTL)."""
    k = KeyerN(3)
    k.ext_uio = 0xFF
    for mb in members:
        mb.attach(k)
    started = [None]

    ins, outs = [], []

    def pre(kk):
        if started[0] is None:
            if any(t.running for mb in members for t in kk.tiles[mb.tile].threads):
                started[0] = kk.cycle
                for mb in members:
                    mb.t0 = kk.cycle
        if started[0] is not None:
            for mb in members:
                mb.pre(kk)
        if io is not None:
            c = kk.cycle
            i = (kk.ext_ui & 0xFF, kk.ext_uio & 0xFF)
            if not ins or ins[-1][1:] != i:
                ins.append((c,) + i)
            o = tuple(kk.pads())
            if not outs or outs[-1][1:] != o:
                outs.append((c,) + o)

    t = ModelTransport(k, on_cycle=pre)
    fe = kh.KeyerHost(t)
    own = [0] * kh.OWN_BYTES
    for mb in members:
        h = kh.KeyerHost(t, core=mb.tile)
        mw = mb.case.get("max_words", 256)
        words, _, _ = pj.assemble(pj.fw_path(mb.case["fw"]), mb.clk_hz, mb.symbols, mw)
        used = max(i for i, w in enumerate(words) if w) + 1
        run(h.load_program(words[:used]))
        if own_all:
            pins = list(range(8)) + list(range(18, 24))
        else:
            pins = [p for p in mb.fp if p < 8 or p >= 18]
        for p in pins:
            own[p if p < 8 else p - 10] |= 1 << mb.tile
    run(fe.own(own))
    for mb in members:
        run(kh.KeyerHost(t, core=mb.tile).push(0, mb.case["inbox"]))
    mask = sum(1 << mb.tile for mb in members)
    run(kh.KeyerHost(kh.CoreSelect(t, mask)).run(1))
    end = max(mb.n_cycles for mb in members)
    while started[0] is None or k.cycle - started[0] < end:
        pre(k)
        k.step()
    for mb in members:
        mb.stopped = True
    if io is not None:
        io.update(ins=ins, outs=outs, cycles=k.cycle)
    return [mb.check() for mb in members]


_SOLO = {}


def solo(pid, tile, clk, moves):
    """(passed, message, footprint, cycles) of the member alone; cached."""
    key_ = (pid, tile, clk, tuple(sorted(moves.items())))
    if key_ not in _SOLO:
        mb = Member(pid, tile, clk, moves)
        ok, msg = run_chip([mb], own_all=True)[0]
        _SOLO[key_] = (ok, msg, sorted(mb.footprint()), mb.n_cycles)
    return _SOLO[key_]


def free_pin(k, taken):
    for p in KINDS[k]:
        if p not in taken:
            return p
    return None


def run_triple(t, names=None, log=print, io=None):
    """Place and run one triple of pool numbers. A dict for the results; io
    as run_chip's, for the triple's run."""
    names = names or pool()
    pids = [names[i - 1] for i in t]
    res = dict(triple=list(t), pids=pids)
    t_start = time.time()
    clocks = {p: judge_clock(p) for p in pids}
    clk = max(clocks.values())
    res["clk_hz"] = clk
    cases = {}
    for p in pids:
        c = case_at(p, clk)
        if c is None:
            res.update(status="not possible", why="clock", detail="%s: rtl_case takes no clock" % p)
            return res
        cases[p] = c
    longest = max(int(c["cycles"]) for c in cases.values())
    res["cycles"] = longest
    if longest > BUDGET:
        res.update(status="not possible", why="clock",
                   detail="the longest case is %d cycles at %d Hz, past %d" % (longest, clk, BUDGET))
        return res
    zero = [p for p in pids if needs_tile0(cases[p])]
    if len(zero) > 1:
        res.update(status="not possible", why="tile 0", detail="%s need tile 0" % " and ".join(zero))
        return res
    order = zero + [p for p in pids if p not in zero]
    placed, used, members = [], set(), []
    for tile, p in enumerate(order):
        ok, msg, fp, _ = solo(p, tile, clk, {})
        if not ok:
            res.update(status="not possible", why="clock",
                       detail="%s alone on tile %d at %d Hz fails: %s" % (p, tile, clk, msg))
            return res
        fp = set(fp)
        moves = {}
        clash = sorted(fp & used)
        if clash:
            syms = pin_symbols(cases[p])
            named = set(syms.values())
            taken = used | fp
            for q in clash:
                if q not in named:
                    res.update(status="not possible", why="pins",
                               detail="%s: pin %s is not named by a .equ symbol" % (p, PIN_NAME[q]))
                    return res
                np_ = free_pin(kind(q), taken)
                if np_ is None:
                    res.update(status="not possible", why="pins",
                               detail="%s: no free %s pin for %s" % (p, kind(q), PIN_NAME[q]))
                    return res
                moves[q] = np_
                taken.add(np_)
            ok, msg, fp2, _ = solo(p, tile, clk, moves)
            if not ok:
                res.update(status="not possible", why="pins",
                           detail="%s moved %s fails alone: %s" % (
                               p, ", ".join("%s->%s" % (PIN_NAME[a], PIN_NAME[b]) for a, b in moves.items()), msg))
                return res
            fp = set(fp2)
            if fp & used:
                res.update(status="not possible", why="pins",
                           detail="%s moved still uses %s" % (p, ", ".join(PIN_NAME[x] for x in sorted(fp & used))))
                return res
        used |= fp
        placed.append(dict(pid=p, tile=tile, moves={PIN_NAME[a]: PIN_NAME[b] for a, b in moves.items()},
                           footprint=[PIN_NAME[x] for x in sorted(fp)]))
        mb = Member(p, tile, clk, moves)
        mb.fp = fp
        members.append(mb)
    results = run_chip(members, io=io)
    res["members"] = []
    for d, (ok, msg) in zip(placed, results):
        d.update(passed=ok, message=msg, solo_passed=True)
        d["changed"] = not ok          # its solo run on this tile with these moves passed
        res["members"].append(d)
    res["status"] = "passed" if all(ok for ok, _ in results) else "failed"
    res["seconds"] = round(time.time() - t_start, 1)
    log("%s %s at %d Hz: %s (%.0f s)" % (t, "+".join(pids), clk, res["status"], res["seconds"]))
    return res


def tonight(today=None):
    """The draw orders the nightly RTL job runs (section 8): the possible
    triples of the committed model results in draw order, two a night from
    FIRST_NIGHT, round again after the last."""
    import datetime
    if DRAW_R is None or not os.path.exists(RESULTS):
        return []
    with open(RESULTS) as f:
        rs = json.load(f)
    poss = sorted(r["order"] for r in rs if r["status"] in ("passed", "failed"))
    if not poss:
        return []
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    n = (today - datetime.date.fromisoformat(FIRST_NIGHT)).days
    i = (2 * max(n, 0)) % len(poss)
    return [poss[i], poss[(i + 1) % len(poss)]] if len(poss) > 1 else poss


# ---------------------------------------------------------------- CLI

def shard(items, spec):
    i, n = (int(x) for x in spec.split("/"))
    return [x for j, x in enumerate(items) if j % n == i]


def report(paths):
    rs = []
    for p in paths:
        with open(p) as f:
            rs.extend(json.load(f))
    rs.sort(key=lambda r: r["order"])
    lines = []
    poss = [r for r in rs if r["status"] in ("passed", "failed")]
    lines.append("Triples: %d. Possible: %d. Passed: %d." % (
        len(rs), len(poss), sum(r["status"] == "passed" for r in rs)))
    why = {}
    for r in rs:
        if r["status"] == "not possible":
            why[r["why"]] = why.get(r["why"], 0) + 1
    lines.append("Not possible: " + ", ".join("%s %d" % kv for kv in sorted(why.items())))
    err = sum(r["status"] == "error" for r in rs)
    if err:
        lines.append("HARNESS ERRORS: %d triples were not judged (FB-028); the count above is not a result." % err)
    lines.append("")
    lines.append("| Order | Triple | Members (tile) | Clock | Result | Detail |")
    lines.append("|---|---|---|---|---|---|")
    for r in rs:
        if "members" in r:
            mem = "; ".join("%s (%d%s)" % (m["pid"], m["tile"],
                                           ", " + ", ".join("%s to %s" % kv for kv in m["moves"].items())
                                           if m["moves"] else "") for m in r["members"])
            det = "; ".join("%s: %s" % (m["pid"], m["message"]) for m in r["members"] if not m["passed"])
        else:
            mem, det = " + ".join(r["pids"]), r.get("why", "") + ": " + r.get("detail", "")
        lines.append("| %d | %s | %s | %s | %s | %s |" % (
            r["order"], ",".join(map(str, r["triple"])), mem,
            "%g MHz" % (r["clk_hz"] / 1e6) if "clk_hz" in r else "", r["status"], det.replace("|", "/")))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pool")
    d = sub.add_parser("draw")
    d.add_argument("R")
    d.add_argument("n", nargs="?", type=int, default=N_DRAW)
    for name in ("run", "dev"):
        r = sub.add_parser(name)
        if name == "run":
            r.add_argument("R")
        r.add_argument("--shard", default="0/1")
        r.add_argument("-o", "--out", required=True)
        r.add_argument("--only", type=int, nargs="*", help="draw orders (from 1) to run")
    rp = sub.add_parser("report")
    rp.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "pool":
        for i, n in enumerate(pool(), 1):
            print(i, n)
        return 0
    if a.cmd == "draw":
        for i, t in enumerate(draw(a.R, a.n), 1):
            print(i, t, "+".join(pool()[x - 1] for x in t))
        return 0
    if a.cmd == "report":
        text = report(a.files)
        print(text)
        return 1 if "HARNESS ERRORS" in text else 0
    if not pj.sigrok_ready():
        print("sigrok-cli and the pinned decoders are needed (the judges' checks decode with them)")
        return 2
    R = ZEROS if a.cmd == "dev" else a.R
    items = list(enumerate(draw(R, N_DEV if a.cmd == "dev" else N_DRAW), 1))
    if a.only:
        items = [x for x in items if x[0] in a.only]
    out = []
    for order, t in shard(items, a.shard):
        try:
            r = run_triple(t)
        except Exception as e:
            r = dict(triple=list(t), pids=[pool()[x - 1] for x in t], status="error",
                     why="harness", detail=traceback.format_exc()[-600:])
            print(t, "error", e)
        r["order"] = order
        r["R"] = R
        out.append(r)
        with open(a.out, "w") as f:
            json.dump(out, f, indent=1)
    # A triple the harness could not run is not a result: the shard fails so
    # that it shows (FB-028: every triple errored and the shards passed).
    return 1 if any(r["status"] == "error" for r in out) else 0


if __name__ == "__main__":
    sys.exit(main())
