# SPDX-License-Identifier: Apache-2.0
"""SEMANTICS 0.13 section 15.10 (D-093, stage 3a): the CRC unit of a
512-word tile, serializer function codes 6 to 13 (CRCB CRC1 CRCWL CRCWH
CRCPL CRCPH CRCRL CRCRH).

These tests run firmware through the SPI pads and check the bytes it
pushes against references written here from 15.10 (the byte-at-once
reflected update, a shift-left MSB-first register for the mirrored use,
and zlib's CRC-32); none reads the golden model. Every program uses codes
6 to 13, which section 17 constraint 8 excludes, so each test clears
tb.lineage_on first. In the hybrid build (make NCORES=3 MEM512=1) the last
test runs the same instructions on tile 1, keyer-s0's 256-word tile, which
must report ISA version 3 and complete them with no effect.
"""

import os
import random
import zlib

import cocotb
from cocotb.triggers import ClockCycles

import keyerasm
from keyer_tb import SpiMaster, reset, R_CTRL, R_ID, R_PC0, R_STAT
from test import GL, lineage_off, start

N = int(os.environ.get("KEYER_NCORES", "2"))
MEM512 = int(os.environ.get("KEYER_MEM512", "255"))
R_CORESEL = 0x70
T_BIT = 1 << 4                        # the XFER timeout bit, ignored by the unit (15.10)


# ---------------------------------------------------------------- references

def refl(x, n):
    return int("{:0{}b}".format(x, n)[::-1], 2)


def lsb_bytes(r, p, data):
    """Reflected CRC, byte at once: r ^= byte, then eight shifts right, each
    XORed with p when the bit shifted out is 1."""
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ p if r & 1 else r >> 1
    return r


def msb_bits(r, g, n, bits):
    """Textbook shift-left CRC of width n with generator g (no x^n term)."""
    mask = (1 << n) - 1
    for b in bits:
        fb = ((r >> (n - 1)) & 1) ^ b
        r = (r << 1) & mask
        if fb:
            r ^= g
    return r


def bits_msb_first(data):
    return [(b >> (7 - i)) & 1 for b in data for i in range(8)]


# ---------------------------------------------------------------- firmware

def ld16(r, v):
    return "        ldi  r%d, 0x%02X\n        ldih r%d, 0x%02X\n" % (r, v & 0xFF, r, (v >> 8) & 0xFF)


def setup(p, init):
    """crc_p <= p, crc_r <= init (r1 as scratch)."""
    return (ld16(1, p & 0xFFFF) + "        crcpl r1\n" + ld16(1, p >> 16) + "        crcph r1\n"
            + ld16(1, init & 0xFFFF) + "        crcwl r1\n" + ld16(1, init >> 16) + "        crcwh r1\n")


PUSH32 = """        crcrl r3
        push r3
        swap r3
        push r3
        crcrh r3
        push r3
        swap r3
        push r3
"""


def le32(v):
    return [v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF, v >> 24]


def word(src):
    """The one instruction word of `src`."""
    w, _, _ = keyerasm.assemble(src)
    assert len(w) == 1
    return w[0]


async def run_fw(dut, spi, src, tid=0, base=0):
    """Load `src` at `base`, run thread `tid` from there until it halts, and
    return the bytes it pushed."""
    words, _, _ = keyerasm.assemble(".org %d\n" % base + src)
    await spi.load_program([words[a] for a in sorted(words)], base=base)
    await spi.set_pc(tid, base)
    await spi.run(1 << tid)
    for _ in range(80):
        await ClockCycles(dut.clk, 50)
        if (await spi.read(R_STAT, 1))[0] & (4 << tid):
            break
    else:
        raise AssertionError("thread %d did not halt" % tid)
    await spi.run(0)
    return await spi.drain_outbox(tid)


async def begin(dut):
    pads = await start(dut)
    lineage_off(dut)                  # codes 6 to 13: outside SEMANTICS 17 (constraint 8)
    return SpiMaster(dut, pads, half=4)


# ---------------------------------------------------------------- tests

@cocotb.test()
async def test_s3a_crcb_lsb_first(dut):
    """CRCB, least significant bit first (15.10 Use): CRC-32 of "123456789"
    (crc_p 0xEDB88320, init all ones; the complement equals zlib.crc32),
    CRC-16/ARC (0xA001, init 0), CRC-8 of 1-Wire (0x8C, init 0), and a
    random 32-bit polynomial, initial value and message."""
    spi = await begin(dut)
    rnd = random.Random(15010)
    rp, ri = rnd.getrandbits(32), rnd.getrandbits(32)
    cases = [("crc32", 0xEDB88320, 0xFFFFFFFF, b"123456789"),
             ("arc", 0xA001, 0, b"123456789"),
             ("maxim", 0x8C, 0, bytes([0x02, 0x1C, 0xB8, 0x01, 0x00, 0x00, 0x00])),
             ("random", rp, ri, bytes(rnd.getrandbits(8) for _ in range(10)))]
    for name, p, init, data in cases:
        src = setup(p, init)
        for b in data:
            src += "        ldi  r2, 0x%02X\n        crcb r2\n" % b
        src += PUSH32 + "        halt\n"
        exp = lsb_bytes(init, p, data)
        got = await run_fw(dut, spi, src)
        assert got == le32(exp), (name, ["%02X" % x for x in got], "%08X" % exp)
    assert lsb_bytes(0xFFFFFFFF, 0xEDB88320, b"123456789") ^ 0xFFFFFFFF == zlib.crc32(b"123456789")


