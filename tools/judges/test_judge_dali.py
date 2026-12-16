"""Judge of protocol 18, `dali` (DALI, IEC 62386-101): Keyer is the control
device (the bus master). It sends forward frames (start bit, address byte,
data byte, MSB first, Manchester coded at 1200 bit/s) on one open-drain
line, uio4, and receives the backward frames that the judge's control-gear
model (`Gear`, a Python model on the same pin) sends in reply.

What the judge checks (TASK.md is the writer's sheet, facts.md the sources):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `dali` decoder (default polarity, active-low: idle
  high) reads every forward frame the host asked for, in order, and every
  reply the gear sent, with nothing else on the line; the outbox reports
  each reply (0x01, byte) and each silence (0x00, 0x00);
- timing (not checked by the decoder): every pulse of a forward frame is a
  half-bit or a double half-bit within the transmitter limits (K18.4,
  K18.5), the frame has 17 bits, and a forward frame starts at least 22 Te
  after the end of the frame before it (K18.7, K18.9);
- broken: a recording with one data bit inverted decodes to something else;
- self-checks without firmware: the judge's own waveform (a forward-frame
  transmitter plus the same `Gear` on a simulated wired-AND bus) passes the
  decode and timing checks and a broken copy fails; `halt` fails.
"""

import collections
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "dali.s"
PIN = 4                      # uio4: the DALI line, open drain, pulled up (bench set, F-007)
BIT_RATE = 1200              # K18.3
RTL_CLK_HZ = 1_200_000       # the RTL run: Te = 500 cycles exactly (F-005, the wire timing stays real)
RES_NS = 1000                # VCD resolution: 1 us (the decoder waits on every sample)

# Limits in seconds (facts.md).
HALF_MIN, HALF_MAX = 378.8e-6, 463.0e-6        # K18.4 and K18.5: transmitter half-bit
DOUBLE_MIN, DOUBLE_MAX = 757.6e-6, 925.9e-6    # the same for a double half-bit
RX_HALF = (333.3e-6, 500.0e-6)                 # K18.6: receiver half-bit
RX_DOUBLE = (666.7e-6, 1000.0e-6)              # K18.6: receiver double half-bit
STOP_S = 2400e-6                               # K18.6: a receiver's stop condition
SETTLE_TE = 22                                 # K18.7, K18.9: before a forward frame
REPLY_MIN_S, REPLY_MAX_S = 7 / 2400.0, 10.5e-3  # K18.8: the gear's reply starts in this window
LISTEN_TE = 26                                 # TASK.md: the firmware listens this long


def te(clk_hz):
    """The nominal half-bit Te in cycles (K18.3: 416.67 us)."""
    return clk_hz / (2.0 * BIT_RATE)


# ---------------------------------------------------------------- the messages

Item = collections.namedtuple("Item", "addr cmd reply delay_s scale")


def plan(seed=18, n=6):
    """The forward frames the host asks for and the gear's answer to each:
    reply None (silence) or a byte, sent delay_s after the forward frame
    ends, with half-bits `scale` times the nominal Te."""
    rng = random.Random(seed)
    items = [
        Item(0xFF, 0x90, 0xFF, REPLY_MIN_S, 1.0),        # broadcast QUERY STATUS, earliest reply, 0xFF
        Item(0x01, 0xA0, 0x00, REPLY_MAX_S, 1.08),       # short address 0 QUERY ACTUAL LEVEL, latest reply, slow gear
        Item(0xFE, 0x00, None, 0, 1.0),                  # broadcast arc power 0: no reply
    ]
    while len(items) < n:
        reply = rng.randrange(256) if rng.random() < 0.5 else None
        items.append(Item(rng.randrange(256), rng.randrange(256), reply,
                          rng.uniform(REPLY_MIN_S, REPLY_MAX_S), rng.choice((0.92, 1.0, 1.08))))
    return items


def inbox(items):
    return [b for it in items for b in (it.addr, it.cmd)]


def outbox(items):
    return [b for it in items for b in ((0, 0) if it.reply is None else (1, it.reply))]


def expected_texts(items):
    """sigrok's "Raw data" row, in order: the start bit and two bytes per
    forward frame, the start bit and one byte per reply."""
    out = []
    for it in items:
        out += ["Startbit: 1", "Raw data: %02X" % it.addr, "Raw data: %02X" % it.cmd]
        if it.reply is not None:
            out += ["Startbit: 1", "Reply: %02X" % it.reply]
    return out


# ---------------------------------------------------------------- line coding

