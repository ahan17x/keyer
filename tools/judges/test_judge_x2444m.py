"""Judge for catalogue protocol T2-18, `x2444m` (tier 2): the Xicor X2444
serial NOVRAM (16 x 16 bit static RAM overlaid with an EEPROM), decoded by
sigrok's `x2444m` stacked on `spi` at the pinned commit.

Keyer is the master: it takes X2444 instructions from the host and clocks
them into the chip (CE, SK, DI), and for a READ clocks the 16 data bits out
of the chip's DO and hands them to the host. The judge plays the chip with a
Python model of the X2444 (RAM, EEPROM, write enable latch, previous recall
latch) driving DO. Sources: facts.md (KT18.n); the sheet is TASK.md.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: sigrok's x2444m reads every instruction the host sent, with the
  addresses and data words, the READ words equal the chip's, the outbox
  carries them, and neither layer shows a warning;
- timing: what the decoder does not check (SK pulses per frame, SK phases,
  CE setup, hold and deselect, DI setup and hold, the store time);
- broken: a recording with one DI bit inverted does not decode the same;
- self-checks without firmware: the judge's own waveform passes, a broken
  copy and a firmware that only halts fail.
"""

import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "x2444m.s"
CE, SK, DI, DO = 21, 22, 23, 11         # uo5, uo6, uo7 out; ui3 in (bench set, F-007)
PINS = {"ce": CE, "sk": SK, "di": DI, "do": DO}
STACK = ["spi:clk=sk:mosi=di:miso=do:cs=ce:cs_polarity=active-high:cpol=0:cpha=0:"
         "bitorder=msb-first:wordsize=8", "x2444m"]

SK_HZ = 250_000           # SK rate of this sheet (KT18.9: at most 1 MHz, SK is static)
PHASE_NS = 2_000          # every SK high and low phase, CE setup, hold and low time
T_DS_NS = 400             # DI setup before an SK rise (KT18.10)
T_PD_NS = 375             # the chip's SK edge to DO valid, the worst case (KT18.11)
T_ST_NS = 5_000_000       # store time, the worst case (KT18.13)
DO_IDLE = 0               # DO when the chip does not drive it (high Z, KT18.6)

WRDS, STO, SLEEP, WRITE, WREN, RCL, READ = 0, 1, 2, 3, 4, 5, 6
NAMES = {0: "WRDS", 1: "STO", 2: "SLEEP", 3: "WRITE", 4: "WREN", 5: "RCL", 6: "READ", 7: "READ"}


def is_read(instr):
    return instr & 6 == 6


def is_write(instr):
    return instr & 7 == WRITE


def pulses_of(instr):
    """SK pulses in the frame of an instruction: 24 for READ and WRITE, 8 otherwise."""
    return 24 if is_read(instr) or is_write(instr) else 8


def phase(clk_hz):
    return clk_hz * PHASE_NS // 1_000_000_000


def ns_cycles(ns, clk_hz):
    """The smallest whole number of cycles that lasts at least ns."""
    return int(math.ceil(ns * clk_hz / 1e9 - 1e-9))


# ---------------------------------------------------------------- the chip

class NovRam:
    """The X2444's memory and latches (KT18.4 to KT18.8, KT18.12)."""

    def __init__(self, eeprom):
        self.ee = list(eeprom)
        self.ram = list(eeprom)        # power-up recall; the recall latch stays reset
        self.wel = False
        self.prl = False

    def execute(self, instr, word=0):
        """Carries out one instruction; returns the word a READ reads."""
        op, a = instr & 7, (instr >> 3) & 15
        if op == WRDS:
            self.wel = False
        elif op == WREN:
            self.wel = True
        elif op == RCL:
            self.ram = list(self.ee)
            self.prl = True
        elif op == STO:
            if self.wel and self.prl:
                self.ee = list(self.ram)
                self.wel = False
        elif op == WRITE:
            if self.wel and self.prl:
                self.ram[a] = word & 0xFFFF
        elif is_read(instr):
            return self.ram[a]
        return None                    # SLEEP: no effect on the data (KT18.14)


def host_bytes(msgs):
    out = []
    for instr, word in msgs:
        out.append(instr)
        if is_write(instr):
            out += [word >> 8, word & 0xFF]
    return out


