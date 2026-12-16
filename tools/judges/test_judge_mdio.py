"""Judge for catalogue protocol 6, `mdio` (Management Data Input/Output, the
MII management frames of IEEE 802.3 clause 22), decoded by sigrok's `mdio`
at the pinned commit.

Keyer plays the PHY, the managed device. The judge's Python model plays the
station management entity (STA): it drives MDC on ui3 and shares MDIO on
uio4 (open drain, pull-up) with the firmware. The STA reads and writes the
PHY's four 16-bit registers (REGAD 0 to 3) at its PHY address, and writes
to other PHY addresses that the firmware must ignore. sigrok reads the
whole bus, so the data the firmware returns for every read is in the
decoder's output, and the writes it receives are read back later.

Host interface (TASK.md): thread 0's inbox gets PHYAD, then registers 0 to 3,
high byte first (9 bytes). For every write to its own address the firmware
pushes REGAD, data high byte, data low byte to its outbox.

Facts (facts.md): K6.1 to K6.12. Times on the wire are the protocol's own
at every core clock: MDC is the judge's, and the firmware answers edges.
"""

import bisect
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "mdio.s"
MDC = 11                 # ui3 (pad 11): the STA's clock, an input to Keyer
MDIO = 4                 # uio4 (pad 4): data, open drain, pull-up
PINS = {"mdc": MDC, "mdio": MDIO}
MDC_HZ = 2_500_000       # K6.6: 400 ns minimum period, 160 ns minimum high and low
RTL_MDC_HZ = 250_000     # rtl_case: slow enough for the bench analyser at 1 MS/s
T_VAL_NS = 300           # K6.7: PHY output valid at most 300 ns after MDC rises
LEAD_NS = 30_000         # the STA's first MDC edge, from the start of the run
FRAME_BITS = 64          # K6.1 to K6.4: 32 preamble, ST, OP, PHYAD, REGAD, TA, 16 data
TA1 = 46                 # bit index of the first turnaround bit in a frame
D0 = 63                  # bit index of the last data bit
STACK = ["mdio:mdc=mdc:mdio=mdio"]


# ---------------------------------------------------------------- the bus traffic

class Session:
    """The PHY's address and initial registers, and the frames the STA sends.
    A frame is (op, phyad, regad, data): op "R" or "W"; data is the value a
    read must return (the register's value at that point) or the value
    written."""

    def __init__(self, phyad, regs, ops, gaps):
        self.phyad = phyad
        self.regs0 = list(regs)
        self.gaps = list(gaps)              # idle MDC periods after each frame
        regs = list(regs)
        self.frames, self.outbox = [], []
        for op, ad, reg, data in ops:
            if op == "R":
                assert ad == phyad and reg < 4
                data = regs[reg]
            elif ad == phyad:
                regs[reg] = data
                self.outbox += [reg, data >> 8, data & 0xFF]
            self.frames.append((op, ad, reg, data))

    def inbox(self):
        out = [self.phyad]
        for r in self.regs0:
            out += [r >> 8, r & 0xFF]
        return out

    def texts(self):
        """What sigrok's `mdio` decoder writes on its Decode row per frame."""
        return ["%s %04X PHYAD: %02d REGAD: %02d" % ("READ: " if op == "R" else "WRITE:", d, ad, reg)
                for op, ad, reg, d in self.frames]

    def own_read(self, i):
        op, ad, _, _ = self.frames[i]
        return op == "R" and ad == self.phyad


def make_session(seed=6, n=14):
    rng = random.Random(seed)
    phyad = rng.randrange(1, 32)
    regs = [rng.randrange(0x10000) for _ in range(4)]
    order = list(range(4))
    rng.shuffle(order)
    ops = [("R", phyad, r, None) for r in order]
    for _ in range(n):
        x = rng.random()
        if x < 0.4:
            ops.append(("R", phyad, rng.randrange(4), None))
        elif x < 0.75:
            ops.append(("W", phyad, rng.randrange(4), rng.randrange(0x10000)))
        else:
            other = rng.choice([a for a in range(32) if a != phyad])
            reg = rng.randrange(4) if rng.random() < 0.5 else rng.randrange(32)
            ops.append(("W", other, reg, rng.randrange(0x10000)))
    # a foreign write to a register the PHY has, then the PHY's own read of it;
    # all-zero and all-one data
    other = (phyad + 1) % 32
    ops += [("W", other, 2, 0x0000), ("R", phyad, 2, None),
            ("W", phyad, 1, 0xFFFF), ("R", phyad, 1, None),
            ("W", phyad, 3, 0x0000), ("R", phyad, 3, None)]
    gaps = [rng.choice([0, 0, 1, 2, 5]) for _ in ops]
    return Session(phyad, regs, ops, gaps)


