"""Judge for catalogue protocol T2-56, ds1307 (Maxim DS1307 real-time clock),
tier 2. The writer's sheet is TASK.md; the facts KT56.n are in facts.md.

Keyer plays the DS1307 (the I2C target at address 0x68) on SCL = uio4 and
SDA = uio5, open drain. The judge plays the bus controller: a Python model
on the pins (`Master`) that runs a fixed schedule of Standard-mode
transactions at 100 kHz: writes (S 0xD0 pointer data... P) and combined
reads (S 0xD0 pointer Sr 0xD1 data... NACK P). The firmware answers every
byte the controller reads with the next byte of thread 0's inbox and pushes
every byte the controller writes to it (the pointer, then the data) to
thread 0's outbox. The recording is decoded by sigrok's `i2c` and `ds1307`
decoders stacked; their annotations must be the transactions sent, with
no warning. The device's own SDA edges are timed against SCL (tVD;DAT,
tVD;ACK) on the golden model.
"""

import collections
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ds1307.s"
SCL = 4                      # uio4, open drain, pulled up (KT56.9)
SDA = 5                      # uio5, open drain, pulled up
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x68                  # KT56.1: 1101000
STACK = ["i2c:scl=scl:sda=sda", "ds1307"]

# Controller timing, ns (Standard-mode, KT56.2, KT56.8): a bit is 10 us
# (100 kHz): SCL low 5 us (tLOW >= 4.7), high 5 us (tHIGH >= 4.0). The
# controller changes SDA 2.5 us after SCL falls (tHD;DAT >= 0, tSU;DAT
# >= 250 ns). START and repeated START hold 5 us (tHD;STA >= 4.0), Sr
# set-up 5 us (tSU;STA >= 4.7), STOP set-up 5 us (tSU;STO >= 4.7).
LOW_NS = 5_000
HIGH_NS = 5_000
CHANGE_NS = 2_500
HOLD_NS = 5_000
SETUP_NS = 5_000
T_VD_NS = 3_450              # KT56.10: tVD;DAT and tVD;ACK, Standard-mode
FIRST_NS = 50_000            # first START, after the run starts
GAPS_NS = (10_000, 25_000, 60_000)   # STOP to next START (tBUF >= 4.7 us)
TAIL_NS = 100_000            # the run ends this long after the last STOP

Txn = collections.namedtuple("Txn", "addr read ptr data")
DAYS = ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')


def need_fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s not found: the firmware has not been written yet" % path
    return path


# ---------------------------------------------------------------- messages

