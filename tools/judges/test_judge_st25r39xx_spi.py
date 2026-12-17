"""Judge for catalogue tier 2, T17: st25r39xx_spi (docs/FACTORY.md).

Keyer is the microcontroller of an STMicroelectronics ST25R3916 NFC reader
IC: the SPI master. It takes transactions from thread 0's inbox, clocks
each one out as one BSS frame (SPI clock polarity 0, phase 1, MSB first,
SCLK 250 kHz) and puts every byte it reads on MISO into its outbox. The
judge plays the ST25R3916 on the pins (a Python model of its register
spaces, FIFO and PT_memory answering on MISO). sigrok's `spi` decoder,
with sigrok's `st25r39xx_spi` stacked on it, must read every transaction
with no warning; the outbox must hold what the model answered.

Pins (the catalogue's bench set, F-007): SCLK uo5, MOSI uo6, BSS uo7,
MISO ui3. Sources: the task sheet's facts KT17.n (facts.md).
"""

import collections
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "st25r39xx_spi.s"
SCLK, MOSI, BSS, MISO = 21, 22, 23, 11          # uo5, uo6, uo7, ui3
PINS = {"sclk": SCLK, "mosi": MOSI, "bss": BSS, "miso": MISO}
F_SCLK = 250_000            # Keyer's choice: at most 10 MHz (KT17.8); 250 kHz for the 1 MS/s bench
TDOD_NS = 70                # data out delay after SCLK rises, max (KT17.9)
CHIP_SEED = 3916            # the model's power-up contents
STACK = ["spi:clk=sclk:miso=miso:mosi=mosi:cs=bss:cpol=0:cpha=1", "st25r39xx_spi"]
SLACK = 4                   # cycles a phase may fall short of H

PREFIX = {0xFB: "B", 0xFC: "T"}                  # Space-B access, Test access (KT17.5, KT17.6)
PT_BASE = {0xA0: 0, 0xA8: 15, 0xAC: 36}          # PT_memory loads (KT17.4, KT17.12)
# Direct commands the judge sends: immediate ones with no interrupt at the
# end and no change of the SPI's meaning (Table 13, KT17.7): not C8 C9 D3 D6
# D9 DD DE DF (a process with an IRQ), DC (transparent mode), FA (RFU).
COMMANDS = (0xC0, 0xC1, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xCD, 0xCE, 0xD0, 0xD1,
            0xD2, 0xD5, 0xD8, 0xDA, 0xDB, 0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE8)
SPACE_B = (0x05, 0x06, 0x0B, 0x0C, 0x0D, 0x0F, 0x15, 0x28, 0x29, 0x2A, 0x2B, 0x2C,
           0x30, 0x31, 0x32, 0x33)               # Table 18 (KT17.13)
TEST_REGS = (0x01,)                               # Analog test and observation register 1


def half(clk_hz):
    """H: cycles per SCLK half period."""
    return clk_hz // (2 * F_SCLK)


# ---------------------------------------------------------------- transactions

Tr = collections.namedtuple("Tr", "prefix op data n")   # data: bytes written; n: bytes read


def is_read(op):
    return 0x40 <= op <= 0x7F or op in (0x9F, 0xBF)


def is_cmd(op):
    return op >= 0xC0


def host_bytes(tr):
    """What the host puts in thread 0's inbox for one transaction."""
    out = [tr.prefix] if tr.prefix is not None else []
    out.append(tr.op)
    if is_cmd(tr.op):
        return out
    if is_read(tr.op):
        return out + [tr.n]
    return out + [len(tr.data)] + list(tr.data)


def frame_mosi(tr):
    """The MOSI bytes of the transaction's BSS frame (0 while reading)."""
    out = [tr.prefix] if tr.prefix is not None else []
    out.append(tr.op)
    if is_cmd(tr.op):
        return out
    if is_read(tr.op):
        return out + [0] * tr.n
    return out + list(tr.data)


