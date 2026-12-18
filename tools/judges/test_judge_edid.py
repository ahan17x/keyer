"""Hidden judge for catalogue protocol T2-42, `edid` (docs/FACTORY.md, tier 2).

Keyer is the display's DDC EEPROM: an I2C slave at address 0x50 on SCL
(uio4) and SDA (uio5), open drain with the judge's pull-ups, serving a
128-byte EDID 1.3 base block. Ten identity bytes and the monitor name come
from thread 0's inbox; the rest of the block is fixed by TASK.md; the
firmware pads the name and computes the checksum. The judge plays the
graphics card: a Python I2C master at 100 kHz that writes the offset 0 and
reads the 128 bytes in one sequential read (TASK.md; facts.md KT42.*).

The recording is decoded by sigrok's `i2c` with `edid` stacked on it, at the
pinned commit. The judge compares every i2c annotation of each read with
the bytes the block must hold, and every `edid` field with the texts that
the decoder gives for those bytes, and refuses a warning, a wrong checksum
or a bad tag. It measures the slave's SDA changes against the SCL falling
edge (300 ns to 3.45 us) on the edges, which the decoder does not check.
"""

import bisect
import functools
import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "edid.s"
SCL, SDA = 4, 5                 # uio4, uio5 (bench set, F-007)
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x50                     # KT42.3
RTL_CLK_HZ = 10_000_000         # the nightly RTL run: one read is ~119,000 cycles

# The master's bus timing, ns (KT42.1, KT42.2: Standard-mode limits; the
# master stays inside them with margin). One bit cell is SCL low 5 us then
# high 5 us: 100 kHz.
T_LOW = 5000
T_HIGH = 5000
T_MDAT = 1000                   # master changes SDA this long after SCL falls
T_SU_STA = 5000                 # repeated START: SCL high to SDA fall (>= 4.7 us)
T_HD_STA = 5000                 # (repeated) START: SDA fall to SCL fall (>= 4.0 us)
T_SU_STO = 5000                 # STOP: SCL high to SDA rise (>= 4.0 us)
LEAD = 100_000                  # message in the inbox (or firmware start) to START
GAP = 100_000                   # STOP to the next message, and STOP to the run's end

# The slave's SDA changes, ns after the SCL falling edge (KT42.4, KT42.5).
HOLD_MIN = 300
VALID_MAX = 3450

# The block (KT42.6 to KT42.14). None: from the message.
HEADER = [0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00]
FIXED_18_53 = ([0x01, 0x03,                                        # EDID 1.3
                0x80, 0x22, 0x13, 0x78, 0x0E,                      # digital, 34 x 19 cm, gamma 2.20, RGB, sRGB, preferred
                0xEE, 0x91, 0xA3, 0x54, 0x4C, 0x99, 0x26, 0x0F, 0x50, 0x54,   # sRGB chromaticity
                0x21, 0x08, 0x00]                                  # established timings
               + [0x01] * 16)                                      # no standard timings
DTD = [0x64, 0x19, 0x00, 0x40, 0x41, 0x00, 0x26, 0x30, 0x18, 0x88, 0x36, 0x00,
       0x54, 0xBE, 0x10, 0x00, 0x00, 0x18]
RANGE = [0x00, 0x00, 0x00, 0xFD, 0x00, 0x38, 0x4B, 0x1E, 0x3D, 0x08, 0x00,
         0x0A, 0x20, 0x20, 0x20, 0x20, 0x20, 0x20]
NAME_TAG = [0x00, 0x00, 0x00, 0xFC, 0x00]
TEXT = [0x00, 0x00, 0x00, 0xFE, 0x00] + list(b"KEYER\n") + [0x20] * 7
NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


# ---------------------------------------------------------------- content

