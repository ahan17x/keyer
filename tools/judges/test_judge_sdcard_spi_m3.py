"""Hidden judge for catalogue tier 2, T7 again: `sdcard_spi` (Secure Digital
card, SPI mode) stacked on `spi`, this time with the chip's SPI master
(serializer mode 3, docs/SPI_MODE3.md) on tile 0. TASK.md is the writer's
sheet; facts.md holds the KT7m3 rows and names the KT7 rows of
docs/FACTS_PROTOCOLS.md this file cites.

Role: Keyer is the SPI-mode host (KT7.1). CS is uo5, driven by firmware;
SCK (uio4), MOSI (uio5) and MISO (ui5) are the serializer's pin set k = 2.
The judge plays the card with a Python model on the pins. Host interface and
card behaviour are those of the bit-banged judge (test_judge_sdcard_spi.py),
with three changes:

- The card is idle after CMD0 and leaves idle at the k-th ACMD41 (k = 1 to
  3); R1 bit 0 shows it. Everything up to and including the transaction
  whose R1 first has bit 0 clear is the identification phase (fOD, 100 to
  400 kHz, KT7.13); every later transaction is the data phase (fPP, at most
  25 MHz, KT7.13). The firmware runs SCK at SCK_INIT_HZ, then at SCK_HZ, with
  T = ceil(CLK_HZ / (2 f)) in each phase; the judge checks every SCK phase
  against that T and the ranges, and prints the SCK reached (sck.json).
- The card puts each new bit on Keyer's MISO pad D cycles after SCK (or CS)
  falls: D = ceil((tODLY + 10 ns) * clk), tODLY 14 ns in the data phase and
  50 ns while idle (KT7m3.1, unverified; the 10 ns pad round trip is
  SPI_MODE3.md's estimate, KT7m3.2). SPI mode 0 wants the bit at SCK's rise,
  so every low phase before a rise in a transaction must be >= D (KT7m3.3).
  Keyer itself samples 2T - 1 cycles after the fall (KT7m3.4): T < D shows
  up both in the timing check and as wrong bytes.
- A monitor reads the simulator's serializer during the run: every SCK edge
  and every MOSI change from the first SCK rise on must come while the
  serializer is in mode 3, pin set 2, SPI mode 0, MSB first, transmitter
  busy (KT7m3.5).

The model's MISO edges are recorded at the cycle the machine sees them
(CardLine.edges): proto_judge.Rig's trace shows a model's set_ext one cycle
late, which at T = D would make sigrok read the old bit.

Decoder limits (KT7.18, as in the bit-banged judge): NCR >= 1; after CMD55
only ACMD41; one write per recording, last; block length from the last CMD16;
no CRC check (the judge checks CRC7 and CRC16 through the card).
"""

import bisect
import collections
import functools
import json
import os
import random
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sdcard_spi_m3.s"
MAX_WORDS = 512                  # tile 0 (SPI_MODE3.md 1)
CS = 21                          # uo5, firmware
SCK, MOSI, MISO = 4, 5, 13       # uio4, uio5, ui5: serializer pin set k = 2
PINS = {"cs": CS, "sck": SCK, "mosi": MOSI, "miso": MISO}
K_SET = 2
FOD_HZ = (100_000, 400_000)      # KT7.13, identification phase
FPP_HZ = 25_000_000              # KT7.13, data phase (maximum)
DATA_MIN_HZ = 5_000_000          # this sheet's floor for the data phase (no -D)
TODLY_ID_NS, TODLY_PP_NS = 50, 14    # KT7m3.1 (unverified)
PAD_NS = 10                      # KT7m3.2 (SPI_MODE3.md, an estimate)
SLOW = {"SCK_HZ": 250_000, "SCK_INIT_HZ": 250_000}   # RTL and bench (AD3 at 1 MS/s)
RTL_CLK_HZ = 24_000_000
STACK = ["spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=0:bitorder=msb-first:wordsize=8",
         "sdcard_spi"]
R1_CHOICES = (0x00, 0x01, 0x04, 0x05, 0x10, 0x20, 0x41, 0x60)   # bit 7 = 0, bit 3 = 0
RANDOM_CMDS = (1, 16, 32, 33, 59, 55)                             # all answer R1 in SPI mode
SEEDS = (1, 2)
HERE = os.path.dirname(os.path.abspath(__file__))


