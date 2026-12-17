"""Judge for catalogue protocol 14, `caliper`: the clock and data serial
output of cheap digital calipers (TASK.md, facts K14.*).

Keyer is the caliper. The host puts 24-bit readings (3 bytes each, least
significant byte first) in thread 0's inbox; the firmware clocks each one
out on CLK = uio4 and DATA = uio5, 24 bits least significant first, DATA
valid at every CLK rising edge, CLK idle high, about 90 kHz, packets at
least 20 ms apart. sigrok's `caliper` decoder at the pinned commit reads
the recording; this judge also checks the timing the decoder does not
check (bit period, phase lengths, DATA setup and hold, packet spacing, the
bits the decoder ignores) on the edges in cycles.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "caliper.s"
CLK = 4                    # uio4 (bench set, F-007)
DATA = 5                   # uio5
PINS = {"clk": CLK, "data": DATA}
STACK = ["caliper:clk=clk:data=data"]   # decoder defaults: timeout_ms=10, unit=keep, changes=no

# Limits (TASK.md), in microseconds unless named otherwise.
BIT_MIN_US, BIT_MAX_US = 11.0, 13.0      # CLK rise-to-rise and fall-to-fall in a packet (K14.2)
PHASE_MIN_US = 4.0                       # CLK low and CLK high inside a packet
SETUP_HOLD_US = 2.0                      # no DATA edge this close to a CLK rising edge
SPACING_MIN_US, SPACING_MAX_US = 20_000.0, 20_500.0   # packet start to start (K14.3)
FIRST_MAX_US = 100.0                     # first packet after its third byte is in the inbox
PACKET_GAP_US = 1000.0                   # CLK idle longer than this separates packets


def messages():
    """Five 24-bit readings: the four sign/unit cases with random other bits
    (bits 16-19, 21, 22 included, which the decoder ignores), and all ones."""
    rng = random.Random(14)
    out = []
    for flags in (0x000000, 0x100000, 0x800000, 0x900000):
        out.append((rng.getrandbits(24) & ~0x900000) | flags)
    out.append(0xFFFFFF)
    return out


def to_bytes(words):
    return bytes(b for w in words for b in (w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF))


def ann_text(word):
    """What the decoder shows for one packet (pd.py, unit=keep), K14.6."""
    number = word & 0xFFFF
    negative = bool((word >> 20) & 1)
    is_inch = bool((word >> 23) & 1)
    if negative:
        number = -number
    number = number / 2000 if is_inch else number / 100
    return "{}{}".format(number, "in" if is_inch else "mm")


def half_cycles(clk_hz):
    """Half a bit of the judge's own waveform: 90 kHz clock (K14.2)."""
    return round(clk_hz / 180_000)


def us(clk_hz, cycles):
    return cycles * 1e6 / clk_hz


# ---------------------------------------------------------------- checks

def decode_problems(vcd, words):
    """[] if sigrok's caliper decoder reads exactly the packets `words`,
    with no warning; otherwise what went wrong."""
    anns = pj.decode(vcd, STACK)
    warn = [a for a in anns if a.row == "Warnings"]
    got = pj.texts(anns, "Measurements")
    want = [ann_text(w) for w in words]
    out = []
    if warn:
        out.append("decoder warnings: %s" % [a.text for a in warn[:5]])
    if got != want:
        out.append("sent %s, sigrok read %s (rows %s)" % (want, got, pj.rows(anns)))
    return out


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def packets(clk_edges, clk_hz):
    """CLK edges after the start, grouped into packets by idle time."""
    gap = clk_hz * PACKET_GAP_US / 1e6
    groups = []
    for c, v in clk_edges[1:]:
        if not groups or c - groups[-1][-1][0] > gap:
            groups.append([])
        groups[-1].append((c, v))
    return groups


def bit_problems(clk_edges, data_edges, words):
    """The 24 bits at each packet's CLK rising edges, least significant
    first, must be the words sent (all 24 bits, also those the decoder
    ignores), and the CLK line must start high."""
    out = []
    if clk_edges[0][1] != 1:
        out.append("CLK starts low (it must be high from the first cycle)")
    rises = [c for c, v in clk_edges[1:] if v == 1]
    got = []
    for i in range(0, len(rises) - len(rises) % 24, 24):
        got.append(sum(level_at(data_edges, c) << k for k, c in enumerate(rises[i:i + 24])))
    if len(rises) != 24 * len(words) or got != list(words):
        out.append("%d CLK rising edges for %d packets; read %s, sent %s"
                   % (len(rises), len(words), ["%06x" % w for w in got], ["%06x" % w for w in words]))
    return out


