"""Judge for catalogue tier 2, T2-24: `adns5020`, the Avago (Broadcom)
ADNS-5020 optical mouse sensor's three-wire serial port (TASK.md).

Keyer is the microcontroller: it drives SCLK and NCS, writes the command
byte on SDIO, and for a write the data byte too; for a read it lets go of
SDIO and receives the byte the sensor drives. The judge's Python model of
the sensor (`Sensor`) answers reads on the pins. sigrok's `spi` (mode 3,
SDIO as MOSI, NCS as CS#) feeds sigrok's `adns5020`, whose "Reads" and
"Writes" annotations must equal what was sent and read, with no warning
from either layer. Timing the decoders do not check (datasheet
AV02-0365EN) is measured on the edges.

What a judge checks (the reference judge, test_judge_uart.py):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: the decoder reads what was sent, no warning or error annotation;
  the outbox holds the bytes read; no fight on SDIO;
- timing: what the decoder does not check, measured on the edges;
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes and broken
  copies fail; a firmware that only halts fails.
"""

import ast
import bisect
import functools
import os
import random
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "adns5020.s"
SDIO, SCLK, NCS = 4, 5, 6            # uio4, uio5, uio6 (bench set, F-007); pull-ups
PINS = {"sdio": SDIO, "sclk": SCLK, "ncs": NCS}
STACK = ["spi:clk=sclk:mosi=sdio:cs=ncs:cpol=1:cpha=1:cs_polarity=active-low"
         ":bitorder=msb-first:wordsize=8", "adns5020"]

# TASK.md: SCLK 250 kHz (KT24.2: at most 1 MHz), half period H = 2 us +-2 %.
HALF_NS = 2000
TOL = 0.02
H_MIN, H_MAX = HALF_NS * (1 - TOL), HALF_NS * (1 + TOL)
T_SETUP = 120          # KT24.7  tsetup-SDIO
T_HOLD = 1000          # KT24.7 thold-SDIO is 500 ns; 1 us so a 1 MS/s analyser sees the bit first
T_SRAD = 4000          # KT24.8  last address rising to first data falling (read)
T_SWW = 30000          # KT24.9  write to write, last data rising to last data rising
T_SWR = 20000          # KT24.9  write to read, last data rising to last address rising
T_SRX = 500            # KT24.9  tSRW/tSRR: read's last rising to next first falling
T_NCS_SCLK = 120       # KT24.10 NCS falling to first SCLK rising
T_SCLK_NCS_W = 20000   # KT24.10 write: last SCLK rising to NCS rising
T_DLY = 120            # KT24.11 sensor: SCLK falling to SDIO valid (the model uses the max)
T_NCS_SDIO = 500       # KT24.11 sensor: NCS rising to SDIO high-Z (the model uses the max)
RUN_BASE_NS, RUN_PER_NS = 100_000, 150_000   # run length: 100 us + 150 us per transaction


def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s not found: the firmware is not written yet" % path
    return path


# ---------------------------------------------------------------- content

def messages():
    """Groups of 1 to 4 transactions, (cmd, data): cmd bit 7 = 1 write, 0
    read; registers 0x00-0x63 (the decoder names any higher one 'Unknown').
    For a read, data is what the judge's sensor answers. Never a chip reset
    (0x5a to 0x3a) or power down (bit 1 of 0x0d), which would need the
    sensor's 50 ms wake-up."""
    rng = random.Random(3)
    out = []
    for _ in range(4):
        msg = []
        for _ in range(rng.randrange(1, 5)):
            reg, data, write = rng.randrange(0x64), rng.randrange(256), rng.random() < 0.5
            if write and reg == 0x3A and data == 0x5A:
                data = 0x5B
            if write and reg == 0x0D:
                data &= 0xFD
            msg.append(((0x80 if write else 0) | reg, data))
        out.append(msg)
    return out


def all_txns():
    return [t for m in messages() for t in m]


def host_bytes(txns):
    out = []
    for cmd, data in txns:
        out += [cmd, data] if cmd & 0x80 else [cmd]
    return out