def make_message(letters, product, serial, week, year, name):
    """The host's bytes for one read: EDID bytes 8 to 17 as they go on the
    wire, then the name and 0x0A."""
    a, b, c = (ord(x) - 64 for x in letters)              # KT42.15 (unverified)
    mid = (a << 10) | (b << 5) | c
    ident = [mid >> 8, mid & 0xFF, product & 0xFF, product >> 8,
             serial & 0xFF, (serial >> 8) & 0xFF, (serial >> 16) & 0xFF, serial >> 24,
             week, year]
    return bytes(ident) + name.encode() + b"\n"


def messages():
    """Four messages, fixed seed: names of 5, 1 and 2 random lengths."""
    rng = random.Random(42)
    out = []
    for n in (5, 1, rng.randrange(1, 6), rng.randrange(1, 6)):
        out.append(make_message("".join(rng.choice(NAME_CHARS[:26]) for _ in range(3)),
                                rng.randrange(1 << 16), rng.randrange(1 << 32),
                                rng.randrange(1, 54), rng.randrange(10, 37),
                                "".join(rng.choice(NAME_CHARS) for _ in range(n))))
    return out


RTL_MESSAGE = make_message("KYR", 0x0042, 0x4B455952, 50, 36, "KEYER")   # 16 bytes


def edid_block(msg):
    """The 128 bytes the firmware must serve for one message."""
    msg = list(msg)
    ident, name = msg[:10], msg[10:]
    assert len(ident) == 10 and name and name[-1] == 0x0A and len(name) <= 13
    name = name + [0x20] * (13 - len(name))
    body = HEADER + ident + FIXED_18_53 + DTD + RANGE + NAME_TAG + name + TEXT + [0x00]
    assert len(body) == 127
    return body + [(-sum(body)) & 0xFF]


def _pnp_name(pnp):
    """The vendor name the decoder appends, from its own pnpids.txt."""
    for line in pj.decoder_source("edid", "pnpids.txt").splitlines(True):
        if line.find(pnp + ";") == 0:
            return line[4:].strip()
    return ""


def expected_fields(block):
    """The texts of the edid decoder's Fields row for one block (the
    decoder's rendering of these bytes, in order)."""
    b = block
    pnp = "".join(chr(64 + v) for v in (((b[8] & 0x7C) >> 2), ((b[8] & 0x03) << 3) | ((b[9] & 0xE0) >> 5),
                                       b[9] & 0x1F))
    vendor = _pnp_name(pnp)
    ser = b[12:16]
    if all(chr(x).isalnum() for x in reversed(ser)):
        serial = "".join(chr(x) for x in reversed(ser))
    else:
        serial = str(ser[0] | ser[1] << 8 | ser[2] << 16 | ser[3] << 24)
    date = ("week %d, " % b[16] if b[16] else "") + str(1990 + b[17])
    name = bytes(b[95:108]).decode("cp437").strip()
    return ([
        "Header pattern",
        pnp + (" (%s)" % vendor if vendor else ""),
        "Product 0x%02x%02x" % (b[11], b[10]),
        "Serial " + serial,
        "Manufactured " + date,
        "Version 1", "Revision 3",
        "Video input: VESA DFP 1.", "Physical size: 34x19cm", "Gamma: 2.20",
        "Display type: RGB color", "Color space: standard sRGB",
        "Generalized timing formula: not supported",
        "Chromacity red: X 0.640, Y 0.330", "Chromacity green: X 0.297, Y 0.598",
        "Chromacity blue: X 0.150, Y 0.060", "Chromacity white: X 0.312, Y 0.328",
        "Supported established modes: 640x480@60Hz, 800x600@60Hz, 1024x768@60Hz",
        "Pixel clock: 65.00 MHz", "Horizontal active: 1024, blanking: 320",
        "Vertical active: 768, blanking: 38",
        "Horizontal sync offset: 24, pulse width: 136, Vertical sync offset: 3, pulse width: 6",
        "Physical size: 340x190mm", "Horizontal border: 0 pixels", "Vertical border: 0 lines",
        "Flags: sync type digital separate (Vsync polarity negative, Hsync polarity negative)",
        "Flag", "Flag (reserved)", "Tag: FD", "Flag",
        "Minimum vertical rate: 56Hz", "Maximum vertical rate: 75Hz",
        "Minimum horizontal rate: 30kHz", "Maximum horizontal rate: 61kHz",
        "Maximum pixel clock: 80MHz", "Secondary timing formula unsupported", "Padding",
        "Flag", "Flag (reserved)", "Tag: FC", "Flag", name,
        "Flag", "Flag (reserved)", "Tag: FE", "Flag", "KEYER",
        "Extensions present: 0",
        "Checksum: %d (OK)" % b[127],
    ])


