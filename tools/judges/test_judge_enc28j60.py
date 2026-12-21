"""Hidden judge, tier 2 T33: `enc28j60` over `spi` (docs/FACTORY.md).

Keyer is the host microcontroller of a Microchip ENC28J60 Ethernet
controller: SPI mode 0 master on CS uio4, SCK uo5, MOSI uo6, MISO ui3. The
host puts ENC28J60 commands in thread 0's inbox (TASK.md); the firmware
selects the register bank itself (ECON1.BSEL with BFC/BFS or WCR), sends
the dummy byte on MAC/MII register reads, waits 1 ms after a System Reset
Command, and puts every byte it reads (RCR, RBM) in its outbox. The judge
plays the controller with a Python model on the pins (register file in four
banks, ECON1.BSEL, 8 KB buffer with auto-incrementing ERDPT/EWRPT, SRC).

Checks: sigrok's `spi` then `enc28j60` show exactly the host's commands, in
order, with the right register names and data, besides bank selects on
ECON1, with no warning; the outbox holds the bytes read; the SPI timing
of datasheet DS39662E table 16-6 and errata DS80349C issue 2 on the edges;
a broken copy decodes differently. Facts: facts.md (SKT33 / KT33).
"""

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

FW = "enc28j60.s"
CS, SCK, MOSI, MISO = 4, 21, 22, 11          # uio4, uo5, uo6, ui3 (bench set F-007)
PINS = {"cs": CS, "sck": SCK, "mosi": MOSI, "miso": MISO}
SCK_HZ = 1_000_000                           # decode runs: -D SCK_HZ (TASK.md)
BENCH_SCK_HZ = 100_000                       # rtl_case: the AD3 samples at 1 MS/s
RTL_CLK_HZ = 6_000_000                       # nightly RTL run (F-005)
SEED = 33

# KT33 timing (ns): DS39662E table 16-6, errata DS80349C issue 2
FSCK_MAX_HZ = 20_000_000
TCSS_NS, TCSH_ETH_NS, TCSH_MAC_NS, TCSD_NS, TSU_NS, TV_NS = 50, 10, 210, 50, 10, 10
SRC_WAIT_NS = 1_000_000
# run length (TASK.md): 2 ms per SRC, 64 SCK periods per inbox byte, 100 more
RUN_SRC_NS, RUN_PER_BYTE, RUN_EXTRA = 2_000_000, 64, 100

STACK = "spi:clk=sck:miso=miso:mosi=mosi:cs=cs:cs_polarity=active-low:cpol=0:cpha=0:bitorder=msb-first:wordsize=8"
STACK_NO_MISO = "spi:clk=sck:mosi=mosi:cs=cs:cs_polarity=active-low:cpol=0:cpha=0:bitorder=msb-first:wordsize=8"

# ---------------------------------------------------------------- registers (KT33.4 to KT33.7)
# DS39662E table 3-1: the names the judge uses ((bank, address) -> name);
# 1Bh to 1Fh are common to every bank.
COMMON = {0x1B: "EIE", 0x1C: "EIR", 0x1D: "ESTAT", 0x1E: "ECON2", 0x1F: "ECON1"}
NAMES = {
    (0, 0x00): "ERDPTL", (0, 0x01): "ERDPTH", (0, 0x02): "EWRPTL", (0, 0x03): "EWRPTH",
    (0, 0x04): "ETXSTL", (0, 0x06): "ETXNDL", (0, 0x10): "EDMASTL", (0, 0x12): "EDMANDL",
    (0, 0x14): "EDMADSTL",
    (1, 0x10): "EPMCSL", (1, 0x11): "EPMCSH", (1, 0x14): "EPMOL", (1, 0x18): "ERXFCON",
    (1, 0x19): "EPKTCNT",
    (2, 0x02): "MACON3", (2, 0x0A): "MAMXFLL", (2, 0x0B): "MAMXFLH", (2, 0x16): "MIWRL",
    (2, 0x18): "MIRDL", (2, 0x19): "MIRDH",
    (3, 0x00): "MAADR5", (3, 0x01): "MAADR6", (3, 0x02): "MAADR3", (3, 0x03): "MAADR4",
    (3, 0x04): "MAADR1", (3, 0x05): "MAADR2", (3, 0x06): "EBSTSD", (3, 0x0A): "MISTAT",
    (3, 0x12): "EREVID", (3, 0x18): "EPAUSL", (3, 0x19): "EPAUSH",
}
NAMES.update({(1, i): "EHT%d" % i for i in range(8)})
NAMES.update({(1, 8 + i): "EPMM%d" % i for i in range(8)})

