"""Judge for catalogue protocol 12, `pjdl`: PJDL (Padded Jittering Data Link),
the single-wire data link of PJON, mode 1 (TASK.md, facts K12.n).

Keyer is the frame transmitter on one wire, uio4 (pin 4). It sends frames
(3 sync pads, then bytes, each a sync pad and 8 data bits LSB first) and,
when the host asks for it, keeps the bus busy with short pulses and
receives the recipient's synchronous response. The judge plays the
recipient (a Python model on the pin: the line's pull-down plus the
responder) and decodes the wire with sigrok's `pjdl` decoder, mode 1.

Host interface (TASK.md): thread 0's inbox gets, per frame, a header byte
n | 0x80 * want_response, then the n frame bytes. The outbox gets, per
frame, 0x00 (sent, no response asked), 0x01 R (response byte R received)
or 0x02 (response asked, none came within the timeout).
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "pjdl.s"
LINE = 4                  # uio4, bench set (F-007)
PINS = {"pjdl": LINE}
RTL_CLK_HZ = 4_000_000    # the RTL run (F-005); the wire timing stays real

# PJDL v4.1 mode 1 (K12.1), the keep-busy pulse (K12.5, K12.6) and this sheet's
# application choices (TASK.md): times in microseconds.
DATA_US = 44
PAD_US = 116
SHORT_US = 11             # a quarter of a data bit
KEEP_US = 44              # one keep-busy pulse every data bit time
LEAD_US = 33              # end of the frame to the first keep-busy pulse
TIMEOUT_US = 1496         # 34 keep-busy pulses: the last ends 1496 us after the frame
IDLE_US = 600             # the line low before each frame (one byte is 512 us, K12.4)
IDLE_MAX_US = 900         # ... and at most this when the frame's bytes are waiting
REACT_US = 3              # the responder starts its pad 3 us after the pulse falls
TOL_US = 1                # every edge of Keyer's within 1 us of its nominal time
TIMEOUT_TOL_US = 50

PLAIN, ACK, SILENT = "plain", "ack", "silent"
STATUS = {PLAIN: [0x00], SILENT: [0x02]}


def plan():
    """The frames the decode test sends: (data, kind, response byte,
    responder latency in us). Fixed seed."""
    rng = random.Random(12)
    kinds = [ACK, PLAIN, ACK, SILENT, ACK, PLAIN]
    resp = [0x06, None, rng.randrange(256), None, 0x15, None]
    lat = [100, 0, 450, 0, 900, 0]
    out = []
    for k, r, la in zip(kinds, resp, lat):
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9)))
        out.append((data, k, r, la))
    out[1] = (bytes([0x00, 0xFF]), PLAIN, None, 0)       # all-low and all-high bytes
    out[3] = (out[3][0][:1], SILENT, None, 0)            # a one-byte frame
    return out


def inbox(frames):
    out = []
    for data, kind, _, _ in frames:
        out.append(len(data) | (0x80 if kind != PLAIN else 0))
        out += list(data)
    return out


def outbox(frames):
    out = []
    for _, kind, r, _ in frames:
        out += [0x01, r] if kind == ACK else STATUS[kind]
    return out


def frame_text(data, kind, r):
    t = "INIT " + " ".join("%02x" % b for b in data)
    if kind == ACK:
        t += " WAIT %02x" % r
    elif kind == SILENT:
        t += " SHORT"
    return t


# ---------------------------------------------------------------- waveforms

def byte_segs(b):
    return [(1, PAD_US), (0, DATA_US)] + [((b >> i) & 1, DATA_US) for i in range(8)]


def body_segs(data):
    """Frame initializer and bytes (K12.2, K12.3): [(level, us)]."""
    segs = [(1, PAD_US), (0, DATA_US)] * 3
    for b in data:
        segs += byte_segs(b)
    return segs


def response_segs(r):
    """The responder's answer (K12.7): an extra sync pad, then the
    byte with its own sync pad."""
    return [(1, PAD_US), (0, DATA_US)] + byte_segs(r)


def seg_us(segs):
    return sum(seg[1] for seg in segs)


def to_edges(segs, clk_hz, t0_us=0.0, jitter=None):
    """[(cycle, level)] of a segment list [(level, us[, tag])] starting at
    t0_us; `jitter(tag)` gives the microseconds by which to move the edge
    that starts a segment with that tag."""
    edges, t = [], t0_us
    for seg in segs:
        v, d = seg[0], seg[1]
        if not edges or edges[-1][1] != v:
            dj = jitter(seg[2] if len(seg) > 2 else "body") if jitter and edges else 0.0
            edges.append((int(round((t + dj) * clk_hz / 1e6)), v))
        t += d
    return edges, t


class Jitter:
    """Moves Keyer's edges as far as the sheet allows: a frame's edges by up
    to `amp` from nominal (the frame's first rising edge stays), keep-busy
    pulses all by one shift of up to `amp` each wait, and each pulse's
    width by up to `amp`. The responder's edges stay. `extreme` takes +-amp
    only."""

    def __init__(self, seed, amp, extreme=False):
        self.rng, self.amp, self.extreme = random.Random(seed), amp, extreme
        self.run = None

    def pick(self):
        return self.rng.choice((-self.amp, self.amp)) if self.extreme else self.rng.uniform(-self.amp, self.amp)

    def __call__(self, tag):
        if tag in ("start", "resp"):
            self.run = None
            return 0.0
        if tag == "short":
            if self.run is None:
                self.run = self.pick()
            return self.run
        if tag == "gap":
            return self.run + self.pick()
        self.run = None
        return self.pick()


def model_wave(frames, clk_hz, jitter=None, short_us=SHORT_US, idle_us=IDLE_US, keep_us=KEEP_US,
               timeout_us=TIMEOUT_US):
    """The judge's own line: what a correct Keyer and the responder put on
    the wire for `frames`. Returns (edges, t_end cycles, response spans in
    cycles)."""
    segs = [(0, idle_us, "idle")]
    spans = []
    for data, kind, r, lat in frames:
        body = body_segs(data)
        segs += [body[0] + ("start",)] + body[1:]
        if kind == PLAIN:
            segs += [(0, idle_us, "idle")]
            continue
        segs += [(0, LEAD_US, "idle")]
        n = 0
        while True:
            segs += [(1, short_us, "short")]
            n += 1
            # the pulse just ended (n - 1) * keep_us + short_us after the first rose
            if kind == ACK and (n - 1) * keep_us + short_us >= lat:
                segs += [(0, REACT_US, "gap")]
                t0 = seg_us(segs)
                segs += [x + ("resp",) for x in response_segs(r)]
                spans.append((t0, seg_us(segs)))
                segs += [(0, idle_us, "resp")]
                break
            if kind == SILENT and LEAD_US + (n - 1) * keep_us + short_us >= timeout_us:
                segs += [(0, idle_us, "gap")]
                break
            segs += [(0, keep_us - short_us, "gap")]
    edges, t = to_edges(segs, clk_hz, jitter=jitter)
    cyc = lambda us: int(round(us * clk_hz / 1e6))  # noqa: E731
    return edges, cyc(t), [(cyc(a), cyc(b)) for a, b in spans]


# ---------------------------------------------------------------- the responder

class Responder:
    """The recipient on the wire, written against the Rig interface only
    (rig.cycle, rig.level, rig.set_ext, rig.cycles, rig.driven when present).
    It is the line's pull-down (K12.8) and, for the frames whose kind is ACK,
    answers the first keep-busy pulse (a high pulse of at most 20 us) whose
    falling edge comes `lat` us or more after the frame's first keep-busy
    pulse rose: REACT_US later it drives the response (K12.7). A frame
    starts at a rising edge after 500 us of low line."""

    def __init__(self, frames):
        self.frames = frames
        self.idx = -1               # the frame being sent
        self.first_short = None     # cycle the frame's first keep-busy pulse rose
        self.last = None            # (cycle, level) of the line's last change
        self.prev = 0
        self.sched = []             # [(cycle, level)] still to drive
        self.spans = []             # (start, end) cycles of each response
        self.contention = 0         # cycles Keyer drove while we drove high
        self.ext = 0
        self.started = False

    def __call__(self, rig):
        c = rig.cycle
        if not self.started:
            rig.set_ext(LINE, 0)
            self.started = True
            self.last = (c, rig.level(LINE))
            self.prev = self.last[1]
        if self.sched:
            while self.sched and self.sched[0][0] <= c:
                self.ext = self.sched.pop(0)[1]
                rig.set_ext(LINE, self.ext)
            if self.ext and hasattr(rig, "driven") and rig.driven(LINE):
                self.contention += 1
            if not self.sched:
                self.last = (c, rig.level(LINE))
                self.prev = self.last[1]
            return
        v = rig.level(LINE)
        if v == self.prev:
            return
        c0, v0 = self.last
        self.last = (c, v)
        self.prev = v
        if v == 1 and v0 == 0 and c - c0 >= rig.cycles(500_000):
            self.idx += 1
            self.first_short = None
            return
        if v == 0 and v0 == 1 and c - c0 <= rig.cycles(20_000):
            if self.first_short is None:
                self.first_short = c0
            if not (0 <= self.idx < len(self.frames)):
                return
            data, kind, r, lat = self.frames[self.idx]
            if kind != ACK or c - self.first_short < rig.cycles(lat * 1000):
                return
            t0 = c + rig.cycles(REACT_US * 1000)
            edges, t = to_edges(response_segs(r) + [(0, 1)], rig.clk_hz, t0_us=0.0)
            self.sched = [(t0 + e, lv) for e, lv in edges]
            self.spans.append((t0, t0 + rig.cycles(seg_us(response_segs(r)) * 1000)))
            self.first_short = None


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """What sigrok's pjdl decoder (mode 1) reads: frame texts ('Frames'
    row), data bytes, frame inits and response waits ('Bytes' row), keep-busy
    pulses ('Bits' row, SHORT) and the count of every row."""
    anns = pj.decode(vcd, ["pjdl:data=pjdl:mode=1"])
    byte_row = pj.texts(anns, "Bytes")
    return {
        "frames": pj.texts(anns, "Frames"),
        "bytes": [int(t, 16) for t in byte_row if len(t) == 2],
        "inits": byte_row.count("FRAME INIT"),
        "waits": byte_row.count("WAIT for sync response"),
        "shorts": pj.texts(anns, "Bits").count("SHORT"),
        "rows": pj.rows(anns),
    }


def expect(frames):
    byts, waits = [], 0
    for data, kind, r, _ in frames:
        byts += list(data)
        if kind == ACK:
            byts.append(r)
            waits += 1
    return [frame_text(d, k, r) for d, k, r, _ in frames], byts, len(frames), waits


def decode_problems(got, frames):
    """What differs between the decoder's reading and what was sent."""
    texts, byts, inits, waits = expect(frames)
    p = []
    if got["frames"] != texts:
        p.append("frames: sent %s, sigrok read %s" % (texts, got["frames"]))
    if got["bytes"] != byts:
        p.append("data bytes: sent %s, sigrok read %s" % (bytes(byts).hex(), bytes(got["bytes"]).hex()))
    if got["inits"] != inits:
        p.append("%d frame inits read for %d frames" % (got["inits"], inits))
    if got["waits"] != waits:
        p.append("%d response waits read for %d responses" % (got["waits"], waits))
    other = [k for k in got["rows"] if k[1] not in ("Bits", "Bytes", "Frames")]
    if other:
        p.append("warning or carrier rows %s" % other)
    return p