def expected_i2c(block):
    """The i2c decoder's Address/data row for one read."""
    out = ["Start", "Address write: %02X" % ADDR, "Write", "ACK", "Data write: 00", "ACK",
           "Start repeat", "Address read: %02X" % ADDR, "Read", "ACK"]
    for i, v in enumerate(block):
        out += ["Data read: %02X" % v, "NACK" if i == 127 else "ACK"]
    return out + ["Stop"]


# ---------------------------------------------------------------- the bus

def read_cells():
    """One read as bit cells (master bit, slave bit, kind); 1 = released.
    kind marks where a repeated START or a STOP follows."""
    def byte(v, who):
        return [((v >> (7 - i)) & 1, 1) if who == "m" else (1, (v >> (7 - i)) & 1) for i in range(8)]
    cells = []
    cells += byte((ADDR << 1) | 0, "m") + [(1, 0)]          # slave ACK
    cells += byte(0x00, "m") + [(1, 0)]
    cells.append("Sr")
    cells += byte((ADDR << 1) | 1, "m") + [(1, 0)]
    return cells


def schedule(t0, block, cyc, slave=False, slave_delay=None):
    """The actions of one read starting at cycle t0: [(cycle, line, level)]
    with line "scl", "sda" (the master's SDA) or "slv" (an ideal slave's
    SDA, only with slave=True: it changes slave_delay cycles, by default
    1 us, after SCL falls), and the cycle the read ends. `block` gives the
    bytes the ideal slave sends."""
    sd = cyc(T_MDAT) if slave_delay is None else slave_delay
    acts = [(t0, "sda", 0), (t0 + cyc(T_HD_STA), "scl", 0)]
    t = t0 + cyc(T_HD_STA)
    cells = read_cells()
    for i, v in enumerate(block if slave else [0xFF] * 128):
        cells += [(1, (v >> (7 - k)) & 1) for k in range(8)] + [(1 if i == 127 else 0, 1)]
    for c in cells:
        if c == "Sr":
            acts += [(t + cyc(T_MDAT), "sda", 1), (t + cyc(T_LOW), "scl", 1),
                     (t + cyc(T_LOW) + cyc(T_SU_STA), "sda", 0),
                     (t + cyc(T_LOW) + cyc(T_SU_STA) + cyc(T_HD_STA), "scl", 0)]
            if slave:
                acts.append((t + sd, "slv", 1))
            t += cyc(T_LOW) + cyc(T_SU_STA) + cyc(T_HD_STA)
            continue
        mb, sb = c
        acts.append((t + cyc(T_MDAT), "sda", mb))
        if slave:
            acts.append((t + sd, "slv", sb))
        acts += [(t + cyc(T_LOW), "scl", 1), (t + cyc(T_LOW) + cyc(T_HIGH), "scl", 0)]
        t += cyc(T_LOW) + cyc(T_HIGH)
    acts += [(t + cyc(T_MDAT), "sda", 0), (t + cyc(T_LOW), "scl", 1),
             (t + cyc(T_LOW) + cyc(T_SU_STO), "sda", 1)]
    if slave:
        acts.append((t + sd, "slv", 1))
    return sorted(acts, key=lambda a: a[0]), t + cyc(T_LOW) + cyc(T_SU_STO)