# Reset values (DS39662E table 3-2) of the registers above and the common
# ones; ESTAT reads CLKRDY = 1 (the controller has been powered long
# before), EREVID 06h (silicon B7, DS80349C table 1).
RESET = {(0, 0x00): 0xFA, (0, 0x01): 0x05, (1, 0x18): 0xA1, (2, 0x0B): 0x06, (3, 0x12): 0x06,
         (3, 0x19): 0x10, ("c", 0x1D): 0x01, ("c", 0x1E): 0x80}
MASK = {(0, 0x01): 0x1F, (0, 0x03): 0x1F}                    # pointer high bytes: 5 bits
READ_ONLY = [(1, 0x19), (2, 0x18), (2, 0x19), (3, 0x0A), (3, 0x12)]
WRITABLE = ([(0, a) for a in (0x04, 0x06, 0x10, 0x12, 0x14)]
            + [(1, a) for a in list(range(0x10)) + [0x10, 0x11, 0x14, 0x18]]
            + [(2, a) for a in (0x02, 0x0A, 0x0B, 0x16)]
            + [(3, a) for a in (0, 1, 2, 3, 4, 5, 6, 0x18, 0x19)])


def mac_mii(bank, addr):
    """KT33.6: MAC and MII registers (names MA.., MI..): bank 2 00h-19h, bank 3
    00h-05h and 0Ah (of the implemented, unreserved addresses)."""
    return (bank == 2 and addr <= 0x19) or (bank == 3 and (addr <= 5 or addr == 0x0A))


def reg_name(bank, addr):
    return COMMON[addr] if addr >= 0x1B else NAMES[(bank, addr)]


ETH_BITS = [r for r in WRITABLE if not mac_mii(*r)]          # BFS/BFC: ETH registers only (KT33.9)

# ---------------------------------------------------------------- the controller

class Enc28j60:
    """The controller on the SPI pins: mode 0, MSB first (KT33.1, KT33.2).
    cs_fall()/cs_rise(), rise(mosi) at each SCK rise, fall() at each SCK
    fall returns the next MISO level (None: unchanged)."""

    def __init__(self, seed=SEED):
        self.rng = random.Random(seed * 7 + 1)
        self.buf = bytearray(self.rng.randrange(256) for _ in range(8192))
        self.reset()
        self.active = False
        self.log = []          # (header, [mosi bytes], [miso bytes]) per CS window
        self.miso_level = 0

    def reset(self):
        self.regs = dict(RESET)
        self.regs[("c", 0x1F)] = 0x00                       # ECON1: bank 0

    def key(self, addr):
        return ("c", addr) if addr >= 0x1B else (self.regs[("c", 0x1F)] & 3, addr)

    def rd(self, k):
        return self.regs.get(k, 0)

    def wr(self, k, v):
        if k in READ_ONLY or k == ("c", 0x1D):
            return
        self.regs[k] = v & MASK.get(k, 0xFF)

    def ptr(self, lo):
        return self.rd((0, lo)) | (self.rd((0, lo + 1)) << 8)

    def set_ptr(self, lo, v):
        v &= 0x1FFF
        self.regs[(0, lo)] = v & 0xFF
        self.regs[(0, lo + 1)] = v >> 8

    # SPI
    def cs_fall(self):
        self.active = True
        self.bits = self.cur = 0
        self.mosi, self.miso = [], []
        self.shift = None
        self.obit = 7
        self.mbits = 0

    def cs_rise(self):
        if self.active:
            self.log.append((self.mosi[0] if self.mosi else None, list(self.mosi), list(self.miso)))
            if self.mosi == [0xFF]:
                self.reset()                                # SRC (KT33.10)
        self.active = False
        return 0                                            # SO released (TDIS)

    def rise(self, mosi):
        if not self.active:
            return
        self.cur = (self.cur << 1) | (mosi & 1)
        self.mbits = (self.mbits << 1) | (self.miso_level & 1)
        self.bits += 1
        if self.bits == 8:
            self.byte(self.cur)
            self.miso.append(self.mbits & 0xFF)
            self.bits = self.cur = self.mbits = 0

    def fall(self):
        if not self.active:
            return None
        if self.bits == 0:                                  # a byte has just ended
            self.shift = self.next_out()
            self.obit = 7
        if self.shift is None:
            return 0
        v = (self.shift >> self.obit) & 1
        self.obit -= 1
        return v

    def next_out(self):
        h, n = self.mosi[0], len(self.mosi)
        op = h & 0xE0
        if op == 0x00:                                      # RCR
            a = h & 0x1F
            k = self.key(a)
            mac = isinstance(k[0], int) and mac_mii(k[0], a)
            if mac and n == 1:
                return self.rng.randrange(256)              # dummy byte (KT33.6)
            if n == (2 if mac else 1):
                return self.rd(k)
            return None
        if h == 0x3A:                                       # RBM
            return self.buf[self.ptr(0)]
        return None

    def byte(self, v):
        self.mosi.append(v)
        h, n = self.mosi[0], len(self.mosi)
        if n == 1:
            return
        op, a = h & 0xE0, h & 0x1F
        if op == 0x40 and n == 2:                           # WCR
            self.wr(self.key(a), v)
        elif op == 0x80 and n == 2:                         # BFS
            k = self.key(a)
            self.wr(k, self.rd(k) | v)
        elif op == 0xA0 and n == 2:                         # BFC
            k = self.key(a)
            self.wr(k, self.rd(k) & ~v)
        elif h == 0x7A:                                     # WBM, AUTOINC
            p = self.ptr(2)
            self.buf[p] = v
            self.set_ptr(2, p + 1)
        elif h == 0x3A:                                     # RBM, AUTOINC
            self.set_ptr(0, self.ptr(0) + 1)

    def transfer(self, data):
        """One CS window at the byte level (no pins): the MISO bytes."""
        self.cs_fall()
        for b in data:
            for i in range(7, -1, -1):
                self.rise((b >> i) & 1)
                v = self.fall()
                if v is not None:
                    self.miso_level = v
        self.miso_level = self.cs_rise()
        return self.log[-1][2]


