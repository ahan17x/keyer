# SPDX-License-Identifier: Apache-2.0
"""Red team 01: open-drain pads on the hybrid chip (NCORES = 3, MEM512 = 1).

Properties checked every cycle, from SEMANTICS only:
  5.3   "Invariant: uio_out & od_mask == 0 at all times, so an open-drain
        pin is never driven high" -- for every tile, 512-word and keyer-s0.
  16.3  the uio crossbar table (unowned 0/0; exclusive = the owner's drive;
        shared: oe = OR(oe_k & ~out_k), out 0) and "a shared pin is never
        driven high".
  18.2  a passed-through pin (pass bit 7, fewer than two owners) is driven
        with uio_oe = 1, uio_out = xs[src] ^ b.
  derived: a pin that is not passed through and whose exclusive owner has it
        in open-drain mode is never driven high at the pad.

Stimulus: all three tiles run firmware that interleaves SET / CLR / OEN /
OD / PP / OUTB / OUTOE / OUTR on uio pins from both threads (tiles 1, 2)
or one thread plus the replay engine on groups 0 and 1 (tile 0); the host
meanwhile writes PINMODE to random tile sets, OWN and PASS at random, and
restarts the replay, all within SEMANTICS 10.1's host rules.
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset, R_PINMODE, R_PC1
from keyerasm import assemble

R_CORESEL, R_OWN, R_PASS = 0x70, 0x72, 0x74
NC = 3

FW = """
start:  ldi   r1, SEED
loop:   shr   r1
        bcc   s1
        xori  r1, 0xB8
s1:     outb  r1
        od    3
        set   3
        clr   3
        outoe r1
        pp    3
        oen   3
        set   3
        od    5
        outr  5, r1
        pp    5
        oen   5
        set   5
        outb  r1
        od    0
        clr   0
        set   0
        swap  r1
        outoe r1
        swap  r1
        pp    0
        wrc   0
        od    6
        outb  r1
        pp    6
        jmp   loop
t1:     ldi   r4, SEED2
l1:     shr   r4
        bcc   s2
        xori  r4, 0x8E
s2:     od    1
        outb  r4
        oen   1
        pp    1
        set   1
        od    7
        clr   7
        outoe r4
        set   7
        pp    7
        oen   7
        outr  2, r4
        od    2
        outb  r4
        pp    2
        jmp   l1
