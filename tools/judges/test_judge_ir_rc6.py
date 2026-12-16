"""Judge for catalogue protocol 1, ir_rc6 (Philips RC-6 mode 0, transmitter).

Keyer is the remote control: for every three bytes the host puts in thread
0's inbox ([control, address, command], control bit 0 = the toggle bit) the
firmware sends one RC-6 mode 0 frame as
- uo5 (pin 21): the envelope, active high (1 = IR carrier on, a "mark");
- uo6 (pin 22): the LED drive, the same marks modulated with a 36 kHz
  carrier, low in every space;
and after the frame's last half-bit pushes the command byte to its outbox.

What is checked (TASK.md, facts.md K1.x):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's ir_rc6 at the pinned commit (polarity=active-high) reads
  every frame (Field 0, the toggle, address, command) and nothing else;
- receiver: the independent receiver of protomodels_ir_rc6.py reads the same
  frames from uo5 and, demodulated, from uo6; the outbox echoes the commands;
- timing (not checked by the decoder): edges on the 1t grid to 1%, the
  signal-free time, the carrier's frequency, duty cycle, burst length and
  gating;
- broken: an edited recording does not decode to the same frames;
- self-checks without firmware.
"""

import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protomodels_ir_rc6 as pm  # noqa: E402

FW = "ir_rc6.s"
IR = 21                     # uo5: envelope, active high
LED = 22                    # uo6: modulated LED drive
PINS = {"ir": IR, "led": LED}
STACK = ["ir_rc6:ir=ir:polarity=active-high"]

T_S = pm.T_S                # K1.3: 1t = 16 / 36 kHz = 444.44 us
FRAME_T = 52                # leader 8t + start 2t + mode 6t + trailer 4t + data 32t (K1.4 to K1.8)
GAP_MIN_T, GAP_MAX_T = 18, 22   # signal-free time the judge asks for (K1.9 says at least 6t; report.md)
TAIL_T = 20                 # recording kept after the last frame (the decoder needs about 13t)
FIRST_MS = 1.0              # the first frame starts within 1 ms of the run
CLOCK_TOL = 0.01            # a frame's t within 1 % of 444.44 us
JITTER_TOL = 0.005          # each edge within 0.5 % of t of its place on the frame's grid
GAP_TOL = 0.25              # in t, on the signal-free time
CARRIER_TOL = 0.01          # carrier period to 1 %
SLACK_NS = 1000             # uo6 may lag or lead uo5 by 1 us
DUTY = (0.25, 0.50)         # K1.10


def frames():
    """Three frames (toggle, address, command): the toggle alternates from 0
    as on a remote (K1.7); odd and even commands both occur (the decoder
    closes a frame whose last bit is 1 differently, report.md). Three, not
    more: one frame with its signal-free time is about 1.9 M cycles at 60 MHz."""
    rng = random.Random(6)
    out = [(i & 1, rng.randrange(256), rng.randrange(256)) for i in range(2)]
    out.append((0, 0xFF, 0x01))
    assert {c & 1 for _, _, c in out} == {0, 1}
    return out


def host_bytes(frs):
    return [b for tog, a, c in frs for b in (tog, a, c)]


def t_cyc(clk_hz):
    return T_S * clk_hz


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(frs, clk_hz, lead_ms=0.25, gap_t=20, duty=1 / 3):
    """(envelope edges, LED edges, t_end): the judge's own transmitter,
    written from the sources. Half carrier period h = clk/72 kHz, t = 32 h."""
    h = round(clk_hz / 72000)
    t = 32 * h
    cells = []
    for tog, a, c in frs:
        cells += [1] * 6 + [0] * 2 + [1, 0] + [0, 1] * 3 + ([1, 1, 0, 0] if tog else [0, 0, 1, 1])
        for b in [(a >> (7 - i)) & 1 for i in range(8)] + [(c >> (7 - i)) & 1 for i in range(8)]:
            cells += [1, 0] if b else [0, 1]
        cells += [0] * gap_t
    c0 = int(lead_ms * 1e-3 * clk_hz)
    env, led = [(0, 0)], [(0, 0)]
    high = int(round(2 * h * duty))
    for i, v in enumerate(cells):
        if v != env[-1][1]:
            env.append((c0 + i * t, v))
        if v:
            for k in range(16):
                p = c0 + i * t + 2 * h * k
                led += [(p, 1), (p + high, 0)]
    return env, led, c0 + len(cells) * t + TAIL_T * t


# ---------------------------------------------------------------- reading the recording