def timing_problems(clk_edges, data_edges, clk_hz, n_packets, first_by):
    """What the decoder does not check, measured on the edges in cycles.
    first_by: the cycle by which the first packet's third byte was in the
    inbox."""
    out = []
    groups = packets(clk_edges, clk_hz)
    if len(groups) != n_packets:
        out.append("%d packets on CLK, %d sent" % (len(groups), n_packets))
    for k, g in enumerate(groups):
        lv = [v for _, v in g]
        if len(g) != 48 or lv != [0, 1] * 24:
            out.append("packet %d: %d CLK edges, not 24 low pulses" % (k, len(g)))
            continue
        cs = [c for c, _ in g]
        for i in range(24):
            low = us(clk_hz, cs[2 * i + 1] - cs[2 * i])
            if low < PHASE_MIN_US:
                out.append("packet %d bit %d: CLK low %.2f us < %.1f" % (k, i, low, PHASE_MIN_US))
            if i < 23:
                high = us(clk_hz, cs[2 * i + 2] - cs[2 * i + 1])
                if high < PHASE_MIN_US:
                    out.append("packet %d bit %d: CLK high %.2f us < %.1f" % (k, i, high, PHASE_MIN_US))
                for j in (0, 1):
                    p = us(clk_hz, cs[2 * i + 2 + j] - cs[2 * i + j])
                    if not BIT_MIN_US <= p <= BIT_MAX_US:
                        out.append("packet %d bit %d: CLK period %.2f us outside %.1f-%.1f"
                                   % (k, i, p, BIT_MIN_US, BIT_MAX_US))
    starts = [g[0][0] for g in groups]
    if starts and us(clk_hz, starts[0] - first_by) > FIRST_MAX_US:
        out.append("first packet %.1f us after its bytes, more than %.0f"
                   % (us(clk_hz, starts[0] - first_by), FIRST_MAX_US))
    for a, b in zip(starts, starts[1:]):
        s = us(clk_hz, b - a)
        if not SPACING_MIN_US <= s <= SPACING_MAX_US:
            out.append("packets %.1f us apart (start to start), outside %.0f-%.0f"
                       % (s, SPACING_MIN_US, SPACING_MAX_US))
    rises = [c for c, v in clk_edges[1:] if v == 1]
    lim = clk_hz * SETUP_HOLD_US / 1e6
    import bisect
    for c, _ in data_edges[1:]:
        i = bisect.bisect_left(rises, c)
        near = [abs(c - rises[j]) for j in (i - 1, i) if 0 <= j < len(rises)]
        if near and min(near) < lim:
            out.append("DATA edge at cycle %d is %.2f us from a CLK rising edge (< %.1f)"
                       % (c, us(clk_hz, min(near)), SETUP_HOLD_US))
    return out[:20]


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(words, clk_hz, first=None, spacing_us=20_200.0, half=None):
    """CLK idle high; per bit CLK falls and DATA takes the bit, half a bit
    later CLK rises (the decoder samples there); packets spacing_us apart."""
    h = half or half_cycles(clk_hz)
    t = first if first is not None else round(clk_hz * 20e-6)
    clk, data = [(0, 1)], [(0, 1)]
    for w in words:
        c = t
        for i in range(24):
            clk.append((c, 0))
            v = (w >> i) & 1
            if data[-1][1] != v:
                data.append((c, v))
            clk.append((c + h, 1))
            c += 2 * h
        t += round(clk_hz * spacing_us / 1e6)
    t_end = clk[-1][0] + round(clk_hz * 100e-6)
    return clk, data, t_end


# ---------------------------------------------------------------- running the firmware

_runs = {}


def cycles_for(n):
    """Cycles at 1 Hz scale: first packet, n-1 spacings, one packet, margin (s)."""
    return (FIRST_MAX_US + (n - 1) * SPACING_MAX_US + 24 * BIT_MAX_US + 200.0) / 1e6


