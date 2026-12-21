"""Judge for T2-54, ds2408: Keyer as a Maxim DS2408 (1-Wire 8-channel
addressable switch, family code 0x29) answering a 1-Wire master that this
judge models on the line. Task sheet: TASK.md (T2-54); facts: KT54.n.

The firmware is the slave. The judge's master (AN126's standard-speed
timing, KT54.18) issues, per transaction, a reset, a ROM function (Skip ROM
0xCC, Read ROM 0x33 or Match ROM 0x55) and the Channel-Access Read 0xF5,
then reads n PIO samples (n = 1 to 8). The firmware answers the reset with
a presence pulse, sends its ROM (family 0x29, the host's six serial bytes,
the CRC-8 it computes) for Read ROM, compares it for Match ROM, and sends
the host's samples. One transaction matches another ROM: the device must
stay silent (the master reads 0xFF) and keep its samples for the next.

Recording: uio4 (pin 4), the 1-Wire line, open drain with the pull-up.
Decoded by sigrok's onewire_link -> onewire_network -> ds2408 at the pinned
commit; ds2408's and onewire_network's annotations must equal what was sent,
with no warning or error annotation on any layer.
"""

import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ds2408.s"
OWR = 4                     # uio4: the 1-Wire line (bench set, F-007)
PINS = {"owr": OWR}
FAMILY = 0x29               # KT54.1
RTL_CLK_HZ = 8_000_000      # nightly RTL run (F-005); the wire timing stays real
STACK = ["onewire_link:owr=owr", "onewire_network", "ds2408"]

# The master's timing in ns (AN126 Table 2, KT54.18; reset per KT54.10/15).
T_START = 1_000_000         # first reset falls 1 ms after the run starts
T_RSTL = 680_000            # reset low (DS2408 tRSTL 660..720 at any VPUP)
T_RSTH = 500_000            # release to first slot (decoder and KT54.15: >= 480)
T_PRES_SAMPLE = 70_000      # master samples presence (AN126 I, tMSP)
T_SLOT = 70_000             # every time slot, fall to fall
T_W1L = 6_000               # write-1 low (AN126 A)
T_W0L = 60_000              # write-0 low (AN126 C)
T_RL = 6_000                # read low (AN126 A)
T_MSR = 15_000              # master samples a read (AN126 A + E)
T_GAP = 100_000             # idle after a transaction's last slot
T_TAIL = 200_000            # idle after the last transaction, then the run ends

# What the judge asks of the device (TASK.md), in ns.
PDH = (15_000, 60_000)      # presence starts after the master's release, upper bound excluded
                            # (KT54.11; the decoder reads no presence at exactly 60 us, KT54.20)
PDL = (60_000, 240_000)     # presence length (KT54.11)
SPD = (15_000, 60_000)      # read-0: line released this long after the master's fall (KT54.13)
TOL = 3                     # cycles of slack on the master's own edges

ROM_NAMES = {0xCC: "Skip ROM", 0x33: "Read ROM", 0x55: "Match ROM"}


# ---------------------------------------------------------------- protocol

def crc8(data):
    """The 1-Wire CRC-8 (X8 + X5 + X4 + 1, register cleared, least
    significant bit first; KT54.3)."""
    crc = 0
    for b in data:
        for i in range(8):
            mix = (crc ^ (b >> i)) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
    return crc


def rom_bytes(serial):
    body = [FAMILY] + list(serial)
    return body + [crc8(body)]


def rom_int(rom):
    return int.from_bytes(bytes(rom), "little")


def bits(byte):
    return [(byte >> i) & 1 for i in range(8)]      # least significant first (KT54.6)


def scenario(seed, count=5):
    """(serial, transactions). The transactions are, in order: Skip ROM,
    Read ROM, Match ROM, Match ROM of another device, Match ROM; each with
    1 to 8 random PIO samples."""
    rng = random.Random(seed)
    serial = [rng.randrange(256) for _ in range(6)]
    other = list(serial)
    other[rng.randrange(6)] ^= 1 << rng.randrange(8)
    kinds = ["skip", "read", "match", "other", "match"][:count]
    trs = []
    for k in kinds:
        n = rng.randrange(1, 9)
        trs.append(dict(kind=k, rom=rom_bytes(other if k == "other" else serial),
                        samples=[0xFF] * n if k == "other" else [rng.randrange(256) for _ in range(n)]))
    return serial, trs


def host_bytes(serial, trs):
    """Thread 0's inbox: the six serial bytes, then [n, samples] for each
    Channel-Access Read addressed to the device."""
    out = list(serial)
    for t in trs:
        if t["kind"] != "other":
            out += [len(t["samples"])] + t["samples"]
    return out


