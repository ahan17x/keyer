"""Hidden judge for round 2, protocol R2-5, `irig_b`: IRIG-B time code, format
B004 (DC level shift pulse width code; BCD time of year, BCD year, control
functions, straight binary seconds), RCC 200-16. Facts: facts.md (KR5.<n>).

The firmware is a time code generator (TX, uo5) and, at the same time, a time
code reader (RX, ui3, records in an outbox, LOCK on uo6). sigrok has no IRIG
decoder, so this file holds its own, written from the source and working on
the recorded edges alone.

A frame lasts one second, so the frames are decoded at low clocks (60 and
50 MHz divided by 500) with the wire timing real; one whole frame is also run
at 10 MHz, and the edge timing is measured at 60 and 50 MHz on the first 12
pulses.
"""

import collections
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/irig_b.s"
TX, LOCK, RX = 21, 22, 11           # uo5, uo6, ui3
LOW_CLOCKS = (120_000, 100_000)     # 60 and 50 MHz / 500
MID_CLK = 10_000_000                # 8 ms is more than 65535 cycles here
RTL_CLK_HZ = 120_000

MS = 1_000_000                      # ns
INDEX = 10 * MS                     # KR5.2: index count interval
WIDTH = {"0": 2 * MS, "1": 5 * MS, "P": 8 * MS}       # KR5.4, KR5.5
WIDTH_TOL = MS // 10                # TASK.md: +-0.1 ms on TX
JITTER_NS = 200                     # KR5.12
JITTER_CYC = 4                      # TASK.md: or 4 cycles, whichever is larger
START_NS = 20 * MS                  # first TX edge after the 12th setting byte
REPORT_NS = 20 * MS                 # record and LOCK after the deciding pulse
RX_FIRST_NS = 10 * MS               # earliest RX edge
RX_WIDTH_DEV = 3 * MS // 10         # widths on RX: +-0.3 ms
RX_RATE_DEV = 0.001                 # rate on RX: +-0.1 %

# ------------------------------------------------------------ the time code

T = collections.namedtuple("T", "sec min hour day year cf sbs")


def t_of(year, day, hour, minute, sec, cf=0):
    return T(sec, minute, hour, day, year, cf, hour * 3600 + minute * 60 + sec)


def days_in(year):
    """Years 00 to 99 are 2000 to 2099 (KR5.10): every fourth is a leap year."""
    return 366 if year % 4 == 0 else 365


def tick(t):
    """One second later (KR5.9)."""
    sec, minute, hour, day, year = t.sec + 1, t.min, t.hour, t.day, t.year
    if sec == 60:
        sec, minute = 0, minute + 1
    if minute == 60:
        minute, hour = 0, hour + 1
    if hour == 24:
        hour, day = 0, day + 1
    if day > days_in(year):
        day, year = 1, year + 1
    return t_of(year, day, hour, minute, sec, t.cf)


def bcd(n):
    return n // 10 << 4 | n % 10


def record(t):
    """The 12 bytes of TASK.md, for the setting and for a reader's record."""
    return bytes([bcd(t.sec), bcd(t.min), bcd(t.hour), bcd(t.day % 100), t.day // 100, bcd(t.year),
                  t.cf & 255, t.cf >> 8 & 255, t.cf >> 16, t.sbs & 255, t.sbs >> 8 & 255, t.sbs >> 16])


# Table 5-4 and figure 5-2 (KR5.6 to KR5.8): first index count, number of bits
# (least significant first), field.
LAYOUT = [(1, 4, "sec", 1), (6, 3, "sec", 10), (10, 4, "min", 1), (15, 3, "min", 10),
          (20, 4, "hour", 1), (25, 2, "hour", 10), (30, 4, "day", 1), (35, 4, "day", 10),
          (40, 2, "day", 100), (50, 4, "year", 1), (55, 4, "year", 10)]
CF_AT = list(range(60, 69)) + list(range(70, 79))
SBS_AT = list(range(80, 89)) + list(range(90, 98))
MARKERS = [0] + list(range(9, 100, 10))
DATA_AT = sorted([k + i for k, n, _, _ in LAYOUT for i in range(n)] + CF_AT + SBS_AT)
INDEX_AT = sorted(set(range(100)) - set(DATA_AT) - set(MARKERS))
assert INDEX_AT == [5, 14, 18, 24, 27, 28, 34, 42, 43, 44, 45, 46, 47, 48, 54, 98]


