# SPDX-License-Identifier: Apache-2.0
"""Crossbar v2 (SEMANTICS 18, D-071 stage 2, D-073, D-075) through the pads.

Directed tests, one rule each, plus two lockstep tests against the Keyer-N
model (keyersim_n, which implements 0.8):

  registers   PASS (0x74) and LOOP (0x75) read back as written, every bit,
              14 and 5 bytes then 0, bytes past the end ignored; MCID is
              [N, 2, 0]; reset returns both to 0 (and the pads to section
              16: tb.v's frozen-design comparison runs again after it).
  latency     a passed-through pin shows its source pad exactly two cycles
              late (18.1, 18.2): every output pin (uio 0-7, uo 2-7) from
              every input pin 0-15 (SCK and MOSI toggled with CS_n high,
              CS_n toggled with SCK low), uio_oe = 1.
  owner       XOR with the exclusive owner's bit, cycle by cycle, while the
              owner's firmware toggles its outputs; the owner's uio_oe_k is
              ignored; XOR clear ignores the owner; another tile's bit never
              shows; an unowned pin passes its source unchanged; a shared
              pin (uio and uo) ignores PASS and stays 16.3's wired-AND.
  loop        every tile's ui[3 + j] is uo[q] of the same cycle for every j
              and q (MISO toggled by a host read, IRQ by IRQEN, uo 2-7 by
              pass-through), ui[0..2] never looped, the pad otherwise.
  lockstep    fw/uart.s on tile 0 (TX uio0), uio0 passed to uo3 with XOR,
              fw/bitflip.s on tile 1 flips one data bit, LOOP feeds uo3 to
              ui3 (tile 0's RX): no external wire. Then random OWN, PASS and
              LOOP under firmware that drives every output and reads every
              input. Both compare every pad, every tile's ui_in and every
              tile's state with the model every cycle (test_keyer_n.LockstepN).

At gate level (and with KEYER_PADS_ONLY=1) nothing inside the top is
read: the two lockstep tests compare every pad with the model every cycle
(keyer_tb.PadLockstep), and the owner test takes the tiles' output bits
from the model, which a PadLockstep runs beside it on the same pads, so
its rules are checked on the DUT's pads against the model's tile outputs.
The loop test reads every tile's ui_in while the tiles are idle; no pad
shows a tile's input then, so it runs on the RTL only (LOOP at the pads:
the bit-flip and random lockstep tests). The three that use tile 1 are
skipped in a one-tile build (make NCORES=1).
"""
import os
import random
import sys

import cocotb
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import keyerasm  # noqa: E402
import protomodels as pm  # noqa: E402
from keyer_tb import (PADS_ONLY, PadLockstep, Pads, SpiMaster, clock, ival, reset,  # noqa: E402
                      R_INBOX0, R_IRQEN, R_PINMODE)
from test_keyer_n import LockstepN, with_host  # noqa: E402

N = int(os.environ.get("KEYER_NCORES", "2"))
FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")
R_CORESEL, R_OWN, R_MCID, R_PASS, R_LOOP = 0x70, 0x72, 0x73, 0x74, 0x75
ALL = (1 << N) - 1
# OWN/PASS byte i is firmware pin PIN[i]: uio 0-7, then uo 2-7 (pins 18-23)
PIN = list(range(8)) + list(range(18, 24))


def pb(src, xor=False, en=True):
    """A PASS byte (18.2)."""
    return (0x80 if en else 0) | (0x40 if xor else 0) | src


def lb(q, en=True):
    """A LOOP byte (18.3)."""
    return (0x80 if en else 0) | q


async def start(dut, seed):
    clock(dut)
    if hasattr(dut, "compat_on"):        # the host addresses the front end
        dut.compat_on.value = 0
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4), random.Random(seed)


def tile(dut, k):
    return getattr(dut.user_project, "tile%d" % k).u_tile


def words(src, symbols=None):
    w, s, _ = keyerasm.assemble(src, symbols=symbols)
    lst = keyerasm.to_list(w)
    return lst[:max(w) + 1], s


