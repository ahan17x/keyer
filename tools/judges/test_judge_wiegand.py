"""Judge for catalogue protocol 5, `wiegand` (the Wiegand interface). The
firmware's writer never sees this file; the task sheet is TASK.md.

Keyer is the reader: it sends frames of bits to an access-control panel on
two open-drain lines, DATA0 on uio4 (pin 4) and DATA1 on uio5 (pin 5),
idle high through the pull-ups. A 0 is a 40 us low pulse on DATA0, a 1 the
same on DATA1, one pulse every 2 ms, and at least 10 ms of idle between
frames (facts K5.1 to K5.7 in facts.md).

Host interface: thread 0's inbox gets, per frame, a count byte N (1 to 64)
and then ceil(N / 8) bytes holding the bits, first bit in bit 7 of the first
byte; unused low bits of the last byte are filler and must not be sent. Once
a frame's last pulse has ended, the firmware pushes N to its outbox.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `wiegand` decoder (active=low, bitwidth_ms=4) reads every
  frame as sent, with no `invalid` state; the judge's own panel model
  (protomodels_wiegand.Receiver) reads the same with no error, and the core
  never drives a line high; the outbox holds the bit counts;
- timing: pulse width 40 +- 1 us, pulse starts 2000 +- 10 us apart inside a
  frame, at least 10 ms of idle between frames, never both lines low;
- broken: a recording with one DATA0 pulse removed does not decode the same.

The decoder samples the VCD at 1 us (RES_NS): its `wait()` has no conditions,
so it runs Python once per sample, and 1 ns samples would take minutes.
"""

import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proto_judge as pj  # noqa: E402
import protomodels_wiegand as wm  # noqa: E402

FW = "wiegand.s"
D0, D1 = wm.D0_PIN, wm.D1_PIN          # uio4, uio5 (bench pins 4 and 5)
PINS = {"d0": D0, "d1": D1}
TPW_US, TPW_TOL_US = 40.0, 1.0         # K5.5 (HID default), inside K5.3's 30 to 50 us
TPI_US, TPI_TOL_US = 2000.0, 10.0      # K5.5 (HID default), inside K5.4's 1.8 to 2.2 ms
GAP_US = 10000.0                       # idle between frames (judge's choice, > the decoder's 4 ms)
FRAME_SPLIT_US = 3000.0                # pulse starts further apart than this: a new frame
BITWIDTH_MS = 4                        # decoder option: must exceed Tpi, below the gap
RES_NS = 1000
STACK = ["wiegand:d0=d0:d1=d1:active=low:bitwidth_ms=%d" % BITWIDTH_MS]
MAX_BITS = 64


# ---------------------------------------------------------------- messages

def messages():
    """Bit lists: a 26-bit H10301 frame (K5.7, K5.13), a short and a long random one."""
    rng = random.Random(5)
    return [wm.make26(rng.randrange(256), rng.randrange(65536)),
            [rng.randrange(2) for _ in range(rng.randint(1, 12))],
            [rng.randrange(2) for _ in range(rng.randint(30, 40))]]


def messages_50():
    """At 50 MHz: one frame of the longest length."""
    rng = random.Random(55)
    return [[rng.randrange(2) for _ in range(MAX_BITS)]]


def host_bytes(bits, fill=0b10110):
    """N, then the bits packed first-bit-in-bit-7; the unused low bits of the
    last byte get filler the firmware must not send."""
    n = len(bits)
    pad = (-n) % 8
    padded = list(bits) + [(fill >> (i % 5)) & 1 for i in range(pad)]
    out = [n]
    for i in range(0, len(padded), 8):
        v = 0
        for b in padded[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return out


def text(bits):
    return "".join(str(b) for b in bits)


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, clk_hz, tpw_us=TPW_US, tpi_us=TPI_US, gap_us=GAP_US, lead_us=500.0):
    """({"d0": edges, "d1": edges}, t_end) of a reader sending msgs."""
    c = lambda us: int(round(us * clk_hz / 1e6))  # noqa: E731
    d = {"d0": [(0, 1)], "d1": [(0, 1)]}
    t = lead_us
    for bits in msgs:
        for i, b in enumerate(bits):
            s = t + i * tpi_us
            d["d1" if b else "d0"] += [(c(s), 0), (c(s + tpw_us), 1)]
        t = s + tpw_us + gap_us
    return d, c(t)


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(frames as bit strings, problems) from sigrok's wiegand decoder."""
    anns = pj.decode(vcd, STACK)
    frames, problems = [], []
    for a in anns:
        if a.row != "Stream states":
            continue
        parts = a.text.split()
        if len(parts) == 3 and parts[1] == "bits":
            frames.append(parts[2])
        else:
            problems.append(a)
    return frames, problems


