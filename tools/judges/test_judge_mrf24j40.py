"""Hidden judge, tier 2 T2-5: `mrf24j40` (Microchip MRF24J40 IEEE 802.15.4
radio), stacked on sigrok's `spi`.

Keyer is the radio's host: the SPI master. It turns host operations (short
or long register read or write) into the radio's SPI transactions (mode 0,
MSB first, CS active low, 250 kHz) and returns read bytes in its outbox. The
judge plays the radio on SDO with a register-file model (DS39776C, facts
KT5.*). sigrok's `spi` then `mrf24j40` must read every access, the TX frame
and the RX frame exactly, with no warning on either layer.

Pins (the catalogue's bench set, F-007): CS uio4 (pin 4, released at reset
so the pull-up holds it high), SCK uo5 (21), SDI uo6 (22, the radio's data
input), SDO ui3 (11, the radio's data output).
"""

import bisect
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "mrf24j40.s"
CS, SCK, SDI, SDO = 4, 21, 22, 11
PINS = {"cs": CS, "sck": SCK, "sdi": SDI, "sdo": SDO}
SCK_HZ = 250_000                 # judge's rate: the bench analyser samples at 1 MS/s
STACK = ["spi:clk=sck:mosi=sdi:miso=sdo:cs=cs:cpol=0:cpha=0:bitorder=msb-first:"
         "wordsize=8:cs_polarity=active-low", "mrf24j40"]

T_CSS_NS = 50          # KT5.12 param 70: CS low to SCK rising, min (judge asks one half period)
T_CSH_NS = 50          # KT5.12 param 83: CS high after the last SCK edge, min
T_DOV_NS = 50          # KT5.12 param 80: SDO valid after the SCK falling edge (the model's delay)
T_SU_NS = 50           # judge's rule: SDI stable this long before a rising SCK edge
FIRST_US = 50          # the first CS fall, measured from reset (cycle 0)
GAP_MIN_US, GAP_MAX_US = 2, 10     # CS high between two transactions of a run
SLACK_US = 8           # CS low may last bits * 4 us + this

OPS = ("sr", "sw", "lr", "lw")   # host op byte 0, 1, 2, 3


# ---------------------------------------------------------------- the radio's map

def _lists():
    """The decoder's own register names (data only), for the expected texts."""
    ns = {}
    with open(os.path.join(pj.DECODERS, "mrf24j40", "lists.py")) as f:
        exec(compile(f.read(), "lists.py", "exec"), ns)
    return ns["sregs"], ns["lregs"]


def sname(reg):
    return _lists()[0].get(reg, "illegal")


def lname(reg):
    """As the decoder names a long address (its handle_long)."""
    if reg >= 0x300:
        return "RX:%#x" % reg
    if reg >= 0x2C0:
        return "Reserved:%#x" % reg
    if reg >= 0x280:
        return "Security keys:%#x" % reg
    if reg >= 0x200:
        return _lists()[1].get(reg, "illegal")
    if reg >= 0x180:
        return "TX GTS2:%#x" % reg
    if reg >= 0x100:
        return "TX GTS1:%#x" % reg
    if reg >= 0x80:
        return "TX beacon:%#x" % reg
    return "TX:%#x" % reg


TXNCON, RXFLUSH, TXSTAT = 0x1B, 0x0D, 0x24


def short_pool():
    s, _ = _lists()
    names = [s[a] for a in range(64)]
    return [a for a in range(64) if names.count(s[a]) == 1 and a not in (TXNCON, RXFLUSH, TXSTAT)]


def long_pool():
    _, l_ = _lists()
    names = list(l_.values())
    ctl = [a for a, n in l_.items() if names.count(n) == 1]
    return list(range(0x80, 0x200)) + ctl + list(range(0x280, 0x2C0))


def registers(seed=77):
    """The radio's initial contents: {('s', a): byte} and {('l', a): byte}."""
    rng = random.Random(seed)
    regs = {("s", a): rng.randrange(256) for a in range(64)}
    regs.update({("l", a): rng.randrange(256) for a in range(0x390)})
    return regs


# ---------------------------------------------------------------- messages

def host_bytes(ops):
    """The host's bytes for thread 0's inbox."""
    out = []
    for k, a, d in ops:
        if k == "sr":
            out += [0, a]
        elif k == "sw":
            out += [1, a, d]
        elif k == "lr":
            out += [2, a & 0xFF, a >> 8]
        else:
            out += [3, a & 0xFF, a >> 8, d]
    return out


