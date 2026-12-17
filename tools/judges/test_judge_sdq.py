"""Judge for catalogue protocol 43, `sdq`: Texas Instruments SDQ, the
single-wire bus of the bq2022A, bq2023 and bq26100 (TASK.md, facts.md).

Keyer is the SDQ host on uio4 (pin 4), open drain with the pull-up. The
judge plays the slave with a Python model on the pin (`Slave`): a presence
pulse after each reset, and a low held through the slot for every 0 it
returns in a read slot. sigrok's `sdq` decoder (pinned commit 71f4514) reads
every low pulse on the wire by its length, with `bitrate=10000` (a 100 us
bit): a low over 120 us is a Break, over 50 us a 0, otherwise a 1, least
significant bit first. It does not know who drove a pulse.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing passes and
  prints no LATE, UNBOUNDED or LIMIT line, waived or not (also with no -D);
- decodes: the decoder reads Break, Break (the model's presence), the written
  bytes and the model's answer bytes for every frame, and nothing else; the
  outbox carries the presence flag and the bytes read;
- timing: the TI limits the decoder does not check, measured on the edges;
- windows: the presence and read sampling instants, with slaves at the edges
  of the datasheets' ranges and with no slave at all;
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform, at the nominal
  timing and at both ends of every range TASK.md gives, decodes and passes
  the timing check; broken copies fail; a firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sdq.s"
SDQ = 4                    # uio4 (pin 4), open drain, pull-up (bench set, F-007)
BITRATE = 10000            # decoder option: 100 us bit, 50 us 0/1 threshold, 120 us Break
STACK = ["sdq:sdq=sdq:bitrate=%d" % BITRATE]
RTL_CLK_HZ = 10_000_000    # the nightly RTL run: the wire timing stays real (F-005)

# Limits in us (facts.md K43.*); see TASK.md.
RESET = (480.0, 960.0)     # tRSTL >= 480 (K43.3); tRSTL + rise < 960 (K43.4), max exclusive
RSTH = 480.0               # reset release to the first slot (K43.5)
LOW1 = (1.0, 13.0)         # write-1 low and read strobe (K43.6, K43.8)
LOW0 = (60.0, 110.0)       # write-0 low: 60..120 (K43.7), 110 for the decoder's 120 us Break
PERIOD = (65.0, 120.0)     # falling edge to falling edge within a frame (K43.9, K43.10)
REC = 5.0                  # high before every falling edge of a frame (K43.10)
RESET_SEEN = 240.0         # a low this long is read as a reset by the parser and the model

# The model slave's timing (all inside the datasheets' ranges).
PRESENCE = (30.0, 180.0)   # delay after the reset's rise, length (K43.11; > 120 us: a Break)
READ0 = (0.0, 58.0)        # a read 0: low from the host's fall to 58 us after it (K43.12)
WRITE_SAMPLE = 30.0        # the model reads a written bit 30 us into the slot (K43.13)


def us(clk_hz, x):
    """x microseconds in cycles (float)."""
    return x * clk_hz / 1e6


def frames(seed=43, n=4):
    """[(written bytes, answer bytes)]: frames of 1 to 8 written and 0 to 8
    read random bytes; the first writes 8 and reads 0, the second writes 1
    and reads 8, so both ends are always covered."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        nw = 8 if i == 0 else 1 if i == 1 else rng.randrange(1, 9)
        nr = 0 if i == 0 else 8 if i == 1 else rng.randrange(0, 9)
        out.append((bytes(rng.randrange(256) for _ in range(nw)),
                    bytes(rng.randrange(256) for _ in range(nr))))
    return out


def inbox(script):
    data = []
    for w, r in script:
        data += [len(w), len(r)] + list(w)
    return data


def expected_out(script, present=True):
    out = []
    for w, r in script:
        out += [1 if present else 0] + (list(r) if present else [0xFF] * len(r))
    return out