def read_data(txns):
    return [d for c, d in txns if not c & 0x80]


def run_cycles(n, clk_hz):
    return int(round((RUN_BASE_NS + n * RUN_PER_NS) * clk_hz / 1e9))


@functools.lru_cache(maxsize=1)
def _regs():
    src = pj.decoder_source("adns5020", "pd.py")
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "regs" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("no regs table in the pinned adns5020 decoder")


def expected(txns):
    """[(row, text)] that sigrok's adns5020 shows for the transactions."""
    regs = _regs()
    out = []
    for cmd, data in txns:
        reg = cmd & 0x7F
        desc = regs.get(reg, "Reserved %#x" % reg) if reg <= 0x63 else "Unknown"
        out.append(("Writes", "%s: %#x" % (desc, data)) if cmd & 0x80 else ("Reads", "%s: %d" % (desc, data)))
    return out


def decoded(vcd):
    """([(row, text)] of adns5020's reads and writes, [warning annotations])."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row in ("Warnings", "Other") or "arning" in a.row or "rror" in a.text]
    got = [(a.row, a.text) for a in anns if a.pd.startswith("adns5020") and a.row in ("Reads", "Writes")]
    return got, problems


# ---------------------------------------------------------------- the sensor

class Sensor:
    """The judge's ADNS-5020 on the pins (Rig interface: rig.m, rig.cycle,
    rig.level, rig.set_ext, rig.ns, rig.cycles). It samples SDIO on rising
    SCLK while NCS is low; after a command byte with bit 7 = 0 it drives the
    next byte of `answers`, each bit from T_DLY after a falling SCLK edge,
    and lets go of SDIO T_NCS_SDIO after NCS rises (or at a 17th falling
    edge). `log` has (cmd, data, cycle) per complete transaction,
    `contention` the cycles at which it and the core both drove SDIO."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.log, self.contention, self.aborted = [], [], []
        self.prev = None
        self.bits = self.shift = 0
        self.cmd = self.out = None
        self.drive = None            # level the sensor drives, None = released
        self.pending = []            # [(cycle, level or None)]

    def _reading(self):
        return self.cmd is not None and not self.cmd & 0x80

    def __call__(self, rig):
        c = rig.cycle
        ncs, sclk, sdio = rig.level(NCS), rig.level(SCLK), rig.level(SDIO)
        if self.prev is None:
            self.prev = (ncs, sclk)
        pn, ps = self.prev
        if pn == 1 and ncs == 0:
            self.bits = self.shift = 0
            self.cmd = None
        elif pn == 0 and ncs == 1:
            if self.bits not in (0, 16):
                self.aborted.append((c, self.bits))
            self.bits, self.cmd = 0, None
            self.pending.append((c + rig.cycles(T_NCS_SDIO) - 1, None))
        if ncs == 0 and ps == 1 and sclk == 0:                     # falling
            if self.bits == 16:                                    # next command, no NCS
                self.pending = []
                self.drive = None
                self.bits, self.shift, self.cmd = 0, 0, None
            if self._reading() and 8 <= self.bits < 16:
                self.pending.append((c + rig.cycles(T_DLY) - 1, (self.out >> (15 - self.bits)) & 1))
        elif ncs == 0 and ps == 0 and sclk == 1:                   # rising
            self.shift = ((self.shift << 1) | sdio) & 0xFFFF
            self.bits += 1
            if self.bits == 8:
                self.cmd = self.shift & 0xFF
                if self._reading():
                    self.out = self.answers.pop(0) if self.answers else 0
            elif self.bits == 16:
                self.log.append((self.cmd, self.out if self._reading() else self.shift & 0xFF, c))
        if self.drive is not None and (rig.m.uio_oe >> SDIO) & 1:   # both on the pad now
            self.contention.append(c)
        due = [p for p in self.pending if p[0] <= c]
        for p in due:
            self.drive = p[1]
            self.pending.remove(p)
        rig.set_ext(SDIO, 1 if self.drive is None else self.drive)     # on the pad next cycle
        self.prev = (ncs, sclk)