class Master:
    """The judge's I2C master, a line model written against the Rig
    interface (rig.m, rig.cycle, rig.set_ext, rig.cycles). It drives SCL and
    SDA through the pull-up level `ext` (released = 1). It also records what
    the core does to the two pins: every change of the core pulling SDA low,
    and whether it ever drives SCL or drives SDA high."""

    def __init__(self, starts=()):
        self.acts = []
        self.starts = list(starts)       # [cycle] of reads not yet scheduled
        self.ends = []
        self.drive = [(0, 0)]            # (cycle, core pulls SDA low)
        self.scl_driven = None           # first cycle the core drove SCL
        self.sda_high = None             # first cycle the core drove SDA high
        self._i = 0

    def queue(self, t0, rig):
        acts, end = schedule(t0, [0xFF] * 128, rig.cycles)
        self.acts += acts
        self.acts.sort(key=lambda a: a[0])
        self.ends.append(end)
        return end

    def __call__(self, rig):
        c = rig.cycle
        while self.starts and c >= self.starts[0]:
            self.queue(self.starts.pop(0), rig)
        while self._i < len(self.acts) and self.acts[self._i][0] <= c:
            _, line, v = self.acts[self._i]
            rig.set_ext(SCL if line == "scl" else SDA, v)
            self._i += 1
        m = rig.m
        oe, out = m.uio_oe, m.uio_out
        low = 1 if (oe >> SDA) & 1 and not (out >> SDA) & 1 else 0
        if low != self.drive[-1][1]:
            self.drive.append((c, low))
        if (oe >> SCL) & 1 and self.scl_driven is None:
            self.scl_driven = c
        if (oe >> SDA) & 1 and (out >> SDA) & 1 and self.sda_high is None:
            self.sda_high = c


def window(clk):
    """(first, last) cycle after an SCL fall at which the slave may change
    SDA."""
    return math.ceil(HOLD_MIN * clk / 1e9), math.floor(VALID_MAX * clk / 1e9)


def model_edges(msgs, clk, slave_delay=None):
    """The judge's own waveform: the master and an ideal slave, the reads
    spaced as in a firmware run. ({name: edges}, slave drive edges, t_end)."""
    cyc = lambda ns: int(round(ns * clk / 1e9))   # noqa: E731
    acts, t = [], 0
    for msg in msgs:
        t += 16 * pj.HOST_GAP + cyc(LEAD)
        a, t = schedule(t, edid_block(msg), cyc, slave=True, slave_delay=slave_delay)
        acts += a
        t += cyc(GAP)
    lv = {"scl": 1, "sda": 1, "slv": 1}
    scl, sda, drv = [(0, 1)], [(0, 1)], [(0, 0)]
    for c, line, v in sorted(acts, key=lambda a: a[0]):
        lv[line] = v
        for e, val in ((scl, lv["scl"]), (sda, lv["sda"] & lv["slv"]), (drv, 1 - lv["slv"])):
            if e[-1][1] != val:
                e.append((c, val))
    return {"scl": scl, "sda": sda}, drv, t


# ---------------------------------------------------------------- judging

def split_reads(anns):
    """[(i2c texts, edid Fields texts)] per read, a read starting at each
    i2c 'Start'; and the problems (warnings, wrong checksums, bad tags)."""
    problems = [a for a in anns if "arning" in a.row or re.search(r"WRONG|Wrong|Bad|rror", a.text)]
    reads = []
    for a in anns:
        if a.pd.startswith("i2c") and a.row == "Address/data":
            if a.text == "Start":
                reads.append(([], []))
            if reads:
                reads[-1][0].append(a.text)
        elif a.pd.startswith("edid") and a.row == "Fields" and reads:
            reads[-1][1].append(a.text)
    return reads, problems


def decoded(vcd):
    return split_reads(pj.decode(vcd, ["i2c:scl=scl:sda=sda", "edid"]))