def pulse_list(e0, e1):
    """[(start, end, bit)] of the low pulses on both lines, by start; a pulse
    still low at the end has end None."""
    out = []
    for e, bit in ((e0, 0), (e1, 1)):
        for i, (c, v) in enumerate(e):
            if v == 0:
                end = e[i + 1][0] if i + 1 < len(e) else None
                out.append((c, end, bit))
    return sorted(out)


def timing_problems(e0, e1, clk_hz, msgs):
    """Everything the decoder does not check, on two edge lists in cycles.
    Returns a list of problems (empty when the recording is right)."""
    us = lambda cyc: cyc * 1e6 / clk_hz  # noqa: E731
    bad = []
    if e0[0][1] != 1 or e1[0][1] != 1:
        bad.append("a line is not high at the start")
    if e0[-1][1] != 1 or e1[-1][1] != 1:
        bad.append("a line is not high at the end")
    pulses = pulse_list(e0, e1)
    for s, e, _ in pulses:
        if e is None:
            bad.append("a pulse at %d never ends" % s)
        elif abs(us(e - s) - TPW_US) > TPW_TOL_US:
            bad.append("pulse width %.3f us at cycle %d (%.0f +- %.0f)" % (us(e - s), s, TPW_US, TPW_TOL_US))
    for (s0, e0_, _), (s1, _, _) in zip(pulses, pulses[1:]):
        if e0_ is None or s1 < e0_:
            bad.append("both lines low at cycle %d" % s1)
    frames = []
    for p in pulses:
        if frames and us(p[0] - frames[-1][-1][0]) <= FRAME_SPLIT_US:
            frames[-1].append(p)
        else:
            frames.append([p])
    for f in frames:
        for a, b in zip(f, f[1:]):
            if abs(us(b[0] - a[0]) - TPI_US) > TPI_TOL_US:
                bad.append("pulse interval %.3f us at cycle %d (%.0f +- %.0f)" % (us(b[0] - a[0]), b[0], TPI_US, TPI_TOL_US))
    for f, g in zip(frames, frames[1:]):
        end = f[-1][1] if f[-1][1] is not None else f[-1][0]
        if us(g[0][0] - end) < GAP_US:
            bad.append("only %.1f us idle between frames at cycle %d (at least %.0f)" % (us(g[0][0] - end), g[0][0], GAP_US))
    got = [text(b for _, _, b in f) for f in frames]
    want = [text(m) for m in msgs]
    if got != want:
        bad.append("frames on the wire %s, sent %s" % (got, want))
    return bad


def ack_problems(pulses, msgs, out, out_at):
    """The outbox holds each frame's bit count, pushed after the frame's last
    pulse ended and before the next frame's first pulse."""
    if out != [len(m) for m in msgs]:
        return ["outbox %s, want the bit counts %s" % (out, [len(m) for m in msgs])]
    if len(pulses) != sum(len(m) for m in msgs):
        return ["%d pulses for %d bits" % (len(pulses), sum(len(m) for m in msgs))]
    bad, k = [], 0
    for i, m in enumerate(msgs):
        last_end = pulses[k + len(m) - 1][1]
        nxt = pulses[k + len(m)][0] if k + len(m) < len(pulses) else None
        if last_end is None or out_at[i] < last_end:
            bad.append("ack %d at cycle %d, before the frame's last pulse ended (%s)" % (i, out_at[i], last_end))
        if nxt is not None and out_at[i] >= nxt:
            bad.append("ack %d at cycle %d, after the next frame began (%d)" % (i, out_at[i], nxt))
        k += len(m)
    return bad


def stand_in(d):
    """A line model that plays a recorded waveform onto the pads through
    the external level (the pull-ups), standing in for a reader in the
    self-checks."""
    evs = sorted((c, PINS[n], v) for n, e in d.items() for c, v in e)
    pos = [0]

    def model(rig):
        while pos[0] < len(evs) and evs[pos[0]][0] <= rig.cycle:
            rig.set_ext(evs[pos[0]][1], evs[pos[0]][2])
            pos[0] += 1
    return model


# ---------------------------------------------------------------- running the firmware

def run_fw(clk_hz, msgs, path=None):
    """Run until every frame is acknowledged and the lines have been idle for
    6 ms (past the decoder's 4 ms), or the time the frames need plus slack."""
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rx = rig.add(wm.Receiver(clk_hz))
    for m in msgs:
        rig.send(host_bytes(m))
    ms = clk_hz // 1000
    need_ms = sum((len(m) - 1) * TPI_US / 1000 + TPW_US / 1000 for m in msgs) + len(msgs) * GAP_US / 1000
    limit = int((need_ms + 12) * ms)
    while rig.cycle < limit:
        rig.run(cycles=ms)
        if len(rig.out[0]) >= len(msgs) and rig.cycle - rig.trace[-1][0] >= 6 * ms:
            break
    rx.finish(rig.cycle)
    return rig, rx


