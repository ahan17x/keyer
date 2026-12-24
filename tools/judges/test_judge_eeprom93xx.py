"""Judge for catalogue protocol T2-58, eeprom93xx (docs/FACTORY.md, F-001):
Keyer as a 93C66-type Microwire EEPROM in x16 organisation (8 address
bits, 16-bit words), answering READ instructions from a master that this
judge models on the pins. The task sheet is TASK.md (the writer's copy);
the facts KT58.n are in facts.md.

Pins (the bench set, F-007): CS = ui3 (11), SK = ui4 (12), SI = ui5 (13),
driven by the judge's master; SO = uio4 (4), Keyer's data out, released
(the pull-up reads 1) except from the dummy zero of a READ to CS falling.

The emulated memory's content is the host's stream: every word the master
clocks out is the next two bytes of thread 0's inbox, high byte first,
whatever the address; a word the master does not clock out stays for the
next READ. Thread 0's outbox gets the address of each READ.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, --check-timing with no LATE,
  UNBOUNDED or LIMIT line (waived or not), with -D at both clocks and with
  no -D;
- decodes: sigrok's microwire + eeprom93xx at the pinned commit read every
  READ's address and words as sent, with no warning annotation; the outbox
  holds the addresses;
- timing (what the decoder does not check): SO changes only within TPD
  after an SK rise, the dummy zero, SO released before the dummy zero and
  within TCZ after CS falls, SO driven (push-pull) while it carries data;
- broken: one inverted SO bit decodes to something else;
- self-checks: the judge's own waveform passes and a broken copy fails; a
  firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "eeprom93xx.s"
CS, SK, SI, SO = 11, 12, 13, 4           # ui3, ui4, ui5, uio4
PINS = {"cs": CS, "sk": SK, "si": SI, "so": SO}
ADDR_BITS = 8                            # KT58.2: x16 organisation, A7..A0
WORD_BITS = 16
STACK = ["microwire:cs=cs:sk=sk:si=si:so=so",
         "eeprom93xx:addresssize=%d:wordsize=%d:format=hex" % (ADDR_BITS, WORD_BITS)]

TPD_NS = 250             # KT58.8: SK rise to data out valid, max (2.5 V <= VCC < 4.5 V)
TCZ_NS = 200             # KT58.9: CS low to data out high-Z, max (1.8 V <= VCC < 4.5 V)
FIRST_NS = 50_000        # the first CS rise, after thread 0 starts
CSS_NS = 500             # CS rise to the first SK rise (KT58.10: at least 100 ns)
CSH_NS = 500             # last SK fall to CS fall
TAIL_NS = 50_000         # the run goes on this long after the last CS fall
HALF_NS = 500            # 1 MHz SK (KT58.7: up to 2 MHz)


# ---------------------------------------------------------------- the master

def plan(seed=58, n=8):
    """The READs of a decode run: [(address, [words], [(high_ns, low_ns)]
    per bit, gap_ns before CS rises)]. The first four at exactly 1 MHz, the
    rest with SK high and low times drawn from 500 ns to 2 us."""
    rng = random.Random(seed)
    reads = []
    for i in range(n):
        addr = rng.randrange(256)
        if i == 0:
            addr |= 1                    # A0 = 1: the dummy zero is an edge
        words = [rng.randrange(65536) for _ in range(rng.randrange(1, 5))]
        nbits = 1 + 2 + ADDR_BITS + WORD_BITS * len(words)
        if i < 4:
            clocks = [(HALF_NS, HALF_NS)] * nbits
        else:
            clocks = [(rng.randrange(500, 2001), rng.randrange(500, 2001)) for _ in range(nbits)]
        gap = rng.randrange(1000, 10_001)          # CS low before this READ
        reads.append((addr, words, clocks, gap))
    return reads


def stream(reads):
    """The inbox bytes: every word read, in order, high byte first."""
    out = []
    for _, words, _, _ in reads:
        for w in words:
            out += [w >> 8, w & 0xFF]
    return bytes(out)


def expected(reads):
    return [(a, list(w)) for a, w, _, _ in reads]


def timeline(reads, so_delay_ns=None, tail_ns=TAIL_NS):
    """{name: [(t_ns, level)]} of CS, SK and SI as the master drives them
    (and of SO as an ideal device answers, so_delay_ns after each SK rise
    or CS fall, when so_delay_ns is given), and the end of the run in ns."""
    ev = {"cs": [(0, 0)], "sk": [(0, 0)], "si": [(0, 0)]}
    so = [(0, 1)]
    t = FIRST_NS
    for k, (addr, words, clocks, gap) in enumerate(reads):
        if k:
            t += gap
        si_bits = [1, 1, 0] + [(addr >> (ADDR_BITS - 1 - i)) & 1 for i in range(ADDR_BITS)]
        si_bits += [0] * (WORD_BITS * len(words))
        so_bits = [0] + [(w >> (WORD_BITS - 1 - i)) & 1 for w in words for i in range(WORD_BITS)]
        ev["cs"].append((t, 1))
        ev["si"].append((t, si_bits[0]))
        t += CSS_NS
        for i, (hi, lo) in enumerate(clocks):
            ev["sk"].append((t, 1))
            if i >= 2 + ADDR_BITS:               # A0 (the dummy zero), then the data
                so.append((t + (so_delay_ns or 0), so_bits[i - 2 - ADDR_BITS]))
            t += hi
            ev["sk"].append((t, 0))
            ev["si"].append((t, si_bits[i + 1] if i + 1 < len(si_bits) else 0))
            t += lo if i + 1 < len(clocks) else CSH_NS
        ev["cs"].append((t, 0))
        so.append((t + (so_delay_ns or 0), 1))
    if so_delay_ns is not None:
        ev["so"] = so
    return ev, t + tail_ns


def to_edges(points, clk_hz):
    """[(t_ns, level)] -> an edge list [(cycle, level)] without repeats."""
    out = []
    for t, v in points:
        c = int(round(t * clk_hz / 1e9))
        if out and out[-1][0] == c:
            out[-1] = (c, v)
        elif not out or out[-1][1] != v:
            out.append((c, v))
    dedup = []
    for c, v in out:
        if not dedup or dedup[-1][1] != v:
            dedup.append((c, v))
    return dedup


class Master:
    """The judge's Microwire master as a Rig model: drives CS, SK and SI from
    the timeline, in cycles of the rig's clock (rig.cycles), from the first
    cycle the firmware runs (rig.cycle)."""

    def __init__(self, reads, tail_ns=TAIL_NS):
        self.ev, self.end_ns = timeline(reads, tail_ns=tail_ns)
        self.q = None

    def __call__(self, rig):
        if self.q is None:
            q = []
            for name in ("cs", "sk", "si"):
                q += [(rig.cycles(t), PINS[name], v) for t, v in self.ev[name]]
            self.q = sorted(q, key=lambda e: e[0])
            self.i = 0
        while self.i < len(self.q) and self.q[self.i][0] <= rig.cycle:
            _, pin, v = self.q[self.i]
            rig.set_ext(pin, v)
            self.i += 1


class DriveLog:
    """A Rig model that records whether SO is driven (uio_oe), as
    [(cycle, driven)] on change: the golden model only."""

    def __init__(self):
        self.log = []

    def __call__(self, rig):
        d = rig.driven(SO)
        if not self.log or self.log[-1][1] != d:
            self.log.append((rig.cycle, d))


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """([(address, [words])] of every READ sigrok's eeprom93xx shows, other
    instructions as (name, ...), and the warning annotations of both
    layers)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text
                or "ot enough" in a.text or "should be" in a.text or "not high" in a.text]
    reads = []
    for a in anns:
        if not a.pd.startswith("eeprom93xx") or "arning" in a.row:
            continue
        if a.text in ("Read word", "READ"):
            reads.append([None, []])
        elif a.text in ("Write word", "Erase word", "Write enable", "Write disable",
                        "Erase all memory", "Write all memory"):
            reads.append([a.text, []])
        elif a.text.startswith("Address: ") and reads:
            reads[-1][0] = int(a.text.split()[-1], 16) if reads[-1][0] is None else reads[-1][0]
        elif a.text.startswith("Data: ") and reads:
            reads[-1][1].append(int(a.text.split()[-1], 16))
    return [(r[0], r[1]) for r in reads], problems