def run_fw(clk_hz, path=None):
    """Run the firmware with all the messages; cached per clock."""
    key = (clk_hz, path)
    if key not in _runs:
        fw = path or pj.fw_path(FW)
        if not os.path.exists(fw):
            pytest.fail("%s does not exist yet (the firmware is the writer's hand-in)" % fw)
        rig = pj.Rig(fw, clk_hz)
        words = messages()
        rig.send(to_bytes(words))
        rig.run(cycles=round(clk_hz * cycles_for(len(words))))
        _runs[key] = (rig, words)
    return _runs[key]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_caliper_fits(clk_hz):
    fw = pj.fw_path(FW)
    assert os.path.exists(fw), "%s does not exist yet" % fw
    _, _, words = pj.assemble(fw, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_caliper_decodes(clk_hz, tmp_path):
    rig, words = run_fw(clk_hz)
    probs = decode_problems(rig.vcd(tmp_path / "c.vcd", PINS), words)
    assert not probs, probs


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_caliper_timing(clk_hz):
    rig, words = run_fw(clk_hz)
    ce, de = rig.edges(CLK), rig.edges(DATA)
    probs = bit_problems(ce, de, words)
    probs += timing_problems(ce, de, clk_hz, len(words), 3 * pj.HOST_GAP)
    assert not probs, probs


@pj.need_sigrok()
def test_caliper_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, words = run_fw(clk)
    rise = next(c for c, v in rig.edges(CLK)[1:] if v == 1)    # bit 0 of the first packet
    w = rig.cycles(1000)
    broken = pj.invert(rig.edges(DATA), rise - w, rise + w)
    probs = decode_problems(rig.vcd(tmp_path / "b.vcd", PINS, edges={"data": broken}), words)
    assert probs, "a recording with bit 0 of the first packet inverted still decodes to the messages"


@pj.need_sigrok()
def test_caliper_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS:
        words = messages()
        ce, de, t_end = model_edges(words, clk)
        vcd = pj.write_vcd(tmp_path / "m.vcd", clk, {"clk": ce, "data": de}, t_end)
        assert not decode_problems(vcd, words)
        assert not bit_problems(ce, de, words)
        first_by = round(clk * 20e-6)
        assert not timing_problems(ce, de, clk, len(words), first_by)
        rise = ce[2][0]
        w = round(clk * 1e-6)
        broken = pj.invert(de, rise - w, rise + w)
        vcd = pj.write_vcd(tmp_path / "mb.vcd", clk, {"clk": ce, "data": broken}, t_end)
        assert decode_problems(vcd, words)
        assert bit_problems(ce, broken, words)
        # the timing check catches a packet too soon and a bit too fast
        ce2, de2, _ = model_edges(words, clk, spacing_us=19_000.0)
        assert timing_problems(ce2, de2, clk, len(words), first_by)
        ce3, de3, _ = model_edges(words, clk, half=round(clk * 5e-6))
        assert timing_problems(ce3, de3, clk, len(words), first_by)


@pj.need_sigrok()
def test_caliper_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig = pj.Rig(str(null), clk)
    words = messages()
    rig.send(to_bytes(words))
    rig.run(cycles=rig.cycles(1_000_000))
    assert decode_problems(rig.vcd(tmp_path / "n.vcd", PINS), words)
    assert bit_problems(rig.edges(CLK), rig.edges(DATA), words)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one packet, -123.45 mm.
    No line models: the pull-ups on uio4 and uio5 hold CLK high until the
    firmware drives it."""
    clk = clk_hz
    word = 0x103039             # 12345, sign bit 20, mm
    msg = to_bytes([word])

    def check(rig):
        ce, de = rig.edges(CLK), rig.edges(DATA)
        probs = bit_problems(ce, de, [word])
        if pj.sigrok_ready():
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                probs += decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), [word])
        assert not probs, probs

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=round(clk * (FIRST_MAX_US + 24 * BIT_MAX_US + 60.0) / 1e6),
                pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_caliper_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    fw = pj.fw_path(case["fw"])
    assert os.path.exists(fw), "%s does not exist yet" % fw
    rig = pj.Rig(fw, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
