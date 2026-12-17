"""Judge of protocol 28, `sda2506` (Siemens SDA 2506-5 serial EEPROM),
docs/FACTORY.md. The writer's sheet is TASK.md; the facts K28.n are in
facts.md.

Keyer is the control processor. It reprograms words (erase, then write)
and reads words of an SDA 2506-5 that the judge models in Python (128
bytes, open-drain data output). sigrok's `sda2506` decoder reads the
three lines: CLK (uo5, pin 21), CE# (uo6, pin 22), D (uio4, pin 4, open
drain with a pull-up).

The recording is written at 1 us resolution (1 MS/s, the bench analyser's
rate) because the decoder samples a read bit int(2.5e6 / samplerate)
samples after CLK falls: 2 us at 1 MS/s, but 0 samples (the stale bit) at
the 1 ns resolution a VCD of the golden model would otherwise get.
"""

import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sda2506.s"
CLK = 21                   # uo5: the shift clock (Phi)
CE = 22                    # uo6: CE#, high = control-word input, low = chip enable
D = 4                      # uio4: data, open drain, pull-up
PINS = {"clk": CLK, "d": D, "ce": CE}
STACK = ["sda2506:clk=clk:d=d:ce=ce"]
RES_NS = 1000              # 1 MS/s recording (see the module docstring)
RTL_CLK_HZ = 2_000_000     # nightly RTL run: wire timing stays real (F-005)

# Limits the judge enforces, in microseconds (TASK.md; datasheet K28.9).
T_HIGH = (5.0, 50.0)       # CLK high (datasheet 2.5 to 60)
T_LOW = 5.0                # CLK low, minimum (datasheet 5)
T_HD = 2.5                 # D edge to any CLK edge (datasheet tHD 2.5)
T_DT = 2.5                 # D edge to any CE# edge (datasheet delta-t 2.5)
T_CE = 5.0                 # CE# edge to CLK edge (datasheet tCE 5)
T_PROG = (10_000.0, 12_000.0)   # start pulse falling edge to CE# rising (datasheet 10 to 20 ms)
T_EE_DRIVE = 1.0           # the model EEPROM drives a read bit 1 us after CLK falls


# ---------------------------------------------------------------- messages

def memory(seed=2506):
    """The model EEPROM's contents before the run."""
    rng = random.Random(seed)
    return [rng.randrange(256) for _ in range(128)]


def messages():
    """Three messages of operations: ("S", addr, value) stores a byte
    (erase, then write), ("R", addr) reads one. Some reads read back a
    byte the message stored."""
    rng = random.Random(28)
    out = []
    for _ in range(3):
        ops, stored = [], []
        for _ in range(rng.randrange(1, 3)):
            a, v = rng.randrange(128), rng.randrange(256)
            ops.append(("S", a, v))
            stored.append(a)
        for _ in range(rng.randrange(1, 4)):
            a = rng.choice(stored) if rng.random() < 0.5 else rng.randrange(128)
            ops.append(("R", a))
        rng.shuffle(ops)
        out.append(ops)
    return out


def all_ops(msgs):
    return [op for m in msgs for op in m]


def inbox(ops):
    """The host bytes: 0x80|addr, value for a store; addr for a read."""
    out = []
    for op in ops:
        out += [0x80 | op[1], op[2]] if op[0] == "S" else [op[1]]
    return out


def expect(ops, mem):
    """(events the decoder must show, bytes the firmware must push)."""
    mem = list(mem)
    ev, outbox = [], []
    for op in ops:
        if op[0] == "S":
            ev += [("E", op[1]), ("W", op[1], op[2])]
            mem[op[1]] = op[2]
        else:
            ev += [("R", op[1]), ("D", mem[op[1]])]
            outbox.append(mem[op[1]])
    return ev, outbox