def rtl_session():
    """One short message for rtl_case: 9 inbox bytes, four frames."""
    phyad = 0x15
    ops = [("R", phyad, 1, None), ("W", phyad, 2, 0xC35A), ("W", 0x0A, 2, 0x0FF0), ("R", phyad, 2, None)]
    return Session(phyad, [0x1140, 0x786D, 0x0007, 0xC0F1], ops, [0, 1, 0, 0])


def sta_bits(frame):
    """The 64 levels the STA puts on MDIO for a frame, 1 where it releases
    the line (the pull-up holds it high, K6.9)."""
    op, ad, reg, data = frame
    bits = [1] * 32 + [0, 1] + ([1, 0] if op == "R" else [0, 1])
    bits += [(ad >> (4 - i)) & 1 for i in range(5)] + [(reg >> (4 - i)) & 1 for i in range(5)]
    if op == "R":
        bits += [1] * 18                     # TA and data belong to the PHY
    else:
        bits += [1, 0] + [(data >> (15 - i)) & 1 for i in range(16)]
    return bits


def _add(edges, t, v):
    if edges[-1][1] != v:
        if edges[-1][0] == t:
            edges[-1] = (t, v)
            if len(edges) > 1 and edges[-2][1] == v:
                edges.pop()
        else:
            edges.append((t, v))


def schedule(sess, clk_hz, mdc_hz=MDC_HZ, phy_delay_ns=None):
    """The STA's waveform: {"mdc": edges, "sta": edges}, plus "phy" (an ideal
    PHY answering phy_delay_ns after each MDC rise) when phy_delay_ns is
    given, and t_end. Edges are [(cycle, level)]. MDIO changes with the
    falling edge of MDC, half a period before the rise that samples it."""
    period = int(round(clk_hz / mdc_hz))
    half = period // 2
    c = int(round(LEAD_NS * clk_hz / 1e9))
    mdc, sta, phy = [(0, 0)], [(0, 1)], [(0, 1)]
    d = None if phy_delay_ns is None else max(1, int(round(phy_delay_ns * clk_hz / 1e9)))
    for i, (frame, gap) in enumerate(zip(sess.frames, sess.gaps)):
        bits = sta_bits(frame)
        own = sess.own_read(i)
        reply = [0] + [(frame[3] >> (15 - j)) & 1 for j in range(16)] + [1]   # after rises TA1..D0
        for k in range(FRAME_BITS):
            fall = c + k * period
            _add(mdc, fall, 0)
            _add(sta, fall, bits[k])
            _add(mdc, fall + half, 1)
            if d is not None and own and k >= TA1:
                phy.append((fall + half + d, reply[k - TA1]))
        c += FRAME_BITS * period
        _add(mdc, c, 0)
        _add(sta, c, 1)
        c += gap * period
    out = {"mdc": mdc, "sta": sta, "t_end": c + 2 * period}
    if d is not None:
        out["phy"] = phy
    return out


def wired_and(a, b):
    """The level of an open-drain line driven by two edge lists."""
    pts = sorted({t for t, _ in a} | {t for t, _ in b})
    out = []
    ia = ib = 0
    va, vb = a[0][1], b[0][1]
    for t in pts:
        while ia < len(a) and a[ia][0] <= t:
            va = a[ia][1]
            ia += 1
        while ib < len(b) and b[ib][0] <= t:
            vb = b[ib][1]
            ib += 1
        v = va & vb
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


def model_edges(sess, clk_hz, mdc_hz=MDC_HZ, phy_delay_ns=100):
    """The judge's own recording of the same traffic with an ideal PHY."""
    s = schedule(sess, clk_hz, mdc_hz, phy_delay_ns)
    return {"mdc": s["mdc"], "mdio": wired_and(s["sta"], s["phy"])}, s["t_end"]