@functools.lru_cache(maxsize=None)
def run_cached(clk_hz):
    msgs = messages() if clk_hz == pj.CLOCKS[0] else messages_50()
    return run_fw(clk_hz, msgs) + (msgs,)


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware writer hands it in)" % pj.fw_path(FW))


# ---------------------------------------------------------------- firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_wiegand_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_wiegand_decodes(clk_hz, tmp_path):
    need_fw()
    rig, rx, msgs = run_cached(clk_hz)
    want = [text(m) for m in msgs]
    got, problems = decoded(rig.vcd(tmp_path / "w.vcd", PINS, res_ns=RES_NS))
    assert not problems, problems[:5]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
    assert [f.text for f in rx.frames] == want, "the panel model read %s" % rx.frames
    assert not rx.errors, rx.errors[:5]
    assert rx.driven_high == 0, "the core drove DATA0 or DATA1 high (%d samples); the lines are open drain" % rx.driven_high
    assert rig.out[0] == [len(m) for m in msgs], "outbox %s, want the bit counts %s" % (rig.out[0], [len(m) for m in msgs])


def test_wiegand_timing():
    need_fw()
    rig, _, msgs = run_cached(pj.CLOCKS[0])
    e0, e1 = rig.edges(D0), rig.edges(D1)
    bad = timing_problems(e0, e1, rig.clk_hz, msgs)
    assert not bad, bad[:8]
    bad = ack_problems(pulse_list(e0, e1), msgs, rig.out[0], rig.out_at[0])
    assert not bad, bad
    keep = ~((1 << D0) | (1 << D1)) & 0xFFFFFF
    other = {p & keep for _, p in rig.trace}
    assert len(other) == 1, "pins other than DATA0 and DATA1 changed: %s" % sorted(hex(x) for x in other)


@pj.need_sigrok()
def test_wiegand_broken(tmp_path):
    need_fw()
    rig, _, msgs = run_cached(pj.CLOCKS[0])
    e0 = rig.edges(D0)
    s = next(c for c, v in e0 if v == 0)                 # the first DATA0 pulse
    e = next(c for c, v in e0 if v == 1 and c > s)
    broken = pj.invert(e0, s, e)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"d0": broken}, res_ns=RES_NS))
    assert got != [text(m) for m in msgs]


# ---------------------------------------------------------------- self-checks (no firmware)