# ---------------------------------------------------------------- timing

def timing_problems(edges, frames, clk_hz, spans):
    """The timing the decoder does not check (TASK.md, Timing), on the line's
    edges [(cycle, level)]: every edge of a frame within TOL_US of its
    nominal time from the frame's first rising edge; the line low for
    IDLE_US before each frame; keep-busy pulses SHORT_US wide, the first
    LEAD_US after the frame, then every KEEP_US; no keep-busy pulse after a
    response; the last pulse of an unanswered wait TIMEOUT_US after the
    frame. `spans` are the responder's (start, end) cycles."""
    us = clk_hz / 1e6
    tol = TOL_US * us
    p = []
    e = list(edges)
    low_since, i = None, 0
    for k, (c, v) in enumerate(e):
        if v == 0:
            low_since, i = c, k + 1
            break
    if low_since is None:
        return ["the line never goes low"]
    spans = list(spans)
    for fi, (data, kind, r, lat) in enumerate(frames):
        name = "frame %d" % fi
        if i >= len(e):
            p.append("%s: never sent" % name)
            break
        s, v = e[i]
        if v != 1:
            p.append("%s: a falling edge at cycle %d where the frame's first rising edge was due" % (name, s))
            break
        if not IDLE_US * us - tol <= s - low_since <= IDLE_MAX_US * us + tol:
            p.append("%s: line low %.1f us before the frame, want %d to %d"
                     % (name, (s - low_since) / us, IDLE_US, IDLE_MAX_US))
        exp, _ = to_edges(body_segs(data) + [(0, 1)], clk_hz)
        t_body = seg_us(body_segs(data))
        got = e[i:i + len(exp)]
        if len(got) < len(exp):
            p.append("%s: %d edges, want %d" % (name, len(got), len(exp)))
            break
        for (ec, ev), (gc, gv) in zip(exp, got):
            off = gc - s
            if gv != ev or abs(off - ec) > tol:
                p.append("%s: edge to %d at %.2f us from the frame start, want %d at %.2f us"
                         % (name, gv, off / us, ev, ec / us))
                break
        end = s + int(round(t_body * us))          # the end of the last data bit
        i += len(exp)
        if kind == PLAIN:
            low_since = end
            continue
        span = spans.pop(0) if kind == ACK and spans else None
        rises = []
        while i + 1 < len(e) and e[i][1] == 1 and (span is None or e[i][0] < span[0]):
            r0, f0 = e[i][0], e[i + 1][0]
            want = end + LEAD_US * us if not rises else rises[-1] + KEEP_US * us
            if r0 - want > tol and (r0 - (rises[-1] if rises else end)) > IDLE_US * us / 2:
                break                               # the next frame
            if abs(r0 - want) > tol:
                p.append("%s: keep-busy pulse %d rises at %.2f us after the frame, want %.2f"
                         % (name, len(rises), (r0 - end) / us, (want - end) / us))
            if abs((f0 - r0) - SHORT_US * us) > tol:
                p.append("%s: keep-busy pulse %d is %.2f us wide, want %d"
                         % (name, len(rises), (f0 - r0) / us, SHORT_US))
            rises.append(r0)
            last_fall = f0
            i += 2
        if not rises:
            p.append("%s: no keep-busy pulse after a frame that asks for a response" % name)
            low_since = end
            continue
        if kind == ACK:
            if span is None:
                p.append("%s: the responder never answered" % name)
                low_since = last_fall
                continue
            while i < len(e) and e[i][0] <= span[1] + tol:
                i += 1
            low_since = span[1]
            if i < len(e) and e[i][1] == 1 and e[i][0] - span[1] < IDLE_US * us / 2:
                p.append("%s: line rises %.1f us after the response" % (name, (e[i][0] - span[1]) / us))
        else:
            t = (last_fall - end) / us
            if abs(t - TIMEOUT_US) > TIMEOUT_TOL_US:
                p.append("%s: last keep-busy pulse ends %.1f us after the frame, want %d +- %d"
                         % (name, t, TIMEOUT_US, TIMEOUT_TOL_US))
            low_since = last_fall
        if len(p) > 20:
            break
    if not p and i < len(e) and any(v == 1 for _, v in e[i:]):
        p.append("line activity after the last frame at cycle %d" % e[i][0])
    return p