def pin_model(enc, clk_hz):
    """The controller as a Rig model: reads CS, SCK, MOSI, drives MISO (ui3)
    TV = 10 ns after an SCK fall, rounded up to whole cycles (one cycle at
    60, 50 and 6 MHz)."""
    delay = max(1, int(math.ceil(TV_NS * clk_hz / 1e9)))
    st = {"cs": None, "sck": None, "pend": None}

    def model(rig):
        c = rig.cycle
        if st["pend"] is not None and c >= st["pend"][0]:
            rig.set_ext(MISO, st["pend"][1])
            enc.miso_level = st["pend"][1]
            st["pend"] = None
        cs, sck, mosi = rig.level(CS), rig.level(SCK), rig.level(MOSI)
        if st["cs"] is None:
            st["cs"], st["sck"] = cs, sck
            return
        if cs != st["cs"]:
            if cs == 0:
                enc.cs_fall()
            else:
                st["pend"] = (c + delay, enc.cs_rise())
        if sck != st["sck"] and cs == 0:
            if sck == 1:
                enc.rise(mosi)
            else:
                v = enc.fall()
                if v is not None:
                    st["pend"] = (c + delay, v)
        st["cs"], st["sck"] = cs, sck

    return model


# ---------------------------------------------------------------- the host's commands

def inbox_bytes(cmd):
    k = cmd[0]
    if k == "SRC":
        return [0xFF]
    if k == "RCR":
        return [cmd[2], cmd[1]]
    if k in ("WCR", "BFS", "BFC"):
        return [{"WCR": 0x40, "BFS": 0x80, "BFC": 0xA0}[k] | cmd[2], cmd[1], cmd[3]]
    if k == "RBM":
        return [0x3A, cmd[1]]
    if k == "WBM":
        return [0x7A, len(cmd[1])] + list(cmd[1])
    raise ValueError(cmd)


def commands(seed=SEED, stories=14):
    """The host's command list: SRC, then register and buffer stories, a
    second SRC in the middle followed by an access in the bank used just
    before it (a firmware that forgets SRC resets the bank reads the wrong
    register), and reads of reset values."""
    rng = random.Random(seed)
    kinds = ["rw"] * 6 + ["bits"] * 3 + ["buf"] * 2 + ["ro"] * 3
    rng.shuffle(kinds)
    kinds = kinds[:stories]
    cmds = [("SRC",)]
    last_bank = [0]

    def reg(pool):
        b, a = rng.choice(pool)
        last_bank[0] = b
        return b, a

    def any_bank(b, a):
        return (rng.randrange(4), a) if a >= 0x1B else (b, a)

    def story(kind):
        out = []
        if kind == "rw":
            b, a = reg(WRITABLE)
            out += [("WCR", b, a, rng.randrange(256)), ("RCR", b, a)]
        elif kind == "bits":
            b, a = reg(ETH_BITS)
            out += [("WCR", b, a, rng.randrange(256)), ("BFS", b, a, rng.randrange(1, 256)),
                    ("BFC", b, a, rng.randrange(1, 256)), ("RCR", b, a)]
        elif kind == "buf":
            p = rng.randrange(0, 0x400)
            n = rng.randrange(1, 9)
            data = bytes(rng.randrange(256) for _ in range(n))
            out += [("WCR", 0, 0x02, p & 0xFF), ("WCR", 0, 0x03, p >> 8), ("WBM", data),
                    ("WCR", 0, 0x00, p & 0xFF), ("WCR", 0, 0x01, p >> 8), ("RBM", n)]
            last_bank[0] = 0
        elif kind == "ro":
            if rng.random() < 0.5:
                b, a = reg(READ_ONLY)
            else:
                b, a = any_bank(rng.randrange(4), rng.choice([0x1B, 0x1C, 0x1D, 0x1E]))
            out.append(("RCR", b, a))
        return out

    half = len(kinds) // 2
    for kind in kinds[:half]:
        cmds += story(kind)
    # end the first half in a bank other than 0, SRC, then use that bank again
    b, a = rng.choice([r for r in WRITABLE if r[0] != 0])
    cmds += [("WCR", b, a, rng.randrange(256)), ("RCR", b, a), ("SRC",)]
    cmds += [("RCR", b, a)]                                         # reset value after SRC
    resets = [(1, 0x18), (2, 0x0B), (3, 0x19), (0, 0x01)]
    rng.shuffle(resets)
    cmds += [("RCR", rb, ra) for rb, ra in resets[:2]] + [("RCR", rng.randrange(4), 0x1E)]
    for kind in kinds[half:]:
        cmds += story(kind)
    return cmds