def sigrok_frames(vcd):
    """(frames, problems): the (toggle, address, command) of every complete
    mode 0 frame sigrok's ir_rc6 annotates, and any frame it started (Sync)
    but did not finish, any other mode, or any annotation it repeats out of
    order. The decoder at this commit writes Sync to Toggle twice per frame;
    identical repeats are dropped."""
    anns = pj.decode(vcd, STACK)
    seen, fields = set(), []
    for a in anns:
        if a.row == "Fields" and (a.start, a.end, a.text) not in seen:
            seen.add((a.start, a.end, a.text))
            fields.append(a)
    out, problems, cur = [], [], None
    for a in fields:
        if a.text.startswith("Sync"):
            if cur is not None:
                problems.append("frame at %.0f us not finished: %s" % (cur["at"] / 1e3, cur))
            cur = {"at": a.start}
        elif cur is None:
            problems.append("%r at %.0f us outside a frame" % (a.text, a.start / 1e3))
        elif a.text.startswith("Start"):
            cur["start"] = 1
        elif a.text.startswith("Field: "):
            cur["mode"] = int(a.text[7:])
        elif a.text.startswith("Toggle: "):
            cur["toggle"] = int(a.text[8:])
        elif a.text.startswith("Address: "):
            cur["address"] = int(a.text[9:], 16)
        elif a.text.startswith("Data: "):
            cur["command"] = int(a.text[6:], 16)
            if cur.get("mode") != 0 or "start" not in cur or "toggle" not in cur or "address" not in cur:
                problems.append("incomplete frame at %.0f us: %s" % (cur["at"] / 1e3, cur))
            else:
                out.append((cur["toggle"], cur["address"], cur["command"]))
            cur = None
        else:
            problems.append("unexpected annotation %r" % a.text)
    if cur is not None:
        problems.append("frame at %.0f us not finished: %s" % (cur["at"] / 1e3, cur))
    return out, problems


def model_frames(env, led, clk_hz):
    """The independent receiver on uo5 and on demodulated uo6: (frames from
    uo5, frames from uo6, problems)."""
    fa, pa = pm.receive(env, clk_hz)
    fb, pb = pm.receive(pm.demodulate(led, clk_hz), clk_hz)
    key = [(f["toggle"], f["address"], f["command"]) for f in fa]
    keyb = [(f["toggle"], f["address"], f["command"]) for f in fb]
    return key, keyb, ["uo5: " + p for p in pa] + ["uo6: " + p for p in pb]


def timing_problems(env, led, clk_hz, t_end, out=None, out_at=None, nframes=None):
    """The limits the decoder does not check (TASK.md "Timing")."""
    t = t_cyc(clk_hz)
    probs = []
    frs, p = pm.receive(env, clk_hz)
    probs += p
    if nframes is not None and len(frs) != nframes:
        probs.append("%d frames on uo5, expected %d" % (len(frs), nframes))
    if not frs:
        return probs + ["no frame on uo5"]
    if frs[0]["start"] > FIRST_MS * 1e-3 * clk_hz:
        probs.append("first frame starts %.3f ms into the run" % (frs[0]["start"] / clk_hz * 1e3))
    # 1. the frame's unit t to 1 % of 444.44 us, every edge on its grid to 0.5 % of t
    for f in frs:
        s = f["start"]
        offs = [c - s for c, _ in env if s <= c <= f["end"] + t / 2]
        ks = [round(o / t) for o in offs]
        tf = offs[-1] / ks[-1]
        if abs(tf - t) > CLOCK_TOL * t:
            probs.append("frame at cycle %d: t is %.2f us (444.44 us +- 1%%)" % (s, tf / clk_hz * 1e6))
        for o, k in zip(offs, ks):
            if abs(o - k * tf) > JITTER_TOL * t + 2:
                probs.append("frame at cycle %d: edge %.2f us off its place %d t after the leader"
                             % (s, (o - k * tf) / clk_hz * 1e6, k))
                break
    # 2. the signal-free time
    for a, b in zip(frs, frs[1:]):
        g = (b["start"] - a["end"]) / t
        if not GAP_MIN_T - GAP_TOL <= g <= GAP_MAX_T + GAP_TOL:
            probs.append("signal-free time %.2f t before the frame at cycle %d (want %d to %d t)"
                         % (g, b["start"], GAP_MIN_T, GAP_MAX_T))
    # 3. the carrier on uo6
    per = clk_hz / pm.CARRIER_HZ
    slack = SLACK_NS * 1e-9 * clk_hz
    marks = [(c0, c0 + n) for c0, n, v in pj.pulses(env, t_end) if v == 1]
    highs = [(c0, c0 + n) for c0, n, v in pj.pulses(led, t_end) if v == 1]
    for h0, h1 in highs:
        if not any(m0 - slack <= h0 and h1 <= m1 + slack for m0, m1 in marks):
            probs.append("uo6 high at cycle %d outside every mark of uo5" % h0)
            break
    for m0, m1 in marks:
        n = int(round((m1 - m0) / t))
        hs = [(h0, h1) for h0, h1 in highs if m0 - slack <= h0 < m1 + slack]
        if not 16 * n - 1 <= len(hs) <= 16 * n + 1:
            probs.append("mark of %dt at cycle %d has %d carrier pulses (want %d +- 1)" % (n, m0, len(hs), 16 * n))
            continue
        if hs[0][0] > m0 + per + slack:
            probs.append("carrier starts %.1f us into the mark at cycle %d" % ((hs[0][0] - m0) / clk_hz * 1e6, m0))
        for (a0, a1), (b0, _) in zip(hs, hs[1:]):
            if abs((b0 - a0) - per) > CARRIER_TOL * per + 2:
                probs.append("carrier period %.3f us at cycle %d (36 kHz is %.3f us)"
                             % ((b0 - a0) / clk_hz * 1e6, a0, per / clk_hz * 1e6))
                break
        for a0, a1 in hs:
            if not DUTY[0] * per - 2 <= a1 - a0 <= DUTY[1] * per + 2:
                probs.append("carrier high for %.3f us at cycle %d (duty %.0f%%)"
                             % ((a1 - a0) / clk_hz * 1e6, a0, 100 * (a1 - a0) / per))
                break
    # 4. the outbox: the command of every frame, pushed after its last half-bit
    if out is not None:
        cmds = [f["command"] for f in frs]
        if list(out) != cmds:
            probs.append("outbox %s, commands sent %s" % (bytes(out).hex(), bytes(cmds).hex()))
        elif out_at is not None:
            for i, (f, c) in enumerate(zip(frs, out_at)):
                nxt = frs[i + 1]["start"] if i + 1 < len(frs) else t_end
                if not f["end"] - CLOCK_TOL * FRAME_T * t <= c <= nxt:
                    probs.append("outbox byte %d at cycle %d, frame ends at %d" % (i, c, f["end"]))
    return probs