async def window(dut, n, drive=None, probes=()):
    """n cycles. drive(c) sets the pads of cycle c just after its rising
    edge; each row is what the pads (and the named probes) show during
    that cycle."""
    rows = []
    for c in range(n):
        await RisingEdge(dut.clk)
        if drive is not None:
            drive(c)
        await ReadOnly()
        row = dict(ui=ival(dut.ui_in), uio=ival(dut.uio_in), uo=ival(dut.uo_out),
                   out=ival(dut.uio_out), oe=ival(dut.uio_oe))
        for name, sig in probes:
            row[name] = sig() if callable(sig) else ival(sig)
        rows.append(row)
    await RisingEdge(dut.clk)
    return rows


def pad(row, s):
    """Input pin s (0-15) on the pads: uio_in, then ui_in."""
    return (row["uio"] >> s) & 1 if s < 8 else (row["ui"] >> (s - 8)) & 1


def outpin(row, i):
    """(driven level, output enable) of OWN/PASS byte i's pin."""
    p = PIN[i]
    if p < 8:
        return (row["out"] >> p) & 1, (row["oe"] >> p) & 1
    return (row["uo"] >> (p - 16)) & 1, 1


def check_latency(rows, i, src, lo=2):
    """Pin i shows input pin src exactly two cycles late; True if the
    window tells latency 2 from 1 and 3."""
    tells1 = tells3 = False
    for c in range(max(lo, 3), len(rows)):
        v, oe = outpin(rows[c], i)
        want = pad(rows[c - 2], src)
        assert oe == 1, (i, src, c, "uio_oe")
        assert v == want, "cycle %d: pin %d from %d: %d, pad two cycles earlier %d" % (c, PIN[i], src, v, want)
        tells1 |= want != pad(rows[c - 1], src)
        tells3 |= want != pad(rows[c - 3], src)
    return tells1 and tells3


# ------------------------------------------------------------------ registers

@cocotb.test()
async def test_x2_registers_read_back_and_reset(dut):
    """MCID [N, 2, 0]; PASS and LOOP 0 after reset; every bit stored and read
    back (unused bits too), bytes past 14 / 5 ignored and read 0, a short
    write changes only its bytes; 0x76 reads 0; reset clears both."""
    pads, spi, rnd = await start(dut, 1)
    assert await spi.read(R_MCID, 3) == [N, 2, 0]
    assert await spi.read(R_PASS, 16) == [0] * 16
    assert await spi.read(R_LOOP, 7) == [0] * 7
    # every value of the unused bits, enables clear so the pads stay put
    pv = [rnd.randrange(0x80) for _ in range(14)]
    pv[0], pv[1] = 0x7F, 0x30
    lv = [0x7F, 0x78, 0x07, rnd.randrange(0x80), rnd.randrange(0x80)]
    await spi.write(R_PASS, pv + [0xFF, 0xAA])               # bytes 14, 15 ignored
    await spi.write(R_LOOP, lv + [0xFF, 0x55])               # bytes 5, 6 ignored
    assert await spi.read(R_PASS, 17) == pv + [0, 0, 0]
    assert await spi.read(R_LOOP, 8) == lv + [0, 0, 0]
    await spi.write(R_PASS, [0x11, 0x22, 0x33])
    assert await spi.read(R_PASS, 14) == [0x11, 0x22, 0x33] + pv[3:]
    await spi.write(R_LOOP, [0x01])
    assert await spi.read(R_LOOP, 5) == [0x01] + lv[1:]
    assert await spi.read(0x76, 3) == [0, 0, 0]
    # enabled values read back too (the pads change; nothing drives them here)
    pe = [0x80 | (i + 3) % 16 | (0x40 if i % 3 == 0 else 0) | (0x30 if i % 2 else 0) for i in range(14)]
    le = [0xF8 | j for j in range(5)]
    await spi.write(R_PASS, pe)
    await spi.write(R_LOOP, le)
    assert await spi.read(R_PASS, 15) == pe + [0]
    assert await spi.read(R_LOOP, 6) == le + [0]
    assert await spi.read(R_MCID, 3) == [N, 2, 0]
    await reset(dut, pads)
    if hasattr(dut, "compat_on"):        # section 16 again: tb.v compares with the frozen design
        dut.compat_on.value = 1
    assert await spi.read(R_PASS, 15) == [0] * 15     # a read of 0 is section 16's too
    assert await spi.read(R_LOOP, 6) == [0] * 6
    rows = await window(dut, 50, lambda c: pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256)))
    for r in rows:                       # tile 0 idle: every uio released, uo[7:0] 0
        assert (r["oe"], r["out"], r["uo"]) == (0, 0, 0), r