"""


def words_for(seed, seed2):
    w, sym, _ = assemble(FW, symbols={"SEED": seed, "SEED2": seed2})
    n = max(w) + 1
    return [w.get(a, 0) for a in range(n)], sym["t1"]


def popcount(x):
    return bin(x).count("1")


def iv(sig):
    return int(sig.value)


@cocotb.test()
async def test_redteam_01_open_drain_pads(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    top = dut.user_project
    tiles = [getattr(top, "tile%d" % k).u_tile for k in range(NC)]
    rng = random.Random(0x0D0D)

    # replay entries for tile 0: every cycle a new 4-bit pattern
    entries = [((1 if i else 0) << 4) | rng.randrange(16) for i in range(40)]
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        prog, t1 = words_for(0x5A + 17 * k, 0xC3 ^ (29 * k))
        await spi.load_program(prog)
        if k == 0:
            await spi.write_entries(200, entries)
            await spi.rep_config(0, 0xF, 200, len(entries))
            await spi.run(1)           # one thread: every other cycle free for replay (14.1)
        else:
            await spi.set_pc(1, t1)
            await spi.run(3)

    xs_hist = [0, 0, 0]               # pad(c-2) for pins 0-15, by hand (18.1)
    errors = []
    checked = [0]
    od_high_seen = [0]

    async def monitor():
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            if not int(dut.rst_n.value):
                continue
            out_t = iv(top.uio_out_t)
            oe_t = iv(top.uio_oe_t)
            own = iv(top.own)
            pas = iv(getattr(top, "pass"))
            pad_oe = iv(dut.uio_oe)
            pad_out = iv(dut.uio_out)
            ods = []
            for k in range(NC):
                o = (out_t >> (8 * k)) & 0xFF
                od = iv(tiles[k].u_pins.od_mask)
                ods.append(od)
                if o & od:
                    errors.append("cycle %d: tile %d uio_out %02x & od_mask %02x != 0 "
                                  "(SEMANTICS 5.3: 'uio_out & od_mask == 0 at all times')"
                                  % (checked[0], k, o, od))
            xs = iv(top.u_xbar.xs)
            for p in range(8):
                O = (own >> (p * NC)) & ((1 << NC) - 1)
                pb = (pas >> (8 * p)) & 0xFF
                multi = popcount(O) >= 2
                oe_k = [(oe_t >> (8 * k + p)) & 1 for k in range(NC)]
                out_k = [(out_t >> (8 * k + p)) & 1 for k in range(NC)]
                thru = (pb >> 7) & 1 and not multi
                if thru:
                    b = 0
                    if popcount(O) == 1 and (pb >> 6) & 1:
                        b = out_k[O.bit_length() - 1]
                    exp_oe, exp_out = 1, ((xs >> (pb & 15)) & 1) ^ b
                elif O == 0:
                    exp_oe, exp_out = 0, 0
                elif not multi:
                    k = O.bit_length() - 1
                    exp_oe, exp_out = oe_k[k], out_k[k]
                    if (ods[k] >> p) & 1 and exp_oe and exp_out:
                        od_high_seen[0] += 1
                else:
                    exp_oe = int(any(oe_k[k] and not out_k[k] for k in range(NC) if (O >> k) & 1))
                    exp_out = 0
                got_oe, got_out = (pad_oe >> p) & 1, (pad_out >> p) & 1
                if (got_oe, got_out) != (exp_oe, exp_out):
                    errors.append("cycle %d pin %d own %d pass %02x: pad oe/out %d/%d, "
                                  "SEMANTICS 16.3/18.2 gives %d/%d"
                                  % (checked[0], p, O, pb, got_oe, got_out, exp_oe, exp_out))
                if multi and got_oe and got_out:
                    errors.append("cycle %d: shared pin %d driven high (SEMANTICS 16.3: "
                                  "'a shared pin is never driven high')" % (checked[0], p))
                if not thru and popcount(O) == 1:
                    k = O.bit_length() - 1
                    if (ods[k] >> p) & 1 and got_oe and got_out:
                        errors.append("cycle %d: pin %d open-drain in its owner tile %d "
                                      "yet driven high" % (checked[0], p, k))
            checked[0] += 1

    cocotb.start_soon(monitor())

    for it in range(60):
        what = rng.randrange(5)
        if what == 0:
            await spi.write(R_CORESEL, [rng.randrange(1, 8)])
            await spi.write(R_PINMODE, [rng.randrange(256)])
        elif what == 1:
            await spi.write(R_OWN, [rng.randrange(8) for _ in range(8)])
        elif what == 2:
            # pass-through on a few pins, sources among uio and ui
            await spi.write(R_PASS, [(0x80 if rng.random() < 0.3 else 0) |
                                     (0x40 if rng.random() < 0.5 else 0) | rng.randrange(16)
                                     for _ in range(8)])
        elif what == 3:
            await spi.write(R_CORESEL, [1])
            await spi.cr_ctrl(0x04)        # replay START on tile 0
        else:
            pads.set_fw_inputs(rng.randrange(256), rng.randrange(256))
            await ClockCycles(dut.clk, rng.randrange(1, 40))
        assert not errors, errors[:5]
    await ClockCycles(dut.clk, 50)
    assert not errors, errors[:5]
    dut._log.info("checked %d cycles; exclusive open-drain pins seen: %d high (must be 0)",
                  checked[0], od_high_seen[0])
    assert od_high_seen[0] == 0


@cocotb.test()
async def test_redteam_01_host_pin_write_timing(dut):
    """PINMODE (10.3, 5.3), OWN (16.2) and PASS (18) each change the pad in
    cycle e + 5, e the cycle of the pad's eighth rising SCK edge of the data
    byte (10.2: 'registered at the end of e + 4, so it is observable from
    cycle e + 5'; 16.2: 'at the end of e + 4 of that byte')."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    prog, _ = (lambda w: ([w[0].get(a, 0) for a in range(max(w[0]) + 1)], None))(
        assemble("oen 0\nset 0\noen 1\nset 1\nhalt\n"))
    await spi.load_program(prog)
    await spi.run(1)
    await ClockCycles(dut.clk, 20)
    assert iv(dut.uio_oe) & 3 == 3 and iv(dut.uio_out) & 3 == 3

    cyc = [0]
    rises = []
    changes = []

    async def mon():
        prev_sck, prev_oe = 0, iv(dut.uio_oe)
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cyc[0] += 1
            sck = iv(dut.ui_in) & 1
            oe = iv(dut.uio_oe)
            if sck and not prev_sck:
                rises.append(cyc[0])
            if oe != prev_oe:
                changes.append((cyc[0], prev_oe, oe))
            prev_sck, prev_oe = sck, oe

    cocotb.start_soon(mon())

    async def one(reg, data, pin, byte=0):
        rises.clear()
        changes.clear()
        await spi.write(reg, data)
        await ClockCycles(dut.clk, 10)
        e = rises[8 * (byte + 2) - 1]        # 8th rising edge of data byte `byte`
        ch = [c for c in changes if (c[1] ^ c[2]) >> pin & 1]
        assert ch and ch[0][0] == e + 5, (hex(reg), e, ch)

    await one(R_PINMODE, [0x01], 0)          # pin 0 released by PINMODE
    await one(R_OWN, [0x01, 0x00], 1, byte=1)   # pin 1 unowned: OWN data byte 1
    await one(R_PASS, [0x00, 0x00, 0x80 | 11], 2, byte=2)   # pin 2 passed through from ui[3]
