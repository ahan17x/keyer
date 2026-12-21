"""Judge for catalogue protocol T2-34, `rtc8564` (Epson RTC-8564 JE/NB real-time
clock on I2C), tier 2. The writer's sheet is TASK.md; the facts are in
facts.md (KT34.n).

Keyer is the RTC: an I2C slave at address 0x51 (KT34.1) on SCL = uio4 and
SDA = uio5. The judge is the bus master, a Python model that drives SCL and
SDA (through the pads' external level, as open-drain lines with pull-ups)
at 100 kHz Standard-mode timing (KT34.11, KT34.12). The master writes
registers (S 0xA2 reg data.. P) and reads them (S 0xA2 reg Sr 0xA3 data..
P, its acknowledge after each byte and NACK after the last, KT34.3, KT34.4).
Keyer's own SDA changes are held to tVD (KT34.13) and must come while SCL
is low (KT34.14); it never drives SCL or SDA high (KT34.9).
The bytes Keyer returns come from thread 0's inbox in order; every register
the master writes comes back in the outbox as (register, value).

The recording is decoded by sigrok's `i2c` and, stacked on it, `rtc8564`;
both layers must read exactly what was on the bus, with no warning.
"""

import functools
import os
import random
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "rtc8564.s"
SCL = 4                    # uio4
SDA = 5                    # uio5
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x51                # KT34.1: 1010001
STACK = ["i2c:scl=scl:sda=sda", "rtc8564"]

T_FIRST = 100_000          # ns from the start of the run to the first START
T_TAIL = 50_000            # ns from the last STOP to the end of the run
TVD = 3450                 # ns, KT34.8: tVD;DAT and tVD;ACK, Standard-mode
SELF_DELAY = 1000          # ns: the judge's own slave model answers 1 us after SCL falls

# The master's timing, in ns (KT34.11, KT34.12). Transactions take them in
# the order A, B, B, A, repeating, so writes and reads both meet both. A: 100 kHz, symmetric. B: the Standard-mode minima where they do
# not break the 100 kHz limit (tLOW + tHIGH = 10 us).
PROFILES = (
    dict(low=5000, high=5000, hold=1000, su_sta=5000, hd_sta=5000, su_sto=5000, buf=20000),
    dict(low=4700, high=5300, hold=300, su_sta=4700, hd_sta=4000, su_sto=4000, buf=4700),
)


# ---------------------------------------------------------------- the bus script

class Bus:
    """The master's waveform for a list of transactions, and what the slave
    is expected to put on SDA.

    master: [(t_ns, "scl"|"sda", level)]   what the master drives (1 = released)
    slave:  [(t_fall_ns, level)]           from this SCL fall the slave's SDA should be level
    falls:  [t_ns]                         every SCL fall
    bits:   [level]                        the bus level at every SCL rise, in order
    spans:  [(t0_ns, t1_ns, addr7)]        START to STOP of each transaction
    """

    def __init__(self):
        self.t = T_FIRST
        self.master, self.slave, self.falls, self.bits, self.spans = [], [], [], [], []
        self.read_bits = []          # the SCL fall before each data bit the slave sends
        self.p = PROFILES[0]

    def _ev(self, dt, pin, v):
        self.master.append((self.t + dt, pin, v))

    def start(self):
        self._ev(0, "sda", 0)
        self.t += self.p["hd_sta"]
        self._ev(0, "scl", 0)
        self.falls.append(self.t)

    def clock(self, m, s):
        """One bit: SCL has just fallen at self.t. The master puts m on SDA
        after its hold time, the slave s; SCL rises after tLOW and falls
        after tHIGH."""
        p = self.p
        self._ev(p["hold"], "sda", m)
        self.slave.append((self.t, s))
        self._ev(p["low"], "scl", 1)
        self.bits.append(m & s)
        self.t += p["low"] + p["high"]
        self._ev(0, "scl", 0)
        self.falls.append(self.t)

    def write_byte(self, b, ack=0):
        for i in range(7, -1, -1):
            self.clock((b >> i) & 1, 1)
        self.clock(1, ack)

    def read_byte(self, b, master_ack):
        for i in range(7, -1, -1):
            self.read_bits.append(self.t)
            self.clock(1, (b >> i) & 1)
        self.clock(master_ack, 1)

    def repeated_start(self):
        p = self.p
        self._ev(p["hold"], "sda", 1)
        self.slave.append((self.t, 1))
        self._ev(p["low"], "scl", 1)
        self.bits.append(1)
        self.t += p["low"]
        self._ev(p["su_sta"], "sda", 0)
        self.t += p["su_sta"]
        self._ev(p["hd_sta"], "scl", 0)
        self.t += p["hd_sta"]
        self.falls.append(self.t)

    def stop(self, gap=0):
        p = self.p
        self._ev(p["hold"], "sda", 0)
        self.slave.append((self.t, 1))
        self._ev(p["low"], "scl", 1)
        self.bits.append(0)
        self.t += p["low"]
        self._ev(p["su_sto"], "sda", 1)
        self.t += p["su_sto"]
        self.last_stop = self.t
        self.t += p["buf"] + gap