def period(clk_hz, f_hz):
    """T, the timer period that gives SCK at most f: ceil(clk / (2 f))."""
    return -(-int(clk_hz) // (2 * int(f_hz)))


def d_cycles(clk_hz, ns):
    """Cycles from SCK's fall to the card's new bit on Keyer's pad."""
    return -(-int(ns) * int(clk_hz) // 10 ** 9)


def delays(clk_hz):
    """(D while idle, D in the data phase), KT7m3.1-3."""
    return d_cycles(clk_hz, TODLY_ID_NS + PAD_NS), d_cycles(clk_hz, TODLY_PP_NS + PAD_NS)


def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist (KEYER_FW_DIR=%s)" % (
        path, os.environ.get("KEYER_FW_DIR"))
    return path


# ---------------------------------------------------------------- CRCs

def crc7(data):
    """KT7.3: G(x) = x^7 + x^3 + 1, MSB first, register starts at 0."""
    c = 0
    for b in data:
        for i in range(7, -1, -1):
            fb = ((b >> i) & 1) ^ ((c >> 6) & 1)
            c = (c << 1) & 0x7F
            if fb:
                c ^= 0x09
    return c


def crc16(data):
    """KT7.8: G(x) = x^16 + x^12 + x^5 + 1, MSB first, register starts at 0."""
    c = 0
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def token(idx, arg):
    b = [0x40 | idx] + list(arg.to_bytes(4, "big"))
    return b + [(crc7(b) << 1) | 1]


def remainder(data, poly, deg):
    """CRC[deg-1..0] = Remainder[(M(x) * x^deg) / G(x)], by long division."""
    m = int.from_bytes(data, "big") << deg
    for i in range(m.bit_length() - 1, deg - 1, -1):
        if (m >> i) & 1:
            m ^= poly << (i - deg)
    return m


# ---------------------------------------------------------------- messages

Cmd = collections.namedtuple("Cmd", "idx arg data")   # data: bytes of a write, or None


def session(seed, n_random=4):
    """(cmds, k): CMD0, k = 1 to 3 pairs CMD55 + ACMD41 (the card leaves idle
    at the k-th ACMD41), random R1 commands (CMD55 always followed by
    ACMD41; arguments random), then CMD16 with the block length and one
    CMD24 write of 1 to 8 random bytes."""
    rng = random.Random(seed)
    k = rng.randint(1, 3)
    cmds = [Cmd(0, rng.getrandbits(32), None)]
    for _ in range(k):
        cmds += [Cmd(55, rng.getrandbits(32), None), Cmd(41, rng.getrandbits(32), None)]
    for _ in range(n_random):
        idx = rng.choice(RANDOM_CMDS)
        cmds.append(Cmd(idx, rng.getrandbits(32), None))
        if idx == 55:
            cmds.append(Cmd(41, rng.getrandbits(32), None))
    n = rng.randint(1, 8)
    cmds.append(Cmd(16, n, None))
    cmds.append(Cmd(24, rng.getrandbits(32), bytes(rng.randrange(256) for _ in range(n))))
    return cmds, k


def inbox(cmds):
    out = []
    for c in cmds:
        out += [c.idx | (0x80 if c.data is not None else 0)] + list(c.arg.to_bytes(4, "big"))
        if c.data is not None:
            out += [len(c.data)] + list(c.data)
    return out


# ---------------------------------------------------------------- the card

class Card:
    """The card's byte level (KT7.5 to KT7.12): it answers a command with
    NCR (1 to 8) bytes of 0xFF and an R1, sets bit 3 of R1 when the CRC7 is
    wrong, takes a write's block after the start token and answers it with a
    data response (0xE5 accepted, 0xEB CRC error) and 1 to 4 busy bytes.
    R1 bit 0 is the idle state: set by CMD0, cleared at the ready_after-th
    ACMD41 (or CMD1) while idle (KT7m3.6)."""

    def __init__(self, seed=7, r1_choices=R1_CHOICES, idle=True, ready_after=1):
        self.rng = random.Random(seed)
        self.r1_choices = r1_choices
        self.idle = idle
        self.ready_after = ready_after
        self.inits = 0
        self.blocklen = 512
        self.app = False
        self.replies = []         # what the firmware should put in its outbox
        self.r1s = []             # the R1 of each command, in order
        self.seen = []            # (idx, arg, crc_ok) of each command token
        self.blocks = []
        self.cs_fall()

    def cs_fall(self):
        self.state, self.buf, self.out = "cmd", [], collections.deque()

    def next_out(self):
        return self.out.popleft() if self.out else 0xFF

    def byte(self, b):
        st = self.state
        if st == "cmd":
            if not self.buf and (b & 0xC0) != 0x40:
                return
            self.buf.append(b)
            if len(self.buf) < 6:
                return
            t = self.buf
            idx, arg = t[0] & 0x3F, int.from_bytes(bytes(t[1:5]), "big")
            ok = (t[5] >> 1) == crc7(t[:5]) and (t[5] & 1) == 1
            self.seen.append((idx, arg, ok))
            if idx == 0:
                self.idle, self.inits = True, 0
                r1 = 0x01
            elif idx == 24:
                r1 = 0x05 if self.idle else 0x00
            else:
                if (idx == 41 and self.app) or idx == 1:
                    if self.idle:
                        self.inits += 1
                        if self.inits >= self.ready_after:
                            self.idle = False
                r1 = (self.rng.choice(self.r1_choices) & 0xFE) | int(self.idle)
            if not ok:
                r1 |= 0x08
            if idx == 16:
                self.blocklen = arg
            self.app = idx == 55
            self.out.extend([0xFF] * self.rng.randint(1, 8) + [r1])
            self.replies.append(r1)
            self.r1s.append(r1)
            self.state = "wtoken" if (idx == 24 and r1 == 0) else "done"
        elif st == "wtoken":
            if b == 0xFE:
                self.state, self.data = "wdata", []
        elif st == "wdata":
            self.data.append(b)
            if len(self.data) == self.blocklen:
                self.state, self.crc = "wcrc", []
        elif st == "wcrc":
            self.crc.append(b)
            if len(self.crc) == 2:
                ok = (self.crc[0] << 8 | self.crc[1]) == crc16(self.data)
                resp = 0xE5 if ok else 0xEB
                self.blocks.append((bytes(self.data), ok))
                self.out.extend([resp] + [0x00] * self.rng.randint(1, 4))
                self.replies.append(resp & 0x1F)
                self.state = "done"


class CardLine:
    """The card on the pins (Rig interface only: rig.level, rig.set_ext,
    rig.cycle). SPI mode 0 (KT7.11): it shifts MOSI in at each SCK rising
    edge; its next bit reaches Keyer's MISO pad D cycles after SCK's falling
    edge (or CS's falling edge for a byte's first bit), D from delays():
    until then the pad keeps the bit before. MISO is 1 while CS is high (the
    line's pull-up). `edges` is the MISO pad as the machine sees it."""

    def __init__(self, card, clk_hz):
        self.card = card
        self.d_id, self.d_pp = delays(clk_hz)
        self.prev = None
        self.edges = []
        self.pend = collections.deque()      # (cycle, level)

    def _set(self, rig, v):
        rig.set_ext(MISO, v)
        c = rig.cycle
        if self.edges and self.edges[-1][0] == c:
            self.edges[-1] = (c, v)
        elif not self.edges or self.edges[-1][1] != v:
            self.edges.append((c, v))
        if len(self.edges) > 1 and self.edges[-1][1] == self.edges[-2][1]:
            self.edges.pop()

    def _later(self, rig, v):
        d = self.d_id if self.card.idle else self.d_pp
        self.pend.append((rig.cycle + d, v))

    def __call__(self, rig):
        while self.pend and self.pend[0][0] <= rig.cycle:
            self._set(rig, self.pend.popleft()[1])
        cs, sck = rig.level(CS), rig.level(SCK)
        if self.prev is None:
            self.prev = (1, sck)
            self.bits = self.shift = 0
            self.done = False
            self._set(rig, 1)
            if cs == 0:
                self._select(rig)
        pcs, psck = self.prev
        self.prev = (cs, sck)
        if cs != pcs:
            if cs == 0:
                self._select(rig)
            else:
                self.pend.clear()
                self._set(rig, 1)
            return
        if cs:
            return
        if sck and not psck:
            self.shift = (self.shift << 1) | rig.level(MOSI)
            self.bits += 1
            if self.bits == 8:
                self.card.byte(self.shift)
                self.bits = self.shift = 0
                self.done = True
        elif psck and not sck:
            if self.done:
                self.cur, self.pos, self.done = self.card.next_out(), 7, False
            else:
                self.pos -= 1
            self._later(rig, (self.cur >> self.pos) & 1 if self.pos >= 0 else 1)

    def _select(self, rig):
        self.card.cs_fall()
        self.bits = self.shift = 0
        self.done = False
        self.cur, self.pos = self.card.next_out(), 7
        self._later(rig, (self.cur >> 7) & 1)


class SerMonitor:
    """Reads the simulator's serializer (rig.m.ser) whenever SCK or MOSI
    changed on the pad: from the first SCK rise on, each change must have
    been written while the serializer was in mode 3 with pin set 2, cpol 0,
    cpha 0, MSB first, its transmitter busy (status bit 1). The check runs in
    the cycle after the change, on the state the change's cycle left."""

    def __init__(self):
        self.prev = None
        self.rose = False
        self.checked = 0
        self.bad = []

    def __call__(self, rig):
        sck, mosi = rig.level(SCK), rig.level(MOSI)
        if self.prev is None:
            self.prev = (sck, mosi)
            return
        psck, pmosi = self.prev
        self.prev = (sck, mosi)
        if (sck, mosi) == (psck, pmosi):
            return
        if not self.rose and not (sck and not psck):
            return                              # pin set-up before the first clock
        self.rose = True
        self.checked += 1
        s = rig.m.ser
        cfg = s.cfg
        why = []
        if cfg & 3 != 3:
            why.append("mode %d" % (cfg & 3))
        if (cfg >> 6) & 3 != K_SET:
            why.append("pin set %d" % ((cfg >> 6) & 3))
        if (cfg >> 2) & 3:
            why.append("cpol %d cpha %d" % ((cfg >> 2) & 1, (cfg >> 3) & 1))
        if not (cfg >> 5) & 1:
            why.append("LSB first")
        if not s.status() & 2:
            why.append("transmitter not busy")
        if why and len(self.bad) < 20:
            what = []
            if sck != psck:
                what.append("SCK %s" % ("rises" if sck else "falls"))
            if mosi != pmosi:
                what.append("MOSI goes %d" % mosi)
            self.bad.append("cycle %d: %s with SERCFG 0x%02X (%s)" % (
                rig.cycle, " and ".join(what), cfg, ", ".join(why)))


# ---------------------------------------------------------------- the judge's own host

class FakeRig:
    """Enough of the Rig interface for the judge's Python host and CardLine.
    At reset CS (uo5) is 0 and SCK, MOSI float high on their pull-ups."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {CS: 0, SCK: 1, MOSI: 1, MISO: 0}
        self.ed = {p: [(0, v)] for p, v in self.lv.items()}
        self.models = []

    def level(self, pin):
        return self.lv[pin]

    def _put(self, pin, v):
        v = 1 if v else 0
        if self.lv[pin] != v:
            self.lv[pin] = v
            if self.ed[pin][-1][0] == self.cycle:
                self.ed[pin][-1] = (self.cycle, v)
            else:
                self.ed[pin].append((self.cycle, v))

    set_ext = _put

    def advance(self, n):
        for _ in range(int(n)):
            for m in self.models:
                m(self)
            self.cycle += 1

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin):
        return list(self.ed[pin])


def model_run(cmds, clk_hz, card, t_init, t_data):
    """The judge's reference host, written the way TASK.md asks, with the
    serializer's timing (SPI_MODE3.md 3, 4): (edges by name, t_end, outbox)."""
    r = FakeRig(clk_hz)
    line = CardLine(card, clk_hz)
    r.models.append(line)
    tt = [t_init]
    out = []

    def xfer(b):
        T = tt[0]
        got = 0
        r._put(MOSI, (b >> 7) & 1)                   # the tick that starts the byte
        for i in range(7, -1, -1):
            r.advance(T)
            r._put(SCK, 1)                           # leading edge
            r.advance(T)
            got = (got << 1) | r.level(MISO)         # 2T - 1 after the last fall
            r._put(SCK, 0)                           # trailing edge, next bit
            if i:
                r._put(MOSI, (b >> (i - 1)) & 1)
        r.advance(T)                                 # the tail tick
        return got

    r.advance(4)
    r._put(CS, 1)
    r._put(SCK, 0)
    r._put(MOSI, 1)
    r.advance(t_init)
    for _ in range(10):                              # 80 clocks with CS high (KT7.14)
        xfer(0xFF)
    for c in cmds:
        T = tt[0]
        r.advance(T)
        r._put(CS, 0)
        r.advance(T)
        for b in token(c.idx, c.arg):
            xfer(b)
        r1 = 0xFF
        for _ in range(9):                           # NCR up to 8 (KT7.12)
            r1 = xfer(0xFF)
            if r1 < 0x80:
                break
        out.append(r1)
        if c.data is not None:
            xfer(0xFF)                               # NWR >= 1 byte
            xfer(0xFE)
            for b in c.data:
                xfer(b)
            crc = crc16(c.data)
            xfer(crc >> 8)
            xfer(crc & 0xFF)
            out.append(xfer(0xFF) & 0x1F)
            while xfer(0xFF) == 0x00:
                pass
        xfer(0xFF)                                   # 8 clocks after the last reply
        r.advance(T)
        r._put(CS, 1)
        if not r1 & 1:
            tt[0] = t_data                           # the card has left idle
    r.advance(4 * tt[0])
    ed = {n: r.edges(p) for n, p in PINS.items()}
    ed["miso"] = list(line.edges)
    return ed, r.cycle, out


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """What sdcard_spi shows: {"cmds": [(name, arg, crc7)], "r1": [...],
    "blocks": [[bytes]], "accepted": n, "rejected": n}, and the problems
    (warning annotations of either layer)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.text or "arning" in a.row or a.row == "Other"]
    cmds, cur = [], None
    for a in anns:
        if not a.pd.startswith("sdcard_spi"):
            continue
        t = a.text
        if t.startswith("Command: "):
            cur = [t.split()[1], None, None]
        elif t.startswith("Argument: 0x") and cur is not None:
            cur[1] = int(t.split()[1], 16)
        elif t.startswith("CRC7: 0x") and cur is not None:
            cur[2] = int(t.split()[1], 16)
            cmds.append(tuple(cur))
            cur = None
    sd = [a for a in anns if a.pd.startswith("sdcard_spi")]
    r1 = [int(a.text[6:], 16) for a in sd if a.text.startswith("R1: 0x")]
    blocks = []
    for a in sd:
        if a.text.startswith("Block data: ["):
            blocks.append(bytes(int(x) for x in a.text[13:-1].split(",") if x.strip()))
    acc = sum(1 for a in sd if a.text == "Data accepted")
    rej = sum(1 for a in sd if a.text.startswith("Data rejected"))
    return dict(cmds=cmds, r1=r1, blocks=blocks, accepted=acc, rejected=rej,
                rows=pj.rows(anns)), problems


def expected(cmds, card_replies):
    exp_cmds, app = [], False
    for c in cmds:
        name = ("ACMD%d" if app else "CMD%d") % c.idx
        exp_cmds.append((name, c.arg, crc7(token(c.idx, c.arg)[:5])))
        app = c.idx == 55
    r1, i = [], 0
    for c in cmds:
        r1.append(card_replies[i] if i < len(card_replies) else None)
        i += 2 if c.data is not None else 1
    blocks = [c.data for c in cmds if c.data is not None]
    return dict(cmds=exp_cmds, r1=r1, blocks=blocks, accepted=len(blocks), rejected=0)


def judge(got, exp):
    """A list of differences between what sigrok read and what was sent."""
    bad = []
    for k in ("cmds", "r1", "blocks", "accepted", "rejected"):
        if got[k] != exp[k]:
            g, e = got[k], exp[k]
            if isinstance(e, list):
                for i in range(max(len(g), len(e))):
                    gi = g[i] if i < len(g) else None
                    ei = e[i] if i < len(e) else None
                    if gi != ei:
                        bad.append("%s[%d]: sigrok read %r, sent %r" % (k, i, gi, ei))
                        break
                if len(g) != len(e):
                    bad.append("%s: sigrok read %d, sent %d" % (k, len(g), len(e)))
            else:
                bad.append("%s: sigrok read %r, expected %r" % (k, g, e))
    return bad


# ---------------------------------------------------------------- timing and framing

def _at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def analyse(ed, clk_hz, cmds, r1s, t_init, t_data, floor=True):
    """The rules of TASK.md that the decoder does not check, on edge lists
    {"cs","sck","mosi","miso"} (MISO as the machine sees it). r1s: the R1
    the card gave to each command (the phase boundary). Returns (problems,
    measured), measured = {phase: {"T": cycles, "hz": SCK}}."""
    p = []
    meas = {}
    d_id, d_pp = delays(clk_hz)
    sck, cs, mosi, miso = ed["sck"], ed["cs"], ed["mosi"], ed["miso"]
    rises = [c for c, v in sck[1:] if v == 1]
    falls = [c for c, v in sck[1:] if v == 0]
    if not rises:
        return ["SCK never rises"], meas
    bnd = next((j for j, r in enumerate(r1s) if r is not None and not r & 1), len(cmds))

    def next_rise(c):
        i = bisect.bisect_left(rises, c)
        return rises[i] if i < len(rises) else None

    def prev_fall(c):
        i = bisect.bisect_right(falls, c)
        return falls[i - 1] if i else None

    def next_fall(c):
        i = bisect.bisect_right(falls, c)
        return falls[i] if i < len(falls) else None

    # power-up (KT7.14): CS high before any SCK rise, then >= 74 clocks with
    # CS and MOSI high, whole bytes, before CS first falls
    cs_up = next((c for c, v in cs if v == 1), None)
    if cs_up is None:
        return p + ["CS never goes high"], meas
    if rises[0] < cs_up:
        p.append("SCK rises at %d before CS first goes high at %d" % (rises[0], cs_up))
    if rises[0] - cs_up < t_init:
        p.append("SCK rises %d cycles after CS first goes high (min T = %d)" % (rises[0] - cs_up, t_init))
    first_fall = next((c for c, v in cs if v == 0 and c > cs_up), 1 << 62)
    pre = [r for r in rises if cs_up < r < first_fall]
    hi = [r for r in pre if _at(mosi, r) == 1]
    if len(hi) < 74:
        p.append("%d SCK clocks with CS and MOSI high before the first command (min 74)" % len(hi))
    if len(pre) % 8:
        p.append("%d clocks before the first command: not whole bytes" % len(pre))
    # transactions: one per CS-low window that carries clocks
    windows = []
    for (c0, v), nxt in zip(cs, cs[1:] + [(1 << 62, 1)]):
        if v == 0 and c0 >= cs_up:
            windows.append((c0, nxt[0]))
    tr = []
    inside = set(pre)
    for c0, c1 in windows:
        rr = [r for r in rises if c0 < r < c1]
        inside.update(rr)
        if len(rr) % 8:
            p.append("CS window at %d holds %d clocks, not whole bytes" % (c0, len(rr)))
            continue
        bys = []
        for i in range(0, len(rr), 8):
            mo = mi = 0
            for r in rr[i:i + 8]:
                mo = (mo << 1) | _at(mosi, r)
                mi = (mi << 1) | _at(miso, r)
            bys.append((mo, mi))
        if bys:
            tr.append((c0, c1, rr, bys))
    stray = [r for r in rises if r not in inside]
    if stray:
        p.append("SCK rises at %d with CS high, after the power-up clocks" % stray[0])
    if len(tr) != len(cmds):
        p.append("%d transactions (CS low with clocks) for %d commands" % (len(tr), len(cmds)))
    # SCK in each phase (KT7.13, KT7m3.3)
    groups = [("identification", cs_up, pre, False)]
    for j, (c0, c1, rr, bys) in enumerate(tr):
        groups.append(("identification" if j <= bnd else "data", c0, rr, True))
    highs = {"identification": [], "data": []}
    for phase, c0, rr, in_cs in groups:
        T = t_init if phase == "identification" else t_data
        D = d_id if phase == "identification" else d_pp
        for b in range(0, len(rr), 8):
            for i, r in enumerate(rr[b:b + 8]):
                f = next_fall(r)
                if f is not None:
                    highs[phase].append(f - r)
                    if f - r != T:
                        p.append("SCK high for %d cycles at %d in the %s phase (T = %d)" % (f - r, r, phase, T))
                pf = prev_fall(r)
                start = max(pf if pf is not None else 0, c0)
                low = r - start
                if i and low != T:
                    p.append("SCK low for %d cycles inside a byte at %d in the %s phase (T = %d)" %
                             (low, r, phase, T))
                elif not i and low < T:
                    p.append("SCK low for %d cycles before a byte at %d in the %s phase (min T = %d)" %
                             (low, r, phase, T))
                if in_cs and low < D:
                    p.append("SCK rises %d cycles after its fall (or CS's) at %d: the card's bit needs "
                             "%d cycles (%s phase)" % (low, r, D, phase))
    for phase, (lo, hi_) in (("identification", FOD_HZ), ("data", (0, FPP_HZ))):
        if not highs[phase]:
            continue
        tm = min(highs[phase])
        hz = clk_hz / (2.0 * tm)
        meas[phase] = {"T": tm, "hz": hz}
        if not lo <= hz <= hi_:
            p.append("SCK %.0f Hz in the %s phase, outside %d to %d Hz (KT7.13)" % (hz, phase, lo, hi_))
    if "data" in meas:
        dt = [(c1 - c0, len(bys)) for j, (c0, c1, rr, bys) in enumerate(tr) if j > bnd and c1 < 1 << 62]
        if dt and sum(c for c, _ in dt):
            meas["data"]["bytes_per_s"] = sum(n for _, n in dt) * clk_hz / float(sum(c for c, _ in dt))
    if bnd + 1 < len(tr) and "data" not in meas:
        p.append("no data-phase clock measured")
    if floor and "data" in meas and meas["data"]["hz"] < DATA_MIN_HZ:
        p.append("data-phase SCK %.0f Hz, below the sheet's %d Hz" % (meas["data"]["hz"], DATA_MIN_HZ))
    # MOSI changes (from the first SCK rise on) only while SCK is low, at
    # least T before the next rise
    tmin = min(t_init, t_data)
    for c, _ in mosi[1:]:
        if c <= rises[0]:
            continue
        if _at(sck, c) != 0:
            p.append("MOSI changes at %d while SCK is high" % c)
            break
        nr = next_rise(c)
        if nr is not None and nr - c < tmin:
            p.append("MOSI changes at %d, %d cycles before SCK rises (min %d)" % (c, nr - c, tmin))
            break
    # CS: changes only while SCK is low, >= T after SCK falls and before it rises
    for j, (c0, c1, rr, bys) in enumerate(tr):
        T = t_init if j <= bnd else t_data
        for c, what in ((c0, "falls"), (c1, "rises")):
            if c >= 1 << 62:
                p.append("CS never rises after the transaction at %d" % c0)
                continue
            if _at(sck, c) != 0:
                p.append("CS %s at %d while SCK is high" % (what, c))
            pf = prev_fall(c)
            if pf is not None and c - pf < T:
                p.append("CS %s at %d, %d cycles after SCK falls (min T = %d)" % (what, c, c - pf, T))
            nr = next_rise(c)
            if what == "falls" and nr is not None and nr - c < T:
                p.append("CS falls at %d, %d cycles before SCK rises (min T = %d)" % (c, nr - c, T))
    # the bytes of each transaction (as the bit-banged judge)
    for (c0, c1, rr, bys), cmd in zip(tr, cmds):
        mo = [b[0] for b in bys]
        mi = [b[1] for b in bys]
        i = 0
        while i < len(mo) and mo[i] == 0xFF:
            i += 1
        tok = token(cmd.idx, cmd.arg)
        if mo[i:i + 6] != tok:
            p.append("transaction at %d: command bytes %s, expected %s" %
                     (c0, bytes(mo[i:i + 6]).hex(), bytes(tok).hex()))
            continue
        j = i + 6
        k = next((x for x in range(j, len(mi)) if mi[x] < 0x80), None)
        if k is None:
            p.append("transaction at %d: CS rises before the card's R1" % c0)
            continue
        free = list(range(j, k + 1))          # bytes where MOSI must be 0xFF
        last = k
        if cmd.data is not None:
            s = next((x for x in range(k + 1, len(mo)) if mo[x] != 0xFF), None)
            if s is None or mo[s] != 0xFE:
                p.append("transaction at %d: no start token 0xFE after R1" % c0)
                continue
            if s < k + 2:
                p.append("transaction at %d: start token %d bytes after R1 (NWR, min 1 byte)" % (c0, s - k - 1))
            free += range(k + 1, s)
            n = len(cmd.data)
            crc = crc16(cmd.data)
            if bytes(mo[s + 1:s + 1 + n]) != cmd.data or mo[s + 1 + n:s + 3 + n] != [crc >> 8, crc & 0xFF]:
                p.append("transaction at %d: data block or CRC16 bytes differ" % c0)
            d = s + 3 + n                       # the data response
            e = next((x for x in range(d + 1, len(mi)) if mi[x] != 0x00), None)
            if d >= len(mi) or e is None:
                p.append("transaction at %d: CS rises before the card ends busy" % c0)
                continue
            last = e
        free += range(last + 1, len(mo)) if cmd.data is None else range(s + 3 + n, len(mo))
        if len(mo) - last - 1 < 1:
            p.append("transaction at %d: no byte (8 clocks) after the card's last reply" % c0)
        nf = [x for x in free if mo[x] != 0xFF]
        if nf:
            p.append("transaction at %d: MOSI byte %d is 0x%02X, not 0xFF" % (c0, nf[0], mo[nf[0]]))
    return p, meas


# ---------------------------------------------------------------- running the firmware

Run = collections.namedtuple("Run", "rig card line mon cmds t_init t_data")


def rates(syms, clk_hz):
    """(T_init, T_data) from the firmware's SCK_INIT_HZ and SCK_HZ."""
    missing = [n for n in ("SCK_INIT_HZ", "SCK_HZ") if n not in syms]
    assert not missing, "the firmware defines no %s (TASK.md)" % " or ".join(missing)
    return period(clk_hz, syms["SCK_INIT_HZ"]), period(clk_hz, syms["SCK_HZ"])


def run_fw(clk_hz, cmds, card, path=None, symbols=None, t_lim=None):
    """Runs until the outbox holds every reply and CS is high, or for
    (20 + 30 n + data bytes) bytes at SCK_INIT_HZ (16 T_init cycles each),
    then two more such bytes."""
    rig = pj.Rig(path or fw(), clk_hz, symbols=symbols, max_words=MAX_WORDS)
    if t_lim is None:
        t_init, t_data = rates(rig.syms, clk_hz)
    else:
        t_init = t_data = t_lim
    line = rig.add(CardLine(card, clk_hz))
    mon = rig.add(SerMonitor())
    rig.send(inbox(cmds))
    n_out = len(cmds) + sum(1 for c in cmds if c.data is not None)
    byte = 16 * t_init
    limit = (20 + 30 * len(cmds) + sum(len(c.data) for c in cmds if c.data)) * byte
    rig.run(until=lambda r: len(r.out[0]) >= n_out and r.level(CS) == 1, limit=limit)
    rig.run(cycles=2 * byte)
    return Run(rig, card, line, mon, cmds, t_init, t_data)


@functools.lru_cache(maxsize=None)
def fw_run(clk_hz, seed):
    cmds, k = session(seed)
    return run_fw(clk_hz, cmds, Card(100 + seed, ready_after=k))


def recording(run):
    ed = {n: run.rig.edges(p) for n, p in PINS.items()}
    ed["miso"] = list(run.line.edges)
    return ed


def check_fw_recording(run, tmp_path, name):
    rig, card, cmds = run.rig, run.card, run.cmds
    vcd = rig.vcd(os.path.join(str(tmp_path), name), PINS, edges={"miso": run.line.edges})
    got, problems = decoded(vcd)
    assert not problems, problems[:5]
    exp = expected(cmds, card.replies)
    bad = judge(got, exp)
    assert not bad, "%s (decoder rows %s)" % (bad[:4], got["rows"])
    assert rig.out[0] == card.replies, "outbox %s, the card replied %s" % (
        bytes(rig.out[0]).hex(), bytes(card.replies).hex())


def sck_json(clk_hz, meas):
    """Adds this clock's measured SCK to sck.json (KEYER_SCK_JSON)."""
    path = os.environ.get("KEYER_SCK_JSON") or os.path.join(HERE, "sck.json")
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data[str(clk_hz)] = {ph: dict({"T_cycles": m["T"], "sck_hz": round(m["hz"])},
                                  **({"bytes_per_s_cs_low": round(m["bytes_per_s"])}
                                     if "bytes_per_s" in m else {}))
                         for ph, m in meas.items()}
    with open(path, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    return path


# ---------------------------------------------------------------- tests with the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_fits(clk_hz):
    _, syms, words = pj.assemble(fw(), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    t_init, t_data = rates(syms, clk_hz)
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad
    _, _, words = pj.assemble(fw(), clk_hz, SLOW, max_words=MAX_WORDS)    # the RTL and bench build
    assert words <= MAX_WORDS


def test_sdcard_spi_m3_fits_nodefine():
    """keyerasm --check-timing with no -D: no LATE, UNBOUNDED or LIMIT line."""
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), fw(),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    bad = [ln for ln in out.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("seed", SEEDS)
def test_sdcard_spi_m3_decodes(clk_hz, seed, tmp_path):
    check_fw_recording(fw_run(clk_hz, seed), tmp_path, "fw.vcd")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_timing(clk_hz):
    """TASK.md's timing, and the SCK reached in each phase (printed and
    written to sck.json)."""
    run = fw_run(clk_hz, SEEDS[0])
    p, meas = analyse(recording(run), clk_hz, run.cmds, run.card.r1s, run.t_init, run.t_data)
    print("SCK at %d Hz: %s" % (clk_hz, ", ".join("%s %.0f Hz (T = %d)" % (ph, m["hz"], m["T"])
                                                for ph, m in sorted(meas.items()))))
    sck_json(clk_hz, meas)
    assert not p, p[:5]
    assert all(ok for _, _, ok in run.card.seen), "the card saw a wrong CRC7: %s" % run.card.seen
    assert all(ok for _, ok in run.card.blocks), "the card saw a wrong CRC16"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_serializer(clk_hz):
    """Every SCK edge and MOSI change on the bus was the serializer's, in mode 3
    with pin set 2, SPI mode 0, MSB first, transmitter busy."""
    run = fw_run(clk_hz, SEEDS[0])
    assert run.mon.checked, "SCK never rose"
    assert not run.mon.bad, run.mon.bad[:5]


@pj.need_sigrok()
def test_sdcard_spi_m3_broken(tmp_path):
    run = fw_run(pj.CLOCKS[0], SEEDS[0])
    rig = run.rig
    exp = expected(run.cmds, run.card.replies)
    broken = break_first_arg(rig.edges(MOSI), rig.edges(SCK), rig.edges(CS))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken, "miso": run.line.edges}))
    assert judge(got, exp), "the broken copy decodes to what was sent"


