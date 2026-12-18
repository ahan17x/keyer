"""Judge for catalogue protocol T2-52, `adxl345` (Analog Devices ADXL345,
tier 2). Keyer plays the ADXL345: a 4-wire SPI slave in mode 3 (CPOL = 1,
CPHA = 1) that answers the register reads of a bus master and takes its
writes. The judge is the master (a Python model on CS, SCLK and MOSI). The
recording is decoded by sigrok's `spi` with `adxl345` stacked on it; the
content must be what was sent: the master's commands and write data, and
the bytes the host put in thread 0's inbox for the reads. Facts: KT52.n in
facts.md (the writer's sheet, TASK.md, states each one it uses).

Timing (TASK.md, KT52.2 and KT52.9 to KT52.11): while CS is low, MISO may
change only while SCLK is low, and settles at least T_SU_NS before the
rising edge that ends the low phase. Before the first CS fall and while CS
is high, MISO is free.
"""

import math
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import namedtuple

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "adxl345.s"
CS, SCLK, MOSI, MISO = 11, 12, 13, 21          # ui3, ui4, ui5 (inputs), uo5 (output)
PINS = {"cs": CS, "sclk": SCLK, "mosi": MOSI, "miso": MISO}
SCLK_HZ = 1_000_000          # decode, timing and broken runs (KT52.4: at most 5 MHz)
RTL_SCLK_HZ = 250_000        # rtl_case: the bench analyser records at 1 MS/s
START_BITS = 20              # reset to the first CS fall, in SCLK periods
LEAD_BITS = 1                # CS fall to the first SCLK fall (tDELAY >= 5 ns, KT52.9)
TAIL_BITS = 1                # last SCLK rise to CS rise (tQUIET >= 5 ns, KT52.9)
GAP_BITS = 3                 # CS high between transactions (tCS,DIS >= 150 ns, KT52.9)
END_BITS = 5                 # the run ends this long after the last CS rise
T_SU_NS = 20                 # MISO settles before SCLK rises: 0.3 tSCLK - tSDO at 5 MHz (KT52.10, KT52.11)
STACK = ["spi:clk=sclk:miso=miso:mosi=mosi:cs=cs:cpol=1:cpha=1", "adxl345"]

Tr = namedtuple("Tr", "read mb addr data filler")   # one CS-framed transaction

# KT52.6: R/W and R-only registers. Writes stay inside runs of R/W registers.
WRITE_RUNS = [(0x1D, 0x2A), (0x2C, 0x2F), (0x31, 0x31), (0x38, 0x38)]
READ_RUNS = [(0x00, 0x00), (0x1D, 0x39)]
# The decoder warns on 0 in these (pd.py handle_reg_with_scaling_factor with
# an error message); the datasheet calls 0 undesirable or disabling (KT52.8).
NONZERO = {0x1D, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x28, 0x29}
# KT52.7: scale factors of the registers whose decoded text is a number
# (THRESH_* in g, OFS* in g, DUR/Latent/Window/TIME_* in s).
SCALE = {0x1D: 0.0625, 0x1E: 0.0156, 0x1F: 0.0156, 0x20: 0.0156, 0x21: 0.000625,
         0x22: 0.00125, 0x23: 0.00125, 0x24: 0.0625, 0x25: 0.0625, 0x26: 1.0,
         0x28: 0.0625, 0x29: 0.005}
DEVID = 0xE5                  # KT52.6


# ---------------------------------------------------------------- content

def value(rng, reg):
    if reg == 0x00:
        return DEVID
    v = rng.randrange(256)
    if reg in NONZERO and v == 0:
        v = 1 + rng.randrange(255)
    if reg == 0x31:
        v &= ~0x40            # DATA_FORMAT D6 = 0: stay in 4-wire SPI (KT52.12)
    return v


def transaction(rng, read, start, n):
    mb = n > 1 or rng.random() < 0.3
    data = [value(rng, start + i) for i in range(n)]
    filler = [rng.randrange(256) for _ in range(n)] if read else []
    return Tr(read, mb, start, data, filler)


def random_tr(rng):
    read = rng.random() < 0.5
    runs = READ_RUNS if read else WRITE_RUNS
    start = rng.choice([a for lo, hi in runs for a in range(lo, hi + 1)])
    hi = next(h for lo, h in runs if lo <= start <= h)
    n = 1 if rng.random() < 0.35 else rng.randint(1, min(6, hi - start + 1))
    return transaction(rng, read, start, n)