def _bcd(v):
    return ((v // 10) << 4) | (v % 10)


def reg_value(rng, reg):
    """A plausible value for DS1307 register `reg` (KT56.6): BCD time
    and calendar, a control byte with only its defined bits, any RAM byte."""
    if reg == 0:
        return _bcd(rng.randrange(60)) | (0x80 if rng.random() < 0.2 else 0)
    if reg == 1:
        return _bcd(rng.randrange(60))
    if reg == 2:
        if rng.random() < 0.5:
            return 0x40 | (0x20 if rng.random() < 0.5 else 0) | _bcd(rng.randrange(1, 13))
        return _bcd(rng.randrange(24))
    if reg == 3:
        return rng.randrange(1, 8)
    if reg == 4:
        return _bcd(rng.randrange(1, 29))
    if reg == 5:
        return _bcd(rng.randrange(1, 13))
    if reg == 6:
        return _bcd(rng.randrange(100))
    if reg == 7:
        return rng.choice((0x00, 0x80, 0x10, 0x11, 0x12, 0x13))
    return rng.randrange(256)


def content(rng, ptr, n):
    return bytes(reg_value(rng, (ptr + i) & 0x3F) for i in range(n))


def messages(seed=56):
    """DS1307 transactions with 1 to 8 data bytes each: set and read the
    clock, RAM writes and reads (one wraps from 3Fh to 00h), partial
    register accesses."""
    rng = random.Random(seed)
    out = [Txn(ADDR, False, 0x00, content(rng, 0, 8)),
           Txn(ADDR, True, 0x00, content(rng, 0, 7))]
    for _ in range(2):
        p = rng.randrange(0x08, 0x40)
        out.append(Txn(ADDR, False, p, content(rng, p, rng.randrange(1, 9))))
        p = rng.randrange(0x08, 0x40)
        out.append(Txn(ADDR, True, p, content(rng, p, rng.randrange(1, 9))))
    out.append(Txn(ADDR, False, 0x3E, content(rng, 0x3E, 4)))
    p = rng.randrange(0, 8)
    out.append(Txn(ADDR, False, p, content(rng, p, rng.randrange(1, 4))))
    out.append(Txn(ADDR, True, 0x07, content(rng, 7, 1)))
    p = rng.randrange(0, 8)
    out.append(Txn(ADDR, True, p, content(rng, p, 8)))
    return out


def with_foreign(txns, seed=57):
    """The same transactions with a transaction for another target before
    each: the address and its R/W bit, which no one acknowledges, then STOP."""
    rng = random.Random(seed)
    out = []
    for t in txns:
        out.append(Txn(rng.choice((0x69, 0x28, 0x50, 0x6C, 0x48, 0x60)),
                       rng.random() < 0.5, None, b""))
        out.append(t)
    return out


# ---------------------------------------------------------------- schedule

def schedule(txns, seed=58, first_ns=FIRST_NS, tail_ns=TAIL_NS):
    """The controller's plan. events: [(ns, pin, level)] of the controller's
    own drive (1 = released); dev: for each SCL fall in order, whether the
    device must hold SDA low from tVD after that fall to the next fall;
    inbox: the bytes the device reads out; outbox: the bytes written to it."""
    rng = random.Random(seed)
    ev = []
    dev = []
    st = {"sda": 1}
    inbox, outbox = bytearray(), bytearray()
    kinds = []                   # per fall: what the period after it carries

    def sda(t, v):
        if st["sda"] != v:
            ev.append((t, SDA, v))
            st["sda"] = v

    def start(t):
        sda(t, 0)
        ev.append((t + HOLD_NS, SCL, 0))
        return t + HOLD_NS                    # a fall

    def bit(t, ctl, low, kind):
        """The period after the fall at t: one clock with the controller's
        SDA `ctl`; the device must pull SDA low if `low`."""
        dev.append(low)
        kinds.append(kind)
        sda(t + CHANGE_NS, ctl)
        ev.append((t + LOW_NS, SCL, 1))
        ev.append((t + LOW_NS + HIGH_NS, SCL, 0))
        return t + LOW_NS + HIGH_NS

    def byte_out(t, b, acked):
        for i in range(7, -1, -1):
            t = bit(t, (b >> i) & 1, False, "ctl")
        return bit(t, 1, acked, "ack")

    def byte_in(t, b, ack):
        for i in range(7, -1, -1):
            t = bit(t, 1, not (b >> i) & 1, "read")
        return bit(t, 0 if ack else 1, False, "ctl")

    def rstart(t):
        dev.append(False)
        kinds.append("sr")
        sda(t + CHANGE_NS, 1)
        ev.append((t + LOW_NS, SCL, 1))
        sda(t + LOW_NS + SETUP_NS, 0)
        ev.append((t + LOW_NS + SETUP_NS + HOLD_NS, SCL, 0))
        return t + LOW_NS + SETUP_NS + HOLD_NS

    def stop(t):
        dev.append(False)
        kinds.append("stop")
        sda(t + CHANGE_NS, 0)
        ev.append((t + LOW_NS, SCL, 1))
        sda(t + LOW_NS + SETUP_NS, 1)
        return t + LOW_NS + SETUP_NS

    t = first_ns
    for i, x in enumerate(txns):
        if i:
            t += rng.choice(GAPS_NS)
        t = start(t)
        mine = x.addr == ADDR
        t = byte_out(t, (x.addr << 1) | (1 if (x.read and not mine) else 0), mine)
        if mine:
            t = byte_out(t, x.ptr, True)
            outbox.append(x.ptr)
            if x.read:
                t = rstart(t)
                t = byte_out(t, (ADDR << 1) | 1, True)
                for j, b in enumerate(x.data):
                    t = byte_in(t, b, j < len(x.data) - 1)
                inbox.extend(x.data)
            else:
                for b in x.data:
                    t = byte_out(t, b, True)
                outbox.extend(x.data)
        t = stop(t)
    ev.sort(key=lambda e: e[0])
    return dict(events=ev, dev=dev, kinds=kinds, inbox=bytes(inbox), outbox=bytes(outbox),
                end_ns=t + tail_ns, txns=list(txns))


class Master:
    """The controller on the pins (rig interface only). Before each cycle it
    puts its own level on SCL and SDA (rig.set_ext; the pad is the wired AND
    with the core's drive), and logs the core's drive of SDA (pulled low or
    not) and any drive the sheet forbids: SCL driven at all, SDA driven high."""

    def __init__(self, sched):
        self.sched = sched
        self.ev = None
        self.i = 0
        self.dev = [(0, False)]      # (cycle, device pulls SDA low)
        self.bad = []                # (cycle, text)

    def __call__(self, rig):
        if self.ev is None:
            self.ev = [(rig.cycles(t), p, v) for t, p, v in self.sched["events"]]
            rig.set_ext(SCL, 1)
            rig.set_ext(SDA, 1)
        c = rig.cycle
        while self.i < len(self.ev) and self.ev[self.i][0] <= c:
            _, p, v = self.ev[self.i]
            rig.set_ext(p, v)
            self.i += 1
        oe, out = rig.m.uio_oe, rig.m.uio_out
        low = bool((oe >> SDA) & 1) and not (out >> SDA) & 1
        if low != self.dev[-1][1]:
            self.dev.append((c, low))
        if len(self.bad) < 10:
            if (oe >> SCL) & 1:
                self.bad.append((c, "the core drives SCL (uio%d)" % SCL))
            if (oe >> SDA) & 1 and (out >> SDA) & 1:
                self.bad.append((c, "the core drives SDA high"))


# ---------------------------------------------------------------- the decode

def _bcd2int(b):
    return (b & 0x0F) + ((b >> 4) * 10)


def expected(txns):
    """What sigrok's i2c (row Address/data) and ds1307 (rows Registers,
    Bits, Date/time) put out for these DS1307 transactions (KT56.12)."""
    i2c, regs, bits, dt = [], [], [], []
    s = dict(h=-1, m=-1, s=-1, d=-1, date=-1, mon=-1, y=-1)

    def reg(r, b):
        r = r if r < 8 else 0x3F
        bb = []
        if r == 0:
            regs.append("Seconds")
            s["s"] = _bcd2int(b & 0x7F)
            bb = [(7, "Clock halt: %d" % (b >> 7)), (6, "Second: %d" % s["s"])]
        elif r == 1:
            regs.append("Minutes")
            s["m"] = _bcd2int(b & 0x7F)
            bb = [(7, "Reserved bit"), (6, "Minute: %d" % s["m"])]
        elif r == 2:
            regs.append("Hours")
            bb = [(7, "Reserved bit")]
            if b & 0x40:
                s["h"] = _bcd2int(b & 0x1F)
                bb += [(6, "12-hour mode"), (5, "PM" if b & 0x20 else "AM"), (4, "Hour: %d" % s["h"])]
            else:
                s["h"] = _bcd2int(b & 0x3F)
                bb += [(6, "24-hour mode"), (5, "Hour: %d" % s["h"])]
        elif r == 3:
            regs.append("Day of week")
            s["d"] = _bcd2int(b & 0x07)
            bb = [(i, "Reserved bit") for i in (7, 6, 5, 4, 3)] + [(2, "Weekday: %s" % DAYS[s["d"] - 1])]
        elif r == 4:
            regs.append("Date")
            s["date"] = _bcd2int(b & 0x3F)
            bb = [(7, "Reserved bit"), (6, "Reserved bit"), (5, "Date: %d" % s["date"])]
        elif r == 5:
            regs.append("Month")
            s["mon"] = _bcd2int(b & 0x1F)
            bb = [(i, "Reserved bit") for i in (7, 6, 5)] + [(4, "Month: %d" % s["mon"])]
        elif r == 6:
            regs.append("Year")
            y = _bcd2int(b)
            s["y"] = y + 2000
            bb = [(7, "Year: %d" % y)]
        elif r == 7:
            regs.append("Control")
            rate = ("1Hz", "4096Hz", "8192Hz", "32768Hz")[b & 3]
            bb = [(i, "Reserved bit") for i in (6, 5, 3, 2)]
            bb += [(7, "Output control: %d" % (b >> 7)),
                   (4, "Square wave output: %sabled" % ("en" if b & 0x10 else "dis")),
                   (1, "Square wave output rate: %s" % rate)]
        else:
            regs.append("RAM")
            bb = [(7, "SRAM: 0x%02X" % b)]
        bits.extend(t for _, t in sorted(bb, key=lambda x: -x[0]))

    def datetime(rw):
        dt.append("%s date/time: %s, %02d.%02d.%4d %02d:%02d:%02d" % (
            rw, DAYS[s["d"] - 1], s["date"], s["mon"], s["y"], s["h"], s["m"], s["s"]))

    for x in txns:
        assert x.addr == ADDR
        i2c += ["Start", "Address write: %02X" % ADDR, "Write", "ACK", "Data write: %02X" % x.ptr, "ACK"]
        r = x.ptr
        if x.read:
            i2c += ["Start repeat", "Address read: %02X" % ADDR, "Read", "ACK"]
            for j, b in enumerate(x.data):
                i2c += ["Data read: %02X" % b, "ACK" if j < len(x.data) - 1 else "NACK"]
        else:
            for b in x.data:
                i2c += ["Data write: %02X" % b, "ACK"]
        for b in x.data:
            reg(r, b)
            r = (r + 1) & 0x3F
        i2c.append("Stop")
        datetime("Read" if x.read else "Written")
    return {"Address/data": i2c, "Registers": regs, "Bits": bits, "Date/time": dt}


def _first_diff(want, got):
    for i, (a, b) in enumerate(zip(want, got)):
        if a != b:
            return "item %d: expected %r, sigrok read %r (expected %d items, read %d)" % (
                i, a, b, len(want), len(got))
    return "expected %d items, sigrok read %d: %r" % (len(want), len(got), (want[len(got):] or got[len(want):])[:4])


def check_decode(vcd, txns):
    """Assert that sigrok reads exactly these transactions with no warning."""
    anns = pj.decode(vcd, STACK)
    warn = [a for a in anns if a.row == "Warnings"]
    assert not warn, "warnings: %s" % [(a.pd, a.start, a.text) for a in warn[:5]]
    want = expected(txns)
    for row, w in want.items():
        pd = "i2c" if row == "Address/data" else "ds1307"
        got = [a.text for a in anns if a.row == row and a.pd.startswith(pd)]
        assert got == w, "%s %s: %s" % (pd, row, _first_diff(w, got))
    return anns


# ---------------------------------------------------------------- the timing

def check_timing(scl_edges, dev_log, sched, clk_hz, end_cycle, bad=()):
    """The device's SDA drive against the controller's SCL falls (KT56.7,
    KT56.10): before the first fall the device never pulls SDA; after each
    fall it may change its drive only within tVD (3.45 us), and from then to
    the next fall it holds the level the schedule needs (ACK low, read data
    bits, released otherwise)."""
    assert not bad, "forbidden drive: %s" % ["%s at %.2f us" % (t, c * 1e6 / clk_hz) for c, t in bad[:5]]
    falls = [c for c, v in scl_edges if v == 0 and c > 0]
    dev = sched["dev"]
    assert len(falls) == len(dev), "%d SCL falls, the schedule has %d" % (len(falls), len(dev))
    tvd = int(T_VD_NS * clk_hz // 1_000_000_000)
    bounds = [0] + falls + [end_cycle]
    us = lambda c: "%.3f us" % (c * 1e6 / clk_hz)
    changes = [c for c, _ in dev_log[1:]]

    def state(c):
        v = dev_log[0][1]
        for cc, vv in dev_log:
            if cc > c:
                break
            v = vv
        return v

    k = 0
    for j in range(len(bounds) - 1):
        a, b = bounds[j], bounds[j + 1]
        want = False if j == 0 else dev[j - 1]
        what = "before the first START" if j == 0 else "after SCL fall %d at %s (%s)" % (
            j, us(a), sched["kinds"][j - 1])
        while k < len(changes) and changes[k] < b:
            c = changes[k]
            assert j > 0 and a < c <= a + tvd, "SDA drive changed at %s, %s: allowed only from SCL fall to %d ns after" % (
                us(c), what, T_VD_NS)
            k += 1
        got = state(min(a + tvd, b - 1)) if j else state(b - 1)
        assert got == want, "%s: the device %s SDA at %s; it must %s" % (
            what, "pulls" if got else "releases", us(min(a + tvd, b - 1)),
            "pull it low (ACK or a 0 bit)" if want else "leave it released")


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, txns, path=None):
    sched = schedule(txns)
    rig = pj.Rig(path or need_fw(), clk_hz)
    master = rig.add(Master(sched))
    rig.send(sched["inbox"])
    rig.run(cycles=rig.cycles(sched["end_ns"]))
    return rig, master, sched


def model_run(sched, clk_hz, delay_ns=1_000):
    """The judge's own waveform: the controller's schedule with an ideal
    device that sets its drive `delay_ns` after each SCL fall. Returns
    (scl edges, sda edges, device log, end cycle)."""
    cyc = lambda ns: int(round(ns * clk_hz / 1e9))
    scl, ctl = [(0, 1)], [(0, 1)]
    for t, p, v in sched["events"]:
        (scl if p == SCL else ctl).append((cyc(t), v))
    falls = [c for c, v in scl if v == 0]
    dlog = [(0, False)]
    for c, low in zip(falls, sched["dev"]):
        if low != dlog[-1][1]:
            dlog.append((c + cyc(delay_ns), low))
    pts = sorted({c for c, _ in ctl} | {c for c, _ in dlog})

    def at(lst, c):
        v = lst[0][1]
        for cc, vv in lst:
            if cc > c:
                break
            v = vv
        return v
    sda = []
    for c in pts:
        v = at(ctl, c) & (0 if at(dlog, c) else 1)
        if not sda or sda[-1][1] != v:
            sda.append((c, v))
    return scl, sda, dlog, cyc(sched["end_ns"])


def first_read_bit(sched):
    """Index of the SCL fall that starts the first data bit the device sends."""
    return sched["kinds"].index("read")


# ---------------------------------------------------------------- tests

def _no_late(report):
    for line in report.splitlines():
        assert not any(w in line for w in ("LATE", "UNBOUNDED", "LIMIT")), line


@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_ds1307_fits(clk_hz):
    """At most 256 words at 60 and 50 MHz; keyerasm --check-timing passes
    with no LATE, UNBOUNDED or LIMIT line, at both clocks and with no -D."""
    path = need_fw()
    if clk_hz is None:
        import subprocess
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stdout + p.stderr
        _no_late(p.stdout + p.stderr)
        return
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    _no_late(report)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds1307_decodes(clk_hz, tmp_path):
    txns = messages()
    rig, master, sched = run_fw(clk_hz, txns)
    check_decode(rig.vcd(tmp_path / "d.vcd", PINS), txns)
    assert bytes(rig.out[0]) == sched["outbox"], "outbox %s, the controller wrote %s" % (
        bytes(rig.out[0]).hex(), sched["outbox"].hex())


def test_ds1307_timing():
    """Every transaction of the decode run, each after a transaction for
    another address, timed on the device's SDA drive; the outbox holds only
    the bytes written to 0x68."""
    clk = pj.CLOCKS[0]
    rig, master, sched = run_fw(clk, with_foreign(messages()))
    check_timing(rig.edges(SCL), master.dev, sched, clk, rig.cycle, master.bad)
    assert bytes(rig.out[0]) == sched["outbox"], "outbox %s, the controller wrote %s to 0x68" % (
        bytes(rig.out[0]).hex(), sched["outbox"].hex())


@pj.need_sigrok()
def test_ds1307_broken(tmp_path):
    clk = pj.CLOCKS[0]
    txns = messages()
    rig, master, sched = run_fw(clk, txns)
    falls = [c for c, v in rig.edges(SCL) if v == 0 and c > 0]
    k = first_read_bit(sched)
    broken = pj.invert(rig.edges(SDA), falls[k] + rig.cycles(4_000), falls[k + 1] + rig.cycles(1_000))
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}), txns)


