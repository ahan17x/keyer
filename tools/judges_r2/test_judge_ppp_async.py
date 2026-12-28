"""Hidden judge of round 2, R2-1 `ppp_async`: PPP in HDLC-like framing on an
asynchronous link (RFC 1662, sections 3.1 and 4; facts.md KR1.*).

The firmware is one end of the link, full duplex at 115200 baud. The host
gives it packets (Protocol + Information), which it frames, checks (FCS-16),
escapes and sends on TXD; the peer (this file's model) sends frames on RXD,
which it un-escapes, checks and hands to the host with a verdict.

No sigrok decoder reads PPP. The decoder here is written from the RFC and
works on recorded edges only: decode_chars() (start-stop characters),
receive() (the RFC's receiver) and tx_problems() (what a transmitter MUST
do). sigrok's uart decoder reads the character layer of TXD too, and has to
give the same octets.
"""

import binascii
import bisect
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/ppp_async.s"
TXD, RXD, GOOD = 21, 11, 22            # uo5, ui3, uo6
BAUD = 115200                          # KR1.20
FAST, SLOW = 1.01, 0.975               # start-stop rate range, KR1.21
SLACK = 2                              # cycles, for a timer's whole-cycle grid
HIGH_BY = 200                          # cycles until TXD is mark
LATEST = 20                            # bit periods from a closing flag's end to the verdict
FIRST, FILL = 20, 2                    # bit periods: check_tx_pace()
IDLE_END = 100                         # bit periods of mark that end a run
RX_START = 12                          # bit periods of mark before the peer's first character

FLAG, ESC, MARK = 0x7E, 0x7D, 0xE5
OK, BADFCS, INVALID, ADDRESS = 1, 2, 3, 4
INIT, RESIDUE = 0xFFFF, 0xF0B8         # KR1.12


def bit(clk_hz):
    return clk_hz / BAUD


# ---------------------------------------------------------------- the coding, from the RFC

def fcs_run(data, fcs=INIT):
    """The FCS register after `data`: x^16 + x^12 + x^5 + 1, low bit first."""
    for b in data:
        fcs ^= b
        for _ in range(8):
            fcs = (fcs >> 1) ^ 0x8408 if fcs & 1 else fcs >> 1
    return fcs


def with_fcs(body):
    f = fcs_run(body) ^ 0xFFFF
    return bytes(body) + bytes([f & 0xFF, f >> 8])


def packet(payload):
    """Address, Control, Protocol + Information, FCS: before escaping."""
    return with_fcs(b"\xff\x03" + bytes(payload))


def must_escape(b):
    return b < 0x20 or b in (FLAG, ESC)


def may_escape(b):
    return b >= 0x40 and b != 0x5E


def escape(octets, also=lambda b: False):
    out = []
    for b in octets:
        if must_escape(b) or (may_escape(b) and also(b)):
            out += [ESC, b ^ 0x20]
        else:
            out.append(b)
    return out


# ---------------------------------------------------------------- the line

class Char:
    """One start-stop character to send: `gap` bit periods of mark before it."""
    __slots__ = ("v", "gap", "stop")

    def __init__(self, v, gap=0.0, stop=1):
        self.v, self.gap, self.stop = v, gap, stop


def wave(chars, clk_hz, rate=1.0, start=0.0):
    """(edges, end cycle) of characters sent at rate x 115200: the peer, and
    the judge's own transmitter. A character with stop=0 is followed by at
    least two character times of mark."""
    t_bit = bit(clk_hz) / rate
    edges, t = [(0, 1)], start

    def put(c, v):
        if edges[-1][1] != v:
            edges.append((int(round(c)), v))

    for ch in chars:
        t += ch.gap * t_bit
        put(t, 0)
        for i in range(8):
            put(t + (1 + i) * t_bit, (ch.v >> i) & 1)
        put(t + 9 * t_bit, ch.stop)
        t += 10 * t_bit
        if not ch.stop:
            put(t, 1)
            t += 20 * t_bit
    return edges, t


class Peer:
    """Puts an edge list on RXD. RXD is mark from the first cycle."""

    def __init__(self, edges):
        self.e, self.i = edges, 0

    def __call__(self, rig):
        while self.i < len(self.e) and rig.cycle >= self.e[self.i][0]:
            rig.set_ext(RXD, self.e[self.i][1])
            self.i += 1


# ---------------------------------------------------------------- the decoder

class Wire:
    """Level at any cycle of an edge list."""

    def __init__(self, edges):
        self.c = [c for c, _ in edges]
        self.v = [v for _, v in edges]

    def at(self, c):
        return self.v[max(bisect.bisect_right(self.c, c) - 1, 0)]

    def next(self, c, v):
        """The first edge to level v after cycle c, or None."""
        i = bisect.bisect_right(self.c, c)
        while i < len(self.c):
            if self.v[i] == v:
                return self.c[i]
            i += 1
        return None