def expected(msgs, eeprom):
    """(annotation texts of sigrok's x2444m, outbox bytes)."""
    nv = NovRam(eeprom)
    anns, out = [], []
    for instr, word in msgs:
        v = nv.execute(instr, word or 0)
        a = (instr >> 3) & 15
        if is_write(instr):
            anns.append("WRITE: 0x%x => 0x%4.4x" % (a, word))
        elif is_read(instr):
            anns.append("READ: 0x%x => 0x%4.4x" % (a, v))
            out += [v >> 8, v & 0xFF]
        else:
            anns.append(NAMES[instr & 7])
    return anns, out


class Chip:
    """The judge's X2444 on the pins, a Rig model: samples DI on SK rises
    while CE is high (after the start bit, KT18.3), drives DO for a READ
    T_PD_NS after the 8th SK fall and after each later SK rise (KT18.11),
    carries out the instruction when CE falls, and ignores frames during a
    store (KT18.13)."""

    def __init__(self, eeprom):
        self.nv = NovRam(eeprom)
        self.ce = self.sk = 0
        self.q = []                    # [(cycle, DO level)]
        self.busy_until = -1
        self.frames = []               # (instr, word, SK pulses) as the chip saw them
        self.reads = []

    def __call__(self, rig):
        c = rig.cycle
        while self.q and self.q[0][0] <= c:
            rig.set_ext(DO, self.q.pop(0)[1])
        # A level set now is on the pad from the next cycle of the
        # recording: the DO edge lands T_PD_NS (rounded up) after the SK edge.
        tpd = ns_cycles(T_PD_NS, rig.clk_hz) - 1
        ce, sk, di = rig.level(CE), rig.level(SK), rig.level(DI)
        if ce != self.ce:
            self.ce = ce
            if ce:
                self.n, self.started, self.instr, self.word, self.pulses = 0, False, 0, 0, 0
                self.ignore = c < self.busy_until
            else:
                self.end(c, tpd)
        if sk != self.sk:
            self.sk = sk
            if ce and not self.ignore:
                self.edge(sk, di, c, tpd)

    def edge(self, rise, di, c, tpd):
        if rise:
            self.pulses += 1
            if not self.started and di == 0:
                return                 # the chip waits for the start bit
            self.started = True
            self.n += 1
            if self.n <= 8:
                self.instr = (self.instr << 1) | di
            elif is_write(self.instr) and self.n <= 24:
                self.word = (self.word << 1) | di
            if self.n > 8 and is_read(self.instr):
                k = (self.n - 8) % 16
                self.q.append((c + tpd, (self.data >> (15 - k)) & 1))
        elif self.n == 8 and is_read(self.instr):
            self.data = self.nv.execute(self.instr)
            self.reads.append(self.data)
            self.q.append((c + tpd, (self.data >> 15) & 1))

    def end(self, c, tpd):
        self.q.append((c + tpd, DO_IDLE))
        if self.ignore or self.n < 8:
            return
        self.frames.append((self.instr, self.word, self.pulses))
        if not is_read(self.instr):
            self.nv.execute(self.instr, self.word)
        if self.instr & 7 == STO:
            self.busy_until = c + ns_cycles(T_ST_NS, self.clk_hz)

    def bind(self, clk_hz):
        self.clk_hz = clk_hz
        return self


# ---------------------------------------------------------------- messages

def messages(seed=18):
    """(messages, eeprom): a session that sets the recall and write enable
    latches, writes, reads back, stores, overwrites, recalls the stored
    words, and checks that WRDS blocks a write. Don't-care bits are random."""
    rng = random.Random(seed)
    ee = [rng.randrange(1 << 16) for _ in range(16)]

    def x(op):                         # 1XXXXIII
        return 0x80 | (rng.randrange(16) << 3) | op

    def ad(op, a):                     # 1AAAAIII (READ: 1AAAA11X)
        return 0x80 | (a << 3) | op | (rng.randrange(2) if op == READ else 0)

    a1, a2, a3, a4 = rng.sample(range(16), 4)
    w = [rng.randrange(1 << 16) for _ in range(5)]
    msgs = [(x(RCL), None), (ad(READ, a4), None), (x(WREN), None),
            (ad(WRITE, a1), w[0]), (ad(WRITE, a2), w[1]), (ad(WRITE, a3), w[2]),
            (ad(READ, a1), None), (ad(READ, a2), None), (ad(READ, a3), None),
            (x(STO), None), (x(WREN), None), (ad(WRITE, a1), w[3]), (ad(READ, a1), None),
            (x(RCL), None), (ad(READ, a1), None), (x(WRDS), None),
            (ad(WRITE, a2), w[4]), (ad(READ, a2), None), (x(SLEEP), None)]
    return msgs, ee


