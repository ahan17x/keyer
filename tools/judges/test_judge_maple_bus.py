"""Judge for catalogue protocol 31, `maple_bus` (SEGA Dreamcast Maple Bus).

Keyer is a Maple Bus peripheral on SDCKA = uio4 and SDCKB = uio5. The judge
plays the Dreamcast with a Python model on the pins (`Dreamcast`): it sends a
request frame at the Dreamcast's own rate (phases of about 160 ns, K31.10),
the firmware receives it (every byte, checksum included, to the outbox) and
answers with the next response frame from its inbox (the firmware adds the
XOR checksum), sent at a peripheral's rate (phases of 250 ns, K31.11).

Checks (TASK.md gives the writer the same rules in words):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `maple_bus` reads every request and every response,
  checksums included, with no "Frame error", "Cksum error" or "Size error";
  the outbox holds the requests as sent; the firmware never drives a line
  while the Dreamcast sends;
- timing (the decoder does not look at time): in Keyer's frames consecutive
  bus edges are at least 250 ns apart (K31.9, K31.13), data clock falls 750
  to 825 ns apart (K31.11, K31.12), the start and end sequences have no gap
  over 1 us, both lines are never high together for more than 1 us inside
  a frame (K31.13), the response starts 50 to 200 us after the request's
  last edge (K31.15, K31.16), and no edge appears outside a frame (reset is
  not an edge: from reset to the Dreamcast's first request both lines stay
  high and nothing is measured);
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes, a broken,
  a too fast and a glitched copy fail; a firmware that only halts fails.
"""

import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "maple_bus.s"
SDCKA = 4                  # uio4, pin 4 (bench set, F-007)
SDCKB = 5                  # uio5, pin 5
PINS = {"sdcka": SDCKA, "sdckb": SDCKB}
STACK = ["maple_bus:sdcka=sdcka:sdckb=sdckb"]

DC_PHASE_NS = 160          # K31.10: the Dreamcast's phase
KEY_PHASE_NS = 250         # K31.11: a peripheral's phase, Keyer's target
EDGE_MIN_NS = 250          # K31.9 (data held 1/4 us), K31.13 (125 / 225 ns)
BIT_MIN_NS, BIT_MAX_NS = 750, 825        # 3 phases of 250 to 275 ns (K31.11, K31.12)
SEQ_MAX_NS = 1000          # judge's rule: no pause over 1 us in start or end sequence
BOTH_HIGH_MAX_NS = 1000    # judge's bound for K31.17 ("not ... for very long")
TURN_MIN_NS, TURN_MAX_NS = 50_000, 200_000   # K31.15, K31.16; the maximum is the judge's
FIRST_REQ_NS = 20_000      # the Dreamcast's first request, after reset
QUIET_NS = 50_000          # the Dreamcast waits this long on a neutral bus after a reply
TIMEOUT_NS = 300_000       # ... or this long with no edge at all

A, B = "A", "B"
LINE_PIN = {A: SDCKA, B: SDCKB}


# ---------------------------------------------------------------- frames

def checksum(data):
    x = 0
    for b in data:
        x ^= b
    return x


def with_cks(data):
    return list(data) + [checksum(data)]


def frame(rng, words):
    """A frame without its checksum, in wire order (K31.6, K31.7): number of
    additional words, sender, recipient, command, then 4 * words bytes."""
    return [words] + [rng.randrange(256) for _ in range(3 + 4 * words)]


def exchanges(seed=31, count=4):
    """[(request, response)]: requests of 0 to 2 words from the Dreamcast,
    responses of 0 to 3 words from Keyer, random bytes, fixed seed."""
    rng = random.Random(seed)
    return [(frame(rng, rng.randrange(3)), frame(rng, rng.randrange(4))) for _ in range(count)]


def expected(exch):
    """What sigrok must read: each request and its response, checksums in."""
    out = []
    for req, resp in exch:
        out += with_cks(req) + with_cks(resp)
    return out


# ---------------------------------------------------------------- waveform