def halves(bits):
    """Manchester half-bit levels on the line: a 1 is low then high, a 0 high
    then low (K18.2); the start bit is a 1."""
    out = []
    for b in [1] + list(bits):
        out += [1 - b, b]
    return out


def frame_bits(value, n):
    return [(value >> (n - 1 - i)) & 1 for i in range(n)]       # MSB first (K18.1)


def frame_events(start, value, n, te_cycles):
    """[(cycle, level)] of one frame from `start`, ending released (high)."""
    ev = []
    for i, v in enumerate(halves(frame_bits(value, n))):
        c = int(round(start + i * te_cycles))
        if not ev or ev[-1][1] != v:
            ev.append((c, v))
    end = int(round(start + 2 * (n + 1) * te_cycles))
    if ev[-1][1] != 1:
        ev.append((end, 1))
    return ev, end


Frame = collections.namedtuple("Frame", "start end bits pulses error")


def parse_frame(edges, clk_hz):
    """The judge's own receiver: one frame's edges [(cycle, level)], the
    first a fall from idle, the line high after the last. Pulses are
    classified with the receiver limits of K18.6. Returns a Frame; bits
    includes the start bit; error is None or a description."""
    pulses = []
    lv = []
    err = None
    for (c0, v), (c1, _) in zip(edges, edges[1:]):
        d = (c1 - c0) / clk_hz
        pulses.append((c0, c1 - c0, v))
        if RX_HALF[0] <= d <= RX_HALF[1]:
            lv.append(v)
        elif RX_DOUBLE[0] <= d <= RX_DOUBLE[1]:
            lv += [v, v]
        elif err is None:
            err = "a %s pulse of %.1f us at cycle %d" % ("low" if v == 0 else "high", d * 1e6, c0)
    start, last = edges[0][0], edges[-1][0]
    if edges[-1][1] != 1 and err is None:
        err = "the frame does not end high"
    n_meas = len(lv)
    if len(lv) % 2:
        lv.append(1)              # the second half of a final 1 runs into the stop condition
    end = last + ((last - start) / n_meas if (len(lv) != n_meas and n_meas) else 0)
    bits = []
    for a, b in zip(lv[0::2], lv[1::2]):
        if (a, b) == (0, 1):
            bits.append(1)
        elif (a, b) == (1, 0):
            bits.append(0)
        else:
            if err is None:
                err = "no mid-bit transition in bit %d" % len(bits)
            bits.append(None)
    if bits and bits[0] != 1 and err is None:
        err = "the start bit is not a 1"
    return Frame(start, int(round(end)), bits, pulses, err)


def value(bits):
    v = 0
    for b in bits:
        v = (v << 1) | (b or 0)
    return v


def frames_of(edges, clk_hz):
    """Split a line recording into frames: a frame begins with a fall from
    high and ends when the line has stayed high for the stop condition."""
    stop = STOP_S * clk_hz
    out = []
    cur = None
    for i, (c, v) in enumerate(edges):
        if i == 0:
            continue
        if cur is None:
            if v == 0:
                cur = [(c, 0)]
            continue
        cur.append((c, v))
        nxt = edges[i + 1][0] if i + 1 < len(edges) else None
        if v == 1 and (nxt is None or nxt - c >= stop):
            out.append(parse_frame(cur, clk_hz))
            cur = None
    if cur is not None:
        out.append(Frame(cur[0][0], cur[-1][0], [], [], "the recording ends inside a frame"))
    return out


# ---------------------------------------------------------------- the gear

class Gear:
    """The control gear on the line (a Rig model, model(rig) before each
    cycle): it receives forward frames with the receiver of parse_frame and,
    for the k-th forward frame, if it is the k-th of the plan and the plan
    has a reply, sends a backward frame (start bit and 8 bits) delay_s after
    the forward frame ended, with half-bits scale * Te. It pulls the line low
    with set_ext and releases it to the pull-up."""

    def __init__(self, clk_hz, items, pin=PIN):
        self.clk_hz, self.items, self.pin = clk_hz, items, pin
        self.te = te(clk_hz)
        self.stop = int(STOP_S * clk_hz)
        self.k = 0
        self.prev = 1
        self.rx = []
        self.tx = collections.deque()
        self.seen = []            # Frame of every forward frame received
        self.sent = []            # (start cycle, end cycle, byte) of every reply

    def __call__(self, rig):
        c = rig.cycle
        if self.tx:
            if c >= self.tx[0][0]:
                rig.set_ext(self.pin, self.tx.popleft()[1])
            return
        lv = rig.level(self.pin)
        if lv != self.prev:
            self.prev = lv
            if self.rx or lv == 0:
                self.rx.append((c, lv))
        elif self.rx and lv == 1 and c - self.rx[-1][0] >= self.stop:
            f = parse_frame(self.rx, self.clk_hz)
            self.rx = []
            self.seen.append(f)
            if f.error is None and len(f.bits) == 17:
                k = self.k
                self.k += 1
                if k < len(self.items):
                    it = self.items[k]
                    if it.reply is not None and value(f.bits[1:]) == (it.addr << 8 | it.cmd):
                        start = f.end + int(round(it.delay_s * self.clk_hz))
                        ev, end = frame_events(start, it.reply, 8, self.te * it.scale)
                        self.tx.extend(ev)
                        self.sent.append((start, end, it.reply))


