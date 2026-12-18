"""Hidden judge, catalogue tier 2, T2-43: nrf905 (Nordic Semiconductor
nRF905 433/868/915 MHz transceiver, its SPI configuration interface).

Keyer is the host MCU, the SPI master (mode 0, MSB first, CSN active low)
of an nRF905 that this judge models on MISO. For each host message
[n, b1..bn] the firmware runs three instructions, each in its own CSN-low
transaction:

    W_CONFIG 0x03, n, n      RX_PW = TX_PW = n (configuration bytes 3, 4)
    W_TX_PAYLOAD 0x20, b1..bn
    R_RX_PAYLOAD 0x24, then n bytes clocked in from MISO

and puts the status byte the chip shifted out during R_RX_PAYLOAD,
followed by the n RX payload bytes, in thread 0's outbox. The recording
is decoded by sigrok's `spi` with `nrf905` stacked on it (pinned commit
71f4514); facts in facts.md (KT43.n).

Pins (bench set, F-007): SCK uo5, MOSI uo6, CSN uo7, MISO ui3.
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

FW = "nrf905.s"
SCK, MOSI, CSN = 21, 22, 23          # uo5, uo6, uo7
MISO = 11                            # ui3
PINS = {"sck": SCK, "mosi": MOSI, "csn": CSN, "miso": MISO}
RTL_CLK_HZ = 8_000_000               # the nightly RTL run (F-005: wire timing stays real)

SCK_HZ = 100_000                     # nominal; KT43.7 allows DC to 10 MHz
HALF_NS = 1e9 / SCK_HZ / 2           # 5 us
MIN_NS = 4000.0                      # SCK high/low, CSN-to-SCK, SCK-to-CSN, CSN high (KT43.7; bench)
SETUP_NS = 2000.0                    # MOSI stable before an SCK rise (KT43.7 Tdc; bench)
T_OUT_NS = 45.0                      # Tcsd, Tcd: MISO valid at most 45 ns after CSN or SCK falls
BYTE_BUDGET_NS = 200_000.0           # run length: 1 ms + 200 us per SPI byte
START_BUDGET_NS = 1_000_000.0
IDLE_END_NS = 100_000.0              # a run ends early: outbox complete and CSN high this long

WC, WTP, RRP = 0x00, 0x20, 0x24      # KT43.1
STATUSES = (0xA0, 0x20, 0x80, 0x00, 0xA0)   # AM bit 7, DR bit 5 (KT43.4)

SPI = ("spi:clk=sck:miso=miso:mosi=mosi:cs=csn:cpol=0:cpha=0:bitorder=msb-first"
       ":wordsize=8:cs_polarity=active-low")


class Msg:
    def __init__(self, tx, status, rx):
        self.tx, self.status, self.rx = bytes(tx), status, bytes(rx)

    @property
    def n(self):
        return len(self.tx)

    def host(self):
        return [self.n] + list(self.tx)

    def outbox(self):
        return [self.status] + list(self.rx)

    def transactions(self):
        """[(mosi bytes, miso bytes)] of the three instructions."""
        n = self.n
        return [([WC | 3, n, n], [0, 0, 0]),
                ([WTP] + list(self.tx), [0] * (n + 1)),
                ([RRP] + [0] * n, [self.status] + list(self.rx))]


def messages():
    rng = random.Random(43)
    lens = [rng.randrange(1, 9) for _ in range(4)] + [32]
    return [Msg(bytes(rng.randrange(256) for _ in range(n)), STATUSES[k],
                bytes(rng.randrange(256) for _ in range(n)))
            for k, n in enumerate(lens)]


def spi_bytes(msgs):
    return sum(5 + 2 * m.n for m in msgs)


def budget_cycles(msgs, clk_hz):
    return int(round((START_BUDGET_NS + BYTE_BUDGET_NS * spi_bytes(msgs)) * clk_hz / 1e9))


# ---------------------------------------------------------------- the chip

class Nrf905:
    """The nRF905's SPI side as a line model on the Rig interface: the
    status byte on MISO from CSN's fall (KT43.3), one bit per SCK fall,
    MSB first, each change T_OUT_NS after the edge (KT43.7), MISO 0
    while CSN is high. Status is 0 until a W_TX_PAYLOAD transaction ends;
    the peer's answer (the message's status and RX payload) is then
    loaded, and the end of an R_RX_PAYLOAD sets the status back to 0
    (AM and DR low once the payload is read, KT43.10)."""

    def __init__(self, msgs):
        self.answers = [(m.status, list(m.rx)) for m in msgs]
        self.status, self.rx = 0, []
        self.k = 0
        self.prev = None
        self.active = False
        self.bits = 0
        self.shift = 0
        self.got = []
        self.out = 0
        self.pending = []              # (cycle, level) for MISO

    def _drive(self, rig, v):
        self.pending.append((rig.cycle + rig.cycles(T_OUT_NS), v))

    def _next_out(self):
        i = len(self.got)              # bytes already complete
        if i == 0:
            return self.status
        if self.got[0] == RRP:
            return self.rx[i - 1] if i - 1 < len(self.rx) else 0
        return 0

    def __call__(self, rig):
        csn, sck = rig.level(CSN), rig.level(SCK)
        if self.prev is None:
            self.prev = (csn, sck)
        pcsn, psck = self.prev
        self.prev = (csn, sck)
        if pcsn == 1 and csn == 0:
            self.active, self.bits, self.shift, self.got = True, 0, 0, []
            self.out = self._next_out()
            self._drive(rig, (self.out >> 7) & 1)
        elif pcsn == 0 and csn == 1 and self.active:
            self.active = False
            self._drive(rig, 0)
            if self.got and self.got[0] == WTP and len(self.got) > 1 and self.k < len(self.answers):
                self.status, self.rx = self.answers[self.k]
                self.k += 1
            elif self.got and self.got[0] == RRP and len(self.got) > 1:
                self.status = 0
        elif self.active and psck == 0 and sck == 1:
            self.shift = ((self.shift << 1) | rig.level(MOSI)) & 0xFF
            self.bits += 1
            if self.bits % 8 == 0:
                self.got.append(self.shift)
        elif self.active and psck == 1 and sck == 0:
            if self.bits % 8 == 0:
                self.out = self._next_out()
            self._drive(rig, (self.out >> (7 - self.bits % 8)) & 1)
        while self.pending and self.pending[0][0] <= rig.cycle:
            rig.set_ext(MISO, self.pending.pop(0)[1])


# ---------------------------------------------------------------- expected

def stat_text(s):
    return "STAT = AM = %d | DR = %d" % ((s >> 7) & 1, (s >> 5) & 1)


def expected_anns(msgs):
    """[(row, text)] that nrf905 shows for the messages, in order."""
    out = []
    for m in msgs:
        out += [("Commands", "CMD: W_CONFIG (WC)"), ("Registers", stat_text(0)),
                ("Registers", "CFG_REG[0x3] -> RW_PW (RX payload width) = %d" % m.n),
                ("Registers", "CFG_REG[0x4] -> TX_PW (TX payload width) = %d" % m.n),
                ("Commands", "CMD: W_TX_PAYLOAD (WTP)"), ("Registers", stat_text(0)),
                ("Transmitted data", "Write TX payload.: " + "".join("%02X " % b for b in m.tx)),
                ("Commands", "CMD: R_RX_PAYLOAD (RRP)"), ("Registers", stat_text(m.status)),
                ("Received data", "Read RX payload: " + "".join("%02X " % b for b in m.rx))]
    return out


def decoded(vcd):
    """([(row, text)] of nrf905, problems): the stacked decoder's
    annotations in time order, and any warning or error annotation of
    either layer."""
    anns = pj.decode(vcd, [SPI, "nrf905"], ann="nrf905,spi=warning")
    problems = [a for a in anns if "arning" in a.row or a.row == "Other" or "rror" in a.text
                or "Invalid" in a.text or "deasserted" in a.text]
    got = [(a.row, a.text) for a in anns if a.pd.startswith("nrf905") and a.row != "Warnings"]
    return got, problems


def assert_decodes(vcd, msgs):
    got, problems = decoded(vcd)
    assert not problems, problems[:5]
    want = expected_anns(msgs)
    for i, (g, w) in enumerate(zip(got, want)):
        assert g == w, "annotation %d: sigrok shows %r, expected %r" % (i, g, w)
    assert len(got) == len(want), "sigrok shows %d nrf905 annotations, expected %d (first extra/missing: %r)" % (
        len(got), len(want), (got[len(want):] or want[len(got):])[:2])


# ---------------------------------------------------------------- timing

def level_at(edges, c):
    """The level after every edge at or before cycle c."""
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(sig, clk_hz, nbytes=None):
    """What the waveform {sck, mosi, csn: [(cycle, level)]} breaks of the
    sheet's timing rules; `nbytes`, when given, is the number of bytes each
    transaction must carry."""
    ns = lambda c: c * 1e9 / clk_hz
    eps = 1e-6
    sck = sig["sck"]
    csn = sig["csn"]
    mosi = sig["mosi"]
    bad = []
    if sck[0][1] != 0:
        bad.append("SCK is not low at the start")
    rises_csn = [c for c, v in csn[1:] if v == 1]
    first_rise = rises_csn[0] if rises_csn else None
    # transactions: CSN low periods that start with a fall after the first rise
    txns = []
    for (c0, v0), nxt in zip(csn, csn[1:] + [(None, None)]):
        if v0 == 0 and c0 > 0:
            txns.append((c0, nxt[0]))
    sck_edges = [(c, v) for c, v in sck[1:]]
    for c, v in sck_edges:
        if first_rise is None or c < first_rise:
            bad.append("SCK edge at cycle %d before CSN first rose" % c)
            continue
        if level_at(csn, c) != 0 or not any(t0 < c and (t1 is None or c < t1) for t0, t1 in txns):
            bad.append("SCK edge at cycle %d while CSN is high or changing" % c)
    for c, v in csn[1:]:
        if level_at(sck, c) != 0:
            bad.append("CSN changes at cycle %d while SCK is high" % c)
    for i, (t0, t1) in enumerate(txns):
        inside = [(c, v) for c, v in sck_edges if t0 < c and (t1 is None or c < t1)]
        rises = [c for c, v in inside if v == 1]
        if t1 is None:
            bad.append("transaction %d (CSN fell at cycle %d) never ends" % (i, t0))
            continue
        if not inside:
            bad.append("transaction %d (cycle %d) has no SCK pulse" % (i, t0))
            continue
        if ns(inside[0][0] - t0) < MIN_NS - eps:
            bad.append("transaction %d: CSN fall to first SCK rise %.0f ns" % (i, ns(inside[0][0] - t0)))
        if ns(t1 - inside[-1][0]) < MIN_NS - eps:
            bad.append("transaction %d: last SCK fall to CSN rise %.0f ns" % (i, ns(t1 - inside[-1][0])))
        for (a, _), (b, vb) in zip(inside, inside[1:]):
            if ns(b - a) < MIN_NS - eps:
                bad.append("transaction %d: SCK %s for %.0f ns at cycle %d" % (i, "low" if vb else "high", ns(b - a), a))
        if len(rises) % 8:
            bad.append("transaction %d: %d SCK pulses, not whole bytes" % (i, len(rises)))
        if nbytes is not None and i < len(nbytes) and len(rises) != 8 * nbytes[i]:
            bad.append("transaction %d: %d SCK pulses, expected %d" % (i, len(rises), 8 * nbytes[i]))
    if nbytes is not None and len(txns) != len(nbytes):
        bad.append("%d transactions, expected %d" % (len(txns), len(nbytes)))
    for c0, (t0, _) in zip([first_rise] + [t1 for _, t1 in txns], txns):
        if c0 is not None and ns(t0 - c0) < MIN_NS - eps:
            bad.append("CSN high for %.0f ns before the fall at cycle %d" % (ns(t0 - c0), t0))
    sck_rises = [c for c, v in sck_edges if v == 1]
    for c, v in mosi[1:]:
        if level_at(sck, c) != 0:
            bad.append("MOSI changes at cycle %d while SCK is high" % c)
            continue
        nxt = next((r for r in sck_rises if r > c), None)
        if nxt is not None and ns(nxt - c) < SETUP_NS - eps:
            bad.append("MOSI changes %.0f ns before the SCK rise at cycle %d" % (ns(nxt - c), nxt))
    return bad


def nbytes_of(msgs):
    return [len(t[0]) for m in msgs for t in m.transactions()]


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, clk_hz, half_ns=HALF_NS, setup_ns=None):
    """The judge's own waveform: CSN raised at cycle 2, every phase (SCK
    high, SCK low, CSN to SCK, SCK to CSN, CSN high) `half_ns` long, MOSI
    changing at the SCK fall or, with `setup_ns`, that long before the
    rise; MISO as the model drives it."""
    h = int(round(half_ns * clk_hz / 1e9))
    s = h if setup_ns is None else int(round(setup_ns * clk_hz / 1e9))
    d = int(round(T_OUT_NS * clk_hz / 1e9))
    sig = {"csn": [(0, 0)], "sck": [(0, 0)], "mosi": [(0, 0)], "miso": [(0, 0)]}

    def put(name, c, v):
        e = sig[name]
        if e[-1][0] == c:
            e[-1] = (c, v)
            if len(e) > 1 and e[-2][1] == v:
                e.pop()
        elif e[-1][1] != v:
            e.append((c, v))

    t = 2
    put("csn", t, 1)
    t += h
    for m in msgs:
        for mo, mi in m.transactions():
            put("csn", t, 0)
            for bo, bi in zip(mo, mi):
                for k in range(7, -1, -1):
                    put("mosi", t + h - s, (bo >> k) & 1)
                    put("miso", t + d, (bi >> k) & 1)
                    t += h
                    put("sck", t, 1)
                    t += h
                    put("sck", t, 0)
            put("miso", t + d, 0)          # the byte after the last: 0 (KT43.3 model)
            t += h
            put("csn", t, 1)
            put("miso", t + d, 0)
            t += h
    return sig, t + 4 * h


# ---------------------------------------------------------------- running the firmware

def run(path, clk_hz, msgs, host_gap=pj.HOST_GAP):
    rig = pj.Rig(path, clk_hz, host_gap=host_gap)
    rig.add(Nrf905(msgs))
    for m in msgs:
        rig.send(m.host())
    want = sum(len(m.outbox()) for m in msgs)
    state = {"high_since": None}

    def done(r):
        if len(r.out[0]) < want or r.level(CSN) != 1:
            state["high_since"] = None
            return False
        if state["high_since"] is None:
            state["high_since"] = r.cycle
        return r.cycle - state["high_since"] >= r.cycles(IDLE_END_NS)

    rig.run(until=done, limit=budget_cycles(msgs, clk_hz))
    return rig


@functools.lru_cache(maxsize=None)
def fw_run(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware under test is missing" % path)
    return run(path, clk_hz, messages())


def recording(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


# ---------------------------------------------------------------- tests

TIMING_FAULT = ("LATE", "UNBOUNDED", "LIMIT")


def timing_report(path, clk_hz=None):
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz is not None:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_nrf905_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet" % path
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), \
        "nrf905.s must say `.equ CLK_HZ, 60000000`"
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256
    ok, report = timing_report(path, clk_hz)
    assert ok, report
    bad = [l for l in report.splitlines() if l.strip().split(" ")[0] in TIMING_FAULT]
    assert not bad, "check-timing lines the CI refuses (even waived):\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf905_decodes(clk_hz, tmp_path):
    msgs = messages()
    rig = fw_run(clk_hz)
    assert rig.out[0] == [b for m in msgs for b in m.outbox()], \
        "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(b for m in msgs for b in m.outbox()).hex())
    assert_decodes(rig.vcd(tmp_path / "nrf905.vcd", PINS), msgs)


def test_nrf905_timing():
    msgs = messages()
    rig = fw_run(pj.CLOCKS[0])
    assert rig.out[0] == [b for m in msgs for b in m.outbox()], \
        "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(b for m in msgs for b in m.outbox()).hex())
    bad = timing_problems(recording(rig), rig.clk_hz, nbytes_of(msgs))
    assert not bad, "%d timing faults: %s" % (len(bad), bad[:8])


def first_payload_bit(sig):
    """Cycle of the first SCK rise of the first W_TX_PAYLOAD's data (the
    ninth rise of the second transaction) and of the first R_RX_PAYLOAD
    data bit (the ninth rise of the third)."""
    falls = [c for c, v in sig["csn"][1:] if v == 0]
    rises = [c for c, v in sig["sck"][1:] if v == 1]
    wtp = [c for c in rises if c > falls[1]][8]
    rrp = [c for c in rises if c > falls[2]][8]
    return wtp, rrp


def broken_copies(sig, clk_hz):
    """Two edited recordings: MOSI inverted around the first TX payload
    bit, MISO inverted around the first RX payload bit."""
    w = int(round(1000 * clk_hz / 1e9))
    wtp, rrp = first_payload_bit(sig)
    a = dict(sig, mosi=pj.invert(sig["mosi"], wtp - w, wtp + w))
    b = dict(sig, miso=pj.invert(sig["miso"], rrp - w, rrp + w))
    return a, b


@pj.need_sigrok()
def test_nrf905_broken(tmp_path):
    msgs = messages()
    rig = fw_run(pj.CLOCKS[0])
    for i, edited in enumerate(broken_copies(recording(rig), rig.clk_hz)):
        got, _ = decoded(rig.vcd(tmp_path / ("b%d.vcd" % i), PINS, edges=edited))
        assert got != expected_anns(msgs), "broken copy %d still decodes to the messages" % i


@pj.need_sigrok()
def test_nrf905_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    sig, t_end = model_edges(msgs, clk)
    assert_decodes(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), msgs)
    assert not timing_problems(sig, clk, nbytes_of(msgs))
    for i, edited in enumerate(broken_copies(sig, clk)):
        got, _ = decoded(pj.write_vcd(tmp_path / ("mb%d.vcd" % i), clk, edited, t_end))
        assert got != expected_anns(msgs)
    # the timing check bites: a short SCK high time, MOSI moving at a rise
    wtp, _ = first_payload_bit(sig)
    short = dict(sig, sck=[(c - 120 if c == wtp else c, v) for c, v in sig["sck"]])
    assert timing_problems(short, clk, nbytes_of(msgs))
    late = dict(sig, mosi=pj.invert(sig["mosi"], wtp, wtp + 600))
    assert timing_problems(late, clk, nbytes_of(msgs))


def test_nrf905_selfcheck_chip_model():
    """The line model answers the judge's own waveform as model_edges
    draws MISO (no firmware: the pins are replayed into a stand-in rig)."""
    clk = pj.CLOCKS[0]
    msgs = messages()[:2]
    sig, t_end = model_edges(msgs, clk)

    class Replay:
        def __init__(self):
            self.cycle, self.ext = 0, {}
            self.clk_hz = clk

        def cycles(self, ns):
            return int(round(ns * clk / 1e9))

        def level(self, pin):
            name = {SCK: "sck", MOSI: "mosi", CSN: "csn"}[pin]
            return level_at(sig[name], self.cycle)

        def set_ext(self, pin, v):
            self.ext[self.cycle] = v

    r, model = Replay(), Nrf905(msgs)
    miso = [(0, 0)]
    for c in range(t_end):
        r.cycle = c
        model(r)
        if c in r.ext and (miso[-1][1] != r.ext[c]):
            miso.append((c + 1, r.ext[c]))
    # a level set before a cycle's step is on the pad after it: one cycle later
    want = [(0, 0)] + [(c + 1, v) for c, v in sig["miso"][1:]]
    assert miso == want


def playback(sig):
    """A line model that puts a waveform's SCK, MOSI and CSN on the uo
    pads of a rig whose firmware only halts (so the judge's own waveform
    goes through the Rig, the chip model and the recording)."""
    idx = {"sck": 0, "mosi": 0, "csn": 0}

    def drive(rig):
        c = rig.cycle
        v = rig.m.uo_out
        for name, pin in (("sck", SCK), ("mosi", MOSI), ("csn", CSN)):
            e, i = sig[name], idx[name]
            while i + 1 < len(e) and e[i + 1][0] <= c + 1:      # the level after this step
                i += 1
            idx[name] = i
            v = (v | (1 << (pin - 16))) if e[i][1] else (v & ~(1 << (pin - 16)))
        rig.m.uo_out = v
    return drive


def null_fw(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    return str(null)


@pj.need_sigrok()
def test_nrf905_selfcheck_rig(tmp_path):
    """The judge's own waveform played through a Rig with the chip model:
    the recording decodes, passes the timing check, and the MISO the model
    drives is the waveform's own, one cycle later."""
    clk = pj.CLOCKS[0]
    msgs = messages()
    sig, t_end = model_edges(msgs, clk)
    rig = pj.Rig(null_fw(tmp_path), clk)
    rig.add(Nrf905(msgs))
    rig.add(playback(sig))
    rig.run(cycles=t_end)
    rec = recording(rig)
    for name in ("sck", "mosi", "csn"):
        assert rec[name] == sig[name], name
    assert rec["miso"] == [(0, 0)] + [(c + 1, v) for c, v in sig["miso"][1:]]
    assert not timing_problems(rec, clk, nbytes_of(msgs))
    assert_decodes(rig.vcd(tmp_path / "r.vcd", PINS), msgs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ, 50_000_000))