@cocotb.test()
async def test_s3a_msb_first_mirrored(dut):
    """Most significant bit first through the mirrored register (15.10 Use):
    CRC-16 with generator 0x1021 (REV8 then CRCB per byte) and the 7-bit
    CRC with generator 0x09 (the first byte bit by bit with CRC1, most
    significant bit first, the rest with REV8 and CRCB). refl_N of the
    unit's bits N-1:0 equals a shift-left reference."""
    spi = await begin(dut)
    for n, g, init, data, n_bitwise in ((16, 0x1021, 0x0000, b"123456789", 0),
                                         (16, 0x1021, 0xFFFF, bytes([0x00, 0xFF, 0x5A]), 0),
                                         (7, 0x09, 0x00, bytes([0x40, 0x00, 0x00, 0x00, 0x00]), 1),
                                         (7, 0x09, 0x00, bytes([0x51, 0x00, 0x00, 0x55, 0x00]), 1)):
        src = setup(refl(g, n), refl(init, n))
        for i, b in enumerate(data):
            if i < n_bitwise:
                for bit in bits_msb_first([b]):
                    src += "        ldi  r2, %d\n        crc1 r2\n" % bit
            else:
                src += "        ldi  r2, 0x%02X\n        rev8 r2\n        crcb r2\n" % b
        src += PUSH32 + "        halt\n"
        got = await run_fw(dut, spi, src)
        reg = got[0] | (got[1] << 8) | (got[2] << 16) | (got[3] << 24)
        exp = msb_bits(init, g, n, bits_msb_first(data))
        assert reg >> n == 0, ("bits above N", n, "%08X" % reg)
        assert refl(reg, n) == exp, (n, "%X" % g, "%08X" % reg, "%X" % exp)


@cocotb.test()
async def test_s3a_halves_flags_and_tbit(dut):
    """The half writes (CRCWL, CRCWH, CRCPL, CRCPH) touch only their half;
    CRCRL / CRCRH set Z from the half read and leave C (both values of C);
    crc_p read back through CRC1 from crc_r = 1 with b = 0 (one step gives
    crc_p); the timeout bit is ignored by CRC1 and CRCB (they complete and
    leave C)."""
    spi = await begin(dut)
    crc1_t = word("crc1 r4") | T_BIT
    crcb_t = word("crcb r5") | T_BIT
    p = 0x9ABC5678
    exp_b = lsb_bytes(p, p, [0xC5])
    src = """
        ldi  r0, 0
        crcwl r0
        crcwh r0
        setc
        ldi  r1, 0x55
        crcrl r1            ; r1 = 0, Z = 1, C still 1
        bne  fail
        bcc  fail
        push r1             ; 00
        crcrh r1
        bne  fail
        bcc  fail
""" + ld16(2, 0x1234) + """
        crcwl r2
        crcrl r3
        beq  fail
        push r3             ; 34
        swap r3
        push r3             ; 12
        crcrh r3            ; high half still 0
        bne  fail
""" + ld16(2, 0xABCD) + """
        crcwh r2
        clc
        crcrh r3
        beq  fail
        bcs  fail
        push r3             ; CD
        swap r3
        push r3             ; AB
        crcrl r3            ; low half kept
        push r3             ; 34
""" + ld16(2, p & 0xFFFF) + "        crcpl r2\n" + ld16(2, p >> 16) + """
        crcph r2
        ldi  r2, 1
        crcwl r2
        ldi  r2, 0
        crcwh r2
        ldi  r4, 0
        setc
        .word 0x%04X        ; crc1 r4 with the T bit: crc_r = 0 >> 1 ^ crc_p
        bcc  fail
        crcrl r3
        push r3
        swap r3
        push r3
        crcrh r3
        push r3
        swap r3
        push r3             ; 78 56 BC 9A
        ldi  r5, 0xC5
        clc
        .word 0x%04X        ; crcb r5 with the T bit
        bcs  fail
""" % (crc1_t, crcb_t) + PUSH32 + """
        halt
fail:   ldi  r0, 0xEE
        push r0
        halt
"""
    got = await run_fw(dut, spi, src)
    assert got == [0x00, 0x34, 0x12, 0xCD, 0xAB, 0x34] + le32(p) + le32(exp_b), ["%02X" % x for x in got]