# ------------------------------------------------------------------ latency

@cocotb.test()
async def test_x2_pass_latency_two_every_pin_every_source(dut):
    """18.1, 18.2: every output pin passed through from every input pin 0-15
    shows the source pad exactly two cycles later (random levels tell 2
    from 1 and 3), with uio_oe = 1. Tiles idle (no owner bit: XOR set or not
    changes nothing)."""
    pads, spi, rnd = await start(dut, 2)
    pairs = set()

    def drive_ui(c):                    # ui[3..7] and SCK/MOSI (CS_n high) random, uio random
        pads.set_spi(rnd.randrange(2), rnd.randrange(2), 1)
        pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256))

    hold = [0, 1]

    def drive_cs(c):                    # CS_n held 4 to 7 cycles at a level, SCK low (10.1)
        if hold[0] == 0:
            hold[0], hold[1] = rnd.randrange(4, 8), hold[1] ^ 1
        hold[0] -= 1
        pads.set_spi(0, 0, hold[1])
        pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256))

    # sources 8-15 (ui): byte i takes 8 + (i + r) % 8, every pin at once
    for r in range(8):
        cfg = [pb(8 + (i + r) % 8, xor=bool(r & 1)) for i in range(14)]
        await spi.write(R_PASS, cfg)
        for drive in (drive_ui, drive_cs):
            rows = await window(dut, 40, drive)
            for i in range(14):           # a source held constant passes too, but tells nothing
                if check_latency(rows, i, cfg[i] & 15):
                    pairs.add((i, cfg[i] & 15))
        pads.set_spi(0, 0, 1)
        await ClockCycles(dut.clk, 8)
    # sources 0-7 (uio pads, released and driven from outside): half the uio
    # pins pass from the other half, the uo pins from any uio pin
    for r in range(8):
        lo = r < 4
        cfg = [0] * 14
        for p in range(8):
            if (p < 4) == lo:
                cfg[p] = pb((p + r) % 4 + (4 if lo else 0))
        for i in range(8, 14):            # uo pins: from a released uio pin
            cfg[i] = pb((i + r) % 4 + (4 if lo else 0))
        await spi.write(R_PASS, cfg)
        rows = await window(dut, 40, lambda c: pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256)))
        for i in range(14):
            if cfg[i]:
                s = cfg[i] & 15
                if check_latency(rows, i, s) and not (cfg[s] & 0x80):
                    pairs.add((i, s))
            else:                          # not passed through: released (tile 0 idle)
                assert all(outpin(row, i) == (0, 0) for row in rows), i
    want = {(i, s) for i in range(14) for s in range(8, 16)}
    want |= {(i, s) for i in range(8, 14) for s in range(8)}       # uo pins from uio pins
    want |= {(p, s) for p in range(8) for s in range(8) if (p < 4) != (s < 4)}
    assert want <= pairs, sorted(want - pairs)


# ------------------------------------------------------------------ owner, XOR, shared, unowned

TOGGLE = """
        oen   uio1
        oen   uio7
        ldi   r1, SEED
    l:  addi  r1, STEP
        outb  r1
        outr  uo2, r1
        outr  uo3, r1
        outr  uo6, r1
        nop
        outr  uo7, r1
        outr  uo4, r1
        jmp   l
"""