def sdi_bytes(op):
    """The bytes the firmware must put on SDI, X bits as 0 (KT5.6 to KT5.9)."""
    k, a, d = op
    if k == "sr":
        return [a << 1, 0]
    if k == "sw":
        return [(a << 1) | 1, d]
    w = (a << 5) | (0x10 if k == "lw" else 0)
    return [0x80 | (w >> 8), w & 0xFF, d if k == "lw" else 0]


def nbits(op):
    return 16 if op[0] in ("sr", "sw") else 24


def expect(ops, regs=None):
    """(access texts in order, TX frame texts, RX frame texts, read bytes)."""
    regs = dict(regs or registers())
    acc, txf, rxf, reads = [], [], [], []
    cache = {"tx": [], "rx": []}
    for k, a, d in ops:
        sp = "s" if k[0] == "s" else "l"
        name = sname(a) if sp == "s" else lname(a)
        if sp == "s":
            if k == "sw" and a == TXNCON and d & 1 and cache["tx"]:
                txf.append("TX frame: " + " ".join("%02X" % b for b in cache["tx"]))
                cache["tx"] = []
            if k == "sw" and a == RXFLUSH and d & 1 and cache["rx"]:
                rxf.append("RX frame: " + " ".join("%02X" % b for b in cache["rx"]))
                cache["rx"] = []
        if k[1] == "w":
            regs[(sp, a)] = d
            acc.append("%s: %#x" % (name, d))
        else:
            v = regs[(sp, a)]
            reads.append(v)
            acc.append("%s: %#x" % (name, v))
        if sp == "l" and name.startswith("TX:"):
            cache["tx"].append(d if k == "lw" else 0)
        if sp == "l" and name.startswith("RX:"):
            cache["rx"].append(regs[(sp, a)])
    return acc, txf, rxf, reads


def messages(seed=5):
    """Random accesses, a TX frame (TX Normal FIFO then TXNTRIG), an RX frame
    (RX FIFO reads then the RXFLUSH pointer reset), more random accesses."""
    rng = random.Random(seed)
    sp, lp = short_pool(), long_pool()

    def rand_ops(n):
        out = []
        for _ in range(n):
            k = rng.choice(OPS)
            a = rng.choice(sp if k[0] == "s" else lp)
            out.append((k, a, rng.randrange(256) if k[1] == "w" else 0))
        return out

    ops = rand_ops(8)
    m, n = rng.randrange(1, 4), rng.randrange(0, 4)           # KT5.11: header, payload lengths
    frame = [m, m + n] + [rng.randrange(256) for _ in range(m + n)]
    ops += [("lw", i, b) for i, b in enumerate(frame)] + [("sw", TXNCON, 0x01)]
    ops += [("lr", 0x300 + i, 0) for i in range(rng.randrange(1, 9))] + [("sw", RXFLUSH, 0x01)]
    ops += rand_ops(4)
    return ops


def half(clk_hz):
    return clk_hz // (2 * SCK_HZ)


