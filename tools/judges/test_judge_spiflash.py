"""Judge of catalogue protocol T2-50, spiflash (SPI NOR flash, xx25 series):
Keyer is the SPI master of a flash chip. For every message it sends WREN,
Page Program (PP) with the message's address and data, polls Read Status
Register (RDSR) until the chip's Write In Progress bit (WIP) is 0, reads the
bytes back with READ and puts them in thread 0's outbox. The other side is
the judge's model of the chip (FlashModel) on the pins.

Sources: facts.md (KT50.n rows); the task sheet is TASK.md.

Pins (the catalogue's bench set, F-007): CS# uio4 (pin 4, held high by the
pull-up from reset), SCK uo5 (pin 21), MOSI uo6 (pin 22), MISO ui3 (pin 11,
driven by the model).

The recording is decoded by sigrok's `spi` (mode 0, MSB first, 8-bit words,
CS# active low) stacked with `spiflash` (chip macronix_mx25l1605d) at the
pinned commit; the content compared is spiflash's Commands row.
"""

import bisect
import functools
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "spiflash.s"
CS, SCK, MOSI, MISO = 4, 21, 22, 11          # uio4, uo5, uo6, ui3
PINS = {"cs": CS, "sck": SCK, "mosi": MOSI, "miso": MISO}

SCK_HZ = 1_000_000           # the firmware's default (.equ SCK_HZ, 1000000)
BENCH_SCK_HZ = 250_000       # rtl_case at the board's 50 MHz: the AD3 records at 1 MS/s
SLOW_SCK_HZ = 250_000        # test_spiflash_timing: the firmware honours -D SCK_HZ
FMIN_HZ = 10_000             # KT50.12: fC and fR are at least 10 kHz (MX25L1605D)
TSHSL_NS = 40                # KT50.14: CS# deselect time
RUN_US = 5000                # a decode run: 5 ms of wire time from reset
RTL_RUN_US = {1_000_000: 500, 250_000: 1600}   # rtl_case's run at each SCK_HZ
BUSY_US = (40, 8, 120, 25)   # the model's WIP time after each PP, in turn
RTL_BUSY_US = 20

WREN, PP, READ, RDSR = 0x06, 0x02, 0x03, 0x05
CHIP = "macronix_mx25l1605d"
STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=cs:cpol=0:cpha=0:bitorder=msb-first:wordsize=8"
         ":cs_polarity=active-low", "spiflash:chip=%s:format=hex" % CHIP]


def half(clk_hz, sck_hz=SCK_HZ):
    """HALF of TASK.md: cycles in half an SCK period."""
    return clk_hz // (2 * sck_hz)


# ---------------------------------------------------------------- messages

class Msg:
    def __init__(self, addr, data):
        self.addr, self.data = addr, bytes(data)

    def inbox(self):
        return [len(self.data), (self.addr >> 16) & 0xFF, (self.addr >> 8) & 0xFF, self.addr & 0xFF] + list(self.data)

    def __repr__(self):
        return "Msg(0x%06x, %s)" % (self.addr, self.data.hex())


def messages():
    """Four messages of 1 to 8 random bytes, each inside one 256-byte page of
    its own (KT50.7: PP wraps inside the page), addresses below 2 MiB
    (MX25L1605D, 16 Mbit)."""
    rng = random.Random(50)
    lens = [8, 1] + [rng.randrange(1, 9) for _ in range(2)]
    pages = rng.sample(range(0x2000), len(lens))
    out = []
    for n, p in zip(lens, pages):
        off = rng.randrange(0, 257 - n)
        out.append(Msg(p * 256 + off, [rng.randrange(256) for _ in range(n)]))
    return out


def inbox(msgs):
    return [b for m in msgs for b in m.inbox()]


def readback(msgs):
    return b"".join(m.data for m in msgs)


RTL_MSG = Msg(0x012340, b"Keyer!")


# ---------------------------------------------------------------- the chip