def decode_chars(edges, clk_hz, t_end):
    """([(start cycle, value, stop level)], problems) of a start-stop line, 8
    data bits least significant first, each bit sampled in its middle at
    115200 baud. The low level from reset to the first rise is skipped."""
    w, t_bit = Wire(edges), bit(clk_hz)
    chars, problems = [], []
    c = 0 if edges[0][1] else w.next(-1, 1)
    if c is None:
        return [], ["the line never went to mark"]
    while True:
        s = w.next(c, 0)
        if s is None:
            break
        if s + 9.5 * t_bit > t_end:
            problems.append("the recording ends inside a character begun at cycle %d" % s)
            break
        if w.at(s + 0.5 * t_bit) != 0:
            problems.append("a low pulse shorter than half a bit at cycle %d" % s)
            c = w.next(s, 1)
            continue
        v = sum(w.at(s + (1.5 + i) * t_bit) << i for i in range(8))
        stop = w.at(s + 9.5 * t_bit)
        chars.append((s, v, stop))
        c = s + 9.5 * t_bit
        if not stop:
            problems.append("no stop bit in the character at cycle %d" % s)
            c = w.next(c, 1)
            if c is None:
                problems.append("the line stays low")
                break
    return chars, problems


def receive(chars):
    """The RFC's receiver with the default maps: [(verdict, Protocol +
    Information, start cycle of the closing flag)]. An empty frame gives
    nothing; octets below 0x20 are dropped before anything else."""
    out, buf, esc, bad, seen = [], [], False, False, False
    for c, v, stop in chars:
        if not stop:
            bad = seen = True
            continue
        if v == FLAG:
            if seen:
                if bad or esc or len(buf) < 4:
                    verdict = INVALID
                elif fcs_run(buf) != RESIDUE:
                    verdict = BADFCS
                elif buf[:2] != [0xFF, 0x03]:
                    verdict = ADDRESS
                else:
                    verdict = OK
                out.append((verdict, bytes(buf[2:-2]) if verdict == OK else None, c))
            buf, esc, bad, seen = [], False, False, False
            continue
        if v < 0x20:
            continue
        seen = True
        if v == ESC and not esc:
            esc = True
        else:
            buf.append(v ^ 0x20 if esc else v)
            esc = False
    return out


def tx_problems(chars):
    """What a transmitter with the default sending map must not do."""
    p = []
    if not chars:
        return ["nothing was sent"]
    if chars[0][1] != FLAG:
        p.append("the first octet is %02x, not an opening flag" % chars[0][1])
    if chars[-1][1] != FLAG:
        p.append("the last octet is %02x, not a closing flag" % chars[-1][1])
    prev = None
    for c, v, _ in chars:
        if prev == ESC:
            if not (must_escape(v ^ 0x20) or may_escape(v ^ 0x20)):
                p.append("7d %02x at cycle %d: an octet that may not be escaped" % (v, c))
            prev = None
            continue
        if v < 0x20:
            p.append("control octet %02x sent in the clear at cycle %d" % (v, c))
        prev = v
    return p


# ---------------------------------------------------------------- checks on a recording

def settled(edges):
    """TXD is mark by HIGH_BY cycles after the start."""
    c = 0 if edges[0][1] else (edges[1][0] if len(edges) > 1 else None)
    assert c is not None and c <= HIGH_BY, "TXD is not mark %d cycles after the start" % HIGH_BY


def short(b):
    return b.hex() if len(b) <= 40 else b[:40].hex() + "... (%d octets)" % len(b)


def check_tx(edges, clk_hz, t_end, sent):
    """TXD carries exactly the packets `sent`, framed as the RFC says."""
    settled(edges)
    chars, problems = decode_chars(edges, clk_hz, t_end)
    assert not problems, "TXD characters: %s" % problems[:4]
    problems = tx_problems(chars)
    assert not problems, "TXD framing: %s" % problems[:4]
    got = receive(chars)
    bad = [(i, v) for i, (v, _, _) in enumerate(got) if v != OK]
    assert not bad, "TXD frame %d is not a good frame (verdict %d: 2 FCS, 3 invalid, 4 address)" % bad[0]
    assert len(got) == len(sent), "%d packets given, %d frames on TXD" % (len(sent), len(got))
    for i, ((_, p, _), q) in enumerate(zip(got, sent)):
        assert p == q, "TXD frame %d: sent %s, decoded %s" % (i, short(q), short(p))
    return chars


def check_tx_timing(edges, clk_hz, t_end):
    """Every edge of a character lies n bit periods after its start edge at a
    rate from 0.975 to 1.01 of 115200, and so does the next start (n >= 10,
    no upper limit), so the stop element is whole. Returns the edges measured."""
    settled(edges)
    chars, problems = decode_chars(edges, clk_hz, t_end)
    assert chars and not problems, problems[:4]
    t_bit, n_edges = bit(clk_hz), 0
    cycles = [c for c, _ in edges]
    for k, (s, _, _) in enumerate(chars):
        i = bisect.bisect_right(cycles, s)
        while i < len(cycles) and cycles[i] < s + 9.5 * t_bit:
            off = cycles[i] - s
            n = max(1, round(off / t_bit))
            assert n * t_bit / FAST - SLACK <= off <= n * t_bit / SLOW + SLACK, (
                "an edge %d cycles after the start edge at %d: bit %d belongs at %.1f"
                % (off, s, n, n * t_bit))
            n_edges += 1
            i += 1
        if k + 1 < len(chars):
            assert chars[k + 1][0] - s >= 10 * t_bit / FAST - SLACK, (
                "the character at cycle %d is only %d cycles long" % (s, chars[k + 1][0] - s))
    return n_edges


