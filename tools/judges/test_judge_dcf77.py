"""Hidden judge for catalogue protocol 13, dcf77 (docs/FACTORY.md): Keyer
plays the demodulated output of a DCF77 receiver (the time signal as a
pulse train on uo5). The writer's task sheet is TASK.md; facts K13.n and
sources SK13.n are in facts.md.

DCF77 sends one bit a second and one frame a minute, so the multi-frame
runs are at a low CLK_HZ (F-005): the firmware derives every delay from
CLK_HZ, so the wire timing is the protocol's real timing. The lead-in pulse
is also run at 60 and 50 MHz to show the derivation holds at the real
clocks.

What it checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's dcf77 decoder reads every frame that was sent (bits
  and fields, parities OK), with no warning annotation;
- timing: second marks on a 1 s grid, the 2 s minute gap, 100/200 ms
  pulses, the lead-in, all to 1 ms (the decoder accepts +-60 ms and more);
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes and broken
  copies fail; a firmware that only halts fails.
"""

import calendar
import datetime
import functools
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "dcf77.s"
DATA = 21                      # uo5: the receiver's demodulated output
SIM_RUNS = {100_000: 3, 50_000: 2}   # judge clock: messages sent back to back
SIM_CLK = 100_000
RTL_CLK_HZ = 2_000             # the nightly RTL run (F-005): about 121,000 cycles
MSG_LEN = 9
TOL_MS = 1.0                   # every edge, against its ideal time
LEAD_MAX_MS = 20.0             # lead-in rise after the whole first message is in
TAIL_S = 2.6                   # run past the last frame's second 59


# ---------------------------------------------------------------- content

