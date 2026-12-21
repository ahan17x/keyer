"""Judge for T2-23, sbus_futaba (Futaba S.BUS), tier 2 (docs/catalogue.md).

Keyer is the S.BUS source (the receiver's S.BUS output that servos read,
KT23.1): it sends one 25-byte S.BUS frame per host message on uo5,
100000 bit/s, 8E2, inverted on the wire (idle low). The recording is decoded
by sigrok's `uart` (baudrate=100000, parity=even, stop_bits=2,
invert_rx=yes) with `sbus_futaba` (default options) stacked on it.

Host message (thread 0's inbox): byte 0 = (n - 1) << 4 | flags, where flags
bit 0 = ch17, bit 1 = ch18, bit 2 = frame lost, bit 3 = failsafe; then n
channel values (n = 1..16), two bytes each, little-endian, 0..2047.
Channels n+1..16 are sent as 1024. Nothing is expected in the outbox.

Checks (TASK.md states each one):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: uart + sbus_futaba read every channel, digital channel and flag
  that was sent, 25 bytes per frame, header 0x0f and footer 0x00, with no
  warning, parity error, frame error or break;
- timing (60 and 50 MHz): every edge inside a byte on the 10 us grid from
  its start edge (within 1 % of a bit), the 25 bytes of a frame back to back
  (each start bit 120 us after the previous one, within 1 % of a bit), frame
  starts 7 ms apart (within 1 %), the first start bit within 1 ms of reset,
  no other edge;
- broken: one inverted data bit does not decode to the same content.
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sbus_futaba.s"
PIN = 16 + 5                 # uo5 (pad 21): the S.BUS line
BAUD = 100_000               # KT23.2
FRAME_BYTES = 25             # KT23.4
FRAME_PERIOD_S = 7e-3        # KT23.8 (high-speed mode), unverified
START_S = 1e-3               # the firmware's allowance from reset to the first start bit
TAIL_S = 0.5e-3              # idle recorded after the last frame (uart's IDLE needs 120 us)
DEFAULT = 1024               # channels the message does not give
RTL_CLK_HZ = 10_000_000      # nightly RTL run: 100 cycles a bit, wire timing unchanged (F-005)
STACK = ["uart:rx=sbus:baudrate=%d:parity=even:stop_bits=2:invert_rx=yes" % BAUD, "sbus_futaba"]


# ---------------------------------------------------------------- content

def messages(seed=23):
    """Four host messages: all 16 channels, one channel, two random counts;
    the flag nibbles between them set each flag bit at least once."""
    rng = random.Random(seed)
    out = []
    for n, flags in ((16, 0b0101), (1, 0b1010), (rng.randrange(2, 16), 0b0011),
                     (rng.randrange(2, 16), 0b1100)):
        vals = [rng.randrange(2048) for _ in range(n)]
        if n == 16:
            vals[0], vals[15] = 2047, 0
        out.append(message(vals, flags))
    return out


def message(vals, flags):
    b = [((len(vals) - 1) << 4) | (flags & 0xF)]
    for v in vals:
        b += [v & 0xFF, v >> 8]
    return bytes(b)


def parse(msg):
    """(16 channel values, flag nibble) of one host message."""
    n = (msg[0] >> 4) + 1
    vals = [msg[1 + 2 * i] | (msg[2 + 2 * i] << 8) for i in range(n)]
    return vals + [DEFAULT] * (16 - n), msg[0] & 0xF


def frame_bytes(msg):
    """The 25 S.BUS bytes of one message: 0x0F, 16 x 11 bits packed least
    significant bit first, the flag byte, 0x00 (KT23.4 to KT23.7)."""
    vals, flags = parse(msg)
    acc = nbits = 0
    data = []
    for v in vals:
        acc |= (v & 0x7FF) << nbits
        nbits += 11
        while nbits >= 8:
            data.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
    return bytes([0x0F] + data + [flags, 0x00])


def expected(msgs):
    """(channel row texts, framing row texts, uart bytes) sigrok should show."""
    ch, fr, raw = [], [], b""
    for m in msgs:
        vals, flags = parse(m)
        ch += ["%d" % v for v in vals] + ["%d" % (flags & 1), "%d" % ((flags >> 1) & 1)]
        fr += ["0x0f", "%d" % ((flags >> 2) & 1), "%d" % ((flags >> 3) & 1), "0x00"]
        raw += frame_bytes(m)
    return ch, fr, raw


# ---------------------------------------------------------------- the model

def bit_cycles(clk_hz):
    return clk_hz / BAUD


def model_edges(msgs, clk_hz, first_s=100e-6, slack=0.0):
    """The judge's own waveform: inverted 8E2 at 100000 bit/s, frames 7 ms
    apart, bytes back to back, the line low (idle) from reset. `slack` (0 to
    1) moves it to the edge of TASK.md's tolerances: each byte starts that
    fraction of the 1 % tolerance late, odd bit edges as much later again,
    the frame period that fraction of 1 % long."""
    t = bit_cycles(clk_hz)
    tol = slack * t / 100.0
    edges = [(0, 0)]
    for k, m in enumerate(msgs):
        c0 = round((first_s + k * FRAME_PERIOD_S * (1 + slack / 100.0)) * clk_hz)
        for j, b in enumerate(frame_bytes(m)):
            par = bin(b).count("1") & 1
            logic = [0] + [(b >> i) & 1 for i in range(8)] + [par, 1, 1]
            for i, lv in enumerate(logic):
                v = 1 - lv
                c = int(c0 + j * (12 * t + tol) + i * t + (tol if i % 2 else 0))
                if edges[-1][1] != v:
                    edges.append((c, v))
    t_end = round((first_s + (len(msgs) - 1) * FRAME_PERIOD_S * (1 + slack / 100.0)) * clk_hz
                  + FRAME_BYTES * (12 * t + tol) + TAIL_S * clk_hz)
    return edges, t_end


def run_cycles(nmsgs, clk_hz):
    """How long a run lasts: 1 ms to start, a frame period per further
    message, the 3 ms frame, 0.5 ms of idle."""
    return int(round((START_S + (nmsgs - 1) * FRAME_PERIOD_S + 3e-3 + TAIL_S) * clk_hz))


# ---------------------------------------------------------------- decoding

def problems_of(anns):
    return [a for a in anns
            if a.row in ("Warnings", "RX warnings", "RX breaks")
            or "rror" in a.text or "Break" in a.text]


def decoded(vcd):
    """(channel texts, framing texts, uart bytes, problems) from sigrok."""
    anns = pj.decode(vcd, STACK)
    ch = [a.text for a in anns if a.pd.startswith("sbus_futaba") and a.row == "Channels"]
    fr = [a.text for a in anns if a.pd.startswith("sbus_futaba") and a.row == "Framing"]
    raw = bytes(int(t, 16) for t in pj.texts(anns, "RX data", "uart") if len(t) == 2)
    return ch, fr, raw, problems_of(anns)


def assert_decodes(vcd, msgs):
    ch, fr, raw, problems = decoded(vcd)
    ech, efr, eraw = expected(msgs)
    assert not problems, "warning/error annotations: %s" % [(a.start, a.row, a.text) for a in problems[:6]]
    assert raw == eraw, "uart read %d bytes %s..., expected %d bytes %s..." % (
        len(raw), raw[:30].hex(), len(eraw), eraw[:30].hex())
    assert fr == efr, "framing/flags: sigrok %s, expected %s" % (fr[:12], efr[:12])
    assert ch == ech, "channels: sigrok %s, expected %s" % (ch[:18], ech[:18])


def same_content(vcd, msgs):
    ch, fr, raw, problems = decoded(vcd)
    ech, efr, eraw = expected(msgs)
    return (ch, fr, raw) == (ech, efr, eraw) and not problems


# ---------------------------------------------------------------- timing

def timing_errors(edges, clk_hz, nmsgs, t_end):
    """Every rule of TASK.md's timing section, measured on the edge list;
    returns a list of messages (empty when the line keeps them all)."""
    t = bit_cycles(clk_hz)
    tol = t / 100.0
    errs = []
    if edges[0][1] != 0:
        errs.append("the line is not low (idle) at reset")
    ev = [e for e in edges if e[0] > 0]
    starts = []
    i = 0
    while i < len(ev):
        c0, v = ev[i]
        if v != 1:
            errs.append("falling edge at cycle %d outside a byte" % c0)
            i += 1
            continue
        starts.append(c0)
        j = i + 1
        while j < len(ev) and ev[j][0] < c0 + 11.5 * t:
            off = ev[j][0] - c0
            k = round(off / t)
            if abs(off - k * t) > tol or not 1 <= k <= 10:
                errs.append("edge %.0f cycles (%.2f bits) into the byte starting at cycle %d"
                            % (off, off / t, c0))
            j += 1
        if (j > i + 1 and ev[j - 1][1] != 0) or (j == i + 1):
            errs.append("the byte starting at cycle %d does not end low (stop bits)" % c0)
        i = j
    frames = []
    for c in starts:
        if frames and abs(c - frames[-1][-1] - 12 * t) <= tol:
            frames[-1].append(c)
        else:
            frames.append([c])
    for f in frames:
        if len(f) != FRAME_BYTES:
            errs.append("a frame of %d back-to-back bytes (want 25) from cycle %d" % (len(f), f[0]))
    if len(frames) != nmsgs:
        errs.append("%d frames for %d messages" % (len(frames), nmsgs))
    if frames and frames[0][0] > START_S * clk_hz:
        errs.append("first start bit at %.3f ms after reset (at most 1 ms)" % (frames[0][0] / clk_hz * 1e3))
    per = FRAME_PERIOD_S * clk_hz
    for a, b in zip(frames, frames[1:]):
        if abs(b[0] - a[0] - per) > per / 100.0:
            errs.append("frames %.4f ms apart (7 ms +- 1 %%) at cycle %d" % ((b[0] - a[0]) / clk_hz * 1e3, b[0]))
    if starts and starts[-1] + 12 * t > t_end:
        errs.append("the last byte is not complete by the end of the run")
    return errs


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, path=None, msgs=None):
    key = (clk_hz, path)
    if path is None and msgs is None and key in _RUNS:
        return _RUNS[key]
    msgs = msgs or messages()
    fw = path or pj.fw_path(FW)
    if not os.path.exists(fw):
        pytest.fail("%s does not exist yet (the firmware is not written)" % fw)
    rig = pj.Rig(fw, clk_hz)
    rig.send(b"".join(msgs))
    rig.run(cycles=run_cycles(len(msgs), clk_hz))
    if path is None:
        _RUNS[key] = (rig, msgs)
    return rig, msgs


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sbus_futaba_fits(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware is not written)" % path)
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    for line in report.splitlines():
        assert not any(w in line for w in ("LATE", "UNBOUNDED", "LIMIT")), line


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sbus_futaba_decodes(clk_hz, tmp_path):
    rig, msgs = run_fw(clk_hz)
    assert_decodes(rig.vcd(tmp_path / "sbus.vcd", {"sbus": PIN}), msgs)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sbus_futaba_timing(clk_hz):
    rig, msgs = run_fw(clk_hz)
    errs = timing_errors(rig.edges(PIN), clk_hz, len(msgs), rig.cycle)
    assert not errs, "\n".join(errs[:10])


@pj.need_sigrok()
def test_sbus_futaba_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    e = rig.edges(PIN)
    first = next(c for c, v in e if v == 1 and c > 0)       # start bit of the header
    t = bit_cycles(clk)
    c0 = int(first + 12 * t + 4 * t)                          # data bit 3 of channel 1
    broken = pj.invert(e, c0, int(c0 + t))
    assert not same_content(rig.vcd(tmp_path / "b.vcd", {"sbus": PIN}, edges={"sbus": broken}), msgs)


@pj.need_sigrok()
def test_sbus_futaba_selfcheck_model(tmp_path):
    msgs = messages()
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        for slack in (0.0, 0.95):
            edges, t_end = model_edges(msgs, clk, slack=slack)
            errs = timing_errors(edges, clk, len(msgs), t_end)
            assert not errs, (clk, slack, errs[:3])
            assert_decodes(pj.write_vcd(tmp_path / ("m%d.vcd" % clk), clk, {"sbus": edges}, t_end), msgs)
    clk = pj.CLOCKS[0]
    edges, t_end = model_edges(msgs, clk)
    t = bit_cycles(clk)
    first = edges[1][0]
    c0 = int(first + 16 * t)
    broken = pj.invert(edges, c0, int(c0 + t))
    assert not same_content(pj.write_vcd(tmp_path / "mb.vcd", clk, {"sbus": broken}, t_end), msgs)
    # the timing check sees a byte one bit late, a 14 ms frame interval and a stray pulse
    late = [(c + (int(t) if c >= first + 12 * t else 0), v) for c, v in edges]
    assert timing_errors(late, clk, len(msgs), t_end + int(t))
    slow, s_end = model_edges(msgs[:2], clk)
    slow = [(c + (int(7e-3 * clk) if c > 3.5e-3 * clk else 0), v) for c, v in slow]
    assert timing_errors(slow, clk, 2, s_end + int(7e-3 * clk))
    stray = sorted(edges + [(t_end - 1000, 1), (t_end - 500, 0)])
    assert timing_errors(stray, clk, len(msgs), t_end)
    # rtl_case's check on the model: the RTL clock, and the bench (50 MHz
    # board, the analyser's 1 MS/s); and on a broken copy
    for clk, res in ((RTL_CLK_HZ, None), (50_000_000, 1000)):
        case = rtl_case(clk)
        edges, t_end = model_edges([bytes(case["inbox"])], clk)
        case["check"](_FakeRig(clk, edges, t_end, res))
        with pytest.raises(AssertionError):
            case["check"](_FakeRig(clk, pj.invert(edges, edges[1][0] + int(20 * bit_cycles(clk)),
                                                   edges[1][0] + int(21 * bit_cycles(clk))), t_end, res))
    # a message of 26 bytes, or a frame without its footer, shows a warning
    for extra in (b"\x00", None):
        def fb(m, extra=extra):
            b = frame_bytes(m)
            return b + extra if extra else b[:-1]
        cut = _edges_of([fb(m) for m in msgs[:1]], clk)
        ch, fr, raw, problems = decoded(pj.write_vcd(tmp_path / "x.vcd", clk, {"sbus": cut[0]}, cut[1]))
        assert problems or (ch, fr) != expected(msgs[:1])[:2]


class _FakeRig:
    """What check() reads of a rig (vcd, ns, cycles, clk_hz), over a model
    waveform; res_ns stands for a bench recording's sample time."""

    def __init__(self, clk_hz, edges, t_end, res_ns=None):
        self.clk_hz, self._edges, self.cycle, self._res = clk_hz, edges, t_end, res_ns

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, {n: self._edges for n in pins}, self.cycle, self._res)