def check_tx_pace(edges, clk_hz, t_end):
    """With the host's bytes waiting, the first character starts within
    FIRST bit periods and no character is followed by more than FILL bit
    periods of mark: what the length of the RTL run counts on."""
    chars, _ = decode_chars(edges, clk_hz, t_end)
    t_bit = bit(clk_hz)
    assert chars and chars[0][0] <= FIRST * t_bit, "the first character starts too late"
    for a, b in zip(chars, chars[1:]):
        assert b[0] - a[0] <= (10 + FILL) / SLOW * t_bit + SLACK, (
            "%.1f bit periods from the character at cycle %d to the next" % ((b[0] - a[0]) / t_bit, a[0]))


def host_stream(data):
    """(events, positions) of the outbox stream: [(verdict, octets)] and the
    index of each verdict byte. E5 E5 is an octet E5, E5 01..04 ends a frame."""
    events, pos, buf, i = [], [], bytearray(), 0
    while i < len(data):
        b = data[i]
        if b != MARK:
            buf.append(b)
            i += 1
            continue
        assert i + 1 < len(data), "the outbox stream ends after a lone E5"
        k = data[i + 1]
        if k == MARK:
            buf.append(MARK)
        else:
            assert k in (OK, BADFCS, INVALID, ADDRESS), "E5 %02x in the outbox stream at byte %d" % (k, i)
            events.append((k, bytes(buf)))
            pos.append(i + 1)
            buf = bytearray()
        i += 2
    assert not buf, "%d octets in the outbox after the last verdict" % len(buf)
    return events, pos


def check_good_pin(rig, frames):
    """uo6 changes once for each good frame, in time, and never else."""
    t_bit = bit(rig.clk_hz)
    e = rig.edges(GOOD)
    assert e[0][1] == 0, "uo6 does not start at 0"
    want = [c for v, _, c in frames if v == OK]
    got = [c for c, _ in e[1:]]
    assert len(got) == len(want), "uo6 changed %d times for %d good frames" % (len(got), len(want))
    for g, c in zip(got, want):
        assert c + 8 * t_bit / FAST <= g <= c + 10 * t_bit / SLOW + LATEST * t_bit, (
            "uo6 changed %.1f bit periods after the start of the closing flag" % ((g - c) / t_bit))


def rx_chars(rig):
    return decode_chars(rig.edges(RXD), rig.clk_hz, rig.cycle)[0]


def on_wire(rig):
    """The frames on RXD, read from the recording by the judge's receiver."""
    return receive(rx_chars(rig))


def check_rx(rig, expected):
    """The outbox tells the host what the peer sent. `expected`: [(verdict,
    octets or None)], known from how the frames were built; the recording of
    RXD, decoded, has to say the same."""
    frames = on_wire(rig)
    assert [(v, p) for v, p, _ in frames] == list(expected), "the judge's own peer is wrong"
    used = [t for t in (0, 1) if rig.out[t]]
    assert len(used) == 1, "received data must come from one outbox; bytes came from %s" % (used or "none")
    data, at = rig.out[used[0]], rig.out_at[used[0]]
    events, pos = host_stream(data)
    assert [v for v, _ in events] == [v for v, _ in expected], (
        "verdicts: expected %s, got %s" % ([v for v, _ in expected], [v for v, _ in events]))
    t_bit = bit(rig.clk_hz)
    chars = rx_chars(rig)
    for i, ((v, p), (_, q), k, (_, _, c)) in enumerate(zip(events, expected, pos, frames)):
        if v == OK:
            assert p == q, "RXD frame %d: sent %s, delivered %s" % (i, short(q), short(p))
        else:
            begin = max(s for s, w, _ in chars if w == FLAG and s < c)
            n = sum(1 for s, _, _ in chars if begin < s < c)
            assert len(p) <= n, "RXD frame %d, discarded, had %d characters; %d octets delivered" % (i, n, len(p))
        assert c + 8 * t_bit / FAST <= at[k] <= c + 10 * t_bit / SLOW + LATEST * t_bit, (
            "the verdict of RXD frame %d came %.1f bit periods after the start of its closing flag"
            % (i, (at[k] - c) / t_bit))
    check_good_pin(rig, frames)


# ---------------------------------------------------------------- traffic

