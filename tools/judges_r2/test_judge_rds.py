"""Hidden judge for R2-18, `rds`: an RDS (RBDS) baseband codec, both ends of
the data channel at once, at 1187.5 bit/s. Facts: facts.md (KR18.x), from
NRSC-4 (April 9, 1998). No sigrok decoder reads this line, so the decoders
here are written from the standard and work on recorded edges alone.

Directions. TX (uo5): the host gives whole groups (four 16-bit information
words); the chip sends them with checkwords and offsets, differentially and
biphase coded, with no gap. RX (ui3): the judge plays a transmitter on the
pin; the chip finds block and group synchronisation, checks every block and
reports it to the host.

The encoder of this file is the polynomial division of section 2.3; its
decoder is the parity-check matrix of figure B.3 with the syndromes of table
B.1. They share no arithmetic, and the self-checks hold both against the
standard's printed vectors.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/rds.s"
TX, RX = 21, 11                      # uo5, ui3
BIT_HZ = 1187.5                      # KR18.1
RATE_TOL = 0.125                     # KR18.1: bit/s
EDGE_NS = 0.5e9 / 57000              # half a 57 kHz subcarrier cycle, 8772 ns (TASK.md)
START_BITS = 10                      # TASK.md: the first bit starts within this of reset
LATE_BITS = 4                        # TASK.md: a record is out this long after its block
HOLD, GIVE_UP = 10, 50               # TASK.md: wrong blocks in a row
SYNC_BLOCKS = 46                     # TASK.md: 1 s, KR18.17
RTL_CLK_HZ = 1_425_000               # 1200 cycles a bit; the long tests run here too
MAX_WORDS = 512

# ------------------------------------------------------------- the code

G_POLY = 0b10110111001               # KR18.8: x10+x8+x7+x5+x4+x3+1
OFFSET = {"A": 0b0011111100, "B": 0b0110011000, "C": 0b0101101000,      # KR18.10
          "C'": 0b1101010000, "D": 0b0110110100}
SYNDROME = {0b1111011000: "A", 0b1111010100: "B", 0b1001011100: "C",    # KR18.12
            0b1111001100: "C'", 0b1001011000: "D"}
POS = {"A": 0, "B": 1, "C": 2, "C'": 2, "D": 3}
STATUS = {"A": 0, "B": 1, "C": 2, "C'": 4, "D": 3}                       # TASK.md
H = [int(r, 2) for r in """
1000000000 0100000000 0010000000 0001000000 0000100000 0000010000 0000001000
0000000100 0000000010 0000000001 1011011100 0101101110 0010110111 1010000111
1110011111 1100010011 1101010101 1101110110 0110111011 1000000001 1111011100
0111101110 0011110111 1010100111 1110001111 1100011011""".split()]       # KR18.11


def checkword(info):
    """Section 2.3: the remainder of info * x^10 divided by g(x)."""
    r = info << 10
    for i in range(25, 9, -1):
        if r >> i & 1:
            r ^= G_POLY << (i - 10)
    return r


def block(info, label):
    return info << 10 | checkword(info) ^ OFFSET[label]


def _table(rows):
    t = [0]
    for r in reversed(rows):
        t += [x ^ r for x in t]
    return t


_HI, _LO = _table(H[:13]), _table(H[13:])


def label_of(word):
    """The offset letter of a received 26-bit word (figure B.3, table B.1), or
    None when the block is wrong."""
    return SYNDROME.get(_HI[word >> 13] ^ _LO[word & 0x1FFF])


def labels(words):
    """The offset letters of a group: C' in version B (B0, bit 11 of block 2)."""
    return ["A", "B", "C'" if words[1] >> 11 & 1 else "C", "D"]


def group_bits(words):
    out = []
    for w, lb in zip(words, labels(words)):
        c = block(w, lb)
        out += [c >> i & 1 for i in range(25, -1, -1)]
    return out


def word_at(bits, p):
    v = 0
    for b in bits[p:p + 26]:
        v = v << 1 | b
    return v


def valid_positions(bits):
    """{position: letter} of every 26-bit window with a valid syndrome."""
    out, v = {}, 0
    for i, b in enumerate(bits):
        v = (v << 1 | b) & 0x3FFFFFF
        if i >= 25:
            lb = label_of(v)
            if lb:
                out[i - 25] = lb
    return out


def differential(bits, prev=0):
    """Table 1 (KR18.3)."""
    out = []
    for b in bits:
        prev ^= b
        out.append(prev)
    return out


def edges_of(symbols, clk_hz, t0_ns, rate=BIT_HZ, invert=False, jitter=None, idle=0):
    """The line's edge list for encoded bits: a 1 is high then low, a 0 low
    then high (KR18.4). `jitter` is a function giving ns to add to an edge."""
    half = 0.5e9 / rate
    cur, out = idle, [(0, idle)]
    for i, s in enumerate(symbols):
        for h in (0, 1):
            v = s ^ h ^ (1 if invert else 0)
            if v != cur:
                t = t0_ns + (2 * i + h) * half + (jitter() if jitter else 0)
                out.append((max(1, int(round(t * clk_hz / 1e9))), v))
                cur = v
    return out


# ------------------------------------------------------------- content

def rand_group(rng, version=None, pi=None):
    pi = rng.randrange(65536) if pi is None else pi
    b2 = rng.randrange(65536)
    if version is not None:
        b2 = b2 & ~0x800 | (0x800 if version == "B" else 0)
    b3 = pi if b2 & 0x800 else rng.randrange(65536)      # KR18.7: version B repeats the PI code
    return [pi, b2, b3, rng.randrange(65536)]


EDGE_GROUPS = [[0, 0, 0, 0], [0xFFFF] * 4, [0, 0x0800, 0, 0], [0xFFFF, 0xF7FF, 0xFFFF, 0xFFFF],
               [0x5555, 0x5555, 0xAAAA, 0xAAAA], [1, 0x8000, 1, 0x8000]]


def host_bytes(groups):
    return [b for g in groups for w in g for b in (w >> 8, w & 0xFF)]


# ------------------------------------------------------------- TX: the judge's decoder

class Bad(AssertionError):
    pass