def break_first_arg(mosi, sck, cs):
    """Invert MOSI over the first argument byte of the first command: the
    second byte of the first CS-low window that carries clocks."""
    rises = [c for c, v in sck[1:] if v == 1]
    cs_up = next(c for c, v in cs if v == 1)
    c0 = next(c for c, v in cs if v == 0 and c > cs_up)
    rr = [r for r in rises if r > c0]
    return pj.invert(mosi, rr[7] + 1, rr[15] + 1)


# ---------------------------------------------------------------- self-checks (no firmware)

MODEL_RATES = (250_000, 15_000_000)     # the model host's SCK_INIT_HZ, SCK_HZ


@pj.need_sigrok()
def test_sdcard_spi_m3_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    t_init, t_data = (period(clk, f) for f in MODEL_RATES)
    for seed in SEEDS:
        cmds, k = session(seed)
        card = Card(100 + seed, ready_after=k)
        ed, t_end, out = model_run(cmds, clk, card, t_init, t_data)
        assert out == card.replies
        p, meas = analyse(ed, clk, cmds, card.r1s, t_init, t_data)
        assert not p, p[:5]
        assert meas["data"]["T"] == t_data and meas["identification"]["T"] == t_init, meas
        got, problems = decoded(pj.write_vcd(tmp_path / ("m%d.vcd" % seed), clk, ed, t_end))
        assert not problems, problems[:5]
        bad = judge(got, expected(cmds, card.replies))
        assert not bad, (bad, got["rows"])
    broken = dict(ed, mosi=break_first_arg(ed["mosi"], ed["sck"], ed["cs"]))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert judge(got, expected(cmds, card.replies))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_selfcheck_rules(clk_hz):
    """The timing rules on the model host: it passes at the model's rates;
    too fast a data phase (T = D - 1), too fast an identification phase and
    a data phase that is not the one SCK_HZ gives each fail."""
    t_init, t_data = (period(clk_hz, f) for f in MODEL_RATES)
    d_id, d_pp = delays(clk_hz)
    cmds, k = session(SEEDS[0])

    def go(ti, td, ci=t_init, cd=t_data):
        card = Card(101, ready_after=k)
        ed, _, out = model_run(cmds, clk_hz, card, ti, td)
        return analyse(ed, clk_hz, cmds, card.r1s, ci, cd)[0], out == card.replies

    p, ok = go(t_init, t_data)
    assert not p and ok, p[:5]
    p, ok = go(t_init, d_pp - 1, cd=d_pp - 1)
    assert any("card's bit needs" in x for x in p) and not ok, p[:5]
    p, _ = go(period(clk_hz, 500_000), t_data, ci=period(clk_hz, 500_000))
    assert any("identification phase, outside" in x for x in p), p[:5]
    p, _ = go(t_init, t_data + 1)
    assert any("data phase (T = %d)" % t_data in x for x in p), p[:5]
    p, _ = go(t_init, period(clk_hz, 1_000_000), cd=period(clk_hz, 1_000_000))
    assert any("below the sheet's" in x for x in p), p[:5]