class FlashModel:
    """The judge's SPI flash on the pins, written against the Rig interface
    (rig.cycle, rig.level, rig.set_ext, rig.cycles). Mode 0: MOSI is sampled
    at each SCK rise, MISO changes at each SCK fall (KT50.2). Memory starts
    erased (0xFF); PP clears bits (KT50.17) after WREN set WEL (KT50.5) and
    makes WIP 1 for the next busy time (KT50.8); while WIP is 1 every command
    but RDSR is ignored (KT50.11). `errors` lists what a real chip would
    reject or ignore; `frames` logs every frame (cmd, start, end, bytes in,
    bytes out)."""

    def __init__(self, busy_us=BUSY_US):
        self.busy_us = list(busy_us)
        self.mem = {}
        self.wel = 0
        self.busy_until = -1
        self.n_pp = 0
        self.errors = []
        self.frames = []
        self.cs = self.sck = None

    def busy(self, c):
        return c < self.busy_until

    def __call__(self, rig):
        c = rig.cycle
        cs, sck, mosi = rig.level(CS), rig.level(SCK), rig.level(MOSI)
        if self.cs is None:
            self.cs, self.sck = cs, sck
            rig.set_ext(MISO, 0)
            if cs == 0:
                self.errors.append("CS# low at reset")
                self._begin(c)
            return
        if cs != self.cs:
            if cs == 0:
                self._begin(c)
            else:
                self._end(c, rig)
        if cs == 0 and sck != self.sck:
            if sck == 1:
                self._rise(mosi)
            else:
                self._fall(c, rig)
        self.cs, self.sck = cs, sck

    def _begin(self, c):
        self.start, self.bits, self.cur, self.rx, self.tx = c, 0, 0, [], []
        self.was_busy = self.busy(c)
        self.outbyte = 0

    def _rise(self, mosi):
        self.cur = ((self.cur << 1) | mosi) & 0xFF
        self.bits += 1
        if self.bits % 8 == 0:
            self.rx.append(self.cur)

    def _fall(self, c, rig):
        i = self.bits
        if i % 8 == 0 and i > 0:
            self.outbyte = self._next_out(c)
            self.tx.append(self.outbyte)
        rig.set_ext(MISO, (self.outbyte >> (7 - i % 8)) & 1 if i > 0 else 0)

    def _next_out(self, c):
        cmd = self.rx[0]
        if cmd == RDSR:
            return (1 if self.busy(c) else 0) | (self.wel << 1)
        if cmd == READ and not self.was_busy and len(self.rx) >= 4:
            a = ((self.rx[1] << 16) | (self.rx[2] << 8) | self.rx[3]) + len(self.rx) - 4
            return self.mem.get(a & 0x1FFFFF, 0xFF)
        return 0                      # the chip's SO is high impedance: the line reads 0

    def _end(self, c, rig):
        rig.set_ext(MISO, 0)
        rx, bits = self.rx, self.bits
        cmd = rx[0] if rx else None
        self.frames.append((cmd, self.start, c, list(rx), list(self.tx)))
        where = "frame %d (cycles %d to %d)" % (len(self.frames), self.start, c)
        if bits == 0:
            self.errors.append("%s: CS# low with no SCK rise" % where)
            return
        if bits % 8:
            self.errors.append("%s: %d bits, not whole bytes (KT50.4)" % (where, bits))
            return
        if self.was_busy and cmd != RDSR:
            self.errors.append("%s: command %02Xh while WIP = 1 (KT50.11)" % (where, cmd))
            return
        if cmd == WREN:
            if len(rx) != 1:
                self.errors.append("%s: WREN of %d bytes" % (where, len(rx)))
            else:
                self.wel = 1
        elif cmd == PP:
            if len(rx) < 5:
                self.errors.append("%s: PP of %d bytes, needs 5 or more (KT50.6)" % (where, len(rx)))
            elif not self.wel:
                self.errors.append("%s: PP without WREN (KT50.5)" % where)
            else:
                a = (rx[1] << 16) | (rx[2] << 8) | rx[3]
                for i, d in enumerate(rx[4:]):
                    aa = ((a & ~0xFF) | ((a + i) & 0xFF)) & 0x1FFFFF
                    self.mem[aa] = self.mem.get(aa, 0xFF) & d
                us = self.busy_us[self.n_pp % len(self.busy_us)]
                self.n_pp += 1
                self.busy_until = c + rig.cycles(us * 1000)
                self.wel = 0
        elif cmd == RDSR:
            if len(rx) < 2:
                self.errors.append("%s: RDSR with no status byte read" % where)
        elif cmd == READ:
            if len(rx) < 5:
                self.errors.append("%s: READ of %d bytes, needs 5 or more" % (where, len(rx)))
        else:
            self.errors.append("%s: command %02Xh is not one of WREN, PP, RDSR, READ" % (where, cmd))


