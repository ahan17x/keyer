"""Judge for catalogue tier 2, T2-2: `ade77xx` (Analog Devices ADE7758
energy-metering IC on SPI), sigrok's `ade77xx` stacked on `spi`.

Keyer plays the ADE7758 (the SPI slave). The judge plays the meter's MCU,
the SPI master, with a Python model on the input pins: it lowers CS, clocks
a command byte (bit 7 = 1 write, 0 read; bits 6:0 the register address) and
then the register's bytes, most significant byte first, in SPI mode 1
(SCLK idles low, both sides sample on the falling edge). For a write the
master sends the data on DIN; for a read the firmware shifts it out on DOUT.
The firmware answers reads with bytes the host put in thread 0's inbox,
except the checksum register CHKSUM (0x7E), which it computes itself: the
number of 1 bits shifted out in the previous read (KT2.10). It puts every
command byte and every byte written to it in its outbox.

Facts (KT2.n) are in facts.md; the sheet the writer gets is TASK.md.
"""

import os
import random
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ade77xx.s"
SCLK, DIN, CS = 11, 12, 13          # ui3, ui4, ui5: driven by the judge's master
DOUT = 21                           # uo5: the firmware's data output
PINS = {"sclk": SCLK, "din": DIN, "cs": CS, "dout": DOUT}
STACK = ["spi:clk=sclk:mosi=din:miso=dout:cs=cs:cpol=0:cpha=1", "ade77xx"]

SCLK_HZ = 500_000                   # the master's clock: 1 us high, 1 us low (KT2.4 allows up to 10 MHz)
T9_NS = 4000                        # read command to first read clock (KT2.6, the minimum)
T_ACC_NS = 500                      # a read bit is on DOUT within this after SCLK rises (sheet's rule)
T_REL_NS = 1000                     # DOUT back to 0 within this after CS rises (sheet's rule)
START_NS = 20_000                   # first CS fall after reset
RTL_CLK_HZ = 24_000_000             # the nightly RTL run (F-005: the wire timing stays real)
RTL_SCLK_HZ = 100_000               # rtl_case: 5 us half periods, 5 samples at the bench's 1 MS/s