def test_sdcard_spi_m3_selfcheck_crc():
    """The CRC routines against the standard's own examples (KT7.4)."""
    assert token(0, 0) == [0x40, 0, 0, 0, 0, 0x95]
    assert crc7([0x51, 0, 0, 0, 0]) == 0b0101010            # CMD17, argument 0
    assert crc7([0x11, 0, 0, 0x09, 0]) == 0b0110011         # the response of CMD17
    rng = random.Random(3)
    for n in (1, 2, 8, 512):
        data = bytes(rng.randrange(256) for _ in range(n))
        assert crc16(data) == remainder(data, 0x11021, 16)    # KT7.8, the definition itself
        assert crc7(data) == remainder(data, 0x89, 7)         # KT7.3


PROBE = """\
; The judge's own mode-3 probe (not the task's firmware): CS high, SCK low,
; MOSI high, SERCFG mode 3 (k = 2, SPI mode 0, MSB first, rxen), then one
; transaction: a command token, up to nine 0xFF bytes until a byte below
; 0x80, that byte to the outbox, one more 0xFF, CS high.
        .equ CLK_HZ, 60000000
        .equ T, 2
        ldi r0, T
        sett r0
        set 21
        clr 4
        oen 4
        set 5
        oen 5
        ldi r1, 0xB3
        sercfg r1
        ldi r4, 0x80
        clr 21
{token}
        ldi r3, 9
loop:   seri 0xFF
        serrx r2
        tst r2, r4
        beq got
        djnz r3, loop
got:    push r2
        seri 0xFF
        serrx r2
        serwt
        set 21
        halt
"""