def encode(t):
    """The 100 pulses of one frame, index count 0 (Pr) to 99 (P0)."""
    f = ["0"] * 100
    for k in MARKERS:
        f[k] = "P"
    for k, n, name, weight in LAYOUT:
        digit = getattr(t, name) // weight % 10
        for i in range(n):
            f[k + i] = "01"[digit >> i & 1]
    for at, v in ((CF_AT, t.cf), (SBS_AT, t.sbs)):
        for i, k in enumerate(at):
            f[k] = "01"[v >> i & 1]
    return "".join(f)


class Bad(AssertionError):
    pass


def decode_frame(f):
    """The time of 100 pulse classes; Bad when a pulse is not what its index
    count allows, or a digit is not a decimal digit."""
    for k, c in enumerate(f):
        if (c == "P") != (k in MARKERS):
            raise Bad("index count %d holds %r" % (k, c))
        if k in INDEX_AT and c != "0":
            raise Bad("index marker at count %d is %r" % (k, c))
    v = dict(sec=0, min=0, hour=0, day=0, year=0)
    for k, n, name, weight in LAYOUT:
        digit = sum((f[k + i] == "1") << i for i in range(n))
        if digit > 9:
            raise Bad("%s digit at count %d is %d" % (name, k, digit))
        v[name] += digit * weight
    cf = sum((f[k] == "1") << i for i, k in enumerate(CF_AT))
    sbs = sum((f[k] == "1") << i for i, k in enumerate(SBS_AT))
    return T(cf=cf, sbs=sbs, **v)


# ------------------------------------------------------------ TX: decoder, checks

Pulse = collections.namedtuple("Pulse", "rise fall cls")     # cycles; class 0, 1, P


def pulses_of(edges, clk, tol_ns=WIDTH_TOL):
    """The high pulses of a line, classed by width; a pulse still high at the
    end of the recording is left out."""
    out = []
    for c, n, v in pj.pulses(edges):
        if not v:
            continue
        ns = n * 1e9 / clk
        cls = [k for k, w in WIDTH.items() if abs(ns - w) <= tol_ns + 1]
        if not cls:
            raise Bad("pulse at %.3f ms is %.4f ms wide" % (c * 1e3 / clk, ns / MS))
        out.append(Pulse(c, c + n, cls[0]))
    return out


def decode_line(edges, clk):
    """(times, tail): every complete frame, found by its P0 and Pr pair, and
    the pulses after the last one. The line's first two pulses must be the
    first pair."""
    p = pulses_of(edges, clk)
    cls = "".join(x.cls for x in p)
    if not cls.startswith("PP"):
        raise Bad("the line starts with pulses %r, not with P0 and Pr" % cls[:4])
    times, i = [], 1
    while i + 100 <= len(cls):
        times.append(decode_frame(cls[i:i + 100]))
        i += 100
    return times, cls[i:]


def jitter_cycles(clk):
    return max(JITTER_NS * clk / 1e9, JITTER_CYC) + 1e-6


def check_grid(edges, clk):
    """Leading edges: on the 10 ms grid that starts at the first one, and
    10 ms apart (KR5.2, KR5.12). Returns the number of edges."""
    r = [c for c, v in edges if v and c > 0]
    tol, d = jitter_cycles(clk), INDEX * clk / 1e9
    for k, c in enumerate(r):
        off = c - r[0] - k * d
        if abs(off) > tol:
            raise Bad("leading edge %d is %.1f cycles off the 10 ms grid (limit %.1f)" % (k, off, tol))
        if k and abs(c - r[k - 1] - d) > tol:
            raise Bad("leading edges %d and %d are %d cycles apart, not %d" % (k - 1, k, c - r[k - 1], d))
    return len(r)


class Obs:
    """What a run left behind: the recordings, and the outbox bytes with
    their cycles."""

    def __init__(self, clk, tx, lock, out, set_at, t_end):
        self.clk, self.tx, self.lock, self.out = clk, tx, lock, out
        self.set_at, self.t_end = set_at, t_end         # set_at: cycle of the 12th setting byte


def expected_times(start, updates, n):
    """The generator's frames: `updates` is {frame number: CF value sent
    during it}, used from the next frame on."""
    out, t = [], start
    for k in range(n):
        out.append(t)
        t = tick(t)
        if k in updates:
            t = t._replace(cf=updates[k])
    return out