class Chip:
    """The ST25R3916's SPI side, byte by byte: register space A, space B,
    test registers, the FIFO and the PT_memory (KT17.3 to KT17.6, KT17.10 to
    KT17.12). Direct commands do nothing but Clear FIFO; the model is not
    the RF front end."""

    def __init__(self, seed=CHIP_SEED):
        rng = random.Random(seed)
        self.mem = {s: [rng.randrange(256) for _ in range(64)] for s in "ABT"}
        self.pt = [rng.randrange(256) for _ in range(48)]
        self.fifo = collections.deque()
        self.begin()

    def begin(self):
        """BSS fell."""
        self.space, self.mode, self.addr = "A", None, 0

    def take(self, b):
        """A MOSI byte was clocked in (its eighth falling edge)."""
        if self.mode is None:
            if b in PREFIX and self.space == "A":
                self.space = PREFIX[b]
            elif b < 0x40:
                self.mode, self.addr = "w", b
            elif b < 0x80:
                self.mode, self.addr = "r", b & 0x3F
            elif b == 0x80:
                self.mode = "fw"
            elif b == 0x9F:
                self.mode = "fr"
            elif b in PT_BASE:
                self.mode, self.addr = "pw", PT_BASE[b]
            elif b == 0xBF:
                self.mode, self.addr = "pr", 0
            else:
                self.mode = "cmd"
                if b == 0xDB:
                    self.fifo.clear()
        elif self.mode == "w":
            if self.addr < 64:
                self.mem[self.space][self.addr] = b
            self.addr += 1
        elif self.mode == "fw":
            if len(self.fifo) < 512:
                self.fifo.append(b)
        elif self.mode == "pw":
            if self.addr < 48:
                self.pt[self.addr] = b
            self.addr += 1

    def out(self):
        """The byte the chip shifts out during the next byte, or None
        (MISO in tristate). Asked at that byte's first rising edge."""
        if self.mode == "r":
            v = self.mem[self.space][self.addr] if self.addr < 64 else 0
            self.addr += 1
            return v
        if self.mode == "fr":
            return self.fifo.popleft() if self.fifo else 0
        if self.mode == "pr":
            v = self.pt[self.addr] if self.addr < 48 else 0
            self.addr += 1
            return v
        return None

    def frame(self, mosi):
        """One whole frame: the MISO bytes (0 for tristate)."""
        self.begin()
        miso = []
        for b in mosi:
            v = self.out()
            miso.append(0 if v is None else v)
            self.take(b)
        return miso


def expected(trs, seed=CHIP_SEED):
    """(records, outbox): what st25r39xx_spi must show for each transaction,
    as (kind, address or name, data bytes), and the bytes read."""
    chip = Chip(seed)
    recs, outbox = [], []
    for tr in trs:
        miso = chip.frame(frame_mosi(tr))
        k = len(frame_mosi(tr)) - (tr.n if is_read(tr.op) else len(tr.data or b""))
        if is_cmd(tr.op):
            recs.append(("Cmd", tr.op, b""))
            continue
        if is_read(tr.op):
            data = bytes(miso[k:])
            outbox += list(data)
        else:
            data = bytes(tr.data)
        sfx = PREFIX.get(tr.prefix, "")
        if tr.op == 0x80:
            recs.append(("FIFOW", None, data))
        elif tr.op == 0x9F:
            recs.append(("FIFOR", None, data))
        elif tr.op >= 0x80:
            recs.append(("Read" if is_read(tr.op) else "Write", tr.op, data))
        else:
            recs.append(("Read" + sfx if is_read(tr.op) else "Write" + sfx, tr.op & 0x3F, data))
    return recs, bytes(outbox)


