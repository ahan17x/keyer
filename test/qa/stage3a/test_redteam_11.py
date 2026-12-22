"""Red team 11: stage 3a's CRC unit (SEMANTICS 0.13, section 15.10, D-093)
against the RTL on branch s3a, on QA's hybrid bench (NCORES = 3, MEM512 = 1:
tile 0 has 512 words and the unit, tiles 1 and 2 are keyer-s0's 256-word
tile, section 19).

Written from docs/SEMANTICS.md 0.13 (15.10, 15.1, 15.2, 2, 3, 4, 13, 16,
17 item 8, 19) and docs/isa.md, with the RTL read only to find hierarchy
names for the observability probes of section 13 (`u_crc.crc_r .crc_p`).
Every expected value is computed here from the spec text: `cstep` below is
15.10's step, written bit by bit; `shl_crc` is an independent shift-left
(polynomial-division) CRC used for the programmer's-view checks of 15.10
"Use". Neither the golden model nor the hardware session's tests were read
or imported (keyer_tb.py imports the model, so the SPI helpers are
re-written here).

Probes (one cocotb test each):
  crcb_random            CRCB over random polynomials, initial values and
                         bytes, rs[15:8] garbage, a program above word 255
  crc1_uses_bit0_only    CRC1 takes rs[0] only; 8 x CRC1 == CRCB
  halves_independent     CRCWL/CRCWH/CRCPL/CRCPH write their half only
  z_flag_rules           CRCRL/CRCRH write rd and Z from their half; the
                         six writes leave Z alone (also with a zero rs)
  c_flag_unchanged       none of the eight writes C, T bit set or clear,
                         deadline reached or not
  timeout_bit_ignored    the T-bit encodings act like the plain ones and
                         never block
  one_slot_each          sixteen CRC instructions take sixteen slots
                         (RDCYC), STAT never shows the thread blocked
  adjacent_slots         T0 and T1 in alternate cycles: each sees the
                         other's write of the previous cycle; reads in the
                         slot before a write see the old value
  untouched_by_thread_ctl SERCFG (idle and aborting), HALT, STOP, START,
                         host RUN writes and soft resets keep crc_r, crc_p
  soft_reset_same_cycle  a host soft reset in the cycle of a CRC
                         instruction does not cancel its effect
  rst_n_clears           rst_n resets crc_r and crc_p to 0
  serializer_separate    a serializer frame with its CRC-16 is identical
                         at the pins and in crc_m/crc5 whether or not the
                         other thread drives the CRC unit meanwhile; the
                         serializer never moves the unit
  codes_14_15_no_effect  serializer function codes 14, 15 complete with no
                         effect (15.2)
  tile256_no_unit        in a 256-word tile codes 6 to 13 complete with no
                         effect (19, 17 item 8); tile 0's unit is untouched
  id_versions            ID's second byte: 5 in tile 0, 3 in tile 1 (19)
  use_msb_first          15.10 "Use": MSB-first CRC-16 via REV8 + CRCB and
                         a 7-bit CRC via CRC1, against shift-left division
  use_lsb_first          15.10 "Use": LSB-first CRC-8 and CRC-32 via CRCB
  engines_concurrent     capture and replay engines using the memory port
                         in the stopped thread's cycles while T0 runs CRCB

Result on origin/s3a (2026-12-22): all 18 probes pass; no disagreement
between the RTL and 15.10 was found. Four hand mutants of src/ (in a
scratch copy, redteam_11/mutants.diff) were each killed by the probe
aimed at them, so the probes can fail. Spec observations (no failing
test can show them): docs/isa.md has no rows for function codes 6 to 13
and its section 7 still says codes 6 to 15 are free, while SEMANTICS 4
defers the Z rule to "the instructions marked Z in docs/isa.md"; section
12's per-instruction summary does not list the eight CRC instructions;
15.10 names the code of each instruction only through tools/keyer_isa.py.

Every test also runs `CrcMonitor`, a cycle-by-cycle checker of 15.10's
state rule on tile 0: crc_r and crc_p change only at the end of a cycle in
which tile 0 completes one of the six write instructions (decoded here from
the instruction word, not from the RTL's decode), to the value 15.10 gives
on the values during that cycle, and rst_n sets both to 0.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

import keyerasm

# ---------------------------------------------------------------- reference
M32 = 0xFFFFFFFF


def cstep(r, b, p):
    """15.10 Step: fb = r[0] ^ b; r' = r >> 1 (zero fill); if fb: r' ^= crc_p."""
    fb = (r & 1) ^ (b & 1)
    r = (r >> 1) & M32
    if fb:
        r ^= p
    return r & M32


def crcb(r, rs, p):
    """CRCB rs: eight steps with b = rs[0], rs[1], ..., rs[7]."""
    for i in range(8):
        r = cstep(r, (rs >> i) & 1, p)
    return r


def refl(x, n):
    y = 0
    for i in range(n):
        if (x >> i) & 1:
            y |= 1 << (n - 1 - i)
    return y


def shl_crc(bits, g, n, init):
    """Shift-left (polynomial division) CRC register over bits in
    transmission order; g = generator without its x^n term."""
    mask = (1 << n) - 1
    r = init & mask
    for b in bits:
        fb = ((r >> (n - 1)) & 1) ^ b
        r = (r << 1) & mask
        if fb:
            r ^= g
    return r


# CRC function codes, SEMANTICS 15.10 table order = tools/keyer_isa.py CRC_G
G_CRCB, G_CRC1, G_CRCWL, G_CRCWH, G_CRCPL, G_CRCPH, G_CRCRL, G_CRCRH = range(6, 14)
WRITE_CODES = (G_CRCB, G_CRC1, G_CRCWL, G_CRCWH, G_CRCPL, G_CRCPH)


def ser_word(g, reg, t=0):
    """XFER major E: 1110 rrr ffff t gggg, f = 15 (isa.md encoding table)."""
    return 0xE000 | (reg << 9) | (15 << 5) | ((t & 1) << 4) | (g & 0xF)


def apply_write(g, rs, r, p):
    if g == G_CRCB:
        return crcb(r, rs, p), p
    if g == G_CRC1:
        return cstep(r, rs & 1, p), p
    if g == G_CRCWL:
        return (r & 0xFFFF0000) | (rs & 0xFFFF), p
    if g == G_CRCWH:
        return (r & 0xFFFF) | ((rs & 0xFFFF) << 16), p
    if g == G_CRCPL:
        return r, (p & 0xFFFF0000) | (rs & 0xFFFF)
    if g == G_CRCPH:
        return r, (p & 0xFFFF) | ((rs & 0xFFFF) << 16)
    return r, p


# ---------------------------------------------------------------- bench
R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_IMEM_DATA = 0, 1, 2, 3, 4, 5
R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1, R_LEVELS = 6, 7, 8, 9, 10
R_ID, R_CORESEL = 15, 0x70


def ival(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


class Pads:
    def __init__(self, dut):
        self.dut = dut
        self.ui = 0x04
        self.uio_ext = 0xFF
        self.flush()

    def flush(self):
        self.dut.ui_in.value = self.ui
        self.dut.uio_ext.value = self.uio_ext

    def set_spi(self, sck, mosi, csn):
        self.ui = (self.ui & 0xF8) | (sck & 1) | ((mosi & 1) << 1) | ((csn & 1) << 2)
        self.flush()


class Spi:
    """SPI mode 0 host master (SEMANTICS 10.1, 10.2); half = half SCK period."""

    def __init__(self, dut, pads, half=8):
        self.dut, self.pads, self.half = dut, pads, half

    async def _byte(self, b):
        got = 0
        for i in range(7, -1, -1):
            self.pads.set_spi(0, (b >> i) & 1, 0)
            await ClockCycles(self.dut.clk, self.half)
            self.pads.set_spi(1, (b >> i) & 1, 0)
            miso = str(self.dut.uo_out.value)[-1]
            got = (got << 1) | (1 if miso == "1" else 0)
            await ClockCycles(self.dut.clk, self.half)
        return got

    async def xfer(self, cmd, data):
        self.pads.set_spi(0, 0, 0)
        await ClockCycles(self.dut.clk, self.half)
        await self._byte(cmd)
        rx = [await self._byte(b) for b in data]
        self.pads.set_spi(0, 0, 0)
        await ClockCycles(self.dut.clk, self.half)
        self.pads.set_spi(0, 0, 1)
        await ClockCycles(self.dut.clk, 2 * self.half)
        return rx

    async def write(self, reg, data):
        await self.xfer(0x80 | reg, list(data))

    async def read(self, reg, n):
        return await self.xfer(reg & 0x7F, [0] * n)

    async def load(self, words, base=0):
        await self.write(R_IMEM_ADDR, [base & 0xFF, (base >> 8) & 1])
        data = []
        for w in words:
            data += [w & 0xFF, (w >> 8) & 0xFF]
        await self.write(R_IMEM_DATA, data)

    async def set_pc(self, tid, pc):
        await self.write(R_PC0 + tid, [pc & 0xFF, (pc >> 8) & 1])

    async def ctrl(self, byte):
        await self.write(R_CTRL, [byte])

    async def stat(self):
        return (await self.read(R_STAT, 1))[0]

    async def outbox(self, tid):
        lv = await self.read(R_LEVELS, 4)
        n = lv[1 + 2 * tid]
        return (await self.read(R_OUTBOX0 + 2 * tid, n)) if n else []


def tile0(dut):
    return dut.user_project.tile0.u_tile


class CrcMonitor:
    """Cycle-by-cycle check of 15.10's state rule on tile 0 (see module doc)."""

    def __init__(self, dut):
        self.dut = dut
        self.t = tile0(dut)
        self.errors = []
        self.writes = 0
        self.rst_hits = 0          # CRC writes in a cycle with a host soft reset pulse
        self.r = None
        self.p = None

    def sample(self):
        t = self.t
        return dict(rst=ival(self.dut.rst_n), r=ival(t.u_crc.crc_r), p=ival(t.u_crc.crc_p),
                    ret=ival(t.dbg_retire), ir=ival(t.dbg_ir), wd=ival(t.crc_wdata),
                    rstp=ival(t.rst_pulse))

    async def run(self):
        prev = None
        n = 0
        while True:
            await RisingEdge(self.dut.clk)
            await ReadOnly()
            n += 1
            cur = self.sample()
            self.r, self.p = cur["r"], cur["p"]
            if prev is not None and prev["rst"] >= 0:
                if prev["rst"] == 0:
                    exp = (0, 0)
                elif prev["r"] < 0 or prev["p"] < 0:
                    exp = None
                else:
                    exp = (prev["r"], prev["p"])
                    ir = prev["ir"]
                    if prev["ret"] == 1 and ir >= 0 and (ir >> 12) == 0xE and ((ir >> 5) & 0xF) == 15 \
                            and (ir & 0xF) in WRITE_CODES:
                        if prev["wd"] < 0:
                            self.errors.append("cycle %d: CRC write with X operand" % n)
                            exp = None
                        else:
                            exp = apply_write(ir & 0xF, prev["wd"], prev["r"], prev["p"])
                            self.writes += 1
                            if prev["rstp"] > 0:
                                self.rst_hits += 1
                if exp is not None and (cur["r"], cur["p"]) != exp and len(self.errors) < 20:
                    self.errors.append("cycle %d: crc_r/crc_p = %08x/%08x, expected %08x/%08x (prev ir %04x)"
                                       % (n, cur["r"] & M32, cur["p"] & M32, exp[0], exp[1], prev["ir"] & 0xFFFF))
            prev = cur

    def check(self):
        assert not self.errors, "CRC monitor (15.10 state rule):\n" + "\n".join(self.errors)


