"""Judge T2-49 (docs/FACTORY.md): ltc26x7, Keyer as the I2C bus master
writing the Write Word Protocol of a Linear Technology LTC2607 dual DAC.

The writer's sheet is TASK.md; the facts KT49.n are in facts.md.

- Pins: SCL on uio4 (pin 4), SDA on uio5 (pin 5), both open-drain with the
  pull-ups (the bench set, F-007).
- Host: four bytes per frame in thread 0's inbox: the 7-bit slave address,
  the command/DAC-address byte, the data MSB, the data LSB. The firmware
  sends START, address+W, the three bytes, STOP, and pushes one status byte
  per frame: bit 3 the ACK slot of the address byte, bit 2 the command
  byte, bit 1 the MSB, bit 0 the LSB (1 = NACK, SDA high).
- Rate: Standard-mode I2C (UM10204 Table 11), SCL at most 100 kHz.
- Decoded by sigrok's i2c and ltc26x7 (chip=ltc2607, vref 1.5 V default)
  at the pinned commit.

The decode runs play an LTC2607 at slave address 0x33 (CA2 FLOAT, CA1 GND,
CA0 VCC) that pulls SDA low in the ninth clock of every byte of a frame
addressed to it or to the global address 0x73 (KT49.7). rtl_case has no
device on the bus (the bench cannot run one): every ACK slot reads NACK.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ltc26x7.s"
SCL = 4                    # uio4
SDA = 5                    # uio5
PINS = {"scl": SCL, "sda": SDA}
STACK = ["i2c:scl=scl:sda=sda", "ltc26x7:chip=ltc2607"]
VREF = 1.5                 # the decoder's default reference voltage
DAC_ADDR = 0x33            # the judge's LTC2607: CA2 FLOAT, CA1 GND, CA0 VCC (Table 1)
GLOBAL_ADDR = 0x73         # KT49.4

# KT49.4: the datasheet's Table 1, (CA2, CA1, CA0, 7-bit slave address).
TABLE1 = [
    ("GND", "GND", "GND", 0x10), ("GND", "GND", "FLOAT", 0x11), ("GND", "GND", "VCC", 0x12),
    ("GND", "FLOAT", "GND", 0x13), ("GND", "FLOAT", "FLOAT", 0x20), ("GND", "FLOAT", "VCC", 0x21),
    ("GND", "VCC", "GND", 0x22), ("GND", "VCC", "FLOAT", 0x23), ("GND", "VCC", "VCC", 0x30),
    ("FLOAT", "GND", "GND", 0x31), ("FLOAT", "GND", "FLOAT", 0x32), ("FLOAT", "GND", "VCC", 0x33),
    ("FLOAT", "FLOAT", "GND", 0x40), ("FLOAT", "FLOAT", "FLOAT", 0x41), ("FLOAT", "FLOAT", "VCC", 0x42),
    ("FLOAT", "VCC", "GND", 0x43), ("FLOAT", "VCC", "FLOAT", 0x50), ("FLOAT", "VCC", "VCC", 0x51),
    ("VCC", "GND", "GND", 0x52), ("VCC", "GND", "FLOAT", 0x53), ("VCC", "GND", "VCC", 0x60),
    ("VCC", "FLOAT", "GND", 0x61), ("VCC", "FLOAT", "FLOAT", 0x62), ("VCC", "FLOAT", "VCC", 0x63),
    ("VCC", "VCC", "GND", 0x70), ("VCC", "VCC", "FLOAT", 0x71), ("VCC", "VCC", "VCC", 0x72),
]
ADDR_TEXT = {a: "CA2=%s CA1=%s CA0=%s" % (c2, c1, c0) for c2, c1, c0, a in TABLE1}
ADDR_TEXT[GLOBAL_ADDR] = "Global address"
# KT49.5: the datasheet's Table 2 codes, with the decoder's names for them.
COMMANDS = {0x0: "Write Input Register", 0x1: "Update DAC", 0x3: "Write and Power Up DAC",
            0x4: "Power Down DAC", 0xF: "No Operation"}
DACS = {0x0: "DAC A", 0x1: "DAC B", 0xF: "All DACs"}

# KT49.12: UM10204 Table 11, Standard-mode, in ns.
T_PERIOD = 10_000          # 1 / fSCL(max 100 kHz)
T_HD_STA = 4_000
T_LOW = 4_700
T_HIGH = 4_000
T_SU_DAT = 250
T_VD_DAT = 3_450
T_SU_STO = 4_000
T_BUF = 4_700
PULSES = 36                # 4 bytes x (8 bits + ACK), KT49.3

# Run length (TASK.md): 200 us from reset plus 500 us per frame.
LEAD_NS = 200_000
FRAME_NS = 500_000


def run_cycles(clk_hz, frames):
    return int((LEAD_NS + FRAME_NS * frames) * clk_hz // 1_000_000_000)


# ---------------------------------------------------------------- messages

def messages(n=10, seed=49):
    """n frames (addr7, cmd_byte, msb, lsb): every command of Table 2 at least
    once when n >= 5; addresses are the judge's DAC, the global address and
    other Table 1 addresses."""
    rng = random.Random(seed)
    cmds = sorted(COMMANDS) * ((n + 4) // 5)
    rng.shuffle(cmds)
    others = [a for _, _, _, a in TABLE1 if a != DAC_ADDR]
    out = []
    for i in range(n):
        r = rng.random()
        addr = DAC_ADDR if r < 0.4 else GLOBAL_ADDR if r < 0.6 else rng.choice(others)
        dac = rng.choice(sorted(DACS))
        out.append((addr, (cmds[i] << 4) | dac, rng.randrange(256), rng.randrange(256)))
    return out


def acked(addr):
    return addr in (DAC_ADDR, GLOBAL_ADDR)


def status(frame, device=True):
    """The outbox byte for a frame: 0 when every byte was ACKed, else 0x0F."""
    return 0x00 if device and acked(frame[0]) else 0x0F


def expected(frame):
    """What ltc26x7 shows for a frame: (slave address, command, DAC, code on
    row A, code on row B)."""
    addr, cb, msb, lsb = frame
    code = (msb << 8) | lsb
    dac = cb & 0xF
    return (ADDR_TEXT[addr], COMMANDS[cb >> 4], DACS[dac],
            code if dac in (0x0, 0xF) else None, code if dac in (0x1, 0xF) else None)


# ---------------------------------------------------------------- the DAC

class Ltc2607:
    """The judge's LTC2607 on the pins (a Rig line model): it reads the bus
    as a slave receiver and pulls SDA low in the ninth clock of each of the
    four bytes of a frame to its own or the global address, released at the
    ninth clock's falling edge (KT49.7). It also records any cycle in which
    the core drives SCL or SDA high (KT49.16: open drain)."""

    def __init__(self, addr=DAC_ADDR):
        self.addr = addr
        self.prev = None
        self.bits = 0
        self.byte = 0
        self.nbyte = 0
        self.ack = False
        self.on = False
        self.pulling = False
        self.pushpull = []

    def __call__(self, rig):
        for p in (SCL, SDA):
            if rig.driven(p) and rig.level(p) and len(self.pushpull) < 5:
                self.pushpull.append((rig.cycle, p))
        scl, sda = rig.level(SCL), rig.level(SDA)
        if self.prev is None:
            self.prev = (scl, sda)
            return
        pscl, psda = self.prev
        if pscl and scl and psda != sda and not self.pulling:
            if not sda:                              # START
                self.on, self.bits, self.byte, self.nbyte, self.ack = True, 0, 0, 0, False
            else:                                    # STOP
                self.on = False
        elif self.on and not pscl and scl:           # rising SCL
            if self.bits < 8:
                self.byte = (self.byte << 1) | sda
            self.bits += 1
        elif self.on and pscl and not scl:           # falling SCL
            if self.bits == 8:
                if self.nbyte == 0:
                    self.ack = (self.byte >> 1) in (self.addr, GLOBAL_ADDR) and not (self.byte & 1)
                if self.ack and self.nbyte < 4:
                    rig.set_ext(SDA, 0)
                    self.pulling = True
            elif self.bits == 9:
                if self.pulling:
                    rig.set_ext(SDA, 1)
                    self.pulling = False
                self.bits, self.byte = 0, 0
                self.nbyte += 1
        self.prev = (rig.level(SCL), rig.level(SDA))


# ---------------------------------------------------------------- decoding

class DecodeFail(Exception):
    pass


def _ann_kind(a):
    return a.pd.split("-")[0] if "-" in a.pd else a.pd


def decoded(vcd):
    """(frames, i2c, problems): the ltc26x7 frames as expected() tuples, the
    i2c layer's per-frame [address byte, data bytes...] and ACK/NACK lists,
    and any warning or error annotation. Raises DecodeFail when sigrok
    cannot decode (a decoder exception or a slave address outside Table 1,
    on which the pinned ltc26x7 loops forever)."""
    try:
        low = pj.decode(vcd, STACK[:1], timeout=300)
    except pj.SigrokError as e:
        raise DecodeFail("sigrok's i2c decoder failed: %s" % e)
    problems = [a for a in low if "arning" in a.row or "rror" in a.text]
    i2c = []
    for a in low:
        t = a.text
        if t in ("Start", "S"):
            i2c.append({"bytes": [], "acks": []})
        elif not i2c:
            continue
        elif t.startswith("Address write: ") or t.startswith("Address read: "):
            i2c[-1]["bytes"].append(("W" if "write" in t else "R", int(t.split(": ")[1], 16)))
        elif t.startswith("Data write: ") or t.startswith("Data read: "):
            i2c[-1]["bytes"].append(int(t.split(": ")[1], 16))
        elif t in ("ACK", "NACK"):
            i2c[-1]["acks"].append(t)
        elif t == "Start repeat":
            problems.append(a)
    for fr in i2c:
        b = fr["bytes"]
        if b and isinstance(b[0], tuple):
            rw, addr = b[0]
            if rw != "W" or addr not in ADDR_TEXT:
                raise DecodeFail("a frame starts with slave address %02X %s; the sheet's addresses are "
                                 "Table 1 and 73 with W, and sigrok's ltc26x7 loops forever on some others"
                                 % (addr, "read" if rw == "R" else "write"))
    try:
        anns = pj.decode(vcd, STACK, timeout=300)
    except pj.SigrokError as e:
        raise DecodeFail("sigrok's ltc26x7 decoder failed: %s" % e)
    except subprocess.TimeoutExpired:
        raise DecodeFail("sigrok's ltc26x7 decoder did not finish")
    problems += [a for a in anns if _ann_kind(a) == "ltc26x7" and ("arning" in a.row or "rror" in a.text)]
    frames = []
    for a in sorted((a for a in anns if _ann_kind(a) == "ltc26x7"), key=lambda a: (a.start, a.row)):
        t = a.text
        if t == "Global address" or t.startswith("CA2="):
            frames.append([t, None, None, None, None])
        elif not frames:
            problems.append(a)
        elif t in COMMANDS.values():
            frames[-1][1] = t
        elif t in DACS.values():
            frames[-1][2] = t
        elif re.match(r"^\d+\.\d{6}V$", t) and a.row in ("DAC A voltages", "DAC B voltages"):
            # the decoder's scale: code = V * 0xFFFF / vref (pd.py, ltc2607)
            frames[-1][3 if a.row == "DAC A voltages" else 4] = int(round(float(t[:-1]) * 0xFFFF / VREF))
        else:
            problems.append(a)
    return [tuple(f) for f in frames], i2c, problems


# ---------------------------------------------------------------- timing

def bus_events(scl_edges, sda_edges):
    """[(cycle, scl, sda, scl_changed, sda_changed)] for every cycle where a
    line changes, levels after the change, plus the levels at cycle 0."""
    ev = {}
    for c, v in scl_edges:
        ev.setdefault(c, [None, None])[0] = v
    for c, v in sda_edges:
        ev.setdefault(c, [None, None])[1] = v
    out = []
    scl, sda = scl_edges[0][1], sda_edges[0][1]
    for c in sorted(ev):
        nscl, nsda = ev[c]
        dscl = nscl is not None and nscl != scl and c > 0
        dsda = nsda is not None and nsda != sda and c > 0
        scl = scl if nscl is None else nscl
        sda = sda if nsda is None else nsda
        out.append((c, scl, sda, dscl, dsda))
    return out


def timing_faults(scl_edges, sda_edges, clk_hz, t_end):
    """(faults, frames): the TASK.md timing rules broken on the recording, and
    the number of whole frames (START ... STOP) seen. Times are compared in
    ns from whole cycles."""
    ns = lambda c: c * 1e9 / clk_hz
    eps = 1e-6
    faults = []

    def bad(c, msg):
        if len(faults) < 20:
            faults.append("at %.3f us: %s" % (ns(c) / 1000, msg))

    ev = bus_events(scl_edges, sda_edges)
    if ev and (ev[0][1], ev[0][2]) != (1, 1):
        bad(0, "the bus does not start idle (SCL and SDA high)")
    in_frame = False
    last_stop = start = last_fall = last_rise = last_sda = None
    pulses = frames = 0
    for c, scl, sda, dscl, dsda in ev:
        if dscl:
            if not scl:                                       # SCL falls
                if not in_frame:
                    bad(c, "SCL falls outside a frame")
                elif last_fall is None and last_rise is None:
                    if ns(c - start) < T_HD_STA - eps:
                        bad(c, "tHD;STA %.0f ns < %d" % (ns(c - start), T_HD_STA))
                else:
                    if last_rise is not None and ns(c - last_rise) < T_HIGH - eps:
                        bad(c, "tHIGH %.0f ns < %d" % (ns(c - last_rise), T_HIGH))
                    if last_rise is not None:
                        pulses += 1                           # a clock pulse: rise, then fall
                last_fall, last_sda = c, None
            else:                                             # SCL rises
                if in_frame:
                    if last_fall is not None and ns(c - last_fall) < T_LOW - eps:
                        bad(c, "tLOW %.0f ns < %d" % (ns(c - last_fall), T_LOW))
                    if last_rise is not None and ns(c - last_rise) < T_PERIOD - eps:
                        bad(c, "SCL period %.0f ns < %d (fSCL above 100 kHz)" % (ns(c - last_rise), T_PERIOD))
                    if last_sda is not None and ns(c - last_sda) < T_SU_DAT - eps:
                        bad(c, "tSU;DAT %.0f ns < %d" % (ns(c - last_sda), T_SU_DAT))
                    if dsda:
                        bad(c, "SDA changes in the cycle SCL rises (tSU;DAT 0)")
                last_rise = c
        if dsda and not (dscl and scl):
            if scl:                                           # SDA changes while SCL is high
                if not sda:                                   # START
                    if in_frame:
                        bad(c, "a repeated START inside a frame")
                    else:
                        if last_stop is not None and ns(c - last_stop) < T_BUF - eps:
                            bad(c, "tBUF %.0f ns < %d" % (ns(c - last_stop), T_BUF))
                    in_frame, start, pulses = True, c, 0
                    last_fall = last_rise = last_sda = None
                else:                                         # STOP
                    if not in_frame:
                        bad(c, "a STOP outside a frame")
                    else:
                        if last_rise is not None and ns(c - last_rise) < T_SU_STO - eps:
                            bad(c, "tSU;STO %.0f ns < %d" % (ns(c - last_rise), T_SU_STO))
                        if pulses != PULSES:
                            bad(c, "%d SCL pulses in the frame, not %d" % (pulses, PULSES))
                        else:
                            frames += 1
                    in_frame, last_stop = False, c
            else:                                             # SDA changes while SCL is low
                if in_frame and last_fall is not None and ns(c - last_fall) > T_VD_DAT + eps:
                    bad(c, "SDA changes %.0f ns after SCL fell (tVD;DAT %d)" % (ns(c - last_fall), T_VD_DAT))
                last_sda = c
    if in_frame:
        bad(t_end, "a frame has no STOP by the end of the run")
    return faults, frames


# ---------------------------------------------------------------- the model

def model_edges(frames, clk_hz, device=True, late_data=False):
    """The judge's own waveform: a 100 kHz master (SCL high 5 us, low 5 us,
    data 1 us after each fall), the LTC2607 model's ACKs, 10 us between
    frames. ({"scl": edges, "sda": edges}, t_end)."""
    us = lambda x: int(round(x * clk_hz / 1e6))
    t = us(20)
    scl_pts, sda_pts = [(0, 1)], [(0, 1)]       # (cycle, level) of SCL and of the pad SDA
    for fr in frames:
        addr, cb, msb, lsb = fr
        ack = device and acked(addr)
        sda_pts.append((t, 0))                   # START
        t += us(5)
        bits = []
        for b in ((addr << 1), cb, msb, lsb):
            bits += [(b >> (7 - i)) & 1 for i in range(8)] + [None]
        for bit in bits:
            scl_pts.append((t, 0))
            lvl = (0 if ack else 1) if bit is None else bit
            sda_pts.append((t + us(3.6 if late_data else 1), lvl))
            t += us(5)
            scl_pts.append((t, 1))
            t += us(5)
        scl_pts.append((t, 0))
        sda_pts.append((t + us(1), 0))
        t += us(5)
        scl_pts.append((t, 1))
        t += us(5)
        sda_pts.append((t, 1))                   # STOP
        t += us(10)

    def clean(pts):
        out = []
        for c, v in pts:
            if out and out[-1][0] == c:
                out[-1] = (c, v)
            elif not out or out[-1][1] != v:
                out.append((c, v))
        return [e for i, e in enumerate(out) if i == 0 or e[1] != out[i - 1][1]]
    return {"scl": clean(scl_pts), "sda": clean(sda_pts)}, t + us(20)


def bit_window(scl_edges, n):
    """[c0, c1): from the middle of the SCL low before the n-th SCL pulse
    (counted from 0) to the middle of the low after it, so an inverted SDA
    there flips one bit and makes no START or STOP."""
    rises = [c for c, v in scl_edges[1:] if v == 1]
    falls = [c for c, v in scl_edges[1:] if v == 0]
    r = rises[n]
    f0 = max(c for c in falls if c < r)
    f1 = min(c for c in falls if c > r)
    r1 = min(c for c in rises if c > f1)
    return (f0 + r) // 2, (f1 + r1) // 2


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, frames, path=None, device=True):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    dac = rig.add(Ltc2607()) if device else None
    rig.send([b for fr in frames for b in fr])
    rig.run(cycles=run_cycles(clk_hz, len(frames)))
    return rig, dac


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: the firmware writer's hand-in (TASK.md)" % pj.fw_path(FW))


def check_decode(vcd, frames, device=True):
    try:
        got, i2c, problems = decoded(vcd)
    except DecodeFail as e:
        raise AssertionError(str(e))
    assert not problems, "warning or error annotations: %s" % (problems[:5],)
    want = [expected(f) for f in frames]
    assert got == want, "sent %s\nltc26x7 read %s" % (want, got)
    assert len(i2c) == len(frames), "%d I2C frames for %d sent" % (len(i2c), len(frames))
    for k, (fr, f) in enumerate(zip(i2c, frames)):
        assert fr["bytes"] == [("W", f[0]), f[1], f[2], f[3]], \
            "frame %d: i2c read %s, sent %s" % (k, fr["bytes"], f)
        if device is not None:
            a = "ACK" if device and acked(f[0]) else "NACK"
            assert fr["acks"] == [a] * 4, "frame %d to %02X: ACK slots %s, the device answered %s" % (
                k, f[0], fr["acks"], a)


# ---------------------------------------------------------------- tests

TIMING_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _fits_report(path, clk_hz=None):
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ltc26x7_fits(clk_hz):
    need_fw()
    with open(pj.fw_path(FW)) as f:
        src = f.read()
    assert re.search(r"(?im)^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src), ".equ CLK_HZ, 60000000 missing"
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256, "%d words" % words
    for clk in (clk_hz, None):
        ok, report = _fits_report(pj.fw_path(FW), clk)
        assert ok, report
        assert not TIMING_FAULT.search(report), "a LATE, UNBOUNDED or LIMIT line (waived or not):\n" + report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ltc26x7_decodes(clk_hz, tmp_path):
    need_fw()
    frames = messages(10 if clk_hz == pj.CLOCKS[0] else 6, seed=clk_hz)
    rig, dac = run_fw(clk_hz, frames)
    assert not dac.pushpull, "SCL or SDA driven high (push-pull) at (cycle, pin) %s" % dac.pushpull
    check_decode(rig.vcd(tmp_path / "d.vcd", PINS), frames)
    want = [status(f) for f in frames]
    assert rig.out[0] == want, "outbox %s, the ACK slots were %s" % (
        " ".join("%02X" % b for b in rig.out[0]), " ".join("%02X" % b for b in want))


def test_ltc26x7_timing():
    need_fw()
    clk = pj.CLOCKS[0]
    frames = messages(10, seed=clk)
    rig, dac = run_fw(clk, frames)
    faults, n = timing_faults(rig.edges(SCL), rig.edges(SDA), clk, rig.cycle)
    assert not faults, "\n".join(faults)
    assert n == len(frames), "%d whole frames on the bus for %d sent" % (n, len(frames))
    assert not dac.pushpull, "SCL or SDA driven high (push-pull) at (cycle, pin) %s" % dac.pushpull


@pj.need_sigrok()
def test_ltc26x7_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    frames = messages(10, seed=clk)
    rig, _ = run_fw(clk, frames)
    e = rig.edges(SDA)
    c0, c1 = bit_window(rig.edges(SCL), 9 + 9 + 3)          # bit 4 of the first frame's MSB
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": pj.invert(e, c0, c1)})
    try:
        got, _, _ = decoded(vcd)
    except DecodeFail:
        return
    assert got != [expected(f) for f in frames]


@pj.need_sigrok()
def test_ltc26x7_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    frames = messages(10, seed=clk)
    sig, t_end = model_edges(frames, clk)
    faults, n = timing_faults(sig["scl"], sig["sda"], clk, t_end)
    assert not faults and n == len(frames), faults
    assert t_end <= run_cycles(clk, len(frames)), "the model needs longer than the run"
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), frames)
    # no device: every ACK slot NACK, the same ltc26x7 content
    sig0, t0 = model_edges(frames, clk, device=False)
    check_decode(pj.write_vcd(tmp_path / "m0.vcd", clk, sig0, t0), frames, device=False)
    # broken: one data bit inverted
    c0, c1 = bit_window(sig["scl"], 9 + 9 + 3)
    broken = dict(sig, sda=pj.invert(sig["sda"], c0, c1))
    try:
        got, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    except DecodeFail:
        got = None
    assert got != [expected(f) for f in frames]
    # data changed 3.6 us after SCL falls: a timing fault
    late, t_late = model_edges(frames, clk, late_data=True)
    faults, _ = timing_faults(late["scl"], late["sda"], clk, t_late)
    assert any("tVD;DAT" in f for f in faults), faults


@pj.need_sigrok()
def test_ltc26x7_selfcheck_dac_model(tmp_path):
    """The Python LTC2607 on a Rig (a firmware that only halts, the master's
    lines played from the judge's waveform through the pull-up level): it
    pulls SDA in the ACK slots of frames to its own and the global address
    only, and the recording passes the timing and decode checks."""
    clk = pj.CLOCKS[0]
    frames = messages(10, seed=clk)
    sig, t_end = model_edges(frames, clk, device=False)
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = pj.Rig(str(null), clk)
    dac = Ltc2607()
    scl, sda = list(sig["scl"]), list(sig["sda"])

    def master(r):
        c = r.cycle
        while len(scl) > 1 and scl[1][0] <= c:
            scl.pop(0)
        while len(sda) > 1 and sda[1][0] <= c:
            sda.pop(0)
        r.set_ext(SCL, scl[0][1])
        r.set_ext(SDA, sda[0][1] and not dac.pulling)
    rig.add(master)
    rig.add(dac)
    rig.run(cycles=t_end)
    faults, n = timing_faults(rig.edges(SCL), rig.edges(SDA), clk, rig.cycle)
    assert not faults and n == len(frames), faults
    check_decode(rig.vcd(tmp_path / "r.vcd", PINS), frames, device=True)


@pj.need_sigrok()
def test_ltc26x7_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    frames = messages(10, seed=clk)
    rig, _ = run_fw(clk, frames, str(null))
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n.vcd", PINS), frames)


# ---------------------------------------------------------------- RTL and bench

RTL_FRAMES = [(GLOBAL_ADDR, 0x3F, 0xA5, 0x3C), (0x10, 0x00, 0x12, 0x34)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): two frames, no device
    on the bus (every ACK slot reads NACK; the firmware sends every byte)."""
    clk = clk_hz
    frames = list(RTL_FRAMES)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), frames, device=None)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[b for f in frames for b in f], models=[],
                cycles=run_cycles(clk, len(frames)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ltc26x7_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert rig.out[0] == [0x0F] * len(RTL_FRAMES), "outbox %s with no device on the bus" % rig.out[0]