def messages(n_random=24, seed=52):
    """A typical session (DEVID, DATA_FORMAT, POWER_CTL, a burst read of the
    six data registers) and then random reads and writes."""
    rng = random.Random(seed)
    trs = [Tr(True, False, 0x00, [DEVID], [0x00]),
           Tr(False, False, 0x31, [0x0B], []),
           Tr(False, False, 0x2D, [0x08], []),
           Tr(True, True, 0x32, [rng.randrange(256) for _ in range(6)], [0x00] * 6)]
    trs += [random_tr(rng) for _ in range(n_random)]
    return trs


def mosi_bytes(tr):
    return [(0x80 if tr.read else 0) | (0x40 if tr.mb else 0) | tr.addr] + (tr.filler if tr.read else tr.data)


def inbox(trs):
    return [b for t in trs if t.read for b in t.data]


def outbox(trs):
    return [b for t in trs for b in mosi_bytes(t)]


# ---------------------------------------------------------------- the master

def period(clk_hz, sclk_hz):
    p = int(round(clk_hz / sclk_hz))
    assert p >= 10, "SCLK period of %d cycles" % p
    return p


def schedule(trs, clk_hz, sclk_hz=SCLK_HZ):
    """The master's pin events [(cycle, pin, level)], the per-transaction
    windows [(cs_fall, cs_rise, [sclk falls])] and the run length. A model
    applies an event before the cycle it names, so the recording shows it
    one cycle later."""
    p = period(clk_hz, sclk_hz)
    h = p // 2
    ev = [(0, CS, 1), (0, SCLK, 1), (0, MOSI, 0)]
    win = []
    t = START_BITS * p
    for tr in trs:
        ev.append((t, CS, 0))
        f = t + LEAD_BITS * p
        falls = []
        for b in mosi_bytes(tr):
            for k in range(8):
                ev.append((f, SCLK, 0))
                ev.append((f, MOSI, (b >> (7 - k)) & 1))
                ev.append((f + h, SCLK, 1))
                falls.append(f)
                f += p
        rise = falls[-1] + h + TAIL_BITS * p
        ev.append((rise, CS, 1))
        win.append((t, rise, falls))
        t = rise + GAP_BITS * p
    return sorted(ev), win, t - GAP_BITS * p + END_BITS * p


def master(events):
    """The line model: drives CS, SCLK and MOSI from the schedule. Uses only
    rig.cycle and rig.set_ext."""
    st = {"i": 0}

    def model(rig):
        i, c = st["i"], rig.cycle
        while i < len(events) and events[i][0] <= c:
            rig.set_ext(events[i][1], events[i][2])
            i += 1
        st["i"] = i
    return model


def model_edges(trs, clk_hz, sclk_hz=SCLK_HZ, delay=6):
    """The judge's own recording of the same messages: the master as the Rig
    records it (inputs read 0 at reset, events one cycle late) and an ideal
    ADXL345 on MISO that changes `delay` cycles after each SCLK fall of a
    read's data bytes."""
    ev, win, t_end = schedule(trs, clk_hz, sclk_hz)
    sig = {n: [(0, 0)] for n in ("cs", "sclk", "mosi", "miso")}
    name = {CS: "cs", SCLK: "sclk", MOSI: "mosi"}
    for c, pin, v in ev:
        sig[name[pin]].append((c + 1, v))
    for tr, (_, _, falls) in zip(trs, win):
        if tr.read:
            for i, b in enumerate(tr.data):
                for k in range(8):
                    sig["miso"].append((falls[8 + 8 * i + k] + 1 + delay, (b >> (7 - k)) & 1))
    out = {}
    for n, e in sig.items():
        e.sort(key=lambda x: x[0])
        o = []
        for c, v in e:
            if o and o[-1][0] == c:
                o[-1] = (c, v)
            else:
                o.append((c, v))
        out[n] = [x for i, x in enumerate(o) if i == 0 or x[1] != o[i - 1][1]]
    return out, t_end


# ---------------------------------------------------------------- the decode

_TABLES = {}