def steps(data):
    """The phases of one frame (K31.4, K31.5, K31.12): (line, level) per
    phase; a phase that sets a line to the level it has makes no edge."""
    s = [(A, 0)] + [(B, 0), (B, 1)] * 4 + [(A, 1)]
    clk = A
    for byte in data:
        for i in range(7, -1, -1):
            d = B if clk == A else A
            s += [(clk, 1), (d, (byte >> i) & 1), (clk, 0)]
            clk = d
    s += [(A, 1), (B, 1), (B, 0), (A, 0), (A, 1), (A, 0), (A, 1), (B, 1)]
    return s


def wave(data, t0, p, levels=None):
    """[(cycle, line, level)]: the edges of a frame starting at cycle t0 with
    phases of p cycles, from an idle bus (both lines high)."""
    lv = dict(levels or {A: 1, B: 1})
    ev = []
    for i, (ln, v) in enumerate(steps(data)):
        if lv[ln] != v:
            lv[ln] = v
            ev.append((t0 + i * p, ln, v))
    return ev


def cyc(ns, clk_hz):
    return ns * clk_hz / 1e9


def dc_phase(clk_hz):
    return max(1, round(cyc(DC_PHASE_NS, clk_hz)))


def key_phase(clk_hz):
    return math.ceil(cyc(KEY_PHASE_NS, clk_hz) - 1e-9)


def frame_cycles(nbytes, p):
    return (10 + 24 * nbytes + 8) * p


def split(ev):
    """Edge lists per line, as proto_judge.Rig.edges gives them."""
    ea, eb = [(0, 1)], [(0, 1)]
    for c, ln, v in sorted(ev):
        (ea if ln == A else eb).append((c, v))
    return ea, eb


def model_recording(exch, clk_hz, phase_ns=KEY_PHASE_NS, turn_ns=60_000):
    """The judge's own recording of a run: the Dreamcast's requests and
    Keyer's ideal responses. Returns (edges_a, edges_b, t_end, dc_frames)."""
    t = round(cyc(FIRST_REQ_NS, clk_hz))
    kp = math.ceil(cyc(phase_ns, clk_hz) - 1e-9)
    ev, dcf = [], []
    for req, resp in exch:
        w = wave(with_cks(req), t, dc_phase(clk_hz))
        ev += w
        dcf.append((w[0][0], w[-1][0]))
        w2 = wave(with_cks(resp), w[-1][0] + round(cyc(turn_ns, clk_hz)), kp)
        ev += w2
        t = w2[-1][0] + round(cyc(QUIET_NS, clk_hz))
    ea, eb = split(ev)
    return ea, eb, t, dcf


# ---------------------------------------------------------------- the Dreamcast

class Dreamcast:
    """The judge's Dreamcast on SDCKA/SDCKB (a line model on the Rig
    interface: rig.m, rig.cycle, rig.level, rig.set_ext, rig.cycles).

    Sends each request at its phase of about 160 ns, then listens: the reply
    is over when the bus has been neutral (both lines high) for QUIET_NS
    after at least one edge, or after TIMEOUT_NS with no edge. Records any
    cycle in which the firmware drives SDCKA or SDCKB (uio_oe) while the
    Dreamcast is sending."""

    def __init__(self, requests, clk_hz):
        self.requests = [with_cks(r) for r in requests]
        self.p = dc_phase(clk_hz)
        self.quiet = round(cyc(QUIET_NS, clk_hz))
        self.timeout = round(cyc(TIMEOUT_NS, clk_hz))
        self.next_at = round(cyc(FIRST_REQ_NS, clk_hz))
        self.k = 0
        self.state = "wait"
        self.sched = []
        self.i = 0
        self.frames = []          # (first edge, last edge) of each request, cycles
        self.conflicts = []       # cycles in which the firmware drove a line during a request
        self.done = False

    def __call__(self, rig):
        c = rig.cycle
        if self.state == "wait":
            if self.k >= len(self.requests):
                self.done = True
                return
            if c >= self.next_at:
                self.sched = wave(self.requests[self.k], c, self.p)
                self.i = 0
                self.state = "tx"
        if self.state == "tx":
            if rig.m.uio_oe & ((1 << SDCKA) | (1 << SDCKB)) and len(self.conflicts) < 100:
                self.conflicts.append(c)
            while self.i < len(self.sched) and self.sched[self.i][0] <= c:
                _, ln, v = self.sched[self.i]
                rig.set_ext(LINE_PIN[ln], v)
                self.i += 1
            if self.i >= len(self.sched):
                self.frames.append((self.sched[0][0], self.sched[-1][0]))
                self.k += 1
                self.state = "listen"
                self.last = c
                self.seen = False
                self.lv = None
            return
        if self.state == "listen":
            lv = (rig.level(SDCKA), rig.level(SDCKB))
            if self.lv is not None and lv != self.lv:
                self.last = c
                self.seen = True
            self.lv = lv
            if (self.seen and lv == (1, 1) and c - self.last >= self.quiet) or \
                    (not self.seen and c - self.last >= self.timeout):
                self.state = "wait"
                self.next_at = c
                if self.k >= len(self.requests):
                    self.done = True