@cocotb.test(skip=N < 2)
async def test_x2_xor_owner_shared_unowned(dut):
    """18.2 cycle by cycle while tiles 0 and 1 toggle every output: an
    exclusive pin with XOR shows xs[src] XOR its owner's bit and uio_oe = 1
    although the owner never sets it (uio2..6 have uio_oe_k = 0); XOR clear
    shows xs[src]; another tile's bit never shows; an unowned pin shows
    xs[src]; a shared pin (uio7, uo6) ignores PASS: 16.3's wired-AND."""
    pads, spi, rnd = await start(dut, 3)
    if PADS_ONLY:
        # the model on the same pads from cycle 0, every pad compared every
        # cycle; snap[c] = each tile's (uo_out, uio_out, uio_oe) during c
        lsp, snap = PadLockstep(dut, pads), {}
        lsp.on_cycle.append(lambda l: snap.__setitem__(
            l.cycle, [(t.uo_out, t.uio_out, t.uio_oe) for t in l.model.tiles]))
        cocotb.start_soon(lsp.run(10 ** 9))
    for k, (seed, step) in enumerate(((0x00, 1), (0x5A, 3))):
        await spi.write(R_CORESEL, [1 << k])
        w, _ = words(TOGGLE, {"SEED": seed, "STEP": step})
        await spi.load_program(w)
    await spi.write(R_CORESEL, [0b11])
    await spi.run(0b01)
    await spi.write(R_CORESEL, [0b01])
    # owners: uio0..3 tile 0, uio4 tile 1, uio5 unowned, uio6 tile 0, uio7 shared;
    # uo2 tile 0, uo3 tile 0, uo4 tile 1, uo5 unowned, uo6 shared, uo7 tile 0
    own = [1, 1, 1, 1, 2, 0, 1, 3, 1, 1, 2, 0, 3, 1]
    xor = [1, 1, 0, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1]
    src = [11, 12, 13, 14, 15, 8 + 3, 4 + 8, 11, 12, 13, 14, 15, 11, 12]
    cfg = [pb(src[i], xor=bool(xor[i])) for i in range(14)]
    await spi.write(R_OWN, own)
    await spi.write(R_PASS, cfg)
    probes = []
    for k in (0, 1):
        if PADS_ONLY:                             # the model's tile k, as it is during the cycle
            probes += [("uo%d" % k, lambda k=k: snap[lsp.cycle][k][0]),
                       ("out%d" % k, lambda k=k: snap[lsp.cycle][k][1]),
                       ("oe%d" % k, lambda k=k: snap[lsp.cycle][k][2])]
        else:
            t = tile(dut, k)
            probes += [("uo%d" % k, t.uo_out), ("out%d" % k, t.uio_out), ("oe%d" % k, t.uio_oe)]
    rows = await window(dut, 300, lambda c: pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256)),
                        probes)
    flips = [0] * 14
    for c in range(3, len(rows)):
        r = rows[c]
        for i in range(14):
            p = PIN[i]
            v, oe = outpin(r, i)
            if p < 8:
                bits = [(r["out%d" % k] >> p) & 1 for k in (0, 1)]
                oes = [(r["oe%d" % k] >> p) & 1 for k in (0, 1)]
            else:
                bits = [(r["uo%d" % k] >> (p - 16)) & 1 for k in (0, 1)]
            if own[i] == 3:                       # shared: 16.3, PASS ignored
                if p < 8:
                    assert v == 0 and oe == int(any(o and not b for o, b in zip(oes, bits))), (c, p)
                else:
                    assert v == (bits[0] & bits[1]), (c, p)
                continue
            b = bits[own[i] - 1] if (own[i] and xor[i]) else 0
            assert oe == 1, (c, p)
            assert v == pad(rows[c - 2], src[i]) ^ b, (c, p, b)
            flips[i] += b
    for i in (0, 1, 8, 13):                       # tile 0's toggling bit was XORed in
        assert 0 < flips[i] < len(rows) - 3, (i, flips[i])
    assert all(((r["oe0"] >> 2) & 0x1F) == 0 for r in rows)   # tile 0 never enables uio2..6
    await spi.run(0)


# ------------------------------------------------------------------ loop

LOOP_REASON = ("reads every tile's ui_in while the tiles are idle: no pad shows a tile's input "
               "(LOOP at the pads: test_x2_uart_bitflip_loop_lockstep, test_x2_random_lockstep)")


def rtl_only(f):
    t = cocotb.test(skip=PADS_ONLY)(f)
    if hasattr(cocotb, "skipif"):
        t = cocotb.skipif(PADS_ONLY, reason=LOOP_REASON)(t)
    return t