def transactions(seed=17, extra=8):
    """Random transactions of every kind the decoder shows (each kind at
    least once, three direct commands, then `extra` more), 1 to 8 data
    bytes; the first is a write of the Operation control register (en)."""
    rng = random.Random(seed)
    chip = Chip()
    kinds = ["w", "r", "cmd", "cmd", "cmd", "fw", "fr", "pw", "pr", "wb", "rb", "wt", "rt"]
    kinds += [rng.choice(kinds) for _ in range(extra)]
    rng.shuffle(kinds)
    trs = [Tr(None, 0x02, b"\x80", 0)]
    for k in kinds:
        n = rng.randrange(1, 9)
        data = bytes(rng.randrange(256) for _ in range(n))
        if k == "fr" and not chip.fifo:
            trs.append(Tr(None, 0x80, data, 0))
            chip.frame(frame_mosi(trs[-1]))
        if k == "w":
            tr = Tr(None, rng.randrange(64 - n + 1), data, 0)
        elif k == "r":
            tr = Tr(None, 0x40 | rng.randrange(64 - n + 1), None, n)
        elif k == "cmd":
            tr = Tr(None, rng.choice(COMMANDS), None, 0)
        elif k == "fw":
            tr = Tr(None, 0x80, data, 0)
        elif k == "fr":
            tr = Tr(None, 0x9F, None, rng.randrange(1, min(8, len(chip.fifo)) + 1))
        elif k == "pw":
            op = rng.choice(sorted(PT_BASE))
            tr = Tr(None, op, data[:48 - PT_BASE[op]], 0)
        elif k == "pr":
            tr = Tr(None, 0xBF, None, n)
        elif k == "wb":
            tr = Tr(0xFB, rng.choice(SPACE_B), data[:2], 0)
        elif k == "rb":
            tr = Tr(0xFB, 0x40 | rng.choice(SPACE_B), None, rng.randrange(1, 3))
        elif k == "wt":
            tr = Tr(0xFC, TEST_REGS[0], data[:1], 0)
        else:
            tr = Tr(0xFC, 0x40 | TEST_REGS[0], None, 1)
        chip.frame(frame_mosi(tr))
        trs.append(tr)
    return trs


def nominal(trs, clk_hz):
    """Cycles of the frames at 250 kHz: 16 half periods per byte and 4 per
    frame (BSS setup, hold and the gap)."""
    return sum(16 * len(frame_mosi(t)) + 4 for t in trs) * half(clk_hz)


def run_cycles(trs, clk_hz):
    """The run length TASK.md states: 1.5 x nominal + 200 us."""
    return nominal(trs, clk_hz) * 3 // 2 + clk_hz // 5000


# ---------------------------------------------------------------- the chip on the pins

class PinChip:
    """The ST25R3916 as a line model (Rig interface only): samples MOSI on
    SCLK's falling edge, updates MISO TDOD after the rising edge, MISO 0
    (tristate, pull-down) outside read data (KT17.1, KT17.9, KT17.14)."""

    def __init__(self, seed=CHIP_SEED):
        self.chip = Chip(seed)
        self.bss = self.sclk = None
        self.pend = None
        self.bits = self.sh = 0
        self.cur = None

    def __call__(self, rig):
        bss, sclk = rig.level(BSS), rig.level(SCLK)
        if self.pend is not None and rig.cycle >= self.pend[0]:
            rig.set_ext(MISO, self.pend[1])
            self.pend = None
        if self.bss is not None:
            if bss and not self.bss:
                self.pend = None
                rig.set_ext(MISO, 0)
            elif self.bss and not bss:
                self.chip.begin()
                self.bits = self.sh = 0
                self.cur = None
            elif not bss:
                if sclk and not self.sclk:
                    if self.bits == 0:
                        self.cur = self.chip.out()
                    if self.cur is not None:
                        self.pend = (rig.cycle + max(1, rig.cycles(TDOD_NS)),
                                     (self.cur >> (7 - self.bits)) & 1)
                elif self.sclk and not sclk:
                    self.sh = (self.sh << 1) | rig.level(MOSI)
                    self.bits += 1
                    if self.bits == 8:
                        self.chip.take(self.sh)
                        self.bits = self.sh = 0
        self.bss, self.sclk = bss, sclk


def model_edges(trs, clk_hz, seed=CHIP_SEED, phase=None, gap=None, lead=0):
    """The judge's own waveform of the transactions: BSS raised at cycle 2,
    every SCLK phase, BSS setup and hold `phase` cycles (H by default),
    BSS high `gap` cycles between frames (2H), MOSI set `lead` cycles
    before each rising edge, MISO TDOD after it."""
    h = half(clk_hz)
    phase = h if phase is None else phase
    gap = 2 * h if gap is None else gap
    d = max(1, round(TDOD_NS * clk_hz / 1e9))
    chip = Chip(seed)
    sig = {n: [(0, 0)] for n in PINS}

    def put(n, c, v):
        if sig[n][-1][1] != v:
            sig[n].append((c, v))
    t = 2
    put("bss", t, 1)
    t += gap
    for tr in trs:
        mosi = frame_mosi(tr)
        miso = chip.frame(mosi)
        first_read = len(mosi) - tr.n if is_read(tr.op) else len(mosi)
        put("bss", t, 0)
        t += phase
        for i, b in enumerate(mosi):
            for k in range(8):
                put("mosi", t - lead, (b >> (7 - k)) & 1)
                put("sclk", t, 1)
                if i >= first_read:
                    put("miso", t + d, (miso[i] >> (7 - k)) & 1)
                t += phase
                put("sclk", t, 0)
                t += phase
        put("bss", t, 1)
        put("miso", t, 0)
        t += gap
    return sig, t


