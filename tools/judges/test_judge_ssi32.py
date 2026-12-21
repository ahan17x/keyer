"""Hidden judge for catalogue protocol T2-44, `ssi32` (Bosch SSI32 on SPI;
TASK.md for the writer, facts.md KT44.*).

Keyer is the SPI master: it drives SCK (uo5), MOSI (uo6) and CS# (uo7) and
reads MISO (ui3). Each CS#-low window carries one SSI32 message: a 64-byte
CTRL message (CTRL, LUN, SIZE, CRC, SIZE data bytes, zero padding) or a
4-byte ACK message (first byte with bit 7 set). The judge's Python model of
the slave answers on MISO in the same window; the firmware puts every MISO
byte in its outbox. sigrok's `spi` then `ssi32` at the pinned commit must
show both directions, with no warning.

SCK is 100 kHz (half period H = CLK_HZ / 200000 cycles), slow enough for the
bench's 1 MS/s recording. No public specification of SSI32 exists (facts.md
SKT44.4, KT44.9 and KT44.10): the decoder is the definition judged here.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ssi32.s"
SCK, MOSI, CS = 21, 22, 23          # uo5, uo6, uo7 (bench set, F-007)
MISO = 11                           # ui3
PINS = {"sck": SCK, "mosi": MOSI, "miso": MISO, "cs": CS}
SCK_HZ = 100_000                    # KT44.10 (chosen; no standard rate exists)
MSGSIZE = 64                        # KT44.2, the decoder's default msgsize
ACKSIZE = 4                         # KT44.3
MAX_SIZE = 60                       # KT44.5
TOL = 4                             # cycles, on every phase limit
RTL_CLK_HZ = 8_000_000              # F-005: the nightly RTL run (H = 40 cycles)
STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=cs:cpol=0:cpha=0:bitorder=msb-first"
         ":wordsize=8:cs_polarity=active-low", "ssi32:msgsize=%d" % MSGSIZE]


def half(clk_hz):
    """H: SCK half period in cycles (300 at 60 MHz, 250 at 50 MHz)."""
    return int(round(clk_hz / (2 * SCK_HZ)))


# ---------------------------------------------------------------- messages

def ctrl(rng, size):
    """A CTRL message as the host puts it in the inbox: CTRL (bit 7 = 0), LUN,
    SIZE, CRC, then SIZE data bytes."""
    return bytes([rng.randrange(0x80), rng.randrange(256), size, rng.randrange(256)]
                 + [rng.randrange(256) for _ in range(size)])


def ack(rng):
    return bytes([0x80 | rng.randrange(0x80)])


def messages():
    """The host's messages: CTRL with SIZE 0, ACK, CTRL with SIZE 60, CTRL
    with a random SIZE, ACK."""
    rng = random.Random(44)
    return [ctrl(rng, 0), ack(rng), ctrl(rng, MAX_SIZE), ctrl(rng, rng.randrange(1, MAX_SIZE)),
            ack(rng)]


def wire(msg):
    """The bytes on MOSI for one inbox message: 64 for CTRL (zero padded), 4
    for ACK (three reserved zero bytes)."""
    n = ACKSIZE if msg[0] & 0x80 else MSGSIZE
    return bytes(msg) + bytes(n - len(msg))


def replies(msgs, seed=4401):
    """The slave model's answer to each message, as wire bytes of the same
    length: a CTRL message (random CTRL, LUN, SIZE 0..60, CRC, data, zero
    padding; SIZE 60, random, 0 in turn) to a CTRL message, an ACK byte and three zeros to an ACK."""
    rng = random.Random(seed)
    sizes = [MAX_SIZE, rng.randrange(1, MAX_SIZE), 0]
    out = []
    for m in msgs:
        if m[0] & 0x80:
            out.append(bytes([rng.randrange(256), 0, 0, 0]))
        else:
            out.append(wire(ctrl(rng, sizes[0])))
            sizes = sizes[1:] + sizes[:1]
    return out


def tx_text(w):
    if w[0] & 0x80:
        return "> ACK:0x%02x" % w[0]
    data = ", DATA:0x" + w[4:4 + w[2]].hex() if w[2] else ""
    return "> CTRL:0x%02x, LUN:0x%02x, SIZE:0x%02x, CRC:0x%02x%s" % (w[0], w[1], w[2], w[3], data)


def rx_text(miso, mosi):
    """The RX row: the decoder decides ACK or CTRL from the first MOSI byte."""
    if mosi[0] & 0x80:
        return "< ACK:0x%02x" % miso[0]
    data = ", DATA:0x" + miso[4:4 + miso[2]].hex() if miso[2] else ""
    return "< CTRL:0x%02x, LUN:0x%02x, SIZE:0x%02x, CRC:0x%02x%s" % (
        miso[0], miso[1], miso[2], miso[3], data)


def run_cycles(msgs, clk_hz):
    """A run's length (TASK.md): 2 ms, then per message 1.25 x its bits plus 8
    bit periods."""
    h = half(clk_hz)
    return int(clk_hz * 0.002) + sum(int((1.25 * 8 * len(wire(m)) + 8) * 2 * h) for m in msgs)


# ---------------------------------------------------------------- slave model

class Slave:
    """The judge's SSI32 slave on MISO (a Rig line model). On each CS# fall it
    takes the next reply and puts its first bit (MSB first) on MISO; after
    each SCK fall inside the window it puts the next bit (SPI mode 0, KT44.8).
    MISO is 0 outside a window. The CS# level of 0 at reset is not a fall."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.n = 0
        self.bits = None
        self.k = 0
        self.prev_cs = 0
        self.prev_sck = 0

    def __call__(self, rig):
        cs, sck = rig.level(CS), rig.level(SCK)
        if self.prev_cs == 1 and cs == 0:
            w = self.answers[self.n] if self.n < len(self.answers) else b""
            self.n += 1
            self.bits = [(b >> (7 - i)) & 1 for b in w for i in range(8)]
            self.k = 0
            rig.set_ext(MISO, self.bits[0] if self.bits else 0)
        elif cs == 1 and self.prev_cs == 0:
            self.bits = None
            rig.set_ext(MISO, 0)
        elif cs == 0 and self.bits is not None and self.prev_sck == 1 and sck == 0:
            self.k += 1
            rig.set_ext(MISO, self.bits[self.k] if self.k < len(self.bits) else 0)
        self.prev_cs, self.prev_sck = cs, sck