def budget(ops, clk_hz):
    """Cycles the judge runs: the first CS fall, every transaction at its
    longest, the longest gap after each, and a tail."""
    us = FIRST_US + sum(nbits(o) * 4 + SLACK_US + GAP_MAX_US for o in ops) + 20
    return int(us * clk_hz // 1_000_000)


# ---------------------------------------------------------------- the radio model

class Radio:
    """The MRF24J40's SPI side on the pins (KT5.1 to KT5.10): samples SDI on
    rising SCK while CS is low, answers a read's data byte on SDO, MSB first,
    each bit T_DOV_NS after a falling SCK edge, holds SDO low otherwise, and
    keeps a register file. Written against the Rig interface (level,
    set_ext, cycle, cycles)."""

    def __init__(self, regs=None):
        self.regs = dict(regs or registers())
        self.prev = None
        self.sched = []
        self.n = self.shift = 0
        self.out = []
        self.space = self.addr = self.write = None

    def _start(self):
        self.n = self.shift = 0
        self.out = []
        self.space = self.addr = self.write = None

    def __call__(self, rig):
        c = rig.cycle
        while self.sched and self.sched[0][0] <= c:
            rig.set_ext(SDO, self.sched.pop(0)[1])
        cs, sck, sdi = rig.level(CS), rig.level(SCK), rig.level(SDI)
        if self.prev is None:
            self.prev = (cs, sck)
            return
        pcs, psck = self.prev
        self.prev = (cs, sck)
        dly = max(1, rig.cycles(T_DOV_NS))
        if cs != pcs:
            self._start()
            self.sched.append((c + dly, 0))
            return
        if cs:
            return
        if sck and not psck:
            self.shift = ((self.shift << 1) | sdi) & 0xFFFFFF
            self.n += 1
            if self.n == 8 and not self.shift & 0x80:
                self.space, self.addr, self.write = "s", (self.shift >> 1) & 0x3F, self.shift & 1
                if not self.write:
                    self.out = self._bits(self.regs[("s", self.addr)])
            elif self.n == 16 and self.space == "s":
                if self.write:
                    self.regs[("s", self.addr)] = self.shift & 0xFF
                self.space = None
            elif self.n == 16 and (self.shift >> 15) & 1:
                w = self.shift & 0xFFFF
                self.space, self.addr, self.write = "l", (w >> 5) & 0x3FF, (w >> 4) & 1
                if not self.write:
                    self.out = self._bits(self.regs.get(("l", self.addr), 0))
            elif self.n == 24 and self.space == "l":
                if self.write:
                    self.regs[("l", self.addr)] = self.shift & 0xFF
                self.space = None
        elif psck and not sck:
            self.sched.append((c + dly, self.out.pop(0) if self.out else 0))

    @staticmethod
    def _bits(v):
        return [(v >> (7 - i)) & 1 for i in range(8)]


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """sigrok's annotations of both layers."""
    return pj.decode(vcd, STACK)


def judge_decode(anns, ops, regs=None):
    """A list of problems (empty: the decoder read exactly what was meant)."""
    acc, txf, rxf, _ = expect(ops, regs)
    probs = []
    bad = [a for a in anns if a.row in ("Warnings", "Other") or "arning" in a.row
           or "deasserted" in a.text or "Misplaced" in a.text]
    if bad:
        probs.append("warning annotations: %s" % [(a.pd, a.row, a.text) for a in bad[:5]])
    mrf = [a for a in anns if a.pd.startswith("mrf24j40")]
    extra = [a for a in mrf if a.row not in ("Reads", "Writes", "TX frames", "RX frames")]
    if extra:
        probs.append("unexpected mrf24j40 rows: %s" % [(a.row, a.text) for a in extra[:5]])
    got = [a.text for a in sorted(mrf, key=lambda a: a.start) if a.row in ("Reads", "Writes")]
    if got != acc:
        i = next((i for i, (x, y) in enumerate(zip(got, acc)) if x != y), min(len(got), len(acc)))
        probs.append("accesses differ at %d: sigrok read %s, expected %s (%d vs %d; rows %s)"
                     % (i, got[i:i + 3], acc[i:i + 3], len(got), len(acc), pj.rows(anns)))
    for row, want in (("TX frames", txf), ("RX frames", rxf)):
        g = pj.texts(anns, row, "mrf24j40")
        if g != want:
            probs.append("%s: sigrok read %s, expected %s" % (row, g, want))
    return probs


def frames_of(cs_edges, t_end):
    """[(fall, rise)] of CS-low intervals; rise is None if CS stays low."""
    out = []
    lv0 = cs_edges[0][1]
    start = 0 if lv0 == 0 else None
    for c, v in cs_edges[1:]:
        if v == 0:
            start = c
        elif start is not None:
            out.append((start, c))
            start = None
    if start is not None:
        out.append((start, None))
    return out


def level_at(edges, c):
    """The level of an edge list after every change at cycles <= c."""
    i = bisect.bisect_right(edges, (c, 2)) - 1
    return edges[max(i, 0)][1]


def judge_timing(sig, ops, clk_hz, t_end):
    """Problems with the wire timing and the SDI bit stream, from the edge
    lists sig = {'cs','sck','sdi'}: the rules of TASK.md."""
    ns = lambda n: int(round(n * clk_hz / 1e9))          # noqa: E731
    us = lambda n: ns(n * 1000)                           # noqa: E731
    H = half(clk_hz)
    cs, sck, sdi = sig["cs"], sig["sck"], sig["sdi"]
    probs = []
    if cs[0][1] != 1:
        probs.append("CS is low at reset")
    fr = frames_of(cs, t_end)
    if len(fr) != len(ops):
        probs.append("%d CS-low transactions for %d operations" % (len(fr), len(ops)))
    if fr and fr[0][0] > us(FIRST_US):
        probs.append("first CS fall at %.1f us, after %d us" % (fr[0][0] * 1e6 / clk_hz, FIRST_US))
    rises = [c for c, v in sck[1:] if v == 1]
    falls = [c for c, v in sck[1:] if v == 0]
    if sck[0][1] != 0:
        probs.append("SCK high at reset")
    # SCK edges only inside CS-low intervals
    def inside(c):
        return any(f < c and (r is None or c < r) for f, r in fr)
    out_edges = [c for c, _ in sck[1:] if not inside(c)]
    if out_edges:
        probs.append("SCK changes while CS is high (or with CS) at cycles %s" % out_edges[:5])
    # SCK phases
    for (c0, v0), (c1, _) in zip(sck, sck[1:]):
        if c0 == 0 and v0 == 0:
            continue
        if v0 == 1 and c1 - c0 < H - 1:
            probs.append("SCK high %d cycles at %d (< %d)" % (c1 - c0, c0, H - 1))
        if v0 == 0 and inside(c0) and inside(c1) and c1 - c0 < H - 1:
            probs.append("SCK low %d cycles at %d (< %d)" % (c1 - c0, c0, H - 1))
    # SDI changes: SCK low, and not within T_SU_NS before a rising edge
    su = max(1, ns(T_SU_NS))
    for c, _ in sdi[1:]:
        if level_at(sck, c):
            probs.append("SDI changes at %d while SCK is high" % c)
        j = bisect.bisect_left(rises, c)
        nxt = rises[j] if j < len(rises) else None
        if nxt is not None and nxt - c < su:
            probs.append("SDI changes %d cycles before a rising SCK edge at %d" % (nxt - c, nxt))
    # per transaction
    for i, (f, r) in enumerate(fr):
        op = ops[i] if i < len(ops) else None
        rr = [c for c in rises if c > f and (r is None or c < r)]
        ff = [c for c in falls if c > f and (r is None or c < r)]
        if r is None:
            probs.append("transaction %d: CS never rises" % i)
            continue
        if op is not None and len(rr) != nbits(op):
            probs.append("transaction %d: %d SCK pulses, expected %d" % (i, len(rr), nbits(op)))
        if rr and rr[0] - f < H - 1:
            probs.append("transaction %d: CS fall to first SCK rise %d cycles (< %d)" % (i, rr[0] - f, H - 1))
        if ff and r - ff[-1] < max(1, ns(T_CSH_NS)):
            probs.append("transaction %d: CS rises %d cycles after the last SCK edge" % (i, r - ff[-1]))
        if op is not None and r - f > us(nbits(op) * 4 + SLACK_US):
            probs.append("transaction %d: CS low %.1f us (> %d)" % (i, (r - f) * 1e6 / clk_hz,
                                                                    nbits(op) * 4 + SLACK_US))
        if op is not None and len(rr) == nbits(op):
            bits = [level_at(sdi, c) for c in rr]
            got = [int("".join(map(str, bits[j:j + 8])), 2) for j in range(0, len(bits), 8)]
            want = sdi_bytes(op)
            if got != want:
                probs.append("transaction %d %s: SDI bytes %s, expected %s"
                             % (i, op, [hex(x) for x in got], [hex(x) for x in want]))
        if i + 1 < len(fr):
            gap = fr[i + 1][0] - r
            if gap < us(GAP_MIN_US) - 1 or gap > us(GAP_MAX_US):
                probs.append("CS high %.2f us between transactions %d and %d (allowed %d to %d us)"
                             % (gap * 1e6 / clk_hz, i, i + 1, GAP_MIN_US, GAP_MAX_US))
    return probs


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, ops=None, path=None):
    """The firmware on the golden model with the radio model on SDO; the
    standard run (messages(), the hand-in) is shared by the tests."""
    key = (clk_hz, path) if ops is None else None
    if key is not None and key in _RUNS:
        return _RUNS[key]
    out = _run_fw(clk_hz, ops, path)
    if key is not None:
        _RUNS[key] = out
    return out