def ensure(ok, msg):
    if not ok:
        raise Bad(msg)


class TxLine:
    """Data bits read from the transmitter's edges. Nothing but the edges, the
    clock and the number of bits to read goes in. .bits, .cells: [(edge
    cycle, index of the half bit it starts)], .start: the first bit's cycle."""

    def __init__(self, edges, clk_hz, t_end, need_bits):
        ensure(edges[0] == (0, 0), "TX is not low at reset")
        ensure(len(edges) > 1, "TX never moves")
        half = clk_hz / BIT_HZ / 2
        need = 2 * need_bits
        cells, marks = [], []
        times = [c for c, _ in edges[1:]] + [t_end]
        for (c, v), nxt in zip(edges[1:], times[1:]):
            marks.append((c, len(cells)))
            span = (nxt - c) / half
            left = need - len(cells)
            n = int(round(span))
            if n >= left and left <= 2 and span > left - 0.25:   # the last bit; what follows is free
                cells += [v] * left
                break
            ensure(n in (1, 2) and abs(span - n) < 0.25,
                   "TX holds level %d for %.3f half bits from cycle %d (half bit %d)" % (v, span, c, len(cells)))
            cells += [v] * n
        # A symbol is two unlike halves (KR18.4); one of the two phases fits.
        # The line is low before its first edge, so a first symbol of 0 (low,
        # high) shows its second half first.
        fits = []
        for lead in (0, 1):
            s = ([0] * lead + cells)[:need]
            bad = next((i for i in range(0, len(s) - 1, 2) if s[i] == s[i + 1]), None)
            fits.append((lead, s, bad))
        good = [f for f in fits if f[2] is None]
        ensure(good, "TX is not a biphase line: half bits %s and %s are the first equal pairs of the two phases"
               % (fits[0][2], fits[1][2]))
        ensure(len(good) == 1, "TX shows no bit clock: it never holds a level for a whole bit")
        lead, s, _ = good[0]
        ensure(len(s) >= need, "TX sent %d whole bits of the %d due" % (len(s) // 2, need_bits))
        enc = [s[i] for i in range(0, need, 2)]
        self.bits = [a ^ b for a, b in zip([0] + enc, enc)]              # table 2 (KR18.3)
        self.marks = [(c, i + lead) for c, i in marks if i + lead < need]
        (c0, i0), (c1, i1) = self.marks[0], self.marks[-1]
        self.half = (c1 - c0) / (i1 - i0)
        self.start = c0 - i0 * self.half
        self.clk_hz = clk_hz

    def rate(self):
        return self.clk_hz / self.half / 2

    def wander_ns(self):
        """The smallest w for which some even grid has every edge within +-w."""
        dev = [(i, c - self.start - i * self.half) for c, i in self.marks]

        def spread(slope):
            d = [y - slope * i for i, y in dev]
            return max(d) - min(d)
        lo, hi = -0.01 * self.half, 0.01 * self.half             # the spread is convex in the slope
        for _ in range(60):
            a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
            if spread(a) < spread(b):
                hi = b
            else:
                lo = a
        return spread((lo + hi) / 2) / 2 * 1e9 / self.clk_hz


def tx_blocks(bits):
    """[(letter or None, information word)] of a bit stream, synchronised as
    C.1.1 says (two valid offsets in sequence, n x 26 bits apart); also the
    first block's bit position."""
    ok = valid_positions(bits)
    for p in sorted(ok):
        for n in range(1, 7):
            q = ok.get(p + 26 * n)
            if q and POS[q] == (POS[ok[p]] + n) % 4:
                first = p % 26
                out = [(ok.get(k), word_at(bits, k) >> 10) for k in range(first, len(bits) - 25, 26)]
                return first, out
    raise Bad("TX: no two valid offset words in sequence in %d bits" % len(bits))


def check_tx(edges, clk_hz, t_end, groups, need_bits=None):
    """The whole of TX's rules on a recording: content, start, rate, edges."""
    sent = [b for g in groups for b in group_bits(g)]
    need = len(sent) if need_bits is None else need_bits
    line = TxLine(edges, clk_hz, t_end, need)
    first, got = tx_blocks(line.bits)
    want = [(lb, w) for g in groups for lb, w in zip(labels(g), g)][:need // 26]
    ensure(first == 0, "TX: the first block starts at bit %d of the stream, not 0" % first)
    ensure(got == want, "TX: sent %s, the line reads %s" % (_show(want), _show(got)))
    ensure(line.bits == sent[:need], "TX: bits after the last whole block differ")
    bit = clk_hz / BIT_HZ
    ensure(line.start <= START_BITS * bit, "TX: the first bit starts %.1f bits after reset" % (line.start / bit))
    ensure(abs(line.rate() - BIT_HZ) <= RATE_TOL, "TX: %.4f bit/s, allowed 1187.5 +- 0.125" % line.rate())
    ensure(line.wander_ns() <= EDGE_NS, "TX: edges lie +-%.0f ns round the best even grid, allowed 8772" % line.wander_ns())
    return line


def _show(blocks):
    return " ".join("%s:%04X" % (lb or "??", w) for lb, w in blocks)


# ------------------------------------------------------------- RX: the judge's transmitter

class Stream:
    """An RDS signal for the RX pin. `data` is what the station sends; the
    line may be damaged (`flip`: symbols inverted on the wire, `reverse`:
    symbols from which on the whole line is inverted). Blocks are lists
    [first bit, information word, letter, right]."""

    def __init__(self, lead, groups, cut=None, tail=8, rng=None):
        rng = rng or random.Random(0)
        self.lead = len(lead)
        data = list(lead)
        self.blocks = []
        for g in groups:
            for i, (w, lb) in enumerate(zip(g, labels(g))):
                self.blocks.append([len(data) + 26 * i, w, lb, True])
            data += group_bits(g)
        extra = group_bits(rand_group(rng))[:tail]               # the station goes on
        data += extra
        self.cut_at = None
        if cut:                                                  # (block, bit in it, bits lost (<0: added))
            b, at, k = cut
            p = self.blocks[b][0] + at
            data = data[:p] + (data[p + k:] if k > 0 else [rng.randrange(2) for _ in range(-k)] + data[p:])
            self.blocks = [[q if q < p else q - k, w, lb, r] for q, w, lb, r in self.blocks if q + 26 <= p or q > p]
            self.cut_at = p
        self.data = data
        self.symbols = differential(data)

    def damage(self, flip=(), reverse=()):
        for k in flip:
            self.symbols[k] ^= 1
        for k in reverse:
            self.symbols[k:] = [s ^ 1 for s in self.symbols[k:]]
        got = [a ^ b for a, b in zip([0] + self.symbols, self.symbols)]
        self.data = got
        for b in self.blocks:
            v = word_at(got, b[0])
            lb = label_of(v)
            right = lb is not None and POS[lb] == POS[b[2]]
            assert not right or (lb == b[2] and v >> 10 == b[1]), "a test error the code cannot see: choose another"
            b[3] = right
        return self

    def false_sync(self):
        """Whether two valid offsets in sequence, n = 1 to 6 blocks apart, occur
        that are not two blocks of the signal (a receiver could lock there)."""
        true = {b[0] for b in self.blocks if b[3]}
        ok = valid_positions([0] * 26 + self.data)
        for p, a in ok.items():
            for n in range(1, 7):
                q = ok.get(p + 26 * n)
                if q and POS[q] == (POS[a] + n) % 4 and not (p - 26 in true and p - 26 + 26 * n in true):
                    return True
        return False

    def quiet(self):
        """No false valid syndrome before the end of the second whole block,
        also for a receiver whose register starts empty (or at ones) and that
        misses up to 6 bits."""
        end = self.blocks[1][0] + 26
        true = {self.blocks[0][0], self.blocks[1][0]}
        for miss in range(7):
            for fill in (0, 1):
                for first in (0, 1):
                    d = [fill] * 26 + [first] + self.data[miss + 1:end]
                    if any(p - 26 + miss not in true for p in valid_positions(d)):
                        return False
        return True

    def ghosts(self):
        """Whether a receiver that keeps the old block clock after a cut would
        see a right block there."""
        b0 = self.blocks[0][0]
        p, n = b0, 0
        ok = valid_positions(self.data)
        while p + 26 <= len(self.data):
            if p + 26 > self.cut_at and p in ok and POS[ok[p]] == n % 4:
                return True
            p, n = p + 26, n + 1
        return False

    def line(self, clk_hz, t0_ns, rate=BIT_HZ, invert=False, jitter_seed=None):
        self.clk_hz, self.t0, self.rate = clk_hz, t0_ns, rate
        jit = None
        if jitter_seed is not None:
            r = random.Random(jitter_seed)
            jit = lambda: r.uniform(-EDGE_NS, EDGE_NS)                # noqa: E731
        self.edges = edges_of(self.symbols, clk_hz, t0_ns, rate, invert, jit)
        return self

    def cycle_of(self, bit):
        """The cycle at which a bit of the stream starts."""
        return (self.t0 + bit * 1e9 / self.rate) * self.clk_hz / 1e9

    def end_cycle(self):
        return int(self.cycle_of(len(self.data)))

    def model(self):
        """A line model on the Rig's interface (also the RTL bench's)."""
        ed, st = self.edges, {"i": 0}

        def drive(rig):
            i = st["i"]
            if i < len(ed) and ed[i][0] <= rig.cycle:
                rig.set_ext(RX, ed[i][1])
                st["i"] = i + 1
        return drive


def lead_bits(rng, n):
    """The end of a block the receiver came too late for: a 1 among its first four bits."""
    while True:
        b = [rng.randrange(2) for _ in range(n)]
        if any(b[:4]):
            return b


def pick(make, *conds):
    """The first of make(0), make(1), ... that meets the conditions (they keep
    out accidents of random data, which are rare; TASK.md states them)."""
    for s in range(5000):
        x = make(s)
        if not x.false_sync() and all(c(x) for c in conds):
            return x
    raise AssertionError("no stream found")


# ------------------------------------------------------------- RX: the records

def parse_records(data):
    """[(status, word or None, index of the record's last byte)]."""
    out, i = [], 0
    while i < len(data):
        s = data[i]
        if s in (0x80, 0x81, 0x82, 0x83):
            out.append((s, None, i))
            i += 1
        else:
            ensure(s <= 4, "outbox byte %d is 0x%02X, not a status byte (records so far %s)" % (i, s, _recs(out)))
            ensure(i + 2 < len(data), "the last record is cut short: %s" % bytes(data[i:]).hex())
            out.append((s, data[i + 1] << 8 | data[i + 2], i + 2))
            i += 3
    return out


def _recs(r):
    return " ".join("%02X" % x[0] + (":%04X" % x[1] if x[1] is not None else "") for x in r)


def expected(blocks):
    return [(STATUS[lb], w) if right else (0x80 | POS[lb], None) for _, w, lb, right in blocks]


def pick_outbox(out):
    ensure(not (out[0] and out[1]), "records in both outboxes")
    return 0 if out[0] else 1


def check_rx(stream, data, at=None, first_by=SYNC_BLOCKS):
    """The records of one run. `data`: the outbox; `at`: each byte's cycle."""
    recs = parse_records(list(data))
    got = [r[:2] for r in recs]
    ensure(got, "no record from the receiver")
    ensure(got[0][1] is not None, "the first record after finding sync is a wrong block (%s)" % _recs(recs[:3]))
    cut = stream.cut_at
    if cut is None:
        old, new, nbad, tail = [], stream.blocks, 0, got
        base = 0
    else:
        old = [b for b in stream.blocks if b[0] < cut]
        new = [b for b in stream.blocks if b[0] >= cut]
        # the records of the old alignment, then wrong ones, then the new
        k = next((i for i, r in enumerate(got) if r[1] is None), None)
        ensure(k is not None, "no wrong block reported although the block clock slipped")
        _match(old, got[:k], 1, "before the slip", first_by, whole=True)
        nbad = next((i for i, r in enumerate(got[k:]) if r[1] is not None), len(got) - k)
        first = len(old) % 4
        ensure(got[k:k + nbad] == [(0x80 | (first + i) % 4, None) for i in range(nbad)],
               "the wrong blocks after the slip are not numbered in order: %s" % _recs(recs[k:k + nbad]))
        ensure(nbad <= GIVE_UP, "%d wrong blocks in a row and sync not given up" % nbad)
        tail = got[k + nbad:]
        base = k + nbad
        ensure(tail, "sync not found again after the slip (%d wrong blocks reported)" % nbad)
        lost = stream.blocks[0][0] + 26 * (len(old) + nbad)      # the bit at which the last wrong one ended
        first_by = sum(1 for b in new if b[0] + 26 <= lost) + SYNC_BLOCKS
    s = _match(new, tail, 1, "", first_by, whole=True)
    if at is not None:
        bit = stream.clk_hz / stream.rate
        for i, b in enumerate(new[s:]):
            due = stream.cycle_of(b[0] + 26) + LATE_BITS * bit
            t = at[recs[base + i][2]]
            ensure(t <= due, "the record of the block at bit %d is %.1f bits late" % (b[0], (t - due) / bit))
    return s, nbad


def _match(blocks, got, lo, where, first_by, whole):
    """The records are the blocks from some s on, every one to the last."""
    want = expected(blocks)
    s = len(want) - len(got)
    ensure(0 <= s and got == want[max(s, 0):],
           "records %s: got %s, due (from some block on, without a gap) %s"
           % (where, _short(got), _short(want)))
    ensure(s >= lo, "a record of whole block %d: no two offsets had been seen" % (s + 1))
    ensure(s < first_by, "the first record is whole block %d, due by block %d" % (s + 1, first_by))
    return s


def _short(r):
    t = ["%02X" % a + (":%04X" % b if b is not None else "") for a, b in r]
    return " ".join(t if len(t) < 40 else t[:20] + ["..."] + t[-18:])


# ------------------------------------------------------------- the runs

def run(clk_hz, groups, stream=None, path=None, bits=None):
    """Both directions at once: to the end of the stream and of TX."""
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    rig.send(host_bytes(groups))
    bit = clk_hz / BIT_HZ
    n = bits if bits is not None else int((START_BITS + 104 * len(groups) + 2) * bit)
    if stream:
        rig.add(stream.model())
        n = max(n, stream.end_cycle())
    rig.run(cycles=n)
    return rig


def whole_bits(rig_cycle, clk_hz, groups):
    """TX bits a firmware must have sent by a cycle, starting as late as allowed."""
    return min(104 * len(groups), int(rig_cycle * BIT_HZ / clk_hz - START_BITS - 1))


def judge(rig, groups, stream, first_by=SYNC_BLOCKS):
    line = check_tx(rig.edges(TX), rig.clk_hz, rig.cycle, groups, whole_bits(rig.cycle, rig.clk_hz, groups))
    t = pick_outbox(rig.out)
    if stream is None:
        ensure(not rig.out[t], "records with no signal on RX: %s" % bytes(rig.out[t]).hex())
        return line
    check_rx(stream, rig.out[t], rig.out_at[t], first_by)
    return line


def short_stream(seed, clk_hz, groups=1, lead=12, t0_bits=2.3, **line):
    """Four whole blocks after 12 bits, with no accident: the third is the
    latest that may come first."""
    def make(s):
        rng = random.Random("rds-short-%d-%d" % (seed, s))
        return Stream(lead_bits(rng, lead), [rand_group(rng, "AB"[(seed + i) % 2]) for i in range(groups)], rng=rng)
    st = pick(make, Stream.quiet)
    return st.line(clk_hz, t0_bits * 1e9 / BIT_HZ, **line)


VARIANTS = [dict(rate=BIT_HZ - RATE_TOL, invert=False, jitter_seed=1), dict(rate=BIT_HZ + RATE_TOL, invert=True, jitter_seed=2),
            dict(rate=BIT_HZ, invert=True), dict(rate=BIT_HZ + RATE_TOL, invert=False, jitter_seed=4)]


def tx_groups(seed, n):
    rng = random.Random("rds-tx-%d" % seed)
    return [rand_group(rng, "AB"[(seed + i + 1) % 2]) for i in range(n)]


def long_case(seed, clk_hz=RTL_CLK_HZ):
    """Sixteen groups each way, the edge cases among them; the stream starts
    anywhere in a block."""
    def make(s):
        rng = random.Random("rds-long-%d-%d" % (seed, s))
        gs = [rand_group(rng) for _ in range(16)]
        for i, g in enumerate(EDGE_GROUPS):
            gs[3 + 2 * i] = list(g)
        return Stream(lead_bits(rng, rng.randrange(12, 26)), gs, rng=rng)
    st = pick(make).line(clk_hz, (1 + 1.37 * seed) * 1e9 / BIT_HZ, **VARIANTS[seed])
    rng = random.Random("rds-longtx-%d" % seed)
    groups = EDGE_GROUPS[seed:] + EDGE_GROUPS[:seed] + [rand_group(rng) for _ in range(10)]
    rng.shuffle(groups)
    return groups, st


# --- streams with errors

def _some(rng, blocks, n):
    return sorted(rng.sample(range(4, blocks - 2), n))


def damaged(kind, s):
    rng = random.Random("rds-err-%s-%d" % (kind, s))
    lead = lead_bits(rng, rng.randrange(12, 26))
    if kind == "thirds":                # only every third block is right, for the whole run
        st = Stream(lead, [rand_group(rng) for _ in range(15)], rng=rng)
        flips = [b[0] + rng.randrange(1, 25) for i, b in enumerate(st.blocks) if i % 3]
        return st.damage(flip=flips)
    if kind.startswith("slip"):
        k = {"slip_lose1": 1, "slip_add1": -1, "slip_lose11": 11}[kind]
        return Stream(lead, [rand_group(rng) for _ in range(28)], cut=(9, rng.randrange(3, 14), k), rng=rng)
    st = Stream(lead, [rand_group(rng) for _ in range(12)], rng=rng)
    pos = [b[0] for b in st.blocks]
    if kind == "symbol":                # one wrong symbol: two wrong data bits; one falls on a block's last bit
        hit = _some(rng, 48, 9)
        return st.damage(flip=[pos[b] + (25 if i == 4 else rng.randrange(25)) for i, b in enumerate(hit)])
    if kind == "reversal":              # the line turns over: one wrong data bit each time
        return st.damage(reverse=[pos[b] + rng.randrange(26) for b in _some(rng, 48, 9)])
    if kind == "burst":                 # 2 to 24 symbols from anywhere in a block
        flips = set()
        for b in _some(rng, 48, 7):
            n = rng.choice([2, 3, 5, 8, 9, 16, 24])
            a = rng.randrange(0, 26 - n)
            flips |= {pos[b] + a, pos[b] + a + n - 1} | {pos[b] + a + i for i in range(n) if rng.randrange(2)}
        return st.damage(flip=sorted(flips))
    if kind == "ten":                   # HOLD wrong blocks in a row, and sync must hold
        return st.damage(flip=[pos[20 + i] + rng.randrange(1, 25) for i in range(HOLD)])
    raise ValueError(kind)


KINDS = ["symbol", "reversal", "burst", "ten", "thirds", "slip_lose1", "slip_add1", "slip_lose11"]


def error_stream(kind, clk_hz=RTL_CLK_HZ):
    conds = [lambda x: all(b[3] for b in x.blocks[:4])] if kind != "thirds" else \
            [lambda x: [b[3] for b in x.blocks] == [i % 3 == 0 for i in range(len(x.blocks))]]
    if kind == "ten":
        conds.append(lambda x: sum(not b[3] for b in x.blocks) == HOLD)
    elif kind in ("symbol", "reversal", "burst"):
        conds.append(lambda x: sum(not b[3] for b in x.blocks) >= 7)
    elif kind.startswith("slip"):
        conds.append(lambda x: not x.ghosts())
    v = VARIANTS[KINDS.index(kind) % 4]
    return pick(lambda s: damaged(kind, s), *conds).line(clk_hz, 2.6e9 / BIT_HZ, **v)


# ------------------------------------------------------------- firmware tests

def fw():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "the firmware %s does not exist" % p
    return p


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rds_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    for word in ("LATE", "UNBOUNDED", "LIMIT"):
        lines = [ln for ln in report.splitlines() if ln.split()[:1] == [word]]    # waived ones too
        assert not lines, lines[:5]


@pytest.mark.parametrize("seed", (0, 1))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rds_decodes(clk_hz, seed):
    """A group and more each way at the full clock, both at once."""
    fw()
    st = short_stream(10 + seed + clk_hz // 10_000_000, clk_hz, **VARIANTS[seed])
    groups = tx_groups(seed + clk_hz // 10_000_000, 2)
    judge(run(clk_hz, groups, st, bits=st.end_cycle()), groups, st, first_by=3)


@pytest.mark.parametrize("seed", range(4))
def test_rds_decodes_long(seed):
    """Sixteen groups each way, both at once, at the low clock."""
    fw()
    groups, st = long_case(seed)
    judge(run(RTL_CLK_HZ, groups, st), groups, st)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_rds_timing(clk_hz):
    """Rate, edges and start of TX, and no record while RX is silent."""
    fw()
    groups = tx_groups(7, 20 if clk_hz == RTL_CLK_HZ else 1)
    line = judge(run(clk_hz, groups), groups, None)
    assert abs(line.rate() - BIT_HZ) <= RATE_TOL and line.wander_ns() <= EDGE_NS


@pytest.mark.parametrize("kind", KINDS)
def test_rds_errors(kind):
    fw()
    st = error_stream(kind)
    groups = tx_groups(20 + KINDS.index(kind), 6)
    judge(run(RTL_CLK_HZ, groups, st), groups, st)


# ------------------------------------------------------------- broken copies

def _snap(line, i):
    """The cycle at which half bit i of a recording starts: its own edge if
    it has one there, else the even grid."""
    for c, k in line.marks:
        if k == i:
            return c
    return int(round(line.start + i * line.half))


def tx_broken(edges, line, t_end):
    """{name: edited copy}, each placed from the recording's own edges."""
    out = {}
    clk = line.clk_hz
    for b in range(4):                                         # one symbol turned over in each block
        k = 26 * b + 5 + 3 * b
        out["symbol of block %d" % (b + 1)] = pj.invert(edges, _snap(line, 2 * k), _snap(line, 2 * k + 2))
    e = edges                                                  # C sent as C', or C' as C
    diff = OFFSET["C"] ^ OFFSET["C'"]
    for i in range(10):
        if diff >> (9 - i) & 1:
            e = pj.invert(e, _snap(line, 2 * (26 * 2 + 16 + i)), t_end)
    out["C for C'"] = e
    bit = int(round(2 * line.half))
    cut = _snap(line, 2 * 52)                                  # a pause of one bit between blocks 2 and 3
    out["gap"] = [(c, v) if c < cut else (c + bit, v) for c, v in edges]
    for name, want in (("slow", BIT_HZ - 1.2 * RATE_TOL), ("fast", BIT_HZ + 1.2 * RATE_TOL)):
        k = line.rate() / want                                 # the same signal at a rate past the limit
        out[name] = [(int(round(c * k)), v) for c, v in edges]
    n = len(line.marks) // 2                                   # one edge past the limit, either way
    dev = [c - line.start - i * line.half for c, i in line.marks]
    rest = dev[:n] + dev[n + 1:]
    lim = 2 * EDGE_NS * clk / 1e9 * 1.05 + 2                   # past every edge on both sides, so past any grid
    c, i = line.marks[n]
    for name, to in (("edge late", max(rest) + lim), ("edge early", min(rest) - lim)):
        at = int(round(line.start + i * line.half + to))
        out[name] = [(at, v) if cc == c else (cc, v) for cc, v in edges]
    return out


CONTENT = ("symbol", "C for", "gap")


def assert_broken_tx(edges, clk, t_end, groups, need):
    line = check_tx(edges, clk, t_end, groups, need)
    for name, e in tx_broken(edges, line, t_end).items():
        with pytest.raises(Bad):
            check_tx(e, clk, max(t_end, e[-1][0] + 1) if name in ("gap", "slow") else t_end, groups, need)
        if name.startswith(CONTENT):                           # wrong content, whatever the timing rules say
            try:
                bits = TxLine(e, clk, t_end, need - 2).bits
            except Bad:
                continue
            assert bits != line.bits[:need - 2], name


def rx_broken(data):
    """Edited copies of a run's records."""
    recs = parse_records(list(data))
    d = list(data)
    out = {"bit of a word": [b ^ (1 if i == recs[-1][2] else 0) for i, b in enumerate(d)],
           "a byte short": d[:-1], "last record missing": d[:recs[-2][2] + 1],
           "a record twice": d + d[recs[-2][2] + 1:]}
    k = next(i for i, r in enumerate(recs) if r[0] in (2, 4) and i > 0)
    at = recs[k][2] - 2
    out["C and C' mixed up"] = d[:at] + [d[at] ^ 6] + d[at + 1:]
    out["a middle record missing"] = d[:recs[1][2] + 1] + d[recs[2][2] + 1:] if len(recs) > 3 else d[1:]
    out["block called wrong"] = d[:at] + [0x82] + d[at + 3:]
    return out


def assert_broken_rx(stream, data, at, first_by):
    check_rx(stream, data, at, first_by)
    for name, d in rx_broken(data).items():
        with pytest.raises(Bad):
            check_rx(stream, d, None, first_by)


def test_rds_broken():
    fw()
    st = short_stream(3, RTL_CLK_HZ, groups=3, **VARIANTS[1])
    groups = tx_groups(3, 3)
    rig = run(RTL_CLK_HZ, groups, st)
    judge(rig, groups, st, first_by=3)
    assert_broken_tx(rig.edges(TX), RTL_CLK_HZ, rig.cycle, groups, 312)
    t = pick_outbox(rig.out)
    assert_broken_rx(st, rig.out[t], rig.out_at[t], 3)


# ------------------------------------------------------------- self-checks

G_ROWS = """0001110111 1011100111 1110101111 1100001011 1101011001 1101110000 0110111000 0011011100
0001101110 0000110111 1011000111 1110111111 1100000011 1101011101 1101110010 0110111001""".split()


def test_rds_selfcheck_vectors():
    """Every worked example the standard prints for the code (annexes B, C)."""
    assert checkword(1) == 0b0110111001                        # KR18.13
    assert block(1, "B") == int("00000000000000010000100001", 2)
    assert checkword(0xFFFF) == 0b0011001101
    assert block(0xFFFF, "B") == int("11111111111111110101010101", 2)
    # figure B.1's rows, first row m15
    assert [checkword(0x8000 >> i) for i in range(16)] == [int(r, 2) for r in G_ROWS]
    # figure B.3 with table B.1; the printed example is offset A alone
    for syn, lb in SYNDROME.items():
        assert _HI[OFFSET[lb] >> 13] ^ _LO[OFFSET[lb]] == syn
    # table C.1: the other circuit's syndromes, x^10 d(x) mod g(x)
    c1 = {"A": "0101111111", "B": "0000001110", "C": "0100101111", "C'": "1011101100", "D": "1010010111"}
    for lb, s in c1.items():
        assert checkword(OFFSET[lb]) == int(s, 2), lb
    # encoder against decoder, and 2.3's claims: single, double, bursts to 10
    rng = random.Random(5)
    for lb in OFFSET:
        w = rng.randrange(65536)
        c = block(w, lb)
        assert label_of(c) == lb
        for i in range(26):
            for j in range(i + 1):
                e = 1 << i | 1 << j
                assert label_of(c ^ e) != lb
        for n in range(1, 11):
            for a in range(27 - n):
                assert label_of(c ^ ((1 | 1 << (n - 1) | rng.randrange(1 << n)) << a)) != lb
    # tables 1 and 2, all four rows each
    assert [differential([b], p)[0] for p, b in ((0, 0), (0, 1), (1, 0), (1, 1))] == [0, 1, 1, 0]
    # a symbol: a 1 is + then -, a 0 is - then + (equations 1 and 2, figure 6)
    bit = 1e9 / BIT_HZ
    assert edges_of([1], 1_187_500, 2 * bit) == [(0, 0), (2000, 1), (2500, 0)]
    assert edges_of([0], 1_187_500, 2 * bit) == [(0, 0), (2500, 1)]


def tx_device(groups, clk, start_bits=1.0, rate=BIT_HZ, jitter_ns=0.0, after="hold", seed=1, bits=None):
    """A transmitter in Python: (edges, end of the recording)."""
    r = random.Random(seed)
    data = bits if bits is not None else [b for g in groups for b in group_bits(g)]
    sym = differential(data)
    need = len(sym)
    if after == "repeat":
        sym = sym + [r.randrange(2) for _ in range(20)]
    e = edges_of(sym, clk, start_bits * 1e9 / BIT_HZ, rate, jitter=lambda: r.choice((-1, 1)) * jitter_ns)
    end = int((start_bits + need + 6) * clk / BIT_HZ * BIT_HZ / rate)
    if after == "low" and e[-1][1]:
        e.append((int(round((start_bits / BIT_HZ + need / rate) * clk)), 0))
    return e, end


def rx_device(stream, give_up=43, latency=1.0, window=6, keep="first", miss=0, first_after=0):
    """A receiver in Python, written from annex C, working on the edges of the
    RX line: (outbox bytes, their cycles). Bit clock from the whole-bit
    intervals, then the search, then the block clock."""
    clk, half = stream.clk_hz, stream.clk_hz / BIT_HZ / 2
    ed = stream.edges[1:]
    cells, times = [], []
    for (c, v), nx in zip(ed, ed[1:] + [(stream.end_cycle(), 0)]):
        n = max(1, int(round((nx[0] - c) / half)))
        cells += [v] * n
        times += [c + i * half for i in range(n)]
    phase = next(p for p in (0, 1) if all(cells[i] != cells[i + 1] for i in range(p, len(cells) - 1, 2)))
    enc = [(cells[i], times[i] + 2 * half) for i in range(phase, len(cells) - 1, 2)]
    bits = [(a[0] ^ b[0], b[1]) for a, b in zip(enc, enc[1:])][miss:]
    out, at = [], []

    def push(bs, t):
        out.extend(bs)
        at.extend([int(t + latency * 2 * half)] * len(bs))
    v, seen, sync, cand, bad, drop = 0, 0, None, None, 0, first_after
    for b, t in bits:
        v, seen = (v << 1 | b) & 0x3FFFFFF, seen + 1
        lb = label_of(v) if seen >= 26 else None
        if sync is not None:                                    # (bits to the next block end, its place)
            left, pos = sync
            left -= 1
            if left:
                sync = (left, pos)
                continue
            right = lb is not None and POS[lb] == pos
            bad = 0 if right else bad + 1
            if drop and right:
                drop -= 1
            else:
                push([STATUS[lb], v >> 18, v >> 10 & 0xFF] if right else [0x80 | pos], t)
            sync = (26, (pos + 1) % 4)
            if bad >= give_up:
                sync, cand, bad = None, None, 0
            continue
        hit = False
        if cand is not None:
            pos, age = cand[0], cand[1] + 1
            cand = (pos, age)
            if age % 26 == 0:
                n = age // 26
                if lb and POS[lb] == (pos + n) % 4:
                    push([STATUS[lb], v >> 18, v >> 10 & 0xFF], t) if not drop else None
                    drop = max(0, drop - 1)
                    sync, cand, bad, hit = (26, (POS[lb] + 1) % 4), None, 0, True
                elif n >= window:
                    cand = None
        if not hit and lb and (cand is None or keep == "newest"):
            cand = (POS[lb], 0)
    return out, at


def all_streams():
    for i in range(4):
        yield "short%d" % i, short_stream(10 + i, RTL_CLK_HZ, **VARIANTS[i]), 3
    for i in range(4):
        yield "long%d" % i, long_case(i)[1], SYNC_BLOCKS
    for k in KINDS:
        yield k, error_stream(k), SYNC_BLOCKS


def test_rds_selfcheck_model_tx():
    """Right transmitters at both ends and in the middle of every limit pass;
    every broken copy of each is caught."""
    j = EDGE_NS * 0.97
    for clk in (RTL_CLK_HZ,) + pj.CLOCKS:
        groups = tx_groups(clk % 97, 3)
        for start in (0.01, 1.0, 9.9):
            for rate in (BIT_HZ - 0.96 * RATE_TOL, BIT_HZ, BIT_HZ + 0.96 * RATE_TOL):
                for jit in (0, j / 2, j):
                    # the first and last edge carry the measured rate, and
                    # jitter moves them: a device at the rate limit has none
                    if jit and rate != BIT_HZ:
                        continue
                    for after in ("hold", "low", "repeat"):
                        e, end = tx_device(groups, clk, start, rate, jit, after)
                        assert_broken_tx(e, clk, end, groups, 312)
    # and at the edge limit itself, on a middle edge
    groups = tx_groups(1, 3)
    e, end = tx_device(groups, 60_000_000)
    m = len(e) // 2
    for f, ok in ((1.9, True), (-1.9, True), (2.1, False), (-2.1, False)):
        x = [(c + (int(f * EDGE_NS * 0.06) if i == m else 0), v) for i, (c, v) in enumerate(e)]
        if ok:
            check_tx(x, 60_000_000, end, groups)
        else:
            with pytest.raises(Bad):
                check_tx(x, 60_000_000, end, groups)
    # wrong transmitters
    good = [b for g in groups for b in group_bits(g)]
    wrong = {
        "late start": dict(start_bits=10.2), "slow": dict(rate=BIT_HZ - 1.1 * RATE_TOL), "fast": dict(rate=BIT_HZ + 1.1 * RATE_TOL),
        "inverted data": dict(bits=[b ^ 1 for b in good]),
        "no differential coding": dict(bits=[a ^ b for a, b in zip([0] + good, good)]),
        "no offsets": dict(bits=[b for g in groups for w in g for c in [w << 10 | checkword(w)] for b in _bits(c, 26)]),
        "always C": dict(bits=[b for g in groups for w, l in zip(g, "ABCD") for b in _bits(block(w, l), 26)]),
        "LSB first": dict(bits=[b for g in groups for w, l in zip(g, labels(g)) for b in _bits(block(w, l), 26)[::-1]]),
        "a group short": dict(bits=good[:208]), "a bit before": dict(bits=[0] + good), "groups swapped": dict(bits=good[104:] + good[:104])}
    for name, kw in wrong.items():
        e, end = tx_device(groups, RTL_CLK_HZ, **kw)
        with pytest.raises(Bad):
            check_tx(e, RTL_CLK_HZ, end, groups)
    e, end = tx_device(groups, RTL_CLK_HZ)
    with pytest.raises(Bad):                                    # the whole line inverted
        check_tx([(0, 0)] + [(c, v ^ 1) for c, v in e[1:]], RTL_CLK_HZ, end, groups)


class Pads:
    """What judge() reads of a run, filled by the Python codec."""

    def __init__(self, clk_hz, groups, stream, end, rx=None, **tx):
        self.clk_hz, self.cycle = clk_hz, int(end)
        self.tx = [x for x in tx_device(groups, clk_hz, **tx)[0] if x[0] < end]
        data, at = rx_device(stream, **(rx or {})) if stream else ([], [])
        n = sum(1 for t in at if t < end)
        self.out, self.out_at = {0: [], 1: data[:n]}, {0: [], 1: at[:n]}

    def edges(self, pin):
        assert pin == TX
        return self.tx


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_rds_selfcheck_whole_runs(clk_hz):
    """Every firmware test's own run length and content, on the Python codec
    at its slowest and quickest."""
    bit = clk_hz / BIT_HZ
    slow = dict(start_bits=9.95, rx=dict(latency=LATE_BITS - 0.1, give_up=GIVE_UP))
    quick = dict(start_bits=0.05, rx=dict(latency=0.02, give_up=HOLD + 1))
    runs = []
    if clk_hz == RTL_CLK_HZ:
        runs += [long_case(s) + (SYNC_BLOCKS,) for s in range(4)]
        runs += [(tx_groups(20 + i, 6), error_stream(k), SYNC_BLOCKS) for i, k in enumerate(KINDS)]
        runs += [(tx_groups(7, 20), None, 0), (tx_groups(3, 3), short_stream(3, clk_hz, groups=3, **VARIANTS[1]), 3)]
    else:
        for s in (0, 1):
            runs.append((tx_groups(s + clk_hz // 10_000_000, 2),
                         short_stream(10 + s + clk_hz // 10_000_000, clk_hz, **VARIANTS[s]), 3))
        runs.append((tx_groups(7, 1), None, 0))
    for groups, st, first_by in runs:
        end = int((START_BITS + 104 * len(groups) + 2) * bit)
        if st:
            end = max(end, st.end_cycle()) if clk_hz == RTL_CLK_HZ else st.end_cycle()
        for kw in (slow, quick):
            judge(Pads(clk_hz, groups, st, end, **kw), groups, st, first_by)


def _bits(v, n):
    return [v >> i & 1 for i in range(n - 1, -1, -1)]


def test_rds_selfcheck_model_rx():
    """Right receivers at both ends of every limit pass every stream; wrong
    ones fail where they must; broken copies of the records fail."""
    right = [dict(give_up=g, latency=l, keep=k, miss=m)
             for g in (HOLD + 1, 30, GIVE_UP) for l in (0.02, 2, LATE_BITS - 0.1) for k in ("first", "newest") for m in (0, 4)]
    streams = list(all_streams())
    for name, st, first_by in streams:
        for kw in right:
            data, at = rx_device(st, **kw)
            try:
                check_rx(st, data, at, first_by)
            except Bad as x:
                raise AssertionError("%s, %s: %s" % (name, kw, x))
        if st.cut_at is None and name not in ("thirds",):
            assert_broken_rx(st, data, at, first_by)
    by = {n: (st, f) for n, st, f in streams}

    def fails(name, edit=None, **kw):
        st, f = by[name]
        data, at = rx_device(st, **kw)
        if edit:
            data, at = edit(data, at)
        with pytest.raises(Bad):
            check_rx(st, data, at, f)
    fails("ten", give_up=HOLD)                                  # lets go too early
    for k in KINDS[5:]:
        fails(k, give_up=GIVE_UP + 1)                           # holds on too long
        fails(k, give_up=10 ** 6)
    fails("thirds", window=2)                                   # looks only at neighbouring blocks
    fails("thirds", window=1)
    fails("short0", latency=LATE_BITS + 0.2)
    fails("short1", first_after=2)                              # starts a block too late

    def blind(data, at):                                        # never calls a block wrong
        return [b & 3 if b >= 0x80 else b for b in data], at
    for k in KINDS[:5]:
        fails(k, edit=blind)


def test_rds_selfcheck_streams():
    """What TASK.md says of the streams is true of them."""
    for name, st, first_by in all_streams():
        assert any(st.data[:4]) and 12 <= st.lead <= 25, name
        assert not st.false_sync(), name
        if first_by == 3:
            assert st.quiet() and all(b[3] for b in st.blocks), name
        run_ = longest = 0
        for b in st.blocks:
            run_ = 0 if b[3] else run_ + 1
            longest = max(longest, run_)
        assert longest <= HOLD, name
        # table 2 on the edges alone gives the stream back, whichever way up
        line = [(c, v) for c, v in st.edges]
        gaps = [b[0] - a[0] for a, b in zip(line[1:], line[2:])]
        half = RTL_CLK_HZ / BIT_HZ / 2
        assert all(abs(g / half - round(g / half)) < 0.06 and round(g / half) in (1, 2) for g in gaps), name
        assert st.end_cycle() < 4_000_000, name


def test_rds_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    st = short_stream(3, RTL_CLK_HZ)
    groups = tx_groups(3, 1)
    rig = run(RTL_CLK_HZ, groups, st, path=str(null))
    with pytest.raises(Bad):
        check_tx(rig.edges(TX), RTL_CLK_HZ, rig.cycle, groups)
    with pytest.raises(Bad):
        check_rx(st, rig.out[pick_outbox(rig.out)])
    with pytest.raises(Bad):
        judge(rig, groups, None)


# ------------------------------------------------------------- the RTL case

def rtl_case(clk_hz=60_000_000):
    """One group and the first bits of a second on TX; one group on RX, of
    which the third and fourth blocks at least must be reported."""
    groups = tx_groups(40, 2)
    st = short_stream(41, clk_hz, t0_bits=1.5, rate=BIT_HZ, invert=True)
    cycles = st.end_cycle() + 3000

    def check(rig):
        n = whole_bits(cycles, clk_hz, groups)
        assert n >= 104
        check_tx(rig.edges(TX), clk_hz, cycles, groups, n)
        check_rx(st, rig.out[pick_outbox(rig.out)], None, 3)

    try:                                                       # 256 words run on any tile, more on tile 0
        words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)[0]
        big = max((i for i, w in enumerate(words) if w), default=0) > 255
    except OSError:
        big = True
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=host_bytes(groups), models=[st.model()], cycles=cycles,
                pins={"tx": TX, "rx": RX}, max_words=512 if big else 256, drain=True, check=check)


def run_case(case, path):
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_rds_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 170_000
    case["check"](run_case(case, fw()))


def test_rds_selfcheck_rtl_case(tmp_path):
    """The case's check passes a right codec's pads and records, and fails halt."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    case = rtl_case(RTL_CLK_HZ)
    rig = run_case(case, str(null))
    with pytest.raises(Bad):
        case["check"](rig)
    st = short_stream(41, RTL_CLK_HZ, t0_bits=1.5, rate=BIT_HZ, invert=True)
    seen = rig.edges(RX)                                        # the line the chip saw is the stream's
    assert [v for _, v in seen] == [v for _, v in st.edges]
    assert all(abs(a - b) <= 1 for (a, _), (b, _) in zip(seen, st.edges))

    class Fake:
        clk_hz = RTL_CLK_HZ
        out = {0: [], 1: rx_device(st, latency=LATE_BITS)[0]}

        def edges(self, pin):
            return tx_device(tx_groups(40, 2), RTL_CLK_HZ, start_bits=9.9)[0]
    case["check"](Fake())