# ---------------------------------------------------------------- running the firmware

@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None, nframes=None):
    """(rig, frames sent): the frames go in at once (the feed waits for room);
    the run lasts until every command is echoed, then TAIL_T more."""
    frs = frames()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(host_bytes(frs))
    t = t_cyc(clk_hz)
    n = nframes or len(frs)
    limit = int(FIRST_MS * 1e-3 * clk_hz + n * (FRAME_T + GAP_MAX_T + 1) * t)
    rig.run(until=lambda r: len(r.out[0]) >= n, limit=limit)
    rig.run(cycles=int(TAIL_T * t))
    return rig, frs


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (KEYER_FW_DIR or fw/)" % pj.fw_path(FW))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_rc6_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_rc6_decodes(clk_hz, tmp_path):
    need_fw()
    rig, frs = run_fw(clk_hz)
    got, problems = sigrok_frames(rig.vcd(tmp_path / "ir.vcd", PINS))
    assert not problems, problems[:5]
    assert got == frs, "sent %s, sigrok read %s" % (frs, got)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_rc6_receiver(clk_hz):
    """The independent receiver (protomodels_ir_rc6) reads the frames from
    uo5 and from demodulated uo6, and the outbox echoes the commands."""
    need_fw()
    rig, frs = run_fw(clk_hz)
    a, b, problems = model_frames(rig.edges(IR), rig.edges(LED), clk_hz)
    assert not problems, problems[:5]
    assert a == frs, "sent %s, the receiver read %s on uo5" % (frs, a)
    assert b == frs, "sent %s, the receiver read %s on uo6" % (frs, b)
    assert rig.out[0] == [c for _, _, c in frs], "outbox %s" % rig.out[0]


def test_ir_rc6_timing():
    need_fw()
    clk = pj.CLOCKS[0]
    rig, frs = run_fw(clk)
    probs = timing_problems(rig.edges(IR), rig.edges(LED), clk, rig.cycle,
                            rig.out[0], rig.out_at[0], len(frs))
    assert not probs, probs[:8]


@pj.need_sigrok()
def test_ir_rc6_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, frs = run_fw(clk)
    e = rig.edges(IR)
    t = t_cyc(clk)
    lead = next(c for c, v in e if v == 1)                  # the first leader
    s = int(lead + 20 * t)                                  # address bit 7 of the first frame
    broken = pj.invert(e, s, int(s + 2 * t))
    got, _ = sigrok_frames(rig.vcd(tmp_path / "b.vcd", PINS, edges={"ir": broken}))
    assert got != frs


