#!/usr/bin/env python3
"""The fault matrix (docs/faults.md; FACTORY_LOG F-011 b) on the Keyer-N
golden model (tools/keyersim_n.py, SEMANTICS 16 and 18).

For one catalogue protocol, three tiles of one chip:

  tile 0  the protocol's firmware and message, from its judge's rtl_case()
          (the same case the nightly RTL run and the bench use), with the
          judge's line models on its pins;
  tile 1  fw/fault_at.s, ACT 0: after a delay from the line's first edge it
          inverts the passed-through copies for one unit interval;
  tile 2  fw/fault_at.s, ACT 1: after a delay it arms its capture engine on
          uio 0-3, where the flipped and the clean copies sit side by side.

The line under test (one pin, or a differential pair) is passed through by
the crossbar (PASS, 18.2) to uio0 (and uio1) with XOR, owned by tile 1, and
to uio2 (and uio3) without XOR: the flipped and the clean copy, both two
cycles behind the source pad. A line on a `uo` pin reaches the crossbar
through an outside wire to a free `ui` pin (the model copies the pad level
each cycle; on a board, a jumper). The judge's own check() then decodes the
recording twice, once with the line replaced by the clean copy and once by
the flipped copy, with every other pin as tile 0 drove it.

docs/faults.md is the pre-registration: its table names each protocol's line
and outcome prediction, and its rule fixes how the bit is chosen and how an
outcome is named. This file reads the table from there.

Run: python3 tools/faults.py [id ...]       (prints one result line each)
     python3 -m pytest tools/test_faults.py
"""

import collections
import contextlib
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

DOC = os.path.join(REPO, "docs", "faults.md")
FAULT_FW = os.path.join(REPO, "fw", "fault_at.s")

FLIP = (0, 1)            # uio0, uio1: copies passed with XOR (tile 1's bit)
CLEAN = (2, 3)           # uio2, uio3: copies passed without XOR
WIRE_PINS = (15, 14, 13, 12, 11)   # ui7 .. ui3: the outside wire's input, first free one
SKIP = 64                # edges in the first SKIP cycles of the run are start-up, not data
MIN_UI = 8               # a unit interval under this many cycles: too fast (rule 4)
MIN_AFTER = 256          # the flip starts at least this long after the line's first edge
CAP_BASE, CAP_LEN = 64, 190      # words 64..253: fits a 256-word tile (lineage, SEMANTICS 17)
CAP_LATENCY = 2          # a tile records a pad two cycles late (its synchroniser, isa.md 1)
ERROR_ROW = re.compile(r"warn|err|invalid|fail|violation|bad|mismatch", re.I)
ERROR_TEXT = re.compile(r"\b(error|errors|invalid|warning|mismatch|wrong|bad|fail(ed|ure)?|"
                        r"violation|unexpected|missing|glitch|illegal|unknown)\b", re.I)

run = kh.run_sync


# ---------------------------------------------------------------- the table

Row = collections.namedtuple("Row", "id lines pins prediction note")


def table(path=DOC):
    """The pre-registered rows of docs/faults.md section "The table":
    {id: Row}. `lines` is a tuple of the rtl_case pin names flipped
    together (empty when the row is not applicable)."""
    with open(path) as f:
        text = f.read()
    sec = text.split("\n## 4. The table", 1)[1].split("\n## ", 1)[0]
    out = {}
    for ln in sec.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 5 or not cells[0].startswith("`"):
            continue
        pid = cells[0].strip("`")
        lines = tuple(x.strip("` ") for x in cells[1].split("+")) if cells[1] not in ("", "-") else ()
        out[pid] = Row(pid, lines, cells[2], cells[3].split(" (")[0], cells[4])
    return out


def results(path=DOC):
    """The outcomes recorded in docs/faults.md section 6.3: {id: outcome}."""
    with open(path) as f:
        text = f.read()
    sec = text.split("\n### 6.3 ", 1)[1].split("\n### ", 1)[0]
    out = {}
    for ln in sec.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0].startswith("`"):
            out[cells[0].strip("`")] = cells[2].strip("*")
    return out


def judge(pid):
    """The catalogue judge of a row, else its case in tools/fault_cases/
    (the firmware written before the catalogue, docs/faults.md section 5)."""
    import importlib
    name = pid.replace("-", "_")
    try:
        return importlib.import_module("test_judge_" + name)
    except ModuleNotFoundError as e:
        if e.name != "test_judge_" + name:
            raise
        return importlib.import_module("fault_cases.case_" + name)


