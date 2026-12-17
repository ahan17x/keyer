"""Judge for catalogue protocol 45, `am230x` (docs/FACTORY.md): the Aosong
AM230x / DHTxx single-wire humidity and temperature sensor bus.

Keyer is the sensor on uio4 (pin 4, open drain, pull-up). The judge plays
the host (the microcontroller that reads the sensor) with a Python model on
the same wire: it pulls the line low for its start signal, releases it and
listens. sigrok's `am230x` (device am230x/rht) reads the whole exchange:
start, response, 40 bits, checksum, end. A reading with MODE 1 has Keyer
make the start signal itself, so the bench case needs no model.

Facts (K45.n) are in facts.md; the writer's sheet is TASK.md.
"""

import collections
import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "am230x.s"
LINE = 4                     # uio4, the data bus (SDA in sigrok's decoder)
RTL_CLK_HZ = 2_000_000       # the nightly RTL run (F-005); the wire timing stays real
STACK = ["am230x:sda=sda:device=am230x/rht"]
PER_READING = 86             # wire edges per reading: start 2, response 2, 40 bits 80, end 2

# Limits in microseconds (TASK.md). Sensor side: AM2320 Table 10 (K45.4 to
# K45.6, K45.9) and the AM2302/DHT22 20-40 us answer (K45.3). Keyer's own
# start signal (MODE 1): the sheet's rules inside Table 10's 0.8-20 ms.
LIM = {
    "Tgo": (20, 40),          # host release -> sensor response low
    "Trel": (75, 85),         # response low
    "Treh": (75, 85),         # response high
    "Tlow": (48, 55),         # bit low
    "Th0": (22, 30),          # bit 0 high
    "Th1": (68, 75),          # bit 1 high
    "Ten": (45, 55),          # final low before the sensor releases the bus
    "Tbe_self": (900, 1100),  # MODE 1: Keyer's start low
    "idle_self": (1000, 1500),  # MODE 1: released line before Keyer's start low
}
HOST_IDLE_US = 300           # the host model: a reading is over after 300 us of high line
NOMINAL = dict(Tgo=30, Trel=80, Treh=80, Tlow=50, Th0=27, Th1=70, Ten=50, Tbe_self=1000, idle_self=1200)

Reading = collections.namedtuple("Reading", "mode data low_us gap_us")


def checksum(data):
    return sum(data) & 0xFF                          # K45.7


def readings():
    """The judge's readings: host-started (MODE 0, with the host's start low
    and its wait after the previous end release) and Keyer-started (MODE 1)."""
    rng = random.Random(45)

    def r4():
        return bytes(rng.randrange(256) for _ in range(4))
    return [
        Reading(0, bytes([0x02, 0x8C, 0x01, 0x5F]), 1000, 500),   # AM2302 example: 65.2 %RH, 35.1 C (K45.8)
        Reading(0, bytes([0x02, 0x92, 0x80, 0x65]), 800, 700),    # AM2320 example: 65.8 %RH, -10.1 C
        Reading(1, r4(), None, None),
        Reading(1, r4(), None, None),
        Reading(0, r4(), 20000, 1500),                            # Table 10's longest start low
        Reading(0, r4(), round(rng.uniform(800, 3000)), round(rng.uniform(500, 2000))),
        Reading(0, r4(), round(rng.uniform(800, 3000)), round(rng.uniform(500, 2000))),
    ]


def inbox(rs):
    out = []
    for r in rs:
        out += [r.mode] + list(r.data)
    return out


def bits_of(data):
    full = list(data) + [checksum(data)]
    return [(b >> (7 - i)) & 1 for b in full for i in range(8)]   # MSB first (K45.6)