# ADE7758 register list, datasheet Table 17 (KT2.8): address -> (name, R or R/W, bits).
# The names are the decoder's spelling (lists.py), which matches the table.
REGS = {
    0x01: ("AWATTHR", "R", 16), 0x02: ("BWATTHR", "R", 16), 0x03: ("CWATTHR", "R", 16),
    0x04: ("AVARHR", "R", 16), 0x05: ("BVARHR", "R", 16), 0x06: ("CVARHR", "R", 16),
    0x07: ("AVAHR", "R", 16), 0x08: ("BVAHR", "R", 16), 0x09: ("CVAHR", "R", 16),
    0x0A: ("AIRMS", "R", 24), 0x0B: ("BIRMS", "R", 24), 0x0C: ("CIRMS", "R", 24),
    0x0D: ("AVRMS", "R", 24), 0x0E: ("BVRMS", "R", 24), 0x0F: ("CVRMS", "R", 24),
    0x10: ("FREQ", "R", 12), 0x11: ("TEMP", "R", 8), 0x12: ("WFORM", "R", 24),
    0x13: ("OPMODE", "RW", 8), 0x14: ("MMODE", "RW", 8), 0x15: ("WAVMODE", "RW", 8),
    0x16: ("COMPMODE", "RW", 8), 0x17: ("LCYCMODE", "RW", 8), 0x18: ("Mask", "RW", 24),
    0x19: ("Status", "R", 24), 0x1A: ("RSTATUS", "R", 24), 0x1B: ("ZXTOUT", "RW", 16),
    0x1C: ("LINECYC", "RW", 16), 0x1D: ("SAGCYC", "RW", 8), 0x1E: ("SAGLVL", "RW", 8),
    0x1F: ("VPINTLVL", "RW", 8), 0x20: ("IPINTLVL", "RW", 8), 0x21: ("VPEAK", "R", 8),
    0x22: ("IPEAK", "R", 8), 0x23: ("Gain", "RW", 8),
    0x24: ("AVRMSGAIN", "RW", 12), 0x25: ("BVRMSGAIN", "RW", 12), 0x26: ("CVRMSGAIN", "RW", 12),
    0x27: ("AIGAIN", "RW", 12), 0x28: ("BIGAIN", "RW", 12), 0x29: ("CIGAIN", "RW", 12),
    0x2A: ("AWG", "RW", 12), 0x2B: ("BWG", "RW", 12), 0x2C: ("CWG", "RW", 12),
    0x2D: ("AVARG", "RW", 12), 0x2E: ("BVARG", "RW", 12), 0x2F: ("CVARG", "RW", 12),
    0x30: ("AVAG", "RW", 12), 0x31: ("BVAG", "RW", 12), 0x32: ("CVAG", "RW", 12),
    0x33: ("AVRMSOS", "RW", 12), 0x34: ("BVRMSOS", "RW", 12), 0x35: ("CVRMSOS", "RW", 12),
    0x36: ("AIRMSOS", "RW", 12), 0x37: ("BIRMSOS", "RW", 12), 0x38: ("CIRMSOS", "RW", 12),
    0x39: ("AWATTOS", "RW", 12), 0x3A: ("BWATTOS", "RW", 12), 0x3B: ("CWATTOS", "RW", 12),
    0x3C: ("AVAROS", "RW", 12), 0x3D: ("BVAROS", "RW", 12), 0x3E: ("CVAROS", "RW", 12),
    0x3F: ("APHCAL", "RW", 7), 0x40: ("BPHCAL", "RW", 7), 0x41: ("CPHCAL", "RW", 7),
    0x42: ("WDIV", "RW", 8), 0x43: ("VARDIV", "RW", 8), 0x44: ("VADIV", "RW", 8),
    0x45: ("APCFNUM", "RW", 16), 0x46: ("APCFDEN", "RW", 12), 0x47: ("VARCFNUM", "RW", 16),
    0x48: ("VARCFDEN", "RW", 12), 0x7E: ("CHKSUM", "R", 8), 0x7F: ("Version", "R", 8),
}
CHKSUM = 0x7E


def nbytes(addr):
    return (REGS[addr][2] + 7) // 8


# ---------------------------------------------------------------- transactions

def txn(kind, addr=0, value=0, bits=0):
    """kind 'r' (read), 'w' (write) or 'abort' (CS rises after `bits` bits of
    a command byte whose address is `addr`). A CHKSUM read's value is filled
    in by expected()."""
    return {"kind": kind, "addr": addr, "value": value, "bits": bits}


def rand_value(rng, addr):
    v = rng.randrange(1, 1 << REGS[addr][2])
    if addr == 0x13:
        v &= ~0x40                  # OPMODE bit 6 is the chip's software reset
    return v


def transactions(seed=2):
    """Several register accesses: every width (7, 8, 12, 16, 24 bits) read and
    written, CHKSUM after a read and twice in a row, a command aborted by CS,
    then random accesses."""
    rng = random.Random(seed)
    t = [txn("r", 0x7F, rng.randrange(1, 256)),
         txn("w", 0x13, rand_value(rng, 0x13)),
         txn("r", 0x0A, rand_value(rng, 0x0A)),
         txn("r", CHKSUM),
         txn("r", CHKSUM),
         txn("abort", 0x1C, bits=3),
         txn("w", 0x18, rand_value(rng, 0x18)),
         txn("r", 0x01, rand_value(rng, 0x01)),
         txn("w", 0x2A, rand_value(rng, 0x2A)),
         txn("r", 0x10, rand_value(rng, 0x10)),
         txn("w", 0x3F, rand_value(rng, 0x3F)),
         txn("r", 0x12, rand_value(rng, 0x12)),
         txn("r", CHKSUM)]
    plain = sorted(a for a in REGS if a != CHKSUM)
    for _ in range(10):
        a = rng.choice(plain)
        if REGS[a][1] == "RW" and rng.random() < 0.5:
            t.append(txn("w", a, rand_value(rng, a)))
        else:
            t.append(txn("r", a, rand_value(rng, a)))
        if rng.random() < 0.25:
            t.append(txn("r", CHKSUM))
    return t