class _Replay:
    """Enough of the Rig interface to run Slave on edge lists (the
    self-check): levels of SCK and CS# at a cycle, MISO edges recorded as the
    Rig records them, one cycle after the model sets them."""

    def __init__(self, sig):
        self.sig = sig
        self.cycle = 0
        self.miso = [(0, 0)]

    def level(self, pin):
        e = self.sig["sck" if pin == SCK else "cs"]
        v = e[0][1]
        for c, lv in e:
            if c > self.cycle:
                break
            v = lv
        return v

    def set_ext(self, pin, v):
        if self.miso[-1][1] != v:
            self.miso.append((self.cycle + 1, v))


def slave_edges(sig, answers):
    """MISO edges the slave model puts out against a master's SCK and CS#."""
    s = Slave(answers)
    r = _Replay(sig)
    for c in sorted({0} | {c for c, _ in sig["sck"]} | {c for c, _ in sig["cs"]}):
        r.cycle = c
        s(r)
    return r.miso


# ---------------------------------------------------------------- the judge's waveform

def model_signals(msgs, clk_hz, limits=False):
    """The judge's own master waveform ({name: edges}, t_end). Nominal: every
    phase H, CS# lead H, lag H, CS# high 2H. limits=True puts each phase at
    the edge of TASK.md's rules: high phases H + TOL and low phases H - TOL
    alternately, byte gaps 3H + TOL, CS# lead H - TOL, lag H // 2, CS# high
    2H, MOSI changing exactly H // 2 before the rise."""
    h = half(clk_hz)
    sck, mosi, cs = [(0, 0)], [(0, 0)], [(0, 0)]

    def put(e, c, v):
        if e[-1][1] != v:
            e.append((c, v))

    t = 3                                  # the firmware's first write: CS# high
    put(cs, t, 1)
    t += 2 * h + (7 if limits else 0)
    for m in msgs:
        bits = [(b >> (7 - i)) & 1 for b in wire(m) for i in range(8)]
        put(cs, t, 0)
        lead = h - TOL if limits else h
        rise = t + lead
        for k, b in enumerate(bits):
            setup = h // 2 if limits else h - 2
            put(mosi, rise - setup, b)
            put(sck, rise, 1)
            high = h + (TOL if (limits and k % 2) else (-TOL if limits else 0))
            put(sck, rise + high, 0)
            fall = rise + high
            if k % 8 == 7:
                low = 3 * h + TOL if limits else h
            else:
                low = h - TOL if (limits and k % 2) else (h + TOL if limits else h)
            rise = fall + low
        last_fall = fall
        t = last_fall + (h // 2 if limits else h)
        put(cs, t, 1)
        t += 2 * h
    t_end = t + 4 * h
    return {"sck": sck, "mosi": mosi, "cs": cs}, t_end


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(tx texts, rx texts, MOSI bytes, problems) as sigrok reads them."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row == "Other" or "arning" in a.row or "rror" in a.text
                or "deasserted" in a.text]
    tx = [a.text for a in anns if a.pd.startswith("ssi32") and a.row == "TX"]
    rx = [a.text for a in anns if a.pd.startswith("ssi32") and a.row == "RX"]
    mosi = bytes(int(a.text, 16) for a in anns
                 if a.pd.startswith("spi") and a.row == "MOSI data" and len(a.text) == 2)
    return tx, rx, mosi, problems, anns