# ---------------------------------------------------------------- timing

class _Line:
    def __init__(self, edges):
        self.e = edges
        self.k = [c for c, _ in edges]

    def at(self, c):
        i = bisect.bisect_right(self.k, c) - 1
        return self.e[max(i, 0)][1]


def transactions(sclk_e, ncs_e, sdio_e, t_end, clk_hz):
    """([dict(a, b, fall, rise, bits, write)], problems): every NCS-low
    interval and every rule of TASK.md's timing section broken."""
    ns = lambda cyc: cyc * 1e9 / clk_hz  # noqa: E731
    us = lambda cyc: ns(cyc) / 1000.0    # noqa: E731
    probs = []
    ncs, sclk, sdio = _Line(ncs_e), _Line(sclk_e), _Line(sdio_e)
    iv, start = [], None
    if ncs_e[0][1] == 0:
        probs.append("NCS is low from reset")
        start = 0
    for c, v in ncs_e[1:]:
        if v == 0:
            start = c
        elif start is not None:
            iv.append((start, c))
            start = None
    if start is not None:
        probs.append("NCS is still low at the end of the run (fell at %.3f us)" % us(start))
    if sclk_e[0][1] != 1:
        probs.append("SCLK is low from reset")
    for c, v in sclk_e[1:]:
        if ncs.at(c) != 0:
            probs.append("SCLK %s at %.3f us while NCS is high" % ("rises" if v else "falls", us(c)))
    out = []
    for a, b in iv:
        where = "transaction at %.3f us" % us(a)
        ed = [(c, v) for c, v in sclk_e if a <= c < b]
        fall = [c for c, v in ed if v == 0]
        rise = [c for c, v in ed if v == 1]
        if len(rise) != 16 or len(fall) != 16 or sclk.at(a) != 1:
            probs.append("%s: %d falling and %d rising SCLK edges, 16 of each expected" % (where, len(fall), len(rise)))
            out.append(dict(a=a, b=b, fall=fall, rise=rise, bits=None, write=None))
            continue
        bits = [sdio.at(r) for r in rise]
        write = bits[0] == 1
        for k in range(16):
            low = ns(rise[k] - fall[k])
            if not H_MIN <= low <= H_MAX:
                probs.append("%s: SCLK low for %.0f ns before bit %d's rising edge" % (where, low, k + 1))
        for k in range(15):
            high = ns(fall[k + 1] - rise[k])
            if k == 7:
                need = H_MIN if write else T_SRAD
                if high < need:
                    probs.append("%s: %.0f ns from the address byte's last rising edge to the data "
                                 "byte's first falling edge, at least %.0f" % (where, high, need))
            elif not H_MIN <= high <= H_MAX:
                probs.append("%s: SCLK high for %.0f ns after bit %d" % (where, high, k + 1))
        if ns(rise[0] - a) < T_NCS_SCLK:
            probs.append("%s: first rising SCLK %.0f ns after NCS falls" % (where, ns(rise[0] - a)))
        hold, need = ns(b - rise[15]), (T_SCLK_NCS_W if write else H_MIN)
        if hold < need:
            probs.append("%s: NCS rises %.0f ns after the last rising SCLK, at least %.0f" % (where, hold, need))
        for c, _ in sdio_e[1:]:
            if not a <= c < b:
                continue
            i = bisect.bisect_right(rise, c)
            if i > 0 and ns(c - rise[i - 1]) < T_HOLD:
                probs.append("%s: SDIO changes %.0f ns after a rising SCLK (hold %d ns)"
                             % (where, ns(c - rise[i - 1]), T_HOLD))
            if i < 16 and ns(rise[i] - c) < T_SETUP:
                probs.append("%s: SDIO changes %.0f ns before a rising SCLK (setup %d ns)"
                             % (where, ns(rise[i] - c), T_SETUP))
        out.append(dict(a=a, b=b, fall=fall, rise=rise, bits=bits, write=write))
    for p, q in zip(out, out[1:]):
        where = "between the transactions at %.3f and %.3f us" % (us(p["a"]), us(q["a"]))
        if ns(q["a"] - p["b"]) < H_MIN:
            probs.append("%s: NCS high for %.0f ns" % (where, ns(q["a"] - p["b"])))
        if p["bits"] is None or q["bits"] is None:
            continue
        if p["write"] and q["write"] and ns(q["rise"][15] - p["rise"][15]) < T_SWW:
            probs.append("%s: tSWW %.0f ns" % (where, ns(q["rise"][15] - p["rise"][15])))
        if p["write"] and not q["write"] and ns(q["rise"][7] - p["rise"][15]) < T_SWR:
            probs.append("%s: tSWR %.0f ns" % (where, ns(q["rise"][7] - p["rise"][15])))
        if not p["write"] and ns(q["fall"][0] - p["rise"][15]) < T_SRX:
            probs.append("%s: tSRW/tSRR %.0f ns" % (where, ns(q["fall"][0] - p["rise"][15])))
    return out, probs