def popcount(v):
    return bin(v).count("1")


def expected(txns):
    """(annotation texts, inbox bytes, outbox bytes, txns with CHKSUM values).
    CHKSUM reads back the number of 1 bits shifted out in the previous read,
    a CHKSUM read included (KT2.9)."""
    anns, inbox, outbox, done = [], [], [], []
    ck = None
    for t in txns:
        t = dict(t)
        if t["kind"] == "abort":
            done.append(t)
            continue
        a = t["addr"]
        n = nbytes(a)
        data = []
        if t["kind"] == "r":
            if a == CHKSUM:
                assert ck is not None, "a CHKSUM read needs a read before it"
                t["value"] = ck
            else:
                inbox += [(t["value"] >> (8 * (n - 1 - i))) & 0xFF for i in range(n)]
            ck = popcount(t["value"])
            outbox.append(a)
        else:
            data = [(t["value"] >> (8 * (n - 1 - i))) & 0xFF for i in range(n)]
            outbox += [0x80 | a] + data
        anns.append("%s: %#x" % (REGS[a][0], t["value"]))
        done.append(t)
    return anns, inbox, outbox, done


# ---------------------------------------------------------------- the master

def schedule(txns, cyc, sclk_hz=SCLK_HZ, start_ns=START_NS, gaps_ns=None):
    """The master's pin events [(cycle, pin, level)] and the end cycle. `cyc`
    converts ns to cycles (rig.cycles). Times follow the datasheet's minimums
    or more (KT2.5, KT2.6, KT2.7): CS falls, a half period later SCLK rises;
    DIN changes on rising edges; 4 us from a read command's last falling
    edge to the first read clock; CS rises a half period after the last
    falling edge; CS stays high 2 to 6 us between transactions."""
    half = 1e9 / (2 * sclk_hz)
    rng = random.Random(7)
    ev = [(0, CS, 1), (0, SCLK, 0), (0, DIN, 0)]
    t = float(start_ns)
    for k, x in enumerate(txns):
        if x["kind"] == "abort":
            cmd, nbits = 0x80 | x["addr"], x["bits"]
            bits = [(cmd >> (7 - i)) & 1 for i in range(nbits)]
            gap_after = []
        else:
            cmd = (0x80 if x["kind"] == "w" else 0) | x["addr"]
            n = nbytes(x["addr"])
            bits = [(cmd >> (7 - i)) & 1 for i in range(8)]
            if x["kind"] == "w":
                bits += [(x["value"] >> (8 * n - 1 - i)) & 1 for i in range(8 * n)]
            else:
                bits += [0] * (8 * n)          # DIN is not looked at during a read
            gap_after = [8] if x["kind"] == "r" else []
        ev.append((cyc(t), CS, 0))
        t += half
        for i, b in enumerate(bits):
            if i in gap_after:
                t += T9_NS - half              # falling edge to next rise: t9
            ev.append((cyc(t), SCLK, 1))
            ev.append((cyc(t), DIN, b))
            t += half
            ev.append((cyc(t), SCLK, 0))
            t += half
        ev.append((cyc(t), CS, 1))
        ev.append((cyc(t), DIN, 0))
        t += (gaps_ns[k] if gaps_ns else rng.choice((2000, 3000, 4000, 6000)))
    return ev, cyc(t)


def master(txns, sclk_hz=SCLK_HZ):
    """A Rig model (rig.cycle, rig.cycles, rig.set_ext only) that plays the
    schedule on SCLK, DIN and CS."""
    st = {"ev": None, "i": 0}

    def model(rig):
        if st["ev"] is None:
            st["ev"] = sorted(schedule(txns, rig.cycles, sclk_hz)[0], key=lambda e: e[0])
        ev, i, c = st["ev"], st["i"], rig.cycle
        while i < len(ev) and ev[i][0] <= c:
            rig.set_ext(ev[i][1], ev[i][2])
            i += 1
        st["i"] = i
    return model