def plan(trs):
    """The master's time slots: [(kind, start_ns, bit)], kind 'R' reset,
    'W' write (bit), 'r' read (bit the device should send); and the end of
    the run in ns."""
    slots = []
    t = T_START

    def write(byte):
        nonlocal t
        for b in bits(byte):
            slots.append(("W", t, b))
            t += T_SLOT

    def read(byte):
        nonlocal t
        for b in bits(byte):
            slots.append(("r", t, b))
            t += T_SLOT

    for tr in trs:
        slots.append(("R", t, None))
        t += T_RSTL + T_RSTH
        if tr["kind"] == "skip":
            write(0xCC)
        elif tr["kind"] == "read":
            write(0x33)
            for b in tr["rom"]:
                read(b)
        else:
            write(0x55)
            for b in tr["rom"]:
                write(b)
        write(0xF5)
        for s in tr["samples"]:
            read(s)
        t += T_GAP
    return slots, t + T_TAIL - T_GAP


def master_lows(slots):
    """[(start_ns, end_ns)] the master holds the line low."""
    low = {"R": T_RSTL, "r": T_RL}
    return [(t, t + (low.get(k) or (T_W1L if b else T_W0L))) for k, t, b in slots]


def master_model(slots):
    """The judge's 1-Wire master as a line model (Rig interface: rig.cycle,
    rig.cycles, rig.set_ext). It pulls the line low on its own schedule;
    the device's answers are read from the recording by sigrok."""
    st = {"ev": None, "i": 0}

    def model(rig):
        if st["ev"] is None:
            ev = []
            for a, b in master_lows(slots):
                ev += [(rig.cycles(a), 0), (rig.cycles(b), 1)]
            st["ev"] = ev
        ev = st["ev"]
        while st["i"] < len(ev) and ev[st["i"]][0] <= rig.cycle:
            rig.set_ext(OWR, ev[st["i"]][1])
            st["i"] += 1
    return model


def expected(trs):
    """(ds2408 texts, onewire_network texts) the decoders should show."""
    dev, net = [], []
    for tr in trs:
        dev.append("Reset/presence: true")
        net.append("Reset/presence: true")
        cmd = {"skip": 0xCC, "read": 0x33}.get(tr["kind"], 0x55)
        net.append("ROM command: 0x%02x '%s'" % (cmd, ROM_NAMES[cmd]))
        if tr["kind"] != "skip":
            r = rom_int(tr["rom"])
            net.append("ROM: 0x%016x" % r)
            dev.append("ROM: 0x%016x (family code 0x%02x)" % (r, r & 0xFF))
        dev.append("Channel Access Read (0xf5)")
        net.append("Data: 0xf5")
        # the pinned ds2408 decoder annotates no text for the first byte
        # after F5h (KT54.21); onewire_network shows every byte
        dev += ["PIO sample: 0x%02x" % s for s in tr["samples"][1:]]
        net += ["Data: 0x%02x" % s for s in tr["samples"]]
    return dev, net


BAD = re.compile(r"rror|Erroneous|nrecognized|false|Fail|Invalid|too (short|long|early)|not long enough")