# ---------------------------------------------------------------- reading the wire

def parse(ea, eb):
    """The frames on the bus, read the way the Maple Bus is defined (K31.1 to
    K31.5): (frames, stray). A frame is a dict with start, end (cycles),
    edges [(cycle, line, level)], falls [(cycle, line)] of the data bits,
    end_falls, bytes, err. `stray` lists edges outside any frame."""
    ev = sorted([(c, A, v) for c, v in ea[1:]] + [(c, B, v) for c, v in eb[1:]])
    lv = {A: ea[0][1], B: eb[0][1]}
    frames, stray = [], []
    cur = None

    def close(err=None):
        cur["err"] = err
        bits = cur["bits"]
        cur["bytes"] = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
        frames.append(cur)

    for c, ln, v in ev:
        lv[ln] = v
        if cur is None:
            if ln == A and v == 0 and lv[B] == 1:
                cur = dict(start=c, end=None, edges=[(c, ln, v)], state="sync", nb=0, falls=[],
                           bits=[], end_falls=[], binit=False, clk=A)
            else:
                stray.append((c, ln, v))
            continue
        cur["edges"].append((c, ln, v))
        st = cur["state"]
        if st == "sync":
            if ln == B and v == 0:
                cur["nb"] += 1
            elif ln == A and v == 1:
                if cur["nb"] == 4 and lv[B] == 1:
                    cur["state"] = "data"
                else:
                    close("start pattern with %d SDCKB falls (4 needed), SDCKB %d at the SDCKA rise"
                          % (cur["nb"], lv[B]))
                    cur = None
        elif st == "data" and v == 0:
            if ln == cur["clk"]:
                other = B if ln == A else A
                cur["bits"].append(lv[other])
                cur["falls"].append((c, ln))
                cur["clk"] = other
            elif ln == B and not cur["bits"] and not cur["binit"]:
                cur["binit"] = True           # SDCKB low after the start pattern (K31.4)
            elif ln == B and cur["bits"] and len(cur["bits"]) % 8 == 0 and lv[A] == 1:
                cur["state"] = "end"
                cur["end_falls"].append(c)
            else:
                close("SDCK%s fell at cycle %d where SDCK%s was the clock" % (ln, c, cur["clk"]))
                cur = None
        elif st == "end":
            if v == 0:
                if ln == A and lv[B] == 0 and len(cur["end_falls"]) < 3:
                    cur["end_falls"].append(c)
                else:
                    close("end sequence: SDCK%s fell at cycle %d" % (ln, c))
                    cur = None
                    continue
            if len(cur["end_falls"]) == 3 and lv[A] == 1 and lv[B] == 1:
                cur["end"] = c
                close()
                cur = None
    if cur is not None:
        close("frame not finished at the end of the recording")
    return frames, stray


