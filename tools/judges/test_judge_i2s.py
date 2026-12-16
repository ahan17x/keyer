"""Judge of catalogue protocol 24, `i2s` (docs/FACTORY.md): Keyer is the
master transmitter of a Philips I2S bus (TASK.md). It drives SCK, WS and SD,
streams 16-bit stereo frames from thread 0's inbox, and sends silence (a
frame of two zero words) whenever the inbox has no frame for it, so the
clock never stops once it has started.

What is checked:
- fits: 60 and 50 MHz (and the bench's 50 MHz with SCK_HZ = 125 kHz), at
  most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `i2s` decoder at the pinned commit reads the sent frames
  (silence frames left out), left before right, with no warning annotation;
- timing: what the decoder does not check, from the Philips specification
  (facts K24.x in facts.md): the SCK period inside 360 to 440 ns, HIGH and
  LOW at least 0.35 T, no pause, SD and WS changing at least one cycle after
  a rising edge and at least 0.2 T before the next, words of exactly 16 bits,
  a first clock with WS = 0 and SD = 0;
- broken: one SD bit inverted does not decode to the same frames;
- self-checks without firmware: the judge's own waveform passes, a broken
  copy fails, a firmware that only halts fails.
"""

import bisect
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "i2s.s"
SCK, WS, SD = 21, 22, 23           # uo5, uo6, uo7 (bench set, F-007)
PINS = {"sck": SCK, "ws": WS, "sd": SD}
SCK_HZ = 2_500_000                 # K24.9: the specification's example rate
T_MIN_NS, T_MAX_NS = 360.0, 440.0  # K24.9: 2.5 MHz +-10 %
BENCH_SCK_HZ = 125_000             # rtl_case at the board's clock: AD3 at 1 MS/s, 8 samples a period
STACK = ["i2s:sck=sck:ws=ws:sd=sd"]
WORD = 16


# ---------------------------------------------------------------- content

def messages():
    """Four messages of 1 to 4 stereo frames (L, R), random 16-bit words,
    never a frame of two zeros (that is silence)."""
    rng = random.Random(24)
    out = []
    for _ in range(4):
        frames = []
        for _ in range(rng.randrange(1, 5)):
            f = (rng.randrange(1 << 16), rng.randrange(1 << 16))
            if f == (0, 0):
                f = (0, 1)
            frames.append(f)
        out.append(frames)
    out[0][0] = (0x8000, 0x7FFF)    # the extremes of two's complement
    return out


def frame_bytes(frames):
    b = []
    for l, r in frames:
        b += [l >> 8, l & 0xFF, r >> 8, r & 0xFF]
    return b


def period_cycles(clk_hz, sck_hz=SCK_HZ):
    return clk_hz / sck_hz


# ---------------------------------------------------------------- edges

def level_at(edges, c):
    """The level of an edge list at cycle c (a change at c applies at c)."""
    i = bisect.bisect_right(edges, (c, 2))
    return edges[max(i - 1, 0)][1]


def rises_falls(sck):
    rises = [c for c, v in sck[1:] if v == 1]
    falls = [c for c, v in sck[1:] if v == 0]
    if sck[0][1] == 1:
        rises = [sck[0][0]] + rises
    return rises, falls


def words_from_edges(sck, ws, sd):
    """The bus read by the specification's rules, independently of sigrok:
    WS and SD at every SCK rising edge. Returns (words, problems): words as
    (channel, value, bits) of every complete word, a word ending at the rising
    edge where WS has changed (K24.5)."""
    rises, _ = rises_falls(sck)
    problems = []
    if not rises:
        return [], ["no rising edge on SCK"]
    if sck[0][1] != 0:
        problems.append("SCK is high at the start of the recording")
    w0, d0 = level_at(ws, rises[0]), level_at(sd, rises[0])
    if w0 != 0 or d0 != 0:
        problems.append("the first SCK rising edge has WS=%d SD=%d, not 0 and 0" % (w0, d0))
    words = []
    old = w0
    data = bits = 0
    for r in rises[1:]:
        w, d = level_at(ws, r), level_at(sd, r)
        data = (data << 1) | d
        bits += 1
        if w != old:
            words.append(("L" if old == 0 else "R", data, bits))
            data = bits = 0
            old = w
    for i, (ch, v, n) in enumerate(words):
        if n != WORD:
            problems.append("word %d (%s) has %d bits, not %d" % (i, ch, n, WORD))
            if len(problems) > 8:
                break
    return words, problems