def reference_transactions(cmds):
    """A host that selects banks with BFC ECON1 03h then BFS ECON1 bank:
    [(mosi bytes, is SRC)]. The judge's own waveform uses it."""
    out, bank = [], None
    for c in cmds:
        k = c[0]
        if k == "SRC":
            out.append(([0xFF], True))
            bank = 0
            continue
        if k in ("RCR", "WCR", "BFS", "BFC"):
            b, a = c[1], c[2]
            if a < 0x1B and b != bank:
                out.append(([0xBF, 0x03], False))
                if b:
                    out.append(([0x9F, b], False))
                bank = b
            if k == "RCR":
                out.append(([a] + ([0] if mac_mii(b, a) else []) + [0], False))
            else:
                out.append(([inbox_bytes(c)[0], c[3]], False))
        elif k == "RBM":
            out.append(([0x3A] + [0] * c[1], False))
        elif k == "WBM":
            out.append(([0x7A] + list(c[1]), False))
    return out


def expected(cmds, seed=SEED):
    """([(command text, [field texts])], outbox bytes) the controller model
    gives for the host's commands."""
    enc = Enc28j60(seed)
    exp, outbox = [], []
    tx = reference_transactions(cmds)
    i = 0
    for c in cmds:
        # run the reference host's bank selects first
        while tx[i][0][0] in (0xBF, 0x9F):
            enc.transfer(tx[i][0])
            i += 1
        miso = enc.transfer(tx[i][0])
        i += 1
        k = c[0]
        if k == "SRC":
            exp.append(("System Reset Command", []))
        elif k == "RCR":
            b, a = c[1], c[2]
            mac = a < 0x1B and mac_mii(b, a)
            v = miso[-1]
            outbox.append(v)
            exp.append(("Read Control Register",
                        ["Reg " + reg_name(b, a)] + (["Dummy Byte"] if mac else []) + ["Data 0x%02X" % v]))
        elif k == "WCR":
            exp.append(("Write Control Register", ["Reg " + reg_name(c[1], c[2]), "Data 0x%02X" % c[3]]))
        elif k in ("BFS", "BFC"):
            exp.append(({"BFS": "Bit Field Set", "BFC": "Bit Field Clear"}[k],
                        ["Reg " + reg_name(c[1], c[2]), "Data 0b{0:08b}".format(c[3])]))
        elif k == "RBM":
            outbox += miso[1:]
            exp.append(("Read Buffer Memory: Length %d" % c[1], ["Data 0x%02X" % v for v in miso[1:]]))
        elif k == "WBM":
            exp.append(("Write Buffer Memory: Length %d" % len(c[1]), ["Data 0x%02X" % v for v in c[1]]))
    return exp, bytes(outbox)


def run_cycles(cmds, clk_hz, sck_hz):
    nsrc = sum(1 for c in cmds if c[0] == "SRC")
    nbytes = sum(len(inbox_bytes(c)) for c in cmds)
    period = clk_hz / sck_hz
    return int(clk_hz * RUN_SRC_NS * nsrc / 1e9 + (RUN_PER_BYTE * nbytes + RUN_EXTRA) * period)