def check_timing_edges(edges, t_end, clk_hz, txns):
    got, probs = transactions(edges["sclk"], edges["ncs"], edges["sdio"], t_end, clk_hz)
    assert not probs, "%d timing problems: %s" % (len(probs), probs[:8])
    assert len(got) == len(txns), "%d NCS-framed transactions for %d sent" % (len(got), len(txns))
    for i, (g, (cmd, _)) in enumerate(zip(got, txns)):
        assert g["write"] == bool(cmd & 0x80), "transaction %d: direction bit %d" % (i, g["bits"][0])


# ---------------------------------------------------------------- runs

@functools.lru_cache(maxsize=4)
def run_fw(clk_hz, path=None):
    txns = all_txns()
    rig = pj.Rig(path or fw(), clk_hz)
    sensor = rig.add(Sensor(read_data(txns)))
    rig.send(host_bytes(txns))
    rig.run(cycles=run_cycles(len(txns), clk_hz))
    return rig, sensor, txns


def rig_edges(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def _no_faults(report):
    bad = [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
    assert not bad, "--check-timing has LATE, UNBOUNDED or LIMIT lines (waived or not):\n" + "\n".join(bad)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adns5020_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    _no_faults(report)
    if clk_hz == pj.CLOCKS[0]:              # and with no -D: the file's own .equ CLK_HZ
        import subprocess
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), fw(),
                            "--check-timing"], capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stdout + p.stderr
        _no_faults(p.stdout + p.stderr)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adns5020_decodes(clk_hz, tmp_path):
    rig, sensor, txns = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert not problems, problems[:5]
    assert got == expected(txns), "sent %s\nsigrok read %s" % (expected(txns), got)
    assert not sensor.contention, "core and sensor both drove SDIO at %d cycles, from cycle %d" % (
        len(sensor.contention), sensor.contention[0])
    assert rig.out[0] == read_data(txns), "outbox %s, the sensor sent %s" % (
        [hex(b) for b in rig.out[0]], [hex(b) for b in read_data(txns)])


def test_adns5020_timing():
    rig, sensor, txns = run_fw(pj.CLOCKS[0])
    check_timing_edges(rig_edges(rig), rig.cycle, rig.clk_hz, txns)
    assert not sensor.contention, "core and sensor both drove SDIO from cycle %d" % sensor.contention[0]


@pj.need_sigrok()
def test_adns5020_broken(tmp_path):
    rig, _, txns = run_fw(pj.CLOCKS[0])
    e = rig_edges(rig)
    a = next((c for c, v in e["ncs"] if v == 0 and c > 0), None)
    assert a is not None, "NCS never falls"
    falls = [c for c, v in e["sclk"] if v == 0 and c > a]
    assert len(falls) >= 5, "fewer than 5 SCLK cycles after NCS falls"
    broken = pj.invert(e["sdio"], falls[3], falls[4])            # address bit A4 of the first command
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdio": broken}))
    assert got != expected(txns)