class Sender:
    """Builds the peer's character list and what the host must be told."""

    def __init__(self, seed, gaps=0.0):
        self.rng = random.Random(seed)
        self.gaps = gaps               # chance of mark fill before a character
        self.chars, self.expected = [], []

    def raw(self, octets, stop=1):
        for v in octets:
            gap = self.rng.uniform(0.1, 25) if self.rng.random() < self.gaps else 0.0
            self.chars.append(Char(v, gap, stop))

    def open(self, flags=None):
        """An opening flag, several, or none when the last frame's closing
        flag serves (a frame straight after it)."""
        if not self.chars:
            flags = max(1, flags or 1)
        elif flags is None:
            flags = self.rng.choice((0, 0, 1, 2))
        self.raw([FLAG] * flags)

    def add(self, coded, verdict, payload=None, flags=None):
        self.open(flags)
        self.raw(coded)
        self.raw([FLAG])
        self.expected.append((verdict, payload))

    def good(self, payload, extra=0.0, noise=0, flags=None):
        """extra: chance to escape an octet that need not be; noise: control
        octets put in by equipment on the way."""
        coded = escape(packet(payload), lambda b: self.rng.random() < extra)
        for _ in range(noise):
            coded.insert(self.rng.randrange(len(coded) + 1), self.rng.choice((0x11, 0x13, 0x00, 0x1F, 0x0D)))
        self.add(coded, OK, bytes(payload), flags)


def rand_payload(rng, n):
    """Protocol (first octet even, second odd, KR1.23) and n - 2 octets."""
    return bytes([rng.randrange(256) & 0xFE, rng.randrange(256) | 1]) + bytes(
        rng.randrange(256) for _ in range(n - 2))


def fcs_payload(rng, want):
    """A short payload whose two FCS octets satisfy want(lo, hi)."""
    while True:
        p = rand_payload(rng, rng.randrange(2, 9))
        if want(*packet(p)[-2:]):
            return p


def edge_payloads(seed):
    rng = random.Random(seed)
    everything = list(range(256))
    rng.shuffle(everything)
    return [
        b"\x00\x21",                                                  # a Protocol field and nothing else
        b"\xc0\x21" + bytes([0x7E, 0x7D, 0x5E, 0x5D, 0x7E, 0x7E, 0x7D, 0x7D, 0x20, 0x1F, 0x7F, 0xFF, 0x03]),
        fcs_payload(rng, lambda lo, hi: lo == 0x7E),
        fcs_payload(rng, lambda lo, hi: hi == 0x7D),
        fcs_payload(rng, lambda lo, hi: lo < 0x20 and hi < 0x20),
        fcs_payload(rng, lambda lo, hi: lo == MARK or hi == MARK),
        b"\x80\x21" + bytes([MARK, MARK, 1, MARK, 2, MARK]),
        b"\xc0\x21" + bytes(everything),
    ]


GROUPS = ("edges", "random", "counts", "long")


def traffic(group, clk_hz):
    """(packets for the host to give, Sender, peer's rate) of a decode test."""
    fast60 = clk_hz == pj.CLOCKS[0]
    if group == "edges":
        tx, s = edge_payloads(11), Sender(12)
        for i, p in enumerate(edge_payloads(13)):
            s.good(p, extra=0.1 * (i % 3), noise=3 * (i % 2))
        return tx, s, 1.0
    if group == "random":
        rng = random.Random(21 if fast60 else 22)
        tx = [rand_payload(rng, rng.randrange(2, 70)) for _ in range(8)]
        s = Sender(23 if fast60 else 24, gaps=0.05)
        for i in range(8):
            s.good(rand_payload(rng, rng.randrange(2, 70)), extra=0.2, noise=rng.choice((0, 0, 1, 4)))
        return tx, s, FAST if fast60 else SLOW
    if group == "counts":                                       # around a byte's worth of octets
        rng = random.Random(31 if fast60 else 32)
        sizes = (255, 256, 257) if fast60 else (254, 258, 512)
        tx = [rand_payload(rng, n) for n in sizes]
        s = Sender(33)
        for n in reversed(sizes):
            s.good(rand_payload(rng, n))
        return tx, s, SLOW if fast60 else FAST
    rng = random.Random(41 if fast60 else 42)                   # the default MRU, 1500, both ways
    s = Sender(43)
    s.good(rand_payload(rng, 1502))
    return [rand_payload(rng, 1502)], s, FAST if fast60 else SLOW


def host_bytes(packets):
    return b"".join(bytes([len(p) & 0xFF, len(p) >> 8]) + p for p in packets)


def run_fw(clk_hz, tx, sender=None, rate=1.0, path=None, pause=None, limit=None):
    """One run. `pause` = (n, bit periods): the host gives the first n bytes,
    then the rest that long after the start. The run ends when everything has
    been given and taken, TXD has been mark for IDLE_END bit periods and the
    peer is done and answered; or at twice the time the traffic needs."""
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
    t_bit = bit(clk_hz)
    data = host_bytes(tx)
    if pause:
        rig.send(data[:pause[0]])
        rest, when = [data[pause[0]:]], pause[1] * t_bit

        def late(r):
            if rest and r.cycle >= when:
                r.send(rest.pop())
        rig.add(late)
    else:
        rig.send(data)
        rest, when = [], 0
    edges, rx_end = wave(sender.chars if sender else [], clk_hz, rate, RX_START * t_bit)
    rig.add(Peer(edges))
    n_tx = sum(len(escape(packet(p))) + 2 for p in tx)
    if limit is None:
        limit = max(when + 2 * n_tx * 10 * t_bit, rx_end) + 2 * IDLE_END * t_bit
    quiet = IDLE_END * t_bit

    def done():
        if rest or rig.pending() or rig.m.threads[0].inbox or rig.cycle < max(rx_end, when) + quiet:
            return False
        v = rig.level(TXD)
        for c, p in reversed(rig.trace):
            if rig.cycle - c > quiet and ((p >> TXD) & 1) == v:
                return bool(v)
            if ((p >> TXD) & 1) != v:
                return False
        return False

    while rig.cycle < limit and not done():
        rig.run(cycles=2000)
    return rig


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


