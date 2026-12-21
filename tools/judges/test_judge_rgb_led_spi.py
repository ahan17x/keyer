"""Judge of catalogue protocol T2-47, rgb_led_spi (docs/FACTORY.md): Keyer as
the controller of a WS2801 RGB LED string, two wires (SCK on uo5, MOSI on
uo6), 24 bits per LED, red then green then blue, most significant bit
first, latched by SCK held low for more than 500 us.

sigrok's `spi` (mode 0, MSB first, 8-bit words, no CS#) and `rgb_led_spi`
stacked on it must read every LED colour sent, with no warning; the timing
the decoders do not check (phase lengths, MOSI only while SCK is low, the
latch gap, the outbox report) is measured on the edges. Facts: KT47.n in
facts.md (SKT47.1 is the WS2801 datasheet).
"""

import functools
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "rgb_led_spi.s"
SCK = 21                   # uo5
MOSI = 22                  # uo6
PINS = {"sck": SCK, "mosi": MOSI}
STACK = ["spi:clk=sck:mosi=mosi:cpol=0:cpha=0:bitorder=msb-first:wordsize=8", "rgb_led_spi"]
GOOD_ROWS = {("spi", "MOSI bits"), ("spi", "MOSI data"), ("rgb_led_spi", "rgb")}

PHASE_MIN_NS = 5_000       # each SCK high and low phase inside a frame: 100 kHz at most
PHASE_MAX_NS = 7_500       # ... and at most 7.5 us (TASK.md: the rate)
LATCH_NS = 500_000         # SCK low for more than this latches (KT47.2)
SETUP_NS = 1_000           # MOSI settles this long before a rising edge
START_NS = 600_000         # run allowance before the first frame (> 500 us from reset)
LED_NS = 24 * 2 * PHASE_MAX_NS     # 360 us: one LED at the slowest allowed phases
FRAME_TAIL_NS = 600_000    # latch and outbox report after each frame
RTL_TAIL_NS = 100_000      # the RTL/bench run stops this long after the slowest last bit
MAX_LEDS = 8


# ---------------------------------------------------------------- messages

def frames():
    """Four frames of LEDs (1, 8 and two random counts), random colours."""
    rng = random.Random(47)
    sizes = [1, MAX_LEDS, rng.randint(2, 7), rng.randint(2, 7)]
    rng.shuffle(sizes)
    return [bytes(rng.randrange(256) for _ in range(3 * n)) for n in sizes]