# ---------------------------------------------------------------- the judge's own waveform

class _FakeRig:
    """The Rig interface a model sees, on a scripted master (selfcheck)."""

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle = clk_hz, 0
        self.m = types.SimpleNamespace(uio_oe=0)
        self.ext = {SDIO: 1}
        self.pad = {}

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def level(self, pin):
        return self.pad[pin]

    def set_ext(self, pin, v):
        self.ext[pin] = v


def model_edges(txns, clk_hz):
    """The judge's own master at TASK.md's limits (shortest gaps, SDIO
    changed on the falling edge, released 500 ns after the address byte of
    a read and taken back 500 ns after NCS rises), with the Sensor model
    answering. ({name: edges}, t_end, sensor)."""
    cyc = lambda t: int(round(t * clk_hz / 1e9))  # noqa: E731
    H = cyc(HALF_NS)
    hmin = -(-int(H_MIN * clk_hz) // 10 ** 9)       # ceil of 0.98 H in cycles
    ev = {"sclk": [(0, 1)], "ncs": [(0, 1)], "sdio": [(0, 1)]}   # sdio None = released
    t = cyc(10_000)
    for cmd, data in txns:
        write = bool(cmd & 0x80)
        word = (cmd << 8) | (data if write else 0)
        a = t
        ev["ncs"].append((a, 0))
        ev["sdio"].append((a, (word >> 15) & 1))
        f = a + H
        for k in range(16):
            ev["sclk"].append((f, 0))
            if k < 8 or write:
                ev["sdio"].append((f, (word >> (15 - k)) & 1))
            r = f + H
            ev["sclk"].append((r, 1))
            if k == 7 and not write:
                ev["sdio"].append((r + cyc(T_HOLD), None))
            f = r + (H if k != 7 else (hmin if write else cyc(T_SRAD)))
        b = r + (cyc(T_SCLK_NCS_W) if write else hmin)
        ev["ncs"].append((b, 1))
        if not write:
            ev["sdio"].append((b + cyc(T_NCS_SDIO), 1))
        t = b + hmin
    t_end = t + cyc(10_000)
    lines = {n: _Line(sorted(e, key=lambda x: x[0])) for n, e in ev.items()}
    sensor = Sensor(read_data(txns))
    rig = _FakeRig(clk_hz)

    def pads(c):
        m = lines["sdio"].at(c)
        rig.m.uio_oe = 0 if m is None else 1 << SDIO
        rig.pad = {SCLK: lines["sclk"].at(c), NCS: lines["ncs"].at(c),
                   SDIO: rig.ext[SDIO] if m is None else m}
        return rig.pad

    out = {n: [(0, v)] for n, v in (("sclk", 1), ("ncs", 1), ("sdio", 1))}
    pads(0)
    for c in range(t_end):
        rig.cycle = c
        sensor(rig)
        p = pads(c + 1)
        for n, pin in PINS.items():
            if out[n][-1][1] != p[pin]:
                out[n].append((c + 1, p[pin]))
    return out, t_end, sensor


@pj.need_sigrok()
def test_adns5020_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    txns = all_txns()
    kinds = {(bool(p[0] & 0x80), bool(q[0] & 0x80)) for p, q in zip(txns, txns[1:])}
    assert len(kinds) == 4, "the messages should hold every write/read pair, have %s" % kinds
    edges, t_end, sensor = model_edges(txns, clk)
    assert t_end <= run_cycles(len(txns), clk), "the model overruns the run length"
    assert not sensor.contention and not sensor.aborted
    assert [(c, d) for c, d, _ in sensor.log] == txns
    check_timing_edges(edges, t_end, clk, txns)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end))
    assert not problems, problems[:5]
    assert got == expected(txns)
    # broken content: address bit A4 of the first command
    a = edges["ncs"][1][0]
    falls = [c for c, v in edges["sclk"] if v == 0 and c > a]
    bad = dict(edges, sdio=pj.invert(edges["sdio"], falls[3], falls[4]))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, bad, t_end))
    assert got != expected(txns)
    # broken timing: the first write's NCS rises 15 us early (hold 5 us < 20 us)
    i = next(i for i, (c, _) in enumerate(txns) if c & 0x80)
    b = [c for c, v in edges["ncs"] if v == 1 and c > 0][i]
    bad = dict(edges, ncs=pj.invert(edges["ncs"], b - int(15e-6 * clk), b))
    _, probs = transactions(bad["sclk"], bad["ncs"], bad["sdio"], t_end, clk)
    assert any("NCS rises" in p for p in probs), probs
    # a sensor fight: the master takes SDIO back 100 ns after NCS rises
    rig = _FakeRig(clk)
    s = Sensor([0x00])
    seq = [(1, 1, 1, False)] * 5 + [(0, 1, 0, True)]
    word = 0x05 << 8
    for k in range(16):
        bit = (word >> (15 - k)) & 1
        seq += [(0, 0, bit, k < 8)] * 120 + [(0, 1, bit, k < 8)] * 120
    seq += [(1, 1, 1, False)] * 6 + [(1, 1, 1, True)] * 60
    for c, (n, k, d, drv) in enumerate(seq):
        rig.cycle = c
        rig.m.uio_oe = (1 << SDIO) if drv else 0
        rig.pad = {NCS: n, SCLK: k, SDIO: d if drv else rig.ext[SDIO]}
        s(rig)
    assert s.contention, "the sensor model did not see the fight"