def run_ns(msgs):
    """How long a run lasts (TASK.md): 1.25 x (4 us a frame, 4 us an SK
    pulse, 5 ms after a STO that has a frame after it) + 200 us."""
    t = 0
    for i, (instr, _) in enumerate(msgs):
        t += 2 * PHASE_NS * (1 + pulses_of(instr))
        if instr & 7 == STO and i + 1 < len(msgs):
            t += T_ST_NS
    return 1.25 * t + 200_000


def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (the firmware is the writer's hand-in)" % path
    return path


def run_fw(clk_hz, path=None, msgs=None, eeprom=None):
    if msgs is None:
        msgs, eeprom = messages()
    rig = pj.Rig(path or fw(), clk_hz)
    rig.set_ext(DO, DO_IDLE)
    chip = rig.add(Chip(eeprom).bind(clk_hz))
    rig.send(host_bytes(msgs))
    rig.run(cycles=rig.cycles(run_ns(msgs)) + 16 * pj.HOST_GAP)
    return rig, chip, msgs, eeprom


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(x2444m texts, problems): the stacked decoder's annotations, and any
    warning of either layer."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row in ("Other", "other") or "arning" in a.row
                or "arning" in a.text or "deasserted" in a.text or "rror" in a.text]
    got = [a.text for a in anns if a.pd.startswith("x2444m")]
    return got, problems


def show(got, want):
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            return "first difference at instruction %d: sent %r, sigrok read %r" % (i, w, g)
    return "sent %d instructions, sigrok read %d: %r" % (len(want), len(got), got[len(want):][:3] or want[len(got):][:3])


# ---------------------------------------------------------------- timing

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def frames(edges):
    """[(CE rise, CE fall), ...] from the CE edge list (a frame still open at
    the end is left out)."""
    ce = [e for e in edges["ce"] if e[0] > 0 or e[1] == 1]
    out, rise = [], None
    for c, v in ce:
        if v == 1:
            rise = c
        elif rise is not None:
            out.append((rise, c))
            rise = None
    return out