# ---------------------------------------------------------------- the judge's own master

class PyRig:
    """A Rig without a core: the judge's Python master drives CS#, SCK and
    MOSI, the FlashModel drives MISO. Same interface as proto_judge.Rig for
    what models and checks use."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {CS: 1, SCK: 0, MOSI: 0, MISO: 0}
        self._e = {p: [(0, v)] for p, v in self.lv.items()}

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def level(self, pin):
        return self.lv[pin]

    def drive(self, pin, v):
        v = 1 if v else 0
        if self.lv[pin] == v:
            return
        self.lv[pin] = v
        e = self._e[pin]
        if e[-1][0] == self.cycle:
            e.pop()
            if e and e[-1][1] == v:
                return
        e.append((self.cycle, v))

    set_ext = drive

    def edges(self, pin):
        return list(self._e[pin])

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def py_master(rig, msgs, h, out, t=None):
    """TASK.md's sequence. Timing `t` (cycles): lo and hi, the SCK low and
    high phases; lead, MOSI set this long before each rise (at most lo);
    setup, CS# fall to the first rise; tail, the last fall to CS# rise (0:
    the same cycle); gap, CS# high between frames. By default every phase
    is h, MOSI changes at each fall and CS# rises a cycle after it."""
    t = dict(dict(lo=h, hi=h, lead=h, setup=h, tail=1, gap=h), **(t or {}))

    def frame(tx):
        rx = []
        rig.drive(CS, 0)
        first = True
        for b in tx:
            v = 0
            for i in range(7, -1, -1):
                yield (t["setup"] if first else t["lo"]) - t["lead"]
                first = False
                rig.drive(MOSI, (b >> i) & 1)
                yield t["lead"]
                rig.drive(SCK, 1)
                v = (v << 1) | rig.level(MISO)
                yield t["hi"]
                rig.drive(SCK, 0)
            rx.append(v)
        yield t["tail"]
        rig.drive(CS, 1)
        yield t["gap"]
        return rx

    yield h                                      # CS# high from reset
    for m in msgs:
        a = [(m.addr >> 16) & 0xFF, (m.addr >> 8) & 0xFF, m.addr & 0xFF]
        yield from frame([WREN])
        yield from frame([PP] + a + list(m.data))
        while True:
            st = (yield from frame([RDSR, 0]))[1]
            if not st & 1:
                break
        rd = yield from frame([READ] + a + [0] * len(m.data))
        out.extend(rd[4:])


def run_model(msgs, clk_hz, sck_hz=SCK_HZ, busy_us=BUSY_US, t=None):
    """(rig, model, bytes read back): the judge's master and chip."""
    rig = PyRig(clk_hz)
    model = FlashModel(busy_us)
    out = []
    gen = py_master(rig, msgs, half(clk_hz, sck_hz), out, t)
    wait = 0
    while True:
        model(rig)
        try:
            while wait <= 0:
                wait = next(gen)
        except StopIteration:
            break
        rig.cycle += 1
        wait -= 1
    rig.cycle += half(clk_hz, sck_hz)
    return rig, model, bytes(out)