# ---------------------------------------------------------------- running

def frames_us(frames):
    t = IDLE_US
    for data, kind, r, lat in frames:
        t += seg_us(body_segs(data)) + IDLE_US + 400
        if kind == ACK:
            t += lat + KEEP_US + seg_us(response_segs(r))
        elif kind == SILENT:
            t += TIMEOUT_US + KEEP_US
    return t


_RUNS = {}


def run_fw(clk_hz, path=None):
    """The plan on the firmware with the responder; one run per clock and
    file, shared by the tests."""
    key = (clk_hz, path or pj.fw_path(FW))
    if key not in _RUNS:
        _RUNS[key] = _run_fw(clk_hz, path)
    return _RUNS[key]


def _run_fw(clk_hz, path=None, host_gap=pj.HOST_GAP):
    frames = plan()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, host_gap=host_gap)
    resp = rig.add(Responder(frames))
    rig.send(inbox(frames))
    want = outbox(frames)
    limit = rig.cycles(frames_us(frames) * 1000 + 2_000_000)
    rig.run(until=lambda r: len(r.out[0]) >= len(want), limit=limit)
    rig.run(cycles=rig.cycles((IDLE_US + 100) * 1000))
    return rig, resp, frames


def fw_missing():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist (no firmware handed in yet)" % pj.fw_path(FW))


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pjdl_fits(clk_hz):
    fw_missing()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pjdl_decodes(clk_hz, tmp_path):
    fw_missing()
    rig, resp, frames = run_fw(clk_hz)
    want = outbox(frames)
    assert rig.out[0] == want, "outbox %s, want %s" % (bytes(rig.out[0]).hex(), bytes(want).hex())
    assert resp.contention == 0, "Keyer drove the line for %d cycles while the responder sent" % resp.contention
    got = decoded(rig.vcd(tmp_path / "pjdl.vcd", PINS))
    probs = decode_problems(got, frames)
    assert not probs, probs


