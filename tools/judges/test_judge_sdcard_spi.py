"""Hidden judge for catalogue tier 2, T2-7: `sdcard_spi` (Secure Digital card,
SPI mode), stacked on `spi`. TASK.md is the writer's sheet; facts.md holds
the KT7/SKT7 rows this file cites.

Role: Keyer is the SPI-mode host (KT7.1). It drives CS (uo5), SCK (uo6) and
MOSI (uo7) and reads the card's DataOut on MISO (ui3). The judge plays the
card with a Python model on the pins. Each command from thread 0's inbox
becomes one transaction: the 6-byte command token with the CRC7 the
firmware computes (KT7.3, KT7.4), the card's R1 (KT7.6) after NCR bytes
(KT7.12), and for a write the start token, the data block, its CRC16
(KT7.8) and the card's data response and busy (KT7.9, KT7.10). The R1s
and the data response go to the outbox.

Decoder limits found by running it (TASK.md says them): sdcard_spi consumes
the byte right after a command without looking at it, so a card answering
with NCR = 0 would not be decoded (the model uses NCR 1 to 8); after CMD55
it only knows ACMD41; it never leaves CMD24's data-block state, so one
recording holds one write and it comes last; it takes the block length
from the last CMD16. It does not check the CRC7 or the CRC16: the judge
does (CRC7 from the decoder's `CRC7:` annotation, CRC16 through the card
model's data response, which the decoder shows as accepted or rejected).
"""

import collections
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sdcard_spi.s"
CS, SCK, MOSI = 21, 22, 23      # uo5, uo6, uo7 (bench set, F-007)
MISO = 11                        # ui3
PINS = {"cs": CS, "sck": SCK, "mosi": MOSI, "miso": MISO}
SCK_HZ = 250_000                 # KT7.13: inside 100-400 kHz (fOD) and 0-25 MHz (fPP)
RTL_CLK_HZ = 24_000_000          # the RTL run (F-005: the wire timing stays real)
STACK = ["spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=0:bitorder=msb-first:wordsize=8",
         "sdcard_spi"]
R1_CHOICES = (0x00, 0x01, 0x04, 0x05, 0x10, 0x20, 0x41, 0x60)   # bit 7 = 0, bit 3 = 0
RANDOM_CMDS = (0, 1, 16, 32, 33, 59, 55)                          # all answer R1 in SPI mode


def half(clk_hz):
    return clk_hz // (2 * SCK_HZ)


def us(clk_hz):
    return clk_hz // 1_000_000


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


# ---------------------------------------------------------------- messages

Cmd = collections.namedtuple("Cmd", "idx arg data")   # data: bytes of a write, or None


