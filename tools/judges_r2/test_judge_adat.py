"""Hidden judge of round 2 order 40, `adat` (ADAT optical): Keyer is the
receiver of an ADAT stream at 32 kHz (8.192 Mbit/s), and hands one channel
and the user bits of a run of consecutive frames to the host.

What is judged: the wire as recorded on the pads (ui3) is decoded here, from
the edges alone, by a decoder written from US 5,297,181 (facts.md KR40.*);
the bytes in the outbox must be the ones that decoder reads for the channels
the host asked for: every frame, in order, within the time limits of TASK.md.

- fits: 60 and 50 MHz, at most 512 words, --check-timing clean;
- decodes: random and extreme samples, every channel, both polarities;
- timing: the rate 100 ppm off either way, delivery in time, line not driven;
- errors: frames whose sync does not come 256 clocks after the last one are
  not delivered, and the receiver finds the stream again;
- broken: an edited copy of the recording does not agree with the bytes;
- self-checks: the source's numbers, the encoder and decoder tables of a
  second source, right receivers at both ends of every limit, wrong ones,
  and a firmware that only halts.
"""

import bisect
import collections
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/adat.s"
LINE = 11                  # ui3: the receiver's logic output
LINE2 = 4                  # uio4: the same signal
FS = 32_000                # sampling frequency, KR40.10
FRAME = 256                # channel bits a frame, KR40.2
BIT_HZ = FS * FRAME        # 8.192 MHz, KR40.11
PPM = 100                  # rate error the stream may have (TASK.md, a choice)
FIRST = 4                  # a request or a relock takes effect within this many good frames
LATE_FRAMES = 2            # a frame's bytes are out this many frame times after its end
MAX_WORDS = 512

Term = collections.namedtuple("Term", "cycle good cut user samples")


# ---------------------------------------------------------------- the wire, sent

def nibbles(v, n):
    return [(v >> (4 * i)) & 15 for i in reversed(range(n))]


def frame_bits(user, samples):
    """The 256 channel bits of a frame (KR40.2 to KR40.6): a 1, the user bits,
    48 times a 1 and four data bits, a 1, ten 0s. A 1 is a transition."""
    out = []
    for nib in [user] + [x for s in samples for x in nibbles(s, 6)]:
        out += [1] + [(nib >> b) & 1 for b in (3, 2, 1, 0)]
    out += [1] + [0] * 10
    assert len(out) == FRAME
    return out


def rand_frame(rng):
    return rng.randrange(16), [rng.getrandbits(24) for _ in range(8)]


EDGE_SAMPLES = (0x000000, 0xFFFFFF, 0x800000, 0x000001, 0x7FFFFF, 0xFFFFFE, 0xAAAAAA, 0x555555,
                0xF0F0F0, 0x0F0F0F, 0x888888, 0x111111)