def tables():
    """The pinned decoder's own name tables (lists.py): registers and the
    warning texts."""
    if not _TABLES:
        ns = {}
        exec(pj.decoder_source("adxl345", "lists.py"), ns)
        _TABLES["registers"] = ns["registers"]
        _TABLES["warnings"] = {t for v in ns["error_messages"].values() for t in v}
    return _TABLES


def reg_name(reg):
    return str(reg) if reg < 0x1D else tables()["registers"][reg][0]


def numeric(reg):
    return reg < 0x1D or 0x32 <= reg <= 0x37 or reg in SCALE


def value_of(reg, texts):
    """The register value the decoder's Data texts state, for the registers
    whose text is a number; None for bit-field registers (checked on the spi
    layer) and -1 when no text states it."""
    if not numeric(reg):
        return None
    for t in texts:
        if reg in SCALE:
            m = re.match(r"^\w+: ([0-9.]+) (g|s)$", t)
            if m:
                v = int(round(float(m.group(1)) / SCALE[reg]))
                return v if abs(float(m.group(1)) - v * SCALE[reg]) < 1e-6 else -1
        elif reg in (0x33, 0x35, 0x37):
            m = re.match(r"^[XYZ]: 0x([0-9A-F]{4})$", t)
            if m:
                return int(m.group(1), 16) >> 8
    for t in texts:
        if re.match(r"^\d+$", t):
            return int(t)
    return -1


def expected(trs):
    out = []
    for tr in trs:
        regs = [tr.addr + i for i in range(len(tr.data))]
        out.append(dict(op="READ" if tr.read else "WRITE", mb=tr.mb, addr=tr.addr,
                        regs=[reg_name(r) for r in regs],
                        values=[v if numeric(r) else None for r, v in zip(regs, tr.data)],
                        mosi=mosi_bytes(tr), miso=list(tr.data) if tr.read else None))
    return out


def decoded(vcd):
    """(transactions, problems): what sigrok's spi + adxl345 read, one dict
    per CS-framed transfer, in the form of expected(); and every warning
    annotation of either layer."""
    anns = pj.decode(vcd, STACK)
    warn = tables()["warnings"]
    problems = [a for a in anns if (a.pd.startswith("spi") and a.row == "Other")
                or (a.pd.startswith("adxl345") and a.text in warn)]
    xfers = [a for a in anns if a.pd.startswith("spi") and a.row == "MOSI transfers" and a.text.strip()]
    misos = {round(a.start): a for a in anns if a.pd.startswith("spi") and a.row == "MISO transfers"}
    regs = [a for a in anns if a.pd.startswith("adxl345") and a.row == "Registers"]
    data = [a for a in anns if a.pd.startswith("adxl345") and a.row == "Data"]
    out = []
    for x in xfers:
        mosi = [int(t, 16) for t in x.text.split()]
        mx = misos.get(round(x.start))
        miso = [int(t, 16) for t in mx.text.split()] if mx else []
        r = sorted((a for a in regs if x.start - 1 <= a.start <= x.end + 1), key=lambda a: a.start)
        d = {"op": None, "mb": None, "addr": None, "regs": [], "values": [], "mosi": mosi,
             "miso": miso[1:]}
        if len(r) >= 3:
            d["op"] = {"READ REG": "READ", "WRITE REG": "WRITE"}.get(r[0].text, r[0].text)
            d["mb"] = {"MULTIPLE BYTES": True, "SINGLE BYTE": False}.get(r[1].text, r[1].text)
            m = re.match(r"^ADDRESS: 0x([0-9A-F]{2})$", r[2].text)
            d["addr"] = int(m.group(1), 16) if m else r[2].text
            for i, a in enumerate(r[3:]):
                d["regs"].append(a.text)
                texts = [b.text for b in data if a.start + 0.5 < b.end <= a.end + 0.5]
                reg = d["addr"] + i if isinstance(d["addr"], int) else -1
                d["values"].append(value_of(reg, texts))
        if d["op"] != "READ":
            d["miso"] = None
        out.append(d)
    return out, problems