def _run_fw(clk_hz, ops=None, path=None):
    ops = ops or messages()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    radio = rig.add(Radio())
    rig.send(host_bytes(ops))
    rig.run(cycles=budget(ops, clk_hz))
    return rig, ops, radio


def rig_sig(rig, edges=None):
    e = {n: rig.edges(p) for n, p in PINS.items()}
    e.update(edges or {})
    return e


class _Fake:
    """The Rig interface over a written waveform, to run the radio model on
    the judge's own master waveform."""

    def __init__(self, clk_hz, sig):
        self.clk_hz, self.sig, self.cycle = clk_hz, sig, 0
        self.idx = {n: 0 for n in sig}
        self.sdo = [(0, 0)]

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, n):
        return int(round(n * self.clk_hz / 1e9))

    def level(self, pin):
        n = {CS: "cs", SCK: "sck", SDI: "sdi"}[pin]
        e, i = self.sig[n], self.idx[n]
        while i + 1 < len(e) and e[i + 1][0] <= self.cycle:
            i += 1
        self.idx[n] = i
        return e[i][1]

    def set_ext(self, pin, v):
        if self.sdo[-1][1] != v:
            self.sdo.append((self.cycle + 1, v))       # on the pad after this cycle, as on the Rig


def model_wave(ops, clk_hz, regs=None, sdi_fn=sdi_bytes):
    """The judge's own master waveform, at the limits TASK.md gives (CS fall
    one half period before the first rise, the shortest CS gap), and the
    radio model's SDO answer. ({cs, sck, sdi, sdo}, t_end)."""
    H = half(clk_hz)
    us = lambda n: int(round(n * clk_hz / 1e6))           # noqa: E731
    cs, sck, sdi = [(0, 1)], [(0, 0)], [(0, 0)]

    def put(e, c, v):
        if e[-1][1] != v:
            e.append((c, v))

    t = us(10)
    for op in ops:
        put(cs, t, 0)
        bits = []
        for b in sdi_fn(op):
            bits += [(b >> (7 - i)) & 1 for i in range(8)]
        for i, v in enumerate(bits):
            put(sdi, t + 2 * H * i + 1, v)
            put(sck, t + 2 * H * i + H, 1)
            put(sck, t + 2 * H * (i + 1), 0)
        t += 2 * H * len(bits) + 1 + max(1, int(round(T_CSH_NS * clk_hz / 1e9)))
        put(cs, t, 1)
        t += us(GAP_MIN_US)
    t_end = t + us(10)
    sig = {"cs": cs, "sck": sck, "sdi": sdi}
    fake = _Fake(clk_hz, sig)
    radio = Radio(regs)
    for c in range(t_end):
        fake.cycle = c
        radio(fake)
    sig["sdo"] = fake.sdo
    return sig, t_end