def timing_problems(edges, clk_hz, msgs):
    """The rules of TASK.md the decoder does not check, on edge lists
    {"ce", "sk", "di": [(cycle, level)]}. Returns a list of texts."""
    p = phase(clk_hz)
    tds = ns_cycles(T_DS_NS, clk_hz)
    tst = ns_cycles(T_ST_NS, clk_hz)
    bad = []
    fr = frames(edges)
    if edges["ce"][0][1] or edges["sk"][0][1]:
        bad.append("CE or SK not low at reset")
    if len(fr) != len(msgs):
        bad.append("%d CE frames for %d instructions" % (len(fr), len(msgs)))
    sk = [e for e in edges["sk"][1:]]
    rises = [c for c, v in sk if v == 1]
    # SK only moves while CE is high, and is low at every CE edge
    for c, v in sk:
        if level_at(edges["ce"], c) != 1:
            bad.append("SK edge at cycle %d while CE is low" % c)
    for c, v in edges["ce"][1:]:
        if level_at(edges["sk"], c) != 0:
            bad.append("CE edge at cycle %d while SK is high" % c)
    # SK phases inside a frame
    for (c0, v0), (c1, _) in zip(sk, sk[1:]):
        if c1 - c0 < p and any(r <= c0 and c1 <= f for r, f in fr):
            bad.append("SK %s phase of %d cycles at cycle %d (at least %d)" % ("high" if v0 else "low", c1 - c0, c0, p))
    prev_fall = None
    for i, (r, f) in enumerate(fr):
        ps = [(c, v) for c, v in sk if r <= c <= f]
        n = sum(1 for c, v in ps if v == 1)
        if i < len(msgs) and n != pulses_of(msgs[i][0]):
            bad.append("frame %d (%s): %d SK pulses, want %d" % (i, NAMES[msgs[i][0] & 7], n, pulses_of(msgs[i][0])))
        if ps:
            if ps[0][0] - r < p:
                bad.append("frame %d: first SK rise %d cycles after CE rise (at least %d)" % (i, ps[0][0] - r, p))
            if f - ps[-1][0] < p:
                bad.append("frame %d: CE falls %d cycles after the last SK fall (at least %d)" % (i, f - ps[-1][0], p))
        if prev_fall is not None:
            gap = r - prev_fall
            need = tst if i > 0 and i - 1 < len(msgs) and msgs[i - 1][0] & 7 == STO else p
            if gap < need:
                bad.append("frame %d starts %d cycles after CE fell (at least %d)" % (i, gap, need))
        prev_fall = f
    # DI changes only while SK is low, at least t_DS before the next SK rise
    for c, v in edges["di"][1:]:
        if level_at(edges["sk"], c) != 0:
            bad.append("DI changes at cycle %d while SK is high" % c)
        nxt = next((x for x in rises if x >= c), None)
        if nxt is not None and nxt - c < tds:
            bad.append("DI changes %d cycles before an SK rise at cycle %d (at least %d)" % (nxt - c, nxt, tds))
    return bad


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, eeprom, clk_hz):
    """The judge's own recording of a master that keeps every rule at its
    minimum, with the chip's DO: ({name: edges}, t_end)."""
    p = phase(clk_hz)
    tpd = ns_cycles(T_PD_NS, clk_hz)
    tst = ns_cycles(T_ST_NS, clk_hz)
    ev = {n: [(0, 0)] for n in ("ce", "sk", "di")}
    ev["do"] = [(0, DO_IDLE)]
    nv = NovRam(eeprom)

    def put(name, c, v):
        if ev[name][-1][1] != v:
            ev[name].append((c, v))

    t = p
    for instr, word in msgs:
        bits = [(instr >> (7 - i)) & 1 for i in range(8)]
        if is_write(instr):
            bits += [(word >> (15 - i)) & 1 for i in range(16)]
        elif is_read(instr):
            bits += [0] * 16
        put("ce", t, 1)
        data = None
        for i, b in enumerate(bits):
            put("di", t + p // 2, b)
            rise = t + p
            put("sk", rise, 1)
            put("sk", rise + p, 0)
            if is_read(instr):
                if i == 7:
                    data = nv.execute(instr)
                    put("do", rise + p + tpd, (data >> 15) & 1)
                elif i >= 8:
                    put("do", rise + tpd, (data >> (15 - (i - 7) % 16)) & 1)
            t = rise + p
        put("ce", t + p, 0)
        put("do", t + p + tpd, DO_IDLE)
        if not is_read(instr):
            nv.execute(instr, word or 0)
        t += 2 * p + (tst if instr & 7 == STO else 0)
    return ev, t + p


def rig_edges(rig):
    return {n: rig.edges(pin) for n, pin in PINS.items()}


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x2444m_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    for bad in ("LATE", "UNBOUNDED", "LIMIT"):
        assert bad not in report, report


def test_x2444m_fits_nodef():
    """--check-timing with no -D (the file's own CLK_HZ) is clean too."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), fw(),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    for bad in ("LATE", "UNBOUNDED", "LIMIT"):
        assert bad not in out, out


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x2444m_decodes(clk_hz, tmp_path):
    rig, chip, msgs, ee = run_fw(clk_hz)
    want, out = expected(msgs, ee)
    got, problems = decoded(rig.vcd(tmp_path / "x.vcd", PINS))
    assert not problems, problems[:5]
    assert got == want, show(got, want)
    assert rig.out[0] == out, "outbox %s, the chip's READ words %s" % (bytes(rig.out[0]).hex(), bytes(out).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x2444m_timing(clk_hz):
    rig, chip, msgs, ee = run_fw(clk_hz)
    bad = timing_problems(rig_edges(rig), rig.clk_hz, msgs)
    assert not bad, bad[:8]


@pj.need_sigrok()
def test_x2444m_broken(tmp_path):
    rig, chip, msgs, ee = run_fw(pj.CLOCKS[0])
    want, _ = expected(msgs, ee)
    e = rig_edges(rig)
    i = next(k for k, (instr, _) in enumerate(msgs) if is_write(instr))
    r, f = frames(e)[i]
    rises = [c for c, v in e["sk"] if v == 1 and r <= c <= f]
    falls = [c for c, v in e["sk"] if v == 0 and r <= c <= f]
    k = 12                                            # the 5th data bit (word bit 11) of the first WRITE
    broken = pj.invert(e["di"], falls[k - 1], falls[k])
    assert falls[k - 1] < rises[k] < falls[k]
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"di": broken}))
    assert got != want


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x2444m_selfcheck_model(clk_hz, tmp_path):
    msgs, ee = messages()
    want, _ = expected(msgs, ee)
    ev, t_end = model_edges(msgs, ee, clk_hz)
    assert not timing_problems(ev, clk_hz, msgs), timing_problems(ev, clk_hz, msgs)[:5]
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, ev, t_end))
    assert not problems, problems[:5]
    assert got == want, show(got, want)
    assert len(set(want)) > 12 and any(t.startswith("READ") for t in want)
    # a broken copy: one DI bit of the first WRITE inverted
    p = phase(clk_hz)
    i = next(k for k, (instr, _) in enumerate(msgs) if is_write(instr))
    r, f = frames(ev)[i]
    broken = pj.invert(ev["di"], r + p + 2 * p * 11 + p, r + p + 2 * p * 12 + p)
    bev = dict(ev, di=broken)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, bev, t_end))
    assert got != want
    # the timing check sees a short SK phase, a DI change while SK is high,
    # a missing pulse, and a frame too soon after a STO
    p2 = list(ev["sk"])
    j = next(k for k, (c, v) in enumerate(p2) if v == 1 and c > r)
    p2[j] = (p2[j][0] + p // 2, 1)
    assert timing_problems(dict(ev, sk=p2), clk_hz, msgs)
    rise = p2[j + 2][0]
    assert timing_problems(dict(ev, di=pj.invert(ev["di"], rise + 1, f + 1)), clk_hz, msgs)
    assert timing_problems(dict(ev, sk=ev["sk"][:-2]), clk_hz, msgs)
    s = next(k for k, (instr, _) in enumerate(msgs) if instr & 7 == STO)
    fr = frames(ev)
    shift = fr[s + 1][0] - fr[s][1] - 2 * p
    early = {n: [(c - shift if c >= fr[s + 1][0] else c, v) for c, v in ev[n]] for n in ev}
    assert any("after CE fell" in b for b in timing_problems(early, clk_hz, msgs))


def test_x2444m_selfcheck_chip():
    """The line model (Chip) on the judge's own waveform answers as the
    waveform's DO does, without firmware: it reads the same words."""
    msgs, ee = messages()
    clk = pj.CLOCKS[0]
    ev, t_end = model_edges(msgs, ee, clk)

    class Fake:
        """The Rig's view, one call a cycle; a level set by the model is
        recorded from the next cycle, as Rig.step records it."""
        clk_hz = clk
        cycle = 0
        lv = {CE: 0, SK: 0, DI: 0}
        do = [(0, DO_IDLE)]

        def level(self, pin):
            return self.lv[pin]

        def set_ext(self, pin, v):
            self.do.append((self.cycle + 1, v))

    fake = Fake()
    chip = Chip(ee).bind(clk)
    changes = sorted((c, pin, v) for n, pin in (("ce", CE), ("sk", SK), ("di", DI)) for c, v in ev[n])
    k = 0
    for c in range(t_end):
        while k < len(changes) and changes[k][0] <= c:
            fake.lv[changes[k][1]] = changes[k][2]
            k += 1
        fake.cycle = c
        chip(fake)
    _, out = expected(msgs, ee)
    words = [(out[i] << 8) | out[i + 1] for i in range(0, len(out), 2)]
    assert chip.reads == words
    assert [f[0] for f in chip.frames] == [m[0] for m in msgs]
    lv = []
    for c, v in fake.do:
        if not lv or lv[-1][1] != v:
            lv.append((c, v))
    assert lv == ev["do"], (lv[:6], ev["do"][:6])


@pj.need_sigrok()
def test_x2444m_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, chip, msgs, ee = run_fw(pj.CLOCKS[0], str(null))
    want, out = expected(msgs, ee)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != want
    assert rig.out[0] != out


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): RCL, WREN, WRITE
    0xc0de to address 9, STO. No READ, so no model of the chip's DO is
    needed and the bench can run it; DO stays at its idle level."""
    clk = clk_hz
    msgs = [(0x80 | (5 << 3) | RCL, None), (0x80 | (14 << 3) | WREN, None),
            (0x80 | (9 << 3) | WRITE, 0xC0DE), (0x80 | (8 << 3) | STO, None)]
    want, _ = expected(msgs, [0] * 16)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, show(got, want)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(msgs), models=[],
                cycles=int(math.ceil(run_ns(msgs) * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_x2444m_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