def diff(want, got):
    for i, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return "READ %d: sent address 0x%02x words %s, sigrok read %s" % (
                i, w[0], [hex(x) for x in w[1]],
                (g[0] if isinstance(g[0], str) else hex(g[0]) if g[0] is not None else None,
                 [hex(x) for x in g[1]]))
    return "%d READs sent, sigrok read %d" % (len(want), len(got))


# ---------------------------------------------------------------- timing

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def windows(cs_edges):
    """[(rise, fall)] of CS high."""
    out, r = [], None
    for c, v in cs_edges:
        if v and r is None:
            r = c
        elif not v and r is not None:
            out.append((r, c))
            r = None
    return out


def timing_problems(sig, clk_hz, drive=None):
    """What the decoder does not check, on edge lists {name: [(cycle, level)]}
    in cycles of clk_hz. `drive` ([(cycle, driven)] of SO, from the golden
    model) adds the push-pull and release rules. Returns a list of
    messages, empty when all hold."""
    tpd = int(TPD_NS * clk_hz / 1e9)
    tcz = int(TCZ_NS * clk_hz / 1e9)
    so = sig["so"]
    sk_r = [c for c, v in sig["sk"][1:] if v]
    bad = []
    spans = []               # (from, to): where SO may change
    reads = []               # (A0's SK rise, CS fall)
    if so[0][1] != 1:
        bad.append("SO reads 0 at reset; it is released (the pull-up reads 1) until a READ's dummy zero")
    for n, (r, f) in enumerate(windows(sig["cs"])):
        rises = [c for c in sk_r if r < c < f]
        if len(rises) < 1 + 2 + ADDR_BITS + 1:
            bad.append("READ %d: %d SK rises while CS was high" % (n, len(rises)))
            continue
        a0 = rises[2 + ADDR_BITS]
        reads.append((a0, f))
        spans += [(k, k + tpd) for k in rises[2 + ADDR_BITS:]]
        spans.append((f, f + tcz))
        if level_at(so, a0 + tpd) != 0:
            bad.append("READ %d: SO is not the dummy zero %d cycles (TPD) after A0's SK rise at %d"
                       % (n, tpd, a0))
        if level_at(so, f + tcz) != 1:
            bad.append("READ %d: SO is not released (1) %d cycles (TCZ) after CS falls at %d"
                       % (n, tcz, f))
    for c, v in so[1:]:
        if not any(a <= c <= b for a, b in spans):
            bad.append("SO changes to %d at cycle %d: outside TPD (%d cycles) after an SK rise "
                       "from A0 on, and outside TCZ (%d cycles) after CS falls" % (v, c, tpd, tcz))
    if drive is not None:
        for i, (c, d) in enumerate(drive):
            if not d:
                continue
            e = drive[i + 1][0] if i + 1 < len(drive) else None
            if not any(a0 <= c and e is not None and e <= f + tcz + 1 for a0, f in reads):
                bad.append("SO driven from cycle %d to %s: outside every READ's span from A0's "
                           "SK rise to TCZ (%d cycles) after CS falls" % (c, e, tcz))
        for n, (a0, f) in enumerate(reads):
            if not level_at(drive, a0 + tpd) or any(a0 + tpd < c < f and not d for c, d in drive):
                bad.append("READ %d: SO is not driven (push-pull, both levels) all the way from "
                           "TPD after A0's SK rise to CS falling" % n)
    return bad