def expected_tokens(script, present=True):
    """What the decoder must read: per frame Break (reset), Break (presence),
    then the bytes on the wire as two hex digits."""
    out = []
    for w, r in script:
        out += ["BR"] + (["BR"] if present else [])
        out += ["%02x" % b for b in w] + ["%02x" % b for b in (r if present else b"\xff" * len(r))]
    return out


def budget_us(script):
    """The run's length: 1.5 ms + 1 ms per byte, summed over the frames (FB-008:
    TASK.md words it per frame from its first inbox byte, which queued frames
    cannot meet; the judge has only ever checked this sum)."""
    return sum(1500.0 + 1000.0 * (len(w) + len(r)) for w, r in script)


# ---------------------------------------------------------------- the slave

class Slave:
    """An SDQ slave on `pin`, written against the Rig interface only (rig.cycle,
    rig.level, rig.set_ext, rig.cycles). On each reset (a host low of at least
    RESET_SEEN us) it takes the next frame of `script` and, if `present`,
    answers with a presence pulse; then it reads 8 * len(written) slots (the
    level WRITE_SAMPLE us after each falling edge) and answers 8 * len(answer)
    read slots, holding the line low over `read0` (us after the host's falling
    edge) for a 0. `got` holds what it read; `problems` what it did not expect."""

    def __init__(self, pin, script, present=True, presence=PRESENCE, read0=READ0):
        self.pin, self.script, self.present = pin, list(script), present
        self.presence, self.read0 = presence, read0
        self.c = None
        self.prev = 1
        self.pulls = []            # [(start, end)] cycles the model holds the line low
        self.own = False
        self.fall = None
        self.fall_host = False
        self.frame = -1
        self.slot = 0
        self.bits = []
        self.sample_at = None
        self.got = []
        self.problems = []

    def __call__(self, rig):
        if self.c is None:
            self.c = lambda x: rig.cycles(x * 1000.0)
        t = rig.cycle
        self.pulls = [p for p in self.pulls if p[1] > t]
        want = any(a <= t < b for a, b in self.pulls)
        if want != self.own:
            rig.set_ext(self.pin, 0 if want else 1)
            self.own = want
        lv = rig.level(self.pin)
        if self.sample_at is not None and t >= self.sample_at:
            self.sample_at = None
            self._write_bit(lv)
        if lv == 0 and self.prev == 1:
            self.fall = t
            self.fall_host = not self.own
            if self.fall_host:
                self._slot(t)
        elif lv == 1 and self.prev == 0 and self.fall_host:
            if t - self.fall >= self.c(RESET_SEEN):
                self._reset(t)
            elif self.frame < 0:
                self.problems.append("a low pulse at cycle %d before the first reset" % self.fall)
            elif self.slot > 8 * sum(map(len, self._cur())):
                self.problems.append("frame %d: slot %d after the %d expected"
                                     % (self.frame, self.slot - 1, 8 * sum(map(len, self._cur()))))
        self.prev = lv

    def _reset(self, t):
        self.frame += 1
        self.slot = 0
        self.bits = []
        self.sample_at = None
        self.got.append(bytearray())
        if self.frame >= len(self.script):
            self.problems.append("reset %d: the script has %d frames" % (self.frame, len(self.script)))
        if self.present:
            d, n = self.presence
            self.pulls.append((t + self.c(d), t + self.c(d + n)))

    def _cur(self):
        return self.script[self.frame] if 0 <= self.frame < len(self.script) else (b"", b"")

    def _slot(self, t):
        if self.frame < 0:
            return
        w, r = self._cur()
        k = self.slot
        self.slot += 1
        if k < 8 * len(w):
            self.sample_at = t + self.c(WRITE_SAMPLE)
        elif k < 8 * (len(w) + len(r)):
            j = k - 8 * len(w)
            bit = (r[j // 8] >> (j % 8)) & 1
            if self.present and bit == 0:
                a, b = self.read0
                self.pulls.append((t + self.c(a), t + self.c(b)))

    def _write_bit(self, lv):
        self.bits.append(lv)
        if len(self.bits) == 8:
            self.got[-1].append(sum(b << i for i, b in enumerate(self.bits)))
            self.bits = []


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(tokens, bit count, all annotations): the decoder's Breaks ("BR") and
    bytes (two hex digits) in time order, and how many bits it read."""
    anns = pj.decode(vcd, STACK)
    toks, nbits = [], 0
    for a in anns:
        t = a.text.strip()
        if t in ("Break", "BR"):
            toks.append("BR")
        elif t.startswith("Byte: 0x"):
            toks.append(t[8:].lower())
        elif t.startswith("Bit: "):
            nbits += 1
    return toks, nbits, anns


def judge_decode(vcd, script, present=True):
    toks, nbits, anns = decoded(vcd)
    want = expected_tokens(script, present)
    nbytes = sum(1 for t in want if t != "BR")
    assert toks == want, "sigrok read %s\nexpected   %s\nrows %s" % (" ".join(toks), " ".join(want), pj.rows(anns))
    assert nbits == 8 * nbytes, "sigrok read %d bits for %d bytes (a stray low pulse)" % (nbits, nbytes)


def timing_problems(edges, script, clk_hz, present=True, t_end=None):
    """The TI limits the decoder does not check (TASK.md), measured on the
    edges [(cycle, level)] of the SDQ line. Before the first edge the line
    has been high since reset (cycle 0 is not an edge): any length is
    accepted, but it must be high. Returns a list of problems."""
    P = []
    u = lambda c: c * 1e6 / clk_hz
    if not edges or edges[0][1] != 1:
        return ["the line is low at the start of the recording"]
    lows = [(c, n) for c, n, v in pj.pulses(edges, t_end) if v == 0]
    i = 0
    prev_end = None
    for f, (w, r) in enumerate(script):
        if i >= len(lows):
            P.append("frame %d: no reset (the line has %d low pulses)" % (f, len(lows)))
            break
        s, n = lows[i]
        if u(n) < RESET_SEEN:
            P.append("frame %d: expected the reset, found a low of %.2f us at %.1f us" % (f, u(n), u(s)))
            break
        if not RESET[0] <= u(n) < RESET[1]:
            P.append("frame %d: reset low %.2f us, outside [%g, %g)" % (f, u(n), RESET[0], RESET[1]))
        if prev_end is not None and u(s - prev_end) < REC:
            P.append("frame %d: %.2f us high before the reset, under %g" % (f, u(s - prev_end), REC))
        rise = s + n
        prev_end = rise
        i += 1
        if present:
            if i >= len(lows) or u(lows[i][0] - rise) > RSTH:
                P.append("frame %d: no presence pulse in the recording" % f)
                break
            prev_end = lows[i][0] + lows[i][1]
            i += 1
        bits = [(b >> j) & 1 for b in w for j in range(8)]
        rbits = [(b >> j) & 1 for b in (r if present else b"\xff" * len(r)) for j in range(8)]
        prev_s = None
        for k, bit in enumerate(bits + rbits):
            if i >= len(lows):
                P.append("frame %d: %d slots of %d" % (f, k, len(bits) + len(rbits)))
                return P
            s, n = lows[i]
            i += 1
            what = "frame %d %s bit %d" % (f, "write" if k < len(bits) else "read", k if k < len(bits) else k - len(bits))
            if u(n) >= RESET_SEEN:
                P.append("%s: a low of %.2f us (a reset?)" % (what, u(n)))
                return P
            if k == 0:
                if u(s - rise) < RSTH:
                    P.append("%s: %.2f us after the reset's rise, under %g" % (what, u(s - rise), RSTH))
            elif not PERIOD[0] <= u(s - prev_s) <= PERIOD[1]:
                P.append("%s: %.2f us after the previous slot, outside [%g, %g]" % (what, u(s - prev_s), *PERIOD))
            if u(s - prev_end) < REC:
                P.append("%s: %.2f us high before it, under %g" % (what, u(s - prev_end), REC))
            if k < len(bits):
                lim = LOW1 if bit else LOW0
                if not lim[0] <= u(n) <= lim[1]:
                    P.append("%s (%d): low %.2f us, outside [%g, %g]" % (what, bit, u(n), *lim))
            elif bit:
                if not LOW1[0] <= u(n) <= LOW1[1]:
                    P.append("%s (strobe): low %.2f us, outside [%g, %g]" % (what, u(n), *LOW1))
            prev_s, prev_end = s, s + n
    if i < len(lows):
        s, n = lows[i]
        P.append("%d low pulses after the last frame, the first %.2f us long at %.1f us" % (len(lows) - i, u(n), u(s)))
    if t_end is not None and prev_end is not None and u(t_end - prev_end) < REC:
        P.append("the recording ends %.2f us after the last rise" % u(t_end - prev_end))
    return P


# ---------------------------------------------------------------- the judge's own waveform

NOMINAL = dict(reset=600.0, rsth=480.0, period=100.0, low1=6.0, low0=75.0, gap=200.0)
SHORT = dict(reset=480.0, rsth=480.0, period=65.0, low1=1.0, low0=60.0, gap=5.0)
LONG = dict(reset=959.0, rsth=480.0, period=120.0, low1=13.0, low0=110.0, gap=200.0)


def model_edges(script, clk_hz, t=NOMINAL, present=True, lead=50.0):
    """The judge's own waveform of host and slave together, as edges in
    cycles, and its end."""
    lows = []
    x = lead
    for w, r in script:
        lows.append((x, t["reset"]))
        rise = x + t["reset"]
        if present:
            lows.append((rise + PRESENCE[0], PRESENCE[1]))
        x = rise + t["rsth"]
        for b in w:
            for j in range(8):
                lows.append((x, t["low1"] if (b >> j) & 1 else t["low0"]))
                x += t["period"]
        for b in (r if present else b"\xff" * len(r)):
            for j in range(8):
                lows.append((x, t["low1"] if (b >> j) & 1 else READ0[1]))
                x += t["period"]
        x += t["gap"]
    edges = [(0, 1)]
    for s, n in lows:
        edges += [(int(round(us(clk_hz, s))), 0), (int(round(us(clk_hz, s + n))), 1)]
    return edges, int(round(us(clk_hz, x + 50.0)))


def flip_first_slot(edges, clk_hz, present=True):
    """A broken copy: the first slot after the first reset (and presence)
    inverted over its first 70 us, which turns a 1 into a 0 and a 0 into a 1."""
    lows = [(c, n) for c, n, v in pj.pulses(edges) if v == 0]
    k = next(i for i, (c, n) in enumerate(lows) if n >= us(clk_hz, RESET_SEEN))
    s = lows[k + (2 if present else 1)][0]
    return pj.invert(edges, s, s + int(us(clk_hz, 70.0)))


# ---------------------------------------------------------------- running the firmware

def fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been written (set KEYER_FW_DIR to a hand-in)" % path)
    return path


def run_fw(clk_hz, script, path=None, present=True, presence=PRESENCE, read0=READ0, frames_max=None):
    rig = pj.Rig(path or fw(), clk_hz)
    slave = rig.add(Slave(SDQ, script, present, presence, read0))
    rig.send(inbox(script))
    want = len(expected_out(script, present))
    limit = rig.cycles(1000.0 * budget_us(script[:frames_max] if frames_max else script))
    last = 8 * sum(map(len, script[-1]))

    def done(g):
        return len(g.out[0]) >= want and slave.frame == len(script) - 1 and slave.slot >= last
    rig.run(until=done, limit=limit)
    rig.run(cycles=rig.cycles(300e3))           # the last slot, its recovery, a quiet tail
    return rig, slave


_RUNS = {}


def fw_run(clk_hz):
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run_fw(clk_hz, frames())
    return _RUNS[clk_hz]


def outbox_problems(rig, slave, script, present=True):
    P = []
    want = expected_out(script, present)
    if rig.out[0] != want:
        P.append("outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(want).hex()))
    got = [bytes(g) for g in slave.got]
    if got != [w for w, _ in script]:
        P.append("the slave read %s, the host was to write %s" % ([g.hex() for g in got], [w.hex() for w, _ in script]))
    return P + slave.problems


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdq_fits(clk_hz):
    path = fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [l for l in report.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", l)]
    assert not bad, "--check-timing at %d Hz prints (even waived, these are refused):\n%s" % (clk_hz, "\n".join(bad))
    if clk_hz == pj.CLOCKS[0]:
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        out = (p.stdout + p.stderr).strip()
        assert p.returncode == 0, out
        bad = [l for l in out.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", l)]
        assert not bad, "--check-timing with no -D prints:\n%s" % "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdq_decodes(clk_hz, tmp_path):
    script = frames()
    rig, slave = fw_run(clk_hz)
    P = outbox_problems(rig, slave, script)
    assert not P, "\n".join(P)
    judge_decode(rig.vcd(tmp_path / "sdq.vcd", {"sdq": SDQ}), script)


def test_sdq_timing():
    """TI's limits on the edges at both clocks (TASK.md, timing)."""
    script = frames()
    for clk in pj.CLOCKS:
        rig, slave = fw_run(clk)
        P = timing_problems(rig.edges(SDQ), script, clk, t_end=rig.cycle)
        assert not P, "%d Hz:\n%s" % (clk, "\n".join(P[:12]))


@pytest.mark.parametrize("case", ["early_presence", "late_presence", "early_release", "late_drive", "absent"])
def test_sdq_windows(case):
    """The sampling instants, with slaves at the ends of the datasheets'
    ranges: presence low only over 15..75 us or 60..120 us after the reset's
    rise (K43.11), a read 0 low only from the host's fall to 15 us (K43.12)
    or from 13 us to 17 us (K43.14), and no slave at all."""
    clk = pj.CLOCKS[0]
    script = [(b"\x5a\xc3", b"\x00\xa5\xff"), (b"\x0f", b"\x3c")]
    kw = dict(early_presence=dict(presence=(15.0, 60.0)), late_presence=dict(presence=(60.0, 60.0)),
              early_release=dict(read0=(0.0, 15.0)), late_drive=dict(read0=(13.0, 17.0)),
              absent=dict(present=False))[case]
    present = kw.get("present", True)
    rig, slave = run_fw(clk, script, **kw)
    P = outbox_problems(rig, slave, script, present)
    if case == "absent":
        P += timing_problems(rig.edges(SDQ), script, clk, present=False, t_end=rig.cycle)
    assert not P, "%s:\n%s" % (case, "\n".join(P[:12]))


@pj.need_sigrok()
def test_sdq_broken(tmp_path):
    clk = pj.CLOCKS[0]
    script = frames()
    rig, _ = fw_run(clk)
    broken = flip_first_slot(rig.edges(SDQ), clk)
    toks, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"sdq": SDQ}, edges={"sdq": broken}))
    assert toks != expected_tokens(script)