def session(seed, n_random=6):
    """CMD0, CMD32 or CMD33, random R1 commands (CMD55 always followed by
    ACMD41; arguments random, CMD0's too), then CMD16 with
    the block length and one CMD24 write of 1 to 8 random bytes."""
    rng = random.Random(seed)
    cmds = [Cmd(0, rng.getrandbits(32), None),
            Cmd(rng.choice((32, 33)), rng.getrandbits(32), None)]
    while len(cmds) < n_random:
        idx = rng.choice(RANDOM_CMDS)
        cmds.append(Cmd(idx, rng.getrandbits(32), None))
        if idx == 55:
            cmds.append(Cmd(41, rng.getrandbits(32), None))
    n = rng.randint(1, 8)
    cmds.append(Cmd(16, n, None))
    cmds.append(Cmd(24, rng.getrandbits(32), bytes(rng.randrange(256) for _ in range(n))))
    return cmds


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
    data response (0xE5 accepted, 0xEB CRC error) and 1 to 4 busy bytes."""

    def __init__(self, seed=7, r1_choices=R1_CHOICES):
        self.rng = random.Random(seed)
        self.r1_choices = r1_choices
        self.blocklen = 512
        self.app = False
        self.replies = []         # what the firmware should put in its outbox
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
            if idx == 24:
                r1 = 0x00
            elif idx == 0:
                r1 = 0x01
            else:
                r1 = self.rng.choice(self.r1_choices)
            if not ok:
                r1 |= 0x08
            if idx == 16:
                self.blocklen = arg
            self.app = idx == 55
            self.out.extend([0xFF] * self.rng.randint(1, 8) + [r1])
            self.replies.append(r1)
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
    """The card on the pins (Rig interface only: rig.level, rig.set_ext). SPI
    mode 0 (KT7.11): it shifts MOSI in at each SCK rising edge and changes
    MISO after each falling edge; the first bit of a byte appears at CS's
    falling edge or at the falling edge that ends the byte before. MISO is 1
    while CS is high (the line's pull-up)."""

    def __init__(self, card):
        self.card = card
        self.prev = None

    def __call__(self, rig):
        cs, sck = rig.level(CS), rig.level(SCK)
        if self.prev is None:
            self.prev = (1, sck)
            self.bits = self.shift = 0
            self.done = False
            rig.set_ext(MISO, 1)
            if cs == 0:
                self._select(rig)
        pcs, psck = self.prev
        self.prev = (cs, sck)
        if cs != pcs:
            if cs == 0:
                self._select(rig)
            else:
                rig.set_ext(MISO, 1)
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
            rig.set_ext(MISO, (self.cur >> self.pos) & 1 if self.pos >= 0 else 1)

    def _select(self, rig):
        self.card.cs_fall()
        self.bits = self.shift = 0
        self.done = False
        self.cur, self.pos = self.card.next_out(), 7
        rig.set_ext(MISO, (self.cur >> 7) & 1)


# ---------------------------------------------------------------- the judge's own host

class FakeRig:
    """Enough of the Rig interface for the judge's Python host and CardLine."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {CS: 0, SCK: 0, MOSI: 0, MISO: 0}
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


def model_run(cmds, clk_hz, card=None):
    """The judge's reference host, written the way TASK.md asks: (edges by
    name, t_end, outbox, card)."""
    card = card or Card()
    r = FakeRig(clk_hz)
    r.models.append(CardLine(card))
    h = half(clk_hz)
    out = []

    def xfer(b):
        got = 0
        for i in range(7, -1, -1):
            r.advance(2)
            r._put(MOSI, (b >> i) & 1)
            r.advance(h - 2)
            r._put(SCK, 1)
            r.advance(2)
            got = (got << 1) | r.level(MISO)
            r.advance(h - 2)
            r._put(SCK, 0)
        return got

    r.advance(4)
    r._put(CS, 1)
    r._put(MOSI, 1)
    r.advance(h)
    for _ in range(10):                       # 80 clocks with CS high (KT7.14)
        xfer(0xFF)
    for c in cmds:
        r.advance(h)
        r._put(CS, 0)
        r.advance(h)
        for b in token(c.idx, c.arg):
            xfer(b)
        r1 = 0xFF
        for _ in range(9):                    # NCR up to 8 (KT7.12)
            r1 = xfer(0xFF)
            if r1 < 0x80:
                break
        out.append(r1)
        if c.data is not None:
            xfer(0xFF)                        # NWR >= 1 byte
            xfer(0xFE)
            for b in c.data:
                xfer(b)
            crc = crc16(c.data)
            xfer(crc >> 8)
            xfer(crc & 0xFF)
            out.append(xfer(0xFF) & 0x1F)
            while xfer(0xFF) == 0x00:
                pass
        xfer(0xFF)                            # 8 clocks after the last reply
        r.advance(h)
        r._put(CS, 1)
    r.advance(4 * h)
    return {n: r.edges(p) for n, p in PINS.items()}, r.cycle, out, card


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
        r1.append(card_replies[i])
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


def timing_problems(ed, clk_hz, cmds):
    """The rules of TASK.md that the decoder does not check, on edge lists
    {"cs","sck","mosi","miso"}. Returns a list of problems."""
    p = []
    h, q = half(clk_hz), us(clk_hz)
    sck = ed["sck"]
    cs, mosi, miso = ed["cs"], ed["mosi"], ed["miso"]
    rises = [c for c, v in sck[1:] if v == 1]
    falls = [c for c, v in sck[1:] if v == 0]
    if sck[0][1] != 0:
        p.append("SCK is not low at reset")
    # SCK phases (KT7.13): every high and low phase between two edges >= h - 1
    # (the low phase from reset to the first rising edge is not measured)
    for (c0, v), (c1, _) in zip(sck[1:], sck[2:]):
        if c1 - c0 < h - 1:
            p.append("SCK %s for %d cycles at %d (min %d)" % ("high" if v else "low", c1 - c0, c0, h))
            break

    def next_rise(c):
        return next((r for r in rises if r >= c), None)

    def prev_fall(c):
        return max((f for f in falls if f <= c), default=None)

    # MOSI and CS change only while SCK is low, >= 1 us before the next rise
    for name, e in (("MOSI", mosi), ("CS", cs)):
        for c, _ in e[1:]:
            if _at(sck, c) != 0:
                p.append("%s changes at %d while SCK is high" % (name, c))
                break
            nr = next_rise(c)
            if nr is not None and nr - c < q:
                p.append("%s changes at %d, %d cycles before SCK rises (min %d)" % (name, c, nr - c, q))
                break
            if name == "CS":
                pf = prev_fall(c)
                if pf is not None and c - pf < q:
                    p.append("CS changes at %d, %d cycles after SCK falls (min %d)" % (c, c - pf, q))
                    break
    # power-up (KT7.14): CS high before any SCK edge, then >= 74 clocks with
    # CS and MOSI high before CS first falls
    cs_up = next((c for c, v in cs if v == 1), None)
    if cs_up is None:
        p.append("CS never goes high")
        return p
    if rises and rises[0] < cs_up:
        p.append("SCK rises at %d before CS first goes high at %d" % (rises[0], cs_up))
    first_fall = next((c for c, v in cs if v == 0 and c > cs_up), None)
    pre = [r for r in rises if cs_up < r < (first_fall if first_fall is not None else 1 << 62)
           and _at(mosi, r) == 1]
    if len(pre) < 74:
        p.append("%d SCK clocks with CS and MOSI high before the first command (min 74)" % len(pre))
    # transactions: one per CS-low window
    windows = []
    for (c0, v), nxt in zip(cs, cs[1:] + [(1 << 62, 1)]):
        if v == 0 and c0 >= cs_up:
            windows.append((c0, nxt[0]))
    tr = []
    for c0, c1 in windows:
        rr = [r for r in rises if c0 < r < c1]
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
            tr.append((c0, bys))
    if len(tr) != len(cmds):
        p.append("%d transactions (CS low with clocks) for %d commands" % (len(tr), len(cmds)))
    for (c0, bys), cmd in zip(tr, cmds):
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
    return p


# ---------------------------------------------------------------- running the firmware

def run_fw(clk_hz, cmds, path=None, card=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    card = card or Card()
    rig.add(CardLine(card))
    rig.send(inbox(cmds))
    n_out = len(cmds) + sum(1 for c in cmds if c.data is not None)
    byte = 16 * half(clk_hz)
    limit = (20 + 30 * len(cmds) + sum(len(c.data) for c in cmds if c.data)) * byte
    rig.run(until=lambda r: len(r.out[0]) >= n_out and r.level(CS) == 1, limit=limit)
    rig.run(cycles=2 * byte)
    return rig, card


def check_fw_recording(rig, card, cmds, tmp_path, name):
    vcd = rig.vcd(os.path.join(str(tmp_path), name), PINS)
    got, problems = decoded(vcd)
    assert not problems, problems[:5]
    exp = expected(cmds, card.replies)
    bad = judge(got, exp)
    assert not bad, "%s (decoder rows %s)" % (bad[:4], got["rows"])
    assert rig.out[0] == card.replies, "outbox %s, the card replied %s" % (
        bytes(rig.out[0]).hex(), bytes(card.replies).hex())


SEEDS = (1, 2)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad


def test_sdcard_spi_fits_nodefine():
    """keyerasm --check-timing with no -D: no LATE, UNBOUNDED or LIMIT line."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    bad = [ln for ln in out.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("seed", SEEDS)