def miso_faults(cs, sclk, miso, clk_hz):
    """The timing rule of TASK.md on recorded edge lists: from the first CS
    fall on, while CS is low MISO changes only while SCLK is low, and the
    last change of a low phase comes at least T_SU_NS before SCLK rises."""
    su = math.ceil(T_SU_NS * clk_hz / 1e9)

    def level(edges, c):
        v = edges[0][1]
        for cc, vv in edges:
            if cc > c:
                break
            v = vv
        return v

    first = next((c for (c, v), (_, pv) in zip(cs[1:], cs) if v == 0 and pv == 1), None)
    if first is None:
        return ["CS never falls"]
    rises = [c for (c, v), (_, pv) in zip(sclk[1:], sclk) if v == 1 and pv == 0]
    out = []
    for c, _ in miso[1:]:
        if c < first or level(cs, c) == 1:
            continue
        if level(sclk, c) == 1:
            out.append("MISO changes at cycle %d while CS is low and SCLK is high" % c)
            continue
        r = next((x for x in rises if x > c), None)
        if r is not None and r - c < su:
            out.append("MISO changes at cycle %d, %d cycles before SCLK rises (at least %d)" % (c, r - c, su))
    return out


# ---------------------------------------------------------------- runs

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist: the firmware has not been written yet" % path
    return path


_RUNS = {}


def run_fw(clk_hz, path=None):
    """The firmware on the golden model against the master at SCLK_HZ, with
    every read's bytes queued for thread 0's inbox at the start."""
    key = (clk_hz, path)
    if key not in _RUNS:
        trs = messages()
        rig = pj.Rig(path or fw_file(), clk_hz)
        ev, win, t_end = schedule(trs, clk_hz)
        rig.add(master(ev))
        rig.send(inbox(trs))
        rig.run(cycles=t_end)
        _RUNS[key] = (rig, trs, win)
    return _RUNS[key]


def check_decode(vcd, trs):
    got, problems = decoded(vcd)
    assert not problems, problems[:5]
    exp = expected(trs)
    assert len(got) == len(exp), "%d transfers decoded for %d sent" % (len(got), len(exp))
    for i, (g, e) in enumerate(zip(got, exp)):
        assert g == e, "transaction %d: sent %s, sigrok read %s" % (i, e, g)


def broken_edges(edges, trs, win, offset=1):
    """MISO inverted over the second bit of the first read's first data byte."""
    i = next(k for k, t in enumerate(trs) if t.read)
    f = win[i][2][9] + offset
    p = win[i][2][10] - win[i][2][9]
    return pj.invert(edges, f, f + p)


def timing_lines(report):
    return [ln for ln in report.splitlines() if re.match(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adxl345_fits(clk_hz):
    path = fw_file()
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*(\.equ\s+CLK_HZ\s*,|CLK_HZ\s*=)\s*60000000\b", src, re.M), \
        "adxl345.s must define CLK_HZ as 60000000 with .equ"
    _, _, words = pj.assemble(path, clk_hz, max_words=256)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not timing_lines(report), report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert not timing_lines(p.stdout + p.stderr), p.stdout + p.stderr


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adxl345_decodes(clk_hz, tmp_path):
    rig, trs, _ = run_fw(clk_hz)
    check_decode(rig.vcd(tmp_path / "fw.vcd", PINS), trs)
    assert rig.out[0] == outbox(trs), "outbox %s, MOSI carried %s" % (
        bytes(rig.out[0]).hex(), bytes(outbox(trs)).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adxl345_timing(clk_hz):
    rig, _, _ = run_fw(clk_hz)
    faults = miso_faults(rig.edges(CS), rig.edges(SCLK), rig.edges(MISO), clk_hz)
    assert not faults, faults[:5]


@pj.need_sigrok()
def test_adxl345_broken(tmp_path):
    rig, trs, win = run_fw(pj.CLOCKS[0])
    bad = broken_edges(rig.edges(MISO), trs, win)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"miso": bad}))
    assert got != expected(trs)


@pj.need_sigrok()
def test_adxl345_selfcheck_model(tmp_path):
    trs = messages()
    for clk in pj.CLOCKS:
        h = period(clk, SCLK_HZ) // 2
        su = math.ceil(T_SU_NS * clk / 1e9)
        for delay in (0, 6, h - su):              # MISO at the limits TASK.md gives
            sig, t_end = model_edges(trs, clk, delay=delay)
            assert not miso_faults(sig["cs"], sig["sclk"], sig["miso"], clk)
            check_decode(pj.write_vcd(tmp_path / ("m%d_%d.vcd" % (clk, delay)), clk, sig, t_end), trs)
        for delay in (h - su + 1, h + 2):         # too late: the checker refuses it
            sig, _ = model_edges(trs, clk, delay=delay)
            assert miso_faults(sig["cs"], sig["sclk"], sig["miso"], clk)
    clk = pj.CLOCKS[0]
    sig, t_end = model_edges(trs, clk)
    _, win, _ = schedule(trs, clk)
    sig["miso"] = broken_edges(sig["miso"], trs, win)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, sig, t_end))
    assert got != expected(trs)