@pj.need_sigrok()
@pytest.mark.parametrize("profile", ["nominal", "short", "long"])
def test_sdq_selfcheck_model(profile, tmp_path):
    """The judge's own waveform at the nominal timing and at both ends of
    every range TASK.md gives passes the decode and timing checks; a flipped
    slot fails the decode, a short reset and a long 0 fail the timing."""
    clk = pj.CLOCKS[0]
    script = frames()
    t = dict(nominal=NOMINAL, short=SHORT, long=LONG)[profile]
    edges, t_end = model_edges(script, clk, t)
    judge_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"sdq": edges}, t_end), script)
    assert timing_problems(edges, script, clk, t_end=t_end) == []
    toks, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"sdq": flip_first_slot(edges, clk)}, t_end))
    assert toks != expected_tokens(script)
    for bad in (dict(t, reset=470.0), dict(t, low0=115.0), dict(t, low1=14.0), dict(t, rsth=470.0),
                dict(t, period=t["low0"] + 4.0)):
        e, te = model_edges(script, clk, bad)
        assert timing_problems(e, script, clk, t_end=te), bad
    if profile == "nominal":
        e, te = model_edges(script, clk, t, present=False)
        judge_decode(pj.write_vcd(tmp_path / "np.vcd", clk, {"sdq": e}, te), script, present=False)
        assert timing_problems(e, script, clk, present=False, t_end=te) == []


