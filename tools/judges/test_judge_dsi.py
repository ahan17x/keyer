"""Judge for catalogue protocol 26, `dsi`: Tridonic's Digital Serial
Interface (DSI), the one-byte lighting-control bus that preceded DALI. The
firmware's task sheet is TASK.md next to this file; its facts are K26.n in
facts.md.

Keyer is the DSI control unit (the transmitter). Each byte the host puts in
thread 0's inbox is one dim level, sent as one DSI frame on uo5:

    idle low | start bit: high, 1 T | 8 data bits MSB first, Manchester,
    '1' = high then low, '0' = low then high, 2 T each | 4 stop bits low

with T = 833.3 us (1200 transmission bits/s, K26.3 to K26.7). Frames start at
least 22.5 ms apart (17.5 ms frame plus the 5 ms settling time, K26.8).

sigrok's `dsi` decoder reads the line with polarity=active-high (idle low,
the bus voltage as the pin level): its first, uncoded transmission bit is
taken as the second half of a start bit and each Manchester pair as one
data bit, so 'Data: XX' is the byte sent. The decoder checks no timing
beyond half a bit, so test_dsi_timing checks the bit grid, the settling
time and the 5 ms of low line before the first start bit.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "dsi.s"
PIN = 21                   # uo5, bench pin 21 (F-007)
PINS = {"dsi": PIN}
RTL_CLK_HZ = 250_000       # nightly RTL and FPGA bench clock (the AD3 records at 1 MS/s)
T_NS = 1e9 / 1200          # one transmission bit, 833.33 us (K26.3, K26.5)
FIRST_MIN_MS, FIRST_MAX_MS = 5.0, 10.0      # reset to the first start edge (K26.8; TASK.md)
PERIOD_MIN_MS, PERIOD_MAX_MS = 22.5, 25.0   # start edge to start edge (K26.6, K26.8; TASK.md)
PERIOD_SLACK_NS = 10_000                    # 22.5 ms "to within 10 us"
TAIL_MS = 6.0              # the decoder ends a frame 2.5 T after its last data bit
STACK = ["dsi:dsi=dsi:polarity=active-high"]


def message():
    """The judge's levels: the two extremes, then random bytes (fixed seed)."""
    rng = random.Random(26)
    return bytes([0x00, 0xFF] + [rng.randrange(256) for _ in range(6)])


def run_ms(n):
    """The longest a firmware within TASK.md takes for n frames, plus the
    decoder's tail."""
    return FIRST_MAX_MS + (n - 1) * PERIOD_MAX_MS + 17 * T_NS / 1e6 + TAIL_MS


def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("firmware %s does not exist yet (set KEYER_FW_DIR to a hand-in)" % p)
    return p


# ---------------------------------------------------------------- model