async def setup(dut, half=8):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    pads = Pads(dut)
    spi = Spi(dut, pads, half)
    mon = CrcMonitor(dut)
    await hard_reset(dut, pads)
    cocotb.start_soon(mon.run())
    return pads, spi, mon


async def hard_reset(dut, pads, cycles=6):
    dut.ena.value = 1
    dut.rst_n.value = 0
    pads.flush()
    await ClockCycles(dut.clk, cycles)
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1


def asm(src, symbols=None):
    words, _, _ = keyerasm.assemble(src, symbols=symbols)
    top = max(words) + 1
    return [words.get(a, 0) for a in range(top)]


async def wait_stopped(dut, spi, tmo=200000, poll=64):
    for _ in range(tmo // poll):
        s = await spi.stat()
        if (s & 3) == 0:
            return s
        await ClockCycles(dut.clk, poll)
    raise AssertionError("threads did not stop")


async def run_prog(dut, spi, src, mask=1, pc1=None, inbox0=None, symbols=None):
    """Load src at word 0 of the selected tile, optionally fill inbox 0, set PC1,
    run `mask`, wait for both threads to stop, return outboxes."""
    words = asm(src, symbols)
    await spi.load(words)
    await spi.set_pc(0, 0)
    if pc1 is not None:
        await spi.set_pc(1, pc1)
    if inbox0:
        await spi.write(R_INBOX0, inbox0)
    await spi.ctrl(mask)
    await wait_stopped(dut, spi)
    return await spi.outbox(0), await spi.outbox(1)


def w16(bs, i):
    return bs[i] | (bs[i + 1] << 8)


# assembler snippets
def ld16(reg, v):
    return "ldi r%d, 0x%02X\n ldih r%d, 0x%02X\n" % (reg, v & 0xFF, reg, (v >> 8) & 0xFF)


def push16(reg, tmp=7):
    return " push r%d\n mov r%d, r%d\n swap r%d\n push r%d\n" % (reg, tmp, reg, tmp, tmp)


_lab = [0]


def zmark(tmp=6):
    """push 1 if Z else 0 (branches leave flags alone, 4)."""
    _lab[0] += 1
    n = _lab[0]
    return (" beq zz%d\n ldi r%d, 0\n bra ze%d\nzz%d: ldi r%d, 1\nze%d: push r%d\n"
            % (n, tmp, n, n, tmp, n, tmp))


def cmark(tmp=6):
    _lab[0] += 1
    n = _lab[0]
    return (" bcs cc%d\n ldi r%d, 0\n bra ce%d\ncc%d: ldi r%d, 1\nce%d: push r%d\n"
            % (n, tmp, n, n, tmp, n, tmp))


def set_rp(r, p, tmp=1):
    s = ld16(tmp, p & 0xFFFF) + " crcpl r%d\n" % tmp
    s += ld16(tmp, p >> 16) + " crcph r%d\n" % tmp
    s += ld16(tmp, r & 0xFFFF) + " crcwl r%d\n" % tmp
    s += ld16(tmp, r >> 16) + " crcwh r%d\n" % tmp
    return s


def read_r(tmp=2):
    return " crcrl r%d\n" % tmp + push16(tmp) + " crcrh r%d\n" % tmp + push16(tmp)


# ---------------------------------------------------------------- tests
@cocotb.test()
async def test_crcb_random(dut):
    """CRCB (15.10 table): "crc_r <= eight steps, cstep with b = rs[0], then
    rs[1], and so on to rs[7]", cstep with POLY = crc_p, over random 32-bit
    polynomials (bit 31 and bit 0 included), random initial values, random
    bytes with garbage in rs[15:8]; the routine sits at word 300 (512-word
    tile) for one of the rounds."""
    pads, spi, mon = await setup(dut)
    rng = random.Random(1101)
    polys = [0xEDB88320, 0xFFFFFFFF, 0x80000001, 0x00000001, 0x0000A001]
    polys += [rng.getrandbits(32) for _ in range(5)]
    for k, p in enumerate(polys):
        r0 = rng.getrandbits(32)
        data = [rng.getrandbits(8) for _ in range(12)]
        garb = rng.getrandbits(8) | 0x01
        base = 300 if k == 3 else 0
        src = (" .org %d\n" % base) + set_rp(r0, p) + " ldi r3, %d\n" % len(data)
        src += "lp: pop r1\n ldih r1, 0x%02X\n crcb r1\n djnz r3, lp\n" % garb
        src += read_r() + " halt\n"
        words = asm(src)
        await spi.load(words[base:], base=base)
        await spi.set_pc(0, base)
        await spi.write(R_INBOX0, data)
        await spi.ctrl(1)
        await wait_stopped(dut, spi)
        out = await spi.outbox(0)
        exp = r0
        for b in data:
            exp = crcb(exp, (garb << 8) | b, p)
        got = w16(out, 0) | (w16(out, 2) << 16)
        assert len(out) == 4, out
        assert got == exp, "poly %08x init %08x data %s: got %08x expected %08x" % (p, r0, data, got, exp)
    mon.check()
    assert mon.writes > 0


@cocotb.test()
async def test_crc1_uses_bit0_only(dut):
    """CRC1 rs (15.10): "crc_r <= cstep(crc_r, rs[0])": only bit 0 of rs.
    Eight CRC1 with rs = byte >> i (other bits garbage) equal one CRCB."""
    pads, spi, mon = await setup(dut)
    p, r0 = 0x82F63B78, 0x1234ABCD
    rs_vals = [0xFFFE, 0x0001, 0xAAAA, 0x5555, 0x8000, 0x7FFF, 0x0002, 0xFFFF, 0x0000, 0xF00F]
    src = set_rp(r0, p)
    for v in rs_vals:
        src += ld16(1, v) + " crc1 r1\n"
    src += read_r()
    # 8 x CRC1 over the bits of 0xB5 vs one CRCB of 0xB5 from the same start
    src += set_rp(0x0F0F0F0F, p)
    for i in range(8):
        src += ld16(1, (0xB5 >> i) | 0xA5A0) + " crc1 r1\n"
    src += read_r()
    src += set_rp(0x0F0F0F0F, p) + ld16(1, 0x00B5) + " crcb r1\n" + read_r() + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    exp = r0
    for v in rs_vals:
        exp = cstep(exp, v & 1, p)
    got = [w16(out0, 4 * i) | (w16(out0, 4 * i + 2) << 16) for i in range(3)]
    assert got[0] == exp, "CRC1 sequence: got %08x expected %08x" % (got[0], exp)
    e2 = crcb(0x0F0F0F0F, 0xB5, p)
    assert got[1] == e2 and got[2] == e2, "8 x CRC1 %08x, CRCB %08x, expected %08x" % (got[1], got[2], e2)
    mon.check()


@cocotb.test()
async def test_halves_independent(dut):
    """CRCWL/CRCWH write crc_r[15:0]/[31:16] only; CRCPL/CRCPH crc_p's halves
    only (15.10 table). crc_p is read through the section 13 probe
    u_crc.crc_p and through its effect on CRC1."""
    pads, spi, mon = await setup(dut)
    t = tile0(dut)
    src = (set_rp(0x11112222, 0x33334444)
           + ld16(1, 0xAAAA) + " crcwl r1\n" + read_r()
           + ld16(1, 0xBBBB) + " crcwh r1\n" + read_r()
           + ld16(1, 0xCCCC) + " crcpl r1\n"
           + " halt\n")
    out0, _ = await run_prog(dut, spi, src)
    got = [w16(out0, 4 * i) | (w16(out0, 4 * i + 2) << 16) for i in range(2)]
    assert got == [0x1111AAAA, 0xBBBBAAAA], ["%08x" % g for g in got]
    assert ival(t.u_crc.crc_p) == 0x3333CCCC, "%08x" % ival(t.u_crc.crc_p)
    # CRCPH alone, then CRC1 with fb = 1 from r = 1, b = 0: r' = 0 ^ crc_p
    src = (ld16(1, 0xDDDD) + " crcph r1\n" + ld16(1, 1) + " crcwl r1\n" + ld16(1, 0) + " crcwh r1\n"
           + " crc1 r1\n" + read_r() + " halt\n")
    out0, _ = await run_prog(dut, spi, src)
    got = w16(out0, 0) | (w16(out0, 2) << 16)
    assert got == 0xDDDDCCCC, "%08x" % got
    mon.check()


@cocotb.test()
async def test_z_flag_rules(dut):
    """15.10: "CRCRL rd: rd <= crc_r[15:0]; Z <= (crc_r[15:0] = 0)", CRCRH
    likewise on bits 31:16, and "only CRCRL and CRCRH write Z": the six
    writes leave Z as it was (checked with Z = 1 and Z = 0, and with rs = 0
    and a zero result, where an ALU-style Z would differ)."""
    pads, spi, mon = await setup(dut)
    src = set_rp(0x00000000, 0xEDB88320)
    src += ld16(1, 0x1234) + " crcwh r1\n"         # crc_r = 12340000
    src += " crcrl r2\n" + zmark() + push16(2)        # Z=1, 0000
    src += " crcrh r2\n" + zmark() + push16(2)        # Z=0, 1234
    src += ld16(1, 0x5678) + " crcwl r1\n" + ld16(1, 0) + " crcwh r1\n"   # crc_r = 00005678
    src += " crcrl r2\n" + zmark()                    # Z=0
    src += " crcrh r2\n" + zmark()                    # Z=1
    out_a, _ = await run_prog(dut, spi, src + " halt\n")
    assert out_a == [1, 0x00, 0x00, 0, 0x34, 0x12, 0, 1], out_a
    # The six writes do not write Z. Z = 0 then writes whose "result" is 0.
    ldz = " ldi r0, 0\n"
    src = ldz
    for g, name in ((G_CRCB, "crcb"), (G_CRC1, "crc1"), (G_CRCWL, "crcwl"), (G_CRCWH, "crcwh"),
                    (G_CRCPL, "crcpl"), (G_CRCPH, "crcph")):
        src += " cmpi r0, 1\n %s r0\n" % name + zmark()     # Z = 0 before; rs = 0
        src += " cmpi r0, 0\n %s r0\n" % name + zmark()     # Z = 1 before
    out_b, _ = await run_prog(dut, spi, src + " halt\n")
    assert out_b == [0, 1] * 6, out_b
    mon.check()


@cocotb.test()
async def test_c_flag_unchanged(dut):
    """15.10: "C is unchanged by all eight", for the plain encodings and the
    T-bit encodings (15.2: "The timeout bit is ignored by ... the CRC unit's
    instructions"), with the deadline reached and not reached."""
    pads, spi, mon = await setup(dut)
    codes = list(range(6, 14))
    for reached in (True, False):
        src = ""
        if not reached:
            src += ld16(5, 1) + " sett r5\n setd 200\n"   # DEADLINE = NOW + 200, not reached
        src += ld16(1, 0x00C3) + ld16(2, 0)
        for t in (0, 1):
            for g in codes:
                reg = 2 if g >= G_CRCRL else 1
                src += " setc\n .word 0x%04X\n" % ser_word(g, reg, t) + cmark()
                src += " clc\n .word 0x%04X\n" % ser_word(g, reg, t) + cmark()
        # 32 markers; outbox holds 16: split into two programs
        half = src.split(" setc\n")
        prog1 = half[0] + "".join(" setc\n" + h for h in half[1:9]) + " halt\n"
        prog2 = half[0] + "".join(" setc\n" + h for h in half[9:]) + " halt\n"
        o1, _ = await run_prog(dut, spi, prog1)
        o2, _ = await run_prog(dut, spi, prog2)
        out0 = o1 + o2
        assert out0 == [1, 0] * 16, "reached=%s: %s" % (reached, out0)
    mon.check()


@cocotb.test()
async def test_timeout_bit_ignored(dut):
    """15.10 / 15.2: the CRC unit's instructions ignore the timeout bit:
    with t = 1 each has the effect of t = 0 and completes in its slot, even
    with the deadline not reached."""
    pads, spi, mon = await setup(dut)
    p, r0 = 0x04C11DB7, 0xCAFEF00D
    src = ld16(5, 1) + " sett r5\n setd 250\n"
    src += ld16(1, p & 0xFFFF) + " .word 0x%04X\n" % ser_word(G_CRCPL, 1, 1)
    src += ld16(1, p >> 16) + " .word 0x%04X\n" % ser_word(G_CRCPH, 1, 1)
    src += ld16(1, r0 & 0xFFFF) + " .word 0x%04X\n" % ser_word(G_CRCWL, 1, 1)
    src += ld16(1, r0 >> 16) + " .word 0x%04X\n" % ser_word(G_CRCWH, 1, 1)
    src += ld16(1, 0x9C) + " .word 0x%04X\n" % ser_word(G_CRCB, 1, 1)
    src += ld16(1, 1) + " .word 0x%04X\n" % ser_word(G_CRC1, 1, 1)
    src += " rdcyc r3\n"
    src += " .word 0x%04X\n" % ser_word(G_CRCRL, 2, 1) + push16(2)
    src += " .word 0x%04X\n" % ser_word(G_CRCRH, 2, 1) + push16(2)
    src += " rdcyc r4\n sub r4, r3\n" + push16(4) + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    exp = cstep(crcb(r0, 0x9C, p), 1, p)
    got = w16(out0, 0) | (w16(out0, 2) << 16)
    assert got == exp, "got %08x expected %08x" % (got, exp)
    # rdcyc .. rdcyc: crcrl + 4 (push16) + crcrh + 4 = 10 instructions, 1 slot each
    assert w16(out0, 4) == 2 * 11, "RDCYC delta %d" % w16(out0, 4)
    mon.check()


@cocotb.test()
async def test_one_slot_each(dut):
    """15.10: "Each completes in its slot (it never blocks)". Sixteen CRC
    instructions (eight codes, t = 0 and 1) between two RDCYC take 2 x 17
    cycles, also while the serializer's holding register is full and the
    transmitter busy (no symbol tick: the owner's timer is off)."""
    pads, spi, mon = await setup(dut)
    body = "".join(" .word 0x%04X\n" % ser_word(g, 2 if g >= G_CRCRL else 1, t)
                   for t in (0, 1) for g in range(6, 14))
    src = " ldi r1, 0x01\n sercfg r1\n seri 0x55\n"     # mode 1, period 0: never ticks, tx_full stays 1
    src += " rdcyc r3\n" + body + " rdcyc r4\n sub r4, r3\n" + push16(4) + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    assert w16(out0, 0) == 34, "RDCYC delta %d (expected 34)" % w16(out0, 0)
    mon.check()


@cocotb.test()
async def test_adjacent_slots(dut):
    """15.10: one unit "shared by both threads"; "its effect is registered at
    the end of the slot on the values during the slot" (section 1: nothing
    is visible during its own cycle). T0 commits START at slot c, so T1
    executes at c+1, T0 at c+2, ... (2.1, 2.3). Each thread reads the other's
    write of the previous cycle and not of the next; CRCB by both threads in
    alternate cycles chain in cycle order."""
    pads, spi, mon = await setup(dut)
    p = 0xEDB88320
    # T1 at word 100: preload its registers, HALT, then (restarted by T0's START)
    t1 = (" .org 100\n" + ld16(1, 0x00A1) + ld16(2, 0x00B2) + ld16(3, 0x00C3) + " halt\n"
          " crcrl r4\n"      # c+1: before T0's crcwl (c+2)  -> 0x0000
          " crcrl r5\n"      # c+3: after crcwl             -> 0x1234
          " crcb r1\n"       # c+5: after T0 crcb r2 (c+4)
          " crcrl r6\n"      # c+7: after T0 crcb r3 (c+6)
          " crcb r2\n"       # c+9: after T0 crcrh (c+8), before T0 crcb (c+10)
          " crcrh r0\n"      # c+11: after T0 crcb r1 (c+10)
          + push16(4) + push16(5) + push16(6) + push16(0) + " halt\n")
    t0 = (set_rp(0, p) + ld16(1, 0x1234) + ld16(2, 0x00D4) + ld16(3, 0x00E5)
          + " start\n"        # c
          " crcwl r1\n"       # c+2
          " crcb r2\n"        # c+4
          " crcb r3\n"        # c+6
          " crcrh r4\n"       # c+8: sees T1's crcb (c+5) and T0's (c+6)
          " crcb r1\n"        # c+10: after T1's crcb r2 (c+9)
          " crcrl r5\n"       # c+12
          " crcrh r6\n"       # c+14
          + push16(4) + push16(5) + push16(6) + " halt\n")
    words = asm(t0 + t1)
    await spi.load(words)
    await spi.set_pc(1, 100)
    await spi.ctrl(2)                 # T1 preloads and halts
    await wait_stopped(dut, spi)
    await spi.set_pc(0, 0)
    await spi.ctrl(1)
    await wait_stopped(dut, spi)
    o0 = await spi.outbox(0)
    o1 = await spi.outbox(1)
    r = 0x00001234                     # after T0 crcwl at c+2 (crc_r was 0)
    r1_c3 = r & 0xFFFF
    r = crcb(r, 0xD4, p)               # T0 c+4
    r = crcb(r, 0xA1, p)               # T1 c+5
    r = crcb(r, 0xE5, p)               # T0 c+6
    t0_c8 = r >> 16
    t1_c7 = r & 0xFFFF                 # T1 c+7 reads after c+6
    r = crcb(r, 0xB2, p)               # T1 c+9
    r = crcb(r, 0x1234, p)             # T0 c+10 (rs[7:0] = 0x34)
    t1_c11 = r >> 16
    exp1 = [0x0000, r1_c3, t1_c7, t1_c11]
    exp0 = [t0_c8, r & 0xFFFF, r >> 16]
    got1 = [w16(o1, 2 * i) for i in range(4)]
    got0 = [w16(o0, 2 * i) for i in range(3)]
    assert got1 == exp1, "T1 reads %s expected %s" % ([hex(x) for x in got1], [hex(x) for x in exp1])
    assert got0 == exp0, "T0 reads %s expected %s" % ([hex(x) for x in got0], [hex(x) for x in exp0])
    mon.check()


@cocotb.test()
async def test_untouched_by_thread_ctl(dut):
    """15.10 State: "a host soft reset of a thread, a host RUN write, HALT,
    STOP and SERCFG do not touch them". T0 sets the unit, runs SERCFG (idle,
    and an abort of a frame in progress), STARTs and STOPs T1, HALTs; the
    host soft-resets both threads and writes RUN; a second program reads the
    unit back. The monitor checks every cycle in between."""
    pads, spi, mon = await setup(dut)
    t = tile0(dut)
    r0, p = 0x89ABCDEF, 0x76543210
    t1 = " .org 120\nl1: nop\n bra l1\n"
    t0 = (set_rp(r0, p)
          + " ldi r1, 0x01\n sercfg r1\n"                        # NRZI, idle
          + ld16(5, 3) + " sett r5\n ldi r1, 0x0D\n sercfg r1\n"  # mode 1 crc32, period 3
          + " sertxc r1\n sertxc r1\n delay 40\n"                 # frame in progress
          + " ldi r1, 0x00\n sercfg r1\n"                        # abort: mode off
          + " start\n delay 10\n stop\n halt\nself: bra self\n")
    words = asm(t0 + t1)
    await spi.load(words)
    await spi.set_pc(1, 120)
    await spi.ctrl(1)
    await wait_stopped(dut, spi)
    assert (ival(t.u_crc.crc_r), ival(t.u_crc.crc_p)) == (r0, p)
    await spi.ctrl(0x0C)            # soft reset both threads, RUN = 0
    await spi.ctrl(0x0F)            # RUN both + soft reset both
    await ClockCycles(dut.clk, 30)
    await spi.ctrl(0x00)
    assert (ival(t.u_crc.crc_r), ival(t.u_crc.crc_p)) == (r0, p)
    src = read_r() + ld16(1, 1) + ld16(2, 0) + " crcwl r1\n crcwh r2\n crc1 r2\n" + read_r() + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    got = [w16(out0, 4 * i) | (w16(out0, 4 * i + 2) << 16) for i in range(2)]
    assert got == [r0, p], ["%08x" % g for g in got]
    mon.check()


@cocotb.test()
async def test_soft_reset_same_cycle(dut):
    """3.2: a soft reset in the cycle of a committing instruction: "the reset
    wins for everything it clears; the instruction's other effects ... stand";
    15.10: the soft reset does not touch the unit. T0 loops CRCB/CRC1 while
    the host writes CTRL = RUN0 | RST0 at many phases; the monitor checks
    that every CRC write in a soft-reset cycle still lands."""
    pads, spi, mon = await setup(dut, half=4)
    src = set_rp(0xFFFFFFFF, 0xEDB88320) + ld16(1, 0x5A) + ld16(2, 0x01)
    src += "lp: crcb r1\n crc1 r2\n crcb r2\n bra lp\n"
    await spi.load(asm(src))
    await spi.set_pc(0, 0)
    await spi.ctrl(1)
    rng = random.Random(7)
    for _ in range(60):
        await ClockCycles(dut.clk, rng.randrange(0, 9))
        await spi.ctrl(0x05)
    await spi.ctrl(0x00)
    await ClockCycles(dut.clk, 8)
    mon.check()
    assert mon.rst_hits > 0, "no soft reset landed in a CRC write cycle; probe did not exercise the case"
    dut._log.info("CRC writes in soft-reset cycles: %d of %d writes", mon.rst_hits, mon.writes)


@cocotb.test()
async def test_rst_n_clears(dut):
    """15.10 State: crc_r and crc_p are "registered and reset to 0 by rst_n"."""
    pads, spi, mon = await setup(dut)
    t = tile0(dut)
    await run_prog(dut, spi, set_rp(0xDEADBEEF, 0xFEEDFACE) + " halt\n")
    assert (ival(t.u_crc.crc_r), ival(t.u_crc.crc_p)) == (0xDEADBEEF, 0xFEEDFACE)
    await hard_reset(dut, pads)
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert (ival(t.u_crc.crc_r), ival(t.u_crc.crc_p)) == (0, 0)
    await RisingEdge(dut.clk)
    # functional: CRCRL/CRCRH read 0 with Z = 1; CRC1 with fb = 1 gives crc_p = 0
    src = " crcrl r2\n" + zmark() + " crcrh r2\n" + zmark() + ld16(1, 1) + " crc1 r1\n" + read_r() + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    assert out0 == [1, 1, 0, 0, 0, 0], out0
    mon.check()


async def _ser_trace(dut, spi, pads, with_crc):
    """Hard reset, then T0 sends an NRZI frame with CRC-16 (SERIC bytes) while
    T1 runs either CRC-unit instructions or NOPs, same length. Returns the
    per-cycle trace of (uio_out, uio_oe, crc_m, crc5, tx_state)."""
    t = tile0(dut)
    await hard_reset(dut, pads)
    await RisingEdge(dut.clk)
    t0 = (ld16(5, 2) + " sett r5\n ldi r1, 0x01\n sercfg r1\n"
          " start\n seri 0x80\n seric 0x12\n seric 0x34\n seric 0xA5\n serwt\n halt\n")
    if with_crc:
        body = (" .org 64\n ldi r4, 150\n" + ld16(1, 0x8408) + " crcpl r1\n crcph r0\n crcwl r1\n"
                "lp: crcb r1\n crc1 r1\n crcrl r2\n crcrh r3\n crcwh r2\n djnz r4, lp\n halt\n")
    else:
        body = (" .org 64\n ldi r4, 150\n" + ld16(1, 0x8408) + " nop\n nop\n nop\n"
                "lp: nop\n nop\n nop\n nop\n nop\n djnz r4, lp\n halt\n")
    words = asm(t0 + body)
    await spi.load(words)
    await spi.set_pc(1, 64)
    await spi.ctrl(1)
    trace = []
    for _ in range(2500):
        await RisingEdge(dut.clk)
        await ReadOnly()
        trace.append((ival(dut.uio_out), ival(dut.uio_oe), ival(t.u_ser.crc_m), ival(t.u_ser.crc5),
                      ival(t.u_ser.tx_state)))
    await RisingEdge(dut.clk)
    await wait_stopped(dut, spi)
    return trace


@cocotb.test()
async def test_serializer_separate(dut):
    """15.10: the unit "is separate from the serializer's CRC registers
    (15.1): it never reads or writes crc_m or crc5, and the engine never
    reads or writes it". A CRC-16 NRZI frame gives the same pins, crc_m,
    crc5 and tx_state in every cycle whether T1 drives the CRC unit or runs
    NOPs; the monitor checks that the engine never moves the unit."""
    pads, spi, mon = await setup(dut)
    tr_nop = await _ser_trace(dut, spi, pads, False)
    tr_crc = await _ser_trace(dut, spi, pads, True)
    assert any(x[4] != 0 for x in tr_nop), "the frame never started; probe is void"
    assert any(x[2] not in (0, -1) for x in tr_nop), "crc_m never moved; probe is void"
    for i, (a, b) in enumerate(zip(tr_nop, tr_crc)):
        assert a == b, "cycle %d after RUN: NOP run %s, CRC run %s" % (i, a, b)
    mon.check()
    assert mon.writes > 50


@cocotb.test()
async def test_codes_14_15_no_effect(dut):
    """15.2: "A serializer function code that the encoding table does not
    name completes with no effect (from 0.13, codes 6 to 13 are the CRC
    unit's)": codes 14 and 15 (t = 0, 1) leave rd, Z, C and the unit alone
    and take one slot."""
    pads, spi, mon = await setup(dut)
    src = set_rp(0x13572468, 0x0BADF00D) + ld16(2, 0x4242)
    src += " rdcyc r3\n"
    for t_ in (0, 1):
        for g in (14, 15):
            src += " .word 0x%04X\n" % ser_word(g, 2, t_)
    src += " rdcyc r4\n sub r4, r3\n" + push16(4) + push16(2)
    for t_ in (0, 1):
        for g in (14, 15):
            src += " setc\n cmpi r2, 0x42\n .word 0x%04X\n" % ser_word(g, 2, t_) + cmark() + zmark()
    src += read_r(5) + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    assert w16(out0, 0) == 10, "RDCYC delta %d" % w16(out0, 0)
    assert w16(out0, 2) == 0x4242, "rd changed: %04x" % w16(out0, 2)
    # cmpi 0x4242 vs 0x42: Z = 0, C = 0 (no borrow) before each code
    assert out0[4:12] == [0, 0] * 4, out0[4:12]
    assert (w16(out0, 12) | (w16(out0, 14) << 16)) == 0x13572468
    mon.check()


@cocotb.test()
async def test_tile256_no_unit(dut):
    """Section 19: a 256-word tile is keyer-s0's tile exactly, and 0.6.1
    "completes them [codes 6 to 13] with no effect" (17 item 8): rd, Z, C
    unchanged, one slot each. Tile 0's unit is not touched (one unit per
    tile, 15.10)."""
    pads, spi, mon = await setup(dut)
    t = tile0(dut)
    await run_prog(dut, spi, set_rp(0x24681357, 0x11223344) + " halt\n")
    await spi.write(R_CORESEL, [0x02])
    idb = await spi.read(R_ID, 2)
    assert idb == [0x4B, 3], "tile 1 ID %s" % idb
    body = "".join(" .word 0x%04X\n" % ser_word(g, 2, t_) for t_ in (0, 1) for g in range(6, 14))
    src = ld16(1, 0x00FF) + ld16(2, 0x6677)
    src += " rdcyc r3\n" + body + " rdcyc r4\n sub r4, r3\n" + push16(4) + push16(2)
    src += " setc\n cmpi r2, 0x77\n crcrl r2\n" + cmark() + zmark()   # Z = 0, C = 0 before
    src += " cmpi r1, 0xFF\n setc\n crcrh r2\n" + cmark() + zmark()   # Z = 1, C = 1 before
    src += push16(2) + " halt\n"
    out1, _ = await run_prog(dut, spi, src)
    assert w16(out1, 0) == 34, "RDCYC delta %d" % w16(out1, 0)
    assert w16(out1, 2) == 0x6677, "%04x" % w16(out1, 2)
    assert out1[4:8] == [0, 0, 1, 1], out1[4:8]
    assert w16(out1, 8) == 0x6677
    assert (ival(t.u_crc.crc_r), ival(t.u_crc.crc_p)) == (0x24681357, 0x11223344)
    await spi.write(R_CORESEL, [0x01])
    mon.check()


@cocotb.test()
async def test_id_versions(dut):
    """10.4 / 19: ID reads 0x4B then the ISA version, 5 from 0.13 in a
    512-word tile, 3 in a 256-word tile."""
    pads, spi, mon = await setup(dut)
    assert await spi.read(R_ID, 2) == [0x4B, 5]
    await spi.write(R_CORESEL, [0x04])
    assert await spi.read(R_ID, 2) == [0x4B, 3]
    mon.check()


@cocotb.test()
async def test_use_msb_first(dut):
    """15.10 "Use", most significant bit first: crc_p = refl_N(G), the
    initial value reflected; each byte REV8 then CRCB (or each bit with
    CRC1); the CRC is refl_N of bits N-1:0. Checked against a shift-left
    division register: N = 16, G = 0x1021, init 0xFFFF and 0; N = 7,
    G = 0x09, bit by bit with CRC1."""
    pads, spi, mon = await setup(dut)
    rng = random.Random(3)
    for n, g, init in ((16, 0x1021, 0xFFFF), (16, 0x8005, 0x0000), (15, 0x4599, 0x0000)):
        data = [rng.getrandbits(8) for _ in range(10)]
        src = set_rp(refl(init, n), refl(g, n)) + " ldi r3, %d\n" % len(data)
        src += "lp: pop r1\n rev8 r1\n crcb r1\n djnz r3, lp\n" + read_r() + " halt\n"
        out0, _ = await run_prog(dut, spi, src, inbox0=data)
        got = w16(out0, 0) | (w16(out0, 2) << 16)
        bits = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
        exp = shl_crc(bits, g, n, init)
        assert got >> n == 0, "bits above N-1 set: %08x" % got
        assert refl(got & ((1 << n) - 1), n) == exp, \
            "N=%d G=%x: unit %08x -> %x, division %x" % (n, g, got, refl(got, n), exp)
    # N = 7, G = 0x09, 40 bits fed one at a time with CRC1 (bit in rs[0])
    n, g = 7, 0x09
    bits = [rng.getrandbits(1) for _ in range(40)]
    src = set_rp(0, refl(g, n))
    for b in bits:
        src += " ldi r1, %d\n crc1 r1\n" % (b | 0xFE if b else 0xFE)   # rs[7:1] garbage
    src += read_r() + " halt\n"
    out0, _ = await run_prog(dut, spi, src)
    got = w16(out0, 0) | (w16(out0, 2) << 16)
    assert refl(got & 0x7F, 7) == shl_crc(bits, g, n, 0) and got >> 7 == 0, "CRC7 %08x" % got
    mon.check()


@cocotb.test()
async def test_use_lsb_first(dut):
    """15.10 "Use", least significant bit first: crc_p = refl_N(G), the
    initial value in bits N-1:0, CRCB each byte; the CRC is in bits N-1:0.
    Against shift-left division over the bits in transmission order (bit 0
    of each byte first), reflected: N = 8 G = 0x31; N = 16 G = 0x8005;
    N = 32 G = 0x04C11DB7 init all ones."""
    pads, spi, mon = await setup(dut)
    rng = random.Random(4)
    for n, g, init in ((8, 0x31, 0x00), (16, 0x8005, 0x0000), (32, 0x04C11DB7, 0xFFFFFFFF)):
        data = [rng.getrandbits(8) for _ in range(12)]
        src = set_rp(init, refl(g, n)) + " ldi r3, %d\n" % len(data)
        src += "lp: pop r1\n crcb r1\n djnz r3, lp\n" + read_r() + " halt\n"
        out0, _ = await run_prog(dut, spi, src, inbox0=data)
        got = w16(out0, 0) | (w16(out0, 2) << 16)
        bits = [(b >> i) & 1 for b in data for i in range(8)]
        exp = refl(shl_crc(bits, g, n, refl(init, n)), n)
        assert got == exp, "N=%d G=%x: unit %08x, division %08x" % (n, g, got, exp)
    mon.check()


@cocotb.test()
async def test_engines_concurrent(dut):
    """15.10: crc_r and crc_p change only by the CRC instructions. The
    capture engine writes program memory and the replay engine reads it in
    the free cycles of the stopped thread (14.1) while T0 runs CRCB and
    changes pins 0-3; T0's CRC result is the reference's and the monitor
    sees no other change."""
    pads, spi, mon = await setup(dut)
    rng = random.Random(14)
    p, r0 = 0xEDB88320, 0xFFFFFFFF
    data = [rng.getrandbits(8) for _ in range(16)]
    # capture group 0, all four pins, tmask 0 (trigger at once), base 400, 40 entries
    await spi.write(0x12, [0xF0, 0x00])
    await spi.write(0x13, [400 & 0xFF, 40, 0x01])
    # replay group 1 (pins 4-7, unused here), base 400, 40 entries
    await spi.write(0x14, [0x01 | 0xF0])
    await spi.write(0x15, [400 & 0xFF, 40, 0x01])
    src = set_rp(r0, p) + " ldi r1, 0x0F\n outoe r1\n ldi r3, %d\n" % len(data)
    src += " ldi r1, 0x05\n capc r1\n"            # ARM capture, START replay
    src += "lp: pop r1\n outb r1\n crcb r1\n swap r1\n outb r1\n crcb r1\n djnz r3, lp\n"
    src += read_r() + " halt\n"
    out0, _ = await run_prog(dut, spi, src, inbox0=data)
    cnt = await spi.read(0x16, 3)
    exp = r0
    for b in data:
        exp = crcb(exp, b, p)
        exp = crcb(exp, 0, p)                          # swap of a zero-extended byte: rs[7:0] = 0
    got = w16(out0, 0) | (w16(out0, 2) << 16)
    assert got == exp, "got %08x expected %08x" % (got, exp)
    assert cnt[0] > 4 or cnt[2] & 1, "capture recorded too little (%s); probe is void" % cnt
    dut._log.info("CR_COUNT %s", cnt)
    mon.check()