def test_sdq_selfcheck_slave():
    """The slave model on the judge's own host waveform (no firmware): it
    reads the written bytes, answers presence and the read 0s on the pin."""
    class Wave:
        def __init__(self, edges, clk):
            self.e, self.i, self.cycle, self.clk, self.ext = edges, 0, 0, clk, 1

        def cycles(self, ns):
            return int(round(ns * self.clk / 1e9))

        def set_ext(self, pin, v):
            self.ext = v

        def level(self, pin):
            while self.i + 1 < len(self.e) and self.e[self.i + 1][0] <= self.cycle:
                self.i += 1
            return self.e[self.i][1] & self.ext

    clk = 4_000_000
    script = frames()[:2]
    # the host's half only: every read slot is a strobe, the slave adds the 0s
    edges, t_end = model_edges([(w, b"\xff" * len(r)) for w, r in script], clk, present=False)
    wave = Wave(edges, clk)
    slave = Slave(SDQ, script)
    trace = [(0, 1)]
    while wave.cycle < t_end:
        slave(wave)
        lv = wave.level(SDQ)
        if lv != trace[-1][1]:
            trace.append((wave.cycle, lv))
        wave.cycle += 1
    assert [bytes(g) for g in slave.got] == [w for w, _ in script] and not slave.problems, (slave.got, slave.problems)
    assert timing_problems(trace, script, clk, t_end=t_end) == []