@cocotb.test()
async def test_s3a_shared_and_kept(dut):
    """One unit shared by both threads, untouched by HALT, a host RUN write,
    a host soft reset of the writing thread and SERCFG (15.10 State):
    thread 0 writes crc_r and crc_p and halts; the host soft-resets it;
    thread 1 runs SERCFG, then reads crc_r and crc_p (through CRC1)."""
    spi = await begin(dut)
    r, p = 0xDEADBEEF, 0x0F1E2D3C
    assert await run_fw(dut, spi, setup(p, r) + "        halt\n") == []
    await spi.write(R_CTRL, [0x04])                  # soft reset of thread 0, both stopped
    src = """
        ldi  r0, 0x01
        sercfg r0           ; mode 1, transmitter idle: no abort
        ldi  r0, 0
        sercfg r0
""" + PUSH32 + """
        ldi  r2, 1
        crcwl r2
        ldi  r2, 0
        crcwh r2
        crc1 r2
""" + PUSH32 + "        halt\n"
    got = await run_fw(dut, spi, src, tid=1, base=0x40)
    assert got == le32(r) + le32(p), ["%02X" % x for x in got]


# r1 = 0x001D, Z = 1, C = 1, then all eight instructions on r1; r1's two
# bytes and the flags (bit 0 Z, bit 1 C) are pushed; then Z = 0, C = 0 and
# the two reads again, pushed the same way.
NO_EFFECT = """
        ldi  r1, 0x1D
        ldi  r0, 0
        or   r0, r0         ; Z = 1
        setc
        crcpl r1
        crcph r1
        crcwl r1
        crcwh r1
        crcb r1
        crc1 r1
        crcrl r1
        crcrh r1
        call out
        ldi  r0, 1
        or   r0, r0         ; Z = 0
        clc
        crcrl r1
        crcrh r1
        call out
        halt
out:    ldi  r6, 0
        bne  z0
        ori  r6, 1
z0:     bcc  c0
        ori  r6, 2
c0:     push r1
        mov  r2, r1
        swap r2
        push r2
        push r6
        ret
"""


def no_effect_512():
    """NO_EFFECT's bytes on a 512-word tile (15.10)."""
    p = r = 0x001D001D                                 # CRCPL, CRCPH, CRCWL, CRCWH with 0x001D
    r = lsb_bytes(r, p, [0x1D])                         # CRCB: rs[7:0] = 0x1D
    r = (r >> 1) ^ (p if (r ^ 1) & 1 else 0)            # CRC1: rs[0] = 1
    hi = r >> 16                                        # CRCRH last
    z = int(hi == 0)
    return [hi & 0xFF, hi >> 8, z | 2, hi & 0xFF, hi >> 8, z]


@cocotb.test()
async def test_s3a_reads_write_rd_and_z(dut):
    """CRCRL and CRCRH write rd and Z and leave C, after the four half
    writes, CRCB and CRC1 on one register (the program the 256-word tile
    runs in the next test)."""
    spi = await begin(dut)
    got = await run_fw(dut, spi, NO_EFFECT)
    assert got == no_effect_512(), ["%02X" % x for x in got]


@cocotb.test(skip=GL or N != 3 or (MEM512 >> 1) & 1 == 1)
async def test_s3a_s0_tile_no_effect(dut):
    """The hybrid (make NCORES=3 MEM512=1): tile 1 is keyer-s0's 256-word
    tile (SEMANTICS 19). ID reports ISA version 3, and codes 6 to 13
    complete with no effect: no register, flag or unit written."""
    pads = await start(dut)
    lineage_off(dut)
    # the host addresses the front end: tb.v's comparison with one tile
    # (SEMANTICS 16.4) does not apply until the reset at the end
    dut.compat_on.value = 0
    spi = SpiMaster(dut, pads, half=4)
    await spi.write(R_CORESEL, [0b010])
    assert await spi.read(R_ID, 2) == [0x4B, 3]
    words, _, _ = keyerasm.assemble(NO_EFFECT)
    await spi.load_program([words[a] for a in sorted(words)], base=0)
    await spi.write(R_PC0, [0])                       # PC0 <= 0 (one byte in keyer-s0)
    await spi.run(0b01)
    for _ in range(40):
        await ClockCycles(dut.clk, 50)
        if (await spi.read(R_STAT, 1))[0] & 4:
            break
    else:
        raise AssertionError("tile 1 thread 0 did not halt")
    assert await spi.drain_outbox(0) == [0x1D, 0x00, 0b11, 0x1D, 0x00, 0b00]
    await spi.write(R_CORESEL, [0b001])
    assert await spi.read(R_ID, 2) == [0x4B, 5]
    await reset(dut, pads)                            # the tile beside the top saw tile 1's traffic
    dut.compat_on.value = 1