def case_of(pid, asserts=True, clk_hz=None):
    """A fresh rtl_case() of the judge (its line models keep state). With
    asserts=False, from a copy of the judge module compiled with its
    assert statements stripped (decode_pairs). clk_hz: the case's clock
    (tools/bench_faults.py: the board's); by default the judge's
    RTL_CLK_HZ, else 60 MHz."""
    mod = judge(pid)
    if not asserts:
        import types
        name = mod.__name__ + "_noassert"
        if name not in sys.modules:
            m2 = types.ModuleType(name)
            m2.__file__ = mod.__file__
            with open(mod.__file__) as f:
                src = f.read()
            exec(compile(src, mod.__file__, "exec", optimize=1), m2.__dict__)
            sys.modules[name] = m2
        mod = sys.modules[name]
    case = mod.rtl_case(clk_hz or getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0]))
    case["_module"] = mod
    return case


def sigrok_entries(mod):
    """The functions through which a judge runs sigrok: pj.decode, and the
    judge's own `sigrok(vcd, stack, timeout)` where it reads the JSON trace
    itself (nrf24l01, swim: FB-010)."""
    out = [(pj, "decode")]
    if mod is not None and callable(getattr(mod, "sigrok", None)):
        out.append((mod, "sigrok"))
    return out


@contextlib.contextmanager
def hook_sigrok(mod, on_call):
    """Wrap every sigrok entry of the judge: on_call(stack, result or
    SigrokError) after each call; the SigrokError is raised on."""
    saved = []
    for owner, attr in sigrok_entries(mod):
        real = getattr(owner, attr)

        def wrapped(*a, _real=real, _own=owner is not pj, **kw):
            if _own:
                stack = getattr(mod, "STACK", None) or ["sigrok"]
            else:
                stack = kw.get("stack", a[1] if len(a) > 1 else None)
            try:
                anns = _real(*a, **kw)
            except pj.SigrokError as e:
                on_call(list(stack or []), e)
                raise
            on_call(list(stack or []), anns)
            return anns
        saved.append((owner, attr, real))
        setattr(owner, attr, wrapped)
    try:
        yield
    finally:
        for owner, attr, real in saved:
            setattr(owner, attr, real)


# ---------------------------------------------------------------- the rig

class ChipView:
    """What a line model that uses rig.m directly sees: the chip's pads,
    external levels and cycle count (KeyerN), everything else tile 0's.
    A model writing tile 0's ext_uio would be overwritten by KeyerN.step."""

    def __init__(self, k):
        object.__setattr__(self, "_k", k)

    def pad(self):
        return self._k.pad()

    @property
    def cycle(self):
        return self._k.cycle

    def __getattr__(self, name):
        if name in ("ext_uio", "ext_ui"):
            return getattr(self._k, name)
        return getattr(self._k.tiles[0], name)

    def __setattr__(self, name, v):
        if name in ("ext_uio", "ext_ui"):
            setattr(self._k, name, v)
        else:
            setattr(self._k.tiles[0], name, v)