def model_edges(data, clk_hz, first_t=6, period_t=27, scale=1.0, tail_t=12):
    """The judge's own waveform: line low from cycle 0, the first start bit
    `first_t` transmission bits after reset (6 T = 5 ms), one frame every
    `period_t` T (27 T = 22.5 ms); `scale` stretches the bits inside a frame."""
    tc = clk_hz / 1200.0
    edges = [(0, 0)]
    t = first_t
    for d in data:
        bits = [1]
        for i in range(8):
            v = (d >> (7 - i)) & 1
            bits += [v, 1 - v]
        bits += [0]
        for k, v in enumerate(bits):
            c = int(round(t * tc + k * tc * scale))
            if edges[-1][1] != v:
                edges.append((c, v))
        t += period_t
    return edges, int(round((t + tail_t) * tc))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(bytes, problems): the 'Data: XX' annotations of sigrok's dsi, and a
    list of what else is wrong (a start bit with no data byte, an
    annotation that is not one of the decoder's own)."""
    anns = pj.decode(vcd, STACK)
    raw = pj.texts(anns, "Raw data")
    data = [int(t.split(":")[1], 16) for t in raw if t.startswith("Data:")]
    starts = [t for t in raw if t.startswith("Startbit")]
    problems = [a for a in anns if a.row not in ("Bits", "Raw data", "Fields")
                or "rror" in a.text or "arning" in a.text]
    if len(starts) != len(data):
        problems.append("%d start bits but %d data bytes (a frame of the wrong length)"
                        % (len(starts), len(data)))
    return bytes(data), problems


def vcd_of(path, edges, clk_hz, t_end=None):
    """A 1 us VCD of one pin's edges; it runs 10 ms past the last edge unless
    t_end is given (the decoder needs 2.5 T of quiet to end a frame)."""
    if t_end is None:
        t_end = edges[-1][0] + int(round(10e-3 * clk_hz))
    return pj.write_vcd(path, clk_hz, {"dsi": edges}, t_end, res_ns=1000)


def timing_problems(edges, clk_hz, n, grid_frac=0.01):
    """What breaks TASK.md's timing rules: [str]. `edges` is [(cycle, level)]
    from cycle 0 (reset). grid_frac is the allowed distance of an edge from
    its grid point, as a fraction of T."""
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    out = []
    if not edges or edges[0][1] != 0:
        return ["the line is not low at reset"]
    e = edges[1:]
    tol = grid_frac * T_NS
    starts = []
    i = 0
    while i < len(e):
        c, v = e[i]
        if v != 1:
            out.append("a falling edge at %.1f us outside a frame" % (ns(c) / 1e3))
            i += 1
            continue
        s = ns(c)
        starts.append(s)
        j = i + 1
        while j < len(e) and ns(e[j][0]) <= s + 17 * T_NS + tol:
            off = (ns(e[j][0]) - s) / T_NS
            k = round(off)
            if not 1 <= k <= 17 or abs(off - k) * T_NS > tol:
                out.append("frame at %.3f ms: an edge %.2f T after the start edge "
                           "(allowed: a whole number 1..17 of T, within %.1f us)" % (s / 1e6, off, tol / 1e3))
            j += 1
        if e[j - 1][1] != 0:
            out.append("frame at %.3f ms: the line is high after the last data bit" % (s / 1e6))
            # skip to the next rising edge so one fault is reported once
            while j < len(e) and e[j][1] != 1:
                j += 1
        i = j
    if len(starts) != n:
        out.append("%d frames for %d bytes" % (len(starts), n))
    if starts:
        first = starts[0] / 1e6
        if not FIRST_MIN_MS <= first <= FIRST_MAX_MS:
            out.append("first start edge at %.3f ms after reset (allowed %.0f to %.0f ms)"
                       % (first, FIRST_MIN_MS, FIRST_MAX_MS))
    for a, b in zip(starts, starts[1:]):
        p = b - a
        if p < PERIOD_MIN_MS * 1e6 - PERIOD_SLACK_NS or p > PERIOD_MAX_MS * 1e6:
            out.append("start edges %.3f ms apart at %.3f ms (allowed %.1f to %.1f ms)"
                       % (p / 1e6, a / 1e6, PERIOD_MIN_MS, PERIOD_MAX_MS))
    return out


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, path=None, ms=None):
    """The firmware at clk_hz with message() in its inbox: (rig, sent).
    Runs are cached per (path, clock, length)."""
    path = fw_file(path)
    sent = message()
    ms = ms or run_ms(len(sent))
    key = (path, clk_hz, ms)
    if key not in _RUNS:
        rig = pj.Rig(path, clk_hz)
        rig.send(sent)
        rig.run(cycles=int(ms * 1e-3 * clk_hz))
        _RUNS[key] = rig
    return _RUNS[key], sent