# ---------------------------------------------------------------- judging

_REG = re.compile(r"^(Write|Read|WriteB|ReadB|WriteT|ReadT): \S+ \(([0-9A-F]{2})\) = ([0-9A-F ]+)$")
_FIFO = re.compile(r"^(FIFOW|FIFOR): ([0-9A-F ]+)$")
_CMD = re.compile(r"^Cmd (.+)$")


def command_names():
    """The decoder's own names of the direct commands (its lists.py)."""
    ns = {}
    exec(pj.decoder_source("st25r39xx_spi", "lists.py"), ns)
    return ns["dir_cmd"]


def decoded(vcd):
    """(records, problems): st25r39xx_spi's annotations as (kind, address
    or command name, bytes), and every warning of either layer."""
    anns = pj.decode(vcd, STACK)
    recs, problems = [], []
    for a in anns:
        if "arning" in a.row or "Other" in a.row or "arning" in a.text:
            problems.append(a)
            continue
        if not a.pd.startswith("st25r39xx_spi"):
            continue
        if any(w in a.text for w in ("Unknown", "Unhandled", "TODO", "Missing", "Excess")):
            problems.append(a)
            continue
        m = _REG.match(a.text)
        if m:
            recs.append((m.group(1), int(m.group(2), 16), bytes.fromhex(m.group(3))))
            continue
        m = _FIFO.match(a.text)
        if m:
            recs.append((m.group(1), None, bytes.fromhex(m.group(2))))
            continue
        m = _CMD.match(a.text)
        if m:
            recs.append(("Cmd", m.group(1), b""))
            continue
        problems.append(a)
    return recs, problems


def named(recs):
    """Expected records with each direct command's code replaced by the
    decoder's name for it."""
    names = command_names()
    return [("Cmd", names[a], d) if k == "Cmd" else (k, a, d) for k, a, d in recs]


def judge(vcd, trs, seed=CHIP_SEED):
    """Assert the recording decodes to exactly the transactions."""
    want, _ = expected(trs, seed)
    got, problems = decoded(vcd)
    assert not problems, problems[:5]
    want = named(want)
    assert got == want, "decoder read %s,\nexpected %s" % (got[:20], want[:20])