@pj.need_sigrok()
def test_wiegand_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages() + messages_50()
    d, t_end = model_edges(msgs, clk)
    want = [text(m) for m in msgs]
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, d, t_end, RES_NS))
    assert got == want and not problems, (got, problems)
    assert not timing_problems(d["d0"], d["d1"], clk, msgs)
    rx = wm.decode_edges(d["d0"], d["d1"], clk, t_end=t_end)
    assert [f.text for f in rx.frames] == want and not rx.errors, (rx.frames, rx.errors)
    for f in rx.frames:
        if len(f.bits) == 26:
            assert wm.parity26_ok(f.bits)
    # the same waveform at the edges of the tolerances still decodes
    for kw in (dict(tpi_us=TPI_US + TPI_TOL_US, tpw_us=TPW_US + TPW_TOL_US),
               dict(tpi_us=TPI_US - TPI_TOL_US, tpw_us=TPW_US - TPW_TOL_US)):
        d2, t2 = model_edges(msgs, clk, **kw)
        got, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, d2, t2, RES_NS))
        assert got == want and not problems, kw
        assert not timing_problems(d2["d0"], d2["d1"], clk, msgs), kw
    # acknowledgements: right after each frame passes; early, late or missing fails
    pl = pulse_list(d["d0"], d["d1"])
    ends, k = [], 0
    for m in msgs:
        k += len(m)
        ends.append(pl[k - 1][1])
    counts = [len(m) for m in msgs]
    assert not ack_problems(pl, msgs, counts, [e + 2 for e in ends])
    assert ack_problems(pl, msgs, counts, [e - 2 for e in ends])
    assert ack_problems(pl, msgs, counts, [e + clk for e in ends])
    assert ack_problems(pl, msgs, counts[:-1], ends[:-1])
    # the panel model live on a Rig (1 MHz, every cycle), fed by a stand-in reader
    slow = 1_000_000
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    d4, t4 = model_edges(msgs[:2], slow)
    rig = pj.Rig(str(null), slow)
    rig.add(stand_in(d4))
    rx4 = rig.add(wm.Receiver(slow, every=1))
    rig.run(cycles=t4)
    rx4.finish(rig.cycle)
    assert [f.text for f in rx4.frames] == want[:2] and not rx4.errors, (rx4.frames, rx4.errors)
    assert rx4.driven_high == 0
    assert not timing_problems(rig.edges(D0), rig.edges(D1), slow, msgs[:2])
    # a core that drives DATA0 high (push-pull) is caught
    pp = tmp_path / "pp.s"
    pp.write_text("        oen %d\n        set %d\n        halt\n" % (D0, D0))
    rig = pj.Rig(str(pp), slow)
    rx5 = rig.add(wm.Receiver(slow, every=1))
    rig.run(cycles=100)
    assert rx5.driven_high > 0
    # broken copies: a DATA0 pulse removed, and timing out of tolerance
    s = next(c for c, v in d["d0"] if v == 0)
    e = next(c for c, v in d["d0"] if v == 1 and c > s)
    broken = pj.invert(d["d0"], s, e)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"d0": broken, "d1": d["d1"]}, t_end, RES_NS))
    assert got != want
    assert wm.decode_edges(broken, d["d1"], clk, t_end=t_end).frames != rx.frames
    for kw in (dict(tpw_us=TPW_US + 2 * TPW_TOL_US), dict(tpi_us=TPI_US + 2 * TPI_TOL_US),
               dict(gap_us=GAP_US / 2)):
        d3, _ = model_edges(msgs, clk, **kw)
        assert timing_problems(d3["d0"], d3["d1"], clk, msgs), kw
    # overlapping pulses: sigrok reads invalid, the timing check and the model object
    ov = d["d1"]
    s1 = next(c for c, v in ov if v == 0)
    ov0 = pj.invert(d["d0"], s1 + clk // 200000, s1 + clk // 100000)     # 5 to 10 us into a DATA1 pulse
    got, problems = decoded(pj.write_vcd(tmp_path / "ov.vcd", clk, {"d0": ov0, "d1": ov}, t_end, RES_NS))
    assert problems or got != want
    assert timing_problems(ov0, ov, clk, msgs)
    assert wm.decode_edges(ov0, ov, clk, t_end=t_end).errors


@pj.need_sigrok()
def test_wiegand_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()
    rig = pj.Rig(str(null), pj.CLOCKS[0])
    for m in msgs:
        rig.send(host_bytes(m))
    rig.run(cycles=pj.CLOCKS[0] // 100)          # 10 ms: a halted core sends nothing
    got, problems = decoded(rig.vcd(tmp_path / "n.vcd", PINS, res_ns=RES_NS))
    assert got != [text(m) for m in msgs]
    assert timing_problems(rig.edges(D0), rig.edges(D1), rig.clk_hz, msgs)


# ---------------------------------------------------------------- RTL and bench

RTL_BITS = [0, 1, 1, 0, 1]


# The nightly RTL run (test/test_catalogue.py) runs the firmware built for
# this clock: the same wire timing (40 us pulses, 2 ms apart) in 12 times
# fewer cycles than at 60 MHz (F-005 in docs/FACTORY_LOG.md).
RTL_CLK_HZ = 5_000_000


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one 5-bit frame
    (both lines, a repeated 1, filler bits in the byte that must not be
    sent). No line model: the panel only listens."""
    clk = clk_hz
    want = text(RTL_BITS)
    inbox = host_bytes(RTL_BITS, fill=0b11111)       # [5, 0x6F]

    def check(rig):
        e0, e1 = rig.edges(D0), rig.edges(D1)
        rx = wm.decode_edges(e0, e1, clk, timeout_us=4400.0)
        assert [f.text for f in rx.frames] == [want], "the panel model read %s, sent %s" % (rx.frames, want)
        assert not rx.errors, rx.errors[:5]
        for p in pulse_list(e0, e1):
            w = rig.ns(p[1] - p[0]) / 1000 if p[1] is not None else None
            assert w is not None and wm.TPW_MIN_US <= w <= wm.TPW_MAX_US, "pulse width %s us" % w
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS, res_ns=RES_NS))
        assert not problems, problems[:5]
        assert got == [want], "sent %s, sigrok read %s" % (want, got)

    # first pulse within 1 ms, 4 intervals, the decoder's 4 ms timeout, 1 ms spare
    cycles = int(clk * (0.001 + (len(RTL_BITS) - 1) * TPI_US / 1e6 + TPW_US / 1e6 + BITWIDTH_MS / 1e3 + 0.001))
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox, models=[], cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_wiegand_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