@pj.need_sigrok()
def test_ds1307_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    txns = messages()
    sched = schedule(txns)
    scl, sda, dlog, end = model_run(sched, clk)
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"scl": scl, "sda": sda}, end), txns)
    check_timing(scl, dlog, sched, clk, end)
    # the timing check on the foreign-address schedule, and a late device
    fs = schedule(with_foreign(txns))
    s2, _, d2, e2 = model_run(fs, clk)
    check_timing(s2, d2, fs, clk, e2)
    s3, _, d3, e3 = model_run(fs, clk, delay_ns=T_VD_NS + 100)
    with pytest.raises(AssertionError):
        check_timing(s3, d3, fs, clk, e3)
    # a broken copy: one data bit the device sends, inverted
    falls = [c for c, v in scl if v == 0 and c > 0]
    k = first_read_bit(sched)
    cyc = lambda ns: int(round(ns * clk / 1e9))
    broken = pj.invert(sda, falls[k] + cyc(4_000), falls[k + 1] + cyc(1_000))
    with pytest.raises(AssertionError):
        check_decode(pj.write_vcd(tmp_path / "mb.vcd", clk, {"scl": scl, "sda": broken}, end), txns)


@pj.need_sigrok()
def test_ds1307_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    txns = messages()
    rig, master, sched = run_fw(pj.CLOCKS[0], txns, str(null))
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n.vcd", PINS), txns)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench: one combined read of the eight
    clock registers (pointer 00h), the answer in thread 0's inbox."""
    clk = clk_hz
    rng = random.Random(5601)
    txns = [Txn(ADDR, True, 0x00, content(rng, 0, 8))]
    sched = schedule(txns, tail_ns=20_000)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), txns)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(sched["inbox"]), models=[Master(sched)],
                cycles=int(round(sched["end_ns"] * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ds1307_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