def inbox(frs):
    out = []
    for f in frs:
        out += [len(f) // 3] + list(f)
    return out


def colours(frs):
    return ["#%02x%02x%02x" % tuple(f[i:i + 3]) for f in frs for i in range(0, len(f), 3)]


def run_ns(frs):
    """How long a decode run lasts at most (TASK.md: run length)."""
    return START_NS + sum(len(f) // 3 * LED_NS + FRAME_TAIL_NS for f in frs)


def cyc(ns, clk_hz):
    return ns * clk_hz / 1e9


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(colours, problems): the rgb_led_spi texts, and every annotation of
    any layer outside the bit, byte and colour rows (spi's warnings)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if (a.pd.rsplit("-", 1)[0], a.row) not in GOOD_ROWS]
    return pj.texts(anns, "rgb", "rgb_led_spi"), problems


# ---------------------------------------------------------------- timing

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(sck, mosi, t_end, clk_hz, sizes, out, out_at):
    """Every rule of TASK.md the decoders do not check. sck, mosi: edge lists
    from reset; t_end: the cycle the recording ends; sizes: LEDs per frame;
    out, out_at: the outbox bytes and the cycle each reached the host."""
    p = []
    us = lambda n: n * 1e6 / clk_hz            # noqa: E731
    lo, hi = cyc(PHASE_MIN_NS, clk_hz) - 1, cyc(PHASE_MAX_NS, clk_hz) + 1
    latch = cyc(LATCH_NS, clk_hz)
    if sck[0][1] != 0:
        p.append("SCK is high at reset")
    fr = []
    ph = pj.pulses(sck, t_end)
    for i, (s, n, v) in enumerate(ph):
        last = i == len(ph) - 1
        if v == 1:
            if last:
                p.append("SCK is still high when the run ends (cycle %d)" % t_end)
            elif not lo <= n <= hi:
                p.append("SCK high for %.3f us at %.3f us (5 to 7.5 us)" % (us(n), us(s)))
            if not fr:
                fr.append(dict(first_rise=s, rises=0))
            fr[-1]["rises"] += 1
            fr[-1]["last_fall"] = s + n
            continue
        if last:
            if fr and n <= latch:
                p.append("the run ended %.1f us after the last frame's last falling edge "
                         "(the latch needs SCK low for more than 500 us, then the outbox byte)" % us(n))
            break
        if s == 0:
            if n <= latch:
                p.append("the first rising edge of SCK is %.1f us after reset: SCK must stay low "
                         "for more than 500 us from reset before the first frame" % us(n))
            fr.append(dict(first_rise=s + n, rises=0))
        elif n > latch:
            fr.append(dict(first_rise=s + n, rises=0))
        elif lo <= n <= hi:
            pass                                   # a low phase inside a frame
        else:
            p.append("SCK low for %.3f us at %.3f us: inside a frame 5 to 7.5 us, between frames "
                     "more than 500 us" % (us(n), us(s)))
    got = [f["rises"] for f in fr]
    want = [24 * n for n in sizes]
    if got != want:
        p.append("rising edges of SCK per frame %s, expected %s (24 per LED)" % (got, want))
    rises = [c for c, v in sck if v == 1]
    setup = cyc(SETUP_NS, clk_hz) - 1
    for c, v in mosi[1:]:
        if level_at(sck, c) == 1:
            p.append("MOSI changed at %.3f us while SCK was high" % us(c))
        nxt = next((r for r in rises if r >= c), None)
        if nxt is not None and nxt - c < setup:
            p.append("MOSI changed %.3f us before a rising edge of SCK (at least 1 us)" % us(nxt - c))
    if list(out) != list(sizes):
        p.append("outbox %s, expected the LED count of each frame %s" % (list(out), list(sizes)))
    for i, t in enumerate(out_at[:len(fr)]):
        if "last_fall" in fr[i] and t - fr[i]["last_fall"] <= latch:
            p.append("outbox byte %d came %.1f us after its frame's last falling edge (more than 500 us)"
                     % (i, us(t - fr[i]["last_fall"])))
        if i + 1 < len(fr) and t >= fr[i + 1]["first_rise"]:
            p.append("outbox byte %d came after the next frame had started" % i)
    return p


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(frs, clk_hz, slow=False):
    """A WS2801 controller the way TASK.md asks. slow=False: 5 us phases,
    MOSI changes on the falling edge; slow=True: 7.5 us phases, MOSI changes
    1 us before the rising edge. Returns (sck, mosi, t_end, out, out_at)."""
    half = int(cyc(PHASE_MAX_NS if slow else PHASE_MIN_NS, clk_hz))
    setup = int(cyc(SETUP_NS, clk_hz))
    sck, mosi = [(0, 0)], [(0, 0)]
    out, out_at = [], []
    t = int(cyc(LATCH_NS + 20_000, clk_hz))
    for f in frs:
        for b in f:
            for i in range(8):
                v = (b >> (7 - i)) & 1
                tm = t + half - setup if slow else t
                if mosi[-1][1] != v:
                    mosi.append((tm, v))
                sck.append((t + half, 1))
                sck.append((t + 2 * half, 0))
                t += 2 * half
        t += int(cyc(LATCH_NS + 10_000, clk_hz))
        out.append(len(f) // 3)
        out_at.append(t)
        t += int(cyc(20_000, clk_hz))
    return sck, mosi, t, out, out_at


# ---------------------------------------------------------------- running the firmware

def fw_file(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been handed in (set KEYER_FW_DIR)" % path)
    return path


@functools.lru_cache(maxsize=None)
def _run(clk_hz, path):
    rig = pj.Rig(path, clk_hz)
    frs = frames()
    rig.send(inbox(frs))
    rig.run(until=lambda r: len(r.out[0]) >= len(frs), limit=rig.cycles(run_ns(frs)))
    return rig, frs


def run_fw(clk_hz, path=None):
    return _run(clk_hz, fw_file(path))


def fw_timing(rig, frs):
    return timing_problems(rig.edges(SCK), rig.edges(MOSI), rig.cycle, rig.clk_hz,
                           [len(f) // 3 for f in frs], rig.out[0], rig.out_at[0])


# ---------------------------------------------------------------- tests

_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", list(pj.CLOCKS) + [None])
def test_rgb_led_spi_fits(clk_hz):
    """At most 256 words at 60 and 50 MHz; --check-timing at 60 MHz, 50 MHz
    and with no -D has 0 faults and no LATE, UNBOUNDED or LIMIT line, waived
    or not."""
    path = fw_file()
    if clk_hz is None:
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not _FAULT.search(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rgb_led_spi_decodes(clk_hz, tmp_path):
    rig, frs = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert not problems, problems[:5]
    assert got == colours(frs), "sent %s, sigrok read %s" % (colours(frs), got)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rgb_led_spi_timing(clk_hz):
    rig, frs = run_fw(clk_hz)
    p = fw_timing(rig, frs)
    assert not p, "\n".join(p[:10])


@pj.need_sigrok()
def test_rgb_led_spi_broken(tmp_path):
    """MOSI inverted around the first rising edge of SCK: the first LED's
    red bit 7 flips, so sigrok must read other colours."""
    rig, frs = run_fw(pj.CLOCKS[0])
    first = next(c for c, v in rig.edges(SCK) if v == 1)
    d = rig.cycles(2_000)
    broken = pj.invert(rig.edges(MOSI), first - d, first + d)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken}))
    assert got != colours(frs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("slow", [False, True])
def test_rgb_led_spi_selfcheck_model(clk_hz, slow, tmp_path):
    """The judge's own waveform at both ends of the allowed timing passes the
    decode and timing checks; a flipped MOSI bit fails the decode and a
    400 us latch gap fails the timing check."""
    frs = frames()
    sizes = [len(f) // 3 for f in frs]
    sck, mosi, t_end, out, out_at = model_edges(frs, clk_hz, slow)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, {"sck": sck, "mosi": mosi}, t_end))
    assert not problems, problems[:5]
    assert got == colours(frs)
    p = timing_problems(sck, mosi, t_end, clk_hz, sizes, out, out_at)
    assert not p, p
    first = sck[1][0]
    broken = pj.invert(mosi, first - int(cyc(2_000, clk_hz)), first + int(cyc(2_000, clk_hz)))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, {"sck": sck, "mosi": broken}, t_end))
    assert got != colours(frs)
    # The second frame moved 150 us earlier: its gap is under 500 us.
    n0 = 1 + 48 * sizes[0]
    shift = int(cyc(150_000, clk_hz))
    sck2 = sck[:n0] + [(c - shift, v) for c, v in sck[n0:]]
    m0 = sck[n0][0] - int(cyc(PHASE_MAX_NS, clk_hz))
    mosi2 = [(c, v) if c < m0 else (c - shift, v) for c, v in mosi]
    at2 = out_at[:1] + [c - shift for c in out_at[1:]]
    assert timing_problems(sck2, mosi2, t_end - shift, clk_hz, sizes, out, at2)


@pj.need_sigrok()
def test_rgb_led_spi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, frs = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != colours(frs)
    assert fw_timing(rig, frs)


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = [3, 0x4B, 0x65, 0x79, 0xFF, 0x00, 0x80, 0x01, 0x7E, 0xC3]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the FPGA bench run (tools/bench_catalogue.py,
    at the board's 50 MHz): one frame of three LEDs, in thread 0's inbox
    before the run. SCK runs at 100 kHz or slower, which a 1 MS/s analyser
    resolves. The run stops 100 us after the last bit at the slowest allowed
    phases; the latch and the outbox byte are not part of it."""
    want = colours([bytes(RTL_MSG[1:])])

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    n = RTL_MSG[0]
    cycles = int(round((START_NS + n * LED_NS + RTL_TAIL_NS) * clk_hz / 1e9))
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(RTL_MSG), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_rgb_led_spi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