def test_sdcard_spi_decodes(clk_hz, seed, tmp_path):
    cmds = session(seed)
    rig, card = run_fw(clk_hz, cmds, card=Card(100 + seed))
    check_fw_recording(rig, card, cmds, tmp_path, "fw.vcd")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_spi_timing(clk_hz):
    cmds = session(SEEDS[0])
    rig, card = run_fw(clk_hz, cmds, card=Card(101))
    ed = {n: rig.edges(p) for n, p in PINS.items()}
    p = timing_problems(ed, clk_hz, cmds)
    assert not p, p[:5]
    assert all(ok for _, _, ok in card.seen), "the card saw a wrong CRC7: %s" % card.seen
    assert all(ok for _, ok in card.blocks), "the card saw a wrong CRC16"


@pj.need_sigrok()
def test_sdcard_spi_broken(tmp_path):
    clk = pj.CLOCKS[0]
    cmds = session(SEEDS[0])
    rig, card = run_fw(clk, cmds, card=Card(101))
    exp = expected(cmds, card.replies)
    broken = break_first_arg(rig.edges(MOSI), rig.edges(SCK), rig.edges(CS))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken}))
    assert judge(got, exp), "the broken copy decodes to what was sent"


def break_first_arg(mosi, sck, cs):
    """Invert MOSI over the first argument byte of the first command: the
    second byte of the first CS-low window that carries clocks."""
    rises = [c for c, v in sck if v == 1]
    cs_up = next(c for c, v in cs if v == 1)
    c0 = next(c for c, v in cs if v == 0 and c > cs_up)
    rr = [r for r in rises if r > c0]
    return pj.invert(mosi, rr[7] + 1, rr[15] + 1)