def timing_problems(sig, clk_hz):
    """The limits the decoder does not check, on edge lists {name: [(cycle,
    level)]} of sclk, mosi and bss: returns a list of problems (empty =
    pass). H = cycles per half period of 250 kHz."""
    h = half(clk_hz)
    lo = h - SLACK
    bad = []
    bss = sig["bss"]
    rises = [c for c, v in bss if v == 1]
    if not rises:
        return ["BSS never rises"]
    first = rises[0]
    frames = []                                   # (fall, rise)
    pend = None
    for c, v in bss:
        if c < first:
            continue
        if v == 0:
            pend = c
        elif pend is not None:
            frames.append((pend, c))
            pend = None
    if pend is not None:
        bad.append("BSS still low at the end of the run (frame from cycle %d)" % pend)
        frames.append((pend, 1 << 62))
    # BSS high gaps: the first rise to the first fall, then between frames
    highs = [(first, frames[0][0])] if frames else []
    highs += [(a[1], b[0]) for a, b in zip(frames, frames[1:])]
    for a, b in highs:
        if b - a < lo:
            bad.append("BSS high for %d cycles at %d (at least %d)" % (b - a, a, lo))
    sclk = sig["sclk"]
    if sclk[0][1] != 0:
        bad.append("SCLK not low at reset")
    inside = {}
    for c, v in sclk[1:]:
        f = next((fr for fr in frames if fr[0] < c < fr[1]), None)
        if f is None:
            bad.append("SCLK edge at cycle %d outside a frame (BSS high, at a BSS edge or before "
                       "BSS first rises)" % c)
            continue
        inside.setdefault(f, []).append((c, v))
    falls_all = []
    for f in frames:
        e = inside.get(f, [])
        if not e:
            bad.append("frame at %d has no SCLK edge" % f[0])
            continue
        if e[0][1] != 1 or e[-1][1] != 0:
            bad.append("frame at %d: SCLK not low at a BSS edge" % f[0])
            continue
        n = len(e) // 2
        if n % 8:
            bad.append("frame at %d: %d SCLK pulses, not whole bytes" % (f[0], n))
        pts = [f[0]] + [c for c, _ in e] + [f[1]]
        for a, b in zip(pts, pts[1:]):
            if b - a < lo:
                bad.append("frame at %d: phase of %d cycles at %d (at least %d)" % (f[0], b - a, a, lo))
                break
        falls_all += [c for c, v in e if v == 0]
    w = h // 2
    mo = [c for c, _ in sig["mosi"][1:]]
    for fc in falls_all:
        for c in mo:
            if fc - w < c < fc + w:
                bad.append("MOSI changes at %d, %d cycles from the SCLK fall at %d (keep %d)" % (c, c - fc, fc, w))
                break
    return bad


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, trs, path=None, seed=CHIP_SEED):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.add(PinChip(seed))
    for tr in trs:
        rig.send(host_bytes(tr))
    rig.run(cycles=run_cycles(trs, clk_hz))
    return rig


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (KEYER_FW_DIR or fw/)" % pj.fw_path(FW))


def sig_of(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


FAULT_LINE = re.compile(r"^\s*(?:LATE|UNBOUNDED|LIMIT)\b.*$", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_st25r39xx_spi_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = FAULT_LINE.findall(report)
    assert not bad, "no LATE, UNBOUNDED or LIMIT line, waived or not: %s" % bad


def test_st25r39xx_spi_fits_default_clock():
    """--check-timing with no -D (the file's own .equ CLK_HZ)."""
    need_fw()
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    report = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, report
    bad = FAULT_LINE.findall(report)
    assert not bad, "no LATE, UNBOUNDED or LIMIT line, waived or not: %s" % bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_st25r39xx_spi_decodes(clk_hz, tmp_path):
    need_fw()
    trs = transactions()
    rig = run_fw(clk_hz, trs)
    judge(rig.vcd(tmp_path / "d.vcd", PINS), trs)
    _, outbox = expected(trs)
    got = bytes(rig.out[0])
    assert got == outbox, "outbox %s, the chip answered %s" % (got.hex(), outbox.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_st25r39xx_spi_timing(clk_hz):
    need_fw()
    trs = transactions()
    rig = run_fw(clk_hz, trs)
    bad = timing_problems(sig_of(rig), clk_hz)
    assert not bad, bad[:8]
    falls = [c for c, v in rig.edges(BSS)[1:] if v == 0]
    assert len(falls) == len(trs), "%d frames for %d transactions" % (len(falls), len(trs))


def broken_mosi(sig, clk_hz):
    """MOSI inverted around the 7th falling edge of the first frame (bit C1
    of its first byte)."""
    first = next(c for c, v in sig["bss"] if v == 1)
    fall = next(c for c, v in sig["bss"] if v == 0 and c > first)
    falls = [c for c, v in sig["sclk"] if v == 0 and c > fall]
    h = half(clk_hz)
    return pj.invert(sig["mosi"], falls[6] - h // 2, falls[6] + h // 2)


@pj.need_sigrok()
def test_st25r39xx_spi_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    trs = transactions()
    rig = run_fw(clk, trs)
    broken = broken_mosi(sig_of(rig), clk)
    with pytest.raises(AssertionError):
        judge(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken}), trs)


@pj.need_sigrok()
def test_st25r39xx_spi_selfcheck_model(tmp_path):
    """The judge's waveform passes the decode and timing checks at both
    clocks, at the nominal timing and at the sheet's limits (phases, BSS
    setup, hold and gap H - 4 cycles, MOSI changing H/2 after a falling
    edge), also sampled at 1 MS/s as the bench records; broken copies fail."""
    trs = transactions()
    for clk in pj.CLOCKS:
        h, w = half(clk), half(clk) // 2
        for kw, res in (({}, None), (dict(phase=h - SLACK, gap=h - SLACK, lead=h - SLACK - w), None),
                        (dict(phase=h - SLACK, gap=h - SLACK, lead=h - SLACK - w), 1000)):
            sig, t_end = model_edges(trs, clk, **kw)
            assert timing_problems(sig, clk) == [], (kw, timing_problems(sig, clk)[:4])
            judge(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end, res), trs)
            assert t_end < run_cycles(trs, clk)
        sig, t_end = model_edges(trs, clk)
        broken = dict(sig, mosi=broken_mosi(sig, clk))
        with pytest.raises(AssertionError):
            judge(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end), trs)
    # each timing rule catches a waveform one cycle past its limit
    clk = pj.CLOCKS[0]
    h, w = half(clk), half(clk) // 2
    for kw in (dict(phase=h - SLACK - 1), dict(gap=h - SLACK - 1), dict(lead=h - w + 1)):
        sig, _ = model_edges(trs[:3], clk, **kw)
        assert timing_problems(sig, clk), kw
    sig, _ = model_edges(trs[:3], clk)
    stray = sorted(sig["sclk"] + [(3, 1), (4, 0)])
    assert timing_problems(dict(sig, sclk=stray), clk)
    # rtl_case's check passes the model waveform at the bench clock, sampled at 1 MS/s
    for clk in (pj.CLOCKS[0], 50_000_000):
        case = rtl_case(clk)
        sig, t_end = model_edges(RTL_TRS, clk)
        assert t_end < case["cycles"] < 200_000

        class Rec:
            clk_hz = clk

            def vcd(self, path, pins, edges=None):
                return pj.write_vcd(path, clk, sig, t_end, 1000)
        case["check"](Rec())