def decoded(vcd):
    """(ds2408 texts, onewire_network texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or BAD.search(a.text)]
    return pj.texts(anns, pd="ds2408"), pj.texts(anns, pd="onewire_network"), problems


def verdict(vcd, trs):
    """A list of failures (empty when the recording decodes to trs)."""
    dev, net, problems = decoded(vcd)
    want_dev, want_net = expected(trs)
    out = []
    if problems:
        out.append("warning or error annotations: %s" % [(round(a.start / 1000, 1), a.row, a.text)
                                                         for a in problems[:6]])
    for name, got, want in (("ds2408", dev, want_dev), ("onewire_network", net, want_net)):
        if got != want:
            i = next((k for k in range(min(len(got), len(want))) if got[k] != want[k]), min(len(got), len(want)))
            out.append("%s: %d annotations, %d expected; first difference at %d: got %r, expected %r"
                       % (name, len(got), len(want), i, got[i] if i < len(got) else None,
                          want[i] if i < len(want) else None))
    return out


# ---------------------------------------------------------------- timing

def wire_problems(edges, slots, clk_hz, t_end_ns):
    """The device's timing on the line that the decoder does not check (or
    checks more loosely), from the edges and the master's own schedule:
    the line is high from cycle 0 to the first reset; in a write slot and
    during the reset's low only the master's edges appear; a presence pulse
    starts PDH after the master's release and lasts PDL; in a read slot the
    line rises at the master's release (a 1) or SPD after the master's fall
    (a 0), with no other edge."""
    c = lambda ns: int(round(ns * clk_hz / 1e9))      # noqa: E731
    us = lambda cyc: cyc * 1e6 / clk_hz               # noqa: E731
    out = []
    if edges[0][1] != 1:
        out.append("the line is low at cycle 0; it must idle high (released) from reset")
    e = edges[1:]
    starts = [c(t) for _, t, _ in slots] + [c(t_end_ns) + 10 * TOL]
    pre = [x for x in e if x[0] < starts[0] - TOL]
    if pre:
        out.append("the line moved before the master's first reset (at %.2f us): %s"
                   % (us(starts[0]), [(round(us(a), 2), v) for a, v in pre[:4]]))
    for k, (kind, t, bit) in enumerate(slots):
        f = starts[k]
        w = [x for x in e if f - TOL <= x[0] < starts[k + 1] - TOL]
        where = "%s slot at %.2f us" % ({"R": "reset", "W": "write", "r": "read"}[kind], us(f))
        if not w or abs(w[0][0] - f) > TOL or w[0][1] != 0:
            out.append("%s: the line does not fall with the master (edges %s)"
                       % (where, [(round(us(a), 2), v) for a, v in w[:4]]))
            continue
        if kind == "W":
            rel = f + c(T_W1L if bit else T_W0L)
            if len(w) != 2 or abs(w[1][0] - rel) > TOL:
                out.append("%s: the line should rise at the master's release (+%.1f us) and not move "
                           "again; edges %s" % (where, us(rel - f), [(round(us(a - f), 2), v) for a, v in w[:5]]))
        elif kind == "r":
            if len(w) != 2:
                out.append("%s: %d edges; a read slot has the master's fall and one rise (did the device pull "
                           "low after the master released?) %s" % (where, len(w),
                                                                   [(round(us(a - f), 2), v) for a, v in w[:5]]))
                continue
            d = w[1][0] - f
            if abs(d - c(T_RL)) <= TOL:
                continue                                   # a 1: the device left the line alone
            if not c(SPD[0]) <= d <= c(SPD[1]):
                out.append("%s: a 0 held the line low for %.2f us after the master's fall; %d to %d us "
                           "(tSPD, KT54.13)" % (where, us(d), SPD[0] // 1000, SPD[1] // 1000))
        else:
            rel = f + c(T_RSTL)
            if len(w) < 2 or abs(w[1][0] - rel) > TOL:
                out.append("%s: the line should rise when the master releases the reset (+%.1f us); "
                           "edges %s" % (where, us(rel - f), [(round(us(a - f), 2), v) for a, v in w[:5]]))
                continue
            if len(w) != 4:
                out.append("%s: %s after the release; a presence pulse is one fall and one rise (edges %s)"
                           % (where, "no presence pulse" if len(w) == 2 else "%d edges" % (len(w) - 2),
                              [(round(us(a - w[1][0]), 2), v) for a, v in w[1:6]]))
                continue
            p, q = w[2][0] - w[1][0], w[3][0] - w[2][0]
            if not c(PDH[0]) <= p < c(PDH[1]):
                out.append("%s: presence starts %.2f us after the master's release; at least %d and less "
                           "than %d us (tPDH, KT54.11, KT54.20)"
                           % (where, us(p), PDH[0] // 1000, PDH[1] // 1000))
            if not c(PDL[0]) <= q <= c(PDL[1]):
                out.append("%s: presence lasts %.2f us; %d to %d us (tPDL, KT54.11)"
                           % (where, us(q), PDL[0] // 1000, PDL[1] // 1000))
    return out


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(slots, clk_hz, t_end_ns, hold=30_000, pdh=30_000, pdl=120_000):
    """The line as a correct device and the judge's master make it: the
    master's lows, presence `pdh` after each reset release for `pdl`, and
    each read 0 held `hold` from the master's fall."""
    lows = master_lows(slots)
    for kind, t, b in slots:
        if kind == "R":
            lows.append((t + T_RSTL + pdh, t + T_RSTL + pdh + pdl))
        elif kind == "r" and b == 0:
            lows.append((t, t + hold))
    c = lambda ns: int(round(ns * clk_hz / 1e9))      # noqa: E731
    ev = sorted((c(a), c(b)) for a, b in lows)
    merged = []
    for a, b in ev:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    edges = [(0, 1)]
    for a, b in merged:
        edges += [(a, 0), (b, 1)]
    return edges, c(t_end_ns)


# ---------------------------------------------------------------- running the firmware

def fw_file(path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), ("%s not found: the firmware %s is handed in through KEYER_FW_DIR or fw/"
                                  % (path, FW))
    return path


def run(clk_hz, seed, path=None, count=5):
    serial, trs = scenario(seed, count)
    slots, t_end = plan(trs)
    rig = pj.Rig(fw_file(path), clk_hz)
    rig.send(host_bytes(serial, trs))
    rig.add(master_model(slots))
    rig.run(cycles=rig.cycles(t_end))
    return rig, trs, slots, t_end


@functools.lru_cache(maxsize=None)
def run_cached(clk_hz):
    return run(clk_hz, seed={60_000_000: 54, 50_000_000: 540}[clk_hz])