def timing_problems(fr, clk_hz):
    """The rules of TASK.md for one of Keyer's frames, in cycles."""
    out = []
    e = fr["edges"]
    emin = math.ceil(cyc(EDGE_MIN_NS, clk_hz) - 1e-9)
    bmin = math.ceil(cyc(BIT_MIN_NS, clk_hz) - 1e-9)
    bmax = math.floor(cyc(BIT_MAX_NS, clk_hz) + 1e-9)
    smax = math.floor(cyc(SEQ_MAX_NS, clk_hz) + 1e-9)
    hmax = math.floor(cyc(BOTH_HIGH_MAX_NS, clk_hz) + 1e-9)
    for (c0, l0, _), (c1, l1, _) in zip(e, e[1:]):
        if c1 - c0 < emin:
            out.append("edges %d cycles apart at cycle %d (SDCK%s then SDCK%s; at least %d)"
                       % (c1 - c0, c0, l0, l1, emin))
    f = [c for c, _ in fr["falls"]]
    for c0, c1 in zip(f, f[1:]):
        if not bmin <= c1 - c0 <= bmax:
            out.append("data clock falls %d cycles apart at cycle %d (%d to %d)" % (c1 - c0, c0, bmin, bmax))
    if f:
        head = [c for c, _, _ in e if c <= f[0]]
        tail = [c for c, _, _ in e if c >= f[-1]]
        for seq, name in ((head, "start"), (tail, "end")):
            for c0, c1 in zip(seq, seq[1:]):
                if c1 - c0 > smax:
                    out.append("%s sequence: %d cycles without an edge at cycle %d (at most %d)"
                               % (name, c1 - c0, c0, smax))
    lv = {A: 0, B: 1}
    hi_from = None
    for c, ln, v in e:
        lv[ln] = v
        both = lv[A] == 1 and lv[B] == 1
        if both and hi_from is None:
            hi_from = c
        elif not both and hi_from is not None:
            if c - hi_from > hmax:
                out.append("both lines high for %d cycles from cycle %d (at most %d)" % (c - hi_from, hi_from, hmax))
            hi_from = None
    return out


def wire_problems(ea, eb, clk_hz, dc_frames, n_exch):
    """Everything the timing test checks on a recording: (problems, frames)."""
    frames, stray = parse(ea, eb)
    out = ["edge outside a frame: SDCK%s to %d at cycle %d" % (ln, v, c) for c, ln, v in stray[:5]]
    out += ["frame at cycle %d: %s" % (f["start"], f["err"]) for f in frames if f["err"]]
    dc_starts = {s for s, _ in dc_frames}
    key = [f for f in frames if not any(abs(f["start"] - s) <= 2 for s in dc_starts)]
    if len(key) != n_exch:
        out.append("%d frames from Keyer for %d requests" % (len(key), n_exch))
    tmin = math.ceil(cyc(TURN_MIN_NS, clk_hz) - 1e-9)
    tmax = math.floor(cyc(TURN_MAX_NS, clk_hz) + 1e-9)
    for f in key:
        out += ["frame at cycle %d: %s" % (f["start"], p) for p in timing_problems(f, clk_hz)]
        before = [end for s, end in dc_frames if end < f["start"]]
        if not before:
            out.append("frame at cycle %d before any request" % f["start"])
            continue
        gap = f["start"] - before[-1]
        if not tmin <= gap <= tmax:
            out.append("response at cycle %d starts %d cycles after the request's last edge (%d to %d)"
                       % (f["start"], gap, tmin, tmax))
    return out, frames


# ---------------------------------------------------------------- sigrok