class _Replay:
    """Just enough of the Rig interface to drive a line model from edge
    lists: level(), cycle, set_ext(), cycles()."""

    def __init__(self, sig, clk_hz):
        self.sig, self.clk_hz, self.cycle = sig, clk_hz, 0
        self.lv = {p: 0 for p in PINS.values()}
        self.miso = [(0, 0)]

    def level(self, p):
        return self.lv[p]

    def set_ext(self, p, v):
        assert p == MISO
        if self.miso[-1][1] != v:
            self.miso.append((self.cycle, v))

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def run(self, model, t_end):
        ev = sorted((c, PINS[n], v) for n in ("sclk", "mosi", "bss") for c, v in self.sig[n])
        i = 0
        for c in range(t_end):
            self.cycle = c
            model(self)
            while i < len(ev) and ev[i][0] <= c:
                self.lv[ev[i][1]] = ev[i][2]
                i += 1
        return self.miso


def test_st25r39xx_spi_selfcheck_pins():
    """The line model (PinChip) answers the model waveform's MOSI with the
    same MISO, edge for edge to within a cycle, as the pure model: the chip
    the firmware meets is the chip the judge expects."""
    clk = pj.CLOCKS[0]
    trs = transactions()
    sig, t_end = model_edges(trs, clk)
    got = _Replay(sig, clk).run(PinChip(), t_end)
    want = sig["miso"]
    assert [v for _, v in got] == [v for _, v in want]
    assert all(abs(a[0] - b[0]) <= 2 for a, b in zip(got, want)), list(zip(got, want))[:10]


@pj.need_sigrok()
def test_st25r39xx_spi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    trs = transactions()
    rig = run_fw(pj.CLOCKS[0], trs, str(null))
    with pytest.raises(AssertionError):
        judge(rig.vcd(tmp_path / "n.vcd", PINS), trs)


RTL_TRS = [Tr(None, 0x01, b"\x80", 0), Tr(None, 0x7F, None, 1), Tr(None, 0xDB, None, 0),
           Tr(None, 0x80, b"\xa5\x5a", 0), Tr(None, 0x9F, None, 2), Tr(0xFB, 0x45, None, 1)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): six transactions, one
    of each family, 15 inbox bytes."""
    clk = clk_hz
    trs = list(RTL_TRS)
    inbox = [b for t in trs for b in host_bytes(t)]
    assert len(inbox) <= 16

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), trs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox, models=[PinChip()],
                cycles=run_cycles(trs, clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_st25r39xx_spi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