class Bus:
    """A wired-AND line for the self-checks: the judge's own forward-frame
    transmitter (a list of edges) and a model on the Rig interface."""

    def __init__(self, clk_hz, ctrl_edges):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ctrl = ctrl_edges
        self.i = 0
        self.ext = 1
        self.trace = [(0, 1)]

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def _ctrl(self):
        while self.i + 1 < len(self.ctrl) and self.ctrl[self.i + 1][0] <= self.cycle:
            self.i += 1
        return self.ctrl[self.i][1]

    def level(self, pin):
        return self._ctrl() & self.ext

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0

    def run(self, models, cycles):
        for _ in range(int(cycles)):
            for f in models:
                f(self)
            self.cycle += 1
            v = self.level(PIN)
            if v != self.trace[-1][1]:
                self.trace.append((self.cycle, v))

    def edges(self, pin=PIN):
        return list(self.trace)


def model_run(items, clk_hz):
    """The judge's own control device on a Bus with the Gear: each forward
    frame starts 24 Te after a reply ends, or LISTEN_TE + 1 Te after the
    forward frame when there is none. Returns (bus, gear)."""
    t = te(clk_hz)
    ctrl = [(0, 1)]
    c = 4 * t
    for it in items:
        ev, end = frame_events(c, it.addr << 8 | it.cmd, 16, t)
        ctrl += ev
        if it.reply is None:
            c = end + (LISTEN_TE + 1) * t
        else:
            c = end + it.delay_s * clk_hz + 18 * t * it.scale + 24 * t
    bus = Bus(clk_hz, ctrl)
    gear = Gear(clk_hz, items)
    bus.run([gear], c)
    return bus, gear


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(raw texts, problems): the decoder's "Raw data" row in order, and any
    annotation outside its three rows (the decoder has no error or warning
    annotation; a frame of any length but 17 or 9 bits is dropped silently,
    which the comparison of the raw row catches)."""
    anns = pj.decode(vcd, ["dali:dali=dali"])
    raw = [a.text for a in anns if a.row == "Raw data"]
    problems = [a for a in anns if a.row not in ("Bits", "Raw data", "Fields")
                or "arning" in a.text or "rror" in a.text]
    return raw, problems


def check_decode(vcd, items):
    raw, problems = decoded(vcd)
    want = expected_texts(items)
    assert not problems, problems[:5]
    assert raw == want, "sigrok read %s, expected %s" % (raw, want)


def timing_problems(edges, clk_hz, gear_starts=()):
    """What the decoder does not check, on the firmware's forward frames."""
    t = te(clk_hz)
    out = []
    frames = frames_of(edges, clk_hz)
    own = 0
    for i, f in enumerate(frames):
        if any(abs(f.start - g) <= 4 for g in gear_starts):
            continue
        own += 1
        if f.error:
            out.append("frame at %.3f ms: %s" % (f.start / clk_hz * 1e3, f.error))
            continue
        if len(f.bits) != 17:
            out.append("frame at %.3f ms has %d bits, not 17" % (f.start / clk_hz * 1e3, len(f.bits)))
        for c0, d, v in f.pulses:
            s = d / clk_hz
            if not (HALF_MIN <= s <= HALF_MAX or DOUBLE_MIN <= s <= DOUBLE_MAX):
                out.append("pulse of %.1f us at %.3f ms (half-bit %.1f-%.1f us, double %.1f-%.1f us)"
                           % (s * 1e6, c0 / clk_hz * 1e3, HALF_MIN * 1e6, HALF_MAX * 1e6,
                              DOUBLE_MIN * 1e6, DOUBLE_MAX * 1e6))
        if i > 0:
            gap = f.start - frames[i - 1].end
            if gap < SETTLE_TE * t:
                out.append("forward frame at %.3f ms starts %.3f ms after the previous frame ends "
                           "(at least %.3f ms)" % (f.start / clk_hz * 1e3, gap / clk_hz * 1e3,
                                                  SETTLE_TE * t / clk_hz * 1e3))
    return out, own