BANNED = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def timing_report(path, clk_hz=None):
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

def test_ds2408_fits():
    """60 and 50 MHz (and the file's own CLK_HZ): at most 256 words;
    --check-timing passes with no LATE, UNBOUNDED or LIMIT line, waived or
    not (waived WAITS lines are allowed)."""
    path = fw_file()
    src = open(path).read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), ".equ CLK_HZ, 60000000 missing"
    for clk in (None,) + pj.CLOCKS:
        _, _, words = pj.assemble(path, clk or pj.CLOCKS[0])
        assert words <= 256, "%d words at %s" % (words, clk)
        ok, report = timing_report(path, clk)
        assert ok, report
        bad = BANNED.findall(report)
        assert not bad, "--check-timing at %s shows %s lines (not allowed, even waived):\n%s" % (clk, bad, report)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds2408_decodes(clk_hz, tmp_path):
    rig, trs, slots, t_end = run_cached(clk_hz)
    fails = verdict(rig.vcd(tmp_path / "owr.vcd", PINS), trs)
    assert not fails, "\n".join(fails)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds2408_timing(clk_hz):
    rig, trs, slots, t_end = run_cached(clk_hz)
    probs = wire_problems(rig.edges(OWR), slots, clk_hz, t_end)
    assert not probs, "\n".join(probs[:10])


@pj.need_sigrok()
def test_ds2408_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, trs, slots, t_end = run_cached(clk)
    f = next(t for k, t, _ in slots if k == "r")              # the first read slot (a ROM bit)
    e = rig.edges(OWR)
    broken = pj.invert(e, rig.cycles(f + 20_000), rig.cycles(f + 40_000))
    fails = verdict(rig.vcd(tmp_path / "b.vcd", PINS, edges={"owr": broken}), trs)
    assert fails, "an edited recording still decodes to the same content"


@pj.need_sigrok()
def test_ds2408_selfcheck_model(tmp_path):
    for clk, seed in ((pj.CLOCKS[0], 54), (pj.CLOCKS[1], 540)):
        _, trs = scenario(seed)
        slots, t_end = plan(trs)
        edges, c_end = model_edges(slots, clk, t_end)
        vcd = pj.write_vcd(tmp_path / ("m%d.vcd" % clk), clk, {"owr": edges}, c_end)
        assert verdict(vcd, trs) == []
        assert wire_problems(edges, slots, clk, t_end) == []
    # the AN27 vector (KT54.5)
    assert crc8([0x02, 0x1C, 0xB8, 0x01, 0x00, 0x00, 0x00]) == 0xA2
    # a broken copy fails the decode
    f = next(t for k, t, _ in slots if k == "r")
    broken = pj.invert(edges, round(f * clk / 1e9) + 20 * clk // 10**6, round(f * clk / 1e9) + 40 * clk // 10**6)
    assert verdict(pj.write_vcd(tmp_path / "mb.vcd", clk, {"owr": broken}, c_end), trs)
    # a read 0 held 65 us decodes the same but fails the timing (tSPD <= 60 us)
    long_edges, _ = model_edges(slots, clk, t_end, hold=65_000)
    assert verdict(pj.write_vcd(tmp_path / "ml.vcd", clk, {"owr": long_edges}, c_end), trs) == []
    assert wire_problems(long_edges, slots, clk, t_end)
    # a late presence (70 us after the release) fails the decode
    late, _ = model_edges(slots, clk, t_end, pdh=70_000)
    assert verdict(pj.write_vcd(tmp_path / "mp.vcd", clk, {"owr": late}, c_end), trs)


@pj.need_sigrok()
def test_ds2408_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, trs, slots, t_end = run(pj.CLOCKS[0], 54, str(null), count=2)
    assert verdict(rig.vcd(tmp_path / "n.vcd", PINS), trs)
    assert wire_problems(rig.edges(OWR), slots, pj.CLOCKS[0], t_end)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench (tools/bench_catalogue.py): one Read ROM transaction with three
    PIO samples. The case needs the judge's master on the wire (`models`),
    so the bench, which cannot run a model, refuses it; at 250 kHz the
    device could not answer a read slot within the master's 6 us anyway,
    so the clock stays as given."""
    clk = int(clk_hz)
    serial = [0x4B, 0x65, 0x79, 0x65, 0x72, 0x54]
    trs = [dict(kind="read", rom=rom_bytes(serial), samples=[0x3C, 0xA5, 0x0F])]
    slots, t_end = plan(trs)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            fails = verdict(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), trs)
        assert not fails, "\n".join(fails)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(serial, trs), models=[master_model(slots)],
                cycles=int(round(t_end * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ds2408_rtl_case():
    """rtl_case() on the golden model at RTL_CLK_HZ, the way
    test/test_catalogue.py runs it (inbox filled before the run)."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