def _edges_of(frames, clk_hz, first_s=100e-6):
    t = bit_cycles(clk_hz)
    edges = [(0, 0)]
    for k, fb in enumerate(frames):
        c0 = round((first_s + k * FRAME_PERIOD_S) * clk_hz)
        for j, b in enumerate(fb):
            par = bin(b).count("1") & 1
            for i, lv in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [par, 1, 1]):
                v = 1 - lv
                if edges[-1][1] != v:
                    edges.append((int(round(c0 + (12 * j + i) * t)), v))
    return edges, round((first_s + (len(frames) - 1) * FRAME_PERIOD_S) * clk_hz
                        + 26 * 12 * t + TAIL_S * clk_hz)


@pj.need_sigrok()
def test_sbus_futaba_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(pj.CLOCKS[0], str(null), messages())
    assert not same_content(rig.vcd(tmp_path / "n.vcd", {"sbus": PIN}), msgs)
    assert timing_errors(rig.edges(PIN), pj.CLOCKS[0], len(msgs), rig.cycle)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one message
    of 15 bytes, seven channels and all four flag bits, one S.BUS frame."""
    clk = int(clk_hz)
    msg = message([0, 2047, 1, 1024, 0x555, 0x2AA, 192], 0b1111)
    cycles = run_cycles(1, clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), {"sbus": PIN}), [msg])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=cycles, pins={"sbus": PIN}, check=check)


@pj.need_sigrok()
def test_sbus_futaba_rtl_case():
    """rtl_case() on the golden model at RTL_CLK_HZ, the way
    test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware is not written)" % path)
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