def test_adxl345_selfcheck_master():
    """The judge's master keeps the datasheet's timing (KT52.4, KT52.9) and
    the content stays inside the register map (KT52.6)."""
    for clk, sclk in [(c, SCLK_HZ) for c in pj.CLOCKS] + [(c, RTL_SCLK_HZ) for c in pj.CLOCKS]:
        trs = messages()
        ev, win, _ = schedule(trs, clk, sclk)
        p = period(clk, sclk)
        assert clk / p <= 5e6 and 0.4 <= (p // 2) / p <= 0.6
        for (cf, cr, falls), (nf, _, _) in zip(win, win[1:] + [(None, None, None)]):
            assert falls[0] - cf >= 1 and cr - (falls[-1] + p // 2) >= 1
            if nf is not None:
                assert (nf - cr) * 1e9 / clk >= 150
    for tr in messages():
        last = tr.addr + len(tr.data) - 1
        runs = READ_RUNS if tr.read else WRITE_RUNS
        assert any(lo <= tr.addr and last <= hi for lo, hi in runs), tr
        assert tr.mb or len(tr.data) == 1, tr


@pj.need_sigrok()
def test_adxl345_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, trs, _ = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(trs)


RTL_TRS = [Tr(False, False, 0x2D, [0x08], []),           # POWER_CTL: measure
           Tr(True, False, 0x00, [DEVID], [0x00]),         # DEVID
           Tr(True, True, 0x32, list(b"Keyer!"), [0x00] * 6)]   # DATAX0 to DATAZ1


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz): a POWER_CTL write, the
    DEVID read and a burst read of the six data registers, SCLK at
    RTL_SCLK_HZ. The inbox holds the 7 bytes the reads return."""
    clk = clk_hz
    trs = RTL_TRS
    ev, _, t_end = schedule(trs, clk, RTL_SCLK_HZ)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), trs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(trs), models=[master(ev)],
                cycles=t_end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_adxl345_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


class _Recording:
    """A stand-in for a rig that only has a recording (the bench's view):
    the judge's own waveform, optionally sampled the way the AD3 does."""

    def __init__(self, sig, clk_hz, t_end, sample_ns=None):
        if sample_ns:
            step = clk_hz * sample_ns / 1e9
            q = {}
            for n, e in sig.items():
                o = []
                for c, v in e:
                    c = int(math.ceil(c / step) * step)
                    if o and o[-1][0] == c:
                        o[-1] = (c, v)
                    else:
                        o.append((c, v))
                q[n] = [x for i, x in enumerate(o) if i == 0 or x[1] != o[i - 1][1]]
            sig = q
        self.sig, self.clk_hz, self.t_end = sig, clk_hz, t_end

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def vcd(self, path, pins, edges=None, res_ns=None):
        sig = {n: (edges or {}).get(n) or self.sig[n] for n in pins}
        return pj.write_vcd(path, self.clk_hz, sig, self.t_end, res_ns)


@pj.need_sigrok()
def test_adxl345_selfcheck_rtl_check():
    """rtl_case's check on the judge's own waveform at the RTL/bench SCLK, as
    simulated and as a 1 MS/s analyser records it, passes; a broken copy
    fails."""
    for clk in pj.CLOCKS:
        case = rtl_case(clk)
        sig, t_end = model_edges(RTL_TRS, clk, RTL_SCLK_HZ)
        assert case["cycles"] == t_end and case["inbox"] == inbox(RTL_TRS)
        assert len(case["inbox"]) <= 16 and len(outbox(RTL_TRS)) <= 16
        case["check"](_Recording(sig, clk, t_end))
        case["check"](_Recording(sig, clk, t_end, sample_ns=1000))
        _, win, _ = schedule(RTL_TRS, clk, RTL_SCLK_HZ)
        sig["miso"] = broken_edges(sig["miso"], RTL_TRS, win)
        with pytest.raises(AssertionError):
            case["check"](_Recording(sig, clk, t_end))