def test_ppp_async_fits_default():
    """The file's own CLK_HZ (60 MHz) with no -D."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = p.stdout + p.stderr
    assert p.returncode == 0, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_decodes(clk_hz, group):
    """Both directions at once."""
    tx, sender, rate = traffic(group, clk_hz)
    rig = run_fw(clk_hz, tx, sender, rate)
    check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)
    check_rx(rig, sender.expected)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_decodes_pause(clk_hz):
    """The host stops in the middle of a packet for about 3 ms: the line
    stays at mark and the frame goes on afterwards. The peer is silent."""
    rng = random.Random(51)
    tx = [rand_payload(rng, 9), rand_payload(rng, 30), rand_payload(rng, 5)]
    rig = run_fw(clk_hz, tx, pause=(2 + 9 + 2 + 12, 700))
    chars = check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)
    gap = max(b[0] - a[0] for a, b in zip(chars, chars[1:])) / bit(clk_hz)
    assert gap > 100, "the pause of the host does not show on the line"
    assert not rig.out[0] and not rig.out[1], "bytes in an outbox with a silent peer"


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_sigrok_uart(clk_hz, tmp_path):
    """sigrok's uart decoder reads the same octets on TXD."""
    tx = edge_payloads(61)
    rig = run_fw(clk_hz, tx)
    chars = check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)
    got, problems = sigrok_octets(rig.vcd(tmp_path / "t.vcd", {"tx": TXD}))
    assert not problems, problems[:5]
    assert got == [v for _, v, _ in chars]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_timing(clk_hz):
    tx = [b"\xc0\x21" + bytes([0x55, 0xAA, 0x00, 0xFF, 0x80, 0x7F, 0xFE, 0x01])] + edge_payloads(71)[-1:]
    s = Sender(72)
    s.good(edge_payloads(73)[-1])
    rig = run_fw(clk_hz, tx, s)
    check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)
    assert check_tx_timing(rig.edges(TXD), clk_hz, rig.cycle) > 1000
    check_tx_pace(rig.edges(TXD), clk_hz, rig.cycle)
    check_rx(rig, s.expected)


def bad_traffic(seed, part):
    """Good frames and, between them, frames the RFC tells a receiver to
    discard, each with the verdict its rule gives."""
    s = Sender(seed)
    rng = s.rng
    pay = lambda n=None: rand_payload(rng, n or rng.randrange(6, 20))     # noqa: E731
    s.good(pay())
    if part == "fcs":
        b = bytearray(packet(pay()))                              # one bit wrong in the data
        b[5] ^= 0x10
        s.add(escape(b), BADFCS)
        s.good(pay(), flags=0)
        b = bytearray(packet(pay()))                              # one bit wrong in the FCS
        b[-1] ^= 0x01
        s.add(escape(b), BADFCS)
        s.good(pay(), flags=0)
        b = packet(pay())                                         # one octet lost
        s.add(escape(b[:7] + b[8:]), BADFCS)
        b = packet(pay())                                         # the FCS octets in the wrong order
        s.add(escape(b[:-2] + b[:-3:-1]), BADFCS)
        body = b"\xff\x03" + pay()                                # the FCS not complemented
        f = fcs_run(body)
        s.add(escape(body + bytes([f & 0xFF, f >> 8])), BADFCS)
        s.good(pay(), flags=0)
        p = pay(8) + b"\x7f" + pay(8)                             # a bit error makes a flag: two bad frames
        coded = escape(packet(p), lambda v: False)
        i = coded.index(0x7F)
        s.open(1)
        s.raw(coded[:i] + [FLAG] + coded[i + 1:] + [FLAG])
        s.expected += [(BADFCS, None), (BADFCS, None)]
        s.good(pay(), flags=0)
        s.add(escape(with_fcs(b"\xfe\x03" + pay())), ADDRESS)     # another address, a good FCS
        s.add(escape(with_fcs(b"\xff\x13" + pay())), ADDRESS)     # another control field
        s.good(pay(), flags=0)
        return s
    s.add(escape(packet(pay())) + [ESC], INVALID)                 # aborted: 7d 7e
    s.good(pay(), flags=0)
    s.add(escape(packet(pay())[:7]) + [ESC], INVALID, flags=2)    # aborted half way
    s.good(pay(), flags=0)
    s.add([0xFF], INVALID)                                        # one, two and three octets
    s.add(escape(b"\xff\x03"), INVALID)
    s.add(escape(b"\xff\x03\xc0"), INVALID)
    s.good(pay(), flags=0)
    s.add(escape(with_fcs(b"")), INVALID)                         # two and three octets with a good FCS
    s.add(escape(with_fcs(b"\xff")), INVALID)
    s.good(pay(), flags=0)
    for at in (0, 5, -1):                                         # a 0 where a stop bit belongs
        coded = escape(packet(pay()))
        s.open(1)
        at %= len(coded)
        s.raw(coded[:at])
        s.raw([coded[at]], stop=0)
        s.raw(coded[at + 1:] + [FLAG])
        s.expected.append((INVALID, None))
        s.good(pay(), flags=0)
    return s