def bcd(v):
    return ((v // 10) << 4) | (v % 10)


def bcd2int(b):
    """The decoder's own reading (common/srdhelper bcd2int)."""
    return (b & 0x0F) + ((b >> 4) * 10)


def messages(n, seed=13):
    """n 9-byte messages: random valid times (K13.3, K13.9), random bits 1-16
    and A2, exactly one of Z1/Z2 (K13.7). Odd messages also carry random
    values in the bits the sheet marks unused."""
    rng = random.Random(seed)
    out = []
    t0 = datetime.datetime(2000, 1, 1)
    for i in range(n):
        t = t0 + datetime.timedelta(minutes=rng.randrange(100 * 365 * 24 * 60))
        cest = rng.randrange(2)
        m = [rng.randrange(256), rng.randrange(256),
             cest | ((1 - cest) << 1) | (rng.randrange(2) << 2),
             bcd(t.minute), bcd(t.hour), bcd(t.day), t.isoweekday(), bcd(t.month), bcd(t.year % 100)]
        if i % 2:
            m[2] |= rng.randrange(32) << 3
            m[3] |= rng.randrange(2) << 7
            m[4] |= rng.randrange(4) << 6
            m[5] |= rng.randrange(4) << 6
            m[6] |= rng.randrange(32) << 3
            m[7] |= rng.randrange(8) << 5
        out.append(bytes(m))
    return out


def frame_bits(msg):
    """The 59 second marks 0-58 of a message (TASK.md table)."""
    def lsb(v, n):
        return [(v >> i) & 1 for i in range(n)]
    b = msg
    mins, hours = lsb(b[3], 7), lsb(b[4], 6)
    date = lsb(b[5], 6) + lsb(b[6], 3) + lsb(b[7], 5) + lsb(b[8], 8)
    bits = ([0] + lsb(b[0], 8) + lsb(b[1], 8) + lsb(b[2], 3) + [1]
            + mins + [sum(mins) & 1] + hours + [sum(hours) & 1] + date + [sum(date) & 1])
    assert len(bits) == 59
    return bits


def frame_fields(msg):
    """What sigrok's dcf77 puts in its Fields row for a good frame."""
    b = msg

    def flag(v, on, off):
        return on if v & 1 else off
    special = b[0] | ((b[1] & 0x3F) << 8)
    dow, mon = b[6] & 7, bcd2int(b[7] & 0x1F)
    return ["Start of minute (always 0)",
            "Special bits: {:014b}".format(special),
            "Call bit: %sset" % flag(b[1] >> 6, "", "not "),
            "Summer time announcement: %sactive" % flag(b[1] >> 7, "", "not "),
            "CEST: %sin effect" % flag(b[2], "", "not "),
            "CET: %sin effect" % flag(b[2] >> 1, "", "not "),
            "Leap second announcement: %sactive" % flag(b[2] >> 2, "", "not "),
            "Start of encoded time (always 1)",
            "Minutes: %d" % bcd2int(b[3] & 0x7F),
            "Minute parity: OK",
            "Hours: %d" % bcd2int(b[4] & 0x3F),
            "Hour parity: OK",
            "Day: %d" % bcd2int(b[5] & 0x3F),
            "Day of week: %d (%s)" % (dow, calendar.day_name[dow - 1]),
            "Month: %d (%s)" % (mon, calendar.month_name[mon]),
            "Year: %d" % bcd2int(b[8]),
            "Date parity: OK"]


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(frames, unknown, warnings) from sigrok's dcf77: frames is a list of
    (bits, fields) per minute the decoder synchronised on, unknown the
    number of bits it read before the first minute gap."""
    anns = pj.decode(vcd, ["dcf77:data=data"])
    frames, unknown, warnings = [], 0, []
    for a in anns:
        if a.row == "Warnings":
            warnings.append(a)
        elif a.row == "Bits":
            if a.text.startswith("Unknown bit"):
                unknown += 1
                continue
            k, v = map(int, re.match(r"Bit (\d+): (\d)", a.text).groups())
            if k == 0:
                frames.append(([], []))
            if not frames or len(frames[-1][0]) != k:
                warnings.append(a)
                continue
            frames[-1][0].append(v)
        elif a.row == "Fields":
            if not frames:
                warnings.append(a)
                continue
            frames[-1][1].append(a.text)
    return frames, unknown, warnings


def decode_problems(vcd, msgs):
    """[] when the recording decodes to exactly the frames of msgs."""
    frames, unknown, warnings = decoded(vcd)
    bad = []
    if warnings:
        bad.append("warning annotations: %s" % [(round(a.start / 1e9, 3), a.text) for a in warnings[:5]])
    if unknown > 1:
        bad.append("%d bits before the first minute gap (one lead-in pulse expected)" % unknown)
    # a lead-in that happens to fall 1.6-2.4 s after the recording starts is
    # read as a one-bit minute; nothing else may be short
    while frames and len(frames[0][0]) == 1 and len(frames) > len(msgs):
        frames = frames[1:]
    want = [(frame_bits(m), frame_fields(m)) for m in msgs]
    if len(frames) != len(want):
        bad.append("sigrok read %d minutes (bits per minute %s), %d were sent"
                   % (len(frames), [len(f[0]) for f in frames], len(want)))
    for i, (got, exp) in enumerate(zip(frames, want)):
        if got[0] != exp[0]:
            diff = [k for k in range(max(len(got[0]), 59)) if k >= len(got[0]) or got[0][k] != exp[0][k]]
            bad.append("minute %d: bits differ at %s" % (i, diff[:10]))
        if got[1] != exp[1]:
            d = [(g, e) for g, e in zip(got[1], exp[1]) if g != e] or (len(got[1]), len(exp[1]))
            bad.append("minute %d: fields differ: %s" % (i, d))
    return bad


# ---------------------------------------------------------------- timing

def timing_problems(edges, clk, msgs, t_end, start_cycle=0):
    """The timing the decoder does not check (TASK.md, K13.1, K13.2): one
    lead-in pulse of 100 ms soon after the start, bit 0 two seconds after
    it, every second mark on a 1 s grid from there (no drift, the minute
    gap exactly 2 s), pulses of 100 or 200 ms, nothing else. All to
    TOL_MS. Times are measured in cycles of clk."""
    ms = clk / 1000.0
    tol = TOL_MS * ms
    bad = []
    if edges[0][1] != 0:
        bad.append("DATA is high at the start (idle is low)")
    p = [(c, w) for c, w, v in pj.pulses(edges, t_end) if v == 1]
    want = 1 + 59 * len(msgs)
    if len(p) != want:
        bad.append("%d high pulses, %d expected (one lead-in and 59 per minute)" % (len(p), want))
    if not p:
        return bad
    lead, width = p[0]
    late = (lead - start_cycle) / ms - (MSG_LEN * pj.HOST_GAP) / ms
    if late > LEAD_MAX_MS:
        bad.append("lead-in rises %.1f ms after the message was in (at most %g)" % (late, LEAD_MAX_MS))
    if abs(width - 100 * ms) > tol:
        bad.append("lead-in pulse is %.3f ms (100 expected)" % (width / ms))
    if len(p) < 2:
        return bad
    t0 = p[1][0]
    if abs(t0 - lead - 2000 * ms) > tol:
        bad.append("bit 0 rises %.3f ms after the lead-in (2000 expected)" % ((t0 - lead) / ms))
    bits = [b for m in msgs for b in frame_bits(m)]
    for i, ((c, w), b) in enumerate(zip(p[1:], bits)):
        f, k = divmod(i, 59)
        ideal = t0 + (60 * f + k) * 1000 * ms
        if abs(c - ideal) > tol:
            bad.append("minute %d bit %d rises %.3f ms off the 1 s grid" % (f, k, (c - ideal) / ms))
        if abs(w - (200 if b else 100) * ms) > tol:
            bad.append("minute %d bit %d (value %d) is %.3f ms high" % (f, k, b, w / ms))
        if len(bad) > 8:
            break
    return bad


# ---------------------------------------------------------------- waveforms

def model_edges(msgs, clk, lead_ms=1.0):
    """The judge's own waveform of msgs, as TASK.md asks for it."""
    s = clk
    e = [(0, 0)]

    def pulse(t, w):
        e.append((int(round(t)), 1))
        e.append((int(round(t + w)), 0))
    lead = lead_ms * clk / 1000.0
    pulse(lead, s / 10)
    t0 = lead + 2 * s
    for i, b in enumerate(b for m in msgs for b in frame_bits(m)):
        f, k = divmod(i, 59)
        pulse(t0 + (60 * f + k) * s, s / 10 * (2 if b else 1))
    return e, run_cycles(clk, len(msgs))


def run_cycles(clk, n):
    return int(clk * (LEAD_MAX_MS / 1000 + 60 * n + TAIL_S))


def fw_file(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware under test)" % path)
    return path


@functools.lru_cache(maxsize=None)
def run_fw(clk, n, path=None):
    rig = pj.Rig(fw_file(path), clk)
    msgs = messages(n)
    rig.send(b"".join(msgs))
    rig.run(cycles=run_cycles(clk, n))
    return rig, msgs


def broken_bit(edges, clk, minute_bit=21):
    """Invert the second 100 ms of bit `minute_bit` of the first minute: a
    0 becomes a 1 and a 1 a 0."""
    rises = [c for c, v in edges if v == 1]
    if len(rises) < 2 + minute_bit:
        pytest.fail("only %d pulses on DATA: nothing to edit" % len(rises))
    c = rises[1 + minute_bit]
    return pj.invert(edges, c + clk // 10, c + clk // 5)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dcf77_fits(clk_hz):
    _, _, words = pj.assemble(fw_file(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw_file(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", sorted(SIM_RUNS, reverse=True))
def test_dcf77_decodes(clk_hz, tmp_path):
    rig, msgs = run_fw(clk_hz, SIM_RUNS[clk_hz])
    bad = decode_problems(rig.vcd(tmp_path / "d.vcd", {"data": DATA}), msgs)
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("clk_hz", sorted(SIM_RUNS, reverse=True))
def test_dcf77_timing(clk_hz):
    rig, msgs = run_fw(clk_hz, SIM_RUNS[clk_hz])
    bad = timing_problems(rig.edges(DATA), clk_hz, msgs, rig.cycle)
    assert not bad, "\n".join(bad)
    assert not rig.out[0], "the firmware wrote %s to its outbox (it writes nothing)" % rig.out[0]
    assert not rig.pending(0), "%d host bytes never went into the inbox" % rig.pending(0)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dcf77_timing_real_clock(clk_hz):
    """The lead-in at the chip's own clocks: the delays derived from CLK_HZ
    hold there too (the whole minute is too long to simulate at 60 MHz)."""
    rig = pj.Rig(fw_file(), clk_hz)
    rig.send(messages(1)[0])
    limit = int(clk_hz * (LEAD_MAX_MS + 105) / 1000) + MSG_LEN * pj.HOST_GAP
    while rig.cycle < limit and len(rig.edges(DATA)) < 3:
        rig.run(cycles=200_000)
    e = rig.edges(DATA)
    ms = clk_hz / 1000.0
    assert e[0][1] == 0, "DATA is high at the start"
    assert len(e) >= 3, "no complete lead-in pulse in the first %.0f ms" % (limit / ms)
    late = (e[1][0] - MSG_LEN * pj.HOST_GAP) / ms
    assert late <= LEAD_MAX_MS, "lead-in rises %.1f ms after the message was in" % late
    w = (e[2][0] - e[1][0]) / ms
    assert abs(w - 100) <= TOL_MS, "lead-in pulse is %.3f ms at %d Hz (100 expected)" % (w, clk_hz)


@pj.need_sigrok()
def test_dcf77_broken(tmp_path):
    rig, msgs = run_fw(SIM_CLK, SIM_RUNS[SIM_CLK])
    broken = broken_bit(rig.edges(DATA), SIM_CLK)
    bad = decode_problems(rig.vcd(tmp_path / "b.vcd", {"data": DATA}, edges={"data": broken}), msgs)
    assert bad, "an inverted minute bit still decodes to what was sent"


@pj.need_sigrok()
def test_dcf77_selfcheck_model(tmp_path):
    clk, msgs = SIM_CLK, messages(SIM_RUNS[SIM_CLK])
    edges, t_end = model_edges(msgs, clk)
    assert not decode_problems(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end), msgs)
    assert not timing_problems(edges, clk, msgs, t_end)
    broken = broken_bit(edges, clk)
    assert decode_problems(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end), msgs)
    # one second mark 3 ms late: sigrok does not notice, the timing check does
    late = [(c + (3 * clk // 1000 if i in (61, 62) else 0), v) for i, (c, v) in enumerate(edges)]
    assert not decode_problems(pj.write_vcd(tmp_path / "ml.vcd", clk, {"data": late}, t_end), msgs)
    assert timing_problems(late, clk, msgs, t_end)
    # a 1.9 s minute gap: sigrok still reads it, the timing check does not
    gap = [(c - (clk // 10 if c > 61 * clk else 0), v) for c, v in edges]
    assert not decode_problems(pj.write_vcd(tmp_path / "mg.vcd", clk, {"data": gap}, t_end), msgs)
    assert timing_problems(gap, clk, msgs, t_end)


@pj.need_sigrok()
def test_dcf77_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(RTL_CLK_HZ, 1, str(null))
    assert decode_problems(rig.vcd(tmp_path / "n.vcd", {"data": DATA}), msgs)
    assert timing_problems(rig.edges(DATA), RTL_CLK_HZ, msgs, rig.cycle)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz; record at
    least 64 s): one minute. The wire timing is real at any clock, so the
    clock is the caller's."""
    clk = int(clk_hz)
    msg = bytes([0xA5, 0x00, 0x02, 0x47, 0x09, 0x18, 0x01, 0x01, 0x27])   # CET, Mon 2027-01-18 09:47

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            bad = decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": DATA}), [msg])
        assert not bad, "\n".join(bad)

    # lead-in, 2 s, bits 0-58, the last pulse (at most 200 ms), a margin
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=int(clk * (LEAD_MAX_MS / 1000 + 60.0 + 0.4)), pins={"data": DATA}, check=check)


@pj.need_sigrok()
def test_dcf77_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
