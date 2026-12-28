"""Hidden judge for round 2's R2-27, `sgpio`: the target (backplane) of an
SFF-8485 SGPIO bus (Revision 0.7), written from the specification; facts.md
has the quotes (KR27.<n>).

The judge plays the initiator: it drives SClock, SLoad and SDataOut. The
firmware must find the bit streams, answer on SDataIn with the bytes the host
gave it, show OD0.0 to OD3.2 on twelve indicator pins, report every stream to
the host, and turn the indicators off when the initiator is gone for 64 ms.

How a run is judged (check()):
- Script composes what is sent: clocks, data, and from them the expected
  report, SDataIn bits and indicator values. Nothing in it looks at the
  recording.
- decode_wire() reads the four bus lines from the recorded edges alone, by
  the source's rules (latch on falling SClock, a stream starts after a SLoad
  of 1 that follows five or more 0s). What it reads must equal what was sent
  and what the host wanted on SDataIn.
- decode_report() parses the outbox bytes; they must hold the same streams.
- the SDataIn windows, the indicator pins and the report's delay are checked
  on the edges.
Self-checks run a Python target at both ends and the middle of every limit
through the same check(), and broken copies of each, which must all fail.
"""

import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/sgpio.s"
SCLK, SLOAD, SDOUT, SDIN = 11, 12, 13, 4
LEDS = (18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 5, 6)      # OD0.0 OD0.1 OD0.2 OD1.0 ... OD3.2
LONG_CLK = 20_000_000       # the runs that hold the bus for tens of ms

# SFF-8485 table 5 (KR27.5 to KR27.9), ns
T_PERIOD, T_HIGH, T_LOW, T_SU, T_H = 10_000, 4_400, 4_700, 200, 4_400
T_PERIOD_MAX = 31_250_000
# SDataIn at the target's pin: T_SU + rise time 300 + wire delay 50 each way
# + skew 10 (KR27.8, KR27.10, KR27.11)
T_SU_PIN = 200 + 300 + 2 * 50 + 10
T_RESET = 64_000_000        # KR27.20
# TASK.md's own limits, ns
T_RESET_MAX = 68_000_000
T_LED = 10_000
T_REPORT = 50_000
T_INIT = 100_000
T_IDLE = 300_000            # released lines before the first clock

END, RESET = 0x80, 0xC0


# ------------------------------------------------------------ what is sent

class Stream:
    """One bit stream as sent. od: its SDataOut bits; ids: its SDataIn bits as
    the host wants them; falls: the index of the SClock fall of each bit."""

    def __init__(self, load, od, ids, falls, cut=False):
        self.load, self.od, self.ids, self.falls, self.cut = load, od, ids, falls, cut


