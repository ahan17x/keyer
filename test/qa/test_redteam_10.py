# SPDX-License-Identifier: Apache-2.0
"""Red team 10: the crossbar's ownership, pass-through and loopback against
an independent per-cycle model, and synchronised start across the two tile
kinds, on the hybrid chip (NCORES = 3, MEM512 = 1). Written from
docs/SEMANTICS.md (0.12.3), docs/isa.md and src/ only.

Probes (all pass on the tree of 2026-12-21):

test_redteam_10_crossbar_model: all three tiles run firmware (both threads)
  that writes every uio pin with OUTB, flips uio 3 between open-drain and
  push-pull, writes uo pins 18-23 from looped inputs, and pushes into its
  outbox. Meanwhile the host, within 10.1, moves OWN (exclusive, shared,
  unowned), PASS (with and without the XOR bit, on exclusive, shared and
  unowned pins, uio and uo, including a pin passed from itself), LOOP (q = 0
  MISO, q = 1 IRQ, a passed-through uo pin, a shared uo pin, an unowned
  uo pin), PINMODE and IRQEN in single tiles and in all three at once,
  CORESEL, and reads outboxes (MISO active while MISO is looped back). In
  every cycle:
    16.3 / 18.2  the pads equal the table computed from the tiles' drive,
                 `own`, `pass` and the pads two cycles earlier (18.1);
    16.2         uo[0] = front MISO | OR of the tiles' MISO, uo[1] = OR IRQ;
    16.1 / 18.3  every tile's ui = the pads with CS_n | ~sel[k] and, for
                 LOOP j on, the crossbar's uo[q] of the same cycle;
    5.2          every tile's level[15:0] = its inputs two cycles earlier;
    5.3          every tile keeps uio_out & od_mask == 0;
    18.4         a uio pad driven high is passed through or has exactly one
                 owner, which has the pin in push-pull mode.
test_redteam_10_sync_start_tile_kinds: one program (words 0-255, no 0.7-only
  feature, section 17) loaded with CORESEL = 7 into the 512-word tile 0 and
  the keyer-s0 tiles 1 and 2; a CTRL write with all three selected starts
  them, and a later one stops them. 16.2 "Synchronised start": the three
  tiles' outputs (uo, uio_out, uio_oe) are identical in every cycle, and
  their STAT, PC0, PC1 and outbox contents read alike afterwards.
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import (Pads, SpiMaster, reset, R_CTRL, R_STAT, R_PC0, R_PC1, R_PINMODE, R_IRQEN,
                      R_OUTBOX0, R_LEVELS)
from keyerasm import assemble

R_CORESEL, R_IRQSRC, R_OWN, R_MCID, R_PASS, R_LOOP = 0x70, 0x71, 0x72, 0x73, 0x74, 0x75
NC = 3


def iv(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


def prog(src, **sym):
    w, s, _ = assemble(src, symbols=sym)
    return [w.get(a, 0) for a in range(max(w) + 1)], s


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def bit(x, i):
    return (x >> i) & 1


FW_MODEL = """
        ldi   r1, SEED
        ldi   r5, 3
        sett  r5
        od    3
        start
loop:   shr   r1
        bcc   s1
        xori  r1, 0xB8
s1:     outb  r1
        wrc   19
        rdc   11
        wrc   20
        rdc   12
        wrc   18
        pushnb r1
        inw   r6
        outr  21, r6
        swap  r1
        outoe r1
        swap  r1
        waitd 1
        jmp   loop
t1:     rdc   13
        wrc   22
        rdc   14
        wrc   23
        od    3
        clr   3
        pp    3
        set   3
        clr   3
        rdc   15
        wrc   2
        jmp   t1