def timing_problems(sck, ws, sd, clk_hz, t_end, t_min_ns=T_MIN_NS, t_max_ns=T_MAX_NS):
    """The timing the decoder does not check (K24.2, K24.7, K24.8, K24.9,
    K24.10), measured in cycles. Returns a list of problems."""
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    out = []
    rises, falls = rises_falls(sck)
    if len(rises) < 2:
        return ["fewer than two SCK rising edges"]
    for a, b in zip(rises, rises[1:]):
        t = b - a
        if not t_min_ns <= ns(t) <= t_max_ns:
            out.append("SCK period %d cycles (%.1f ns) at cycle %d, outside %g to %g ns" %
                       (t, ns(t), a, t_min_ns, t_max_ns))
            continue
        f = [x for x in falls if a < x < b]
        if len(f) != 1:
            out.append("SCK period at cycle %d has %d falling edges" % (a, len(f)))
            continue
        hi, lo = f[0] - a, b - f[0]
        if hi < 0.35 * t or lo < 0.35 * t:
            out.append("SCK HIGH %d / LOW %d cycles in a period of %d at cycle %d: below 0.35 T" %
                       (hi, lo, t, a))
    if ns(t_end - rises[-1]) > t_max_ns:
        out.append("SCK stops after cycle %d (%.0f ns before the end): the clock is continuous" %
                   (rises[-1], ns(t_end - rises[-1])))
    for name, e in (("WS", ws), ("SD", sd)):
        for c, _ in e[1:]:
            i = bisect.bisect_right(rises, c)
            prev, nxt = rises[:i][-1:], rises[i:i + 1]
            if not nxt:
                continue
            if prev:
                if c - prev[-1] < 1:
                    out.append("%s changes in the cycle of the SCK rising edge at %d (hold, K24.8)" % (name, c))
                    continue
                t = nxt[0] - prev[-1]
                if c - prev[-1] > 0.8 * t:
                    out.append("%s changes %d cycles after the rising edge at %d, more than 0.8 T = %.1f (K24.8)" %
                               (name, c - prev[-1], prev[-1], 0.8 * t))
            else:
                t = rises[1] - rises[0]
                if nxt[0] - c < 0.2 * t:
                    out.append("%s changes %d cycles before the first rising edge, less than 0.2 T" %
                               (name, nxt[0] - c))
        if len(out) > 20:
            break
    return out


# ---------------------------------------------------------------- decoding

def frames_of(words):
    """(L, R) pairs from a list of (channel, value): left first, alternating.
    A last lone left word is dropped (the recording ended inside a frame).
    Returns (frames, problems)."""
    problems = []
    frames = []
    for i in range(0, len(words) - 1, 2):
        (c0, v0), (c1, v1) = words[i], words[i + 1]
        if (c0, c1) != ("L", "R"):
            problems.append("words %d and %d are %s then %s, not L then R" % (i, i + 1, c0, c1))
            break
        frames.append((v0, v1))
    if len(words) % 2 and words[-1][0] != "L":
        problems.append("the last word is %s" % words[-1][0])
    return frames, problems


def sound(frames):
    """The frames that are not silence."""
    return [f for f in frames if f != (0, 0)]