def half_cycles(clk_hz, sck_hz):
    return clk_hz // (2 * sck_hz)


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(cmds, clk_hz, sck_hz, seed=SEED, tx=None, src_wait_ns=SRC_WAIT_NS, phase=None, lead=None):
    """The reference host on the pins with the controller model answering:
    ({name: edges}, t_end). Every SCK phase, CS setup, hold and high time
    is `phase` cycles (default H = CLK_HZ / (2 SCK_HZ)); MOSI changes
    `lead` cycles before each rise (default H - 2). `tx` replaces the
    reference transactions and `src_wait_ns` the wait after SRC (broken
    copies, and the limits of TASK.md)."""
    half = half_cycles(clk_hz, sck_hz)
    phase = half if phase is None else phase
    lead = phase - 2 if lead is None else lead
    delay = max(1, int(math.ceil(TV_NS * clk_hz / 1e9)))
    enc = Enc28j60(seed)
    sig = {"cs": [(0, 1)], "sck": [(0, 0)], "mosi": [(0, 0)], "miso": [(0, 0)]}

    def put(name, c, v):
        e = sig[name]
        if e[-1][1] != v:
            assert c > e[-1][0], (name, c, e[-1])
            e.append((c, v))

    t = 4 * half
    for data, src in (tx if tx is not None else reference_transactions(cmds)):
        put("cs", t, 0)
        enc.cs_fall()
        t += phase
        for b in data:
            for i in range(7, -1, -1):
                bit = (b >> i) & 1
                put("mosi", t - lead, bit)
                put("sck", t, 1)
                enc.rise(bit)
                t += phase
                put("sck", t, 0)
                v = enc.fall()
                if v is not None:
                    put("miso", t + delay, v)
                    enc.miso_level = v
                t += phase
        put("cs", t, 1)
        put("miso", t + delay, enc.cs_rise())
        enc.miso_level = 0
        t += phase
        if src:
            t += max(0, int(math.ceil(src_wait_ns * clk_hz / 1e9)) - phase)
    return sig, t + 4 * half


class _Replay:
    """A stand-in for the Rig: the levels of recorded edges, cycle by cycle."""

    def __init__(self, sig):
        self.sig, self.idx, self.cycle, self.set = sig, {n: 0 for n in sig}, 0, []

    def level(self, pin):
        n = {CS: "cs", SCK: "sck", MOSI: "mosi"}[pin]
        e, i = self.sig[n], self.idx[n]
        while i + 1 < len(e) and e[i + 1][0] <= self.cycle:
            i += 1
        self.idx[n] = i
        return e[i][1]

    def set_ext(self, pin, v):
        assert pin == MISO
        if not self.set or self.set[-1][1] != v:
            self.set.append((self.cycle, v))


def replay_miso(sig, clk_hz, t_end):
    """The MISO levels pin_model drives for a recording of CS, SCK, MOSI,
    one per change (the reset level 0 left out)."""
    r = _Replay(sig)
    r.set.append((0, 0))
    model = pin_model(Enc28j60(), clk_hz)
    for c in range(t_end):
        r.cycle = c
        model(r)
    return [v for _, v in r.set][1:]


# ---------------------------------------------------------------- decoding

def decode(vcd, miso=True):
    return pj.decode(vcd, [STACK if miso else STACK_NO_MISO, "enc28j60"])


def problems(anns):
    """Warning or error annotations of any layer."""
    return [a for a in anns if re.search(r"arning|rror", a.row) or re.search(r"arning|rror|deasserted", a.text)]


def commands_of(anns):
    """[(command text, [field texts])] from enc28j60's annotations, each
    command with the fields inside its span, in order."""
    enc = [a for a in anns if a.pd.startswith("enc28j60")]
    cmds = [a for a in enc if a.row == "Commands"]
    fields = [a for a in enc if a.row == "Fields"]
    out = []
    for c in cmds:
        fs = sorted((f for f in fields if c.start <= f.start < c.end or (f.start == c.start == c.end)),
                    key=lambda f: f.start)
        out.append((c.text, [f.text for f in fs]))
    return out


def split_bank_selects(got):
    """(commands that are not on ECON1, [bank selects that touch a bit of
    ECON1 other than BSEL1:0])."""
    rest, bad = [], []
    for cmd, fields in got:
        if cmd in ("Write Control Register", "Bit Field Set", "Bit Field Clear") \
                and fields and fields[0] == "Reg ECON1":
            v = None
            if len(fields) == 2 and fields[1].startswith("Data 0x"):
                v = int(fields[1][7:], 16)
            elif len(fields) == 2 and fields[1].startswith("Data 0b"):
                v = int(fields[1][7:], 2)
            if v is None or v & 0xFC:
                bad.append((cmd, fields))
            continue
        rest.append((cmd, fields))
    return rest, bad


def verdict(vcd, cmds, miso=True, seed=SEED):
    """A list of failures (empty: the recording shows exactly the host's
    commands)."""
    anns = decode(vcd, miso)
    errs = []
    p = problems(anns)
    if p:
        errs.append("warning annotations: %s" % [(a.pd, a.row, a.text) for a in p[:5]])
    got, bad = split_bank_selects(commands_of(anns))
    if bad:
        errs.append("bank selects that touch ECON1 bits 7:2: %s" % bad[:3])
    ncmd = len([a for a in anns if a.pd.startswith("enc28j60") and a.row == "Commands"])
    nwin = len([a for a in anns if a.pd.startswith("spi") and a.row == "MOSI transfers"])
    if ncmd != nwin:
        errs.append("%d CS windows but %d decoded commands (a window with no whole byte?)" % (nwin, ncmd))
    exp, _ = expected(cmds, seed)
    if got != exp:
        n = next((i for i, (g, e) in enumerate(zip(got, exp)) if g != e), min(len(got), len(exp)))
        errs.append("decoded %d commands (bank selects aside), expected %d; first difference at %d: "
                    "got %s, expected %s" % (len(got), len(exp), n, got[n:n + 2], exp[n:n + 2]))
    return errs