def probe_run(tmp_path, clk_hz, T, cmd=Cmd(16, 4, None), r1_choices=(0x00, 0x04, 0x20)):
    """The probe at timer period T against a card that has left idle:
    (problems, outbox, card)."""
    src = PROBE.format(token="\n".join("        seri 0x%02X\n        serrx r2" % b
                                       for b in token(cmd.idx, cmd.arg)))
    path = tmp_path / ("probe_%d_%d.s" % (clk_hz, T))
    path.write_text(src)
    card = Card(9, r1_choices=r1_choices, idle=False)
    run = run_fw(clk_hz, [], card, path=str(path), symbols={"T": T}, t_lim=T)
    rig = run.rig
    rig.run(until=lambda r: r.halted(0), limit=20000)
    rig.run(cycles=8 * T)
    p = list(run.mon.bad)
    if not run.mon.checked:
        p.append("the probe never clocked")
    ed = recording(run)
    rises = [c for c, v in ed["sck"][1:] if v == 1]
    _, d_pp = delays(clk_hz)
    c0 = next(c for c, v in ed["cs"] if v == 0 and c > 0)
    for r in rises:
        last = max([c for c, v in ed["sck"][1:] if v == 0 and c < r] + [c0])
        if r - last < d_pp:
            p.append("SCK rises %d cycles after its fall (or CS's) at %d: the card's bit needs %d" %
                     (r - last, r, d_pp))
            break
    if rig.out[0] != card.replies:
        p.append("outbox %s, the card replied %s" % (bytes(rig.out[0]).hex(), bytes(card.replies).hex()))
    if pj.sigrok_ready():
        got, problems = decoded(rig.vcd(tmp_path / ("probe_%d_%d.vcd" % (clk_hz, T)), PINS,
                                        edges={"miso": run.line.edges}))
        p += ["sigrok: %s" % (a,) for a in problems[:3]]
        if got["cmds"] != [("CMD%d" % cmd.idx, cmd.arg, crc7(token(cmd.idx, cmd.arg)[:5]))] or \
                got["r1"] != card.r1s:
            p.append("sigrok read %s and R1 %s" % (got["cmds"], got["r1"]))
    return p, rig.out[0], card


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_selfcheck_probe(clk_hz, tmp_path):
    """A short mode-3 program of the judge's own on the golden model: at
    T = D (the MISO rule exactly met) the monitor, the MISO rule, the outbox
    and sigrok agree; at T = D - 1 the rule fails and the byte read is wrong."""
    _, d_pp = delays(clk_hz)
    assert d_pp >= 2, "the probe needs D >= 2 to step past it"
    p, out, card = probe_run(tmp_path, clk_hz, d_pp)
    assert not p, p[:5]
    assert out == card.replies and len(out) == 1
    p, out, card = probe_run(tmp_path, clk_hz, d_pp - 1)
    assert any("card's bit needs" in x for x in p), p
    assert out != card.replies, "T = D - 1 still read the card's R1"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_m3_selfcheck_monitor(clk_hz, tmp_path):
    """The serializer monitor fails a program that clocks SCK with pin
    instructions while the serializer is configured."""
    src = PROBE.replace("        clr 21\n", "        clr 21\n        set 4\n        clr 4\n")
    path = tmp_path / "bitbang.s"
    path.write_text(src.format(token="        seri 0x40\n        serrx r2"))
    run = run_fw(clk_hz, [], Card(9, idle=False), path=str(path), symbols={"T": 2}, t_lim=2)
    run.rig.run(until=lambda r: r.halted(0), limit=20000)
    assert any("transmitter not busy" in b for b in run.mon.bad), run.mon.bad