@pytest.mark.parametrize("part", ("fcs", "invalid"))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_errors(clk_hz, part):
    """Discarded frames: the verdict the RFC's rule gives, nothing taken for
    good, and the next frame whole. TXD carries good frames all the while."""
    s = bad_traffic(81 if part == "fcs" else 82, part)
    rng = random.Random(83)
    tx = [rand_payload(rng, 40) for _ in range(3)]
    rig = run_fw(clk_hz, tx, s)
    check_rx(rig, s.expected)
    check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)


def broken_copies(edges, chars, clk_hz, seed=91, n=12):
    """Copies of a recording with one data bit inverted, in octets of a frame."""
    rng, t_bit = random.Random(seed), bit(clk_hz)
    inside = [s for s, v, _ in chars if v != FLAG]
    for _ in range(n):
        c = rng.choice(inside) + (1 + rng.randrange(8)) * t_bit
        yield pj.invert(edges, int(round(c)) + 4, int(round(c + t_bit)) - 4)


def assert_all_fail(copies, clk_hz, t_end, sent):
    for e in copies:
        with pytest.raises(AssertionError):
            check_tx(e, clk_hz, t_end, sent)


def test_ppp_async_broken():
    clk_hz = pj.CLOCKS[0]
    tx = [rand_payload(random.Random(92), 24)]
    rig = run_fw(clk_hz, tx)
    e = rig.edges(TXD)
    chars = check_tx(e, clk_hz, rig.cycle, tx)
    for b in broken_copies(e, chars, clk_hz):
        got = [p for v, p, _ in receive(decode_chars(b, clk_hz, rig.cycle)[0]) if v == OK]
        assert got != tx
    assert_all_fail(broken_copies(e, chars, clk_hz), clk_hz, rig.cycle, tx)


# ---------------------------------------------------------------- self-checks, no firmware

def sigrok_octets(vcd):
    anns = pj.decode(vcd, ["uart:rx=tx:baudrate=%d" % BAUD])
    problems = [a for a in anns if "arning" in a.row or "reak" in a.row or "rror" in a.text]
    return [int(t, 16) for t in pj.texts(anns, "RX data") if re.fullmatch(r"[0-9A-Fa-f]{2}", t)], problems


def test_ppp_async_selfcheck_vectors():
    """What RFC 1662 prints: escapes (4.2), the FCS table's generator (C.1;
    five of its entries), the good FCS (C.2), the opening octets of an LCP
    frame (appendix B). It prints no whole frame with its FCS, so the FCS is
    also checked against Python's own CRC with the same polynomial."""
    for plain, coded in ((0x7E, "7d5e"), (0x7D, "7d5d"), (0x03, "7d23"), (0x11, "7d31"), (0x13, "7d33")):
        assert bytes(escape([plain])).hex() == coded
    for plain, coded in ((0x91, "7db1"), (0x93, "7db3")):          # these two only if asked for
        assert bytes(escape([plain], lambda b: True)).hex() == coded
        assert escape([plain]) == [plain]
    assert [fcs_run([b], 0) for b in (1, 2, 16, 128, 255)] == [0x1189, 0x2312, 0x1081, 0x8408, 0x0F78]
    rng = random.Random(1)
    rev = [int("{:08b}".format(b)[::-1], 2) for b in range(256)]
    for n in (0, 1, 2, 9, 300):
        body = bytes(rng.randrange(256) for _ in range(n))
        assert fcs_run(with_fcs(body)) == RESIDUE
        other = binascii.crc_hqx(bytes(rev[b] for b in body), 0xFFFF)
        assert fcs_run(body) == int("{:016b}".format(other)[::-1], 2)
    lcp = packet(b"\xc0\x21\x09\x01\x00\x08\x00\x00\x00\x00")
    assert bytes([FLAG] + escape(lcp)).startswith(bytes.fromhex("7eff7d23c021"))
    assert bytes([FLAG] + escape(lcp, lambda b: b == 0xFF)).startswith(bytes.fromhex("7e7ddf7d23c021"))
    # the frames worked out in TASK.md
    assert bytes([FLAG] + escape(lcp) + [FLAG]).hex() == TASK_ECHO
    assert bytes([FLAG] + escape(packet(b"\x00\x21")) + [FLAG]).hex() == TASK_SHORT