@pj.need_sigrok()
def test_sdcard_spi_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    for seed in SEEDS:
        cmds = session(seed)
        ed, t_end, out, card = model_run(cmds, clk, Card(100 + seed))
        assert out == card.replies
        assert not timing_problems(ed, clk, cmds), timing_problems(ed, clk, cmds)[:5]
        got, problems = decoded(pj.write_vcd(tmp_path / ("m%d.vcd" % seed), clk, ed, t_end))
        assert not problems, problems[:5]
        bad = judge(got, expected(cmds, card.replies))
        assert not bad, (bad, got["rows"])
    broken = dict(ed, mosi=break_first_arg(ed["mosi"], ed["sck"], ed["cs"]))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert judge(got, expected(cmds, card.replies))


def test_sdcard_spi_selfcheck_crc():
    """The CRC routines against the standard's own examples (KT7.4)."""
    assert token(0, 0) == [0x40, 0, 0, 0, 0, 0x95]
    assert crc7([0x51, 0, 0, 0, 0]) == 0b0101010            # CMD17, argument 0
    assert crc7([0x11, 0, 0, 0x09, 0]) == 0b0110011         # the response of CMD17
    rng = random.Random(3)
    for n in (1, 2, 8, 512):
        data = bytes(rng.randrange(256) for _ in range(n))
        assert crc16(data) == remainder(data, 0x11021, 16)    # KT7.8, the definition itself
        assert crc7(data) == remainder(data, 0x89, 7)         # KT7.3


def remainder(data, poly, deg):
    """CRC[deg-1..0] = Remainder[(M(x) * x^deg) / G(x)], by long division."""
    m = int.from_bytes(data, "big") << deg
    for i in range(m.bit_length() - 1, deg - 1, -1):
        if (m >> i) & 1:
            m ^= poly << (i - deg)
    return m


@pj.need_sigrok()
def test_sdcard_spi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    cmds = session(SEEDS[0])
    rig, card = run_fw(pj.CLOCKS[0], cmds, path=str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert judge(got, expected(cmds, card.replies or [0] * 16))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): CMD16 with
    a block length of 4, then CMD24 writing 4 bytes. 15 inbox bytes. The
    card answers R1 = 0x00 to both."""
    clk = clk_hz
    cmds = [Cmd(16, 4, None), Cmd(24, 0x00000200, b"\x4b\x65\x79\xa5")]
    card = Card(seed=5, r1_choices=(0x00,))
    byte = 16 * half(clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        bad = judge(got, expected(cmds, [0x00, 0x00, 0x05]))
        assert not bad, "%s (decoder rows %s)" % (bad, got["rows"])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(cmds), models=[CardLine(card)],
                cycles=70 * byte, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_sdcard_spi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it,
    at RTL_CLK_HZ and at the bench's 50 MHz."""
    for clk in (RTL_CLK_HZ, 50_000_000):
        case = rtl_case(clk)
        rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        case["check"](rig)