def judge(vcd, msgs):
    """None if the recording decodes to exactly the blocks of `msgs` with no
    problem annotation, else a message saying what differs."""
    reads, problems = decoded(vcd)
    if problems:
        return "problem annotations: %s" % [p.text for p in problems[:5]]
    if len(reads) != len(msgs):
        return "%d reads decoded for %d messages" % (len(reads), len(msgs))
    for k, (msg, (i2c, fields)) in enumerate(zip(msgs, reads)):
        block = edid_block(msg)
        want = expected_i2c(block)
        if i2c != want:
            i = next((j for j, (x, y) in enumerate(zip(i2c, want)) if x != y), min(len(i2c), len(want)))
            return "read %d: i2c annotation %d is %r, expected %r (from %s)" % (
                k, i, i2c[i] if i < len(i2c) else None, want[i] if i < len(want) else None, i2c[max(0, i - 4):i])
        want = expected_fields(block)
        if fields != want:
            i = next((j for j, (x, y) in enumerate(zip(fields, want)) if x != y), min(len(fields), len(want)))
            return "read %d: edid field %d is %r, expected %r" % (
                k, i, fields[i] if i < len(fields) else None, want[i] if i < len(want) else None)
    return None


def timing_faults(scl_edges, drive, clk, limit=5):
    """The slave's SDA changes outside 300 ns to 3.45 us after the latest
    SCL fall, or before the first one (TASK.md, 'Timing')."""
    lo, hi = window(clk)
    falls = [c for c, v in scl_edges if v == 0]
    out = []
    for c, v in drive[1:]:
        i = bisect.bisect_right(falls, c) - 1
        what = "pulls SDA low" if v else "releases SDA"
        if i < 0:
            out.append("cycle %d: the core %s before SCL first falls" % (c, what))
        elif not lo <= c - falls[i] <= hi:
            out.append("cycle %d: the core %s %d cycles after SCL fell (allowed %d to %d)"
                       % (c, what, c - falls[i], lo, hi))
        if len(out) >= limit:
            break
    return out


def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist: the firmware has not been handed in" % path
    return path


def run(clk, path, msgs):
    """The firmware on the golden model with the master: each message goes
    into the inbox, the read starts LEAD after its last byte is in, the next
    message follows GAP after the STOP."""
    rig = pj.Rig(path, clk)
    master = rig.add(Master())
    for msg in msgs:
        rig.send(msg)
        rig.run(until=lambda r: r.pending() == 0, limit=len(msg) * pj.HOST_GAP + 1000)
        end = master.queue(rig.cycle + rig.cycles(LEAD), rig)
        rig.run(cycles=end - rig.cycle + rig.cycles(GAP))
    return rig, master


@functools.lru_cache(maxsize=None)
def run_fw(clk):
    return run(clk, fw(), tuple(messages()))


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_edid_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, report
    # and with no -D, at the file's own .equ CLK_HZ
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), fw(), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    text = p.stdout + p.stderr
    assert p.returncode == 0, text
    assert not [ln for ln in text.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)], text


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_edid_decodes(clk_hz, tmp_path):
    rig, _ = run_fw(clk_hz)
    why = judge(rig.vcd(tmp_path / "edid.vcd", PINS), messages())
    assert why is None, why


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_edid_timing(clk_hz):
    """The core changes SDA only 300 ns to 3.45 us after an SCL fall, never
    drives SCL and never drives SDA high; and it does answer (ACK)."""
    rig, master = run_fw(clk_hz)
    assert master.scl_driven is None, "the core drives SCL (cycle %d)" % master.scl_driven
    assert master.sda_high is None, "the core drives SDA high (cycle %d)" % master.sda_high
    assert len(master.drive) > 1, "the core never pulls SDA low"
    bad = timing_faults(rig.edges(SCL), master.drive, clk_hz)
    assert not bad, "\n".join(bad)


def _broken(edges_sda, scl_edges, clk, read_start):
    """SDA inverted around one SCL high period: bit 4 of data byte 12 (a
    serial-number byte) of the read that starts at read_start."""
    rises = [c for c, v in scl_edges if v == 1 and c > read_start]
    # 9 rises each for the address, the offset and the address again, one
    # in the repeated START (28), then 12 bytes of 9, then bit 4
    r = rises[28 + 12 * 9 + 4]
    fall = next(c for c, v in scl_edges if v == 0 and c > r)
    return pj.invert(edges_sda, r - int(500 * clk / 1e9), fall + int(100 * clk / 1e9))