def build(transactions, gap_seed=0):
    """transactions: ("w", reg, data) a register write; ("r", reg, data) a
    register read (data: what the RTC returns); ("xw", addr7, data) and
    ("xr", addr7, n) traffic for another slave, which Keyer must ignore.
    Returns the Bus."""
    rng = random.Random(gap_seed)
    bus = Bus()
    for k, tr in enumerate(transactions):
        bus.p = PROFILES[(k + k // 2) % 2]        # A, B, B, A, A, B, B, A, ...
        t0 = bus.t
        kind = tr[0]
        bus.start()
        if kind == "w":
            _, reg, data = tr
            bus.write_byte(ADDR << 1)
            bus.write_byte(reg)
            for b in data:
                bus.write_byte(b)
        elif kind == "r":
            _, reg, data = tr
            bus.write_byte(ADDR << 1)
            bus.write_byte(reg)
            bus.repeated_start()
            bus.write_byte((ADDR << 1) | 1)
            for i, b in enumerate(data):
                bus.read_byte(b, 0 if i < len(data) - 1 else 1)
        elif kind == "xw":
            _, a, data = tr
            bus.write_byte(a << 1, ack=1)
            for b in data:
                bus.write_byte(b, ack=1)
        elif kind == "xr":
            _, a, n = tr
            bus.write_byte((a << 1) | 1, ack=1)
            for i in range(n):
                bus.read_byte(0xFF, 0 if i < n - 1 else 1)
        else:
            raise ValueError(kind)
        bus.stop(gap=rng.randrange(0, 20000))
        bus.spans.append((t0, bus.t, tr[1] if kind[0] == "x" else ADDR))
    bus.t_end = bus.last_stop + T_TAIL
    return bus


def inbox_of(transactions):
    return [b for tr in transactions if tr[0] == "r" for b in tr[2]]


def outbox_of(transactions):
    out = []
    for tr in transactions:
        if tr[0] == "w":
            for i, b in enumerate(tr[2]):
                out += [(tr[1] + i) & 0x0F, b]
    return out


def transactions(seed=34, n=6):
    """The decode run: a date/time write (registers 2 to 8) and a read of
    them, a write and a read of the two control registers, then random writes and reads of 1 to 8 bytes that stay inside registers
    0x00 to 0x0F (the decoder has no register 0x10)."""
    rng = random.Random(seed)
    out = [("w", 0x02, bytes(rng.randrange(256) for _ in range(7))),
           ("r", 0x02, bytes(rng.randrange(256) for _ in range(7))),
           ("w", 0x00, bytes(rng.randrange(256) for _ in range(2))),
           ("r", 0x00, bytes(rng.randrange(256) for _ in range(2)))]
    for k in range(n):
        reg = rng.randrange(16)
        cnt = rng.randint(1, min(8, 16 - reg))
        out.append(("wr"[k % 2], reg, bytes(rng.randrange(256) for _ in range(cnt))))
    return out


def extras():
    """The timing run's extra traffic: a write that runs past register 0x0F
    (the pointer wraps to 0x00, KT34.5), traffic for slaves 0x50 and 0x52
    that Keyer must not answer, and a read after them."""
    return [("w", 0x0E, bytes([0x12, 0x34, 0x56, 0x78])),
            ("xw", 0x50, bytes([0x02, 0x00])),
            ("xr", 0x52, 2),
            ("r", 0x0D, bytes([0xA5, 0x5A, 0x00])),
            ("xw", 0x71, bytes([0x51 << 1])),
            ("w", 0x00, bytes([0x00, 0x1F]))]


def to_cycles(t_ns, clk_hz):
    return int(round(t_ns * clk_hz / 1e9))


def master_events(bus, clk_hz):
    ev = [(to_cycles(t, clk_hz), SCL if pin == "scl" else SDA, v) for t, pin, v in bus.master]
    ev.sort(key=lambda e: e[0])         # stable: same-cycle changes keep their order
    return ev


def master_model(bus, clk_hz):
    """The master as a Rig model: it sets the external level of SCL and SDA
    (released = 1 by the pull-up). Written against rig.cycle and
    rig.set_ext only."""
    ev = master_events(bus, clk_hz)
    st = {"i": 0, "init": False}

    def model(rig):
        if not st["init"]:
            rig.set_ext(SCL, 1)
            rig.set_ext(SDA, 1)
            st["init"] = True
        c = rig.cycle
        i = st["i"]
        while i < len(ev) and ev[i][0] <= c:
            rig.set_ext(ev[i][1], ev[i][2])
            i += 1
        st["i"] = i
    return model


def model_edges(bus, clk_hz, delay=SELF_DELAY):
    """The judge's own waveform of both sides: the master and an ideal RTC
    that changes SDA `delay` ns after each SCL fall. {name: edges}, t_end."""
    sig = [(t, "m", v) for t, pin, v in bus.master if pin == "sda"]
    sig += [(t + delay, "s", v) for t, v in bus.slave]
    sig.sort(key=lambda e: e[0])
    lv = {"m": 1, "s": 1}
    sda = [(0, 1)]
    for t, who, v in sig:
        lv[who] = v
        c, x = to_cycles(t, clk_hz), lv["m"] & lv["s"]
        if sda[-1][1] != x:
            if sda[-1][0] == c:
                sda[-1] = (c, x)
            else:
                sda.append((c, x))
    scl = [(0, 1)]
    for t, pin, v in bus.master:
        if pin == "scl" and scl[-1][1] != v:
            scl.append((to_cycles(t, clk_hz), v))
    return {"scl": scl, "sda": sda}, to_cycles(bus.t_end, clk_hz)


# ---------------------------------------------------------------- expected decode

def _bcd(b):
    return (b & 0x0F) + ((b >> 4) * 10)


def _reg_bits(r, b):
    """The texts rtc8564 puts on its Bits row for a byte of register r, in
    time order (most significant bit first)."""
    rsv = "Reserved bit"
    if r == 1:
        return ["TI/TP = %d: %s operation upon fixed-cycle timer interrupt events\n"
                "AF = %d: %salarm interrupt detected\n"
                "TF = %d: %sfixed-cycle timer interrupt detected\n"
                "AIE = %d: INT# pin output %s when an alarm interrupt occurs\n"
                "TIE = %d: INT# pin output %s when a fixed-cycle interrupt event occurs\n"
                % ((b >> 4) & 1, "repeated" if b & 16 else "single-shot",
                   (b >> 3) & 1, "" if b & 8 else "no ",
                   (b >> 2) & 1, "" if b & 4 else "no ",
                   (b >> 1) & 1, "enabled" if b & 2 else "prohibited",
                   b & 1, "enabled" if b & 1 else "prohibited")]
    if r == 2:
        return ["Voltage low: %d" % (b >> 7), "Second: %d" % _bcd(b & 0x7F)]
    if r == 3:
        return [rsv, "Minute: %d" % _bcd(b & 0x7F)]
    if r == 4:
        return [rsv, rsv, "Hour: %d" % _bcd(b & 0x3F)]
    if r == 5:
        return [rsv, rsv, "Day: %d" % _bcd(b & 0x3F)]
    if r == 6:
        return [rsv] * 5 + ["Weekday: %d" % _bcd(b & 0x07)]
    if r == 7:
        return ["Century bit: %d" % (b >> 7), rsv, rsv, "Month: %d" % _bcd(b & 0x1F)]
    if r == 8:
        return ["Year: %d" % _bcd(b)]
    return []


def expected(trs):
    """What the two decoders should put on their rows for the RTC
    transactions trs: {row: [text, ...]} in time order."""
    i2c, regs, dt, bits = [], [], [], []
    st = dict(d=-1, mo=-1, y=-1, h=-1, mi=-1, s=-1)
    keys = {2: "s", 3: "mi", 4: "h", 5: "d", 7: "mo", 8: "y"}
    masks = {2: 0x7F, 3: 0x7F, 4: 0x3F, 5: 0x3F, 7: 0x1F, 8: 0xFF}

    def access(word, r, b):
        regs.append("%s register %02X: %02X" % (word, r, b))
        bits.extend(_reg_bits(r, b))
        if r in keys:
            st[keys[r]] = _bcd(b & masks[r])

    def stamp(word):
        dt.append("%s date/time: %02d.%02d.%02d %02d:%02d:%02d"
                  % (word, st["d"], st["mo"], st["y"], st["h"], st["mi"], st["s"]))

    for kind, reg, data in trs:
        i2c += ["Start", "Address write: %02X" % ADDR, "Write", "ACK", "Data write: %02X" % reg, "ACK"]
        if kind == "w":
            for i, b in enumerate(data):
                i2c += ["Data write: %02X" % b, "ACK"]
                access("Write", reg + i, b)
            i2c.append("Stop")
            stamp("Write")
        else:
            i2c += ["Start repeat", "Address read: %02X" % ADDR, "Read", "ACK"]
            for i, b in enumerate(data):
                i2c += ["Data read: %02X" % b, "ACK" if i < len(data) - 1 else "NACK"]
                access("Read", reg + i, b)
            i2c.append("Stop")
            stamp("Read")
    return {"i2c": i2c, "regs": regs, "datetime": dt, "bits": bits}


def decoded(vcd):
    """{row: [text, ...]} from the two layers, and the problems (a warning
    row or an error text on either layer)."""
    anns = pj.decode(vcd, STACK)
    got = {"i2c": [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"],
           "regs": [a.text for a in anns if a.pd.startswith("rtc8564") and a.row == "Register accesses"],
           "datetime": [a.text for a in anns if a.pd.startswith("rtc8564") and a.row == "Date/time"],
           "bits": [a.text for a in anns if a.pd.startswith("rtc8564") and a.row == "Bits"]}
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text or "arning" in a.text]
    return got, problems, anns


def assert_decodes(vcd, trs):
    got, problems, anns = decoded(vcd)
    assert not problems, problems[:5]
    exp = expected(trs)
    for row in ("i2c", "regs", "datetime", "bits"):
        g, e = got[row], exp[row]
        if g != e:
            k = next((i for i, (x, y) in enumerate(zip(g, e)) if x != y), min(len(g), len(e)))
            raise AssertionError("%s row: %d texts, expected %d; first difference at %d: sigrok %r, expected %r"
                                 % (row, len(g), len(e), k, g[k:k + 3], e[k:k + 3]))


# ---------------------------------------------------------------- running the firmware

class DriveLog:
    """A Rig model that records, on every change, whether the core pulls SDA
    low, drives SDA high, or drives SCL at all (golden model only)."""

    def __init__(self):
        self.log = []

    def __call__(self, rig):
        m = rig.m
        oe, out = m.uio_oe, m.uio_out
        v = (bool(((oe >> SDA) & 1) and not ((out >> SDA) & 1)),
             bool(((oe >> SDA) & 1) and ((out >> SDA) & 1)),
             bool((oe >> SCL) & 1))
        if not self.log or self.log[-1][1] != v:
            self.log.append((rig.cycle, v))


def run(clk_hz, trs, path=None):
    bus = build(trs)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(inbox_of(trs))
    drive = DriveLog()
    rig.add(master_model(bus, clk_hz))
    rig.add(drive)
    rig.run(cycles=to_cycles(bus.t_end, clk_hz))
    return rig, bus, drive


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: the firmware writer's hand-in goes there "
                    "(or set KEYER_FW_DIR)" % pj.fw_path(FW))


@functools.lru_cache(maxsize=None)
def fw_run(clk_hz, which="decode"):
    need_fw()
    trs = transactions() if which == "decode" else extras()
    return run(clk_hz, trs) + (trs,)


# ---------------------------------------------------------------- the edge checks

def sample_bits(rig_edges_scl, rig_edges_sda):
    """The SDA level at every SCL rise (the level SDA has in the cycle SCL
    rises)."""
    out = []
    j = 0
    sda = rig_edges_sda[0][1]
    for (c, v) in rig_edges_scl[1:]:
        while j < len(rig_edges_sda) and rig_edges_sda[j][0] <= c:
            sda = rig_edges_sda[j][1]
            j += 1
        if v == 1:
            out.append(sda)
    return out


def check_drive(drive_log, scl_edges, clk_hz, spans):
    """Keyer's own SDA changes (pull low, release) each come while SCL is
    low, later than the SCL fall before them and at most tVD (3.45 us) after
    it; Keyer never drives SDA high and never drives SCL; it never pulls SDA
    inside a transaction for another address. Returns the number of Keyer
    SDA changes checked."""
    tvd = to_cycles(TVD, clk_hz)
    falls = [c for c, v in scl_edges[1:] if v == 0]
    n = 0
    prev = (False, False, False)
    for c, v in drive_log:
        pull, high, scl = v
        assert not high, "cycle %d: Keyer drives SDA high (SDA is open drain: pull low or release)" % c
        assert not scl, "cycle %d: Keyer drives SCL (the RTC-8564's SCL is an input)" % c
        if pull != prev[0]:
            n += 1
            last = None
            for cc, lv in scl_edges:
                if cc > c:
                    break
                last = (cc, lv)
            assert last is not None and last[1] == 0 and last[0] in falls, \
                "cycle %d: Keyer %s SDA before any SCL fall or while SCL is high" % (c, "pulls" if pull else "releases")
            assert last[0] < c, "cycle %d: Keyer changes SDA in the same cycle SCL falls (hold time 0 ns, " \
                "it must come later)" % c
            assert c - last[0] <= tvd, "cycle %d: Keyer changes SDA %.0f ns after SCL fell; tVD is at most %d ns" \
                % (c, (c - last[0]) * 1e9 / clk_hz, TVD)
            for t0, t1, a in spans:
                if a != ADDR and to_cycles(t0, clk_hz) <= c <= to_cycles(t1, clk_hz) and pull:
                    raise AssertionError("cycle %d: Keyer pulls SDA in a transaction for address 0x%02X" % (c, a))
        prev = v
    return n


def check_run(rig, bus, drive, trs, outbox=True):
    clk = rig.clk_hz
    got = sample_bits(rig.edges(SCL), rig.edges(SDA))
    if got != bus.bits:
        k = next((i for i, (x, y) in enumerate(zip(got, bus.bits)) if x != y), min(len(got), len(bus.bits)))
        raise AssertionError("SDA at SCL rise %d of %d: %s, expected %s (bits %d.. of the run: %s / %s)"
                             % (k, len(bus.bits), got[k] if k < len(got) else None,
                                bus.bits[k] if k < len(bus.bits) else None, k,
                                "".join(map(str, got[k:k + 18])), "".join(map(str, bus.bits[k:k + 18]))))
    if outbox:
        assert rig.out[0] == outbox_of(trs), "outbox %s, expected %s" % (bytes(rig.out[0]).hex(),
                                                                         bytes(outbox_of(trs)).hex())
    n = check_drive(drive.log, rig.edges(SCL), clk, bus.spans)
    assert n > 0, "Keyer never drove SDA"


# ---------------------------------------------------------------- the tests

def _timing_report(path, clk_hz=None):
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def _fits(path):
    for clk in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk)
        assert words <= 256, "%d words at %d Hz" % (words, clk)
    for clk in (None,) + pj.CLOCKS:
        ok, report = _timing_report(path, clk)
        assert ok, report
        bad = [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
        assert not bad, "check-timing at %s: %s" % (clk, bad)


def test_rtc8564_fits():
    need_fw()
    _fits(pj.fw_path(FW))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rtc8564_decodes(clk_hz, tmp_path):
    rig, bus, drive, trs = fw_run(clk_hz)
    assert rig.out[0] == outbox_of(trs), "outbox %s, expected %s" % (bytes(rig.out[0]).hex(),
                                                                     bytes(outbox_of(trs)).hex())
    assert_decodes(rig.vcd(tmp_path / "d.vcd", PINS), trs)


@pytest.mark.parametrize("which", ["decode", "extras"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rtc8564_timing(clk_hz, which):
    """On the bus as recorded: the SDA level at every SCL rise is what an
    RTC-8564 would give (acknowledges, read data, no answer to another
    address); Keyer's SDA changes keep to tVD and come only while SCL is
    low; the outbox reports every register written, with the wrap from 0x0F
    to 0x00."""
    rig, bus, drive, trs = fw_run(clk_hz, which)
    check_run(rig, bus, drive, trs)


@pj.need_sigrok()
def test_rtc8564_broken(tmp_path):
    rig, bus, drive, trs = fw_run(pj.CLOCKS[0])
    clk = rig.clk_hz
    c0, c1 = _read_bit_window(bus, clk)
    broken = pj.invert(rig.edges(SDA), c0, c1)
    got, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert got != expected(trs)


def _read_bit_window(bus, clk):
    """Cycles [c0, c1) around one bit the RTC sends (bit 5 of the first byte
    read): from 4 us after the SCL fall before it to 1 us after the fall
    that ends it, so both edges of the inversion come while SCL is low."""
    t = bus.read_bits[2]
    nxt = bus.falls[bus.falls.index(t) + 1]
    return to_cycles(t + 4000, clk), to_cycles(nxt + 1000, clk)


@pj.need_sigrok()
def test_rtc8564_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    trs = transactions()
    bus = build(trs)
    sig, t_end = model_edges(bus, clk)
    assert sample_bits(sig["scl"], sig["sda"]) == bus.bits
    assert_decodes(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), trs)
    c0, c1 = _read_bit_window(bus, clk)
    broken = dict(sig, sda=pj.invert(sig["sda"], c0, c1))
    got, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert got != expected(trs)
    # the drive check on the model's own slave: changes 1 us after each fall
    log, prev = [], None
    for t, v in bus.slave:
        pull = not v
        if pull != prev:
            log.append((to_cycles(t + SELF_DELAY, clk), (pull, False, False)))
            prev = pull
    assert check_drive(log, sig["scl"], clk, bus.spans) > 0
    # the decoders at the limits the sheet gives the RTC: an answer one cycle
    # after SCL falls, and one 50 ns inside tVD; at 50 MHz as well
    for c, delay in ((clk, 1e9 / clk), (clk, TVD - 50), (pj.CLOCKS[1], 1e9 / pj.CLOCKS[1]),
                     (pj.CLOCKS[1], TVD - 50)):
        sig, t_end = model_edges(build(trs), c, delay)
        assert_decodes(pj.write_vcd(tmp_path / "lim.vcd", c, sig, t_end), trs)


def test_rtc8564_selfcheck_drive():
    """check_drive refuses a slave that answers too late, too early (with
    SCL), or that drives SDA high; check_run's bit sampler refuses a wrong
    acknowledge. No firmware."""
    clk = pj.CLOCKS[0]
    trs = transactions()[:2]
    bus = build(trs)
    sig, _ = model_edges(bus, clk)

    def log_at(delay_ns):
        out, prev = [], None
        for t, v in bus.slave:
            if (not v) != prev:
                out.append((to_cycles(t + delay_ns, clk), (not v, False, False)))
                prev = not v
        return out
    assert check_drive(log_at(SELF_DELAY), sig["scl"], clk, bus.spans) > 0
    for bad in (TVD + 100, 0):
        with pytest.raises(AssertionError):
            check_drive(log_at(bad), sig["scl"], clk, bus.spans)
    with pytest.raises(AssertionError):
        check_drive([(to_cycles(T_FIRST + 20000, clk), (False, True, False))], sig["scl"], clk, bus.spans)
    sig2, _ = model_edges(build([("w", 2, b"\x00")]), clk)
    nack = pj.invert(sig2["sda"], *_ack_window(build([("w", 2, b"\x00")]), clk))
    assert sample_bits(sig2["scl"], nack) != build([("w", 2, b"\x00")]).bits


def _ack_window(bus, clk):
    """Cycles around the slave's first acknowledge (the ninth clock)."""
    t = bus.falls[8]
    return to_cycles(t + 2000, clk), to_cycles(bus.falls[9] + 2000, clk)


def fake_slave(bus, clk_hz, delay=SELF_DELAY):
    """Self-check only: an ideal RTC that pulls the core's own SDA pad
    (uio_oe) the way a firmware would, delay ns after each SCL fall."""
    ev = [(to_cycles(t + delay, clk_hz), not v) for t, v in bus.slave]
    st = {"i": 0}

    def model(rig):
        i = st["i"]
        while i < len(ev) and ev[i][0] <= rig.cycle:
            bit = 1 << SDA
            rig.m.uio_out &= ~bit & 0xFF
            rig.m.uio_oe = (rig.m.uio_oe | bit) if ev[i][1] else (rig.m.uio_oe & ~bit & 0xFF)
            i += 1
        st["i"] = i
    return model


@pytest.mark.parametrize("which", ["decode", "extras"])
def test_rtc8564_selfcheck_rig(which, tmp_path):
    """The firmware path of the judge (the master model on the Rig, the drive
    log, the bit sampler, the decoders) on a core that only halts while an
    ideal RTC pulls its SDA pad. No firmware; the outbox is not checked."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    trs = transactions() if which == "decode" else extras()
    bus = build(trs)
    rig = pj.Rig(str(null), clk)
    drive = DriveLog()
    rig.add(master_model(bus, clk))
    rig.add(fake_slave(bus, clk))
    rig.add(drive)
    rig.run(cycles=to_cycles(bus.t_end, clk))
    check_run(rig, bus, drive, trs, outbox=False)
    if which == "decode" and pj.sigrok_ready():
        assert_decodes(rig.vcd(tmp_path / "r.vcd", PINS), trs)


@pj.need_sigrok()
def test_rtc8564_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    case = rtl_case()
    trs = case["transactions"]
    rig, bus, drive = run(pj.CLOCKS[0], trs, str(null))
    with pytest.raises(AssertionError):
        assert_decodes(rig.vcd(tmp_path / "n.vcd", PINS), trs)
    with pytest.raises(AssertionError):
        check_run(rig, bus, drive, trs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py): a time set (seconds,
    minutes, hours) and a read of three registers. The judge's master is a
    line model, so the FPGA bench (which has no stimulus for it) refuses
    this case."""
    clk = clk_hz
    trs = [("w", 0x02, bytes([0x45, 0x59, 0x23])),
           ("r", 0x03, bytes([0x07, 0x31, 0x86]))]
    bus = build(trs)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), trs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox_of(trs), models=[master_model(bus, clk)],
                cycles=to_cycles(bus.t_end, clk), pins=dict(PINS), check=check, transactions=trs)


@pj.need_sigrok()
def test_rtc8564_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