@pj.need_sigrok()
def test_ir_rc6_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    frs = frames()
    env, led, t_end = model_edges(frs, clk)
    got, problems = sigrok_frames(pj.write_vcd(tmp_path / "m.vcd", clk, {"ir": env, "led": led}, t_end))
    assert not problems, problems[:5]
    assert got == frs
    a, b, problems = model_frames(env, led, clk)
    assert a == frs and b == frs and not problems, (a, b, problems[:5])
    out_at = [int(f["end"]) for f in pm.receive(env, clk)[0]]
    assert not timing_problems(env, led, clk, t_end, [c for _, _, c in frs], out_at, len(frs))
    # broken copies: a data bit inverted fails the decode; a stretched mark and
    # a 6t signal-free time (the standard's minimum, too short for this decoder) fail
    t = t_cyc(clk)
    s = int(env[1][0] + 20 * t)
    broken = pj.invert(env, s, int(s + 2 * t))
    got, _ = sigrok_frames(pj.write_vcd(tmp_path / "mb.vcd", clk, {"ir": broken, "led": led}, t_end))
    assert got != frs
    stretched = [(c + (int(0.03 * t) if c > env[1][0] + 7 * t else 0), v) for c, v in env]
    assert timing_problems(stretched, led, clk, t_end)
    env6, led6, t6 = model_edges(frs, clk, gap_t=6)
    assert timing_problems(env6, led6, clk, t6)
    got, _ = sigrok_frames(pj.write_vcd(tmp_path / "m6.vcd", clk, {"ir": env6}, t6))
    assert got != frs
    env50, led50, _ = model_edges(frs, clk, duty=0.6)
    assert timing_problems(env, led50, clk, t_end)


@pj.need_sigrok()
def test_ir_rc6_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, frs = run_fw(pj.CLOCKS[0], str(null), nframes=1)
    got, _ = sigrok_frames(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != frs
    assert timing_problems(rig.edges(IR), rig.edges(LED), rig.clk_hz, rig.cycle)


def test_ir_rc6_selfcheck_receiver():
    """The receiver model reads the judge's waveform at both clocks and
    rejects a frame with a bad trailer bit."""
    for clk in pj.CLOCKS:
        frs = frames()
        env, led, t_end = model_edges(frs, clk)
        a, b, problems = model_frames(env, led, clk)
        assert a == frs and b == frs and not problems, (clk, problems[:5])
    t = t_cyc(clk)
    s = int(env[1][0] + 16 * t)                            # the trailer bit's first half
    fa, pa = pm.receive(pj.invert(env, s, int(s + t)), clk)
    assert len(fa) == len(frs) - 1 and pa


# ---------------------------------------------------------------- RTL and bench

# The nightly RTL run (test/test_catalogue.py) runs the firmware built for
# this clock: 10.8 MHz makes the carrier tick a whole 100 cycles, and the
# frame takes 5.6 times fewer cycles than at 60 MHz, with the same wire
# timing (F-005 in docs/FACTORY_LOG.md). At 60 MHz the RTL lockstep needs
# about 1.9 M cycles for one frame.
RTL_CLK_HZ = 10_800_000


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run (tools/bench_catalogue.py, at the
    board's clock): one frame, toggle 1, address 0x4B, command 0x65 (an odd
    command: the decoder closes it only after its second timeout)."""
    clk = clk_hz
    msg = (1, 0x4B, 0x65)
    t = t_cyc(clk)

    def check(rig):
        env, led = rig.edges(IR), rig.edges(LED)
        a, b, problems = model_frames(env, led, rig.clk_hz)
        assert not problems, problems[:5]
        assert a == [msg] and b == [msg], "sent %s, the receiver read %s (uo5) %s (uo6)" % (msg, a, b)
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = sigrok_frames(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == [msg], "sent %s, sigrok read %s" % (msg, got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=int(FIRST_MS * 1e-3 * clk + (FRAME_T + TAIL_T) * t), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ir_rc6_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


class _RecordingRig:
    """The part of the Rig a check reads (edges, vcd, ns, cycles, clk_hz),
    over edge lists: what tools/bench_catalogue.py's CaptureRig offers."""

    def __init__(self, sigs, clk_hz, t_end):
        self.clk_hz, self._sigs, self._t_end = clk_hz, sigs, t_end

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        return list(self._sigs[pin])

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end or self._t_end, res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_rc6_selfcheck_rtl_check(clk_hz):
    """rtl_case's check passes on the judge's own waveform of its message (as
    a bench recording would give it) and fails on another message."""
    case = rtl_case(clk_hz)
    msg = tuple(case["inbox"])
    env, led, t_end = model_edges([msg], clk_hz)
    case["check"](_RecordingRig({IR: env, LED: led}, clk_hz, t_end))
    env, led, t_end = model_edges([(msg[0], msg[1], msg[2] ^ 0x80)], clk_hz)
    with pytest.raises(AssertionError):
        case["check"](_RecordingRig({IR: env, LED: led}, clk_hz, t_end))