@pj.need_sigrok()
def test_edid_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, _ = run_fw(clk)
    first = next(c for c, v in rig.edges(SDA) if v == 0)
    broken = _broken(rig.edges(SDA), rig.edges(SCL), clk, first)
    why = judge(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}), messages())
    assert why is not None, "the broken copy decoded to the same content"


@pj.need_sigrok()
def test_edid_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    edges, drive, t_end = model_edges(msgs, clk)
    why = judge(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end), msgs)
    assert why is None, why
    assert not timing_faults(edges["scl"], drive, clk)
    first = next(c for c, v in edges["sda"] if v == 0)
    broken = _broken(edges["sda"], edges["scl"], clk, first)
    why = judge(pj.write_vcd(tmp_path / "mb.vcd", clk, dict(edges, sda=broken), t_end), msgs)
    assert why is not None, "the broken model decoded to the same content"
    # a slave that changes SDA 100 ns after SCL falls fails the timing check
    early = [(c, v) if i == 0 else (c - int(round(900 * clk / 1e9)), v) for i, (c, v) in enumerate(drive)]
    assert timing_faults(edges["scl"], early, clk)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_edid_selfcheck_limits(clk_hz, tmp_path):
    """The decoder reads the model with the slave changing SDA at either end
    of the window TASK.md gives, at every clock the judge uses; one cycle
    outside it fails the timing check."""
    msgs = messages()[:1]
    lo, hi = window(clk_hz)
    for d in (lo, hi):
        edges, drive, t_end = model_edges(msgs, clk_hz, slave_delay=d)
        why = judge(pj.write_vcd(tmp_path / ("l%d.vcd" % d), clk_hz, edges, t_end), msgs)
        assert why is None, (d, why)
        assert not timing_faults(edges["scl"], drive, clk_hz), d
    for d in (lo - 1, hi + 1):
        edges, drive, t_end = model_edges(msgs, clk_hz, slave_delay=d)
        assert timing_faults(edges["scl"], drive, clk_hz), d


def test_edid_selfcheck_content():
    """The block's fixed facts (no sigrok needed): header, version, the
    padded name, the checksum, the sizes of the message."""
    for msg in messages() + [RTL_MESSAGE]:
        b = edid_block(msg)
        assert len(b) == 128 and sum(b) % 256 == 0
        assert b[:8] == HEADER and b[18:20] == [1, 3] and b[126] == 0
        assert b[90:95] == NAME_TAG and 0x0A in b[95:108]
        assert 12 <= len(msg) <= 16 and 1 <= b[16] <= 53 and 10 <= b[17] <= 36
    assert len(RTL_MESSAGE) == 16


@pj.need_sigrok()
def test_edid_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()[:1]
    rig, master = run(pj.CLOCKS[0], str(null), msgs)
    why = judge(rig.vcd(tmp_path / "n.vcd", PINS), msgs)
    assert why is not None, "a firmware that only halts passed"


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py): one read of RTL_MESSAGE, which is
    in thread 0's inbox before the run; the read starts LEAD after the
    firmware starts. The bench cannot run the master model and stops."""
    clk = clk_hz
    msg = RTL_MESSAGE
    cyc = lambda ns: int(round(ns * clk / 1e9))   # noqa: E731
    start = cyc(LEAD)
    _, end = schedule(start, [0xFF] * 128, cyc)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            why = judge(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), [msg])
        assert why is None, why

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[Master([start])],
                cycles=end + cyc(GAP), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_edid_rtl_case():
    """rtl_case() on the golden model at the RTL clock, the way
    test/test_catalogue.py runs it, and the timing rule at that clock."""
    case = rtl_case(RTL_CLK_HZ)
    assert case["cycles"] < 200_000, case["cycles"]
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    master = case["models"][0]
    assert master.scl_driven is None and master.sda_high is None
    bad = timing_faults(rig.edges(SCL), master.drive, case["clk_hz"])
    assert not bad, "\n".join(bad)