# ---------------------------------------------------------------- timing (KT33.11 to KT33.15)

def timing_faults(sig, clk_hz, sck_hz):
    """sig: {name: edges} of cs, sck, mosi. The rules of TASK.md, 'Timing':
    (faults, CS windows [{start, end, rises, data, ...}])."""
    def ns(c):
        return c * 1e9 / clk_hz
    pm = half_cycles(clk_hz, sck_hz) - 2              # shortest SCK phase and CS spacing, cycles
    cs, sck, mosi = sig["cs"], sig["sck"], sig["mosi"]
    errs = []
    if cs[0][1] != 1 or sck[0][1] != 0:
        errs.append("at reset CS must read high and SCK low")
    order = {"cs": 0, "sck": 1, "mosi": 2}
    ev = sorted([(c, "cs", v) for c, v in cs[1:]] + [(c, "sck", v) for c, v in sck[1:]]
                + [(c, "mosi", v) for c, v in mosi[1:]], key=lambda e: (e[0], order[e[1]]))
    lvl = {"cs": cs[0][1], "sck": sck[0][1], "mosi": mosi[0][1]}
    t_cs = t_mosi = src_end = None
    win, windows, bank = None, [], None
    for c, n, v in ev:
        if n == "cs":
            if lvl["sck"] != 0:
                errs.append("CS edge at cycle %d with SCK high" % c)
            if v == 0:
                if t_cs is not None and (c - t_cs < pm or ns(c - t_cs) < TCSD_NS):
                    errs.append("CS high for %d cycles before cycle %d (TCSD 50 ns; at least %d cycles)"
                                % (c - t_cs, c, pm))
                if src_end is not None and ns(c - src_end) < SRC_WAIT_NS:
                    errs.append("CS fell %.1f us after an SRC ended, at cycle %d (at least 1 ms)"
                                % (ns(c - src_end) / 1e3, c))
                win = {"start": c, "rises": [], "bits": [], "last": c, "last_fall": None}
            elif win is not None:
                win["end"] = c
                bits = win["bits"]
                win["data"] = data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
                if not bits or len(bits) % 8:
                    errs.append("CS window at cycle %d holds %d SCK rises, not whole bytes" % (win["start"], len(bits)))
                if win["last_fall"] is not None:
                    h = data[0] if data else 0
                    mac = (h & 0xE0) in (0x00, 0x40) and (h & 0x1F) < 0x1B and bank is not None \
                        and mac_mii(bank, h & 0x1F)
                    need = TCSH_MAC_NS if mac else TCSH_ETH_NS
                    if c - win["last_fall"] < pm or ns(c - win["last_fall"]) < need:
                        errs.append("CS rose %d cycles after the last SCK fall at cycle %d (TCSH %d ns; at least %d cycles)"
                                    % (c - win["last_fall"], c, need, pm))
                src_end = c if data == [0xFF] else None
                if data == [0xFF]:
                    bank = 0
                elif len(data) == 2 and data[0] & 0x1F == 0x1F and data[0] & 0xE0 in (0x40, 0x80, 0xA0):
                    op = data[0] & 0xE0
                    if op == 0x40:
                        bank = data[1] & 3
                    elif bank is not None:
                        bank = (bank | (data[1] & 3)) if op == 0x80 else (bank & ~data[1] & 3)
                windows.append(win)
                win = None
            t_cs = c
        elif n == "sck":
            if lvl["cs"] != 0 or win is None:
                errs.append("SCK edge at cycle %d while CS is high" % c)
            else:
                if c - win["last"] < pm:
                    errs.append("SCK edge at cycle %d only %d cycles after the previous SCK or CS edge (at least %d)"
                                % (c, c - win["last"], pm))
                if v == 1:
                    if not win["rises"] and ns(c - win["start"]) < TCSS_NS:
                        errs.append("TCSS %.0f ns at cycle %d (50 ns)" % (ns(c - win["start"]), c))
                    if win["rises"] and ns(c - win["rises"][-1]) < 1e9 / FSCK_MAX_HZ:
                        errs.append("SCK period %d cycles at cycle %d (20 MHz at most)" % (c - win["rises"][-1], c))
                    if t_mosi is not None and ns(c - t_mosi) < TSU_NS:
                        errs.append("MOSI changed %d cycles before the SCK rise at cycle %d (TSU 10 ns)"
                                    % (c - t_mosi, c))
                    win["rises"].append(c)
                    win["bits"].append(lvl["mosi"])
                else:
                    win["last_fall"] = c
                win["last"] = c
        else:
            if lvl["cs"] == 0 and lvl["sck"] == 1:
                errs.append("MOSI changed at cycle %d while SCK is high" % c)
            t_mosi = c
        lvl[n] = v
    if lvl["cs"] != 1:
        errs.append("CS is low at the end of the run")
    return errs, windows