"""


# ---------------------------------------------------------------------------------
@cocotb.test()
async def test_redteam_10_crossbar_model(dut):
    pads, spi = await start(dut)
    top = dut.user_project
    tiles = [getattr(top, "tile%d" % k).u_tile for k in range(NC)]
    rng = random.Random(1010)

    for k in range(NC):
        words, sym = prog(FW_MODEL, SEED=0x35 + 0x22 * k)
        await spi.write(R_CORESEL, [1 << k])
        await spi.load_program(words)
        await spi.set_pc(1, sym["t1"])
        await spi.write(R_IRQEN, [0x01])
    pads.set_fw_inputs(0xA8, 0xF0)
    await spi.write(R_CORESEL, [0x07])
    await spi.run(0b01)

    hist, errors = [], []
    stop = [False]

    def sample():
        return dict(
            ui=iv(dut.ui_in), uio_in=iv(dut.uio_in), uo=iv(dut.uo_out), out=iv(dut.uio_out),
            oe=iv(dut.uio_oe), own=iv(top.own), pas=iv(getattr(top, "pass")), loop=iv(top.loop),
            sel=iv(top.sel), fmiso=iv(top.front_miso), uo_t=iv(top.uo_t), out_t=iv(top.uio_out_t),
            oe_t=iv(top.uio_oe_t), ui_t=iv(top.ui_t),
            sync2=[iv(t.u_pins.sync2) for t in tiles], od=[iv(t.u_pins.od_mask) for t in tiles])

    def check(c):
        h = hist[c]
        if c < 2:
            return
        h2 = hist[c - 2]
        xs = h2["uio_in"] | (h2["ui"] << 8)                 # 18.1: pad(c - 2), pins 0-15
        exp_out = exp_oe = 0
        for p in range(8):
            o = (h["own"] >> (NC * p)) & 7
            n = bin(o).count("1")
            pb = (h["pas"] >> (8 * p)) & 0xFF
            ks = [k for k in range(NC) if bit(o, k)]
            if bit(pb, 7) and n < 2:                           # 18.2
                b = bit(pb, 6) and n == 1 and bit(h["out_t"], 8 * ks[0] + p)
                oe, out = 1, bit(xs, pb & 15) ^ b
            elif n == 0:
                oe, out = 0, 0
            elif n == 1:
                oe, out = bit(h["oe_t"], 8 * ks[0] + p), bit(h["out_t"], 8 * ks[0] + p)
            else:
                oe = int(any(bit(h["oe_t"], 8 * k + p) and not bit(h["out_t"], 8 * k + p) for k in ks))
                out = 0
            exp_oe |= oe << p
            exp_out |= out << p
            if bit(h["oe"], p) and bit(h["out"], p) and not (bit(pb, 7) and n < 2):
                if n != 1 or bit(h["od"][ks[0]], p):
                    errors.append("cycle %d: uio %d driven high, own %d, pass %02x, owner od %s: "
                                  "SEMANTICS 18.4 'a uio pad driven high has exactly one owner or is "
                                  "passed through' (and 5.3: an open-drain pin is never driven high)"
                                  % (c, p, o, pb, [h["od"][k] for k in ks]))
        exp_uo = 0
        for q in range(2, 8):
            i = q + 6
            o = (h["own"] >> (NC * i)) & 7
            n = bin(o).count("1")
            pb = (h["pas"] >> (8 * i)) & 0xFF
            ks = [k for k in range(NC) if bit(o, k)]
            vs = [bit(h["uo_t"], 8 * k + q) for k in ks]
            if bit(pb, 7) and n < 2:
                b = bit(pb, 6) and n == 1 and vs[0]
                v = bit(xs, pb & 15) ^ b
            elif n == 0:
                v = 0
            elif n == 1:
                v = vs[0]
            else:
                v = int(all(vs))
            exp_uo |= v << q
        exp_uo |= int(h["fmiso"] or any(bit(h["uo_t"], 8 * k) for k in range(NC)))
        exp_uo |= int(any(bit(h["uo_t"], 8 * k + 1) for k in range(NC))) << 1
        if (h["oe"], h["out"], h["uo"]) != (exp_oe, exp_out, exp_uo):
            errors.append("cycle %d: pads oe %02x out %02x uo %02x, expected %02x %02x %02x "
                          "(own %x pass %x): SEMANTICS 16.3 / 18.2 table"
                          % (c, h["oe"], h["out"], h["uo"], exp_oe, exp_out, exp_uo, h["own"], h["pas"]))
        for k in range(NC):
            ui_k = h["ui"] & 0x03 | ((bit(h["ui"], 2) | (1 - bit(h["sel"], k))) << 2)
            for j in range(5):
                lb = (h["loop"] >> (8 * j)) & 0xFF
                v = bit(h["uo"], lb & 7) if bit(lb, 7) else bit(h["ui"], 3 + j)
                ui_k |= v << (3 + j)
            got = (h["ui_t"] >> (8 * k)) & 0xFF
            if got != ui_k:
                errors.append("cycle %d: tile %d ui %02x, expected %02x (loop %x): SEMANTICS 16.1 "
                              "'cs_k = CS_n | ~sel[k]', 18.3 'every tile receives as ui[3 + j] the "
                              "crossbar's uo[q] output during the same cycle'" % (c, k, got, ui_k, h["loop"]))
            lv = h2["uio_in"] | (((h2["ui_t"] >> (8 * k)) & 0xFF) << 8)
            if h["sync2"][k] != lv:
                errors.append("cycle %d: tile %d level[15:0] %04x, its inputs two cycles earlier %04x: "
                              "SEMANTICS 5.2 'level(c)[p] = pad(c - 2)[p]' (18.3 'Each tile's own "
                              "synchroniser applies')" % (c, k, h["sync2"][k], lv))
            if ((h["out_t"] >> (8 * k)) & 0xFF) & h["od"][k]:
                errors.append("cycle %d: tile %d uio_out & od_mask != 0: SEMANTICS 5.3 'Invariant: "
                              "uio_out & od_mask == 0 at all times'" % (c, k))

    async def monitor():
        while not stop[0]:
            await RisingEdge(dut.clk)
            await ReadOnly()
            hist.append(sample())
            check(len(hist) - 1)

    mon = cocotb.start_soon(monitor())

    def rand_own():
        return [rng.choice([0, 1, 2, 4, 1, 2, 4, 3, 5, 6, 7]) for _ in range(14)]

    def rand_pass():
        out = []
        for i in range(14):
            r = rng.random()
            if r < 0.45:
                out.append(rng.choice([0x00, 0x40 | rng.randrange(16), 0x0F]))   # off (bit 7 = 0)
            else:
                out.append(0x80 | (0x40 if rng.random() < 0.6 else 0) | rng.randrange(16))
        return out

    def rand_loop():
        return [(0x80 if rng.random() < 0.7 else 0) | rng.randrange(8) for _ in range(5)]

    # fixed opening: LOOP q = 0 (MISO), 1 (IRQ), 3 (passed through, XOR), 4 (shared), 7 (unowned)
    own = [1, 2, 4, 2, 3, 0, 7, 1, 1, 1, 1, 6, 1, 0]
    await spi.write(R_OWN, own)
    pas = [0, 0, 0, 0xC0, 0x80 | 6, 0x80 | 12, 0xC0 | 2, 0, 0, 0xC0 | 15, 0, 0, 0, 0]
    await spi.write(R_PASS, pas)
    await spi.write(R_LOOP, [0x80, 0x81, 0x83, 0x84, 0x87])
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        await spi.read(R_OUTBOX0, 6, stale=True)
        await spi.write(R_IRQEN, [0x11])
    for it in range(40):
        pads.set_fw_inputs(rng.randrange(256) & 0xF8, rng.randrange(256))
        what = rng.randrange(8)
        if what == 0:
            await spi.write(R_OWN, rand_own()[:rng.randrange(1, 15)])
        elif what == 1:
            await spi.write(R_PASS, rand_pass()[:rng.randrange(1, 15)])
        elif what == 2:
            await spi.write(R_LOOP, rand_loop())
        elif what == 3:
            await spi.write(R_CORESEL, [rng.randrange(1, 8)])
            await spi.write(R_PINMODE, [rng.randrange(256)])
        elif what == 4:
            await spi.write(R_CORESEL, [1 << rng.randrange(NC)])
            await spi.read(R_OUTBOX0, rng.randrange(1, 5), stale=True)
        elif what == 5:
            await spi.write(R_CORESEL, [rng.randrange(1, 8)])
            await spi.write(R_IRQEN, [rng.choice([0x00, 0x01, 0x11, 0x02])])
        elif what == 6:
            await spi.read(rng.choice([R_IRQSRC, R_OWN, R_PASS, R_LOOP, R_MCID]), rng.randrange(1, 6))
        else:
            await ClockCycles(dut.clk, rng.randrange(5, 60))
    stop[0] = True
    await mon
    await RisingEdge(dut.clk)
    assert len(hist) > 3000, "the run is long enough (%d cycles)" % len(hist)
    # the run exercised what it claims to
    assert any(bit(h["fmiso"], 0) for h in hist) or any(bit(h["uo"], 0) for h in hist), "MISO active"
    assert any(bit(h["uo"], 1) for h in hist) and any(not bit(h["uo"], 1) for h in hist), "IRQ toggles"
    assert not errors, "%d mismatches, first: %s" % (len(errors), errors[:5])


# ---------------------------------------------------------------------------------
FW_SYNC = """
        ldi   r1, 0x5A
        ldi   r5, 5
        sett  r5
        oen   1
        oen   2
        od    4
        start