# ---------------------------------------------------------------- firmware runs

def need_fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware for eeprom93xx is not written yet" % p)
    return p


def run_fw(clk_hz, reads=None, path=None, drive=False):
    reads = reads or plan()
    rig = pj.Rig(need_fw(path), clk_hz)
    rig.send(stream(reads))
    m = rig.add(Master(reads))
    log = rig.add(DriveLog()) if drive else None
    rig.run(cycles=rig.cycles(m.end_ns))
    return rig, reads, log


def recording(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _fits(clk_hz=None):
    """None when the firmware fits at clk_hz (None: no -D, the file's own
    CLK_HZ), else the reason."""
    path = need_fw()
    if clk_hz is not None:
        try:
            _, _, words = pj.assemble(path, clk_hz)
        except ValueError as e:
            return str(e)
        if words > 256:
            return "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    else:
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                            path, "--check-timing"], capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    if not ok:
        return report
    if _FAULT.search(report):
        return "LATE, UNBOUNDED or LIMIT in --check-timing (waived or not):\n" + report
    return None


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_eeprom93xx_fits(clk_hz):
    why = _fits(clk_hz)
    assert why is None, why


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_eeprom93xx_decodes(clk_hz, tmp_path):
    rig, reads, _ = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "e.vcd", PINS))
    assert not problems, problems[:5]
    assert got == expected(reads), diff(expected(reads), got)
    want = [a for a, _, _, _ in reads]
    assert rig.out[0] == want, "outbox %s, the READ addresses were %s" % (
        [hex(x) for x in rig.out[0]], [hex(x) for x in want])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_eeprom93xx_timing(clk_hz):
    rig, reads, log = run_fw(clk_hz, drive=True)
    bad = timing_problems(recording(rig), clk_hz, log.log)
    assert not bad, "\n".join(bad[:8])