def expected(rs):
    """What sigrok should show per reading: 5 bytes, the humidity and
    temperature texts (decoder's format, K45.8) and checksum OK."""
    out = []
    for r in rs:
        d = r.data
        h = ((d[0] << 8) | d[1]) / 10
        t = (((d[2] & 0x7F) << 8) | d[3]) / 10
        if d[2] & 0x80:
            t = -t
        out.append((bytes(d) + bytes([checksum(d)]), "Humidity: %.1f %%" % h, "Temperature: %.1f °C" % t,
                    True, True))
    return out


def us(clk_hz, x):
    return x * clk_hz / 1e6


def budget_cycles(rs, clk_hz):
    total = 1000.0
    for r in rs:
        total += (r.gap_us or LIM["idle_self"][1]) + (r.low_us or LIM["Tbe_self"][1]) + 5600 + HOST_IDLE_US
    return int(us(clk_hz, total * 1.2))


# ---------------------------------------------------------------- the host model

class Host:
    """The microcontroller on the bus, written against the Rig interface
    (rig.m, rig.cycle, rig.level, rig.set_ext, rig.cycles). For a MODE 0
    reading it waits gap_us after the line's last rise (the previous end
    release, or cycle 0), pulls the line low for low_us and releases it. For
    a MODE 1 reading it waits for Keyer's own start. A reading is over when
    the line has been high for 300 us. It also records Keyer's drive: Keyer
    may never drive the line high, nor pull it low while the host holds it
    low."""

    def __init__(self, rs, peer=None):
        self.rs = list(rs)
        self.peer = peer              # a Python sensor on the same wire (self-check only)
        self.i = 0
        self.state = "turn"
        self.prev = 1
        self.last_rise = 0
        self.host_low = False
        self.release_at = None
        self.host_lows = []           # (fall cycle, release cycle) of the host's start signals
        self.problems = []

    @property
    def done(self):
        return self.i >= len(self.rs)

    def __call__(self, rig):
        c = rig.cycle
        m = rig.m
        oe = (m.uio_oe >> LINE) & 1
        out = (m.uio_out >> LINE) & 1
        if oe and out and len(self.problems) < 20:
            self.problems.append("cycle %d: Keyer drives the line high (open drain only)" % c)
        if oe and not out and self.host_low and len(self.problems) < 20:
            self.problems.append("cycle %d: Keyer pulls the line low while the host holds it low" % c)
        lvl = rig.level(LINE)
        if lvl == 1 and self.prev == 0:
            self.last_rise = c
        self.prev = lvl
        if self.state == "turn":
            if self.done:
                return
            r = self.rs[self.i]
            if r.mode == 0:
                if lvl == 1 and c - self.last_rise >= rig.cycles(r.gap_us * 1000):
                    self.host_low = True
                    self.release_at = c + rig.cycles(r.low_us * 1000)
                    self.host_lows.append([c, None])
                    self.state = "low"
            elif lvl == 0:
                self.state = "busy"
        elif self.state == "low":
            if c >= self.release_at:
                self.host_low = False
                self.host_lows[-1][1] = c
                self.state = "busy"
        elif self.state == "busy":
            if lvl == 1 and c - self.last_rise >= rig.cycles(HOST_IDLE_US * 1000):
                self.i += 1
                self.state = "turn"
        rig.set_ext(LINE, 0 if self.host_low or (self.peer is not None and self.peer.low) else 1)