@rtl_only
async def test_x2_loop_every_j_and_q(dut):
    """18.3: with loop[j] enabled every tile's ui[3 + j] is uo[q] of the same
    cycle, for every j = 0..4 and q = 0..7; ui[0..2] always the pads (CS_n
    gated by sel, 16.1); disabled, the pad. uo[0] (MISO) toggles during a
    host read of PASS, uo[1] (IRQ) by IRQEN, uo[2..7] are passed through
    from the uio pads."""
    pads, spi, rnd = await start(dut, 4)
    pv = [0x35, 0x0C, 0x3A, 0x05, 0x2B, 0x16, 0x39, 0x0E] + [pb(i) for i in range(6)]
    await spi.write(R_PASS, pv)               # uo2..7 from uio0..5; uio pins not passed
    probes = [("ui%d" % k, tile(dut, k).ui_in) for k in range(N)] + [("sel", dut.user_project.sel)]
    seen = set()
    for r in range(9):
        loop = [lb((j + r) % 8, en=r < 8) for j in range(5)]
        await spi.write(R_LOOP, loop)

        async def host():
            await spi.write(R_IRQEN, [0x10])   # tile 0: inbox 0 empty, IRQ high
            got = await spi.read(R_PASS, 14)
            await spi.write(R_IRQEN, [0x00])
            return got

        task = cocotb.start_soon(host())
        rows = []
        while not task.done():
            rows += await window(dut, 50, lambda c: pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256)),
                                 probes)
        assert task.result() == pv
        for row in rows:
            for k in range(N):
                ui = row["ui%d" % k]
                cs = ((row["ui"] >> 2) | ~(row["sel"] >> k)) & 1
                assert ui & 7 == (row["ui"] & 3) | (cs << 2), (r, k, row)
                for j in range(5):
                    got = (ui >> (3 + j)) & 1
                    if loop[j] & 0x80:
                        q = loop[j] & 7
                        assert got == (row["uo"] >> q) & 1, (r, k, j, q)
                        seen.add((j, q, got))
                    else:
                        assert got == (row["ui"] >> (3 + j)) & 1, (r, k, j)
    assert {(j, q) for j, q, _ in seen} == {(j, q) for j in range(5) for q in range(8)}
    assert {(q, v) for _, q, v in seen} == {(q, v) for q in range(8) for v in (0, 1)}, "a uo pin never toggled"


# ------------------------------------------------------------------ lockstep

@cocotb.test(skip=N < 2)
async def test_x2_uart_bitflip_loop_lockstep(dut):
    """D-071 stage 2 (d) on the RTL, in lockstep with the model every cycle:
    fw/uart.s on tile 0 sends on uio0 (open-drain); PASS passes uio0 to uo3
    with XOR; tile 1 alone owns uo3 and runs fw/bitflip.s, which flips data
    bit 5 of the second frame; LOOP feeds uo3 to ui3, tile 0's RX, whose
    pad is held at 0. Tile 0 receives its own stream with that bit flipped,
    and uo3 = xs[uio0] XOR tile 1's uo3 in every cycle."""
    clock(dut)
    if hasattr(dut, "compat_on"):
        dut.compat_on.value = 0
    pads = Pads(dut)
    pads.set_fw_inputs(0x00, 0xFF)            # ui3 pad low: only the loop can carry the line
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    P, frames, bit = 64, 1, 5
    data = [0x55, 0xA3, 0x0F]
    with open(os.path.join(FW, "uart.s")) as f:
        uw, us = words(f.read(), {"BAUD_DIV": P, "TX": 0, "CLK_HZ": 50_000_000})
    with open(os.path.join(FW, "bitflip.s")) as f:
        bw, _ = words(f.read(), {"BAUD_DIV": P, "CLK_HZ": 50_000_000})
    dec_src, dec_out = pm.UartDecoder(0, P), pm.UartDecoder(19, P)
    trace = []

    def watch(l):
        dec_src.on_cycle(l.model)
        dec_out.on_cycle(l.model)
        trace.append((l.model.pad() >> 0 & 1, l.model.pad() >> 19 & 1, l.model.tiles[1].uo_out >> 3 & 1,
                      l.model.fe.pass_[19] >> 7))
    lsn.on_cycle.append(watch)

    async def host():
        await spi.write(R_CORESEL, [0b01])
        await spi.load_program(uw)
        await spi.write(R_PINMODE, [0x01])        # TX open-drain: high is the pull-up
        await spi.set_pc(1, us["rx_init"])
        await spi.write(R_INBOX0, data)
        await spi.write(R_CORESEL, [0b10])
        await spi.load_program(bw)
        await spi.write(R_INBOX0, [frames, bit])
        await spi.write(R_OWN, [1] * 9 + [2] + [1] * 4)   # uo3 (byte 9) to tile 1 alone
        await spi.write(R_PASS, [0] * 9 + [pb(0, xor=True)])
        await spi.write(R_LOOP, [lb(3)])          # ui3 <- uo3
        assert await spi.read(R_LOOP, 2) == [0x83, 0]
        await spi.run(0b01)                       # tile 1
        await spi.write(R_CORESEL, [0b01])
        await spi.run(0b11)                       # tile 0, both threads
        await ClockCycles(dut.clk, P * 11 * (len(data) + 1))
        return await spi.drain_outbox(1)

    got = await with_host(lsn, host())
    want = list(data)
    want[frames] ^= 1 << bit
    assert dec_src.bytes == data and not dec_src.errors, (dec_src.bytes, dec_src.errors)
    assert dec_out.bytes == want and not dec_out.errors, (dec_out.bytes, dec_out.errors)
    assert got == want, got
    on = [c for c in range(2, len(trace)) if trace[c][3]]    # from the cycle PASS is enabled
    assert len(on) > P * 11 * len(data), len(on)
    for c in on:
        assert trace[c][1] == trace[c - 2][0] ^ trace[c][2], c
    assert sum(t[2] for t in trace) == P, "tile 1 drove uo3 high for one bit's period"