def test_pjdl_timing():
    fw_missing()
    rig, resp, frames = run_fw(pj.CLOCKS[0])
    probs = timing_problems(rig.edges(LINE), frames, rig.clk_hz, resp.spans)
    assert not probs, probs[:8]


@pj.need_sigrok()
def test_pjdl_broken(tmp_path):
    fw_missing()
    rig, resp, frames = run_fw(pj.CLOCKS[0])
    e = rig.edges(LINE)
    us = rig.clk_hz / 1e6
    start = next(c for c, v in e if v == 1 and c > 0)            # the first frame's first pad
    d0 = start + (3 * (PAD_US + DATA_US) + PAD_US + DATA_US) * us  # its first data bit
    broken = pj.invert(e, int(d0 + 2 * DATA_US * us), int(d0 + 3 * DATA_US * us))   # data bit 2
    got = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"pjdl": broken}))
    assert decode_problems(got, frames)


@pj.need_sigrok()
def test_pjdl_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    frames = plan()
    edges, t_end, spans = model_wave(frames, clk)
    got = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"pjdl": edges}, t_end))
    assert not decode_problems(got, frames), decode_problems(got, frames)
    assert not timing_problems(edges, frames, clk, spans), timing_problems(edges, frames, clk, spans)
    # edges moved by up to 0.45 us pass the timing check (an edge's error
    # counts against the frame's first edge, which moves too)
    jedges, _, jspans = model_wave(frames, clk, jitter=Jitter(3, 0.45))
    assert not timing_problems(jedges, frames, clk, jspans), timing_problems(jedges, frames, clk, jspans)
    # the decoder at the sheet's limits: Keyer's edges moved by 1 us,
    # recorded at 1 ns and at the bench analyser's 1 MS/s
    for seed in range(4):
        jedges, _, _ = model_wave(frames, clk, jitter=Jitter(seed, TOL_US, extreme=True))
        for res in (1, 1000):
            got = decoded(pj.write_vcd(tmp_path / "j.vcd", clk, {"pjdl": jedges}, t_end, res_ns=res))
            assert not decode_problems(got, frames), (seed, res, decode_problems(got, frames))
    # a broken copy: data bit 2 of the first byte inverted
    us = clk / 1e6
    start = edges[1][0]
    d0 = start + (4 * (PAD_US + DATA_US)) * us
    broken = pj.invert(edges, int(d0 + 2 * DATA_US * us), int(d0 + 3 * DATA_US * us))
    got = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"pjdl": broken}, t_end))
    assert decode_problems(got, frames)
    # timing faults the decoder lets through: 12.5 us keep-busy pulses, one
    # every 60 us, an unanswered wait given up after 500 us
    for kw in ({"short_us": 12.5}, {"keep_us": 60}, {"timeout_us": 500}):
        bad, t_b, sp_b = model_wave(frames, clk, **kw)
        assert timing_problems(bad, frames, clk, sp_b), kw
        got = decoded(pj.write_vcd(tmp_path / "t.vcd", clk, {"pjdl": bad}, t_b))
        assert not decode_problems(got, frames), (kw, decode_problems(got, frames))
    # and one the decoder also catches: a frame 300 us after the last pulse
    bad, t_b, sp_b = model_wave(frames, clk, idle_us=300)
    assert timing_problems(bad, frames, clk, sp_b)