class Sensor:
    """The judge's own sensor in Python (self-check only), at NOMINAL
    times: it answers each host start, and makes the start itself for a
    MODE 1 reading. Run before the Host, which puts both on the wire."""

    def __init__(self, rs):
        self.rs = list(rs)
        self.i = 0
        self.low = False
        self.events = []              # [(cycle, low)] still to come
        self.state = "idle"
        self.prev_end = 0
        self.seen_low = False

    def answer(self, rig, c):
        t = c
        for v, d in [(True, NOMINAL["Tgo"]), (False, NOMINAL["Trel"]), (True, NOMINAL["Treh"])]:
            t += rig.cycles(d * 1000)
            self.events.append((t, v))
        for b in bits_of(self.rs[self.i].data):
            t += rig.cycles(NOMINAL["Tlow"] * 1000)
            self.events.append((t, False))
            t += rig.cycles((NOMINAL["Th1"] if b else NOMINAL["Th0"]) * 1000)
            self.events.append((t, True))
        t += rig.cycles(NOMINAL["Ten"] * 1000)
        self.events.append((t, False))
        self.end = t

    def __call__(self, rig):
        c = rig.cycle
        if self.events:
            if c >= self.events[0][0]:
                self.low = self.events.pop(0)[1]
                if not self.events:
                    self.prev_end = c
                    self.i += 1
                    self.state = "idle"
            return
        if self.i >= len(self.rs):
            return
        r = self.rs[self.i]
        if r.mode == 1:
            t0 = self.prev_end + rig.cycles(NOMINAL["idle_self"] * 1000)
            t1 = t0 + rig.cycles(NOMINAL["Tbe_self"] * 1000)
            self.events = [(t0, True), (t1, False)]
            self.answer(rig, t1)
        elif self.state == "idle" and rig.level(LINE) == 0:
            self.state = "start"
        elif self.state == "start" and rig.level(LINE) == 1:
            self.answer(rig, c)


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(rs, clk_hz, **t):
    """The judge's waveform of the readings, every time at NOMINAL unless
    given; MODE 0 starts use the reading's host low and gap."""
    T = dict(NOMINAL)
    T.update(t)
    e = [(0, 1)]
    now = [0.0]

    def level(v, d_us):
        e.append((int(round(us(clk_hz, now[0]))), v))
        now[0] += d_us
    for r in rs:
        now[0] += (r.gap_us if r.mode == 0 else T["idle_self"])
        level(0, r.low_us if r.mode == 0 else T["Tbe_self"])
        level(1, T["Tgo"])
        level(0, T["Trel"])
        level(1, T["Treh"])
        for b in bits_of(r.data):
            level(0, T["Tlow"])
            level(1, T["Th1"] if b else T["Th0"])
        level(0, T["Ten"])
        level(1, 0)
    return e, int(us(clk_hz, now[0] + 500))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(readings, problems): per Start annotation the bytes, humidity and
    temperature texts, checksum OK and End seen; problems are checksum
    failures."""
    anns = pj.decode(vcd, STACK)
    frames, problems = [], []
    cur = None
    for a in anns:
        if a.text == "Start":
            cur = {"bytes": [], "h": None, "t": None, "ok": False, "end": False, "resp": False}
            frames.append(cur)
            continue
        if cur is None:
            problems.append("annotation before any Start: %s" % a.text)
            continue
        if a.text == "Response":
            cur["resp"] = True
        elif a.text.startswith("Byte: "):
            cur["bytes"].append(int(a.text[6:], 16))
        elif a.text.startswith("Humidity: "):
            cur["h"] = a.text
        elif a.text.startswith("Temperature: "):
            cur["t"] = a.text
        elif a.text == "Checksum: OK":
            cur["ok"] = True
        elif a.text.startswith("Checksum"):
            problems.append(a.text)
        elif a.text == "End":
            cur["end"] = True
    out = [(bytes(f["bytes"]), f["h"], f["t"], f["ok"], f["end"] and f["resp"]) for f in frames]
    return out, problems


def wire_check(edges, clk_hz, rs, t_end=None):
    """(problems, ends): the sheet's timing on the wire's edges. `ends` are
    the end-release cycles of the readings. Before the first edge the line
    is high from cycle 0 (reset makes no edge on a pulled-up input)."""
    p = []
    lim = {k: (us(clk_hz, lo), us(clk_hz, hi)) for k, (lo, hi) in LIM.items()}

    def within(name, d, where):
        lo, hi = lim[name]
        if not lo <= d <= hi:
            p.append("%s: %s %.2f us, limits %s to %s us" % (where, name, d * 1e6 / clk_hz,
                                                             LIM[name][0], LIM[name][1]))
    if not edges or edges[0][1] != 1:
        p.append("the line is not high at cycle 0")
        return p, []
    e = [c for c, _ in edges[1:]]
    if len(e) != PER_READING * len(rs):
        p.append("%d edges on the line for %d readings (%d each)" % (len(e), len(rs), PER_READING))
    ends = []
    prev_end = 0
    for i, r in enumerate(rs):
        b = PER_READING * i
        if b + PER_READING > len(e):
            break
        g = e[b:b + PER_READING]
        w = "reading %d" % i
        if r.mode == 1:
            within("idle_self", g[0] - prev_end, w + " (from %s)" % ("cycle 0" if i == 0 else "the previous end release"))
            within("Tbe_self", g[1] - g[0], w)
        within("Tgo", g[2] - g[1], w)
        within("Trel", g[3] - g[2], w)
        within("Treh", g[4] - g[3], w)
        bits = []
        for k in range(40):
            within("Tlow", g[5 + 2 * k] - g[4 + 2 * k], "%s bit %d" % (w, k))
            hi = g[6 + 2 * k] - g[5 + 2 * k]
            if lim["Th0"][0] <= hi <= lim["Th0"][1]:
                bits.append(0)
            elif lim["Th1"][0] <= hi <= lim["Th1"][1]:
                bits.append(1)
            else:
                bits.append(None)
                p.append("%s bit %d: high %.2f us is neither a 0 (22-30) nor a 1 (68-75)" % (w, k, hi * 1e6 / clk_hz))
        within("Ten", g[85] - g[84], w)
        if bits != bits_of(r.data):
            p.append("%s: bits on the wire %s, expected %s" % (w, bits, bits_of(r.data)))
        prev_end = g[85]
        ends.append(g[85])
    return p, ends


def host_checks(rig, host, rs):
    p = list(host.problems)
    if not host.done:
        p.append("the host model finished %d of %d readings" % (host.i, len(rs)))
    return p


# ---------------------------------------------------------------- running

def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s not found: the firmware has not been handed in yet" % path
    return path


def run(path, clk_hz, rs):
    rig = pj.Rig(path, clk_hz)
    host = rig.add(Host(rs))
    rig.send(inbox(rs))
    rig.run(until=lambda r: host.done and len(r.out[0]) >= len(rs), limit=budget_cycles(rs, clk_hz))
    rig.run(cycles=rig.cycles(200_000))
    return rig, host


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz):
    return run(fw(), clk_hz, readings())


# ---------------------------------------------------------------- tests

FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_am230x_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if FAULT_LINE.match(ln)]
    assert not bad, "--check-timing at %d Hz prints %s (CI refuses these, waived or not)" % (clk_hz, bad)


def test_am230x_fits_default_clock():
    """keyerasm --check-timing with no -D (the file's own CLK_HZ)."""
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), fw(),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    report = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, report
    bad = [ln for ln in report.splitlines() if FAULT_LINE.match(ln)]
    assert not bad, "--check-timing with no -D prints %s" % bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_am230x_decodes(clk_hz, tmp_path):
    rs = readings()
    rig, host = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "a.vcd", {"sda": LINE}))
    assert not problems, problems[:5]
    assert got == expected(rs), "sigrok read %s\nexpected   %s" % (got, expected(rs))
    assert rig.out[0] == [checksum(r.data) for r in rs], "outbox %s" % rig.out[0]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_am230x_timing(clk_hz):
    """AM2320 Table 10 on every reading (the decoder's windows are wider),
    MODE 1's start signal and idle, the host's start left alone, open drain
    only, the checksum in the outbox after each end release."""
    rs = readings()
    rig, host = run_fw(clk_hz)
    p = host_checks(rig, host, rs)
    wp, ends = wire_check(rig.edges(LINE), clk_hz, rs)
    p += wp
    want = [checksum(r.data) for r in rs]
    if rig.out[0] != want:
        p.append("outbox %s, expected %s" % (rig.out[0], want))
    for i, (c, e) in enumerate(zip(rig.out_at[0], ends)):
        if c < e:
            p.append("reading %d: checksum in the outbox at cycle %d, before the end release at %d" % (i, c, e))
    assert not p, "\n".join(p[:20])