def edge_frame(i, rng):
    """Extremes: whole frames of silence and of ones, single ones, steps. The
    user bits count the frames."""
    kind = i % 4
    if kind < 2:
        s = [0xFFFFFF if (i // 4 + kind) % 2 else 0] * 8
    elif kind == 2:
        s = [EDGE_SAMPLES[(i // 4 + c) % len(EDGE_SAMPLES)] for c in range(8)]
    else:
        s = [1 << rng.randrange(24) for _ in range(8)]
    return i % 16, s


def build(frames, rng, breaks=None):
    """The stream's channel bits: the tail of a frame, then `frames`.
    breaks {index: kind}: 'cut' and 'ins' drop or add groups of five after bit
    195, 'dead' stops the line there and resumes in the middle of a frame.
    Never before bit 195: the channels 0 to 5 of that frame are whole."""
    bits = [1] + frame_bits(*rand_frame(rng))[rng.randrange(30, 200):]
    for i, (u, s) in enumerate(frames):
        f = frame_bits(u, s)
        kind = (breaks or {}).get(i)
        if kind == "cut":
            f = f[:245 - 5 * rng.randrange(1, 11)] + f[245:]
        elif kind == "ins":
            extra = []
            for _ in range(rng.randrange(1, 20)):
                extra += [1] + [rng.randrange(2) for _ in range(4)]
            f = f[:245] + extra + f[245:]
        elif kind == "dead":
            f = f[:rng.randrange(195, 245)] + [1]
            f += [0] * rng.randrange(270, 10 * FRAME)
            f += [1] + frame_bits(*rand_frame(rng))[rng.randrange(20, 236):]
        bits += f
    return bits


def edge_cycles(bits, start, clk_hz, ppm=0.0):
    """Cycles at which the line changes: bit i begins i bit times after start."""
    t = clk_hz / (BIT_HZ * (1 + ppm * 1e-6))
    return [int(round(start + i * t)) for i, b in enumerate(bits) if b]


class Player:
    """The other side: drives the line on ui3 and uio4."""

    def __init__(self, cycles, level0):
        self.cycles, self.level, self.i = cycles, level0, 0
        self.fresh = True
        self.driven = []

    def __call__(self, rig):
        c = rig.cycle
        if self.fresh:
            self.put(rig)
            self.fresh = False
        if self.i < len(self.cycles) and self.cycles[self.i] <= c:
            self.i += 1
            self.level ^= 1
            self.put(rig)
        if rig.driven(LINE2) and not self.driven:
            self.driven.append(c)

    def put(self, rig):
        rig.set_ext(LINE, self.level)
        rig.set_ext(LINE2, self.level)


# ---------------------------------------------------------------- the wire, read

def bit_time(clk_hz):
    return clk_hz / BIT_HZ


def read_wire(edges, clk_hz):
    """[Term]: every sync terminator on a recording (the first transition
    after at least 8 bit times without one, KR40.14), whether it came 256 +- 1
    clocks after the one before (KR40.13), whether its own frame was cut
    short or drawn out, and the frame's user bits and samples (None where
    the clocking ones are not there). From the edges alone."""
    t = bit_time(clk_hz)
    cyc = [c for c, _ in edges[1:]]
    marks = [i for i in range(1, len(cyc)) if cyc[i] - cyc[i - 1] >= 8.5 * t]
    terms = []
    for n, i in enumerate(marks):
        e0 = cyc[i]
        end = marks[n + 1] if n + 1 < len(marks) else len(cyc)
        span = round((cyc[end] - e0) / t) if end < len(cyc) else None
        good = n > 0 and abs(round((e0 - cyc[marks[n - 1]]) / t) - FRAME) <= 1
        bits = {}
        for c in cyc[i:end]:
            k = round((c - e0) / t)
            bits[k] = bits.get(k, 0) ^ 1
        last = max((k for k, v in bits.items() if v), default=0)

        def groups(first, count):
            v = 0
            for g in range(first, first + count):
                if not bits.get(5 * g) or last < 5 * g + 5:
                    return None
                for b in range(1, 5):
                    v = v << 1 | bits.get(5 * g + b, 0)
            return v

        terms.append(Term(e0, good, span is None or abs(span - FRAME) > 1, groups(0, 1),
                          [groups(1 + 6 * c, 6) for c in range(8)]))
    return terms


def wire_faults(edges, clk_hz):
    """What is not a legal frame in the frames read as good and whole: used on
    the judge's own stream."""
    t = bit_time(clk_hz)
    cyc = [c for c, _ in edges[1:]]
    out = []
    for a in read_wire(edges, clk_hz):
        if not a.good or a.cut:
            continue
        ones = set()
        for c in cyc[bisect.bisect_left(cyc, a.cycle):]:
            if c > a.cycle + 255.5 * t:
                break
            k = round((c - a.cycle) / t)
            if abs(c - a.cycle - k * t) > 1 + k * t * 2 * PPM * 1e-6:
                out.append("edge at %d off its bit" % c)
            ones.add(k)
        if not set(range(0, 246, 5)) <= ones or max(ones) != 245:
            out.append("frame at %d: clocking ones or sync wrong" % a.cycle)
        if not 50 <= len(ones) <= 246:
            out.append("frame at %d: %d ones" % (a.cycle, len(ones)))
    return out


# ---------------------------------------------------------------- the check

Req = collections.namedtuple("Req", "at chan count")       # at: cycle both bytes are in the inbox


def next_choices(terms, i):
    """Which frame may follow delivered frame i of the same request."""
    j = i + 1
    if j < len(terms) and terms[j].good and not terms[j].cut:
        return [j]
    out = []
    if j < len(terms) and terms[j].good:
        out.append(j)                      # the frame the break falls in: given or left out
        j += 1
    while j < len(terms) and not terms[j].good:
        j += 1
    return out + good_from(terms, j)


def good_from(terms, j):
    return [k for k in range(j, len(terms)) if terms[k].good][:FIRST]


def first_choices(terms, prev, at):
    """Which frame may be a request's first: the one in progress when it
    came, or one of the next four good ones."""
    after = max(at, terms[prev].cycle if prev >= 0 else 0)
    j = bisect.bisect_right([x.cycle for x in terms], after)
    out = good_from(terms, max(j, prev + 1))
    if j - 1 > prev and terms[j - 1].good:
        out.insert(0, j - 1)
    return out


def judge_bytes(terms, reqs, out, clk_hz, out_at=None):
    """The delivered bytes against the frames on the wire. Returns the indices
    of the delivered frames, in order; raises AssertionError."""
    t = bit_time(clk_hz)
    want = 4 * sum(r.count for r in reqs)
    assert len(out) >= want, "%d bytes in the outbox, %d asked for (%s)" % (
        len(out), want, bytes(out[:16]).hex())
    assert len(out) == want, "%d bytes in the outbox, only %d asked for" % (len(out), want)
    paths = {-1: ()}                        # last delivered frame -> all delivered
    pos = 0
    for r in reqs:
        for n in range(r.count):
            got = list(out[pos:pos + 4])
            new, tried, late = {}, set(), None
            for i in paths:
                for k in (first_choices(terms, i, r.at) if n == 0 else next_choices(terms, i)):
                    x = terms[k]
                    if x.user is None or x.samples[r.chan] is None:
                        continue
                    s = x.samples[r.chan]
                    exp = [x.user, s >> 16, s >> 8 & 255, s & 255]
                    tried.add(bytes(exp).hex())
                    if exp != got:
                        continue
                    if out_at:
                        when = out_at[pos:pos + 4]
                        if when[-1] < x.cycle + (34 + 30 * r.chan) * t:
                            late = "before its last bit was on the line"
                            continue
                        if not x.cut and when[-1] > x.cycle + (1 + LATE_FRAMES) * FRAME * t:
                            late = "%.1f us after the frame's end, limit %.1f" % (
                                (when[-1] - x.cycle - FRAME * t) / clk_hz * 1e6, LATE_FRAMES * 1e6 / FS)
                            continue
                    new[k] = paths[i] + (k,)
            assert new, "request (channel %d, %d frames), frame %d: bytes %s; %s" % (
                r.chan, r.count, n, bytes(got).hex(),
                "delivered " + late if late else "the line had %s" % (sorted(tried) or "no such frame"))
            paths = new
            pos += 4
    return list(next(iter(paths.values())))


# ---------------------------------------------------------------- running

class Host:
    """Sends each request at its cycle and notes when it is whole in the inbox."""

    def __init__(self, plan):
        self.plan = list(plan)              # [(cycle, channel, count)]
        self.sent = 0
        self.reqs = []

    def __call__(self, rig):
        n = len(self.reqs)
        if self.sent < len(self.plan) and rig.cycle >= self.plan[self.sent][0]:
            rig.send(self.plan[self.sent][1:])
            self.sent += 1
        if n < self.sent and 2 * self.sent - rig.pending(0) >= 2 * (n + 1):
            _, c, k = self.plan[n]
            self.reqs.append(Req(rig.cycle, c, k))


class Case:
    """A stream and the requests of one run. gaps[i] frame times pass between
    the sending of request i and the one before; 0 queues them at once."""

    def __init__(self, clk_hz, seed, reqs, frames="random", level0=0, ppm=0.0, breaks=None,
                 gaps=None, lead=None):
        rng = random.Random(seed)
        self.clk_hz, self.ppm = clk_hz, ppm
        per = FRAME * bit_time(clk_hz)
        gaps = gaps or [0] * len(reqs)
        at, self.plan = 0.0, []
        for (c, k), g in zip(reqs, gaps):
            at += g * per
            self.plan.append((int(at), c, k))
        self.want = 4 * sum(k for _, k in reqs)
        n = sum(k for _, k in reqs) + int(sum(gaps)) + (FIRST + 3) * (len(reqs) + len(breaks or {})) + 6
        self.frames = [edge_frame(i, rng) if frames == "edge" else rand_frame(rng) for i in range(n)]
        self.bits = build(self.frames, rng, breaks)
        self.level0 = level0
        start = rng.uniform(5e-6, 20e-6) * clk_hz if lead is None else lead * clk_hz
        self.cycles = edge_cycles(self.bits, start, clk_hz, ppm)
        self.end = self.cycles[-1] + int(12 * bit_time(clk_hz))
        self.per = per

    def edges(self):
        """The recording of the line without a chip."""
        out, v = [(0, 0)], 0
        if self.level0:
            out.append((1, 1))
            v = 1
        for c in self.cycles:
            v ^= 1
            out.append((c + 1, v))
        return out

    def run(self, path=None, extra=None):
        path = path or pj.fw_path(FW)
        assert os.path.exists(path), "no firmware: %s" % path
        rig = pj.Rig(path, self.clk_hz, max_words=MAX_WORDS)
        host, line = rig.add(Host(self.plan)), rig.add(Player(self.cycles, self.level0))
        if extra:
            rig.add(extra(self, host))
        rig.run(until=lambda r: len(r.out[0]) >= self.want, limit=self.end)
        rig.run(cycles=int(3 * self.per))
        rig.host, rig.line = host, line
        return rig

    def judge(self, rig):
        assert not rig.line.driven, "the chip drives uio4 at cycle %d" % rig.line.driven[0]
        assert not rig.out[1], "%d bytes in thread 1's outbox" % len(rig.out[1])
        e = rig.edges(LINE)
        terms = read_wire(e, self.clk_hz)
        return judge_bytes(terms, rig.host.reqs, rig.out[0], self.clk_hz, rig.out_at[0])


GROUPS = {
    # every channel, short runs, all queued before the stream starts
    "channels": dict(seed=1, reqs=[(c, 1 + (5 * c) % 4) for c in range(8)]),
    # the same the other way up, longer runs
    "inverted": dict(seed=2, reqs=[(7, 9), (0, 12), (4, 1), (4, 1), (1, 7)], level0=1),
    # silence, full scale, single ones, steps
    "extremes": dict(seed=3, reqs=[(0, 17), (7, 17), (3, 17), (5, 17)], frames="edge"),
    "extremes_inverted": dict(seed=4, reqs=[(1, 17), (6, 17), (2, 17), (4, 17)], frames="edge", level0=1),
    # requests that come one by one while the stream runs
    "arrivals": dict(seed=5, reqs=[(2, 3), (6, 2), (0, 1), (7, 5), (3, 1), (0, 2), (7, 1)],
                     gaps=[2.3, 9.71, 8.13, 7.52, 12.94, 7.27, 9.06]),
    # the longest run
    "longest": dict(seed=6, reqs=[(7, 255)]),
    "longest_first": dict(seed=7, reqs=[(0, 255)], level0=1),
}


def group_case(name, clk_hz):
    return Case(clk_hz, **GROUPS[name])


BREAKS = {
    "cut": dict(seed=21, reqs=[(5, 40)], breaks={12: "cut", 24: "cut", 36: "cut"}),
    "drawn_out": dict(seed=22, reqs=[(0, 40)], breaks={12: "ins", 24: "ins", 36: "ins"}, level0=1),
    "dead": dict(seed=23, reqs=[(3, 40)], breaks={12: "dead", 24: "dead", 36: "dead"}),
    "mixed": dict(seed=24, reqs=[(1, 50)], breaks={11: "dead", 22: "cut", 33: "ins", 44: "dead"}, level0=1),
}


def timing_only(path, clk_hz=None):
    """keyerasm --check-timing without -D (its own CLK_HZ) or at a clock."""
    if clk_hz:
        return pj.check_timing(path, clk_hz)
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_adat_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s" % path
    _, syms, words = pj.assemble(path, clk_hz or pj.CLOCKS[0], max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = timing_only(path, clk_hz)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", sorted(GROUPS))
def test_adat_decodes(name, clk_hz):
    case = group_case(name, clk_hz)
    case.judge(case.run())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("ppm", (-PPM, PPM))
def test_adat_timing(ppm, clk_hz):
    """The stream at each end of its rate, long enough for its phase to pass
    through every offset to the chip's clock; delivery within two frame times
    is checked in every test."""
    case = Case(clk_hz, 31 + (ppm > 0), [(7, 60), (0, 60), (4, 30)], ppm=ppm, level0=int(ppm > 0))
    rig = case.run()
    assert not wire_faults(rig.edges(LINE), clk_hz)
    case.judge(rig)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", sorted(BREAKS))
def test_adat_errors(name, clk_hz):
    case = Case(clk_hz, **BREAKS[name])
    case.judge(case.run())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_waits(clk_hz):
    """A request long before the first edge: nothing is delivered from a
    line that stands still."""
    case = Case(clk_hz, 41, [(2, 3)], lead=300e-6)
    rig = case.run()
    first = next(c for c, _ in rig.edges(LINE)[1:])
    assert first >= 299e-6 * clk_hz
    assert rig.out[0], "nothing in the outbox"
    assert rig.out_at[0][0] > first, "a byte before the stream began"
    case.judge(rig)


def broken_copies(edges, terms, seq, chan, clk_hz):
    """Edited copies of a recording, each placed by the frames that were
    delivered from it: {name: edges}. The level is inverted for one bit
    cell, so two neighbouring channel bits flip."""
    t = bit_time(clk_hz)

    def cell(frame, k, n=1):
        c = terms[frame].cycle
        return pj.invert(edges, c + int(round(k * t)), c + int(round((k + n) * t)))

    mid, last = seq[len(seq) // 2], seq[-1]
    return {
        "sample": cell(mid, 5 + 30 * chan + 12),       # two data bits of the third group
        "sample_first": cell(seq[0], 5 + 30 * chan + 1),
        "sample_last": cell(last, 5 + 30 * chan + 28),
        "user": cell(mid, 2),
        "clocking": cell(mid, 5 + 30 * chan + 5),      # a clocking one and the bit after it
        "sync": cell(mid, 250),                        # the sync before the next frame is gone
        "late_sync": pj.invert(edges, terms[mid].cycle, terms[mid].cycle + int(round(8 * t))),
    }


def caught(edges, reqs, out, clk_hz, out_at):
    try:
        judge_bytes(read_wire(edges, clk_hz), reqs, out, clk_hz, out_at)
    except AssertionError:
        return True
    return False


BROKEN = dict(seed=51, reqs=[(4, 9)])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_broken(clk_hz):
    case = Case(clk_hz, **BROKEN)
    rig = case.run()
    seq = case.judge(rig)
    e = rig.edges(LINE)
    for name, b in broken_copies(e, read_wire(e, clk_hz), seq, 4, clk_hz).items():
        assert caught(b, rig.host.reqs, rig.out[0], clk_hz, rig.out_at[0]), name


# ---------------------------------------------------------------- self-checks

# lookup20 of XMOS lib_adat (KR40.18): a byte's ten line levels after a 0, two
# samples each, the first in bit 0: four data bits, a 1, four data bits, a 1.
LOOKUP20 = {0x00: 0x3FF00, 0x01: 0xCFF00, 0x02: 0xC3F00, 0x03: 0x33F00, 0x08: 0xC0300, 0x0F: 0x33300,
            0x10: 0xC00C0, 0x18: 0x3FCC0, 0x20: 0xC00F0, 0x30: 0x3FF30, 0x40: 0xC00FC, 0x4F: 0xCCCFC}
# lookupNRTZ of its receiver (KR40.17): five levels, the oldest in bit 0.
LOOKUP_NRTZ = [0, 8, 12, 4, 6, 14, 10, 2, 3, 11, 15, 7, 5, 13, 9, 1,
               1, 9, 13, 5, 7, 15, 11, 3, 2, 10, 14, 6, 4, 12, 8, 0]


def test_adat_selfcheck_vectors():
    # KR40.15: at most 246 and at least 50 ones a frame; KR40.12: 12.288 MHz at 48 kHz.
    ones, zeros = frame_bits(15, [0xFFFFFF] * 8), frame_bits(0, [0] * 8)
    assert (sum(ones), sum(zeros), len(ones), len(zeros)) == (246, 50, 256, 256)
    assert [i for i, b in enumerate(zeros) if b] == list(range(0, 246, 5))
    assert BIT_HZ == 8_192_000 and 48_000 * FRAME == 12_288_000 and 64_000 * FRAME == 16_384_000
    # KR40.12: all ones is a square wave at half the channel clock.
    c = edge_cycles(ones, 0, 60_000_000)
    assert abs((c[245] - c[0]) / 245 - 60e6 / BIT_HZ) < 0.01
    # The second source's tables, both ways.
    for byte, want in LOOKUP20.items():
        bits = frame_bits(0, [byte << 16] + [0] * 7)[6:16]
        level, got = 0, 0
        for i, b in enumerate(bits):
            level ^= b
            got |= (3 * level) << (2 * i)
        assert got == want, "%02x: %05x, the table has %05x" % (byte, got, want)
    for lv, want in enumerate(LOOKUP_NRTZ):
        l5 = [(lv >> i) & 1 for i in range(5)]
        user = sum((l5[i] ^ l5[i + 1]) << (3 - i) for i in range(4))
        assert user == want


def fake_receiver(case, terms, first, resume, give_cut, delay, seed=0):
    """A right receiver on the recording: which allowed frame it starts and
    resumes with (an index into the choices), whether it gives a frame that a
    break falls in, and how long after the frame's end (in frame times, None =
    at once after the last bit) its bytes come."""
    t = bit_time(case.clk_hz)
    rng = random.Random(seed)
    out, at, i = [], [], -1
    reqs = [Req(c + 2 * pj.HOST_GAP, ch, k) for c, ch, k in case.plan]

    def pick(choices, how):
        return choices[rng.randrange(len(choices)) if how is None else min(how, len(choices) - 1)]

    for r in reqs:
        for n in range(r.count):
            if n == 0:
                c = first_choices(terms, i, r.at)
                i = pick(c, first)
            else:
                c = next_choices(terms, i)
                if len(c) > 1:
                    if terms[c[0]].cut and give_cut:
                        c = c[:1]
                    elif terms[c[0]].cut:
                        c = c[1:]
                    i = pick(c, resume)
                else:
                    i = c[0]
            x = terms[i]
            s = x.samples[r.chan]
            out += [x.user, s >> 16, s >> 8 & 255, s & 255]
            if delay is None:
                w = x.cycle + (35 + 30 * r.chan) * t
            else:
                w = x.cycle + (1 + delay) * FRAME * t - 8
            at += [int(w) + d for d in range(4)]
    return reqs, out, at


ENDS = [dict(first=0, resume=0, give_cut=True, delay=None),
        dict(first=9, resume=9, give_cut=False, delay=LATE_FRAMES),
        dict(first=None, resume=None, give_cut=True, delay=0.7),
        dict(first=2, resume=1, give_cut=False, delay=0.05)]


def all_cases(clk_hz):
    for n in sorted(GROUPS):
        yield n, group_case(n, clk_hz)
    for n in sorted(BREAKS):
        yield n, Case(clk_hz, **BREAKS[n])
    for ppm in (-PPM, PPM):
        yield "ppm%d" % ppm, Case(clk_hz, 31 + (ppm > 0), [(7, 60), (0, 60), (4, 30)], ppm=ppm)
    yield "broken", Case(clk_hz, **BROKEN)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_selfcheck_model(clk_hz):
    for name, case in all_cases(clk_hz):
        e = case.edges()
        terms = read_wire(e, clk_hz)
        assert not wire_faults(e, clk_hz), name
        # the decoder reads what was encoded: every whole frame, in order
        sent = [(u, s) for u, s in case.frames]
        good = [x for x in terms if x.good]
        assert len(good) >= len(sent) - 2 * len(case.plan) - 8
        j = 0
        for x in good:
            while x.user != sent[j][0] or any(v is not None and v != w for v, w in zip(x.samples, sent[j][1])):
                j += 1
            j += 1
            assert x.cut or None not in x.samples, name
            assert None not in x.samples[:6], name
        # no false distance near the 256 clocks of a right one
        t = bit_time(clk_hz)
        for i, x in enumerate(terms):
            for y in terms[i + 1:i + 8]:
                d = (y.cycle - x.cycle) / t
                assert abs(d - FRAME) < 0.5 or abs(d - FRAME) >= 4.9, (name, d)
        for opt in ENDS:
            for seed in range(3):
                reqs, out, at = fake_receiver(case, terms, seed=seed, **opt)
                judge_bytes(terms, reqs, out, clk_hz, at)
                assert at[-1] <= case.end, "%s: the stream ends too early" % name


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_selfcheck_broken(clk_hz):
    """Edited recordings under right receivers at both ends of every limit,
    and wrong receivers on a right recording: each is caught."""
    for seed in range(51, 57):
        case = Case(clk_hz, seed, BROKEN["reqs"], level0=seed & 1)
        e = case.edges()
        terms = read_wire(e, clk_hz)
        for opt in ENDS:
            reqs, out, at = fake_receiver(case, terms, seed=seed, **opt)
            seq = judge_bytes(terms, reqs, out, clk_hz, at)
            for name, b in broken_copies(e, terms, seq, 4, clk_hz).items():
                assert caught(b, reqs, out, clk_hz, at), (name, opt)
    wrong = 0
    for name in ("channels", "extremes", "inverted"):
        case = group_case(name, clk_hz)
        e = case.edges()
        terms = read_wire(e, clk_hz)
        for opt in ENDS:
            reqs, out, at = fake_receiver(case, terms, seed=7, **opt)
            rev = [int("{:08b}".format(b)[::-1], 2) for b in out]
            bad = {
                "bit": out[:9] + [out[9] ^ 1] + out[10:],
                "user": out[:4] + [out[4] ^ 8] + out[5:],
                "high nibble": [out[0] | 0x10] + out[1:],
                "lsb first": rev,
                "missing frame": out[:4] + out[8:],
                "frame lost and one more": out[:4] + out[8:] + out[-4:],
                "extra byte": out + [0],
                "bytes swapped": [out[i + j] for i in range(0, len(out), 4) for j in (0, 3, 2, 1)],
                "nothing": [],
            }
            for what, o in bad.items():
                a = (at + [at[-1] + 1])[:len(o)]
                assert caught(e, reqs, o, clk_hz, a), (name, what, opt)
                wrong += 1
            t = bit_time(clk_hz)
            late = [int(c + (LATE_FRAMES + 1.1) * FRAME * t) for c in at]
            early = [int(c - (LATE_FRAMES + 1.1) * FRAME * t) for c in at]
            assert caught(e, reqs, out, clk_hz, late) and caught(e, reqs, out, clk_hz, early)
    assert wrong


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_selfcheck_breaks(clk_hz):
    """A receiver that takes every sync for good, whatever came before it, is
    caught in every error case; so is one that never comes back."""
    for name in sorted(BREAKS):
        case = Case(clk_hz, **BREAKS[name])
        e = case.edges()
        terms = read_wire(e, clk_hz)
        r = Req(128, *BREAKS[name]["reqs"][0])
        start = first_choices(terms, -1, r.at)[0]
        out = []
        for x in terms[start:start + r.count]:
            s = x.samples[r.chan] or 0
            out += [x.user or 0, s >> 16, s >> 8 & 255, s & 255]
        assert len(out) == 4 * r.count
        assert sum(not x.good for x in terms[start:start + r.count]) >= 3
        assert caught(e, [r], out, clk_hz, None), name
        assert caught(e, [r], out[:32], clk_hz, None), name


def test_adat_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    case = Case(pj.CLOCKS[0], **BROKEN)
    rig = case.run(str(null))
    with pytest.raises(AssertionError, match="0 bytes in the outbox"):
        case.judge(rig)


class SlotReceiver:
    """A receiver with a thread's sight of the line and no program: it looks
    only in every second cycle, at the level of two cycles before (isa.md
    1), counts its bits from the slot that shows a sync's end, without
    correcting on later edges, and samples in the slot nearest each bit's
    middle. It shows that the limits of TASK.md can be met at both clocks
    and runs the judge's own host, line and check. Put on a Rig whose
    program only halts; it writes the outbox itself."""

    def __init__(self, case, host):
        self.t = bit_time(case.clk_hz)
        self.at = [2 * round((-0.5 + (k + 0.5) * self.t) / 2) for k in range(246)]
        self.host, self.done = host, 0
        self.hist = [0, 0]
        self.level, self.changed, self.s0, self.good = 0, 0, None, False
        self.left, self.k, self.lv = 0, 0, []

    def __call__(self, rig):
        self.hist.append(rig.level(LINE))
        seen = self.hist.pop(0)
        s = rig.cycle
        if s % 2:
            return
        if seen != self.level:
            if s - self.changed > 8.5 * self.t:
                self.good = self.s0 is not None and abs(s - self.s0 - FRAME * self.t) < 2 * self.t
                self.s0, self.k, self.lv = s, 0, []
            self.level, self.changed = seen, s
        if self.s0 is None or self.k >= 246 or s != self.s0 + self.at[self.k]:
            return
        self.lv.append(seen)
        self.k += 1
        if self.left == 0 and self.k == 1 and self.done < len(self.host.reqs):
            _, self.chan, self.left = self.host.reqs[self.done]
            self.done += 1
        if self.left and self.good and self.k == 35 + 30 * self.chan:
            d = [a ^ b for a, b in zip(self.lv, self.lv[1:])]           # d[i] is channel bit i + 1
            v = [d[i] for g in [0] + list(range(1 + 6 * self.chan, 7 + 6 * self.chan))
                 for i in range(5 * g, 5 * g + 4)]
            w = int("".join(map(str, v)), 2)
            for b in (w >> 24, w >> 16 & 255, w >> 8 & 255, w & 255):
                rig.out[0].append(b)
                rig.out_at[0].append(s)
            self.left -= 1


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ("channels", "extremes_inverted", "arrivals", "dead", "mixed", "cut", "slow", "fast"))
def test_adat_selfcheck_slots(name, clk_hz, tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    if name in GROUPS:
        case = group_case(name, clk_hz)
    elif name in BREAKS:
        case = Case(clk_hz, **BREAKS[name])
    else:
        ppm = -PPM if name == "slow" else PPM
        case = Case(clk_hz, 31 + (ppm > 0), [(7, 60), (0, 60), (4, 30)], ppm=ppm, level0=int(ppm > 0))
    rig = case.run(str(null), extra=SlotReceiver)
    seq = case.judge(rig)
    assert len(seq) == case.want // 4


# ---------------------------------------------------------------- the RTL run

RTL_REQS = [(3, 2), (7, 2)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """Two requests, 16 bytes back: what the outbox holds, so the host's pace
    does not matter. The host empties the outbox during the run."""
    case = Case(clk_hz, 61, RTL_REQS)
    done = case.cycles[0] + int((2 * (FIRST + 2) + 4) * case.per)
    cycles = done + 16 * 2000 + 4000
    more = Case(clk_hz, 61, RTL_REQS, gaps=[0, cycles / case.per + 2])   # the stream runs to the end
    line = Player(more.cycles, 0)
    try:
        image = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)[0]
        words = max((i + 1 for i, w in enumerate(image) if w), default=0)
    except OSError:
        words = 0

    def check(rig):
        assert not line.driven, "the chip drives uio4 at cycle %d" % line.driven[0]
        assert not rig.out[1], "%d bytes in thread 1's outbox" % len(rig.out[1])
        judge_bytes(read_wire(rig.edges(LINE), rig.clk_hz), [Req(0, c, k) for c, k in RTL_REQS],
                    list(rig.out[0]), rig.clk_hz)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[b for r in RTL_REQS for b in r], models=[line],
                cycles=cycles, pins={"line": LINE}, drain=True, max_words=512 if words > 256 else 256,
                check=check)


def run_rtl_case(case, path, extra=None):
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    if extra:
        rig.add(extra)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    return rig


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adat_selfcheck_rtl_case(clk_hz, tmp_path):
    """The case's own check passes a right receiver and no other."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    host = Host([])
    host.reqs = [Req(0, c, k) for c, k in RTL_REQS]
    case = rtl_case(clk_hz)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000 and case["drain"]
    rig = run_rtl_case(case, str(null), SlotReceiver(Case(clk_hz, 61, RTL_REQS), host))
    assert max(rig.out_at[0]) + 16 * 2000 + 3000 < case["cycles"]
    assert rig.edges(LINE)[-1][0] > case["cycles"] - 100, "the stream ends before the run"
    rig.out[0][5] ^= 1
    with pytest.raises(AssertionError):
        case["check"](rig)
    with pytest.raises(AssertionError):
        run_rtl_case(rtl_case(clk_hz), str(null))


def test_adat_rtl_case():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s" % path
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    run_rtl_case(case, path)