class Sta:
    """The STA on the pins, a Rig model: drives MDC (ui3) and its share of
    MDIO (uio4, through the external level; the pad is the core's when the
    core drives it). It also notes every cycle in which the core drives
    MDIO outside the PHY's turn: from the first turnaround bit's MDC rise to
    300 ns after the last data bit's rise, in reads of its own address."""

    def __init__(self, sess, clk_hz, mdc_hz=MDC_HZ, phy_delay_ns=None):
        s = schedule(sess, clk_hz, mdc_hz, phy_delay_ns)
        self.t_end = s["t_end"]
        mdio = s["sta"] if phy_delay_ns is None else wired_and(s["sta"], s["phy"])   # self-check only
        ev = [(t, MDC, v) for t, v in s["mdc"]] + [(t, MDIO, v) for t, v in mdio]
        self.events = sorted(ev)
        self.i = 0
        period = int(round(clk_hz / mdc_hz))
        half = period // 2
        tval = int(T_VAL_NS * clk_hz / 1e9)
        self.windows = []
        c = int(round(LEAD_NS * clk_hz / 1e9))
        for i, gap in enumerate(sess.gaps):
            if sess.own_read(i):
                self.windows.append((c + TA1 * period + half, c + D0 * period + half + tval + 1))
            c += (FRAME_BITS + gap) * period
        self.w = 0
        self.clashes = []
        self.clk_hz = clk_hz

    def __call__(self, rig):
        c = rig.cycle
        ev = self.events
        while self.i < len(ev) and ev[self.i][0] <= c:
            rig.set_ext(ev[self.i][1], ev[self.i][2])
            self.i += 1
        if (rig.m.uio_oe >> MDIO) & 1:
            while self.w < len(self.windows) and self.windows[self.w][1] < c:
                self.w += 1
            if not (self.w < len(self.windows) and self.windows[self.w][0] < c) and len(self.clashes) < 10:
                self.clashes.append(c)

    def clash_text(self):
        return ["the core drives MDIO at %.0f ns, outside its turn in a read of its own address"
                % (c * 1e9 / self.clk_hz) for c in self.clashes]


# ---------------------------------------------------------------- judging