def op_us(op):
    """A generous length of one operation in microseconds."""
    return 2 * (T_PROG[1] + 200) + 600 if op[0] == "S" else 600


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(events, problems): what sigrok's sda2506 shows, in time order, as
    ("E", addr), ("W", addr, data), ("R", addr), ("D", byte); and any
    warning annotation or text it did not explain."""
    anns = pj.decode(vcd, STACK)
    ev, problems = [], []
    for a in anns:
        t = a.text
        if a.row.lower().startswith("warning"):
            problems.append(a)
        elif a.row.lower().startswith("command"):
            m = re.fullmatch(r"Write to ([0-9A-F]{2}): ([0-9A-F]{2})", t)
            if m:
                ev.append((a.start, ("W", int(m.group(1), 16), int(m.group(2), 16))))
                continue
            m = re.fullmatch(r"Erase: ([0-9A-F]{2})", t)
            if m:
                ev.append((a.start, ("E", int(m.group(1), 16))))
                continue
            if t != "read":
                problems.append(a)
        elif a.row.lower().startswith("data"):
            m = re.fullmatch(r"read: ([0-9A-F]{2})", t)
            if m:
                ev.append((a.start, ("R", int(m.group(1), 16))))
            elif re.fullmatch(r"[0-9A-F]{2}", t):
                ev.append((a.start, ("D", int(t, 16))))
    ev.sort(key=lambda x: x[0])
    return [e for _, e in ev], problems


# ---------------------------------------------------------------- the EEPROM

class Eeprom:
    """The SDA 2506-5 on the wire (K28.1 to K28.10), written against the
    Rig interface: it reads CLK, CE# and D with rig.level and pulls D low
    with rig.set_ext (open drain; 1 releases it to the pull-up).

    Control bits are taken on CLK rising edges while CE# is high and kept
    in a 16-bit shift register. On CE# falling: CB = 0 starts a read; CB = 1
    with D = 1 an erase, with D = 0 a write. A read loads the word on the
    first CLK pulse and puts D0, D1, ... on D 1 us after each CLK falling
    edge until CE# rises. Programming starts at the falling edge of the
    start pulse and ends when CE# rises; it takes effect only if it lasted
    at least 10 ms. `log` lists ("E", a), ("W", a, d), ("R", a, byte) as
    they complete; `errors` lists what the datasheet does not allow."""

    def __init__(self, mem):
        self.mem = list(mem)
        self.log, self.errors = [], []
        self.shift = []
        self.pclk = self.pce = 0
        self.seen_ce_high = False
        self.mode = None
        self.addr = self.data = 0
        self.pulses = 0
        self.prog_from = None
        self.drive_at = None
        self.drive_bit = 1

    def _bits(self, n0, n):
        """Bits shift[-n0 .. -n0+n) as a number, the first entered = LSB."""
        bits = self.shift[len(self.shift) - n0:len(self.shift) - n0 + n]
        return sum(b << i for i, b in enumerate(bits))

    def __call__(self, rig):
        c = rig.cycle
        clk, ce, d = rig.level(CLK), rig.level(CE), rig.level(D)
        if self.drive_at is not None and c >= self.drive_at:
            rig.set_ext(D, self.drive_bit)
            self.drive_at = None
        if ce != self.pce:
            if ce:
                self.seen_ce_high = True
                rig.set_ext(D, 1)
                self.drive_at = None
                if self.mode in ("E", "W"):
                    if self.prog_from is None:
                        self.errors.append("cycle %d: CE# rose with no start pulse" % c)
                    elif rig.ns(c - self.prog_from) < 10e6:
                        self.errors.append("cycle %d: programming lasted %.1f us, under 10 ms"
                                           % (c, rig.ns(c - self.prog_from) / 1e3))
                    elif self.mode == "E":
                        self.mem[self.addr] = 0xFF
                        self.log.append(("E", self.addr))
                    else:
                        self.mem[self.addr] &= self.data
                        self.log.append(("W", self.addr, self.data))
                elif self.mode == "R":
                    if self.pulses < 8:
                        self.errors.append("cycle %d: read ended after %d clock pulses" % (c, self.pulses))
                    self.log.append(("R", self.addr, self.byte))
                self.mode = None
            elif self.seen_ce_high:
                if len(self.shift) < 8:
                    self.errors.append("cycle %d: CE# fell after %d control bits" % (c, len(self.shift)))
                    self.mode = "?"
                else:
                    self.addr = self._bits(8, 7)
                    cb = self.shift[-1]
                    if cb == 0:
                        self.mode, self.pulses = "R", 0
                        self.byte = self.mem[self.addr]
                    else:
                        self.mode = "E" if d else "W"
                        self.data = self._bits(16, 8) if len(self.shift) >= 16 else 0xFF
                        self.prog_from = None
        if clk != self.pclk:
            if not self.seen_ce_high:
                self.errors.append("cycle %d: CLK moved before CE# was first raised" % c)
            elif ce and self.mode is None and clk:
                self.shift = (self.shift + [d])[-16:]
            elif not ce and self.mode == "R" and not clk:
                self.pulses += 1
                if self.pulses <= 8:
                    self.drive_bit = (self.byte >> (self.pulses - 1)) & 1
                else:
                    self.drive_bit = 1
                self.drive_at = c + rig.cycles(T_EE_DRIVE * 1e3)
            elif not ce and self.mode in ("E", "W") and not clk and self.prog_from is None:
                self.prog_from = c
        if self.mode == "R" and self.pulses and (rig.m.uio_oe >> D) & 1:
            if not self.errors or "drove D" not in self.errors[-1]:
                self.errors.append("cycle %d: Keyer drove D while the EEPROM was sending" % c)
        self.pclk, self.pce = clk, ce


# ---------------------------------------------------------------- timing

def timing_problems(e_clk, e_ce, e_d, clk_hz, t_end):
    """The rules of TASK.md on the edges, in cycles. Returns (problems,
    operations) where operations is the list of "S" and "R" found."""
    us = lambda c: c * 1e6 / clk_hz  # noqa: E731
    probs = []
    pulses = []                              # (rise, fall) of CLK
    rise = None
    for c, v in e_clk:
        if c == 0:
            continue
        if v:
            rise = c
        elif rise is not None:
            pulses.append((rise, c))
            rise = None
    if rise is not None:
        probs.append("CLK still high at the end")
    ce_edges = [(c, v) for c, v in e_ce if c > 0]
    if e_ce[0][1] != 0 or not ce_edges or ce_edges[0][1] != 1:
        return ["CE# was not raised after reset"], []
    first_rise = ce_edges[0][0]
    for r, f in pulses:
        if r < first_rise:
            probs.append("CLK pulse at %.1f us, before CE# was first raised" % us(r))
        if not T_HIGH[0] <= us(f - r) <= T_HIGH[1]:
            probs.append("CLK high %.2f us at %.1f us (allowed %g to %g)" % (us(f - r), us(r), T_HIGH[0], T_HIGH[1]))
    for (r0, f0), (r1, f1) in zip(pulses, pulses[1:]):
        if us(r1 - f0) < T_LOW:
            probs.append("CLK low %.2f us at %.1f us (at least %g)" % (us(r1 - f0), us(f0), T_LOW))
    # CE# intervals: low from each fall to the next rise.
    lows = []
    for (c0, v0), (c1, v1) in zip(ce_edges, ce_edges[1:]):
        if v0 == 0:
            lows.append((c0, c1))
    if ce_edges[-1][1] == 0:
        probs.append("CE# low at the end")
    lvl = lambda edges, c: [v for cc, v in edges if cc <= c][-1]  # noqa: E731
    ops, windows = [], []
    prev_rise = first_rise
    prev_kind = None
    for f, r in lows:
        hi = [p for p in pulses if prev_rise < p[0] < f]
        lo = [p for p in pulses if f < p[0] < r]
        at = "CE# low at %.1f us" % us(f)
        if hi and us(hi[0][0] - prev_rise) < T_CE:
            probs.append("%s: first CLK rise %.2f us after CE# rose (at least %g)" % (at, us(hi[0][0] - prev_rise), T_CE))
        last_fall = hi[-1][1] if hi else None
        if last_fall is not None and us(f - last_fall) < T_CE:
            probs.append("%s: %.2f us after the last CLK fall (at least %g)" % (at, us(f - last_fall), T_CE))
        if lo and us(lo[0][0] - f) < T_CE:
            probs.append("%s: start pulse %.2f us after CE# fell (at least %g)" % (at, us(lo[0][0] - f), T_CE))
        dlev = lvl(e_d, f)
        if len(hi) == 8:
            kind = "R"
            if len(lo) != 8:
                probs.append("%s: read with %d clock pulses (8)" % (at, len(lo)))
            elif us(r - lo[-1][1]) < T_CE:
                probs.append("%s: CE# rose %.2f us after the last CLK fall (at least %g)" % (at, us(r - lo[-1][1]), T_CE))
            windows.append((f, r + max(1, int(round(clk_hz * (T_EE_DRIVE + 0.5) / 1e6)))))
            ops.append("R")
        elif len(hi) == 16 and dlev == 1:
            kind = "E"
        elif not hi and dlev == 0 and prev_kind == "E":
            kind = "W"
            ops.append("S")
        else:
            probs.append("%s: %d control bits with D=%d (a read has 8; an erase 16 with D=1; "
                         "its write none with D=0)" % (at, len(hi), dlev))
            kind = "?"
        if kind in ("E", "W"):
            if len(lo) != 1:
                probs.append("%s: %d clock pulses while CE# low (one start pulse)" % (at, len(lo)))
            if lo:
                t = us(r - lo[0][1])
                if not T_PROG[0] <= t <= T_PROG[1]:
                    probs.append("%s: programming %.1f us (allowed %g to %g)" % (at, t, T_PROG[0], T_PROG[1]))
                for c, _ in e_d:
                    if f < c <= lo[0][1] + clk_hz * T_HD / 1e6:
                        probs.append("%s: D changed at %.1f us, before the start pulse's hold ended" % (at, us(c)))
        if prev_kind == "E" and kind != "W":
            probs.append("%s: the erase is not followed by its write" % at)
        prev_kind, prev_rise = kind, r
    if prev_kind == "E":
        probs.append("the last erase has no write")
    tail = [p for p in pulses if p[0] > prev_rise]
    if tail:
        probs.append("%d CLK pulses after the last operation" % len(tail))
    # Keyer's D edges (outside the EEPROM's read windows).
    ce_all = [c for c, _ in ce_edges]
    clk_all = [c for c, _ in e_clk if c > 0]
    for c, _ in e_d:
        if c == 0 or any(w0 <= c <= w1 for w0, w1 in windows):
            continue
        if lvl(e_clk, c) != 0:
            probs.append("D changed at %.1f us while CLK was high" % us(c))
        near = min([abs(c - x) for x in clk_all] or [10 ** 12])
        if us(near) < T_HD:
            probs.append("D changed at %.1f us, %.2f us from a CLK edge (at least %g)" % (us(c), us(near), T_HD))
        near = min(abs(c - x) for x in ce_all)
        if us(near) < T_DT:
            probs.append("D changed at %.1f us, %.2f us from a CE# edge (at least %g)" % (us(c), us(near), T_DT))
    return probs, ops


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(ops, mem, clk_hz, th=10.0, tl=10.0, tce=10.0, tprog=11000.0, t0=20.0):
    """The judge's waveform of a control processor and the EEPROM. By
    default on the 5 us grid TASK.md recommends: CLK high th, low tl, D
    changing in the middle of the low time, tce between CE# and CLK or D
    edges, tprog of programming. Returns ({name: edges}, t_end)."""
    ev = {"clk": [(0, 0)], "ce": [(0, 0)], "d": [(0, 1)]}
    mem = list(mem)
    cyc = lambda t: int(round(t * clk_hz / 1e6))  # noqa: E731

    def put(name, t, v):
        if ev[name][-1][1] != v:
            ev[name].append((cyc(t), v))

    put("ce", 1.0, 1)
    t = t0

    def bit(t, b):
        put("d", t, b)
        put("clk", t + tl / 2, 1)
        put("clk", t + tl / 2 + th, 0)
        return t + tl + th

    for op in ops:
        if op[0] == "S":
            a, v = op[1], op[2]
            for b in [(v >> i) & 1 for i in range(8)] + [(a >> i) & 1 for i in range(7)] + [1]:
                t = bit(t, b)
            t += tce - tl / 2
            for dl in (1, 0):
                put("d", t - tce / 2, dl)
                put("ce", t, 0)
                put("clk", t + tce, 1)
                put("clk", t + tce + th, 0)
                t += tce + th + tprog
                put("ce", t, 1)
                t += tce
            put("d", t - tce / 2, 1)
            t += tce
            mem[a] = v
        else:
            a = op[1]
            for b in [(a >> i) & 1 for i in range(7)] + [0]:
                t = bit(t, b)
            t += tce - tl / 2
            put("d", t - tce / 2, 1)
            put("ce", t, 0)
            t += tce
            for i in range(8):
                put("clk", t, 1)
                put("clk", t + th, 0)
                put("d", t + th + T_EE_DRIVE, (mem[a] >> i) & 1)
                t += th + tl
            t += tce - tl
            put("ce", t, 1)
            put("d", t + T_EE_DRIVE, 1)
            t += 2 * tce
    return ev, cyc(t + 100)


# ---------------------------------------------------------------- runs

_RUNS = {}


def fw():
    """The firmware's path; a clear failure while it does not exist."""
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (the writer's hand-in; KEYER_FW_DIR)" % path
    return path


def run_fw(clk_hz, ops, path=None, key=None):
    """Run the firmware with the model EEPROM until every operation is done
    (or the time they need has passed). Returns (rig, eeprom)."""
    if key is not None and key in _RUNS:
        return _RUNS[key]
    mem = memory()
    rig = pj.Rig(path or fw(), clk_hz)
    ee = rig.add(Eeprom(mem))
    rig.send(inbox(ops))
    n = sum(2 if op[0] == "S" else 1 for op in ops)
    limit = rig.cycles(1e3 * (sum(op_us(op) for op in ops) + 200)) + len(inbox(ops)) * pj.HOST_GAP
    rig.run(until=lambda r: len(ee.log) >= n, limit=limit)
    rig.run(cycles=rig.cycles(100e3))
    if key is not None:
        _RUNS[key] = (rig, ee)
    return rig, ee


def vcd_of(rig, path, edges=None):
    return rig.vcd(path, PINS, edges=edges, res_ns=RES_NS)


def check_events(got, problems, want):
    assert not problems, problems[:5]
    assert got == want, "sigrok read\n  %s\nsent\n  %s" % (got, want)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sda2506_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


def _clock_ops(clk_hz):
    """All three messages, at either clock."""
    return all_ops(messages())


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sda2506_decodes(clk_hz, tmp_path):
    ops = _clock_ops(clk_hz)
    rig, ee = run_fw(clk_hz, ops, key=clk_hz)
    want, outbox = expect(ops, memory())
    assert not ee.errors, ee.errors[:5]
    got, problems = decoded(vcd_of(rig, tmp_path / "fw.vcd"))
    check_events(got, problems, want)
    assert rig.out[0] == outbox, "outbox %s, the EEPROM sent %s" % (rig.out[0], outbox)


def test_sda2506_timing():
    """TASK.md's timing rules (K28.9), measured on the 60 MHz run."""
    clk = pj.CLOCKS[0]
    ops = _clock_ops(clk)
    rig, ee = run_fw(clk, ops, key=clk)
    probs, found = timing_problems(rig.edges(CLK), rig.edges(CE), rig.edges(D), clk, rig.cycle)
    assert not probs, probs[:8]
    assert found == [op[0] for op in ops], "operations on the wire %s, sent %s" % (found, [op[0] for op in ops])
    assert not ee.errors, ee.errors[:5]


@pj.need_sigrok()
def test_sda2506_broken(tmp_path):
    clk = pj.CLOCKS[0]
    ops = _clock_ops(clk)
    rig, _ = run_fw(clk, ops, key=clk)
    want, _ = expect(ops, memory())
    e_clk = [x for x in rig.edges(CLK) if x[0] > 0]
    r, f = e_clk[0][0], e_clk[1][0]                     # the first control bit
    pad = rig.cycles(1500)
    broken = pj.invert(rig.edges(D), r - pad, f + pad)
    got, _ = decoded(vcd_of(rig, tmp_path / "b.vcd", edges={"d": broken}))
    assert got != want


@pj.need_sigrok()
def test_sda2506_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    ops = all_ops(messages())
    mem = memory()
    want, _ = expect(ops, mem)
    edges, t_end = model_edges(ops, mem, clk)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end, RES_NS))
    check_events(got, problems, want)
    probs, found = timing_problems(edges["clk"], edges["ce"], edges["d"], clk, t_end)
    assert not probs, probs[:8]
    assert found == [op[0] for op in ops]
    # The limits TASK.md gives (off the 1 us grid too) and slow timing decode and pass.
    for kw in (dict(th=5.0, tl=5.0, tce=5.0, tprog=10000.0, t0=20.7),
               dict(th=50.0, tl=40.0, tce=20.0, tprog=12000.0)):
        e, t = model_edges(ops, mem, clk, **kw)
        got, problems = decoded(pj.write_vcd(tmp_path / "ml.vcd", clk, e, t, RES_NS))
        check_events(got, problems, want)
        probs, _ = timing_problems(e["clk"], e["ce"], e["d"], clk, t)
        assert not probs, (kw, probs[:8])
    # A broken copy: one control bit inverted (decode) and one short CLK pulse (timing).
    r, f = edges["clk"][1][0], edges["clk"][2][0]
    pad = clk * 1.5e-6
    bad = dict(edges, d=pj.invert(edges["d"], int(r - pad), int(f + pad)))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, bad, t_end, RES_NS))
    assert got != want
    short = dict(edges, clk=pj.invert(edges["clk"], int(r + clk * 3e-6), int(f)))
    probs, _ = timing_problems(short["clk"], short["ce"], short["d"], clk, t_end)
    assert probs