# ---------------------------------------------------------------- the firmware

def fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the DALI firmware has not been handed in yet" % p)
    return p


def budget(items, clk_hz):
    return int(sum(130 for _ in items) * te(clk_hz)) + 40 * int(te(clk_hz))


_RUNS = {}


def run_fw(clk_hz, path=None, items=None, cycles=None):
    """Run the firmware with the gear; cached per clock for the default plan."""
    key = (clk_hz, path, cycles)
    if items is None and key in _RUNS:
        return _RUNS[key]
    its = items or plan()
    rig = pj.Rig(fw(path), clk_hz)
    gear = rig.add(Gear(clk_hz, its))
    rig.send(inbox(its))
    n = 2 * len(its)
    if cycles is None:
        rig.run(until=lambda r: len(r.out[0]) >= n, limit=budget(its, clk_hz))
    else:
        rig.run(cycles=cycles)
    rig.run(cycles=6 * te(clk_hz))            # the stop condition of the last frame
    res = (rig, gear, its)
    if items is None:
        _RUNS[key] = res
    return res


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dali_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dali_decodes(clk_hz, tmp_path):
    rig, gear, items = run_fw(clk_hz)
    assert [f.error for f in gear.seen if f.error] == [], "the gear could not read: %s" % gear.seen
    check_decode(rig.vcd(tmp_path / "dali.vcd", {"dali": PIN}, res_ns=RES_NS), items)
    assert rig.out[0] == outbox(items), "outbox %s, expected %s" % (
        [hex(b) for b in rig.out[0]], [hex(b) for b in outbox(items)])


def test_dali_timing():
    rig, gear, items = run_fw(pj.CLOCKS[0])
    problems, own = timing_problems(rig.edges(PIN), rig.clk_hz, [s for s, _, _ in gear.sent])
    assert not problems, problems[:8]
    assert own == len(items), "%d forward frames on the line for %d asked" % (own, len(items))


@pj.need_sigrok()
def test_dali_broken(tmp_path):
    rig, gear, items = run_fw(pj.CLOCKS[0])
    e = rig.edges(PIN)
    start = next(c for c, v in e if v == 0 and c > 0)      # the first start bit
    t = te(rig.clk_hz)
    broken = pj.invert(e, int(start + 8 * t), int(start + 10 * t))   # data bit 3 of the address byte
    raw, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"dali": PIN}, edges={"dali": broken}, res_ns=RES_NS))
    assert raw != expected_texts(items)


@pj.need_sigrok()
def test_dali_selfcheck_model(tmp_path):
    clk = RTL_CLK_HZ
    items = plan()
    bus, gear = model_run(items, clk)
    assert len(gear.sent) == sum(it.reply is not None for it in items), gear.seen
    edges = bus.edges()
    t_end = bus.cycle
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"dali": edges}, t_end, RES_NS), items)
    problems, own = timing_problems(edges, clk, [s for s, _, _ in gear.sent])
    assert not problems and own == len(items), problems
    start = edges[1][0]
    t = te(clk)
    broken = pj.invert(edges, int(start + 8 * t), int(start + 10 * t))
    raw, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"dali": broken}, t_end, RES_NS))
    assert raw != expected_texts(items)
    # a transmitter 15% slow is outside the transmitter limits
    slow, _ = frame_events(0, 0xFF90, 16, te(clk) * 1.15)
    slow = [(0, 1)] + [(c + 1000, v) for c, v in slow]
    problems, _ = timing_problems(slow, clk)
    assert problems


@pj.need_sigrok()
def test_dali_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, gear, items = run_fw(clk, str(null), items=plan(), cycles=int(70 * te(clk)))
    raw, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"dali": PIN}, res_ns=RES_NS))
    assert raw != expected_texts(items)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one forward
    frame, broadcast RECALL MAX LEVEL, that no gear answers, so the case
    needs no model on the line and the bench can run it. The cycles cover
    the frame, the firmware's listening window and the stop condition."""
    clk = clk_hz
    msg = [0xFF, 0x05]
    items = [Item(0xFF, 0x05, None, 0, 1.0)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            raw, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dali": PIN}, res_ns=RES_NS))
        assert not problems, problems[:5]
        assert raw == expected_texts(items), "sent %s, sigrok read %s" % (expected_texts(items), raw)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=msg, models=[],
                cycles=int(round((4 + 34 + LISTEN_TE + 8) * te(clk))), pins={"dali": PIN}, check=check)


@pj.need_sigrok()
def test_dali_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (at RTL_CLK_HZ)."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