def test_nrf905_selfcheck_rtl_case(clk_hz, tmp_path):
    """rtl_case's models and check() on the judge's own waveform, within
    the case's cycles; at 50 MHz also as the bench's 1 MS/s recording
    would see it."""
    case = rtl_case(clk_hz)
    msgs = [Msg(case["inbox"][1:], 0xA0, b"\x39\x05")]
    sig, t_end = model_edges(msgs, clk_hz)
    assert t_end <= case["cycles"]
    rig = pj.Rig(null_fw(tmp_path), clk_hz, host_gap=0)
    for f in case["models"]:
        rig.add(f)
    rig.add(playback(sig))
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert_decodes(rig.vcd(tmp_path / "us.vcd", PINS, res_ns=1000), msgs)


@pj.need_sigrok()
def test_nrf905_selfcheck_limits(tmp_path):
    """A waveform at the sheet's limits (every phase 4 us, MOSI 2 us before
    the rise) passes the timing check and decodes, also at 1 us resolution
    (the bench analyser's 1 MS/s); 3.5 us phases fail the timing check."""
    clk = pj.CLOCKS[1]
    msgs = messages()[:3]
    sig, t_end = model_edges(msgs, clk, half_ns=MIN_NS, setup_ns=SETUP_NS)
    assert not timing_problems(sig, clk, nbytes_of(msgs))
    assert_decodes(pj.write_vcd(tmp_path / "l.vcd", clk, sig, t_end), msgs)
    assert_decodes(pj.write_vcd(tmp_path / "lu.vcd", clk, sig, t_end, res_ns=1000), msgs)
    fast, _ = model_edges(msgs, clk, half_ns=MIN_NS - 500, setup_ns=SETUP_NS)
    assert timing_problems(fast, clk, nbytes_of(msgs))
    late, _ = model_edges(msgs, clk, half_ns=MIN_NS, setup_ns=SETUP_NS - 500)
    assert timing_problems(late, clk, nbytes_of(msgs))


@pj.need_sigrok()
def test_nrf905_selfcheck_null(tmp_path):
    msgs = messages()
    rig = run(null_fw(tmp_path), pj.CLOCKS[0], msgs)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected_anns(msgs)
    assert rig.out[0] != [b for m in msgs for b in m.outbox()]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one
    message of two bytes. check() reads only the recording."""
    clk = int(clk_hz)
    msgs = [Msg(b"KY", 0xA0, b"\x39\x05")]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), msgs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[b for m in msgs for b in m.host()],
                models=[Nrf905(msgs)], cycles=budget_cycles(msgs, clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ, 50_000_000))
def test_nrf905_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs
    it (and the bench at 50 MHz)."""
    case = rtl_case(clk_hz)
    path = pj.fw_path(case["fw"])
    assert os.path.exists(path), "%s does not exist yet" % path
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