def to_edges(events, pin):
    """[(cycle, level)] of one pin from schedule events (later events win)."""
    lv = {}
    for c, p, v in events:
        if p == pin:
            lv[c] = v
    out = []
    for c in sorted(lv):
        if not out or out[-1][1] != lv[c]:
            out.append((c, lv[c]))
    return out


# ---------------------------------------------------------------- judging

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def frames(sig):
    """Per CS-low window: (cs_fall, cs_rise, [(rise, fall, din)]) from the
    recording. A window still open at the end has cs_rise None."""
    cs, sck, din = sig["cs"], sig["sclk"], sig["din"]
    out = []
    lows = []
    for (c0, v), nxt in zip(cs, cs[1:] + [(None, None)]):
        if v == 0:
            lows.append((c0, nxt[0]))
    for f0, f1 in lows:
        bits = []
        rise = None
        for c, v in sck:
            if c < f0 or (f1 is not None and c > f1):
                continue
            if v == 1:
                rise = c
            elif rise is not None:
                bits.append((rise, c, level_at(din, c)))
                rise = None
        out.append((f0, f1, bits))
    return out


def timing_faults(sig, cyc):
    """The sheet's DOUT rules, measured on the recording (cycles):
    - DOUT is 0 when the recording starts and at every CS fall;
    - while CS is low, DOUT changes only within T_ACC after a rising SCLK
      edge of a read data bit (bit 8 on of a read: the command's bit 7 is 0);
    - DOUT is 0 from T_REL after each CS rise until the next CS fall, and
      changes then only by falling to 0 within T_REL of the rise."""
    acc, rel = cyc(T_ACC_NS), cyc(T_REL_NS)
    dout = sig["dout"]
    faults = []
    if dout[0][1] != 0:
        faults.append("DOUT is 1 at reset")
    windows = []                        # (start, end) where a DOUT edge is allowed
    fr = frames(sig)
    for f0, f1, bits in fr:
        if level_at(dout, f0) != 0:
            faults.append("DOUT is 1 when CS falls at cycle %d" % f0)
        if len(bits) >= 8 and bits[0][2] == 0:
            for r, _, _ in bits[8:]:
                windows.append((r, r + acc))
        if f1 is not None:
            windows.append((f1, f1 + rel))
            if level_at(dout, f1 + rel) != 0:
                faults.append("DOUT is still 1 %d cycles after CS rises at cycle %d" % (rel, f1))
    for c, v in dout[1:]:
        if not any(a <= c <= b for a, b in windows):
            faults.append("DOUT changes to %d at cycle %d, outside a read bit's %d cycles after "
                          "SCLK rises and the %d cycles after CS rises" % (v, c, acc, rel))
    return faults