# ---------------------------------------------------------------- running the firmware

@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, sck_hz=SCK_HZ, path=None, seed=SEED):
    cmds = commands(seed)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, {"SCK_HZ": sck_hz})
    enc = Enc28j60(seed)
    rig.add(pin_model(enc, clk_hz))
    for c in cmds:
        rig.send(inbox_bytes(c))
    rig.run(cycles=run_cycles(cmds, clk_hz, sck_hz))
    return rig, cmds, enc


def edges_of(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def fw_exists():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist (the firmware is not handed in yet)" % path
    return path


FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


def fits_check(path, clk_hz, symbols=None):
    _, _, words = pj.assemble(path, clk_hz, symbols)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz, symbols)
    assert ok, report
    assert not FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line (waived or not):\n" + report


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_enc28j60_fits(clk_hz):
    path = fw_exists()
    fits_check(path, clk_hz)
    fits_check(path, clk_hz, {"SCK_HZ": SCK_HZ})
    if clk_hz == pj.CLOCKS[1]:
        fits_check(path, clk_hz, {"SCK_HZ": BENCH_SCK_HZ})          # the bench case
    if clk_hz == pj.CLOCKS[0]:                                     # as CI runs it: no -D
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        assert p.returncode == 0 and not FAULT_LINE.search(out), out


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_enc28j60_decodes(clk_hz, tmp_path):
    fw_exists()
    rig, cmds, enc = run_fw(clk_hz)
    errs = verdict(rig.vcd(tmp_path / "e.vcd", PINS), cmds)
    assert not errs, "\n".join(errs)
    _, outbox = expected(cmds)
    got = bytes(rig.out[0])
    assert got == outbox, "outbox %s, the controller sent %s" % (got.hex(), outbox.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_enc28j60_timing(clk_hz):
    fw_exists()
    rig, cmds, enc = run_fw(clk_hz)
    errs, windows = timing_faults(edges_of(rig), clk_hz, SCK_HZ)
    assert not errs, "\n".join(errs[:10])
    # every CS window is a command or a bank select (also without sigrok)
    tx = [w["data"] for w in windows]
    assert tx and tx[0] == [0xFF], "the first CS window is %s, not the host's SRC" % (tx[:1],)
    assert len(enc.log) == len(tx)


@pj.need_sigrok()
def test_enc28j60_broken(tmp_path):
    fw_exists()
    clk = pj.CLOCKS[0]
    rig, cmds, enc = run_fw(clk)
    _, windows = timing_faults(edges_of(rig), clk, SCK_HZ)
    w = next((w for w in windows if len(w["data"]) == 2 and w["data"][0] & 0xE0 == 0x40
              and w["data"][0] & 0x1F != 0x1F), None)
    assert w is not None, "no WCR on the wire"
    # invert MOSI around the third data bit of the first WCR's data byte
    rises = [c for c, v in rig.edges(SCK) if v == 1 and w["start"] < c < w["end"]]
    c = rises[8 + 2]
    broken = pj.invert(rig.edges(MOSI), c - 4, c + 4)
    errs = verdict(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken}), cmds)
    assert errs, "the broken copy decoded as the original"