class _Replay:
    """A stand-in for the Rig that replays the judge's waveform to the
    EEPROM model, so the model is checked without firmware. D reads as the
    waveform's level AND the model's open-drain output."""

    def __init__(self, edges, clk_hz):
        self.clk_hz, self.cycle, self.ext = clk_hz, 0, 1
        self.e = {CLK: edges["clk"], CE: edges["ce"], D: edges["d"]}
        self.i = {p: 0 for p in self.e}
        self.m = type("M", (), {"uio_oe": 0})()

    def level(self, pin):
        e, i = self.e[pin], self.i[pin]
        while i + 1 < len(e) and e[i + 1][0] <= self.cycle:
            i += 1
        self.i[pin] = i
        return e[i][1] & (self.ext if pin == D else 1)

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


def test_sda2506_selfcheck_eeprom():
    """The EEPROM model, fed the judge's own waveform, sees every
    operation, ends with the memory the operations leave, and flags a
    programming time under 10 ms."""
    clk = RTL_CLK_HZ
    ops = all_ops(messages())
    mem = memory()
    edges, t_end = model_edges(ops, mem, clk)
    ee = Eeprom(mem)
    rig = _Replay(edges, clk)
    for c in range(t_end):
        rig.cycle = c
        ee(rig)
    want = []
    m = list(mem)
    for op in ops:
        if op[0] == "S":
            want += [("E", op[1]), ("W", op[1], op[2])]
            m[op[1]] = op[2]
        else:
            want.append(("R", op[1], m[op[1]]))
    assert not ee.errors, ee.errors[:5]
    assert ee.log == want
    assert ee.mem == m
    edges, t_end = model_edges(ops[:1], mem, clk, tprog=9000.0)
    ee = Eeprom(mem)
    rig = _Replay(edges, clk)
    for c in range(t_end):
        rig.cycle = c
        ee(rig)
    assert ee.errors and not ee.log


@pj.need_sigrok()
def test_sda2506_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    ops = messages()[0]
    want, outbox = expect(ops, memory())
    rig = pj.Rig(str(null), clk)
    rig.add(Eeprom(memory()))
    rig.send(inbox(ops))
    rig.run(cycles=20_000)
    t_end = rig.cycles(1e3 * sum(op_us(op) for op in ops))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS, res_ns=RES_NS, t_end=t_end))
    assert got != want
    assert rig.out[0] != outbox


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (the board's
    50 MHz): two stores, no reads, so no model of the EEPROM is needed (D
    only needs its pull-up). check() reads only rig.vcd, rig.ns, rig.cycles
    and rig.clk_hz."""
    clk = clk_hz
    ops = [("S", 0x4B, 0x65), ("S", 0x35, 0xB2)]
    want, _ = expect(ops, memory())

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS, res_ns=RES_NS))
        check_events(got, problems, want)

    cycles = int(clk * 1e-6 * (sum(2 * (T_PROG[1] + 100) + 400 for _ in ops) + 200))
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(ops), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_sda2506_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs
    it, at the RTL clock."""
    case = rtl_case(RTL_CLK_HZ)
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