def decoded(vcd):
    """(texts of ade77xx's register reads and writes in time order, problems:
    every warning annotation of either layer)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text or a.row == "Other"
                or "SHORT" in a.text or "nknown" in a.text]
    got = [a.text for a in anns if a.pd.startswith("ade77xx") and a.row in ("Reads", "Writes")]
    return got, problems


def model_dout(sig, txns, delay=6):
    """An ideal ADE7758's DOUT for the master's waveform: each read bit
    `delay` cycles after its rising edge, 0 `delay` cycles after CS rises."""
    _, _, _, done = expected(txns)
    reads = [t for t in done if t["kind"] != "abort"]
    ev = [(0, 0)]
    k = 0
    for f0, f1, bits in frames(sig):
        if len(bits) < 8:
            continue
        t = reads[k]
        k += 1
        if t["kind"] == "r":
            n = nbytes(t["addr"])
            vals = [(t["value"] >> (8 * n - 1 - i)) & 1 for i in range(8 * n)]
            for (r, _, _), b in zip(bits[8:], vals):
                ev.append((r + delay, b))
        ev.append((f1 + delay, 0))
    out = []
    for c, v in ev:
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


def run_fw(clk_hz, path=None, txns=None):
    txns = txns or transactions()
    _, inbox, _, _ = expected(txns)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(inbox)
    rig.add(master(txns))
    _, end = schedule(txns, rig.cycles)
    rig.run(cycles=end + rig.cycles(5000))
    return rig, txns


def recording(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def need_fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (the writer's hand-in)" % path
    return path


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ade77xx_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for line in (report + "\n" + p.stdout).splitlines():
        assert not any(w in line for w in ("LATE", "UNBOUNDED", "LIMIT")), line


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ade77xx_decodes(clk_hz, tmp_path):
    rig, txns = run_fw(clk_hz, need_fw())
    want, _, outbox, _ = expected(txns)
    got, problems = decoded(rig.vcd(tmp_path / "a.vcd", PINS))
    assert not problems, problems[:5]
    assert got == want, "sigrok read %s, sent %s" % (got, want)
    assert rig.out[0] == outbox, "outbox %s, want %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ade77xx_timing(clk_hz):
    rig, _ = run_fw(clk_hz, need_fw())
    faults = timing_faults(recording(rig), rig.cycles)
    assert not faults, faults[:5]


@pj.need_sigrok()
def test_ade77xx_broken(tmp_path):
    rig, txns = run_fw(pj.CLOCKS[0], need_fw())
    want, _, _, _ = expected(txns)
    sig = recording(rig)
    f0, f1, bits = next(fr for fr in frames(sig) if len(fr[2]) > 8 and fr[2][0][2] == 0)
    r, f, _ = bits[8]                                   # the first read bit (DB7)
    broken = pj.invert(sig["dout"], r + rig.cycles(T_ACC_NS), f + rig.cycles(200))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"dout": broken}))
    assert got != want


@pj.need_sigrok()
def test_ade77xx_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    cyc = lambda ns: int(round(ns * clk / 1e9))  # noqa: E731
    txns = transactions()
    want, _, _, _ = expected(txns)
    ev, end = schedule(txns, cyc)
    sig = {n: to_edges(ev, p) for n, p in PINS.items() if n != "dout"}
    sig["dout"] = model_dout(sig, txns)
    assert not timing_faults(sig, cyc)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, end))
    assert not problems, problems[:5]
    assert got == want, (got, want)
    # broken: one read bit inverted
    f0, f1, bits = next(fr for fr in frames(sig) if len(fr[2]) > 8 and fr[2][0][2] == 0)
    r, f, _ = bits[8]
    broken = dict(sig, dout=pj.invert(sig["dout"], r + cyc(T_ACC_NS), f + cyc(200)))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, end))
    assert got != want
    # the timing check catches a late bit and a DOUT left high
    late = dict(sig, dout=[(c + (cyc(T_ACC_NS) if c else 0), v) for c, v in sig["dout"]])
    assert timing_faults(late, cyc)
    stuck = dict(sig, dout=[e for e in sig["dout"] if not (e[1] == 0 and e[0] > 0)][:2])
    assert timing_faults(stuck, cyc)


@pj.need_sigrok()
def test_ade77xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, txns = run_fw(pj.CLOCKS[0], str(null))
    want, _, outbox, _ = expected(txns)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != want
    assert rig.out[0] != outbox


def rtl_transactions():
    return [txn("r", 0x7F, 0x5A), txn("w", 0x13, 0x04), txn("r", 0x0D, 0x1234C7),
            txn("r", CHKSUM), txn("w", 0x1C, 0xA55A), txn("r", 0x01, 0x8001)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (the board's
    50 MHz): six register accesses at SCLK 100 kHz; the inbox holds the
    six read bytes. `check` decodes the recording only."""
    txns = rtl_transactions()
    want, inbox, _, _ = expected(txns)
    cyc = lambda ns: int(round(ns * clk_hz / 1e9))  # noqa: E731
    _, end = schedule(txns, cyc, RTL_SCLK_HZ)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "sigrok read %s, sent %s" % (got, want)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox, models=[master(txns, RTL_SCLK_HZ)],
                cycles=end + cyc(2000), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ade77xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(need_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