def decoded(vcd):
    """(texts of the Decode row, problems): problems are frame-error
    annotations and decodes flagged ERROR."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "rror" in a.row or "ERROR" in a.text or "ILL" in a.text
                or "SHORT" in a.text]
    return pj.texts(anns, "Decode"), problems


def timing_faults(mdc, mdio, sess, clk_hz):
    """Measured on the edges (K6.6, K6.7): MDIO changes either with an MDC
    fall (the STA's change) or, in the PHY's turn of a read of its own
    address (from the first turnaround bit to the last data bit), 1 cycle to
    300 ns after an MDC rise. Frames are found by counting MDC rises."""
    tval = int(T_VAL_NS * clk_hz / 1e9)
    rises = [c for c, v in mdc[1:] if v == 1]
    falls = {c for c, v in mdc[1:] if v == 0}
    out = []
    if len(rises) != FRAME_BITS * len(sess.frames):
        out.append("%d MDC rises for %d frames" % (len(rises), len(sess.frames)))
        return out
    for c, _ in mdio[1:]:
        if c in falls:
            continue
        j = bisect.bisect_left(rises, c) - 1          # the last rise strictly before c
        frame, bit = divmod(j, FRAME_BITS)
        ns = (c - rises[j]) * 1e9 / clk_hz if j >= 0 else None
        if j >= 0 and sess.own_read(frame) and TA1 <= bit <= D0 and c - rises[j] <= tval:
            continue
        where = ("%.0f ns after the MDC rise of bit %d of frame %d" % (ns, bit, frame)) if j >= 0 else "before any MDC rise"
        out.append("MDIO changed at %.0f ns, %s" % (c * 1e9 / clk_hz, where))
    return out


def run_fw(clk_hz, sess=None, path=None, mdc_hz=MDC_HZ):
    sess = sess or make_session()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(sess.inbox())
    sta = rig.add(Sta(sess, clk_hz, mdc_hz))
    rig.run(cycles=sta.t_end)
    return rig, sta, sess


def _check_fw(path):
    if not os.path.exists(path):
        pytest.fail("no firmware at %s (the writer's mdio.s; set KEYER_FW_DIR)" % path)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mdio_fits(clk_hz):
    path = pj.fw_path(FW)
    _check_fw(path)
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mdio_decodes(clk_hz, tmp_path):
    _check_fw(pj.fw_path(FW))
    rig, sta, sess = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
    assert not problems, problems[:5]
    want = sess.texts()
    assert got == want, "frames sent vs decoded:\n" + "\n".join(
        "%-40s %s" % (w, g) for w, g in zip(want + [""] * len(got), got + [""] * len(want)))
    assert rig.out[0] == sess.outbox, "outbox %s, want %s" % (bytes(rig.out[0]).hex(), bytes(sess.outbox).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mdio_timing(clk_hz):
    """PHY output changes 1 cycle to 300 ns after an MDC rise, only in its
    own turn; the core never drives MDIO outside it (K6.4, K6.7, K6.10)."""
    _check_fw(pj.fw_path(FW))
    rig, sta, sess = run_fw(clk_hz)
    faults = timing_faults(rig.edges(MDC), rig.edges(MDIO), sess, clk_hz) + sta.clash_text()
    assert not faults, faults[:10]


@pj.need_sigrok()
def test_mdio_broken(tmp_path):
    _check_fw(pj.fw_path(FW))
    clk = pj.CLOCKS[0]
    rig, sta, sess = run_fw(clk)
    want = sess.texts()
    rises = [c for c, v in rig.edges(MDC)[1:] if v == 1]
    q = int(round(clk / MDC_HZ)) // 4
    r = rises[TA1 + 6]                       # data bit D11 of the first read (the PHY's)
    broken = pj.invert(rig.edges(MDIO), r - q, r + q)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mdio": broken}))
    assert got != want


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,mdc_hz,delay_ns", [
    (60_000_000, MDC_HZ, 100), (60_000_000, MDC_HZ, 300), (50_000_000, MDC_HZ, 20),
    (50_000_000, RTL_MDC_HZ, 300)])
def test_mdio_selfcheck_model(clk_hz, mdc_hz, delay_ns, tmp_path):
    sess = make_session()
    sig, t_end = model_edges(sess, clk_hz, mdc_hz, delay_ns)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end))
    assert not problems, problems[:5]
    assert got == sess.texts()
    assert timing_faults(sig["mdc"], sig["mdio"], sess, clk_hz) == []
    # broken: one data bit of the first read inverted around its sampling edge
    rises = [c for c, v in sig["mdc"][1:] if v == 1]
    q = int(round(clk_hz / mdc_hz)) // 4
    broken = dict(sig, mdio=pj.invert(sig["mdio"], rises[TA1 + 6] - q, rises[TA1 + 6] + q))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, broken, t_end))
    assert got != sess.texts()
    # a PHY answering 20 ns too late fails the timing check
    late, _ = model_edges(sess, clk_hz, mdc_hz, T_VAL_NS + 20)
    assert timing_faults(late["mdc"], late["mdio"], sess, clk_hz)


@pj.need_sigrok()
def test_mdio_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sta, sess = run_fw(pj.CLOCKS[0], path=str(null))
    got, problems = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != sess.texts()
    assert problems                           # reads with nobody answering: TA error


@pj.need_sigrok()
def test_mdio_selfcheck_rig(tmp_path):
    """The model in the loop: a firmware that only halts, with the judge's
    ideal PHY added to the STA's share of MDIO, passes the decode and timing
    checks through the Rig's recording; a firmware that pulls MDIO low
    is caught driving outside its turn."""
    clk = pj.CLOCKS[0]
    sess = make_session()
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = pj.Rig(str(null), clk)
    rig.send(sess.inbox())
    sta = rig.add(Sta(sess, clk, MDC_HZ, phy_delay_ns=150))
    rig.run(cycles=sta.t_end)
    got, problems = decoded(rig.vcd(tmp_path / "r.vcd", PINS))
    assert not problems and got == sess.texts()
    assert timing_faults(rig.edges(MDC), rig.edges(MDIO), sess, clk) == [] and not sta.clashes
    pull = tmp_path / "pull.s"
    pull.write_text("        od uio4\n        clr uio4\n        halt\n")
    rig, sta, _ = run_fw(clk, sess, str(pull))
    assert sta.clashes


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): one short message, MDC at 250 kHz so the
    bench analyser's 1 MS/s resolves it. The STA model is the other side of
    the bus, so the bench (which cannot run a model) refuses this case."""
    sess = rtl_session()
    want = sess.texts()
    sta = Sta(sess, clk_hz, RTL_MDC_HZ)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=sess.inbox(), models=[sta],
                cycles=sta.t_end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_mdio_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    _check_fw(pj.fw_path(case["fw"]))
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert not case["models"][0].clashes, case["models"][0].clash_text()