def check_tx(obs, start, updates=None, frames=1):
    if start is None:
        if obs.tx != [(0, 0)]:
            raise Bad("TX moved at %s with no setting sent" % obs.tx[:3])
        return
    if obs.tx[0] != (0, 0) or len(obs.tx) < 2:
        raise Bad("TX never sent a pulse" if len(obs.tx) < 2 else "TX is high at reset")
    first = obs.tx[1][0]
    if not obs.set_at < first <= obs.set_at + START_NS * obs.clk / 1e9:
        raise Bad("first TX edge %.3f ms after the 12th setting byte" % ((first - obs.set_at) * 1e3 / obs.clk))
    check_grid(obs.tx, obs.clk)
    got, tail = decode_line(obs.tx, obs.clk)
    if len(got) < frames:
        raise Bad("%d whole frames on TX, expected %d" % (len(got), frames))
    want = expected_times(start, updates or {}, len(got) + 1)
    for k, (g, w) in enumerate(zip(got, want)):
        if g != w:
            raise Bad("TX frame %d: %s, expected %s" % (k, g, w))
    if not encode(want[-1]).startswith(tail):
        raise Bad("the frame under way at the end, %r, is not the start of %s" % (tail, want[-1]))


# ------------------------------------------------------------ RX: sender, checks

Event = collections.namedtuple("Event", "kind first last data")
# kind "good" or "wrong"; [first, last]: the cycles in which it must show


def words_of(t, code):
    """The coded expressions 0 to 7 (KR5.3): what a sender of B00<code>
    leaves out reads as 2 ms pulses (KR5.8), so as zeros."""
    year, cf, sbs = code >= 4, code in (0, 1, 4, 5), code in (0, 3, 4, 7)
    return t._replace(year=t.year if year else 0, cf=t.cf if cf else 0, sbs=t.sbs if sbs else 0)


class Sender:
    """The other side: a pulse list in ns with its own rate and widths."""

    def __init__(self, seed, at_ms=12.0, rate=0.0, dev=RX_WIDTH_DEV):
        self.rng = random.Random(seed)
        self.t = at_ms * MS
        self.rate, self.dev = rate, dev
        self.p = []                 # (rise ns, fall ns, class)
        self.disturbed = []         # ns: when the line first differs from a good one

    def pulse(self, cls, lost=False):
        dev = self.rng.choice((-self.dev, self.dev, 0, self.rng.uniform(-self.dev, self.dev)))
        if lost:
            self.disturbed.append(self.t)
        else:
            self.p.append((self.t, self.t + WIDTH[cls] + dev, cls))
        self.t += INDEX * (1 + self.rate)

    def frame(self, classes, wrong=None, lost=None, stop=None):
        """Index counts 0 to 99; `wrong` = (count, class) replaces a pulse,
        `lost` drops one, `stop` ends the line after that count."""
        for k, c in enumerate(classes):
            if wrong and wrong[0] == k:
                assert c != wrong[1]
                self.disturbed.append(self.t)
                c = wrong[1]
            self.pulse(c, lost == k)
            if stop == k:
                self.disturbed.append(self.t)
                return

    def edges(self, clk):
        out = [(0, 0)]
        for a, b, _ in self.p:
            out += [(round(a * clk / 1e9), 1), (round(b * clk / 1e9), 0)]
        assert self.p[0][0] >= RX_FIRST_NS
        assert all(x[0] < y[0] for x, y in zip(out, out[1:]))
        return out


def read_events(sender, clk):
    """TASK.md's reader rules applied to the sender's pulses: what a correct
    reader reports, and when. Two 8 ms pulses in a row start a frame, the
    second at index count 0 (KR5.1); any pulse that its count does not allow
    ends it."""
    def cyc(ns):
        return ns * clk / 1e9
    ev, count, bits, prev = [], None, "", ""
    for a, b, c in sender.p:
        window = [cyc(a), cyc(b + REPORT_NS)]
        if count is not None:
            count = (count + 1) % 100
            if (c == "P") == (count in MARKERS):
                bits = c if count == 0 else bits + c
                if count == 99:
                    ev.append(Event("good", window[0], window[1], record(decode_frame(bits))))
            else:
                since = [d for d in sender.disturbed if d <= b]
                ev.append(Event("wrong", cyc(max(since)) if since else window[0], window[1], None))
                count = None
        if count is None and c == "P" and prev == "P":
            count, bits = 0, "P"
        prev = c
    return ev


