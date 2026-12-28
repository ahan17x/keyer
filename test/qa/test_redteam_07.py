# SPDX-License-Identifier: Apache-2.0
"""Red team 07: the 256-word tiles (tiles 1 and 2, keyer_s0_*) of the hybrid
chip (NCORES = 3, MEM512 = 1). The spec for them is keyer-s0's SEMANTICS and
isa.md (`git show keyer-s0:docs/SEMANTICS.md`), read through the current
SEMANTICS 16, 18 and 19. Written from those documents and src/ only.

test_redteam_07_cfg_readback_bit3 (passes against SEMANTICS 0.12.3, D-098,
  which settled S6; failed against keyer-s0's text, as below):
keyer-s0 SEMANTICS 10.4 says a read of CAP_CFG, CAP_BUF, REP_CFG, REP_BUF
returns "the bytes last written", and section 14 calls the configuration
registers "read back as written". keyer_s0_capture.v stores no bit 3 of
CAP_CFG byte 0 or of REP_CFG (cap_cfg_rd = {.., cap_mask, 1'b0, cap_group},
rep_cfg_rd = {rep_mask, 1'b0, rep_group}), so a byte written with bit 3 set
reads back with it clear. The 512-word tile (keyer_capture.v) does the same,
and the current SEMANTICS 10.4 has the same words.

Passing tests (probes):
test_redteam_07_s0_host_layout: on tile 1 alone (CORESEL = 2): ID reads
  0x4B, 3 with period 2 (19); PC0, IMEM_ADDR read value then 0, period 2;
  CAP_BUF and REP_BUF take two bytes and read base, length with period 2;
  IMEM_DATA written from word 255 wraps to word 0 and leaves IMEM_ADDR at 1
  (2.4, 10.3: every address mod 256); tile 0 is untouched by the traffic.
test_redteam_07_s0_pc_wrap_jmpr: firmware on tile 1 (redteam_07/wrap.s):
  JMPR from r0 = 0x01FE goes to 0xFE (rs[7:0]); fall-through from word 255
  executes word 0 (HALT), PC0 reads 1, outbox AA BB.
test_redteam_07_s0_capture_replay_wrap: a capture of 4 entries at base 254
  writes words 254, 255, 0, 1 (14.4, mod 256); CR_COUNT reads cap_w 4 then
  rep_k; a replay with rep_len 0 (n_rep = cap_w) from base 254 applies all 4
  on group 1 with the recorded spacing, no underrun.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from keyer_tb import (Pads, SpiMaster, reset, R_CTRL, R_STAT, R_PC0, R_IMEM_ADDR, R_IMEM_DATA,
                      R_ID, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT, R_OUTBOX0)

R_CORESEL = 0x70
HERE = os.path.dirname(os.path.abspath(__file__))


def iv(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


async def select(spi, mask):
    await spi.write(R_CORESEL, [mask])
    assert (await spi.read(R_CORESEL, 1))[0] == mask


def hexwords(path):
    """$readmemh image of keyerasm.py -o (one word per line, @addr allowed)."""
    words, a = {}, 0
    for line in open(path):
        line = line.split("//")[0].strip()
        if not line:
            continue
        if line.startswith("@"):
            a = int(line[1:], 16)
            continue
        for tok in line.split():
            words[a] = int(tok, 16)
            a += 1
    return words


@cocotb.test()
async def test_redteam_07_cfg_readback_bit3(dut):
    pads, spi = await start(dut)
    t1 = dut.user_project.tile1.u_tile
    await select(spi, 0x02)                                  # tile 1 only (256 words)
    assert await spi.read(R_ID, 2) == [0x4B, 3], "SEMANTICS 19: a 256-word tile's ID version is 3"
    bad = []
    # CAP_CFG byte 0 = mask 1010, bit 3 set, group 1; byte 1 = tmask 0101, tpat 1100
    await spi.write(R_CAP_CFG, [0xA9, 0x5C])
    got = await spi.read(R_CAP_CFG, 2)
    dut._log.info("CAP_CFG written A9 5C, read %s; cap_group %d cap_mask %x",
                  ["%02X" % b for b in got], iv(t1.u_cr.cap_group), iv(t1.u_cr.cap_mask))
    if got != [0xA1, 0x5C]:
        bad.append("CAP_CFG written [A9, 5C] (expected A1 5C) read back [%s]" % ", ".join("%02X" % b for b in got))
    # REP_CFG = mask 0110, bit 3 set, group 0
    await spi.write(R_REP_CFG, [0x68])
    got = await spi.read(R_REP_CFG, 1)
    dut._log.info("REP_CFG written 68, read %s", ["%02X" % b for b in got])
    if got != [0x60]:
        bad.append("REP_CFG written [68] (expected 60) read back [%s]" % ", ".join("%02X" % b for b in got))
    assert not bad, (
        "SEMANTICS 10.4 (0.12.3, D-098): CAP_CFG, REP_CFG read 'the bytes last written, except bit "
        "3 of the group byte ..., which is not stored and reads 0', for the 256-word tile too "
        "(section 19). Tile 1: "
        + "; ".join(bad))


@cocotb.test()
async def test_redteam_07_s0_host_layout(dut):
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    t1 = dut.user_project.tile1.u_tile
    await spi.write(R_IMEM_ADDR, [0xFF, 0])                  # tile 0's word 255 = 0xBEEF
    await spi.write(R_IMEM_DATA, [0xEF, 0xBE])
    await select(spi, 0x02)
    assert await spi.read(R_ID, 4) == [0x4B, 3, 0x4B, 3], "keyer-s0 10.4 ID: 0x4B then 3, period 2 (19)"
    await spi.write(R_PC0, [0xC3, 0])
    assert await spi.read(R_PC0, 4) == [0xC3, 0, 0xC3, 0], "keyer-s0 10.4 PC0: 'PC[t], then 0'"
    # CAP_BUF / REP_BUF: two bytes, written together when byte 1 completes (19)
    await spi.write(R_CAP_BUF, [0xFE, 0x04])
    assert await spi.read(R_CAP_BUF, 4) == [0xFE, 0x04, 0xFE, 0x04], "CAP_BUF base, length, period 2"
    assert (iv(t1.u_cr.cap_base), iv(t1.u_cr.cap_len)) == (0xFE, 4)
    await spi.write(R_REP_BUF, [0x10, 0xFF])
    assert await spi.read(R_REP_BUF, 4) == [0x10, 0xFF, 0x10, 0xFF], "REP_BUF base, length, period 2"
    assert await spi.read(R_CR_COUNT, 4) == [0, 0, 0, 0]
    # IMEM_DATA from word 255 wraps to word 0 (keyer-s0 2.4: every address mod 256)
    await spi.write(R_IMEM_ADDR, [0xFF, 0])
    await spi.write(R_IMEM_DATA, [0x34, 0x12, 0x78, 0x56])
    assert await spi.read(R_IMEM_ADDR, 4) == [0x01, 0, 0x01, 0], \
        "keyer-s0 10.3 IMEM_DATA 'address <= address + 1' mod 256: 255 + 2 words leaves 1"
    await spi.write(R_IMEM_ADDR, [0xFF, 0])
    assert await spi.read(R_IMEM_DATA, 4) == [0x34, 0x12, 0x78, 0x56], "words 255 and 0"
    # tile 0 saw none of it (16.1: cs_0 = CS_n | ~sel[0])
    assert (iv(t0.u_cr.cap_base), iv(t0.u_cr.cap_len), iv(t0.u_cr.rep_len)) == (0, 0, 0)
    await select(spi, 0x01)
    await spi.write(R_IMEM_ADDR, [0xFF, 0])
    assert await spi.read(R_IMEM_DATA, 2) == [0xEF, 0xBE], "tile 0's word 255 untouched"


@cocotb.test()
async def test_redteam_07_s0_pc_wrap_jmpr(dut):
    pads, spi = await start(dut)
    await select(spi, 0x02)
    words = hexwords(os.path.join(HERE, "redteam_07", "wrap.hex"))
    await spi.load_program([words.get(0, 0)], base=0)
    await spi.load_program([words.get(a, 0) for a in range(0xF0, 0x100)], base=0xF0)
    await spi.set_pc(0, 0xF0)
    await spi.run(0x1)
    await ClockCycles(dut.clk, 100)
    stat = (await spi.read(R_STAT, 1))[0]
    assert stat & 0x05 == 0x04, "thread 0 halted at word 0 after wrapping (STAT 0x%02X)" % stat
    assert await spi.read(R_PC0, 2) == [1, 0], "HALT at word 0: PC <= PC + 1 = 1"
    out = await spi.drain_outbox(0)
    assert out == [0xAA, 0xBB], (
        "keyer-s0 2.4: 'JMPR/RET use the low 8 bits of the register', 'every address is taken mod "
        "256': outbox %s" % out)


@cocotb.test()
async def test_redteam_07_s0_capture_replay_wrap(dut):
    pads, spi = await start(dut)
    t1 = dut.user_project.tile1.u_tile
    await select(spi, 0x02)
    # capture group 1 (uio 4-7), all watched, trigger at once (tmask 0), base 254, 4 entries
    await spi.cap_config(group=1, mask=0xF, tpat=0, tmask=0, base=254, length=4)
    await spi.cr_ctrl(0x01)
    gaps = [7, 13, 21]
    for g, v in zip(gaps, [0xEF, 0xCF, 0x8F]):
        await ClockCycles(dut.clk, g)
        pads.set_fw_inputs(pads.ui & 0xF8, v)
    await ClockCycles(dut.clk, 20)
    st = (await spi.read(0x11, 1))[0]
    assert st & 0x0D == 0x04, "capture done, no overflow (CR_CTRL 0x%02X)" % st
    assert await spi.read(R_CR_COUNT, 2) == [4, 0]
    ent = await spi.read_entries(254, 4)
    dut._log.info("entries at 254, 255, 0, 1: %s", ["%04X" % e for e in ent])
    assert [e & 0xF for e in ent] == [0xF, 0xE, 0xC, 0x8], "pins of each entry"
    deltas = [e >> 4 for e in ent]
    assert deltas[0] == 0 and deltas[2] == gaps[1] and deltas[3] == gaps[2], \
        "deltas between pad changes (14.4): %s" % deltas
    # replay: rep_len 0 -> n_rep = cap_w = 4, from base 254 across the wrap
    await spi.rep_config(group=1, mask=0xF, base=254, length=0)
    applied = []

    async def watch():
        for c in range(400):
            await FallingEdge(dut.clk)              # mid-cycle: the cycle's combinational values
            if iv(t1.u_cr.rep_valid):
                applied.append((c, iv(t1.u_cr.rep_data)))

    mon = cocotb.start_soon(watch())
    await spi.cr_ctrl(0x04)
    await mon
    st = (await spi.read(0x11, 1))[0]
    dut._log.info("replay applied %s, CR_CTRL 0x%02X", applied, st)
    assert [d for _, d in applied] == [0xF, 0xE, 0xC, 0x8]
    assert [b[0] - a[0] for a, b in zip(applied, applied[1:])] == deltas[1:], "14.7 spacing"
    assert st & 0x70 == 0x20, "replay done, no underrun"
    assert await spi.read(R_CR_COUNT, 2) == [4, 4]
