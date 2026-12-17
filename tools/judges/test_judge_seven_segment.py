"""Judge for catalogue protocol 21, `seven_segment`: the segment lines A to G
of a common-cathode seven-segment display, driven the way a MAX7219 in
code-B mode drives them (facts K21.1 to K21.9 in the task sheet).

Keyer is the display driver. The host puts code-B codes (0x0 to 0xF) in
thread 0's inbox; the firmware shows each one for 31 ticks of 5 us and
blanks the segments for 1 tick (a 160 us digit slot, 1/32 blanking,
K21.5, K21.6), and keeps the display blank while the inbox is empty.

sigrok's `seven_segment` decoder annotates every pin state that lasts any
time and is in its character table. A change of character takes several
instructions (three segments are on uo pins written one at a time), so
the states in between must be patterns the decoder does not know, or they
show up as extra characters.

Pins (bench set F-007): A uo5 (21), B uo6 (22), C uo7 (23), D uio4 (4),
E uio5 (5), F uio6 (6), G uio7 (7).
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "seven_segment.s"
SEGS = "abcdefg"
PINS = {"a": 21, "b": 22, "c": 23, "d": 4, "e": 5, "f": 6, "g": 7}
RTL_CLK_HZ = 12_000_000          # a 5 us tick is 60 cycles (30 slots)

TICK_HZ = 200_000                # 5 us tick
ON_TICKS = 31                    # lit 31/32 of the slot (K21.6)
OFF_TICKS = 1                    # blank 1/32 of the slot (K21.6)
SLOT_TICKS = ON_TICKS + OFF_TICKS
TOL_NS = 1000                    # each lit or blank time, +-1 us
TRANS_NS = 1000                  # a change of character takes at most 1 us
BLANK_BY_NS = 2_000              # all seven lines low within 2 us of the thread starting
INIT_BLANK_NS = 5_000            # and held low one tick before the first character (the AD3 samples at 1 MS/s)
START_NS = 10_000                # a message's first character lit within 10 us of its byte
IDLE_NS = 40_000                 # the judge's pause between messages

# K21.1: code-B font, bit 6 = A ... bit 0 = G (MAX7219 Tables 5 and 6).
FONT = [0x7E, 0x30, 0x6D, 0x79, 0x33, 0x5B, 0x5F, 0x70,
        0x7F, 0x7B, 0x01, 0x4F, 0x37, 0x0E, 0x67, 0x00]
# What sigrok's decoder prints for each (its table has P as lower-case 'p').
TEXT = "0123456789-EHLp "
# The decoder's character table, same bit order (pinned commit 71f4514).
KNOWN = {int(x, 16) for x in (
    "00 01 02 04 05 06 08 09 0D 0E 0F 10 14 15 17 18 1C 1D 1F 20 22 23 27 2A 2B 30 33 37 38 3B 3C "
    "3D 3E 41 44 47 4E 4F 54 55 57 58 5B 5E 5F 62 65 66 67 6C 6D 6F 70 72 73 76 77 79 7B 7D 7E 7F").split()}
STACK = ["seven_segment:" + ":".join("%s=%s" % (s, s) for s in SEGS)
         + ":polarity=common-cathode:show_unknown=no"]


def messages():
    """One message with all sixteen codes, then five of 1 to 8 random codes."""
    rng = random.Random(21)
    allc = list(range(16))
    rng.shuffle(allc)
    out = [bytes(allc)]
    for _ in range(5):
        out.append(bytes(rng.randrange(16) for _ in range(rng.randrange(1, 9))))
    return out


def tick(clk_hz):
    return clk_hz // TICK_HZ


def slot(clk_hz):
    return SLOT_TICKS * tick(clk_hz)


def schedule(msgs, clk_hz):
    """[(send_cycle, codes)]: each message after the last one has been shown."""
    out, t = [], 0
    idle = round(IDLE_NS * clk_hz / 1e9)
    for m in msgs:
        out.append((t, bytes(m)))
        t += len(m) * slot(clk_hz) + idle
    return out, t


def expected_texts(codes):
    """What the decoder must read after the display is first blanked:
    the characters with one blank between each, runs of blanks merged,
    and no leading or trailing blank."""
    seq = []
    for i, c in enumerate(codes):
        if i:
            seq.append(" ")
        seq.append(TEXT[c & 15])
    return strip_blanks(seq)


def strip_blanks(seq):
    out = []
    for t in seq:
        if t == " " and out and out[-1] == " ":
            continue
        out.append(t)
    while out and out[0] == " ":
        out.pop(0)
    while out and out[-1] == " ":
        out.pop()
    return out


def pattern_states(sig):
    """{seg: [(cycle, level)]} -> [(cycle, pattern)], one entry per change."""
    ev = sorted((c, s, v) for s, e in sig.items() for c, v in e)
    lv = {s: 0 for s in SEGS}
    out = []
    i = 0
    while i < len(ev):
        c = ev[i][0]
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        p = sum(lv[s] << (6 - k) for k, s in enumerate(SEGS))
        if not out or out[-1][1] != p:
            out.append((c, p))
    return out


def edges_of(states):
    """[(cycle, pattern)] -> {seg: [(cycle, level)]}."""
    sig = {s: [] for s in SEGS}
    for c, p in states:
        for k, s in enumerate(SEGS):
            v = (p >> (6 - k)) & 1
            if not sig[s] or sig[s][-1][1] != v:
                sig[s].append((c, v))
    return sig


def first_blank(states):
    """The cycle at which all seven lines are first low (the firmware has
    blanked the display), or None."""
    return next((c for c, p in states if p == 0), None)


# ---------------------------------------------------------------- judging

def decoded(rig, path):
    """(texts, t0_cycle): what sigrok reads after the first blank, with
    consecutive blanks merged (the decoder splits a blank around an
    invisible state the decoder does not know)."""
    sig = {s: rig.edges(p) for s, p in PINS.items()}
    t0 = first_blank(pattern_states(sig))
    assert t0 is not None, "the seven segment lines were never all low (display never blanked)"
    anns = pj.decode(rig.vcd(path, PINS), STACK)
    t0_ns = rig.ns(t0)
    got = [a.text for a in anns if a.end > t0_ns + 500]
    return strip_blanks(got), t0


def check_decode(rig, path, codes):
    got, _ = decoded(rig, path)
    want = expected_texts(codes)
    assert got == want, "sent %s\nsigrok read  %r\nwanted       %r" % (bytes(codes).hex(), "".join(got), "".join(want))


def stable_states(states, t_end, clk_hz):
    """[(start, end, pattern)] of the first state and the states lasting at
    least TRANS_NS, with blanks merged across the short states between
    them, and the longest change (cycles) between two stable states."""
    lim = round(TRANS_NS * clk_hz / 1e9)
    out = []
    worst = 0
    for i, ((c, p), nxt) in enumerate(zip(states, states[1:] + [(t_end, None)])):
        if nxt[0] - c < lim and i:
            continue
        if out:
            gap = c - out[-1][1]
            if p == 0 and out[-1][2] == 0:
                out[-1] = (out[-1][0], nxt[0], 0)
                continue
            worst = max(worst, gap)
        out.append((c, nxt[0], p))
    return out, worst


def expected_stable(sched, clk_hz):
    """[(pattern, nominal ns or None, send_cycle or None)] after the first
    blank; None duration = free (idle). send_cycle marks the first
    character of a message."""
    out = [[0, None, None]]
    for t, codes in sched:
        for i, c in enumerate(codes):
            p = FONT[c & 15]
            last = i == len(codes) - 1
            items = [[p, ON_TICKS * 5000, t if i == 0 else None],
                     [0, None if last else OFF_TICKS * 5000, None]]
            for it in items:
                if it[0] == 0 and out[-1][0] == 0:
                    prev = out[-1]
                    prev[1] = None if prev[1] is None or it[1] is None else prev[1] + it[1]
                else:
                    out.append(it)
    return out


def check_timing(states, t_end, sched, clk_hz):
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    t0 = first_blank(states)
    assert t0 is not None, "the display was never blanked"
    assert ns(t0) <= BLANK_BY_NS, "display blanked %.2f us after start (limit %.0f us)" % (
        ns(t0) / 1e3, BLANK_BY_NS / 1e3)
    st, worst = stable_states([x for x in states if x[0] >= t0], t_end, clk_hz)
    assert ns(st[0][1] - st[0][0]) >= INIT_BLANK_NS - TOL_NS, "blank for %.2f us before the first character (at least %.0f us)" % (
        ns(st[0][1] - st[0][0]) / 1e3, (INIT_BLANK_NS - TOL_NS) / 1e3)
    want = expected_stable(sched, clk_hz)
    got_p = [p for _, _, p in st]
    want_p = [w[0] for w in want]
    assert got_p == want_p, "stable patterns %s\nwanted          %s" % (
        " ".join("%02X" % p for p in got_p[:40]), " ".join("%02X" % p for p in want_p[:40]))
    assert ns(worst) <= TRANS_NS, "a change of character took %.2f us (limit %.1f us)" % (ns(worst) / 1e3, TRANS_NS / 1e3)
    for (s, e, p), (wp, dur, sent) in zip(st, want):
        if dur is not None:
            tol = TOL_NS * (1 if dur <= ON_TICKS * 5000 else 2)
            assert abs(ns(e - s) - dur) <= tol, "pattern %02X at %.2f us held %.3f us, wanted %.1f +- %.1f us" % (
                p, ns(s) / 1e3, ns(e - s) / 1e3, dur / 1e3, tol / 1e3)
        if sent is not None and p:
            assert ns(s - sent) <= START_NS, "character %02X shown %.2f us after its byte was sent (limit %.0f us)" % (
                p, ns(s - sent) / 1e3, START_NS / 1e3)
    assert st[-1][2] == 0, "the display is not blank at the end"


# ---------------------------------------------------------------- the model

def model_states(sched, clk_hz, t_end):
    """The judge's own waveform: D to G pulled up until cycle 4, then blank
    for one tick; each character turned on and off through states the decoder does not
    know (scratch D+F on the uio lines while A, C, B change one at a time)."""
    st = [(0, 0x0F), (4, 0x00)]
    cur = 0
    V = 0x0F               # D E F G
    SCR = 0x08 | 0x02      # D + F
    T = tick(clk_hz)
    t_free = 4 + T

    def put(c, p):
        nonlocal cur
        if p != cur:
            st.append((c, p))
            cur = p
    for send, codes in sched:
        t = max(send + 20, t_free)
        for c in codes:
            p = FONT[c & 15]
            if p:
                k = t
                put(k, SCR)
                for bit in (0x40, 0x10, 0x20):               # A, C, B
                    k += 2
                    put(k, cur | (p & bit))
                k += 2
                put(k, (cur & ~V) | (p & V))
                k = t + ON_TICKS * T
                put(k, (cur & ~V) | SCR)
                for bit in (0x20, 0x40, 0x10):               # B, A, C
                    k += 2
                    put(k, cur & ~bit)
                k += 2
                put(k, 0)
            t += SLOT_TICKS * T
        t_free = t
    assert all(c < t_end for c, _ in st)
    return st


# ---------------------------------------------------------------- running

def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist (set KEYER_FW_DIR or put it in fw/)" % p)
    return p


_RUNS = {}


def run_fw(clk_hz, path=None):
    key = (clk_hz, path)
    if key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(fw_file(path), clk_hz)
    sched, t_end = schedule(messages(), clk_hz)
    for t, m in sched:
        rig.run(cycles=t - rig.cycle)
        rig.send(m)
    rig.run(cycles=t_end - rig.cycle)
    _RUNS[key] = (rig, sched, t_end)
    return _RUNS[key]


def all_codes(sched):
    return b"".join(m for _, m in sched)


class _Recording:
    """A model waveform offered through the Rig interface a check reads."""

    def __init__(self, sig, clk_hz, t_end):
        self.sig, self.clk_hz, self.cycle = sig, clk_hz, t_end

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin):
        return self.sig[next(s for s, p in PINS.items() if p == pin)]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def first_lit(sig):
    """(start, end) cycles of the first lit character's full pattern."""
    st = pattern_states(sig)
    for (c, p), nxt in zip(st, st[1:]):
        if p and p in FONT and nxt[0] - c > 100:
            return c, nxt[0]
    raise AssertionError("no character shown")


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_seven_segment_fits(clk_hz):
    p = fw_file()
    _, _, words = pj.assemble(p, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_seven_segment_decodes(clk_hz, tmp_path):
    rig, sched, _ = run_fw(clk_hz)
    check_decode(rig, tmp_path / "seg.vcd", all_codes(sched))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_seven_segment_timing(clk_hz):
    """Blank within 2 us and for at least 4 us before the first character
    (K21.7); each character lit 155 us +- 1 us, then blank 5 us +- 1 us
    (K21.5, K21.6); each change of character within 1 us; a message's
    first character within 10 us of its byte; blank while idle."""
    rig, sched, t_end = run_fw(clk_hz)
    sig = {s: rig.edges(p) for s, p in PINS.items()}
    check_timing(pattern_states(sig), t_end, sched, clk_hz)


@pj.need_sigrok()
def test_seven_segment_broken(tmp_path):
    rig, sched, _ = run_fw(pj.CLOCKS[0])
    sig = {s: rig.edges(p) for s, p in PINS.items()}
    c0, c1 = first_lit(sig)
    broken = pj.invert(sig["g"], c0, c1)                  # segment G of the first character
    got, _ = decoded(_Recording(dict(sig, g=broken), rig.clk_hz, rig.cycle), tmp_path / "b.vcd")
    assert got != expected_texts(all_codes(sched))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_seven_segment_selfcheck_model(clk_hz, tmp_path):
    sched, t_end = schedule(messages(), clk_hz)
    st = model_states(sched, clk_hz, t_end)
    # the model's in-between states are unknown to the decoder
    lim = round(TRANS_NS * clk_hz / 1e9)
    for (c, p), nxt in zip(st[1:], st[2:]):
        if nxt[0] - c < lim and p:
            assert p not in KNOWN, "model passes through %02X" % p
    check_timing(st, t_end, sched, clk_hz)
    rec = _Recording(edges_of(st), clk_hz, t_end)
    check_decode(rec, tmp_path / "m.vcd", all_codes(sched))
    # a broken copy fails: segment G inverted during the first character
    c0, c1 = first_lit(rec.sig)
    bad = _Recording(dict(rec.sig, g=pj.invert(rec.sig["g"], c0, c1)), clk_hz, t_end)
    got, _ = decoded(bad, tmp_path / "mb.vcd")
    assert got != expected_texts(all_codes(sched))
    # so does a naive driver that sets the segments one at a time, A to G
    naive, cur = [], 0
    for c, p in st:
        if p in KNOWN:
            for k in range(7):
                bit = 0x40 >> k
                if (cur ^ p) & bit:
                    cur ^= bit
                    naive.append((c + 2 * k, cur))
    nrec = _Recording(edges_of(naive), clk_hz, t_end)
    with pytest.raises(AssertionError):
        check_decode(nrec, tmp_path / "n.vcd", all_codes(sched))


@pj.need_sigrok()
def test_seven_segment_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sched, t_end = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        check_decode(rig, tmp_path / "n.vcd", all_codes(sched))
    sig = {s: rig.edges(p) for s, p in PINS.items()}
    with pytest.raises(AssertionError):
        check_timing(pattern_states(sig), t_end, sched, pj.CLOCKS[0])


RTL_MSG = bytes([8, 8, 0, 1, 2, 3, 4, 5, 6, 7, 9, 0xA, 0xB, 0xC, 0xD, 0xE])


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    50 MHz, recorded by the AD3 at 1 MS/s): sixteen codes, every non-blank
    code-B character and one repeat."""
    clk = clk_hz
    msg = RTL_MSG

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig, os.path.join(d, "rtl.vcd"), msg)

    cycles = len(msg) * SLOT_TICKS * tick(clk) + round(20_000 * clk / 1e9)
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_seven_segment_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