def check_rx(obs, events):
    good = [e for e in events if e.kind == "good"]
    got = bytes(b for _, b in obs.out)
    want = b"".join(e.data for e in good)
    if got != want:
        raise Bad("records read %s, expected %s" % (
            [got[i:i + 12].hex() for i in range(0, len(got), 12)], [e.data.hex() for e in good]))
    for i, (c, _) in enumerate(obs.out):
        e = good[i // 12]
        if not e.first - 1 <= c <= e.last + 1:
            raise Bad("byte %d of record %d came %.3f ms after its P0 began" % (
                i % 12, i // 12, (c - e.first) * 1e3 / obs.clk))
    # LOCK: one change per change of state, each inside its window
    changes, state = [], 0
    for e in events:
        if (e.kind == "good") != state:
            state ^= 1
            changes.append((state, e))
    if obs.lock[0] != (0, 0):
        raise Bad("LOCK is high at reset")
    seen = obs.lock[1:]
    if [v for _, v in seen] != [v for v, _ in changes]:
        raise Bad("LOCK changed at %s ms, expected changes in %s ms" % (
            [(round(c * 1e3 / obs.clk, 2), v) for c, v in seen],
            [(round(e.first * 1e3 / obs.clk, 2), round(e.last * 1e3 / obs.clk, 2), v) for v, e in changes]))
    for (c, v), (_, e) in zip(seen, changes):
        if not e.first - 1 <= c <= e.last + 1:
            raise Bad("LOCK went to %d at %.3f ms, outside %.3f to %.3f ms" % (
                v, c * 1e3 / obs.clk, e.first * 1e3 / obs.clk, e.last * 1e3 / obs.clk))


# ------------------------------------------------------------ running the firmware

class Line:
    """Plays an edge list on the RX pin (a Rig model)."""

    def __init__(self, edges):
        self.e = collections.deque(edges)

    def __call__(self, rig):
        e = self.e
        if e and rig.cycle >= e[0][0]:
            rig.set_ext(RX, e.popleft()[1])


class Host:
    """Sends the setting at its time (in parts, with a pause between them),
    then each control function update during its frame (a Rig model)."""

    def __init__(self, clk, start, updates, at_ms, split, pause_ms):
        self.clk, self.start = clk, start
        self.updates = sorted((updates or {}).items())
        rng = random.Random(99)
        self.offset = {k: rng.uniform(100, 595) for k, _ in self.updates}
        data = record(start) if start else b""
        self.parts = collections.deque([(at_ms, data[:split]), (at_ms + pause_ms, data[split:])]) if start else ()
        self.set_at = self.first = None

    def cyc(self, ms):
        return ms * self.clk / 1e3

    def __call__(self, rig):
        if self.parts:
            if rig.cycle >= self.cyc(self.parts[0][0]):
                rig.send(self.parts.popleft()[1])
        elif self.start and self.set_at is None:
            if not rig.pending(0):
                self.set_at = rig.cycle
        elif self.updates:
            if self.first is None:
                if rig.trace[-1][1] >> TX & 1:
                    self.first = rig.cycle
            else:
                k, cf = self.updates[0]
                if rig.cycle >= self.first + self.cyc(10 + 1000 * k + self.offset[k]):
                    rig.send([cf & 255, cf >> 8 & 255, cf >> 16])
                    self.updates.pop(0)


def fw_file(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s does not exist" % path, pytrace=False)
    return path


def run(clk, start=None, frames=0, sender=None, updates=None, at_ms=0, split=12, pause_ms=0, path=None,
        cycles=None):
    rig = pj.Rig(fw_file(path), clk, max_words=512)
    host = rig.add(Host(clk, start, updates, at_ms, split, pause_ms))
    end = 30.0
    if start:
        end = at_ms + pause_ms + 20 + 10 + 1000 * frames + 20 + 12 * pj.HOST_GAP * 1e3 / clk
    if sender:
        rig.add(Line(sender.edges(clk)))
        end = max(end, sender.p[-1][1] / MS + 30)
    rig.run(cycles=cycles or int(end * clk / 1e3) + 2)
    used = [t for t in (0, 1) if rig.out[t]]
    if len(used) > 1:
        raise Bad("both outboxes hold bytes: %s" % rig.out)
    out = list(zip(rig.out_at[used[0]], rig.out[used[0]])) if used else []
    return Obs(clk, rig.edges(TX), rig.edges(LOCK), out, host.set_at, rig.cycle)


def judge(clk, start, frames, sender, updates=None, path=None, **kw):
    obs = run(clk, start, frames, sender, updates, path=path, **kw)
    check_tx(obs, start, updates, frames)
    check_rx(obs, read_events(sender, clk) if sender else [])
    return obs


def random_time(rng):
    y = rng.randrange(100)
    return t_of(y, rng.randrange(1, days_in(y) + 1), rng.randrange(24), rng.randrange(60), rng.randrange(60),
                rng.randrange(1 << 18))


def good_stream(seed, frames, code=4, first=None, **kw):
    """P0, then whole frames of consecutive seconds with random CF bits."""
    s = Sender(seed, **kw)
    t = first or random_time(s.rng)
    s.pulse("P")
    for _ in range(frames):
        s.frame(encode(words_of(t, code)))
        t = tick(t)._replace(cf=s.rng.randrange(1 << 18))
    return s


# ------------------------------------------------------------ tests: firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_irig_b_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    for line in report.splitlines():
        assert line.split()[:1] not in (["LATE"], ["UNBOUNDED"], ["LIMIT"]), line      # waived or not
    for clk in LOW_CLOCKS + (MID_CLK,):
        pj.assemble(path, clk, max_words=512)


@pytest.mark.parametrize("clk_hz", LOW_CLOCKS)
@pytest.mark.parametrize("seed", (1, 2, 3))
def test_irig_b_decodes(clk_hz, seed):
    """Both directions at once: random times and control bits, control bits
    changed on the way, the two lines at unrelated phases and rates."""
    rng = random.Random(1000 + seed)
    start = random_time(rng)
    updates = {k: rng.randrange(1 << 18) for k in (0, 2, 3)}
    if seed == 2:
        updates[3] = 0x3FFFF
    s = good_stream(seed, 5, at_ms=rng.uniform(10, 1000), rate=(RX_RATE_DEV, -RX_RATE_DEV, 0.0)[seed - 1])
    judge(clk_hz, start, 6, s, updates, at_ms=(0, 37, 0)[seed - 1])


EDGES_OF_TIME = [
    t_of(26, 5, 0, 0, 58), t_of(26, 7, 3, 9, 59), t_of(26, 8, 9, 59, 59), t_of(26, 28, 19, 59, 59),
    t_of(26, 9, 23, 59, 59), t_of(26, 99, 23, 59, 59), t_of(26, 199, 23, 59, 59), t_of(27, 299, 23, 59, 59),
    t_of(24, 365, 23, 59, 58), t_of(24, 366, 23, 59, 59), t_of(23, 365, 23, 59, 59), t_of(0, 365, 23, 59, 59),
    t_of(9, 365, 23, 59, 59), t_of(10, 365, 23, 59, 59), t_of(12, 365, 23, 59, 59), t_of(18, 365, 23, 59, 59),
    t_of(19, 365, 23, 59, 59), t_of(32, 365, 23, 59, 59), t_of(96, 366, 23, 59, 59), t_of(98, 365, 23, 59, 59),
    t_of(99, 365, 9, 6, 7), t_of(50, 111, 18, 12, 15), t_of(1, 255, 4, 33, 3),     # SBS 65535, 16383: carries
]


@pytest.mark.parametrize("group", range(4))
def test_irig_b_decodes_carries(group):
    """The generator across every carry: minute, hour, day, year, leap years,
    and the carries of the binary seconds."""
    clk_hz = LOW_CLOCKS[group % 2]
    for i, t in enumerate(EDGES_OF_TIME[group::4]):
        t = t._replace(cf=random.Random(i).randrange(1 << 18))
        judge(clk_hz, t, 2, None)


@pytest.mark.parametrize("code", range(8))
def test_irig_b_decodes_reader(code):
    """The reader alone, on each of the formats B000 to B007, most from a
    start in the middle of a frame; the generator, never set, stays quiet."""
    clk_hz = LOW_CLOCKS[code % 2]
    rate = random.Random(code).choice((RX_RATE_DEV, -RX_RATE_DEV))
    firsts = [None, t_of(24, 366, 23, 59, 59, 0x3FFFF), None, t_of(99, 199, 19, 59, 59), None,
              t_of(0, 1, 0, 0, 0), t_of(88, 88, 8, 8, 8, 0x15555), None]
    s = good_stream(40 + code, 3, code, firsts[code], rate=rate)
    cut = (0, 58, 1, 100, 39, 77, 0, 9)[code]       # pulses missing at the start
    s.p = s.p[cut:]
    shift = s.p[0][0] - 12 * MS
    s.p = [(a - shift, b - shift, c) for a, b, c in s.p]
    ev = read_events(s, clk_hz)
    assert len(ev) == (3 if cut == 0 else 2) and all(e.kind == "good" for e in ev)
    judge(clk_hz, None, 0, s)


def test_irig_b_decodes_slow_host():
    """A setting that comes in two parts, 150 ms apart: nothing may be sent
    before its last byte."""
    judge(LOW_CLOCKS[0], t_of(31, 60, 7, 8, 9, 0x2AAAA), 1, None, at_ms=60, split=5, pause_ms=150)


def test_irig_b_decodes_10mhz():
    """One whole frame each way at a clock where 8 ms is more than 16 bits
    of cycles."""
    s = good_stream(77, 1, at_ms=10.5)
    judge(MID_CLK, t_of(47, 246, 13, 57, 39, 0x2C3A5), 1, s)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_irig_b_timing(clk_hz):
    """The first 12 pulses at the full clock: start, widths, the 200 ns
    limit, and what they say; the reader's line is busy meanwhile."""
    start = t_of(26, 173, 21, 18, 57, 0x12345)
    s = good_stream(5, 1, at_ms=15.3)
    obs = run(clk_hz, start, 0, s, cycles=int(0.135 * clk_hz) + 1000)
    assert obs.tx[0] == (0, 0) and len(obs.tx) > 1, "no pulse on TX"
    delay = obs.tx[1][0] - obs.set_at
    assert 0 < delay <= START_NS * clk_hz / 1e9, "first TX edge %.3f ms after the setting" % (delay * 1e3 / clk_hz)
    assert check_grid(obs.tx, clk_hz) >= 12
    got = "".join(p.cls for p in pulses_of(obs.tx, clk_hz))
    assert len(got) >= 11 and ("P" + encode(start)).startswith(got), got
    check_rx(obs, [])


FAULTS = {
    "marker_as_0": dict(wrong=(49, "0")), "marker_as_1": dict(wrong=(19, "1")),
    "p9_as_1": dict(wrong=(89, "1")), "p0_as_1": dict(wrong=(99, "1")), "pr_as_0": dict(wrong=(0, "0")),
    "bit_as_marker": dict(wrong=(63, "P")), "bit_after_marker": dict(wrong=(10, "P")),
    "bit_before_marker": dict(wrong=(78, "P")), "index_as_marker": dict(wrong=(98, "P")),
    "lost_bit": dict(lost=33), "lost_marker": dict(lost=69), "lost_pr": dict(lost=0), "lost_98": dict(lost=98),
    "stop_57": dict(stop=57), "stop_38": dict(stop=38), "stop_99": dict(stop=99),
}


def faulty_stream(name, seed=3):
    """Two good frames, one with the fault, two good ones."""
    fault = FAULTS[name]
    s = good_stream(seed, 2, rate=-RX_RATE_DEV / 2)
    t = random_time(s.rng)
    s.frame(encode(t), **fault)
    if "stop" in fault:
        s.t += 250 * MS
        s.pulse("P")
    for _ in range(2):
        t = tick(t)
        s.frame(encode(t))
    return s


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_irig_b_errors(fault):
    """A frame with a wrong, lost or cut-off pulse gives no record and takes
    LOCK low; the reader finds the next P0 and Pr. The generator goes on."""
    clk = LOW_CLOCKS[sorted(FAULTS).index(fault) % 2]
    judge(clk, random_time(random.Random(fault)), 3, faulty_stream(fault))


def test_irig_b_broken():
    clk = LOW_CLOCKS[0]
    start = t_of(3, 173, 21, 18, 42)
    obs = judge(clk, start, 1, None)
    good, _ = decode_line(obs.tx, clk)
    broken_copies(obs.tx, clk, good)


def broken_copies(edges, clk, good):
    """Edited copies of a recording whose first frame is figure 5-2's."""
    p, ms = pulses_of(edges, clk), clk // 1000
    three, p5, bit = p[1 + 3], p[1 + 49], p[8]
    # index count 3 (seconds, weight 4) from 2 to 5 ms: 46 seconds
    got, _ = decode_line(pj.invert(edges, three.fall, three.fall + 3 * ms), clk)
    assert got[0] == good[0]._replace(sec=46) and got != good
    with pytest.raises(Bad):                            # P5 cut to 5 ms
        decode_line(pj.invert(edges, p5.fall - 3 * ms, p5.fall), clk)
    with pytest.raises(Bad):                            # a pulse removed
        decode_line(pj.invert(edges, bit.rise, bit.fall), clk)


# ------------------------------------------------------------ the judge's own checks

# Figure 5-2 as drawn (KR5.13): the pulse widths of its two rows, measured on
# the page's image, index counts 0 to 99 (the P0 and P5 drawn first are left out).
FIGURE_5_2 = ("P01000001P" "000101000P" "100000100P" "110001110P" "100000000P"
              "110000000P" "000000000P" "000000000P" "010011011P" "101010010P")


def test_irig_b_selfcheck_vectors():
    """The source's one worked frame: 173 days, 21 h 18 min 42 s, year 03."""
    assert len(FIGURE_5_2) == 100
    want = t_of(3, 173, 21, 18, 42)
    assert want.sbs == 76722
    assert encode(want) == FIGURE_5_2
    assert decode_frame(FIGURE_5_2) == want
    assert record(want).hex() == "421821730103000000b22b01"
    # Table B-2, 2^16; the last second of a day; and the calendar rules
    assert encode(t_of(0, 1, 18, 12, 16))[80:98] == "000000000P00000001"
    assert t_of(0, 1, 23, 59, 59).sbs == 86399
    assert tick(t_of(23, 365, 23, 59, 59)) == t_of(24, 1, 0, 0, 0)
    assert tick(t_of(24, 365, 23, 59, 59)) == t_of(24, 366, 0, 0, 0)
    assert tick(t_of(24, 366, 23, 59, 59)) == t_of(25, 1, 0, 0, 0)
    for bad in (FIGURE_5_2[:5] + "1" + FIGURE_5_2[6:], FIGURE_5_2[:9] + "1" + FIGURE_5_2[10:],
                FIGURE_5_2[:3] + "11" + FIGURE_5_2[5:]):
        with pytest.raises(Bad):
            decode_frame(bad)


def model_obs(clk, start, frames, sender, updates=None, first_ns=None, width=0, shake=0, late=1.0, edit=None):
    """The judge's own firmware output: `width` (ns) and `shake` (cycles) push
    TX to its limits, `late` places records and LOCK in their windows (1 = at
    the end), `edit` changes the times sent."""
    times = expected_times(start, updates or {}, frames + 1)
    if edit:
        times = edit(times)
    cls = "P" + "".join(encode(t) for t in times)
    t0 = round((START_NS if first_ns is None else first_ns) * clk / 1e9)
    tx = [(0, 0)]
    for k, c in enumerate(cls[:-40]):
        a = t0 + k * (clk // 100) + (int(shake) if k % 2 else 0)
        tx += [(a, 1), (a + int((WIDTH[c] + width) * clk / 1e9), 0)]
    out, lock = [], [(0, 0)]
    for e in read_events(sender, clk):
        c = int(e.first + late * (e.last - e.first))
        if e.kind == "good":
            out += [(c, b) for b in e.data]
        if lock[-1][1] != (e.kind == "good"):
            lock.append((c, int(e.kind == "good")))
    return Obs(clk, tx, lock, out, 0, tx[-1][0])


def verdict(obs, start, frames, sender, updates=None):
    check_tx(obs, start, updates, frames)
    check_rx(obs, read_events(sender, obs.clk))


@pytest.mark.parametrize("clk_hz", LOW_CLOCKS + (MID_CLK,) + pj.CLOCKS)
def test_irig_b_selfcheck_model(clk_hz):
    start, up = t_of(24, 365, 23, 59, 58, 0x155AA), {1: 0x3C001}
    s = faulty_stream("lost_bit")
    tol = int(jitter_cycles(clk_hz))
    kw = dict(clk=clk_hz, start=start, frames=3, sender=s, updates=up)

    def ok(**k):
        obs = model_obs(**dict(kw, **k))
        verdict(obs, start, 3, s, up)
        return obs

    def fails(change=None, **k):
        obs = model_obs(**dict(kw, **k))
        if change:
            change(obs)
        with pytest.raises(Bad):
            verdict(obs, start, 3, s, up)

    # at the limits of TASK.md
    ok()
    ok(width=WIDTH_TOL, shake=tol, late=0.0, first_ns=MS)
    ok(width=-WIDTH_TOL, shake=-tol, first_ns=START_NS)
    # just past them
    fails(first_ns=START_NS + MS // 20)
    fails(shake=tol + 1)
    fails(width=WIDTH_TOL + MS // 25)
    fails(width=-WIDTH_TOL - MS // 25)
    fails(late=1.02)
    fails(late=-0.02)
    # wrong content
    fails(edit=lambda ts: [t._replace(cf=start.cf) for t in ts])                        # the update ignored
    fails(edit=lambda ts: [ts[0], ts[1]._replace(cf=up[1])] + ts[2:])                    # taken too early
    fails(edit=lambda ts: ts[:2] + [ts[2]._replace(sbs=86400)] + ts[3:])                 # SBS not reset
    fails(edit=lambda ts: ts[:2] + [t_of(25, 1, 0, 0, i, up[1]) for i in (0, 1)])         # 2024 not a leap year
    fails(edit=lambda ts: [ts[0]] + ts[:3])                                             # a second repeated
    # the reader's side
    fails(lambda o: o.out.pop())
    fails(lambda o: o.out.__setitem__(5, (o.out[5][0], o.out[5][1] ^ 1)))
    fails(lambda o: o.out.extend(o.out[-12:]))
    fails(lambda o: setattr(o, "lock", o.lock[:2]))                                     # LOCK never falls
    fails(lambda o: setattr(o, "lock", [(0, 0)]))
    fails(lambda o: setattr(o, "tx", o.tx[:-150]))                                      # a frame short


def test_irig_b_selfcheck_events():
    """What the reader rules give for each fault: records, and LOCK."""
    clk = LOW_CLOCKS[0]
    for name in FAULTS:
        kinds = [e.kind for e in read_events(faulty_stream(name), clk)]
        records = {"p0_as_1": 3, "stop_99": 5}.get(name, 4)
        assert kinds.count("good") == records, (name, kinds)
        assert kinds[:2] == ["good", "good"] and kinds[-1] == "good" and "wrong" in kinds, (name, kinds)


def test_irig_b_selfcheck_broken():
    clk = LOW_CLOCKS[0]
    start = t_of(3, 173, 21, 18, 42)
    obs = model_obs(clk, start, 1, good_stream(1, 1))
    good, _ = decode_line(obs.tx, clk)
    assert good == [start]
    broken_copies(obs.tx, clk, good)


def test_irig_b_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk, start, s = LOW_CLOCKS[0], t_of(26, 1, 2, 3, 4), good_stream(1, 1)
    obs = run(clk, start, 1, s, path=str(null))
    with pytest.raises(Bad):
        check_tx(obs, start, None, 1)
    with pytest.raises(Bad):
        check_rx(obs, read_events(s, clk))
    case = rtl_case(RTL_CLK_HZ)
    with pytest.raises(Bad):
        case["check"](run_case(case, str(null)))


# ------------------------------------------------------------ the RTL run

def words_needed():
    """256, or 512 when the firmware as it stands is longer."""
    path = pj.fw_path(FW)
    if os.path.exists(path):
        image, _, _ = pj.assemble(path, RTL_CLK_HZ, max_words=512)
        if any(image[256:]):
            return 512
    return 256


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One whole frame each way (RTL_CLK_HZ: 125,400 cycles). The reader's
    record is in an outbox, which a check here cannot see, so LOCK stands
    for it."""
    clk = clk_hz
    start = t_of(28, 365, 23, 59, 59, 0x2D50F)
    s = good_stream(8, 1, at_ms=11)

    def check(rig):
        obs = Obs(clk, rig.edges(TX), rig.edges(LOCK), [], 0, rig.cycle)
        check_tx(obs, start, None, 1)
        ev, = read_events(s, clk)
        seen = obs.lock
        if len(seen) != 2 or seen[0] != (0, 0) or not ev.first - 1 <= seen[1][0] <= ev.last + 1:
            raise Bad("LOCK changed at %s, expected one rise in cycles %d to %d" % (seen, ev.first, ev.last))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(record(start)), models=[Line(s.edges(clk))],
                cycles=int(1.045 * clk), pins={"tx": TX, "rx": RX, "lock": LOCK}, max_words=words_needed(),
                check=check)


def run_case(case, path=None):
    rig = pj.Rig(fw_file(path), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_irig_b_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    case["check"](run_case(case))