TASK_ECHO = "7eff7d23c0217d297d217d207d287d207d207d207d206ef17e"
TASK_SHORT = "7eff7d237d2021e3e67e"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_selfcheck_model(clk_hz):
    """The judge's own transmitter passes the checks, at the ends of the rate
    range too, and copies that break one rule fail."""
    sent = edge_payloads(101)
    rng = random.Random(102)

    def line(chars, rate=1.0):
        e, end = wave(chars, clk_hz, rate, start=2000)
        return [(0, 0), (HIGH_BY, 1)] + e[1:], int(end + 5 * bit(clk_hz))

    def frames(share=False, also=0.0):
        out = []
        for p in sent:
            if not (share and out):
                out.append(Char(FLAG, rng.uniform(0, 30)))
            out += [Char(v, rng.choice((0, 0, 0.3, 11))) for v in escape(packet(p), lambda b: rng.random() < also)]
            out.append(Char(FLAG))
        return out

    for rate in (1.0, FAST, SLOW):
        for share, also in ((False, 0), (True, 0.3)):
            e, end = line(frames(share, also), rate)
            check_tx(e, clk_hz, end, sent)
            assert check_tx_timing(e, clk_hz, end) > 1000
    for rate in (FAST * 1.01, SLOW * 0.99):
        e, end = line(frames(), rate)
        with pytest.raises(AssertionError):
            check_tx_timing(e, clk_hz, end)
    e, end = line(frames())
    assert_all_fail(broken_copies(e, decode_chars(e, clk_hz, end)[0], clk_hz, n=30), clk_hz, end, sent)
    with pytest.raises(AssertionError):                            # mark too late
        check_tx([(0, 0), (HIGH_BY + 1, 1)] + e[2:], clk_hz, end, sent)

    octets = [FLAG] + escape(packet(sent[0])) + [FLAG]
    for start, gap, fine in ((FIRST - 0.1, FILL, True), (FIRST + 0.1, 0, False), (5, FILL + 0.2, False)):
        e, end = wave([Char(v, gap if i else 0) for i, v in enumerate(octets)], clk_hz, SLOW, start * bit(clk_hz))
        if fine:
            check_tx_pace(e, clk_hz, end + 9)
        else:
            with pytest.raises(AssertionError):
                check_tx_pace(e, clk_hz, end + 9)

    p = b"\xc0\x21\x11AB"

    def bad(octets, stop=1, want=p):
        e, end = line([Char(v, 0, stop if i == 4 else 1) for i, v in enumerate(octets)])
        with pytest.raises(AssertionError):
            check_tx(e, clk_hz, end, [want])

    body = packet(p)
    good = [FLAG] + escape(body) + [FLAG]
    e, end = line([Char(v) for v in good])
    check_tx(e, clk_hz, end, [p])
    bad(good, stop=0)                                              # no stop bit
    bad(good[1:])                                                  # no opening flag
    bad(good[:-1])                                                 # no closing flag
    bad(good + good[1:])                                           # sent twice
    bad(good, want=p + b"C")                                       # another packet
    clear = list(good)
    i = clear.index(0x31)
    clear[i - 1:i + 1] = [0x11]                                    # a control octet in the clear
    bad(clear)
    bad([FLAG] + escape(body[:-2] + body[:-3:-1]) + [FLAG])        # FCS octets swapped
    f = fcs_run(body[:-2])
    bad([FLAG] + escape(body[:-2] + bytes([f & 255, f >> 8])) + [FLAG])     # FCS not complemented
    bad([FLAG] + escape(with_fcs(p)) + [FLAG])                     # no address and control
    q = b"\xc0\x21\x25"
    c = escape(packet(q))
    i = c.index(0x25)
    c[i:i + 1] = [ESC, 0x05]                                       # 0x25 may not be escaped
    bad([FLAG] + c + [FLAG], want=q)


class Fake:
    """A finished run without firmware, for check_rx."""

    def __init__(self, clk_hz, sender, rate):
        self.clk_hz = clk_hz
        self.rx, self.cycle = wave(sender.chars, clk_hz, rate, RX_START * bit(clk_hz))
        self.cycle = int(self.cycle + 60 * bit(clk_hz))
        self.good, self.out, self.out_at = [(0, 0)], {0: [], 1: []}, {0: [], 1: []}
        for v, p, c in receive(decode_chars(self.rx, clk_hz, self.cycle)[0]):
            at = int(c + 10 * bit(clk_hz) / SLOW + LATEST * bit(clk_hz)) - 1     # as late as allowed
            data = bytes(p or b"?").replace(b"\xe5", b"\xe5\xe5") + bytes([MARK, v])
            self.out[1] += data
            self.out_at[1] += [at] * len(data)
            if v == OK:
                self.good.append((at, self.good[-1][1] ^ 1))

    def edges(self, pin):
        return {RXD: self.rx, GOOD: self.good}[pin]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ppp_async_selfcheck_peer(clk_hz):
    """The peer's frames mean what their builder says (the judge's receiver
    reads them from the edges), a right answer passes, wrong ones fail."""
    runs = [traffic(g, clk_hz)[1:] for g in GROUPS] + [(bad_traffic(81, "fcs"), 1.0), (bad_traffic(82, "invalid"), 1.0)]
    for s, rate in runs:
        check_rx(Fake(clk_hz, s, rate), s.expected)
    verdicts = [v for s, _ in runs[-2:] for v, _ in s.expected]
    assert set(verdicts) == {OK, BADFCS, INVALID, ADDRESS}
    s, rate = runs[-2]

    def wrong(edit):
        f = Fake(clk_hz, s, rate)
        edit(f)
        with pytest.raises(AssertionError):
            check_rx(f, s.expected)

    wrong(lambda f: f.out[1].__setitem__(0, f.out[1][0] ^ 1))      # an octet wrong
    wrong(lambda f: (f.out[1].pop(0), f.out_at[1].pop(0)))         # an octet lost
    wrong(lambda f: f.out[1].__setitem__(-1, BADFCS))              # a good frame called bad
    i = Fake(clk_hz, s, rate).out[1]
    k = next(j for j in range(1, len(i)) if i[j - 1:j + 1] == [MARK, BADFCS])
    wrong(lambda f: f.out[1].__setitem__(k, OK))                   # a bad frame called good
    wrong(lambda f: f.out[1].__setitem__(k, INVALID))              # ... or invalid
    wrong(lambda f: f.out_at[1].__setitem__(-1, f.out_at[1][-1] + 10 * int(bit(clk_hz))))     # late
    wrong(lambda f: (f.out[1].__setitem__(slice(k - 1, k - 1), [0] * 60),
                     f.out_at[1].__setitem__(slice(k - 1, k - 1), [f.out_at[1][k]] * 60)))    # too much of a bad frame
    wrong(lambda f: f.good.pop())                                  # uo6 not changed
    wrong(lambda f: f.good.append((f.good[-1][0] + 9, f.good[-1][1] ^ 1)))                    # ... or twice
    wrong(lambda f: f.out[0].append(0))                            # both outboxes used
    wrong(lambda f: (f.out[1].append(0), f.out_at[1].append(f.cycle)))                        # a stray byte