def judge_decode(vcd, msgs, answers, rx_content=True):
    """Assert that the recording decodes to the messages (and, with
    rx_content, to the slave's answers)."""
    tx, rx, mosi, problems, anns = decoded(vcd)
    assert not problems, problems[:5]
    want_tx = [tx_text(wire(m)) for m in msgs]
    assert tx == want_tx, "TX row: sent %s, sigrok read %s (rows %s)" % (want_tx, tx, pj.rows(anns))
    want_mosi = b"".join(wire(m) for m in msgs)
    assert mosi == want_mosi, "MOSI bytes (padding included): sent %s, sigrok read %s" % (
        want_mosi.hex(), mosi.hex())
    if rx_content:
        want_rx = [rx_text(a, wire(m)) for a, m in zip(answers, msgs)]
        assert rx == want_rx, "RX row: slave sent %s, sigrok read %s" % (want_rx, rx)
    else:
        assert len(rx) == len(msgs), "RX row: %d annotations for %d messages" % (len(rx), len(msgs))


def _lv(e, c):
    """The level of an edge list after every edge at or before cycle c."""
    v = e[0][1]
    for cc, vv in e:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(sig, msgs, clk_hz):
    """The rules of TASK.md that the decoder does not check, on edge lists
    in cycles. Returns a list of texts (empty: passed)."""
    h = half(clk_hz)
    sck, mosi, cs = sig["sck"], sig["mosi"], sig["cs"]
    bad = []
    rises_cs = [c for c, v in cs[1:] if v == 1]
    if not rises_cs:
        return ["CS# never rises"]
    first_up = rises_cs[0]
    if any(c <= first_up for c, _ in sck[1:]):
        bad.append("SCK changes before CS# first rises (cycle %d)" % first_up)
    # windows: CS# low after the first rise
    falls = [c for c, v in cs[1:] if v == 0 and c > first_up]
    windows = []
    for f in falls:
        r = next((c for c, v in cs if v == 1 and c > f), None)
        windows.append((f, r))
    if len(windows) != len(msgs):
        bad.append("%d CS# windows for %d messages" % (len(windows), len(msgs)))
    for c, v in cs[1:]:
        if _lv(sck, c) != 0:
            bad.append("SCK high at the CS# edge at cycle %d" % c)
    inside = [(f, r if r is not None else float("inf")) for f, r in windows]
    for c, _ in sck[1:]:
        if c > first_up and not any(f < c < r for f, r in inside):
            bad.append("SCK edge at cycle %d outside a CS# window" % c)
            break
    prev_up = first_up
    for i, (f, r) in enumerate(windows):
        if f - prev_up < 2 * h:
            bad.append("window %d: CS# high %d cycles before it, under 2H = %d" % (i, f - prev_up, 2 * h))
        if r is None:
            bad.append("window %d: CS# never rises again" % i)
            continue
        prev_up = r
        se = [(c, v) for c, v in sck if f < c < r]
        rises = [c for c, v in se if v == 1]
        fallsk = [c for c, v in se if v == 0]
        nbits = 8 * len(wire(msgs[i])) if i < len(msgs) else None
        if len(rises) != nbits or len(fallsk) != len(rises):
            bad.append("window %d: %d SCK rises, %d falls, for %s bits" % (i, len(rises), len(fallsk), nbits))
            continue
        if rises[0] - f < h - TOL:
            bad.append("window %d: CS# lead %d cycles, under H - %d" % (i, rises[0] - f, TOL))
        if r - fallsk[-1] < h // 2:
            bad.append("window %d: CS# rises %d cycles after the last SCK fall, under H/2" % (i, r - fallsk[-1]))
        for k, (a, b) in enumerate(zip(rises, fallsk)):
            if not (b > a and abs(b - a - h) <= TOL):
                bad.append("window %d bit %d: SCK high %d cycles, H = %d" % (i, k, b - a, h))
        for k in range(1, len(rises)):
            low = rises[k] - fallsk[k - 1]
            hi = 3 * h + TOL if k % 8 == 0 else h + TOL
            if not (h - TOL <= low <= hi):
                bad.append("window %d bit %d: SCK low %d cycles before it, allowed %d..%d"
                           % (i, k, low, h - TOL, hi))
        for c, v in mosi[1:]:
            if not f <= c < r:
                continue
            if _lv(sck, c) != 0:
                bad.append("window %d: MOSI changes at cycle %d while SCK is high" % (i, c))
            nxt = next((x for x in rises if x >= c), None)
            if nxt is not None and nxt - c < h // 2:
                bad.append("window %d: MOSI changes %d cycles before an SCK rise, under H/2" % (i, nxt - c))
        if len(bad) > 20:
            break
    return bad