class Script:
    """The initiator's waveform and what a right target does with it."""

    def __init__(self, clk_hz, seed, mode="fast"):
        self.clk, self.rng, self.mode = clk_hz, random.Random(seed), mode
        self.ev = [(0, SCLK, 1), (0, SLOAD, 1), (0, SDOUT, 1)]
        self.t = self.up(T_IDLE)            # where the next clock begins
        self.fall = None                    # the last fall, cycles
        self.nfalls = 0
        self.streams = []
        self.inbox = []
        self.resets = []                    # (falls before it, cycle all lines are 1)
        self.high = True

    def up(self, ns):
        return int(math.ceil(ns * self.clk / 1e9 - 1e-9))

    # one clock period: SClock rises, stays high, falls (the bit is latched), stays low
    def clock(self, sl, sd, high=None, low=None):
        r = self.rng
        hi, lo = self.up(T_HIGH), self.up(T_LOW)
        per = self.up(T_PERIOD)
        # the period is measured from rise to rise and from fall to fall (figure 5)
        least = max(hi, per - (self.t - self.fall))
        if self.mode == "slow" and high is None and low is None:
            per = self.up(r.choice((10_000, 12_500, 31_000, 100_000, 250_000)))
            if r.random() < 0.05:
                per += self.up(r.randrange(500_000, 1_500_000))
            h = r.choice((least, per - lo, r.randrange(least, per - lo + 1)))
            w = per - h
        else:
            h = self.up(high) if high else (r.choice((least, per - lo)) if self.mode == "edges"
                                            else r.randrange(least, per - lo + 1))
            w = self.up(low) if low else per - min(h, per - lo) if r.random() < 0.5 else per - hi
        rise = self.t
        fall = rise + h
        for pin, v in ((SLOAD, sl), (SDOUT, sd)):
            at = rise
            if self.mode == "edges":        # as early as T_H, as late as T_SU allows
                at = r.choice((rise, self.fall + self.up(T_H), fall - self.up(T_SU)))
            self.ev.append((at, pin, v))
        self.ev.append((rise, SCLK, 1))
        self._fall(fall, w)

    def _fall(self, fall, low):
        self.ev.append((fall, SCLK, 0))
        self.fall = fall
        self.t = fall + low
        self.nfalls += 1

    def start(self, sl, sd):
        """The first fall when SClock is already 1 (a released bus)."""
        self.ev += [(self.t, SLOAD, sl), (self.t, SDOUT, sd)]
        self._fall(self.t + self.up(T_HIGH), self.up(T_PERIOD - T_HIGH))

    # finding the first stream
    def power_on(self, n=12):
        """KR27.17: SLoad is already 1 at the first fall; L0 is 0 in this first
        stream. No five 0s came before, so the target joins at its end."""
        self.start(1, 1)
        r = self.rng
        for i in range(n):
            self.clock(1 if i == n - 1 else r.randrange(2) if 1 <= i < 4 else 0, r.randrange(2))

    def join(self, loads=(0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1)):
        """In the middle of a stream; a 1 after four 0s is no start, a 1
        after five is."""
        self.start(loads[0], self.rng.randrange(2))
        for v in loads[1:]:
            self.clock(v, self.rng.randrange(2))

    # streams
    def stream(self, n, load=None, drives=None, od=None, extra=(), cut=None, first=None, last=None):
        """n bits. drives: how many drives the host's record holds. extra: bits
        with a SLoad of 1 that is no start. cut: clocks sent before the bus is
        given up. first, last: (high, low) of the first and the last clock."""
        r = self.rng
        whole = (n + 2) // 3
        load = r.randrange(16) if load is None else load
        drives = r.randrange(whole + 1) if drives is None else drives
        od = [r.randrange(2) for _ in range(n)] if od is None else od
        assert drives <= whole
        rec = [r.randrange(8) for _ in range(drives)]
        self.inbox += rec + [END]
        ids = [(rec[i // 3] >> (i % 3)) & 1 if i // 3 < drives else 1 for i in range(n)]
        k0 = self.nfalls
        zeros = 0
        m = n if cut is None else cut
        for i in range(m):
            sl = 1 if i == n - 1 or i in extra else (load >> i) & 1 if i < 4 else 0
            if i == n - 1:
                assert zeros >= 5, "the judge's own stream has no legal end"
            elif sl:
                assert i < 4 or zeros < 5, "the judge's extra SLoad would be a start"
            zeros = 0 if sl else zeros + 1
            h, lo = (first or (None, None)) if i == 0 else (last or (None, None)) if i == n - 1 else (None, None)
            self.clock(sl, od[i], h, lo)
        self.streams.append(Stream(load, od[:m], ids[:m], list(range(k0, k0 + m)), cut is not None))

    def release(self, hold_ns):
        """The initiator lets go of all lines (a reset) for hold_ns."""
        for pin in (SLOAD, SDOUT, SCLK):
            self.ev.append((self.t, pin, 1))
        self.resets.append((self.nfalls, self.t))
        self.t += self.up(hold_ns)

    def finish(self):
        """SClock stays 0, SLoad 0 (KR27.18); one more, empty, record."""
        at = self.fall + self.up(T_H)
        self.ev += [(at, SLOAD, 0), (at, SDOUT, 0)]
        self.inbox.append(END)
        self.t_end = self.t + self.up(200_000)
        self.ev.sort(key=lambda e: e[0])
        return self

    # the line model
    def model(self):
        ev, pos = self.ev, [0]

        def initiator(rig):
            while pos[0] < len(ev) and ev[pos[0]][0] <= rig.cycle:
                rig.set_ext(ev[pos[0]][1], ev[pos[0]][2])
                pos[0] += 1
        return initiator

    def line_edges(self):
        """The three lines as proto_judge records them (a change made before
        cycle c is in the pads of cycle c + 1)."""
        out = {}
        for pin in (SCLK, SLOAD, SDOUT):
            e = [(0, 0)]
            for c, p, v in self.ev:
                if p == pin and e[-1][1] != v:
                    if e[-1][0] == c + 1:
                        e.pop()
                    e.append((c + 1, v))
            out[pin] = e
        return out

    def report(self):
        """[(byte, fall index it follows, or None for a reset)]"""
        out = []
        marks = [(s.falls[0], 0, s) for s in self.streams] + [(k, 1, None) for k, _ in self.resets]
        for _, kind, s in sorted(marks, key=lambda x: (x[0], x[1])):
            if kind:
                out.append((RESET, None))
                continue
            n = len(s.od)
            for d in range(0, n - n % 3 if s.cut else n, 3):
                bits = s.od[d:d + 3]
                out.append((sum(b << i for i, b in enumerate(bits)), s.falls[min(d + 2, n - 1)]))
            if not s.cut:
                out.append((END | (n % 3) << 4 | s.load, s.falls[-1]))
        return out


# ------------------------------------------------------ reading a recording

def level(edges, c):
    lo, hi = 0, len(edges)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if edges[mid][0] <= c:
            lo = mid
        else:
            hi = mid
    return edges[lo][1]


def changes(edges, a, b):
    """Changes at cycles a < c < b (a level is what the pad shows from c on)."""
    return [c for c, _ in edges[1:] if a < c < b]


def falls_of(edges):
    return [c for (_, u), (c, v) in zip(edges, edges[1:]) if u == 1 and v == 0]


def rises_of(edges):
    return [c for (_, u), (c, v) in zip(edges, edges[1:]) if u == 0 and v == 1]


def all_high(edge_lists, t_end):
    """[(from, to)] where every line is 1."""
    pts = sorted({c for e in edge_lists for c, _ in e})
    out = []
    for a, b in zip(pts, pts[1:] + [t_end]):
        if all(level(e, a) for e in edge_lists):
            if out and out[-1][1] == a:
                out[-1] = (out[-1][0], b)
            else:
                out.append((a, b))
    return out


def decode_wire(sclk, sload, sdout, sdin, clk_hz, t_end):
    """The streams on the bus, from the edges alone:
    ([(L nibble or None, SDataOut bits, SDataIn bits, ended)], [SDataIn before
    any stream], resets). A new stream begins after each SLoad of 1 that has
    five or more 0s before it (KR27.16)."""
    quiet = [a + T_RESET * clk_hz / 1e9 for a, b in all_high((sclk, sload, sdout), t_end)
             if (b - a) * 1e9 / clk_hz >= T_RESET]
    done, stray, cur, zeros, nq = [], [], None, 0, 0
    for f in falls_of(sclk):
        while nq < len(quiet) and quiet[nq] <= f:
            if cur is not None:
                done.append((cur, False))
            cur, zeros, nq = None, 0, nq + 1
        ld, o, i = level(sload, f), level(sdout, f), level(sdin, f)
        if cur is None:
            stray.append(i)
        else:
            cur.append((ld, o, i))
        if ld and zeros >= 5:
            if cur is not None:
                done.append((cur, True))
            cur = []
        zeros = 0 if ld else zeros + 1
    if cur:
        done.append((cur, False))
    out = []
    for bits, ended in done:
        load = sum(b[0] << k for k, b in enumerate(bits[:4])) if len(bits) >= 4 else None
        out.append((load, [b[1] for b in bits], [b[2] for b in bits], ended))
    return out, stray, len(quiet)


def decode_report(data):
    """The host's view: [("stream", L, bits) | ("reset", bits of a cut stream)]."""
    out, bits = [], []
    for k, b in enumerate(data):
        if b < 8:
            bits += [(b >> i) & 1 for i in range(3)]
        elif b == RESET:
            out.append(("reset", bits))
            bits = []
        elif b & 0xC0 == END and (b >> 4) & 3 != 3:
            n = (b >> 4) & 3
            if n:
                if not bits or any(bits[len(bits) - 3 + n:]):
                    raise AssertionError("report byte %d (0x%02x): bits past the stream's end are not 0" % (k, b))
                bits = bits[:len(bits) - 3 + n]
            out.append(("stream", b & 15, bits))
            bits = []
        else:
            raise AssertionError("report byte %d is 0x%02x, which means nothing" % (k, b))
    if bits:
        out.append(("open", bits))
    return out


# -------------------------------------------------------------- the checks

def check_lines(script, rec):
    """What is on the bus is what was sent, and SDataIn is what the host gave."""
    e = {p: rec.edges(p) for p in (SCLK, SLOAD, SDOUT, SDIN)}
    got, stray, resets = decode_wire(e[SCLK], e[SLOAD], e[SDOUT], e[SDIN], rec.clk_hz, script.t_end)
    assert resets == len(script.resets)
    assert len(got) == len(script.streams), "%d streams on the bus, %d sent" % (len(got), len(script.streams))
    assert all(stray), "SDataIn was 0 at a clock outside every stream the target can know of"
    for k, (s, (load, od, ids, ended)) in enumerate(zip(script.streams, got)):
        assert ended != s.cut and od == s.od and load in (None, s.load), "stream %d on SLoad or SDataOut is not the one sent" % k
        assert ids == s.ids, "stream %d of %d bits: SDataIn read %s, the host gave %s" % (
            k, len(od), "".join(map(str, ids)), "".join(map(str, s.ids)))


def check_report(script, rec):
    want = [b for b, _ in script.report()]
    got = list(rec.out[0])
    assert decode_report(got) == decode_report(want) and got == want, \
        "report to the host is %s, must be %s" % (bytes(got).hex(" "), bytes(want).hex(" "))


def check_sdin_timing(script, rec):
    """T_SU_PIN before and T_H after every fall; released outside streams."""
    e = rec.edges(SDIN)
    ns = rec.clk_hz / 1e9
    falls = falls_of(rec.edges(SCLK))
    for k, f in enumerate(falls):
        bad = changes(e, f - T_SU_PIN * ns, f + T_H * ns)
        assert not bad, "SDataIn changes %+.0f ns from SClock fall %d (steady from %d before to %d after)" % (
            (bad[0] - f) / ns, k, T_SU_PIN, T_H)
    first = falls[script.streams[0].falls[0] - 1]       # the fall that starts the first stream
    spans = [(0, first)]
    for k, _ in script.resets:
        a = rec_release(rec, falls[k - 1])
        nxt = [s for s in script.streams if s.falls[0] > k]
        spans.append((a + T_RESET_MAX * ns, falls[nxt[0].falls[0] - 1]))
    for a, b in spans:
        assert level(e, a) == 1 and not changes(e, a, b), \
            "SDataIn is not released between cycles %d and %d, outside every stream" % (a, b)


def rec_release(rec, after):
    """The cycle from which all three lines are 1, after the fall at `after`."""
    return max(next(c for c, v in rec.edges(p) if c > after and v == 1) if level(rec.edges(p), after) == 0 else after
               for p in (SCLK, SLOAD, SDOUT))


def check_leds(script, rec):
    ns = rec.clk_hz / 1e9
    falls = falls_of(rec.edges(SCLK))
    marks = sorted([(s.falls[0], 0, s) for s in script.streams] + [(k, 1, None) for k, _ in script.resets],
                   key=lambda x: (x[0], x[1]))
    for p, pin in enumerate(LEDS):
        name = "indicator OD%d.%d (pin %d)" % (p // 3, p % 3, pin)
        e = rec.edges(pin)
        segs = []                               # (from, to, allowed levels, most changes)
        t, val = T_INIT * ns, {0}
        for at, kind, s in marks:
            if kind:
                a = rec_release(rec, falls[at - 1])
                segs.append((t, a + T_RESET * ns, val, 1 if len(val) == 2 else 0))
                segs.append((a + T_RESET * ns, a + T_RESET_MAX * ns, val | {0}, 1 if 1 in val else 0))
                t, val = a + T_RESET_MAX * ns, {0}
            elif s.cut:
                if p < len(s.od):
                    new = val | {s.od[p]}
                    segs.append((t, falls[s.falls[p]], val, 0 if len(val) == 1 else 99))
                    t, val = falls[s.falls[p]], new
            elif p < len(s.od):
                at, end = falls[s.falls[p]], falls[s.falls[-1]] + T_LED * ns
                segs.append((t, at, val, 0 if len(val) == 1 else 99))
                new = val | {s.od[p]}
                segs.append((at, end, new, 99 if len(val) == 2 else len(new) - 1))
                t, val = end, {s.od[p]}
            else:                               # a short stream that did not carry it
                end = falls[s.falls[-1]]
                segs.append((t, end, val, 0 if len(val) == 1 else 99))
                t, val = end, {0, 1}
        segs.append((t, script.t_end, val, 0 if len(val) == 1 else 99))
        for a, b, ok, most in segs:
            c = changes(e, a, b)
            assert level(e, a) in ok, "%s is %d at %.1f us, must be %s" % (name, level(e, a), a / ns / 1e3, sorted(ok))
            assert len(c) <= most, "%s changes at %.1f us, where it must keep its level" % (name, c[most] / ns / 1e3)


def check_report_timing(script, rec):
    ns = rec.clk_hz / 1e9
    falls = falls_of(rec.edges(SCLK))
    rel = [rec_release(rec, falls[k - 1]) for k, _ in script.resets]
    for k, ((b, f), at) in enumerate(zip(script.report(), rec.out_at[0])):
        if f is None:
            d = (at - rel.pop(0)) / ns
            assert T_RESET <= d <= T_RESET_MAX, "0xC0 comes %.3f ms after the lines went to 1" % (d / 1e6)
        else:
            d = (at - falls[f]) / ns
            assert 0 <= d <= T_REPORT, "report byte %d (0x%02x) comes %.1f us after its last bit" % (k, b, d / 1e3)


def check_open_drain(rec):
    assert rec.driven_high is None, "SDataIn is driven to 1 at cycle %d (open drain: release it)" % rec.driven_high


CHECKS = (check_lines, check_sdin_timing, check_leds, check_report)


def check(script, rec):
    for f in CHECKS + (check_report_timing,):
        f(script, rec)
    check_open_drain(rec)


# ---------------------------------------------------------------- the runs

def plan(group, clk_hz, seed=1):
    """The messages of a run, by name."""
    if group == "short":                        # many short streams at 100 kHz
        s = Script(clk_hz, seed)
        s.power_on()
        for n in (12, 12, 13, 14, 15):
            s.stream(n)
        s.stream(12, load=0xF, drives=4, od=[1] * 12)
        s.stream(12, load=0x0, drives=0, od=[0] * 12)
        for _ in range(6):
            s.stream(s.rng.randrange(12, 31))
    elif group == "long":                       # 64 drives (table 36) and more
        s = Script(clk_hz, seed + 10)
        s.join()
        s.stream(192, drives=64)
        s.stream(12, drives=4)
        s.stream(240, drives=80)
        s.stream(47)
        s.stream(97, drives=4)
    elif group == "edges":                      # duty, setup and hold at table 5's limits
        s = Script(clk_hz, seed + 20, "edges")
        s.join()
        for _ in range(9):
            s.stream(s.rng.randrange(12, 40))
    elif group == "slow":                       # no constant clock, pauses
        s = Script(clk_hz, seed + 30, "slow")
        s.power_on(14)
        for n in (12, 17, 24, 13):
            s.stream(n)
    elif group == "restart":                    # streams cut short by a restart; a SLoad that is none
        s = Script(clk_hz, seed + 40)
        s.join()
        s.stream(12)
        s.stream(10, load=0x8 | s.rng.randrange(8))         # exactly five 0s after L3
        s.stream(21, load=0xA, extra=(8,))                  # a 1 after four 0s
        s.stream(6, load=0x0)                               # L0 to bit 4 are the five 0s
        s.stream(13)
        s.stream(26, load=0xD, extra=(4, 6, 10))
        s.stream(8, load=0x2 | s.rng.randrange(2))
        s.stream(11)
        s.stream(12, drives=4)
    elif group in ("reset", "reset_long"):      # the initiator is gone in the middle of a stream
        s = Script(clk_hz, seed + 50)
        s.power_on()
        s.stream(15)
        s.stream(12, od=[1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 1, 1])
        od = [s.rng.randrange(2) for _ in range(30)]
        od[9] = 1                               # OD3.0 is lit when the bus is given up, whichever it shows
        s.stream(30, drives=10, od=od, cut=s.rng.randrange(5, 24))
        s.release(136_000_000 if group == "reset_long" else 70_000_000)
        s.power_on(13)
        s.stream(12, drives=4)
        s.stream(16)
    elif group == "busy":                       # 140 ms of 1s, but each 35 ms one line is low for 20 us
        s = Script(clk_hz, seed + 60)
        s.power_on()
        s.stream(12, od=[1, 0, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1])
        s.stream(15, od=[1] * 15, last=(105_040_000, 20_000))       # SClock is the third to go low
        rise = s.fall - s.up(105_040_000)
        for pin, at in ((SLOAD, 35_000_000), (SDOUT, 70_020_000)):
            s.ev += [(rise + s.up(at), pin, 0), (rise + s.up(at + 20_000), pin, 1)]
        s.stream(14, od=[1] + [s.rng.randrange(2) for _ in range(13)], load=5, first=(35_000_000, None))
        s.stream(13)
    elif group == "hz32":                       # table 5's longest period, in a stream
        s = Script(clk_hz, seed + 70)
        s.join()
        s.stream(12)
        half = T_PERIOD_MAX // 2
        s.stream(12, load=1, od=[1] + [0, 1] * 5 + [1], first=(half, half), last=(half, half))
        s.stream(13)
    else:
        raise ValueError(group)
    return s.finish()


class Monitor:
    """Whether the core ever drives SDataIn to 1."""

    def __init__(self, rig):
        rig.driven_high = None

    def __call__(self, rig):
        if rig.driven_high is None and rig.driven(SDIN) and rig.level(SDIN):
            rig.driven_high = rig.cycle


def run_fw(script, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), script.clk, max_words=512)
    rig.add(Monitor(rig))
    rig.add(script.model())
    rig.send(script.inbox)
    rig.run(cycles=script.t_end)
    return rig


# ------------------------------------------------------- the firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sgpio_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in FAULT_WORDS]
    assert not bad, report


FAULT_WORDS = ("LATE", "UNBOUNDED", "LIMIT")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("group", ["short", "long", "edges", "slow"])
def test_sgpio_decodes(group, clk_hz):
    s = plan(group, clk_hz)
    rig = run_fw(s)
    check_lines(s, rig)
    check_report(s, rig)


@pytest.mark.parametrize("group", ["short", "edges"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sgpio_timing(group, clk_hz):
    s = plan(group, clk_hz, seed=2)
    check(s, run_fw(s))


def sigrok_bits(rec, tmp_path, mosi, name):
    """The clocked layer read by sigrok's spi decoder (data valid at the
    falling edge: cpol 0, cpha 1), least significant bit first."""
    vcd = rec.vcd(tmp_path / name, {"clk": SCLK, "mosi": mosi, "miso": SDIN}, res_ns=10)
    anns = pj.decode(vcd, ["spi:clk=clk:mosi=mosi:miso=miso:cpol=0:cpha=1:bitorder=lsb-first"])
    out = []
    for row in ("MOSI data", "MISO data"):
        words = [int(t, 16) for t in pj.texts(anns, row)]
        out.append([(w >> i) & 1 for w in words for i in range(8)])
    return out


def sent_bits(script):
    """(SLoad, SDataOut, SDataIn) at each fall, from the script: the clocks
    outside the streams are taken from the lines it drives."""
    e = script.line_edges()
    falls = falls_of(e[SCLK])
    ids = [1] * len(falls)
    for s in script.streams:
        for k, b in zip(s.falls, s.ids):
            ids[k] = b
    return [level(e[SLOAD], f) for f in falls], [level(e[SDOUT], f) for f in falls], ids


def check_sigrok(script, rec, tmp_path):
    ld, od, ids = sent_bits(script)
    n = len(ld) // 8 * 8
    a, b = sigrok_bits(rec, tmp_path, SDOUT, "od.vcd")
    assert a == od[:n], "sigrok's spi decoder reads another SDataOut"
    assert b == ids[:n], "sigrok's spi decoder reads another SDataIn than the host gave"
    a, _ = sigrok_bits(rec, tmp_path, SLOAD, "ld.vcd")
    assert a == ld[:n], "sigrok's spi decoder reads another SLoad"


@pj.need_sigrok()
def test_sgpio_sigrok(tmp_path):
    s = plan("short", pj.CLOCKS[0], seed=3)
    check_sigrok(s, run_fw(s), tmp_path)


@pytest.mark.parametrize("group,clk_hz,seed", [
    ("restart", 60_000_000, 1), ("restart", 50_000_000, 2),
    ("reset", 60_000_000, 1), ("reset", LONG_CLK, 2), ("reset_long", LONG_CLK, 4),
    ("busy", LONG_CLK, 1), ("hz32", LONG_CLK, 1)])
def test_sgpio_errors(group, clk_hz, seed):
    s = plan(group, clk_hz, seed)
    check(s, run_fw(s))


class Edited:
    """A recording with some pins' edges, or the outbox, replaced."""

    def __init__(self, rec, edges=None, out=None, out_at=None):
        self.rec, self.e = rec, edges or {}
        self.clk_hz, self.driven_high = rec.clk_hz, rec.driven_high
        self.out = rec.out if out is None else {0: out}
        self.out_at = rec.out_at if out_at is None else {0: out_at}

    def edges(self, pin):
        return self.e[pin] if pin in self.e else self.rec.edges(pin)


def force(edges, c0, c1, v):
    """A copy of an edge list with the level v for cycles [c0, c1)."""
    c0, c1 = int(c0), int(c1)
    out = [x for x in edges if x[0] < c0] + [(c0, v), (c1, level(edges, c1))] + [x for x in edges if x[0] > c1]
    return [x for k, x in enumerate(out) if k == 0 or out[k - 1][1] != x[1]]


def broken_copies(script, rec):
    """{name: recording}: each wrong for any target TASK.md allows. The places
    come from SClock's own edges and from the limits, never from where the
    target put an edge."""
    ns = rec.clk_hz / 1e9
    sclk = rec.edges(SCLK)
    falls, rises = falls_of(sclk), rises_of(sclk)
    whole = [s for s in script.streams if not s.cut and len(s.od) >= 12]
    st = whole[1]
    f = falls[st.falls[5]]
    r0, r1 = max(r for r in rises if r < f), min(r for r in rises if r > f)
    sdi, sdo = rec.edges(SDIN), rec.edges(SDOUT)
    out = {
        "SDataIn bit": Edited(rec, {SDIN: pj.invert(sdi, r0, r1)}),
        "SDataIn setup": Edited(rec, {SDIN: pj.invert(sdi, int(f - 400 * ns), int(f - 200 * ns))}),
        "SDataIn hold": Edited(rec, {SDIN: pj.invert(sdi, int(f + 2000 * ns), int(f + 4000 * ns))}),
        "SDataOut bit": Edited(rec, {SDOUT: pj.invert(sdo, r0, r1)}),
        "SDataIn before a stream": Edited(rec, {SDIN: force(sdi, 10 * ns, falls[0], 0)}),
    }
    # an indicator that takes its new level 2 us too late, and one that blinks
    old = None
    for a, b in zip(whole, whole[1:]):
        if b is not script.streams[script.streams.index(a) + 1]:
            continue
        diff = [p for p in range(12) if a.od[p] != b.od[p]]
        if diff:
            p, old, st2 = diff[-1], a.od[diff[-1]], b
            break
    assert old is not None, "no two streams that differ in an indicator"
    pin = LEDS[p]
    lim = falls[st2.falls[-1]] + T_LED * ns
    out["indicator late"] = Edited(rec, {pin: force(rec.edges(pin), falls[st2.falls[p]] - 1, lim + 2000 * ns, old)})
    out["indicator blinks"] = Edited(rec, {LEDS[11]: pj.invert(
        rec.edges(LEDS[11]), int(lim + 3000 * ns), int(lim + 6000 * ns))})
    # the report
    rep = script.report()
    data, at = list(rec.out[0]), list(rec.out_at[0])
    k = next(i for i, (b, _) in enumerate(rep) if b & END and b != RESET)
    out["report bit"] = Edited(rec, out=data[:k] + [data[k] ^ 1] + data[k + 1:]) if len(data) > k else rec
    out["report short"] = Edited(rec, out=data[:-1], out_at=at[:-1])
    if len(at) == len(rep):
        late = [int(falls[g] + (T_REPORT + 1000) * ns) if g is not None else a for (_, g), a in zip(rep, at)]
        out["report late"] = Edited(rec, out_at=late)
    # 64 ms
    if script.resets:
        rel = rec_release(rec, falls[script.resets[0][0] - 1])
        pin = LEDS[9]                           # lit: plan("reset")
        e = rec.edges(pin)
        out["off too soon"] = Edited(rec, {pin: force(e, rel + 63_900_000 * ns, rel + 69_000_000 * ns, 0)})
        out["off too late"] = Edited(rec, {pin: force(e, rel, rel + 68_100_000 * ns, 1)})
        out["never off"] = Edited(rec, {pin: force(e, rel, rel + 69_900_000 * ns, 1)})
        kr = next(i for i, (_, g) in enumerate(rep) if g is None)
        if len(at) == len(rep):
            for nm, d in (("0xC0 too soon", 63_900_000), ("0xC0 too late", 68_100_000)):
                out[nm] = Edited(rec, out_at=at[:kr] + [int(rel + d * ns)] + at[kr + 1:])
    return out


def assert_all_caught(script, rec):
    for name, copy in broken_copies(script, rec).items():
        try:
            check(script, copy)
        except AssertionError:
            continue
        raise RuntimeError("the broken copy '%s' passes" % name)


def test_sgpio_broken():
    s = plan("short", pj.CLOCKS[0])
    rig = run_fw(s)
    check(s, rig)
    assert_all_caught(s, rig)


# ------------------------------------------------- self-checks, no firmware

class Target:
    """A right target in Python. It sees only the lines' edges and the inbox
    bytes, and puts each of its own edges at a chosen place inside TASK.md's
    limits: x = 0 the earliest, 1 the latest. per_bit: an indicator follows
    its own bit, else all change after the stream's end."""

    driven_high = None

    def __init__(self, script, x, per_bit, bug=None):
        self.clk_hz = script.clk
        ns = self.clk_hz / 1e9
        self.lines = script.line_edges()
        up, down = (lambda c: int(math.ceil(c - 1e-6))), (lambda c: int(math.floor(c + 1e-6)))
        at = lambda a, b: min(max(up(a), up(a + x * (b - a))), down(b))     # noqa: E731
        t0 = at(1, T_INIT * ns)
        self.pins = {p: [(0, 1), (t0, 0)] if p < 8 else [(0, 0)] for p in LEDS}
        self.sdi = [(0, 1)]
        self.out, self.out_at = {0: []}, {0: []}
        box = list(script.inbox)
        sclk, sload, sdout = (self.lines[p] for p in (SCLK, SLOAD, SDOUT))
        falls = falls_of(sclk)
        gone = [a for a, b in all_high((sclk, sload, sdout), script.t_end) if b - a >= T_RESET * ns]
        zeros, synced, n, drv, cur, got = 0, False, 0, 0, None, []
        lit = [0] * 12

        def push(b, f):
            self.out[0].append(b)
            self.out_at[0].append(at(f, f + T_REPORT * ns))

        def led(p, v, c):
            if lit[p] != v:
                lit[p] = v
                self.pins[LEDS[p]].append((c, v))

        def take():
            b = box.pop(0)
            return None if b & 0x80 else b

        for k, f in enumerate(falls):
            nxt = falls[k + 1] if k + 1 < len(falls) else script.t_end
            while gone and gone[0] < f:             # a reset before this fall
                g = gone.pop(0)
                c = at(g + T_RESET * ns, g + T_RESET_MAX * ns)
                for p in range(12):
                    led(p, 0, c)
                self.out[0].append(RESET)
                self.out_at[0].append(c)
                while cur is not None:
                    cur = take()
                if self.sdi[-1][1] == 0:
                    self.sdi.append((c, 1))
                synced, zeros = False, 0
            ld, o = level(sload, f), level(sdout, f)
            if synced:
                drv |= o << (n % 3)
                if n < 4:
                    load = ld << n if n == 0 else load | ld << n
                if n < 12:
                    got.append(o)
                    if per_bit:
                        led(n, o, at(f + 1, f + 2000 * ns))
                n += 1
                last = ld and zeros >= 5 or (bug == "any SLoad" and ld and n > 4)
                if n % 3 == 0 or last:
                    push(drv, f)
                    drv = 0
                if last:
                    push(END | (n % 3) << 4 | load, f)
                    if not per_bit:
                        for p, v in enumerate(got):
                            led(p, v, at(f + 1, f + T_LED * ns))
            start = ld and (zeros >= 5 or bug == "any SLoad" and (not synced or n > 4))
            if start:
                while cur is not None and synced:
                    cur = take()                    # the rest of the old record
                synced, n, drv, got = True, 0, 0, []
                cur = take()
            elif synced and n % 3 == 0 and cur is not None:
                cur = take()
            zeros = 0 if ld else zeros + 1
            if synced:
                v = 1 if cur is None else (cur >> (n % 3)) & 1
                if v != self.sdi[-1][1]:
                    end = [g for g in gone if g < nxt]
                    if not end:
                        self.sdi.append((at(f + T_H * ns, nxt - T_SU_PIN * ns), v))
        self.t_end = script.t_end

    def edges(self, pin):
        return self.lines[pin] if pin in self.lines else self.sdi if pin == SDIN else self.pins[pin]

    def vcd(self, path, pins, res_ns=None):
        return pj.write_vcd(path, self.clk_hz, {n: self.edges(p) for n, p in pins.items()}, self.t_end, res_ns)


GROUPS = [("short", 60_000_000), ("long", 50_000_000), ("edges", 60_000_000), ("edges", 50_000_000),
          ("slow", 60_000_000), ("restart", 60_000_000), ("reset", 60_000_000), ("reset", LONG_CLK),
          ("reset_long", LONG_CLK), ("busy", LONG_CLK), ("hz32", LONG_CLK)]


@pytest.mark.parametrize("group,clk_hz", GROUPS)
def test_sgpio_selfcheck_model(group, clk_hz):
    for seed in (1, 2, 3, 4):
        s = plan(group, clk_hz, seed)
        for x in (0, 0.5, 1):
            for per_bit in (False, True):
                t = Target(s, x, per_bit)
                check(s, t)
                assert_all_caught(s, t)


def test_sgpio_selfcheck_initiator():
    """The judge's own lines keep table 5 in every run, and reach its limits."""
    seen = {"high": 1e12, "low": 1e12, "su": 1e12, "h": 1e12, "period": 1e12}
    for group, clk in GROUPS:
        for seed in (1, 2, 3, 4):
            s = plan(group, clk, seed)
            ns = clk / 1e9
            e = s.line_edges()
            falls, rises = falls_of(e[SCLK]), rises_of(e[SCLK])
            assert falls[0] >= 200_000 * ns
            for f, g in zip(falls, falls[1:]):
                r = next(c for c in rises if f < c < g)
                seen["low"], seen["high"] = min(seen["low"], (r - f) / ns), min(seen["high"], (g - r) / ns)
                seen["period"] = min(seen["period"], (g - f) / ns)
            for pin in (SLOAD, SDOUT):
                ch = [c for c, _ in e[pin][1:]]
                for c in ch:
                    before = [f for f in falls if f <= c]
                    after = [f for f in falls if f > c]
                    if before:
                        seen["h"] = min(seen["h"], (c - before[-1]) / ns)
                    if after:
                        seen["su"] = min(seen["su"], (after[0] - c) / ns)
    eps = 1e-6
    assert T_HIGH - eps <= seen["high"] < T_HIGH + 60 and T_LOW - eps <= seen["low"] < T_LOW + 60
    assert T_SU - eps <= seen["su"] < T_SU + 60 and T_H - eps <= seen["h"] < T_H + 60
    assert T_PERIOD - eps <= seen["period"] < T_PERIOD + 60


def test_sgpio_selfcheck_wrong_targets():
    """A target that takes any SLoad of 1 past L3 for a restart fails."""
    s = plan("restart", 60_000_000)
    check(s, Target(s, 0.5, True))
    with pytest.raises((AssertionError, IndexError)):
        check(s, Target(s, 0.5, True, bug="any SLoad"))


def test_sgpio_selfcheck_pause():
    """In "busy" and "hz32" no line pattern is a reset; indicators that go off
    64 ms after the first 1s of the pause, or after the last fall, fail."""
    s = plan("busy", LONG_CLK)
    t = Target(s, 0.5, True)
    check(s, t)
    falls = falls_of(t.edges(SCLK))
    gap = max(range(1, len(falls)), key=lambda k: falls[k] - falls[k - 1])
    off = falls[gap - 1] + 66 * LONG_CLK // 1000
    t.pins[LEDS[5]] = force(t.pins[LEDS[5]], off, falls[gap] + 1000, 0)
    with pytest.raises(AssertionError):
        check_leds(s, t)


def test_sgpio_selfcheck_vectors():
    """The source prints no data example. What it prints, reproduced: figure 7
    (two streams, the first of four drives, SLoad 1 at 3.2), figure 6's L0
    beside OD0.0, and the bit numbers of 8.4.5.3 and tables 36 and 43."""
    # 8.4.5.3: the 32nd bit is ID10.1, the 33rd ID10.2, the 64th ID21.0; table 36: bit 191 ends drive 63
    name = lambda i: (i // 3, i % 3)        # noqa: E731
    assert [name(i) for i in (0, 31, 32, 63, 11, 191)] == [(0, 0), (10, 1), (10, 2), (21, 0), (3, 2), (63, 2)]
    # figure 7, built by hand clock by clock: x, then 0.0 ... 3.2, then 0.0 ... 5.1
    loads = [0] * 5 + [1] + [1, 0, 1, 1] + [0] * 7 + [1] + [0, 1, 0, 0] + [0] * 13 + [1]
    outs = [0] * 6 + [1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 0] + [0, 1, 1] * 6
    ins = [1] * 6 + [0, 1, 1, 1, 0, 1, 1, 1, 0, 0, 0, 1] + [1, 0, 0] * 6
    e = [[(0, 1)], [(0, 1)], [(0, 1)], [(0, 1)]]

    def put(k, c, v):
        if e[k][-1][1] != v:
            e[k].append((c, v))
    for i, (a, b, c) in enumerate(zip(loads, outs, ins)):
        t = 1000 + 1000 * i                 # 100 MHz: 10 us a clock
        put(0, t, 1)
        put(1, t, a)
        put(2, t, b)
        put(3, t + 20, c)
        put(0, t + 500, 0)
    got, stray, resets = decode_wire(*e, 100_000_000, 40_000)
    assert stray == [1] * 6 and resets == 0
    assert got == [(0b1101, outs[6:18], ins[6:18], True), (0b0010, outs[18:], ins[18:], True)]
    # the same two streams through the composer give the report a host reads
    s = Script(60_000_000, 1)
    s.join()
    s.stream(12, load=0b1101, od=outs[6:18])
    s.stream(18, load=0b0010, od=outs[18:])
    s.finish()
    rep = bytes(b for b, _ in s.report())
    assert rep == bytes([0b001, 0b010, 0b100, 0b011, 0x8D] + [0b110] * 6 + [0x82])
    assert decode_report(rep) == [("stream", 0b1101, outs[6:18]), ("stream", 0b0010, outs[18:])]
    # TASK.md's example: 13 bits, L = 0100 (L2), OD bits 1 1 0  0 0 1  0 1 0  1 1 1  1
    s = Script(60_000_000, 1)
    s.join()
    s.stream(13, load=0b0100, od=[1, 1, 0, 0, 0, 1, 0, 1, 0, 1, 1, 1, 1])
    s.finish()
    assert bytes(b for b, _ in s.report()) == bytes([0x03, 0x04, 0x02, 0x07, 0x01, 0x94])


@pj.need_sigrok()
def test_sgpio_selfcheck_sigrok(tmp_path):
    s = plan("short", 60_000_000, 3)
    t = Target(s, 0.5, False)
    check_sigrok(s, t, tmp_path)
    f = falls_of(t.edges(SCLK))[s.streams[1].falls[5]]
    t.sdi = pj.invert(t.sdi, f - 100, f + 100)
    with pytest.raises(AssertionError):
        check_sigrok(s, t, tmp_path)


def test_sgpio_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    s = plan("short", pj.CLOCKS[0])
    rig = run_fw(s, str(null))
    for f in (check_lines, check_leds, check_report):
        with pytest.raises(AssertionError):
            f(s, rig)
    # the lines the initiator model puts on the pads are the ones the self-checks use
    assert {p: rig.edges(p) for p in (SCLK, SLOAD, SDOUT)} == s.line_edges()


def test_sgpio_selfcheck_rtl_case():
    """rtl_case()'s message through a right target, its checks and a wrong copy."""
    s = rtl_script(pj.CLOCKS[0])
    for x in (0, 0.5, 1):
        t = Target(s, x, False)
        check(s, t)
        t.out[0][3] ^= 4
        with pytest.raises(AssertionError):
            check_report(s, t)


# ------------------------------------------------------------- the RTL case

def rtl_script(clk_hz):
    """Three streams (12, 14 and 12 bits); 15 inbox bytes, 16 report bytes."""
    s = Script(clk_hz, 5)
    s.join((0, 0, 0, 1, 0, 0, 0, 0, 0, 1))
    s.stream(12, load=0x9, drives=4)
    s.stream(14, load=0x6, drives=4)
    s.stream(12, load=0x0, drives=3)
    s.finish()
    assert len(s.inbox) <= 16 and len(s.report()) <= 16
    return s


def rtl_case(clk_hz=pj.CLOCKS[0]):
    s = rtl_script(clk_hz)

    def verify(rig):
        for f in CHECKS:
            f(s, rig)

    pins = {"sclock": SCLK, "sload": SLOAD, "sdataout": SDOUT, "sdatain": SDIN}
    pins.update({"od%d_%d" % (p // 3, p % 3): q for p, q in enumerate(LEDS)})
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(s.inbox), models=[s.model()], drain=True,
                cycles=s.t_end + 10_000, pins=pins, max_words=rtl_words(clk_hz), check=verify)


def rtl_words(clk_hz):
    """256 (any tile) if the firmware as it stands fits, else 512 (tile 0)."""
    try:
        pj.assemble(pj.fw_path(FW), clk_hz)
    except ValueError:
        return 512
    return 256


def test_sgpio_rtl_case():
    case = rtl_case()
    assert case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