def _sampled(edges, clk_hz, rate_hz, phase):
    """Edges as a logic analyser at rate_hz sees them (each change at the
    first sample at or after it), in cycles of clk_hz."""
    per = clk_hz // rate_hz
    out = {}
    for n, ed in edges.items():
        o = []
        for c, v in ed:
            cc = -(-(c + phase) // per) * per
            if o and o[-1][0] == cc:
                o[-1] = (cc, v)
            elif not o or o[-1][1] != v:
                o.append((cc, v))
        out[n] = [e for i, e in enumerate(o) if i == 0 or e[1] != o[i - 1][1]]
    return out


@pj.need_sigrok()
def test_adns5020_selfcheck_bench(tmp_path):
    """TASK.md's bench margins (T4, T5, T6 stricter than the data sheet) are
    enough for the decoder on a 1 MS/s recording of the judge's own
    waveform at the board's 50 MHz, at every sampling phase; the data
    sheet's 500 ns SDIO hold is not (the release after a read's address
    byte lands in A0's sample)."""
    clk, txns = 50_000_000, all_txns()
    edges, t_end, _ = model_edges(txns, clk)
    for phase in range(0, 50, 5):
        got, problems = decoded(pj.write_vcd(tmp_path / "s.vcd", clk, _sampled(edges, clk, 1_000_000, phase),
                                             t_end + 100, res_ns=1000))
        assert not problems and got == expected(txns), "phase %d: %s" % (phase, problems[:3] or got)
    global T_HOLD
    keep, T_HOLD = T_HOLD, 500
    try:
        edges, t_end, _ = model_edges(txns, clk)
    finally:
        T_HOLD = keep
    bad = 0
    for phase in range(0, 50, 5):
        got, _ = decoded(pj.write_vcd(tmp_path / "s.vcd", clk, _sampled(edges, clk, 1_000_000, phase),
                                      t_end + 100, res_ns=1000))
        bad += got != expected(txns)
    assert bad, "a 500 ns hold decoded at 1 MS/s at every phase: T6's 1 us is not needed"


@pj.need_sigrok()
def test_adns5020_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, _, txns = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(txns)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: write, read, write. No sensor
    model (the bench cannot run one), so the read returns 0xFF from the
    SDIO pull-up, as from a sensor that is absent."""
    txns = [(0x8B, 0xA5), (0x00, 0xFF), (0x8D, 0x01)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == expected(txns), "sent %s, sigrok read %s" % (expected(txns), got)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=host_bytes(txns), models=[],
                cycles=run_cycles(len(txns), clk_hz), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_adns5020_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
