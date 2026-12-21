# SPDX-License-Identifier: Apache-2.0
"""Red team 08: the chip as a whole (NCORES = 3, MEM512 = 1): open-drain
buses shared between tiles, ena, reset in the middle of everything, and
several tiles selected at once. Written from docs/SEMANTICS.md, docs/isa.md
and src/ only.

Probes (all pass unless noted):

test_redteam_08_reset_mid_activity: three tiles running firmware that
  toggles exclusive, shared and open-drain uio pins and uo pins, tile 0's
  capture armed, a uio pin passed through (18.2), LOOP on (18.3), CORESEL
  = tile 2, and rst_n falls in the middle of the high byte of an IMEM_DATA
  pair to tile 2. CS_n rises inside reset (SCK low, two cycles before
  rst_n rises, 10.1). From the second reset cycle on, and from cycle 0 for
  20 cycles, every pad is 0 / released (3.1, 16.2 "After reset", 18 "Both
  registers reset to 0"); afterwards CORESEL, OWN, PASS, LOOP, MCID read
  their reset values, every tile's STAT, PINMODE, PINOUT, LEVELS, IRQEN,
  CR_CTRL, IMEM_ADDR, PC read 0, and program memory is preserved (3.1),
  including the word the interrupted pair addressed.
test_redteam_08_od_bus_stretch: uio 0 owned by all three tiles (shared,
  wired-AND): tile 1 (256 words) holds it low in open-drain mode for a
  while, tile 2 (256 words) drives it push-pull high with OE set, tile 0
  (512 words) releases it and waits for it high (WT1 0), then sets uo[2].
  Every cycle the pad follows the 16.3 table from each tile's drive
  registers; tile 0's SET 18 lands exactly at the earliest slot the
  synchronised level allows after tile 1's release (5.2, 7.2).
test_redteam_08_multi_select_and_irqsrc: IMEM_DATA written with CORESEL
  = 7 reaches every tile; a PC0 read with all three selected is the OR of
  their bytes; with CORESEL = 0 a CTRL write reaches no tile while the
  front end still answers; IRQ / IRQSRC with all three tiles (11, 16.2).
test_redteam_08_ena_ignored: the same host and firmware stimulus run twice
  from reset, once with ena toggling (low across a transaction and across
  firmware pin writes) and once with ena = 1; the pads match in every
  cycle (SEMANTICS defines the chip without reference to ena; 16.1 passes
  it to every tile).
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import (Pads, SpiMaster, reset, R_CTRL, R_STAT, R_PC0, R_IMEM_ADDR, R_IMEM_DATA,
                      R_INBOX0, R_LEVELS, R_PINMODE, R_IRQEN, R_FIFOCLR, R_PINOUT, R_CR_CTRL)
from keyerasm import assemble

R_CORESEL, R_IRQSRC, R_OWN, R_MCID, R_PASS, R_LOOP = 0x70, 0x71, 0x72, 0x73, 0x74, 0x75
NC = 3


def iv(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


def prog(src):
    w, s, _ = assemble(src)
    return [w.get(a, 0) for a in range(max(w) + 1)], s


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def wave(cmd, data, half=4, gap=4):
    seq = [(0, 0, 0, "csfall")] + [(0, 0, 0, None)] * (half - 1)
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            seq += [(0, m, 0, None)] * half
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, None)] * half
    seq += [(0, 0, 1, "csrise")] + [(0, 0, 1, None)] * (gap - 1)
    return seq


def pads_now(dut):
    return iv(dut.uo_out), iv(dut.uio_out), iv(dut.uio_oe)


# ---------------------------------------------------------------------------------
@cocotb.test()
async def test_redteam_08_reset_mid_activity(dut):
    pads, spi = await start(dut)
    fw0, _ = prog("""
        oen 1
        od 0
loop:   set 1
        clr 0
        set 20
        clr 1
        set 0
        clr 20
        jmp loop
""")
    fw1, _ = prog("""
        oen 2
        od 0
loop:   set 2
        set 18
        clr 0
        clr 2
        clr 18
        set 0
        jmp loop