def decoded(vcd):
    """(bytes, problems): the bytes of the decoder's Fields row (requests and
    responses, checksums included) and its error or warning annotations."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "rror" in a.text or "arning" in a.row]
    data = []
    for t in pj.texts(anns, "Fields"):
        if ":" in t and "rror" not in t:
            data.append(int(t.split(":")[1], 16))
    return data, problems


# ---------------------------------------------------------------- running the firmware

_RUNS = {}


def run_fw(clk_hz, path=None, exch=None):
    """The firmware against the Dreamcast model: (rig, dc, exchanges)."""
    exch = exch or exchanges()
    key = (clk_hz, path)
    if path is None and exch == exchanges() and key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    dc = rig.add(Dreamcast([r for r, _ in exch], clk_hz))
    for _, resp in exch:
        rig.send(resp)
    nbytes = sum(len(r) + len(s) + 2 for r, s in exch)
    limit = (len(exch) * round(cyc(FIRST_REQ_NS + TIMEOUT_NS + QUIET_NS + TURN_MAX_NS, clk_hz))
             + frame_cycles(nbytes, key_phase(clk_hz) + 2))
    rig.run(until=lambda r: dc.done, limit=limit)
    out = (rig, dc, exch)
    if path is None:
        _RUNS[key] = out
    return out


def fw_missing():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware writer's hand-in)" % pj.fw_path(FW))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_maple_bus_fits(clk_hz):
    fw_missing()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_maple_bus_decodes(clk_hz, tmp_path):
    fw_missing()
    rig, dc, exch = run_fw(clk_hz)
    assert not dc.conflicts, "the firmware drove SDCKA/SDCKB while the Dreamcast was sending, cycles %s" \
        % dc.conflicts[:5]
    sent = [b for r, _ in exch for b in with_cks(r)]
    assert rig.out[0] == sent, "outbox %s, requests sent %s" % (bytes(rig.out[0]).hex(), bytes(sent).hex())
    got, problems = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
    assert not problems, problems[:5]
    want = expected(exch)
    assert got == want, "expected %s, sigrok read %s" % (bytes(want).hex(), bytes(got).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_maple_bus_timing(clk_hz):
    fw_missing()
    rig, dc, exch = run_fw(clk_hz)
    problems, _ = wire_problems(rig.edges(SDCKA), rig.edges(SDCKB), clk_hz, dc.frames, len(exch))
    assert not problems, problems[:8]


@pj.need_sigrok()
def test_maple_bus_broken(tmp_path):
    fw_missing()
    clk = pj.CLOCKS[0]
    rig, dc, exch = run_fw(clk)
    ea, eb = rig.edges(SDCKA), rig.edges(SDCKB)
    frames, _ = parse(ea, eb)
    dc_starts = {s for s, _ in dc.frames}
    key = [f for f in frames if not any(abs(f["start"] - s) <= 2 for s in dc_starts) and f["falls"]]
    assert key, "no frame from Keyer to break"
    c, _ = next((c, ln) for c, ln in key[0]["falls"][8:] if ln == A)     # an SDCKA clock in byte 1 or later
    h = key_phase(clk) // 2
    broken = pj.invert(eb, c - h, c + h)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdckb": broken}))
    assert got != expected(exch)


# ---------------------------------------------------------------- self-checks

@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_maple_bus_selfcheck_model(clk_hz, tmp_path):
    exch = exchanges()
    ea, eb, t_end, dcf = model_recording(exch, clk_hz)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, {"sdcka": ea, "sdckb": eb}, t_end))
    assert not problems, problems[:5]
    assert got == expected(exch)
    problems, frames = wire_problems(ea, eb, clk_hz, dcf, len(exch))
    assert not problems, problems[:5]
    assert [f["bytes"] for f in frames] == [with_cks(x) for r, s in exch for x in (r, s)]
    # broken: one data bit of the first response inverted around its clock fall
    key = [f for f in frames if not any(abs(f["start"] - s) <= 2 for s, _ in dcf)]
    c = next(c for c, ln in key[0]["falls"][8:] if ln == A)
    h = key_phase(clk_hz) // 2
    broken = pj.invert(eb, c - h, c + h)
    got, _ = decoded(pj.write_vcd(tmp_path / "b.vcd", clk_hz, {"sdcka": ea, "sdckb": broken}, t_end))
    assert got != expected(exch)


@pj.need_sigrok()
def test_maple_bus_selfcheck_limits(tmp_path):
    """The timing rules reject what TASK.md forbids, and the decoder rejects
    a glitch at reset (the first-write lesson, ir_rc5)."""
    clk = pj.CLOCKS[0]
    exch = exchanges()[:2]
    # Keyer at the Dreamcast's own 160 ns phases: decodes, but edges too close
    ea, eb, t_end, dcf = model_recording(exch, clk, phase_ns=160)
    got, problems = decoded(pj.write_vcd(tmp_path / "f.vcd", clk, {"sdcka": ea, "sdckb": eb}, t_end))
    assert got == expected(exch) and not problems
    tp, _ = wire_problems(ea, eb, clk, dcf, len(exch))
    assert any("apart" in p for p in tp), tp[:3]
    # 280 ns phases: bit 840 ns, too slow
    ea, eb, t_end, dcf = model_recording(exch, clk, phase_ns=280)
    tp, _ = wire_problems(ea, eb, clk, dcf, len(exch))
    assert any("data clock" in p for p in tp), tp[:3]
    # answered too soon (20 us) and too late (250 us)
    for turn in (20_000, 250_000):
        ea, eb, t_end, dcf = model_recording(exch, clk, turn_ns=turn)
        tp, _ = wire_problems(ea, eb, clk, dcf, len(exch))
        assert any("after the request" in p for p in tp), tp[:3]
    # a push-pull pin enabled before its level is set: SDCKA low for one slot at cycle 1
    ea, eb, t_end, dcf = model_recording(exch, clk)
    glitch = [(0, 1), (1, 0), (3, 1)] + ea[1:]
    got, problems = decoded(pj.write_vcd(tmp_path / "g.vcd", clk, {"sdcka": glitch, "sdckb": eb}, t_end))
    assert problems, "sigrok took a 2-cycle SDCKA glitch at reset silently"
    tp, _ = wire_problems(glitch, eb, clk, dcf, len(exch))
    assert tp


def test_maple_bus_selfcheck_dreamcast(tmp_path):
    """The Dreamcast model on a Rig with no firmware: its requests are on the
    wire as the judge's own waveform, then it times out."""
    halt = tmp_path / "halt.s"
    halt.write_text("        halt\n")
    clk = pj.CLOCKS[1]
    exch = exchanges()[:2]
    rig = pj.Rig(str(halt), clk)
    dc = rig.add(Dreamcast([r for r, _ in exch], clk))
    rig.run(until=lambda r: dc.done, limit=round(cyc(2 * (FIRST_REQ_NS + TIMEOUT_NS + 100_000), clk)))
    assert dc.done and not dc.conflicts
    frames, stray = parse(rig.edges(SDCKA), rig.edges(SDCKB))
    assert not stray and [f["bytes"] for f in frames] == [with_cks(r) for r, _ in exch]
    assert all(not f["err"] for f in frames)