@pj.need_sigrok()
def test_ppp_async_selfcheck_sigrok(tmp_path):
    """sigrok reads the characters of the judge's own waveforms the same."""
    for clk_hz in pj.CLOCKS:
        for group in ("edges", "random"):
            _, s, rate = traffic(group, clk_hz)
            e, end = wave(s.chars, clk_hz, rate, 2000)
            got, problems = sigrok_octets(pj.write_vcd(tmp_path / "m.vcd", clk_hz, {"tx": e}, int(end) + 3000))
            assert not problems, problems[:3]
            assert got == [c.v for c in s.chars] == [v for _, v, _ in decode_chars(e, clk_hz, end + 3000)[0]]


def test_ppp_async_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk_hz = pj.CLOCKS[0]
    tx = [b"\x00\x21"]
    s = Sender(111)
    s.good(b"\xc0\x21")
    rig = run_fw(clk_hz, tx, s, path=str(null))
    assert [(v, p) for v, p, _ in on_wire(rig)] == s.expected       # the peer did send
    with pytest.raises(AssertionError):
        check_tx(rig.edges(TXD), clk_hz, rig.cycle, tx)
    with pytest.raises(AssertionError):
        check_rx(rig, s.expected)
    with pytest.raises(AssertionError):
        check_good_pin(rig, on_wire(rig))
    case = rtl_case(fw=str(null))
    rig = run_case(case, str(null))
    with pytest.raises(AssertionError):
        case["check"](rig)


# ---------------------------------------------------------------- the RTL run

def rtl_case(clk_hz=pj.CLOCKS[0], fw=None):
    """One packet out and three frames in (good, bad FCS, good), at once. The
    check reads pads only: TXD for the packet, uo6 for the received frames
    (nobody reads the outbox in this run; what goes there fits its 16 bytes)."""
    path = fw or pj.fw_path(FW)
    try:
        pj.assemble(path, clk_hz)
        max_words = 256
    except ValueError:                                              # past word 255: tile 0 only
        max_words = 512
    payload = b"\xc0\x21\x7e\x7d\x11\xe5Keyer\xff"
    s = Sender(121)
    s.good(b"\x00\x21")
    b = bytearray(packet(b"\x80\x21"))
    b[3] ^= 0x04
    s.add(escape(b), BADFCS, flags=0)
    s.good(b"\xc0\x23", flags=0)
    edges, end = wave(s.chars, clk_hz, 1.0, RX_START * bit(clk_hz))
    n_tx = len(escape(packet(payload))) + 2
    cycles = int(max(end + (LATEST + 5) * bit(clk_hz), (n_tx * (10 + FILL) / SLOW + FIRST + 5) * bit(clk_hz)))

    def check(rig):
        frames = on_wire(rig)
        assert [(v, p) for v, p, _ in frames] == s.expected, "the judge's own peer is wrong"
        check_tx(rig.edges(TXD), clk_hz, cycles, [payload])
        check_tx_timing(rig.edges(TXD), clk_hz, cycles)
        check_good_pin(rig, frames)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(host_bytes([payload])), models=[Peer(edges)],
                cycles=cycles, pins={"txd": TXD, "rxd": RXD, "good": GOOD}, max_words=max_words, check=check)


def run_case(case, path=None):
    rig = pj.Rig(path or pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_ppp_async_selfcheck_rtl_case(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    case = rtl_case(fw=str(null))
    assert len(case["inbox"]) <= 16 and case["cycles"] < 190_000


def test_ppp_async_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = run_case(case)
    case["check"](rig)