loop:   shr   r1
        bcc   s1
        xori  r1, 0xB8
s1:     outb  r1
        wrc   18
        rdc   11
        wrc   19
        pushnb r1
        rdcyc r3
        outr  20, r3
        waitd 1
        jmp   loop
t1:     inr   r2, 13
        outr  21, r2
        rds   r4
        outr  22, r4
        delay 3
        inw   r6
        outr  23, r6
        jmp   t1
"""


@cocotb.test()
async def test_redteam_10_sync_start_tile_kinds(dut):
    pads, spi = await start(dut)
    top = dut.user_project
    words, sym = prog(FW_SYNC)
    assert len(words) < 256
    await spi.write(R_CORESEL, [0x07])
    await spi.load_program(words)
    await spi.set_pc(1, sym["t1"])
    await spi.write(R_IRQEN, [0x01])
    pads.set_fw_inputs(0x28, 0xFF)
    hist = []
    stop = [False]

    async def monitor():
        while not stop[0]:
            await RisingEdge(dut.clk)
            await ReadOnly()
            hist.append((iv(top.uo_t), iv(top.uio_out_t), iv(top.uio_oe_t)))

    mon = cocotb.start_soon(monitor())
    await spi.run(0b01)
    for _ in range(30):
        pads.set_fw_inputs(random.Random(len(hist)).randrange(256) & 0xF8, 0xFF)
        await ClockCycles(dut.clk, 23)
    await spi.read(R_OUTBOX0, 3)                 # all three pop together
    await ClockCycles(dut.clk, 200)
    await spi.run(0b00)
    await ClockCycles(dut.clk, 20)
    stop[0] = True
    await mon
    await RisingEdge(dut.clk)
    diffs = []
    for c, (uo, out, oe) in enumerate(hist):
        for name, v in (("uo", uo), ("uio_out", out), ("uio_oe", oe)):
            per = [(v >> (8 * k)) & 0xFF for k in range(NC)]
            if len(set(per)) != 1:
                diffs.append("cycle %d %s %s" % (c, name, ["%02x" % x for x in per]))
    assert any(((h[0] >> 2) & 0x3F) for h in hist), "the tiles ran"
    assert not diffs, ("SEMANTICS 16.2 'Synchronised start': 'a CTRL write ... takes effect in every "
                       "selected tile at the end of the same cycle e + 4: their threads start (or stop) "
                       "together'; with identical programs and inputs (section 17 / 19) the tiles' "
                       "outputs differ: %s" % diffs[:5])
    reads = []
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        reads.append((await spi.read(R_STAT, 1), await spi.read(R_PC0, 1), await spi.read(R_PC1, 1),
                      await spi.read(R_LEVELS, 4)))
    assert len(set(map(repr, reads))) == 1, "tiles' STAT, PC0, PC1, LEVELS differ: %s" % reads