""")
    mem2 = [0x1111, 0x2222, 0x3333, 0x4444]
    await spi.write(R_CORESEL, [0x01])
    await spi.load_program(fw0)
    await spi.cap_config(0, 0xF, 0, 0, 0x80, 200)
    await spi.cr_ctrl(0x01)
    await spi.write(R_CORESEL, [0x02])
    await spi.load_program(fw1)
    await spi.write(R_CORESEL, [0x04])
    await spi.load_program(mem2)
    # crossbar: uio 0 shared by tiles 0 and 1, uio 2 and uo[2] (pin 18) tile 1,
    # uio 5 passed through from ui[3] (pin 11), LOOP j = 0 from uo[4] (pin 20)
    own = [0x03, 0x01, 0x02, 0x01, 0x01, 0x01, 0x01, 0x01, 0x02, 0x01, 0x01, 0x01, 0x01, 0x01]
    await spi.write(R_OWN, own)
    await spi.write(R_PASS, [0, 0, 0, 0, 0, 0x80 | 11])
    await spi.write(R_LOOP, [0x80 | 4])
    pads.set_fw_inputs(0x08, 0xFF)
    await spi.write(R_CORESEL, [0x03])
    await spi.run(0b01)
    await spi.write(R_CORESEL, [0x04])
    await spi.write(R_IMEM_ADDR, [1, 0])
    await ClockCycles(dut.clk, 13)

    seq = wave(0x80 | R_IMEM_DATA, [0xAA, 0xBB])
    cut = next(i for i, s in enumerate(seq) if s[3] == ("rise", 2, 3))   # inside the high byte
    busy = []
    for i, (sck, mosi, csn, tag) in enumerate(seq[:cut + 1]):
        pads.set_spi(sck, mosi, csn)
        await ReadOnly()
        busy.append(pads_now(dut))
        await RisingEdge(dut.clk)
    assert any(b[2] for b in busy) and any(b[0] >> 2 for b in busy), \
        "set-up: the pads show activity before reset (%s)" % busy[-4:]
    # rst_n falls now (SCK high, mid-byte); the host then finishes its pulse
    # (SCK low after a half period) and raises CS_n with SCK low, 4 cycles
    # later, all inside reset; rst_n rises 4 cycles after CS_n (10.1)
    dut.rst_n.value = 0
    during = []
    script = [(1, 1, 0)] * 3 + [(0, 1, 0)] * 4 + [(0, 0, 1)] * 4
    for k, (sck, mosi, csn) in enumerate(script):
        pads.set_spi(sck, mosi, csn)
        await ReadOnly()
        during.append(pads_now(dut))
        await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    after = []
    for _ in range(20):
        await ReadOnly()
        after.append(pads_now(dut))
        await RisingEdge(dut.clk)
    bad = [(k, x) for k, x in enumerate(during) if k >= 1 and x != (0, 0, 0)]
    assert not bad, ("SEMANTICS 3.1: 'Every register is 0 ... uio_out = uio_oe = od_mask = 0 ... "
                     "firmware outputs uo[2..7] are 0'; 16.2 'After reset ... own[p] = 1'; 18 'Both "
                     "registers reset to 0': pads (uo, uio_out, uio_oe) in reset cycles: %s" % bad[:4])
    bad = [(k, x) for k, x in enumerate(after) if x != (0, 0, 0)]
    assert not bad, "SEMANTICS 3.1 / 16.2 / 18: pads from cycle 0: %s" % bad[:4]

    assert await spi.read(R_MCID, 3) == [3, 2, 0]
    assert await spi.read(R_CORESEL, 2) == [1, 0], "16.2: 'After reset: sel = 1'"
    assert await spi.read(R_OWN, 15) == [1] * 14 + [0], "16.2: 'own[p] = 1 for every p'"
    assert await spi.read(R_PASS, 15) == [0] * 15, "18: PASS resets to 0"
    assert await spi.read(R_LOOP, 6) == [0] * 6, "18: LOOP resets to 0"
    words = {0: fw0, 1: fw1, 2: mem2}
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        regs = dict(stat=await spi.read(R_STAT, 1), pinmode=await spi.read(R_PINMODE, 1),
                    pinout=await spi.read(R_PINOUT, 2), levels=await spi.read(R_LEVELS, 4),
                    irqen=await spi.read(R_IRQEN, 1), cr=await spi.read(R_CR_CTRL, 1),
                    addr=await spi.read(R_IMEM_ADDR, 1), pc=await spi.read(R_PC0, 1))
        assert all(v == 0 for x in regs.values() for v in x), \
            "SEMANTICS 3.1 'Every register is 0': tile %d reads %s" % (k, regs)
        n = len(words[k])
        got = await spi.read_entries(0, n)
        assert got == words[k], ("SEMANTICS 3.1: 'Program memory contents are preserved across "
                                 "reset': tile %d words 0..%d %s, expected %s"
                                 % (k, n - 1, [hex(x) for x in got], [hex(x) for x in words[k]]))


# ---------------------------------------------------------------------------------
@cocotb.test()
async def test_redteam_08_od_bus_stretch(dut):
    pads, spi = await start(dut)
    top = dut.user_project
    tiles = [getattr(top, "tile%d" % k).u_tile for k in range(NC)]
    fw = ["od 0\nset 0\nwt1 0\nset 18\nhalt\n",
          "od 0\nclr 0\ndelay 40\nset 0\nhalt\n",
          "oen 0\nset 0\nhalt\n"]
    progs = [prog(f) for f in fw]
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        await spi.load_program(progs[k][0])
    await spi.write(R_OWN, [0x07])
    await spi.write(R_CORESEL, [0x07])
    hist = []

    def probe():
        return dict(oe=iv(dut.uio_oe) & 1, out=iv(dut.uio_out) & 1, pad=iv(dut.uio_in) & 1,
                    uo2=iv(dut.uo_out) >> 2 & 1, tid0=iv(tiles[0].u_core.tid),
                    t=[(iv(t.u_pins.uio_oe) & 1, iv(t.u_pins.uio_out) & 1) for t in tiles],
                    c1=[iv(tiles[1].u_core.commit), iv(tiles[1].u_core.tid), iv(tiles[1].u_core.pc_cur)])
    task = cocotb.start_soon(spi.run(0b01))
    for _ in range(400):
        await RisingEdge(dut.clk)
        await ReadOnly()
        hist.append(probe())
    await task
    await RisingEdge(dut.clk)
    errors = []
    for c, h in enumerate(hist):
        exp_oe = int(any(oe and not out for oe, out in h["t"]))
        if (h["oe"], h["out"]) != (exp_oe, 0):
            errors.append("cycle %d: pad oe/out %d/%d, tiles %s" % (c, h["oe"], h["out"], h["t"]))
    assert not errors, ("SEMANTICS 16.3: shared pin: 'OR over k in O of (uio_oe_k[p] AND NOT "
                        "uio_out_k[p])', out 0: %s" % errors[:4])
    rel = [c for c, h in enumerate(hist) if h["c1"][0] == 1 and h["c1"][1] == 0 and h["c1"][2] == 3]
    assert len(rel) == 1, "tile 1's SET 0 (word 3) commits once: %s" % rel
    s = rel[0]
    low = [c for c, h in enumerate(hist) if h["pad"] == 0]
    assert low and max(low) == s, "pad low until tile 1 releases at the end of %d: last low %s" % (s, low[-1:])
    up = [c for c, h in enumerate(hist) if h["uo2"]]
    # pad high from s + 1; level from s + 3; tile 0's WT1 completes at its first
    # slot >= s + 3, SET 18 at the next slot, on the pad one cycle later
    t0_slot = next(c for c in range(s + 3, len(hist)) if hist[c]["tid0"] == 0)
    assert up and up[0] == t0_slot + 3, \
        ("SEMANTICS 5.2 / 7.2: tile 0's WT1 0 completes at slot %d (level shows the release from "
         "s + 3, s = %d), SET 18 at %d, uo[2] high from %d; got %s" % (t0_slot, s, t0_slot + 2,
                                                                       t0_slot + 3, up[:1]))


# ---------------------------------------------------------------------------------
@cocotb.test()
async def test_redteam_08_multi_select_and_irqsrc(dut):
    pads, spi = await start(dut)
    await spi.write(R_CORESEL, [0x07])
    await spi.write(R_IMEM_ADDR, [0x10, 0])
    await spi.write(R_IMEM_DATA, [0xA5, 0x5A, 0x0F, 0xF0])
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        assert await spi.read_entries(0x10, 2) == [0x5AA5, 0xF00F], \
            "16.2: with several tiles selected 'each receives the same SCK, MOSI and CS_n': tile %d" % k
        await spi.write(R_PC0, [1 << k])
    await spi.write(R_CORESEL, [0x07])
    assert await spi.read(R_PC0, 1) == [0x07], \
        "16.2: 'a read with several tiles selected returns the bitwise OR of their bytes'"
    await spi.write(R_CORESEL, [0x05])
    assert await spi.read(R_PC0, 1) == [0x05]
    # CORESEL 0: no tile
    await spi.write(R_CORESEL, [0x00])
    await spi.run(0b11)
    await spi.write(R_IRQEN, [0xFF])
    assert await spi.read(R_CORESEL, 2) == [0, 0]
    assert await spi.read(R_MCID, 2) == [3, 2], "16.2: the front end listens to every transaction"
    assert await spi.read(R_STAT, 1) == [0], "16.2: 'A transaction with sel = 0 reaches no tile' (MISO 0)"
    assert iv(dut.uo_out) & 2 == 0
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        assert await spi.read(R_STAT, 1) == [0] and await spi.read(R_IRQEN, 1) == [0], \
            "16.2: 'A transaction with sel = 0 reaches no tile': tile %d" % k
    # IRQ with three tiles: inbox 0 empty (IRQEN bit 4)
    await spi.write(R_CORESEL, [0x07])
    await spi.write(R_IRQEN, [0x10])
    await ClockCycles(dut.clk, 4)
    assert iv(dut.uo_out) >> 1 & 1 == 1
    assert await spi.read(R_IRQSRC, 2) == [0x07, 0], "16.2 IRQSRC: 'bit k = uo_k[1]'"
    await spi.write(R_CORESEL, [0x02])
    await spi.write(R_INBOX0, [0x33])
    await spi.write(R_CORESEL, [0x07])
    assert await spi.read(R_IRQSRC, 1) == [0x05], "16.2 IRQSRC after tile 1's inbox 0 fills"
    await spi.write(R_INBOX0, [0x44])
    await ClockCycles(dut.clk, 4)
    assert iv(dut.uo_out) >> 1 & 1 == 0, "11/16.2: 'uo[1] = the OR over k of uo_k[1]', all inboxes full"
    assert await spi.read(R_IRQSRC, 1) == [0x00]
    assert await spi.read(R_LEVELS, 1) == [0x03], "16.2: OR of the inbox 0 levels (1 | 2 | 1)"
    await spi.write(R_FIFOCLR, [0x01])
    assert await spi.read(R_IRQSRC, 1) == [0x07]


# ---------------------------------------------------------------------------------
async def ena_run(dut, pads, spi, toggle):
    await reset(dut, pads)
    fw, _ = prog("""
        oen 0
        oen 1
        od 2
loop:   set 0
        clr 2
        set 18
        inr r1, 11
        outr 1, r1
        clr 0
        set 2
        clr 18
        jmp loop
""")
    await spi.load_program(fw)
    trace = []
    rng = random.Random(8)

    async def ena_driver():
        while True:
            await RisingEdge(dut.clk)
            dut.ena.value = rng.randrange(2) if toggle else 1

    drv = cocotb.start_soon(ena_driver())
    await spi.run(0b01)
    for i in range(300):
        pads.set_fw_inputs(0x08 if (i // 7) % 2 else 0, 0xFF)
        await ReadOnly()
        trace.append(pads_now(dut))
        await RisingEdge(dut.clk)
    rd = await spi.read(R_PINOUT, 2)
    drv.kill()
    dut.ena.value = 1
    return trace, rd


@cocotb.test()
async def test_redteam_08_ena_ignored(dut):
    pads, spi = await start(dut)
    t1, r1 = await ena_run(dut, pads, spi, toggle=True)
    t2, r2 = await ena_run(dut, pads, spi, toggle=False)
    diff = [i for i in range(len(t1)) if t1[i] != t2[i]]
    assert not diff and r1 == r2, "ena changes the pads at cycles %s" % diff[:4]