# ---------------------------------------------------------------- decoding

_PP = re.compile(r"^Page program \(addr 0x([0-9a-f]{6}), (\d+) bytes\): ?([0-9a-f ]*)$")
_RD = re.compile(r"^Read data \(addr 0x([0-9a-f]{6}), (\d+) bytes\): ?([0-9a-f ]*)$")


def decoded(vcd):
    """(events, problems). events: ('WREN',), ('PP', addr, data),
    ('RDSR', wip), ('READ', addr, data) or ('?', text), from spiflash's
    Commands row in order; problems: warning annotations of either layer,
    spiflash's 'Unknown command' and spi's 'CS# was deasserted' notes."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row in ("Warnings", "Other") or "arning" in a.row
                or "Unknown command" in a.text or "Warning" in a.text or "deasserted" in a.text]
    sf = [a for a in anns if a.pd.startswith("spiflash")]
    status = {a.end: a.text for a in sf if a.row == "Bits" and "operation in progress" in a.text}
    events = []
    for a in sf:
        if a.row != "Commands":
            continue
        t = a.text
        m = _PP.match(t) or _RD.match(t)
        if m:
            data = bytes(int(x, 16) for x in m.group(3).split())
            kind = "PP" if t.startswith("Page") else "READ"
            if len(data) != int(m.group(2)):
                events.append(("?", t))
            else:
                events.append((kind, int(m.group(1), 16), data))
        elif "(WREN)" in t:
            events.append(("WREN",))
        elif "(RDSR)" in t:
            s = status.get(a.end, "")
            wip = 0 if s.startswith("No write operation in progress") else 1 if s.startswith("Write operation") else None
            events.append(("RDSR", wip))
        else:
            events.append(("?", t))
    return events, problems


def mismatch(events, msgs):
    """None when the events are, for each message in turn: WREN, PP of its
    address and data, one or more RDSR of which the last reads WIP = 0, READ
    of its address and data; otherwise what differs."""
    got = []
    for e in events:
        if e[0] == "RDSR" and got and got[-1][0] == "POLL":
            got[-1] = ("POLL", got[-1][1] + (e[1],))
        elif e[0] == "RDSR":
            got.append(("POLL", (e[1],)))
        else:
            got.append(e)
    want = []
    for m in msgs:
        want += [("WREN",), ("PP", m.addr, m.data), ("POLL",), ("READ", m.addr, m.data)]
    for i, w in enumerate(want):
        if i >= len(got):
            return "item %d: wanted %s, the recording ends (decoded %s)" % (i, show(w), [show(g) for g in got])
        g = got[i]
        if w[0] == "POLL":
            if g[0] != "POLL" or g[1][-1] != 0:
                return "item %d: wanted RDSR until WIP = 0, got %s" % (i, show(g))
        elif g != w:
            return "item %d: wanted %s, got %s" % (i, show(w), show(g))
    if len(got) > len(want):
        return "after the last message: %s" % [show(g) for g in got[len(want):]]
    return None


def show(e):
    if e[0] in ("PP", "READ"):
        return "%s 0x%06x %s" % (e[0], e[1], e[2].hex())
    if e[0] == "POLL":
        return "RDSR WIP %s" % list(e[1]) if len(e) > 1 else "RDSR until WIP = 0"
    return " ".join(str(x) for x in e)


# ---------------------------------------------------------------- timing

def _level(edges, c):
    """The level after the changes of cycle c."""
    i = bisect.bisect_right([x for x, _ in edges], c) - 1
    return edges[max(i, 0)][1]


def timing_problems(cs, sck, mosi, clk_hz, sck_hz=SCK_HZ, t_end=None):
    """TASK.md's timing rules on the edge lists; [] when all hold."""
    h = half(clk_hz, sck_hz)
    lo = h - 1
    pmax = clk_hz // FMIN_HZ
    gap = max(h, -(-TSHSL_NS * clk_hz // 1_000_000_000))
    out = []
    frames = []
    start = 0 if cs[0][1] == 0 else None
    if start is not None:
        out.append("CS# low at reset (the pull-up holds it high until the firmware drives it)")
    for c, v in cs[1:]:
        if v == 0:
            start = c
        elif start is not None:
            frames.append((start, c))
            start = None
    if start is not None:
        out.append("CS# still low at the end of the run (frame from cycle %d)" % start)
        frames.append((start, t_end if t_end is not None else float("inf")))
    for (f0, r0), (f1, _) in zip(frames, frames[1:]):
        if f1 - r0 < gap:
            out.append("CS# high for %d cycles at %d, the minimum is %d (tSHSL, HALF)" % (f1 - r0, r0, gap))
    starts = [f for f, _ in frames]
    # SCK high only inside a frame
    for (c0, v), nxt in zip(sck, sck[1:] + [(t_end if t_end is not None else float("inf"), None)]):
        if v != 1:
            continue
        i = bisect.bisect_right(starts, c0) - 1
        if i < 0 or not (frames[i][0] <= c0 and nxt[0] <= frames[i][1]):
            out.append("SCK high from cycle %d to %d while CS# is high" % (c0, nxt[0]))
    for f, r in frames:
        rises = [c for c, v in sck if v == 1 and f <= c < r]
        falls = [c for c, v in sck if v == 0 and f <= c <= r]
        if not rises:
            out.append("frame at %d: no SCK rise" % f)
            continue
        if len(rises) % 8:
            out.append("frame at %d: %d SCK rises, not whole bytes" % (f, len(rises)))
        if rises[0] - f < lo:
            out.append("frame at %d: first SCK rise %d cycles after CS# fell, minimum %d" % (f, rises[0] - f, lo))
        if r - rises[-1] < lo:
            out.append("frame at %d: CS# rose %d cycles after the last SCK rise, minimum %d" % (f, r - rises[-1], lo))
        for a in rises:
            j = bisect.bisect_right(falls, a)
            if j < len(falls) and falls[j] - a < lo:
                out.append("SCK high for %d cycles at %d, minimum %d" % (falls[j] - a, a, lo))
        for a in falls:
            j = bisect.bisect_right(rises, a)
            if j < len(rises) and rises[j] - a < lo:
                out.append("SCK low for %d cycles at %d, minimum %d" % (rises[j] - a, a, lo))
        for a, b in zip(rises, rises[1:]):
            if b - a > pmax:
                out.append("SCK period of %d cycles at %d, longer than 1/10 kHz = %d cycles" % (b - a, a, pmax))
        for c, _ in mosi:
            if not f <= c < r:
                continue
            if _level(sck, c) == 1:
                out.append("MOSI changes at cycle %d while SCK is high" % c)
                continue
            j = bisect.bisect_right(rises, c)
            if j < len(rises) and rises[j] - c < max(1, h // 2):
                out.append("MOSI changes %d cycles before an SCK rise (at %d), minimum %d"
                           % (rises[j] - c, c, max(1, h // 2)))
    return out[:20]


# ---------------------------------------------------------------- the firmware

def fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware for T2-50 spiflash is not written yet" % p)
    return p


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, sck_hz=None, path=None, n_msgs=4):
    """(rig, model, msgs): the firmware with the judge's chip, all messages
    queued in thread 0's inbox at the start, RUN_US of wire time."""
    msgs = messages()[:n_msgs]
    rig = pj.Rig(path or fw(), clk_hz, {"SCK_HZ": sck_hz} if sck_hz else None)
    model = rig.add(FlashModel())
    rig.send(inbox(msgs))
    rig.run(cycles=clk_hz // 1_000_000 * RUN_US)
    return rig, model, msgs


def fw_timing(rig, sck_hz=SCK_HZ):
    return timing_problems(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI), rig.clk_hz, sck_hz, rig.cycle)


_FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _check_timing_nod(path):
    import subprocess
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_fits(clk_hz):
    path = fw()
    _, syms, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    assert syms.get("SCK_HZ") == SCK_HZ, "the source must define .equ SCK_HZ, 1000000 (got %s)" % syms.get("SCK_HZ")
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not _FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line, waived or not:\n" + report
    ok, report = _check_timing_nod(path)
    assert ok, "keyerasm --check-timing with no -D:\n" + report
    assert not _FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line with no -D:\n" + report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_decodes(clk_hz, tmp_path):
    rig, model, msgs = run_fw(clk_hz)
    events, problems = decoded(rig.vcd(tmp_path / "f.vcd", PINS))
    assert not problems, problems[:5]
    bad = mismatch(events, msgs)
    assert bad is None, bad
    assert not model.errors, model.errors[:5]
    got = bytes(rig.out[0])
    assert got == readback(msgs), "outbox %s, wanted %s" % (got.hex(), readback(msgs).hex())


def test_spiflash_timing():
    """The datasheet's timing that sigrok does not check (TASK.md), at 60
    MHz with the default SCK_HZ and with -D SCK_HZ=250000 (one message)."""
    rig, model, msgs = run_fw(pj.CLOCKS[0])
    bad = fw_timing(rig)
    assert not bad, bad
    assert not model.errors, model.errors[:5]
    assert bytes(rig.out[0]) == readback(msgs), "outbox %s" % bytes(rig.out[0]).hex()
    rig, model, msgs = run_fw(pj.CLOCKS[0], SLOW_SCK_HZ, n_msgs=1)
    bad = fw_timing(rig, SLOW_SCK_HZ)
    assert not bad, ["at SCK_HZ = %d" % SLOW_SCK_HZ] + bad
    assert not model.errors, model.errors[:5]
    assert bytes(rig.out[0]) == readback(msgs), "outbox at SCK_HZ = %d: %s" % (SLOW_SCK_HZ, bytes(rig.out[0]).hex())


def broken_mosi(cs, sck, mosi, frame_no=1, bit=32):
    """MOSI inverted around SCK rise `bit` of frame `frame_no` (0-based):
    with the defaults, the first data bit of the first PP."""
    falls_cs = [c for c, v in cs if v == 0]
    f = falls_cs[frame_no]
    rises = [c for c, v in sck if v == 1 and c >= f]
    falls = [c for c, v in sck if v == 0 and c >= f]
    a = max(x for x in [f] + falls if x < rises[bit])
    b = min(x for x in falls if x > rises[bit])
    return pj.invert(mosi, a, b)


@pj.need_sigrok()
def test_spiflash_broken(tmp_path):
    rig, _, msgs = run_fw(pj.CLOCKS[0])
    bad = broken_mosi(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI))
    events, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": bad}))
    assert mismatch(events, msgs) is not None


def model_timing(rig, sck_hz=SCK_HZ, mosi=None):
    return timing_problems(rig.edges(CS), rig.edges(SCK), mosi or rig.edges(MOSI), rig.clk_hz, sck_hz, rig.cycle)


@pj.need_sigrok()
def test_spiflash_selfcheck_model(tmp_path):
    """The judge's own master and chip pass the decode and timing checks, at
    both clocks and at the limits TASK.md gives; broken copies fail."""
    for clk in pj.CLOCKS:
        msgs = messages()
        rig, model, out = run_model(msgs, clk)
        assert not model.errors, model.errors
        assert out == readback(msgs)
        assert model_timing(rig) == []
        assert rig.cycle < clk // 1_000_000 * RUN_US / 2, "the judge's master needs %d cycles" % rig.cycle
        events, problems = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
        assert not problems, problems[:5]
        assert mismatch(events, msgs) is None, mismatch(events, msgs)
        assert sum(1 for e in events if e == ("RDSR", 1)) >= 3      # the model was busy when polled
        bad = broken_mosi(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI))
        events, _ = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"mosi": bad}))
        assert mismatch(events, msgs) is not None
        # TASK.md's limits: phases of HALF - 1, MOSI HALF / 2 before the rise,
        # CS# rising in the cycle of the last fall, CS# high for HALF
        h = half(clk)
        lim = dict(lo=h - 1, hi=h - 1, lead=h // 2, setup=h - 1, tail=0, gap=h)
        rig, model, out = run_model(msgs, clk, t=lim)
        assert not model.errors and out == readback(msgs)
        assert model_timing(rig) == []
        events, problems = decoded(rig.vcd(tmp_path / "ml.vcd", PINS))
        assert not problems and mismatch(events, msgs) is None, (problems[:3], mismatch(events, msgs))
        # one cycle past each limit
        for k, v in (("lo", h - 2), ("hi", h - 2), ("lead", h // 2 - 1), ("setup", h - 2), ("gap", h - 1)):
            rig, _, _ = run_model(msgs[:1], clk, t=dict(lim, **{k: v}))
            assert model_timing(rig), "%s = %d passed the timing check" % (k, v)
    clk = pj.CLOCKS[0]
    # the slowest SCK: a period of 1 / 10 kHz passes, one cycle more fails
    p = clk // FMIN_HZ
    rig, model, out = run_model(messages()[:1], clk, t=dict(lo=p // 2, hi=p - p // 2))
    assert model_timing(rig) == [] and not model.errors and out == readback(messages()[:1])
    events, problems = decoded(rig.vcd(tmp_path / "ms.vcd", PINS))
    assert not problems and mismatch(events, messages()[:1]) is None
    rig, _, _ = run_model(messages()[:1], clk, t=dict(lo=p // 2 + 1, hi=p - p // 2))
    assert model_timing(rig)
    # a MOSI change in the cycle of an SCK rise
    rig, _, _ = run_model(messages()[:1], clk)
    r = [c for c, v in rig.edges(SCK) if v == 1][3]
    assert model_timing(rig, mosi=pj.invert(rig.edges(MOSI), r, r + 2 * half(clk)))
    # rtl_case's check on the judge's own waveform, at 60 MHz and at the
    # bench's 50 MHz with the bench SCK, the latter written at 1 us like the AD3
    for clk in pj.CLOCKS:
        case = rtl_case(clk)
        sck = case["symbols"]["SCK_HZ"]
        rig, model, out = run_model([RTL_MSG], clk, sck, (RTL_BUSY_US,))
        assert not model.errors and out == RTL_MSG.data and model_timing(rig, sck) == []
        assert 2 * rig.cycle < case["cycles"], "rtl_case runs %d cycles, the judge's master needs %d" % (
            case["cycles"], rig.cycle)
        case["check"](rig)
        if sck == BENCH_SCK_HZ:
            us = clk // 1_000_000
            coarse = PyRig(clk)
            coarse._e = {p: [(int(round(c / us)) * us, v) for c, v in rig.edges(p)] for p in PINS.values()}
            coarse.cycle = rig.cycle
            case["check"](coarse)


@pj.need_sigrok()
def test_spiflash_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, model, msgs = run_fw(pj.CLOCKS[0], path=str(null), n_msgs=1)
    events, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert mismatch(events, msgs) is not None


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py at the board's 50 MHz, where SCK_HZ is
    250 kHz for the AD3's 1 MS/s): one message, Keyer with the judge's chip."""
    sck_hz = SCK_HZ if clk_hz > 50_000_000 else BENCH_SCK_HZ
    msg = RTL_MSG
    model = FlashModel((RTL_BUSY_US,))

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            events, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        bad = mismatch(events, [msg])
        assert bad is None, bad

    return dict(fw=FW, clk_hz=clk_hz, symbols={"SCK_HZ": sck_hz}, inbox=msg.inbox(), models=[model],
                cycles=clk_hz // 1_000_000 * RTL_RUN_US[sck_hz], pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_spiflash_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