@pj.need_sigrok()
def test_am230x_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, host = run_fw(clk)
    e = rig.edges(LINE)
    rise = e[6][0]                                   # the first data bit's high starts
    broken = pj.invert(e, rise, rise + rig.cycles(10_000))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"sda": LINE}, edges={"sda": broken}))
    assert got != expected(readings())


@pj.need_sigrok()
def test_am230x_selfcheck_model(tmp_path):
    rs = readings()
    for clk in (pj.CLOCKS[0], RTL_CLK_HZ):
        edges, t_end = model_edges(rs, clk)
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"sda": edges}, t_end))
        assert got == expected(rs) and not problems, (got, problems)
        wp, ends = wire_check(edges, clk, rs)
        assert not wp and len(ends) == len(rs), wp
        broken = pj.invert(edges, edges[6][0], edges[6][0] + int(us(clk, 10)))
        got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"sda": broken}, t_end))
        assert got != expected(rs)
        assert wire_check(broken, clk, rs)[0]


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [pj.CLOCKS[0], RTL_CLK_HZ])
def test_am230x_selfcheck_host(clk_hz, tmp_path):
    """The host model on the rig against the judge's Python sensor (a
    firmware that only halts): the recording passes the decode and timing
    checks, so the host model and the checks agree."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rs = readings()
    rig = pj.Rig(str(null), clk_hz)
    sensor = rig.add(Sensor(rs))
    host = rig.add(Host(rs, peer=sensor))
    assert rig.run(until=lambda r: host.done, limit=budget_cycles(rs, clk_hz))
    got, problems = decoded(rig.vcd(tmp_path / "h.vcd", {"sda": LINE}))
    assert got == expected(rs) and not problems, (got, problems)
    wp, ends = wire_check(rig.edges(LINE), clk_hz, rs)
    assert not wp and not host_checks(rig, host, rs), wp


@pj.need_sigrok()
@pytest.mark.parametrize("corner", ["min", "max"])
def test_am230x_selfcheck_limits(corner, tmp_path):
    """sigrok's decoder accepts the sheet's whole window: every time at its
    lower (upper) limit, at 1 MS/s like the bench."""
    clk = 1_000_000
    t = {k: (lo if corner == "min" else hi) for k, (lo, hi) in LIM.items()}
    rs = readings()
    edges, t_end = model_edges(rs, clk, **t)
    got, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, {"sda": edges}, t_end))
    assert got == expected(rs) and not problems, (got, problems)
    assert not wire_check(edges, clk, rs)[0]


@pj.need_sigrok()
def test_am230x_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rs = readings()
    rig, host = run(str(null), pj.CLOCKS[0], rs)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"sda": LINE}))
    assert got != expected(rs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one MODE 1
    reading, so no model is needed on the wire."""
    clk = clk_hz
    r = Reading(1, bytes([0x01, 0xF4, 0x80, 0x2D]), None, None)      # 50.0 %RH, -4.5 C
    want = expected([r])

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"sda": LINE}))
        assert not problems, problems[:5]
        assert got == want, "sigrok read %s, expected %s" % (got, want)

    # idle 1.5 ms + start 1.1 ms + answer 0.04 + 0.17 + 40 x 0.13 + 0.055 ms, and 0.3 ms to spare
    cycles = int(us(clk, 1500 + 1100 + 40 + 170 + 40 * 130 + 55 + 300))
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox([r]), models=[], cycles=cycles,
                pins={"sda": LINE}, check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_am230x_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py (at
    RTL_CLK_HZ) and the bench (50 MHz) run it."""
    case = rtl_case(clk_hz)
    path = fw()
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