# ---------------------------------------------------------------- fits

BAD_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _fits(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware has not been handed in)" % path)
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M), \
        "the source must define .equ CLK_HZ, 60000000"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not BAD_LINE.search(report), report
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                        path, "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert not BAD_LINE.search(p.stdout + p.stderr), p.stdout + p.stderr


def _need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware has not been handed in)" % pj.fw_path(FW))


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mrf24j40_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mrf24j40_decodes(clk_hz, tmp_path):
    _need_fw()
    rig, ops, _ = run_fw(clk_hz)
    anns = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
    probs = judge_decode(anns, ops)
    assert not probs, "\n".join(probs)
    reads = expect(ops)[3]
    assert rig.out[0] == reads, "outbox %s, the radio answered %s" % (bytes(rig.out[0]).hex(),
                                                                      bytes(reads).hex())


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_mrf24j40_timing(clk):
    _need_fw()
    rig, ops, _ = run_fw(clk)
    probs = judge_timing(rig_sig(rig), ops, clk, rig.cycle)
    assert not probs, "\n".join(probs[:12])


def _broken(sig, clk_hz):
    """SDI inverted for the second bit cell of the first transaction (the
    address's top bit)."""
    fr = frames_of(sig["cs"], None)
    rises = [c for c, v in sig["sck"][1:] if v == 1 and c > fr[0][0]]
    H = half(clk_hz)
    return pj.invert(sig["sdi"], rises[1] - H, rises[1] + H)