def decoded(vcd):
    """(frames, problems): the (L, R) frames sigrok's i2s decoder reads, and
    any warning annotation or a word out of order."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "expected" in a.text]
    words = []
    for a in anns:
        t = a.text
        for ch, pre in (("L", "Left channel: "), ("R", "Right channel: ")):
            if t.startswith(pre):
                words.append((ch, int(t[len(pre):], 16)))
    frames, order = frames_of(words)
    return frames, problems + order


def recording(rig, path):
    return rig.vcd(path, PINS)


# ---------------------------------------------------------------- running

def run_fw(clk_hz, path=None, sck_hz=SCK_HZ):
    """Each message is sent when the one before has had time to play, so the
    stream has silence between messages. Returns (rig, sent frames)."""
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, {"SCK_HZ": sck_hz})
    per_frame = int(2 * WORD * period_cycles(clk_hz, sck_hz))
    rig.run(cycles=2 * per_frame)
    sent = []
    for frames in messages():
        rig.send(frame_bytes(frames))
        sent += frames
        rig.run(until=lambda r: r.pending() == 0, limit=64 * per_frame)
        rig.run(cycles=(len(frames) + 3) * per_frame)
    return rig, sent


def model_edges(stream, clk_hz, lead=40, half_hi=None, half_lo=None, d_after_fall=2, sck_hz=SCK_HZ):
    """The judge's own waveform: a leading clock with WS = 0 and SD = 0, then
    the 16-bit words of `stream` ((L, R) frames) MSB first, WS one clock ahead
    of each word's MSB, SD and WS changing `d_after_fall` cycles after SCK
    falls, then one more rising and falling edge that ends the last word.
    Returns ({sck, ws, sd}: edges, t_end)."""
    p = int(round(period_cycles(clk_hz, sck_hz)))
    hi = half_hi if half_hi is not None else p // 2
    lo = half_lo if half_lo is not None else p - hi
    words = [w for f in stream for w in f]
    nrise = 1 + WORD * len(words) + 1
    sck, ws, sd = [(0, 0)], [(0, 0)], [(0, 0)]

    def put(e, c, v):
        if e[-1][1] != v:
            e.append((c, v))

    for k in range(nrise):
        r = lead + k * (hi + lo)
        if k >= 1:
            # values for rise k, set after the fall of rise k-1
            c = r - lo + d_after_fall
            j = k - 1
            wi, b = j // WORD, j % WORD
            put(ws, c, (k // WORD) % 2)
            put(sd, c, (words[wi] >> (WORD - 1 - b)) & 1 if wi < len(words) else 0)
        put(sck, r, 1)
        put(sck, r + hi, 0)
    t_end = lead + nrise * (hi + lo)
    return {"sck": sck, "ws": ws, "sd": sd}, t_end


def model_stream():
    """Silence, the messages with silence between them, and silence after."""
    stream = [(0, 0)]
    sent = []
    for frames in messages():
        stream += frames + [(0, 0), (0, 0)]
        sent += frames
    return stream, sent


def first_sound_rise(sck, ws, sd):
    """The cycle of the SCK rising edge that carries the MSB of the first
    word that is not silence."""
    rises, _ = rises_falls(sck)
    words, _ = words_from_edges(sck, ws, sd)
    for i, (_, v, _) in enumerate(words):
        if v:
            return rises[1 + WORD * i]
    raise AssertionError("no word that is not silence")


def broken_sd(sck, ws, sd):
    r = first_sound_rise(sck, ws, sd)
    return pj.invert(sd, r - 2, r + 1)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz,sck_hz", [(60_000_000, SCK_HZ), (50_000_000, SCK_HZ),
                                           (50_000_000, BENCH_SCK_HZ)])
def test_i2s_fits(clk_hz, sck_hz):
    _, syms, _ = pj.assemble(pj.fw_path(FW), clk_hz)
    assert syms.get("SCK_HZ") == SCK_HZ, "i2s.s must define .equ SCK_HZ, %d" % SCK_HZ
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, {"SCK_HZ": sck_hz})
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz, {"SCK_HZ": sck_hz})
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_i2s_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    frames, problems = decoded(recording(rig, tmp_path / "i2s.vcd"))
    assert not problems, problems[:5]
    assert sound(frames) == sent, "sent %s, sigrok read %s" % (
        ["%04x:%04x" % f for f in sent], ["%04x:%04x" % f for f in frames])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_i2s_timing(clk_hz):
    rig, sent = run_fw(clk_hz)
    sck, ws, sd = rig.edges(SCK), rig.edges(WS), rig.edges(SD)
    words, problems = words_from_edges(sck, ws, sd)
    assert not problems, problems[:5]
    problems = timing_problems(sck, ws, sd, clk_hz, rig.cycle)
    assert not problems, problems[:5]
    frames, order = frames_of([(c, v) for c, v, _ in words])
    assert not order, order
    assert sound(frames) == sent


@pj.need_sigrok()
def test_i2s_broken(tmp_path):
    rig, sent = run_fw(pj.CLOCKS[0])
    sck, ws, sd = rig.edges(SCK), rig.edges(WS), rig.edges(SD)
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"sd": broken_sd(sck, ws, sd)})
    frames, _ = decoded(vcd)
    assert sound(frames) != sent


@pj.need_sigrok()
def test_i2s_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    stream, sent = model_stream()
    e, t_end = model_edges(stream, clk)
    frames, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, e, t_end))
    assert not problems and sound(frames) == sent, (problems[:5], frames)
    words, wp = words_from_edges(e["sck"], e["ws"], e["sd"])
    assert not wp and not timing_problems(e["sck"], e["ws"], e["sd"], clk, t_end)
    assert sound(frames_of([(c, v) for c, v, _ in words])[0]) == sent
    # one SD bit inverted: sigrok reads other frames
    b = dict(e, sd=broken_sd(e["sck"], e["ws"], e["sd"]))
    frames, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, b, t_end))
    assert sound(frames) != sent
    # the timing check catches a clock outside the window, a short HIGH, data
    # changing with the rising edge, and a clock that stops
    for kw in (dict(half_hi=10, half_lo=10), dict(half_hi=7, half_lo=17), dict(d_after_fall=12)):
        bad, t = model_edges(stream, clk, **kw)
        assert timing_problems(bad["sck"], bad["ws"], bad["sd"], clk, t), kw
    assert timing_problems(e["sck"], e["ws"], e["sd"], clk, t_end + 200)


@pj.need_sigrok()
def test_i2s_selfcheck_limits(tmp_path):
    """sigrok at the limits the sheet gives: the slowest and fastest period at
    50 MHz with the most uneven HIGH/LOW the rules allow, data changing late
    in the LOW phase or one cycle after the rising edge (synchronised with the
    leading edge, K24.6)."""
    stream, sent = model_stream()
    for clk, hi, lo, d in ((50_000_000, 8, 14, 9), (50_000_000, 10, 10, -9), (60_000_000, 13, 9, 1),
                           (60_000_000, 9, 13, 3), (60_000_000, 12, 12, -11)):
        e, t_end = model_edges(stream, clk, half_hi=hi, half_lo=lo, d_after_fall=d)
        assert not timing_problems(e["sck"], e["ws"], e["sd"], clk, t_end), (clk, hi, lo, d)
        frames, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, e, t_end))
        assert not problems and sound(frames) == sent, (clk, hi, lo, d, problems[:3])


class _Recording:
    """A recording offered the way tools/bench_catalogue.py's CaptureRig
    offers the AD3's: edges, vcd, ns, cycles, clk_hz."""

    def __init__(self, edges, clk_hz, t_end):
        self._e = edges
        self.clk_hz = clk_hz
        self.cycle = t_end

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin):
        return self._e[pin]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def test_i2s_selfcheck_bench():
    """rtl_case's check on the judge's own waveform: at 60 MHz, and at the
    bench's 50 MHz and 125 kHz SCK sampled the way the AD3 samples it (1 MS/s);
    a waveform of other frames fails it."""
    for clk in (60_000_000, 50_000_000):
        case = rtl_case(clk)
        sck_hz = case["symbols"]["SCK_HZ"]
        stream = [(0, 0)] + RTL_FRAMES + [(0, 0)]
        e, t_end = model_edges(stream, clk, sck_hz=sck_hz, d_after_fall=3)
        if clk != pj.CLOCKS[0]:
            q = clk // 1_000_000                       # one AD3 sample, in cycles

            def sample(edges):
                out = []
                for c, v in edges:
                    c = -(-c // q) * q
                    if out and out[-1][0] == c:
                        out.pop()
                    if not out or out[-1][1] != v:
                        out.append((c, v))
                return out
            e = {n: sample(x) for n, x in e.items()}
        rec = _Recording({PINS[n]: x for n, x in e.items()}, clk, t_end)
        case["check"](rec)
        bad, t_end = model_edges([(0, 0)] + RTL_FRAMES[:-1] + [(1, 2)], clk, sck_hz=sck_hz)
        with pytest.raises(AssertionError):
            case["check"](_Recording({PINS[n]: x for n, x in bad.items()}, clk, t_end))


@pj.need_sigrok()
def test_i2s_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent = run_fw(pj.CLOCKS[0], str(null))
    frames, _ = decoded(recording(rig, tmp_path / "n.vcd"))
    assert sound(frames) != sent
    _, problems = words_from_edges(rig.edges(SCK), rig.edges(WS), rig.edges(SD))
    assert problems


# ---------------------------------------------------------------- RTL and bench

RTL_FRAMES = [(0x4B65, 0x7965), (0x8000, 0x7FFF), (0xFFFF, 0x0001)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, 60 MHz, SCK 2.5 MHz) and
    the bench run (tools/bench_catalogue.py at the board's 50 MHz, SCK
    125 kHz so the AD3's 1 MS/s gives 8 samples a period; K24.10: every
    timing rule is relative to T). Three frames in the inbox before the run."""
    clk = clk_hz
    sck_hz = SCK_HZ if clk == pj.CLOCKS[0] else BENCH_SCK_HZ
    msg = list(RTL_FRAMES)
    per = period_cycles(clk, sck_hz)

    def check(rig):
        sck, ws, sd = rig.edges(SCK), rig.edges(WS), rig.edges(SD)
        words, problems = words_from_edges(sck, ws, sd)
        assert not problems, problems[:5]
        mine, order = frames_of([(c, v) for c, v, _ in words])
        assert not order, order
        assert sound(mine) == msg, "sent %s, the edges read %s" % (msg, mine)
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            frames, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert sound(frames) == msg, "sent %s, sigrok read %s" % (msg, frames)

    return dict(fw=FW, clk_hz=clk, symbols={"SCK_HZ": sck_hz}, inbox=frame_bytes(msg), models=[],
                cycles=int(400 + (2 + 2 * WORD * (len(msg) + 2)) * per), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [60_000_000, 50_000_000])
def test_i2s_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (and at the bench's 50 MHz)."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    # the firmware honours SCK_HZ (the bench's 125 kHz): every period within 10 %
    t_ns = 1e9 / case["symbols"]["SCK_HZ"]
    problems = timing_problems(rig.edges(SCK), rig.edges(WS), rig.edges(SD), case["clk_hz"], rig.cycle,
                               0.9 * t_ns, 1.1 * t_ns)
    assert not problems, problems[:5]