@pj.need_sigrok()
def test_sdcard_spi_m3_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    cmds, k = session(SEEDS[0])
    run = run_fw(pj.CLOCKS[0], cmds, Card(101, ready_after=k), path=str(null),
                 t_lim=period(pj.CLOCKS[0], 400_000))
    got, _ = decoded(run.rig.vcd(tmp_path / "n.vcd", PINS, edges={"miso": run.line.edges}))
    assert judge(got, expected(cmds, run.card.replies or [0] * 32))
    p, _ = analyse(recording(run), pj.CLOCKS[0], cmds, run.card.r1s, run.t_init, run.t_data)
    assert p


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz), with
    -D SCK_HZ=250000 -D SCK_INIT_HZ=250000 (the AD3 records at 1 MS/s):
    CMD16 with a block length of 4, then CMD24 writing 4 bytes. 15 inbox
    bytes. The card has left idle and answers R1 = 0x00 to both, so CMD16 is
    the last identification transaction and CMD24 the data phase."""
    clk = clk_hz
    cmds = [Cmd(16, 4, None), Cmd(24, 0x00000200, b"\x4b\x65\x79\xa5")]
    card = Card(seed=5, r1_choices=(0x00,), idle=False)
    byte = 16 * period(clk, SLOW["SCK_HZ"])

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        bad = judge(got, expected(cmds, [0x00, 0x00, 0x05]))
        assert not bad, "%s (decoder rows %s)" % (bad, got["rows"])

    return dict(fw=FW, clk_hz=clk, symbols=dict(SLOW), max_words=MAX_WORDS, inbox=inbox(cmds),
                models=[CardLine(card, clk)], cycles=70 * byte, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_sdcard_spi_m3_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it,
    at RTL_CLK_HZ and at the bench's 50 MHz."""
    for clk in (RTL_CLK_HZ, 50_000_000):
        case = rtl_case(clk)
        rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0,
                     max_words=case["max_words"])
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        case["check"](rig)