@pj.need_sigrok()
def test_enc28j60_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS:
        cmds = commands()
        sig, t_end = model_edges(cmds, clk, SCK_HZ)
        assert t_end <= run_cycles(cmds, clk, SCK_HZ), "the judge's own waveform is longer than a run"
        errs = verdict(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), cmds)
        assert not errs, "\n".join(errs)
        terrs, windows = timing_faults(sig, clk, SCK_HZ)
        assert not terrs, terrs[:5]
    # at the limits TASK.md gives: every phase H - 2 cycles, MOSI one cycle
    # before the rise, CS low again exactly 1 ms after an SRC
    for clk in pj.CLOCKS:
        sig, t_end = model_edges(cmds, clk, SCK_HZ, phase=half_cycles(clk, SCK_HZ) - 2, lead=1)
        assert not verdict(pj.write_vcd(tmp_path / "l.vcd", clk, sig, t_end), cmds)
        assert not timing_faults(sig, clk, SCK_HZ)[0]
        sig, t_end = model_edges(cmds, clk, SCK_HZ, phase=half_cycles(clk, SCK_HZ) - 3, lead=1)
        assert timing_faults(sig, clk, SCK_HZ)[0], "phases of H - 3 cycles"
        sig, t_end = model_edges(cmds, clk, SCK_HZ, lead=0)
        assert timing_faults(sig, clk, SCK_HZ)[0], "MOSI changing with the SCK rise"
    # the pin model (the controller in firmware runs) answers the reference
    # host's pins with the MISO levels of the judge's waveform
    for clk in pj.CLOCKS:
        sig, t_end = model_edges(cmds, clk, SCK_HZ)
        assert replay_miso(sig, clk, t_end) == [v for _, v in sig["miso"]][1:]
    # the RTL and bench message: no MISO, SCK 100 kHz, inside the case's
    # run, also as the bench's analyser records it (1 MS/s)
    for clk, res in ((RTL_CLK_HZ, None), (50_000_000, 1000)):
        case = rtl_case(clk)
        sig, t_end = model_edges(RTL_CMDS, clk, BENCH_SCK_HZ)
        assert t_end <= case["cycles"]
        sig.pop("miso")
        assert not verdict(pj.write_vcd(tmp_path / "r.vcd", clk, sig, t_end, res), RTL_CMDS, miso=False)
        assert not timing_faults(sig, clk, BENCH_SCK_HZ)[0]
    # broken copies of the judge's own waveform must fail
    clk = pj.CLOCKS[0]
    sig, t_end = model_edges(cmds, clk, SCK_HZ)
    _, windows = timing_faults(sig, clk, SCK_HZ)
    w = next(w for w in windows if w["data"][0] & 0xE0 == 0x40 and w["data"][0] & 0x1F != 0x1F)
    rises = [c for c, v in sig["sck"] if v == 1 and w["start"] < c < w["end"]]
    broken = dict(sig, mosi=pj.invert(sig["mosi"], rises[10] - 4, rises[10] + 4))
    assert verdict(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end), cmds), "a data bit inverted"
    tx = reference_transactions(cmds)
    i = next(i for i, (d, _) in enumerate(tx) if d[0] == 0x9F)
    sig, t_end = model_edges(cmds, clk, SCK_HZ, tx=tx[:i] + tx[i + 1:])
    assert verdict(pj.write_vcd(tmp_path / "mk.vcd", clk, sig, t_end), cmds), "a bank select left out"
    i = next(i for i, (d, _) in enumerate(tx) if len(d) == 3 and d[0] < 0x20)
    sig, t_end = model_edges(cmds, clk, SCK_HZ, tx=tx[:i] + [(tx[i][0][:2], False)] + tx[i + 1:])
    assert verdict(pj.write_vcd(tmp_path / "md.vcd", clk, sig, t_end), cmds), "a dummy byte left out"
    sig, t_end = model_edges(cmds, clk, SCK_HZ, src_wait_ns=500_000)
    assert timing_faults(sig, clk, SCK_HZ)[0], "0.5 ms after SRC"
    sig, t_end = model_edges(cmds, clk, SCK_HZ * 2)
    assert timing_faults(sig, clk, SCK_HZ)[0], "SCK twice as fast"


@pj.need_sigrok()
def test_enc28j60_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, cmds, _ = run_fw(pj.CLOCKS[0], path=str(null))
    assert verdict(rig.vcd(tmp_path / "n.vcd", PINS), cmds)


# ---------------------------------------------------------------- RTL and bench

RTL_CMDS = [("SRC",), ("WCR", 1, 0x03, 0x5A), ("BFS", 3, 0x06, 0x81), ("WCR", 2, 0x02, 0x3C),
            ("WBM", b"\xDE\xAD\xBE")]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One short write-only message (SRC, WCR EHT3, BFS EBSTSD, WCR MACON3,
    WBM), so no MISO model is needed and the bench can run it; SCK at
    100 kHz (the AD3 samples at 1 MS/s)."""
    clk = clk_hz
    cmds = list(RTL_CMDS)
    inbox = [b for c in cmds for b in inbox_bytes(c)]
    assert len(inbox) <= 16

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            errs = verdict(rig.vcd(os.path.join(d, "rtl.vcd"), {"cs": CS, "sck": SCK, "mosi": MOSI}),
                           cmds, miso=False)
        assert not errs, "\n".join(errs)

    return dict(fw=FW, clk_hz=clk, symbols={"SCK_HZ": BENCH_SCK_HZ}, inbox=inbox, models=[],
                cycles=run_cycles(cmds, clk, BENCH_SCK_HZ), pins={"cs": CS, "sck": SCK, "mosi": MOSI},
                check=check)


@pj.need_sigrok()
def test_enc28j60_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    fw_exists()
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