@pj.need_sigrok()
def test_mrf24j40_broken(tmp_path):
    _need_fw()
    clk = pj.CLOCKS[0]
    rig, ops, _ = run_fw(clk)
    sig = rig_sig(rig)
    anns = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdi": _broken(sig, clk)}))
    assert judge_decode(anns, ops), "a broken copy decoded to the same content"


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mrf24j40_selfcheck_model(clk_hz, tmp_path):
    ops = messages()
    sig, t_end = model_wave(ops, clk_hz)
    assert not judge_timing(sig, ops, clk_hz, t_end)
    anns = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end))
    probs = judge_decode(anns, ops)
    assert not probs, "\n".join(probs)
    assert pj.texts(anns, "TX frames", "mrf24j40") and pj.texts(anns, "RX frames", "mrf24j40")
    broken = dict(sig, sdi=_broken(sig, clk_hz))
    anns = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, broken, t_end))
    assert judge_decode(anns, ops)
    assert judge_timing(dict(sig, sdi=broken["sdi"]), ops, clk_hz, t_end)


def test_mrf24j40_selfcheck_timing():
    """The timing rules pass the judge's own waveform and catch a short CS
    lead, a fast SCK and X bits sent as 1."""
    clk = pj.CLOCKS[0]
    ops = messages()[:3]
    sig, t_end = model_wave(ops, clk)
    assert not judge_timing(sig, ops, clk, t_end)
    f0 = frames_of(sig["cs"], t_end)[0][0]
    late = [(c + half(clk) // 2 if c == f0 else c, v) for c, v in sig["cs"]]
    assert any("first SCK rise" in p for p in judge_timing(dict(sig, cs=late), ops, clk, t_end))
    fast, tf = model_wave(ops, clk // 2)           # 500 kHz SCK, judged at clk
    assert any("SCK high" in p for p in judge_timing(fast, ops, clk, tf))
    op = [("sr", 0x01, 0)]
    xs, tx = model_wave(op, clk, sdi_fn=lambda o: [sdi_bytes(o)[0], 0xFF])
    assert any("SDI bytes" in p for p in judge_timing(xs, op, clk, tx))
    glitch = [(0, 1), (2, 0), (4, 1)] + sig["cs"][1:]  # CS driven low for a slot at start
    assert any("transactions for" in p for p in judge_timing(dict(sig, cs=glitch), ops, clk, t_end))


@pj.need_sigrok()
def test_mrf24j40_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, ops, _ = run_fw(pj.CLOCKS[0], path=str(null))
    anns = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert judge_decode(anns, ops)


# PANIDL = 'K', a two-byte TX Normal FIFO frame (header length 1, frame
# length 2: KT5.11), TXNTRIG (KT5.13)
RTL_OPS = [("sw", 0x01, 0x4B), ("lw", 0x000, 0x01), ("lw", 0x001, 0x02), ("sw", TXNCON, 0x01)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz): writes only, so no
    model of the radio is needed: PANIDL, a two-byte TX Normal FIFO frame
    and TXNTRIG. sigrok must read the four writes and the TX frame."""
    clk = clk_hz
    ops = RTL_OPS
    inbox = host_bytes(ops)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            anns = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        probs = judge_decode(anns, ops)
        assert not probs, "\n".join(probs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox, models=[],
                cycles=budget(ops, clk), pins=dict(PINS), check=check)


class _Rec:
    """A recording offered the way the RTL Recorder and the bench's
    CaptureRig offer one: vcd(path, pins), ns, cycles, clk_hz."""

    def __init__(self, clk_hz, sig, t_end, res_ns=None):
        self.clk_hz, self.sig, self.t_end, self.res_ns = clk_hz, sig, t_end, res_ns

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, n):
        return int(round(n * self.clk_hz / 1e9))

    def edges(self, pin):
        return self.sig[{v: k for k, v in PINS.items()}[pin]]

    def vcd(self, path, pins, edges=None):
        sig = {n: self.sig[n] for n in pins}
        return pj.write_vcd(path, self.clk_hz, sig, self.t_end, self.res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,res_ns", [(60_000_000, None), (50_000_000, 1000)])
def test_mrf24j40_selfcheck_rtl_check(clk_hz, res_ns):
    """rtl_case's check passes the judge's own waveform of its message, also
    sampled at 1 us as the bench's analyser records it, and fails a broken copy."""
    case = rtl_case(clk_hz)
    ops = RTL_OPS
    assert host_bytes(ops) == case["inbox"] and len(case["inbox"]) <= 16
    sig, t_end = model_wave(ops, clk_hz)
    assert t_end <= case["cycles"]
    case["check"](_Rec(clk_hz, sig, t_end, res_ns))
    with pytest.raises(AssertionError):
        case["check"](_Rec(clk_hz, dict(sig, sdi=_broken(sig, clk_hz)), t_end, res_ns))


@pj.need_sigrok()
def test_mrf24j40_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    _need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