def first_start(edges):
    return next(c for c, v in edges if v == 1)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dsi_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dsi_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    e = rig.edges(PIN)
    got, problems = decoded(vcd_of(tmp_path / "dsi.vcd", e, clk_hz, rig.cycle))
    assert not problems, problems[:5]
    assert got == sent, "sent %s, sigrok read %s" % (sent.hex(), got.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dsi_timing(clk_hz):
    """TASK.md's timing: low from reset, first start edge 5 to 10 ms after
    reset, every edge of a frame on the grid k x 833.33 us from its start
    edge (within 1% of T), low after the last data bit, start edges 22.5 to
    25 ms apart, one frame per byte, no other edge."""
    rig, sent = run_fw(clk_hz)
    bad = timing_problems(rig.edges(PIN), clk_hz, len(sent))
    assert not bad, bad[:5]


@pj.need_sigrok()
def test_dsi_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, sent = run_fw(clk)
    e = rig.edges(PIN)
    s = first_start(e)
    t = clk / 1200.0
    broken = pj.invert(e, s + int(round(t)), s + int(round(3 * t)))     # D7 of the first frame
    got, _ = decoded(vcd_of(tmp_path / "b.vcd", broken, clk, rig.cycle))
    assert got != sent


@pj.need_sigrok()
def test_dsi_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    sent = message()
    edges, t_end = model_edges(sent, clk)
    assert timing_problems(edges, clk, len(sent)) == []
    got, problems = decoded(vcd_of(tmp_path / "m.vcd", edges, clk, t_end))
    assert got == sent and not problems, (got.hex(), problems[:5])
    s = first_start(edges)
    broken = pj.invert(edges, s + clk // 1200, s + 3 * clk // 1200)
    got, _ = decoded(vcd_of(tmp_path / "mb.vcd", broken, clk, t_end))
    assert got != sent
    # The timing check rejects what the decoder lets through.
    for kw in (dict(first_t=5), dict(period_t=26), dict(scale=1.05), dict(scale=0.95)):
        e2, _ = model_edges(sent, clk, **kw)
        assert timing_problems(e2, clk, len(sent)), kw
    e2, t2 = model_edges(sent, clk, period_t=19)               # 15.8 ms apart: decodes, too close
    assert decoded(vcd_of(tmp_path / "m2.vcd", e2, clk, t2))[0] == sent
    assert timing_problems(e2, clk, len(sent))
    # Why the first start bit waits: the decoder takes the recording's first
    # (low) sample as an edge and is blind for 2.5 T; a start at 2.0 ms is lost.
    e2, t2 = model_edges(sent, clk, first_t=2.4)
    assert decoded(vcd_of(tmp_path / "m3.vcd", e2, clk, t2))[0] != sent


@pj.need_sigrok()
def test_dsi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, sent = run_fw(clk, str(null), ms=FIRST_MAX_MS + PERIOD_MAX_MS + TAIL_MS)
    got, _ = decoded(vcd_of(tmp_path / "n.vcd", rig.edges(PIN), clk, rig.cycle))
    assert got != sent
    assert timing_problems(rig.edges(PIN), clk, len(sent))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, called with the board's 50 MHz): three dim
    levels at RTL_CLK_HZ (250 kHz; a transmission bit is then 208 cycles,
    the wire timing stays DSI's own). check() reads only rig.edges,
    rig.cycles and rig.clk_hz, so it also judges the AD3's recording."""
    clk = min(int(clk_hz), RTL_CLK_HZ)
    msg = bytes([0xA5, 0x00, 0xFF])
    cycles = int(run_ms(len(msg)) * 1e-3 * clk)

    def check(rig):
        e = rig.edges(PIN)
        # At 250 kHz a bit is 208 cycles, not 208.33: the grid drifts 22 us
        # over a frame, and the bench samples at 1 us; allow 5% of T.
        bad = timing_problems(e, rig.clk_hz, len(msg), grid_frac=0.05)
        assert not bad, bad[:5]
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(vcd_of(os.path.join(d, "rtl.vcd"), e, rig.clk_hz,
                                           e[-1][0] + rig.cycles(10e6)))
        assert not problems, problems[:5]
        assert got == msg, "sent %s, sigrok read %s" % (msg.hex(), got.hex())

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_dsi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_dsi_selfcheck_rtl_check(tmp_path):
    """rtl_case()'s check() on the judge's own waveform at 250 kHz, through
    an object that offers only what a bench recording offers."""
    case = rtl_case(50_000_000)
    clk = case["clk_hz"]
    msg = bytes(case["inbox"])
    tc = clk // 1200                                 # 208 cycles, as a firmware would round
    edges, _ = model_edges(msg, clk, scale=tc / (clk / 1200.0))

    class Rec:
        clk_hz = clk

        def edges(self, pin):
            assert pin == PIN
            return edges

        def ns(self, c):
            return c * 1e9 / clk

        def cycles(self, ns):
            return int(round(ns * clk / 1e9))

    case["check"](Rec())
    assert case["cycles"] < 200_000