class FaultRig:
    """What a judge's models and check() see (proto_judge.Rig's interface),
    on a three-tile KeyerN. Cycle 0 is tile 0's first running cycle (as in
    test/test_catalogue.py's Recorder)."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, case, lines, flip, cap, io_log=False):
        """lines: tile 0's pins under test (1 or 2). flip, cap: tile 1's and
        tile 2's (D, W) in cycles after the source's first edge as tile 1
        observes it, W the flip width (fault_at.s); None leaves the tile
        idle."""
        self.case = case
        self.flip_arg, self.cap_arg = flip, cap      # tile 1's and tile 2's (D, W), as given
        self.clk_hz = int(case["clk_hz"])
        self.lines = list(lines)
        k = self.k = KeyerN(3)
        self.m = ChipView(k)
        k.ext_uio = 0xFF
        used_ui = {p for p in case["pins"].values() if 8 <= p < 16}
        self.src, self.wire = [], {}
        for p in self.lines:
            if p < 8:
                self.src.append(p)
            else:                                   # a uo pin (or ui: refused below)
                if p < 16:
                    raise ValueError("pin %d is an input" % p)
                w = next(x for x in WIRE_PINS if x not in used_ui and x not in self.wire.values())
                self.wire[p] = w
                self.src.append(w)
        self.t0 = None
        self.io_log = io_log
        self.io_in, self.io_out = [], []   # (cycle, ext_ui, ext_uio), (cycle, uo, uio_out, uio_oe) on change
        self.flipmask = 0
        self.models = []
        self.recording = True
        self.trace = []
        self.out = {0: [], 1: []}
        self.b = []                  # tile 1's flip bits per cycle from t0
        self.trig = None             # cycle (from t0) tile 2's capture triggered
        self.first_edge = None       # cycle (from t0) of the source's first change
        self._src_prev = None
        t = ModelTransport(k, on_cycle=self._pre)
        hs = [kh.KeyerHost(t, core=i) for i in range(3)]
        fe = kh.KeyerHost(t)
        words, _, _ = pj.assemble(pj.fw_path(case["fw"]), self.clk_hz, case.get("symbols"),
                                  case.get("max_words", 256))
        used = max(i for i, w in enumerate(words) if w) + 1
        run(hs[0].load_program(words[:used]))
        fa = fault_words(self.src[0])
        for i in (1, 2):
            run(hs[i].load_program(fa))
        own = [0x01] * kh.OWN_BYTES
        cfg = [0] * kh.PASS_BYTES
        for j, s in enumerate(self.src):
            own[FLIP[j]] = own[CLEAN[j]] = 0x02
            cfg[FLIP[j]] = kh.pass_byte(s, xor=True)
            cfg[CLEAN[j]] = kh.pass_byte(s)
        run(fe.own(own))
        run(fe.passthru(cfg))
        mask = 0
        for j in range(len(self.src)):
            mask |= 1 << FLIP[j] | 1 << CLEAN[j]
        self.mask = mask
        run(hs[2].capture_config(0, mask, base=CAP_BASE, length=CAP_LEN))
        flipmask = sum(1 << FLIP[j] for j in range(len(self.src)))
        if cap is not None:
            run(hs[2].push(0, fault_inbox(1, 0, cap[0], 16)))
            run(hs[2].run(1))
        if flip is not None:
            run(hs[1].push(0, fault_inbox(0, flipmask, flip[0], flip[1])))
            run(hs[1].run(1))
        run(hs[0].push(0, case["inbox"]))
        self.hosts = hs
        self.models = list(case["models"])
        self.flipmask = flipmask
        run(hs[0].run(1))

    # Rig interface
    @property
    def cycle(self):
        return 0 if self.t0 is None else self.k.cycle - self.t0

    def level(self, pin):
        return (self.k.pad() >> pin) & 1

    def set_ext(self, pin, v):
        k = self.k
        if pin < 8:
            k.ext_uio = (k.ext_uio & ~(1 << pin)) | ((1 if v else 0) << pin)
        elif pin < 16:
            if pin < 11:
                raise ValueError("pin %d is the host interface" % pin)
            b = pin - 8
            k.ext_ui = (k.ext_ui & ~(1 << b)) | ((1 if v else 0) << b)
        else:
            raise ValueError("pin %d is an output (uo)" % pin)

    def driven(self, pin):
        return pin >= 16 or bool((self.m.uio_oe >> pin) & 1)

    def add(self, model):
        self.models.append(model)
        return model

    # stepping
    def _pre(self, k):
        self._pre_step(k)
        if self.io_log:
            c = k.cycle
            i = (k.ext_ui & 0xFF, k.ext_uio & 0xFF)
            if not self.io_in or self.io_in[-1][1:] != i:
                self.io_in.append((c,) + i)
            o = tuple(k.pads())
            if not self.io_out or self.io_out[-1][1:] != o:
                self.io_out.append((c,) + o)

    def io(self):
        """What test/test_faults.py replays into the RTL: every cycle's
        inputs and the pads the model shows, from the chip's cycle 0 (a
        fresh KeyerN is the RTL right after reset), and the cycle count."""
        return dict(ins=list(self.io_in), outs=list(self.io_out), cycles=self.k.cycle)

    def _pre_step(self, k):
        """Before every step (the host transport's steps included): the
        outside wire; then, once tile 0 runs, the recording of the coming
        cycle (as test/test_catalogue.py's Recorder, before the models) and
        the judge's models."""
        if self.wire:
            pad = k.pad()
            for p, w in self.wire.items():
                lv = (pad >> p) & 1
                k.ext_ui = (k.ext_ui & ~(1 << (w - 8))) | (lv << (w - 8))
        if self.t0 is None:
            if not any(t.running for t in self.m.threads):
                return
            self.t0 = k.cycle
        if not self.recording:
            return
        c = k.cycle - self.t0
        p = k.pad()
        if not self.trace or self.trace[-1][1] != p:
            self.trace.append((c, p))
        self.b.append((k.tiles[1].uio_out & self.flipmask) != 0)
        s = (p >> self.src[0]) & 1
        if self._src_prev is not None and s != self._src_prev and self.first_edge is None:
            self.first_edge = c
        self._src_prev = s
        if self.trig is None and k.tiles[2].cr.cap_trig:
            self.trig = c - 1            # set by the step of cycle c - 1, entry 0 is s(c - 1)
        for f in self.models:
            f(self)
        for tid in (0, 1):
            b = self.m.host_outbox_pop(tid)
            if b is not None:
                self.out[tid].append(b)

    def go(self):
        k = self.k
        while k.cycle - self.t0 < int(self.case["cycles"]):
            self._pre(k)
            k.step()
        self.recording = False
        return self

    # views
    def view(self, which):
        """The trace with each line under test replaced by its clean or its
        flipped copy (which = "clean" or "flip"); the original is kept as
        self.raw."""
        if not hasattr(self, "raw"):
            self.raw = self.trace
        copies = CLEAN if which == "clean" else FLIP
        out = []
        for c, p in self.raw:
            for j, pin in enumerate(self.lines):
                bit = (p >> copies[j]) & 1
                p = (p & ~(1 << pin)) | (bit << pin)
            out.append((c, p))
        self.trace = out
        return self

    def flip_span(self):
        """(start, length) of tile 1's flip, in cycles from t0, or None."""
        on = [i for i, v in enumerate(self.b) if v]
        if not on:
            return None
        return on[0], len(on)            # self.b[c]: tile 1's bit during cycle c

    def capture(self):
        """Tile 2's capture: drain it through the host (both its threads have
        halted or never ran). [(delta, nibble)]."""
        h = self.hosts[2]
        run(h.stop())
        run(h.capture_disarm())
        return run(h.capture_read())


def fault_words(src):
    words, _, _ = pj.assemble(FAULT_FW, 60_000_000, {"SRC": src}, 512)
    used = max(i for i, w in enumerate(words) if w) + 1
    return words[:used]


def encode_delay(d):
    """(P, K, R) with P * K + R = d, K >= 1, P >= 16, R >= 64 (fault_at.s)."""
    d = int(d)
    if d < 80:
        raise ValueError("delay %d under 80 cycles" % d)
    k = max(1, math.ceil((d - 64) / 60000))
    p = (d - 64) // k
    return p, k, d - p * k


def fault_inbox(act, mask, d, w):
    p, k, r = encode_delay(d)
    w = int(w)
    return [act, mask, p >> 8, p & 0xFF, k, r >> 8, r & 0xFF, w >> 8, w & 0xFF]


# ---------------------------------------------------------------- the rule

def line_changes(edges):
    """Change cycles of an edge list, without the start-up ones."""
    return [c for c, _ in edges[1:] if c >= SKIP]


def choose(edges, first_edge, later=0):
    """docs/faults.md rule 3: the unit interval UI is the shortest gap
    between consecutive changes of the clean copy; the flip starts at the
    first change at or after the middle of the activity (and at least
    MIN_AFTER cycles after the first edge) and lasts UI. Returns (start,
    UI) or raises Unfit."""
    ch = line_changes(edges)
    if len(ch) < 3:
        raise Unfit("the line changes %d times after start-up" % len(ch))
    ui = min(b - a for a, b in zip(ch, ch[1:]))
    if ui < MIN_UI:
        raise Unfit("too fast: unit interval %d cycles (under %d)" % (ui, MIN_UI))
    mid = (ch[0] + ch[-1]) / 2
    for i, c in enumerate(ch):
        if c >= mid and c >= first_edge + MIN_AFTER:
            if i + later >= len(ch):
                raise Unfit("no change %d places after the rule-3 one" % later)
            return ch[i + later], ui
    raise Unfit("no change after the middle of the line's activity")


class Unfit(Exception):
    pass


def record_decodes(sink, mod=None):
    """Collect every annotation the judge's check() gets from sigrok."""
    return hook_sigrok(mod, lambda stack, r: None if isinstance(r, Exception) else sink.extend(r))


def errors_in(anns):
    return [a for a in anns if ERROR_ROW.search(a.row) or ERROR_TEXT.search(a.text)]


def judge_view(rig, which):
    """Run the judge's check() on one copy: ("pass", anns) or ("fail", anns,
    message) or ("crash", anns, message) for a decoder that failed."""
    rig.view(which)
    anns = []
    try:
        with record_decodes(anns, rig.case.get("_module")):
            rig.case["check"](rig)
    except AssertionError as e:
        return "fail", anns, str(e)[:400]
    except pj.SigrokError as e:
        return "crash", anns, str(e)[-400:]
    return "pass", anns, ""


Result = collections.namedtuple("Result", "id outcome detail flip ui capture io rig", defaults=(None, None))


def run_one(pid, lines=None, later=0, io_log=False, clk_hz=None):
    """Run one protocol through the matrix. Returns a Result whose outcome
    is one of docs/faults.md's: caught, silent, masked, crash, or n/a
    (Unfit's reason). clk_hz: run the case at this clock (case_of)."""
    case = case_of(pid, clk_hz=clk_hz)
    if lines is None:
        lines = table()[pid].lines
    pins = [case["pins"][n] for n in lines]
    # every run gets a fresh case: a judge's line models keep state
    # run 1: the clean copy, and the overheads of fault_at.s's two actions
    d0, w0, dc0 = 200, 64, 120
    r1 = FaultRig(case, pins, flip=(d0, w0), cap=(dc0, 16)).go()
    if r1.first_edge is None:
        return Result(pid, "n/a", "the line never changes", None, None, None)
    span1 = r1.flip_span()
    if span1 is None or r1.trig is None:
        return Result(pid, "n/a", "the run ends before %d cycles after the line's first edge" % d0,
                      None, None, None)
    o_b = span1[0] - r1.first_edge - d0
    o_w = span1[1] - w0
    o_c = r1.trig - r1.first_edge - dc0
    clean_edges = r1.view("clean").edges(pins[0])
    try:
        start, ui = choose(clean_edges, r1.first_edge, later)
    except Unfit as e:
        return Result(pid, "n/a", str(e), None, None, None)
    margin = max(64, min(4 * ui, start - r1.first_edge - o_c - 80))
    want = (start, ui)
    for _ in range(3):
        d = want[0] - r1.first_edge - o_b
        w = want[1] - o_w
        dc = start - margin - r1.first_edge - o_c
        rig = FaultRig(case_of(pid, clk_hz=clk_hz), pins, flip=(d, w), cap=(dc, 16), io_log=io_log).go()
        got = rig.flip_span()
        if got is not None and abs(got[0] - start) <= 1 and abs(got[1] - ui) <= 1:
            break
        if got is None:
            return Result(pid, "n/a", "the run ends before the flip", None, ui, None)
        o_b += got[0] - start
        o_w += got[1] - ui
    else:
        raise RuntimeError("%s: tile 1 did not land the flip at %d (got %r)" % (pid, start, got))
    clean = judge_view(rig, "clean")
    if clean[0] != "pass":
        return Result(pid, "n/a", "the clean copy does not pass the judge: %s %s" % (clean[0], clean[2]),
                      got, ui, None, rig.io() if io_log else None)
    verdict = judge_view(rig, "flip")
    # the same run again with the judge's asserts stripped, so that its
    # check() makes every sigrok call on both copies (rule 5)
    rig2 = FaultRig(case_of(pid, asserts=False, clk_hz=clk_hz), pins, flip=(d, w), cap=(dc, 16)).go()
    if rig2.trace != rig.raw or rig2.flip_span() != got:
        raise RuntimeError("%s: the second run differs from the first" % pid)
    pairs = decode_pairs(rig2)
    cap = capture_check(rig, got)
    outcome, detail = classify(pairs)
    detail += "; the judge on the flipped copy: %s %s" % (verdict[0], verdict[2][:160])
    return Result(pid, outcome, detail, got, ui, cap, rig.io() if io_log else None, rig)


def decode_pairs(rig):
    """Every sigrok call the (assert-free) check() makes on the clean copy,
    paired in order with the same call on the flipped copy: [(stack, clean
    annotations, flipped annotations or the SigrokError)]."""
    calls = {}
    for which in ("clean", "flip"):
        got = calls[which] = []
        try:
            with hook_sigrok(rig.case.get("_module"), lambda stack, r, got=got: got.append((stack, r))):
                rig.view(which)
                rig.case["check"](rig)
        except Exception:               # noqa: BLE001: past a stripped assert anything may fail
            pass
    if len(calls["flip"]) < len(calls["clean"]):
        raise RuntimeError("the check made %d sigrok calls on the clean copy and %d on the flipped one"
                           % (len(calls["clean"]), len(calls["flip"])))
    return [(c[0], c[1], f[1]) for c, f in zip(calls["clean"], calls["flip"])]


def classify(pairs):
    """docs/faults.md rule 5, from sigrok's output alone: crash, caught,
    silent or masked, with the first difference."""
    if not pairs:
        return "n/a", "the judge's check runs no sigrok decoder"
    for stack, a, b in pairs:
        if isinstance(a, Exception):
            return "n/a", "sigrok failed on the clean copy: %s" % str(a)[-200:]
        if isinstance(b, Exception):
            return "crash", "%s: %s" % (stack, str(b)[-200:])
    for stack, a, b in pairs:
        new = [x for x in errors_in(b) if (x.pd, x.row, x.text) not in {(y.pd, y.row, y.text) for y in a}]
        if new:
            x = new[0]
            return "caught", "%s %s: %s" % (x.pd, x.row, x.text[:80])
    for stack, a, b in pairs:
        ta = [(x.pd, x.row, x.text) for x in a]
        tb = [(x.pd, x.row, x.text) for x in b]
        if ta != tb:
            diff = [y for y in tb if y not in ta][:2] or [y for y in ta if y not in tb][:2]
            return "silent", "decoded differently, no error annotation: %s" % (diff,)
    return "masked", "sigrok's annotations are the same on both copies"


def capture_check(rig, span):
    """The flip in tile 2's capture: the cycles at which the flipped and the
    clean copy differ, from the trigger, as (start, length) on the pads'
    time (CAP_LATENCY subtracted). Raises if they differ anywhere else or
    the capture missed the flip."""
    ent = rig.cap_entries = rig.capture()
    if not ent:
        raise AssertionError("empty capture")
    per = kh.expand_capture(ent, 0)
    diff = [i for i, p in enumerate(per) if any(((p >> FLIP[j]) ^ (p >> CLEAN[j])) & 1
                                               for j in range(len(rig.src)))]
    if not diff:
        raise AssertionError("the capture shows no flip (%d entries)" % len(ent))
    if diff != list(range(diff[0], diff[0] + len(diff))):
        raise AssertionError("the copies differ in more than one span: %r" % diff[:20])
    at = rig.trig + diff[0] - CAP_LATENCY
    if (at, len(diff)) != tuple(span):
        raise AssertionError("capture shows the flip at %d for %d cycles, tile 1 flipped at %d for %d"
                             % (at, len(diff), span[0], span[1]))
    return at, len(diff), len(ent)


SWEEP = 8


def sweep(pid, upto=SWEEP):
    """docs/faults.md rule 3b (added after the first results, section 7):
    for a row masked at the rule-3 bit, the flip moves to the next change of
    the line, then the next, up to `upto` places, until the outcome is not
    masked. Returns [(places later, Result)]."""
    out = []
    for k in range(1, upto + 1):
        r = run_one(pid, later=k)
        out.append((k, r))
        if r.outcome != "masked":
            break
    return out


def main(argv):
    rows = table()
    if argv and argv[0] == "--sweep":
        for pid in argv[1:]:
            for k, r in sweep(pid):
                print("%-20s +%d %-10s flip %s ui %s cap %s  %s" % (pid, k, r.outcome, r.flip, r.ui,
                                                                    r.capture, r.detail), flush=True)
        return
    ids = argv or sorted(rows)
    for pid in ids:
        row = rows.get(pid)
        if row is not None and not row.lines:
            print("%-20s n/a        %s" % (pid, row.note))
            continue
        r = run_one(pid)
        print("%-20s %-10s flip %s ui %s cap %s  %s" % (pid, r.outcome, r.flip, r.ui, r.capture, r.detail),
              flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