@pj.need_sigrok()
def test_eeprom93xx_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, reads, _ = run_fw(clk)
    sig = recording(rig)
    r, f = windows(sig["cs"])[0]
    rises = [c for c, v in sig["sk"] if v and r < c < f]
    k = 2 + ADDR_BITS + 1 + 3                       # D12 of the first word
    broken = pj.invert(sig["so"], rises[k], rises[k + 1])
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"so": broken}))
    assert got != expected(reads)


@pj.need_sigrok()
def test_eeprom93xx_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS:
        reads = plan()
        ev, end = timeline(reads, so_delay_ns=150)
        sig = {n: to_edges(p, clk) for n, p in ev.items()}
        t_end = int(round(end * clk / 1e9))
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end))
        assert not problems, problems[:5]
        assert got == expected(reads), diff(expected(reads), got)
        drive = []
        for r, f in windows(sig["cs"]):
            rises = [c for c, v in sig["sk"] if v and r < c < f]
            drive += [(rises[2 + ADDR_BITS] + 3, True), (f + 3, False)]
        assert not timing_problems(sig, clk, [(0, False)] + drive)
        # broken copies: one data bit inverted; SO late by TPD + 2 cycles; no dummy zero
        r, f = windows(sig["cs"])[0]
        rises = [c for c, v in sig["sk"] if v and r < c < f]
        k = 2 + ADDR_BITS + 1 + 3
        broken = dict(sig, so=pj.invert(sig["so"], rises[k], rises[k + 1]))
        got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
        assert got != expected(reads)
        late, _ = timeline(reads, so_delay_ns=TPD_NS + 2e9 / clk + 1)
        assert timing_problems(dict(sig, so=to_edges(late["so"], clk)), clk)
        a0 = rises[2 + ADDR_BITS]
        nodummy = pj.invert(sig["so"], a0, rises[2 + ADDR_BITS + 1])
        assert timing_problems(dict(sig, so=nodummy), clk)
        assert timing_problems(sig, clk, [(0, True)])               # driven from reset
        slow = [(0, False)] + [(c + (40 if not d else 0), d) for c, d in drive]
        assert timing_problems(sig, clk, slow)                        # released late


@pj.need_sigrok()
def test_eeprom93xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, reads, _ = run_fw(pj.CLOCKS[0], path=str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(reads)


# ---------------------------------------------------------------- RTL and bench

RTL_SK_HALF_NS = 2000                    # 250 kHz SK: the bench analyser records at 1 MS/s
RTL_ADDR = 0xA5
RTL_MSG = b"Keyer93\xa5"                 # four words, high byte first
RTL_TAIL_NS = 5_000                      # the run ends 5 us after CS falls


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): one READ of four words at 250 kHz SK."""
    clk = clk_hz
    words = [(RTL_MSG[i] << 8) | RTL_MSG[i + 1] for i in range(0, len(RTL_MSG), 2)]
    nbits = 1 + 2 + ADDR_BITS + WORD_BITS * len(words)
    reads = [(RTL_ADDR, words, [(RTL_SK_HALF_NS, RTL_SK_HALF_NS)] * nbits, 0)]
    master = Master(reads, tail_ns=RTL_TAIL_NS)
    want = expected(reads)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, diff(want, got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(RTL_MSG), models=[master],
                cycles=int(round(master.end_ns * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_eeprom93xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