RANDOM_FW = """
        oen   uio1
        oen   uio5
        oen   uio6
        ldi   r1, SEED
    l:  addi  r1, STEP
        outb  r1
        outr  uo2, r1
        inw   r2
        xor   r1, r2
        outr  uo5, r2
        outr  uo7, r1
        outr  uo3, r2
        outoe r2
        outr  uo4, r1
        outr  uo6, r2
        jmp   l
"""


@cocotb.test()
async def test_x2_random_lockstep(dut):
    """Random OWN, PASS and LOOP (enables, XOR, sources, q, unused bits)
    written while every tile runs firmware that drives every output and
    folds every input (INW, looped pins included) into what it drives;
    random pads. The model and the RTL agree on every pad, every tile's
    ui_in, PASS, LOOP and every tile's state in every cycle."""
    pads, spi, rnd = await start(dut, 5)
    lsn = LockstepN(dut, pads)
    lsn.on_cycle.append(lambda l: pads.set_fw_inputs(rnd.randrange(256), rnd.randrange(256)))
    stats = dict(thru=0, loop=0)

    def count(l):
        stats["thru"] += sum(1 for p in l.model.fe.pass_ if p & 0x80)
        stats["loop"] += sum(1 for v in l.model.fe.loop if v & 0x80)
    lsn.on_cycle.append(count)

    async def host():
        for k in range(N):
            await spi.write(R_CORESEL, [1 << k])
            w, _ = words(RANDOM_FW, {"SEED": rnd.randrange(256), "STEP": 1 + 2 * rnd.randrange(60)})
            await spi.load_program(w)
            await spi.write(R_PINMODE, [rnd.randrange(256) & 0x9C])   # some pins open-drain
        await spi.write(R_CORESEL, [ALL])
        await spi.run(0b01)
        for _ in range(6):
            own = [rnd.choice([0, 1 << rnd.randrange(N), rnd.randrange(1 << N)]) for _ in range(14)]
            pas = [rnd.randrange(256) for _ in range(14)]
            loop = [rnd.randrange(256) for _ in range(5)]
            await spi.write(R_OWN, own)
            await spi.write(R_PASS, pas)
            await spi.write(R_LOOP, loop)
            assert await spi.read(R_PASS, 14) == pas
            assert await spi.read(R_LOOP, 5) == loop
            await ClockCycles(dut.clk, 300)
        await spi.run(0)

    await with_host(lsn, host(), extra=20)
    assert stats["thru"] > 0 and stats["loop"] > 0, stats
    for k in range(N):
        assert lsn.ls[k].retired > 1000, (k, lsn.ls[k].retired)