@pj.need_sigrok()
def test_maple_bus_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    exch = exchanges()[:2]
    rig, dc, _ = run_fw(pj.CLOCKS[0], str(null), exch)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(exch)
    problems, _ = wire_problems(rig.edges(SDCKA), rig.edges(SDCKB), pj.CLOCKS[0], dc.frames, len(exch))
    assert problems


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py): one request of one word
    from the Dreamcast model and one response of two words (12 bytes) in the
    inbox. The bench (tools/bench_catalogue.py) refuses it: `models` holds
    the Dreamcast, which the bench cannot play, and its 250 ns phases need
    the analyser at 10 MS/s or more, not 1 MS/s."""
    clk = clk_hz
    req = [0x01, 0x00, 0x20, 0x09, 0x00, 0x00, 0x00, 0x01]          # Get condition, controller
    resp = [0x02, 0x20, 0x00, 0x08, 0x00, 0x00, 0x00, 0x01, 0x4B, 0x65, 0x79, 0x72]
    dc = Dreamcast([req], clk)
    want = with_cks(req) + with_cks(resp)
    cycles = (round(cyc(FIRST_REQ_NS + TURN_MAX_NS + 5_000, clk))
              + frame_cycles(len(req) + 1, dc_phase(clk))
              + math.ceil(cyc(BIT_MAX_NS / 3, clk)) * (24 * (len(resp) + 1) + 18))

    def check(rig):
        assert not dc.conflicts, "the firmware drove SDCKA/SDCKB while the Dreamcast was sending, cycles %s" \
            % dc.conflicts[:5]
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "expected %s, sigrok read %s" % (bytes(want).hex(), bytes(got).hex())

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(resp), models=[dc],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_maple_bus_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    fw_missing()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