# ---------------------------------------------------------------- the firmware

def fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been handed in" % path)
    return path


_RUNS = {}


def run_fw(clk_hz, path=None):
    """The firmware with every message queued at once and the slave model on
    MISO; cached per clock for the real firmware."""
    key = (clk_hz, path)
    if path is None and key in _RUNS:
        return _RUNS[key]
    msgs = messages()
    answers = replies(msgs)
    rig = pj.Rig(path or fw(), clk_hz)
    rig.add(Slave(answers))
    rig.send(b"".join(msgs))
    rig.run(cycles=run_cycles(msgs, clk_hz))
    out = (rig, msgs, answers)
    if path is None:
        _RUNS[key] = out
    return out


def sig_of(rig):
    return {"sck": rig.edges(SCK), "mosi": rig.edges(MOSI), "cs": rig.edges(CS)}


def refused(report):
    """The --check-timing lines CI refuses even when waived: LATE, UNBOUNDED
    and LIMIT (waived WAITS lines are allowed, FB-007)."""
    import re
    return [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ssi32_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    assert not refused(report), "--check-timing at %d Hz reports (waived or not):\n%s" % (clk_hz, report)


def test_ssi32_fits_nodefine():
    """--check-timing with no -D (the file's own CLK_HZ), as CI runs it."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), fw(), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = p.stdout + p.stderr
    assert p.returncode == 0, report
    assert not refused(report), "--check-timing with no -D reports (waived or not):\n%s" % report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ssi32_decodes(clk_hz, tmp_path):
    rig, msgs, answers = run_fw(clk_hz)
    judge_decode(rig.vcd(tmp_path / "s.vcd", PINS), msgs, answers)
    want = b"".join(answers)
    got = bytes(rig.out[0])
    assert got == want, "outbox: the slave sent %s, the firmware reported %s" % (want.hex(), got.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ssi32_timing(clk_hz):
    rig, msgs, _ = run_fw(clk_hz)
    bad = timing_problems(sig_of(rig), msgs, clk_hz)
    assert not bad, bad[:10]


@pj.need_sigrok()
def test_ssi32_broken(tmp_path):
    rig, msgs, answers = run_fw(pj.CLOCKS[0])
    h = half(pj.CLOCKS[0])
    e = rig.edges(MOSI)
    sck = rig.edges(SCK)
    rises = [c for c, v in sck[1:] if v == 1]
    assert len(rises) > 12, "no SPI traffic on SCK"
    r = rises[10]                                   # LUN bit 5 of the first message
    broken = pj.invert(e, r - h // 2, r + h // 2)
    with pytest.raises(AssertionError):
        judge_decode(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken}), msgs, answers)


# ---------------------------------------------------------------- self-checks

@pj.need_sigrok()
@pytest.mark.parametrize("limits", [False, True])
def test_ssi32_selfcheck_model(limits, tmp_path):
    """The judge's own waveform (nominal and at every limit of TASK.md, at 1
    ns and at the bench's 1 us resolution) passes the decode and timing
    checks; a broken copy fails both."""
    clk = pj.CLOCKS[0]
    msgs = messages()
    answers = replies(msgs)
    sig, t_end = model_signals(msgs, clk, limits)
    sig["miso"] = slave_edges(sig, answers)
    assert timing_problems(sig, msgs, clk) == []
    for res in (None, 1000):
        judge_decode(pj.write_vcd(tmp_path / ("m%s.vcd" % res), clk, sig, t_end, res), msgs, answers)
    h = half(clk)
    r = [c for c, v in sig["sck"][1:] if v == 1][10]
    bad = dict(sig, mosi=pj.invert(sig["mosi"], r - h // 2, r + h // 2))
    with pytest.raises(AssertionError):
        judge_decode(pj.write_vcd(tmp_path / "mb.vcd", clk, bad, t_end), msgs, answers)
    bad = dict(sig, miso=pj.invert(sig["miso"], r - h // 2, r + h // 2))
    with pytest.raises(AssertionError):
        judge_decode(pj.write_vcd(tmp_path / "mr.vcd", clk, bad, t_end), msgs, answers)
    # timing: one high phase 2 TOL + 1 too short, and a MOSI edge while SCK is high
    fall = next(c for c, v in sig["sck"] if c > r)
    short = [(c - (2 * TOL + 1) if c == fall else c, v) for c, v in sig["sck"]]
    assert timing_problems(dict(sig, sck=short), msgs, clk)
    late = pj.invert(sig["mosi"], r + 3, r + 6)
    assert timing_problems(dict(sig, mosi=late), msgs, clk)


def test_ssi32_selfcheck_runlength():
    """The judge's nominal and limit waveforms end inside the run length
    TASK.md states, with the 2 ms start."""
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        msgs = messages()
        for limits in (False, True):
            _, t_end = model_signals(msgs, clk, limits)
            assert t_end < run_cycles(msgs, clk) - int(clk * 0.002) + int(clk * 0.0005)


class _Recording:
    """What rtl_case's check may read of a rig (edges, vcd, ns, cycles,
    clk_hz), over the judge's own waveform: as the bench's CaptureRig."""

    def __init__(self, sig, t_end, clk_hz, res_ns=None):
        self.sig, self.cycle, self.clk_hz, self.res_ns = sig, t_end, clk_hz, res_ns

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin, trace=None):
        return self.sig[{v: k for k, v in PINS.items()}[pin]]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, self.cycle, self.res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,res_ns", [(RTL_CLK_HZ, None), (50_000_000, 1000)])
def test_ssi32_selfcheck_rtl_check(clk_hz, res_ns):
    """rtl_case's check passes the judge's waveform of its message with MISO
    held at 0 (the RTL run, and the bench at 1 MS/s), the waveform ends
    inside its run length and meets the timing rules; a broken copy fails."""
    case = rtl_case(clk_hz)
    msgs = rtl_messages()
    assert len(case["inbox"]) <= 16
    if clk_hz == RTL_CLK_HZ:
        assert case["cycles"] < 100_000, case["cycles"]
    for limits in (False, True):
        sig, t_end = model_signals(msgs, clk_hz, limits)
        sig["miso"] = [(0, 0)]
        assert t_end < case["cycles"]
        assert timing_problems(sig, msgs, clk_hz) == []
        case["check"](_Recording(sig, case["cycles"], clk_hz, res_ns))
    h = half(clk_hz)
    r = [c for c, v in sig["sck"][1:] if v == 1][20]
    bad = dict(sig, mosi=pj.invert(sig["mosi"], r - h // 2, r + h // 2))
    with pytest.raises(AssertionError):
        case["check"](_Recording(bad, case["cycles"], clk_hz, res_ns))


@pj.need_sigrok()
def test_ssi32_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs, answers = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        judge_decode(rig.vcd(tmp_path / "n.vcd", PINS), msgs, answers)
    assert timing_problems(sig_of(rig), msgs, pj.CLOCKS[0])


# ---------------------------------------------------------------- RTL and bench

def rtl_messages():
    rng = random.Random(4402)
    return [ctrl(rng, 8), ack(rng)]                  # 12 + 1 inbox bytes


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (tools/
    bench_catalogue.py, at the board's 50 MHz): a CTRL message with 8 data
    bytes, then an ACK. No line model: the bench cannot run one, so MISO is
    whatever the pin reads (0 on the RTL) and only the RX row's presence is
    judged; the TX row and every MOSI byte must be the message. The firmware
    must not wait on a full outbox (the RTL run does not drain it)."""
    clk = clk_hz
    msgs = rtl_messages()

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), msgs, None, rx_content=False)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(b"".join(msgs)), models=[],
                cycles=run_cycles(msgs, clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ssi32_rtl_case():
    """rtl_case() on the golden model the way test/test_catalogue.py runs it
    at RTL_CLK_HZ: the inbox written before the run, no model, and an outbox
    nobody reads."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.m.host_outbox_pop = lambda tid: None          # the RTL run does not drain it
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    bad = timing_problems(sig_of(rig), rtl_messages(), case["clk_hz"])
    assert not bad, bad[:10]