@pj.need_sigrok()
def test_sdq_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    script = frames()
    rig, _ = run_fw(pj.CLOCKS[0], script, str(null), frames_max=1)
    toks, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"sdq": SDQ}))
    assert toks != expected_tokens(script)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (tools/bench_catalogue.py
    at the board's 50 MHz): one frame, three bytes written and one read, with
    no slave on the wire (no model, so the bench can run it): the decoder
    must read Break, the three bytes and 0xff, and the edges must meet the
    timing limits."""
    clk = clk_hz
    script = [(b"Ky\x00", b"\xff")]
    msg = inbox(script)

    def check(rig):
        P = timing_problems(rig.edges(SDQ), script, rig.clk_hz, present=False)
        assert not P, "\n".join(P[:12])
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"sdq": SDQ}), script, present=False)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=msg, models=[],
                cycles=int(us(clk, budget_us(script) + 200.0)), pins={"sdq": SDQ}, check=check)


class _Recording:
    """The part of the Rig a check reads, over a given edge list (as the
    bench's CaptureRig offers a recording)."""

    def __init__(self, edges, clk_hz, t_end):
        self.e, self.clk_hz, self.t_end = edges, clk_hz, t_end

    def edges(self, pin):
        return self.e

    def vcd(self, path, pins, edges=None):
        return pj.write_vcd(path, self.clk_hz, {n: (edges or {}).get(n) or self.e for n in pins}, self.t_end)

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


@pj.need_sigrok()
def test_sdq_selfcheck_rtl_check():
    """rtl_case's check on the judge's own waveform of its frame: at the RTL
    clock, and at 50 MHz sampled at 1 MS/s like the bench's analyser; a
    flipped slot fails it."""
    for clk, step in ((RTL_CLK_HZ, 1), (50_000_000, 50)):
        case = rtl_case(clk)
        script = [(bytes(case["inbox"][2:2 + case["inbox"][0]]), b"\xff" * case["inbox"][1])]
        edges, t_end = model_edges(script, clk, present=False)
        assert t_end <= case["cycles"]
        q = [(0, 1)]
        for c, v in edges[1:]:
            q.append((int(round(c / step)) * step, v))
        case["check"](_Recording(q, clk, t_end))
        with pytest.raises(AssertionError):
            case["check"](_Recording(flip_first_slot(q, clk, present=False), clk, t_end))


@pj.need_sigrok()
def test_sdq_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it,
    at the RTL clock and at the bench's 50 MHz."""
    for clk in (RTL_CLK_HZ, 50_000_000):
        case = rtl_case(clk)
        rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        case["check"](rig)