class _DoubleRig:
    """A stand-in for the Rig with a Python double of a correct Keyer on the
    line, for the responder's self-check: the pad is Keyer's level while it
    drives, else the responder's (rig.set_ext)."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ext = 1
        self.drive = (False, 0)
        self.trace = [(0, 1)]

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.drive[1] if self.drive[0] else self.ext

    def driven(self, pin):
        return self.drive[0]

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0

    def edges(self, pin):
        return pj.Rig.edges(self, pin, [(c, v << pin) for c, v in self.trace])


def _keyer_double(frames, rig, out):
    """A correct Keyer, as a generator of (drives, level) per cycle."""
    us = lambda t: rig.cycles(t * 1000)  # noqa: E731

    def hold(drive, lvl, t):
        for _ in range(us(t)):
            yield (drive, lvl)
    yield from hold(True, 0, IDLE_US)
    for data, kind, r, lat in frames:
        for v, d in body_segs(data):
            yield from hold(True, v, d)
        if kind == PLAIN:
            out.append(0x00)
            yield from hold(True, 0, IDLE_US)
            continue
        yield from hold(True, 0, LEAD_US)
        t, got = LEAD_US, False
        while True:
            yield from hold(True, 1, SHORT_US)
            if t + SHORT_US >= TIMEOUT_US:
                break
            for _ in range(us(KEEP_US - SHORT_US)):
                yield (False, 0)
                if rig.level(LINE):
                    got = True
                    break
            if got:
                break
            t += KEEP_US
        if got:
            b, k = 0, 1
            for i in range(8):                # bit i's centre, from the rising edge
                target = 2 * (PAD_US + DATA_US) + DATA_US * i + DATA_US // 2
                while k < us(target):
                    yield (False, 0)
                    k += 1
                b |= rig.level(LINE) << i
            yield from hold(False, 0, seg_us(response_segs(r)) - target + 2)
            out += [0x01, b]
        else:
            out.append(0x02)
        yield from hold(True, 0, IDLE_US)


@pj.need_sigrok()
def test_pjdl_selfcheck_responder(tmp_path):
    """The responder against a Python double of a correct Keyer: the outbox
    the double reads, the decode and the timing checks all pass."""
    clk = RTL_CLK_HZ
    frames = plan()
    rig = _DoubleRig(clk)
    resp = Responder(frames)
    out = []
    for drive in _keyer_double(frames, rig, out):
        resp(rig)
        rig.drive = drive
        rig.cycle += 1
        v = rig.level(LINE)                     # the pad after this cycle, as Rig.step records it
        if v != rig.trace[-1][1]:
            rig.trace.append((rig.cycle, v))
    assert out == outbox(frames), (bytes(out).hex(), bytes(outbox(frames)).hex())
    assert resp.contention == 0
    edges = rig.edges(LINE)
    probs = timing_problems(edges, frames, clk, resp.spans)
    assert not probs, probs
    got = decoded(pj.write_vcd(tmp_path / "r.vcd", clk, {"pjdl": edges}, rig.cycle))
    assert not decode_problems(got, frames), decode_problems(got, frames)


@pj.need_sigrok()
def test_pjdl_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    frames = plan()
    rig = pj.Rig(str(null), pj.CLOCKS[0])
    rig.add(Responder(frames))
    rig.send(inbox(frames))
    rig.run(cycles=rig.cycles(5_000_000))
    got = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert decode_problems(got, frames)
    assert rig.out[0] != outbox(frames)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one frame
    that asks for no response, so Keyer drives the line throughout and no
    line model is needed (the bench cannot run one)."""
    clk = clk_hz
    msg = b"PJDL\x00\xff"
    frames = [(msg, PLAIN, None, 0)]
    us = IDLE_US + seg_us(body_segs(msg)) + IDLE_US + 400

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        probs = decode_problems(got, frames)
        assert not probs, probs

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg), models=[],
                cycles=int(us * clk / 1e6), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_pjdl_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (RTL_CLK_HZ) and the bench's clock."""
    fw_missing()
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    assert rig.out[0] == [0x00], "outbox %s, want 00" % bytes(rig.out[0]).hex()
    case["check"](rig)
