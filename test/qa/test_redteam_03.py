# SPDX-License-Identifier: Apache-2.0
"""Red team 03: the crossbar's ownership, CORESEL and LOOP on the hybrid chip
(NCORES = 3, MEM512 = 1). Written from docs/SEMANTICS.md, docs/isa.md and
src/ only.

test_redteam_03_unselected_tile_reads_cs_pad (passes against SEMANTICS
  0.12.2, which settled S3 as the RTL does (D-097); it failed against 0.12, the text below; tree of
2026-12-21): SEMANTICS 16.1 says, first, that tile k's CS_n input ui[2] is
"cs_k = CS_n | ~sel[k]", and then "So every tile reads the actual pad level
of the bidirectional pins 0-7 and the input pins 8-15, with the timing of
section 5.2." The two disagree for pin 10 (ui[2], CS_n) in a tile that is
not selected: the RTL (keyer_xbar.v, ui_t) follows the first sentence, so a
tile that is not selected reads pin 10 as 1 for ever while the pad is low.
Firmware in tile 0 (512 words) and tile 1 (keyer-s0) copies pin 10 to a uo
pin it owns (RDC 10, WRC 18/19) during a transaction addressed to tile 2;
the crossbar's own pass-through of pin 10 (18.2, src 10) on uo[6] shows the
pad as the chip sees it. A SCK copy (RDC 8) on uo[4]/uo[5] shows the two
tiles run and read the host bus.

Passing tests (probes):
test_redteam_03_loop_and_coresel_timing: LOOP byte j changes the tiles'
  ui[3 + j] in cycle e + 5 (16.2/18: "at the end of e + 4"), with the
  crossbar's uo[q] of the same cycle (18.3); CORESEL copies the written
  value into sel at the end of the cycle that acts on CS_n high (pad rise
  r, sel new from r + 3), and every tile's cs_k is constant while CS_n is
  low (16.2: "cs_k never changes while CS_n is low"); a multi-byte OWN
  write lands byte i at e_i + 5 for i = 0..13, byte 14 on is ignored.
test_redteam_03_own_moves_while_driving: ownership of a uio pin moves
  between a push-pull tile driving 1, an open-drain tile pulling low, a
  shared set and no owner, every cycle checked against the 16.3 table, and
  the non-owner tiles read the pad (16.1) with two cycles of latency.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset
from keyerasm import assemble

R_CORESEL, R_OWN, R_PASS, R_LOOP = 0x70, 0x72, 0x74, 0x75
R_ID = 0x0F
NC = 3


def iv(sig):
    return int(sig.value)


def prog(src, **sym):
    w, s, _ = assemble(src, symbols=sym)
    return [w.get(a, 0) for a in range(max(w) + 1)], s


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def wave(cmd, data, half=4, gap=4):
    """Per-cycle pad values (sck, mosi, csn) of one transaction within
    SEMANTICS 10.1, with event tags: ('rise', byte, bit) on the cycle SCK
    rises (byte 0 = command), 'csfall', 'csrise'."""
    seq = [(0, 0, 0, "csfall")] + [(0, 0, 0, None)] * (half - 1)
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            seq += [(0, m, 0, None)] * half
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, None)] * half                  # SCK low before CS_n rises (D-047)
    seq += [(0, 0, 1, "csrise")] + [(0, 0, 1, None)] * (gap - 1)
    return seq


async def txn(dut, pads, cmd, data, probe, half=4, gap=4):
    """Drive one transaction cycle by cycle. Returns (events, samples):
    events maps tag -> cycle index, samples[c] = probe() during cycle c."""
    ev, samples = {}, []
    for c, (sck, mosi, csn, tag) in enumerate(wave(cmd, data, half, gap)):
        await RisingEdge(dut.clk)
        pads.set_spi(sck, mosi, csn)
        await ReadOnly()
        if tag is not None:
            ev[tag] = c
        samples.append(probe())
    # a few more cycles after the gap, CS_n high
    for _ in range(8):
        await RisingEdge(dut.clk)
        await ReadOnly()
        samples.append(probe())
    await RisingEdge(dut.clk)
    return ev, samples


def first_change(samples, f, start=0):
    v0 = f(samples[start])
    for c in range(start + 1, len(samples)):
        if f(samples[c]) != v0:
            return c
    return None


@cocotb.test()
async def test_redteam_03_unselected_tile_reads_cs_pad(dut):
    pads, spi = await start(dut)
    top = dut.user_project
    # tile 0: pin 10 -> pin 18 (uo[2]), SCK (pin 8) -> pin 20 (uo[4])
    # tile 1: pin 10 -> pin 19 (uo[3]), SCK (pin 8) -> pin 21 (uo[5])
    fw = "loop: rdc 10\n wrc CSOUT\n rdc 8\n wrc SCKOUT\n jmp loop\n"
    for k, (cs_out, sck_out) in enumerate(((18, 20), (19, 21))):
        await spi.write(R_CORESEL, [1 << k])
        words, _ = prog(fw, CSOUT=cs_out, SCKOUT=sck_out)
        await spi.load_program(words)
        await spi.set_pc(0, 0)
        await spi.run(1)
    await spi.write(R_CORESEL, [0x04])               # tile 2 only from here
    # OWN: uio 0-7 tile 0; pin 18 tile 0, 19 tile 1, 20 tile 0, 21 tile 1
    await spi.write(R_OWN, [1] * 8 + [1, 2, 1, 2])
    # PASS: pin 22 (uo[6], PASS byte 12) passes the pad of pin 10 (18.2)
    await spi.write(R_PASS, [0] * 12 + [0x80 | 10])
    await ClockCycles(dut.clk, 40)
    uo = iv(dut.uo_out)
    assert (uo >> 2) & 3 == 3 and (uo >> 6) & 1 == 1, \
        "CS_n high: pins 18, 19 and 22 must read 1 (uo_out %02x)" % uo
    assert iv(top.sel) == 4

    def probe():
        return (iv(dut.ui_in), iv(dut.uo_out), iv(top.ui_t))

    # a slow read of tile 2's ID, so the copy loops (10 cycles) see each level
    ev, s = await txn(dut, pads, R_ID, [0, 0, 0], probe, half=24, gap=8)
    low = range(ev["csfall"] + 12, ev["csrise"])     # CS_n low and settled
    pad_seen = [c for c in low if not (s[c][1] >> 6) & 1]
    assert len(pad_seen) == len(low), "the crossbar's pass-through of pin 10 (18.2) must show CS_n low"
    sck0 = {(s[c][1] >> 4) & 1 for c in low}
    sck1 = {(s[c][1] >> 5) & 1 for c in low}
    assert sck0 == {0, 1} and sck1 == {0, 1}, \
        "tiles 0 and 1 run and copy SCK (pin 8): the firmware is live"
    t0_cs = [(s[c][1] >> 2) & 1 for c in low]
    t1_cs = [(s[c][1] >> 3) & 1 for c in low]
    ui_t = s[ev["csfall"] + 12][2]
    msgs = []
    for k, seen in ((0, t0_cs), (1, t1_cs)):
        if 0 in seen:
            msgs.append(
                "tile %d (not selected, sel = 0b100) read pin 10 as 0 in %d of the %d cycles in "
                "which the CS_n pad was low (its ui[2] input: %d) -- SEMANTICS 16.1 (0.12.2, "
                "D-097): every tile reads the input pins 8-15 'except pin 10 (CS_n), which a tile "
                "reads as cs_k: 1 for ever in a tile that is not selected'"
                % (k, seen.count(0), len(low), (ui_t >> (8 * k + 2)) & 1))
    assert not msgs, " / ".join(msgs)


@cocotb.test()
async def test_redteam_03_loop_and_coresel_timing(dut):
    pads, spi = await start(dut)
    top = dut.user_project

    def probe():
        return (iv(top.ui_t), iv(top.sel), iv(top.own), iv(dut.uo_out), iv(dut.uio_oe),
                iv(dut.uio_out))

    # ---- LOOP: uo[2] passed through from ui[4] (pin 12), looped into ui[3] (j = 0)
    pads.set_fw_inputs(0x08, 0xFF)              # ui[3] pad = 1, ui[4] pad = 0
    await spi.write(R_PASS, [0] * 8 + [0x80 | 12])
    await ClockCycles(dut.clk, 10)
    assert iv(dut.uo_out) >> 2 & 1 == 0
    ev, s = await txn(dut, pads, 0x80 | R_LOOP, [0x80 | 2], probe)
    e = ev[("rise", 1, 7)]
    for k in range(NC):
        c = first_change(s, lambda x: (x[0] >> (8 * k + 3)) & 1)
        assert c == e + 5, ("SEMANTICS 18: LOOP 'data byte j (j = 0..4) sets loop[j] to the byte, "
                            "at the end of e + 4'; tile %d's ui[3] changed in cycle %s, e = %d"
                            % (k, c, e))
    # same-cycle: the tiles' ui[3] follows uo[2] combinationally (18.3)
    pads.set_fw_inputs(0x18, 0xFF)              # ui[4] -> 1: uo[2] 1 two cycles later
    for _ in range(6):
        await RisingEdge(dut.clk)
        await ReadOnly()
        u2 = iv(dut.uo_out) >> 2 & 1
        ut = iv(top.ui_t)
        for k in range(NC):
            assert (ut >> (8 * k + 3)) & 1 == u2, \
                "SEMANTICS 18.3: 'every tile receives as ui[3 + j] the crossbar's uo[q] output during the same cycle'"
    await RisingEdge(dut.clk)

    # ---- CORESEL: sel changes at the end of the cycle that acts on CS_n high
    ev, s = await txn(dut, pads, 0x80 | R_CORESEL, [0x06], probe)
    r = ev["csrise"]
    c = first_change(s, lambda x: x[1])
    assert c == r + 3 and s[c][1] == 6, \
        ("SEMANTICS 16.2: 'copied into sel at the end of the cycle in which the front end acts on "
         "CS_n high' (pad rise %d, sel changed in %s)" % (r, c))
    for k in range(NC):
        cs = {(x[0] >> (8 * k + 2)) & 1 for x in s[ev["csfall"]:r]}
        assert len(cs) == 1, "SEMANTICS 16.2: 'cs_k never changes while CS_n is low'"
    # next transaction: tiles 1 and 2 see CS_n low, tile 0 does not
    ev, s = await txn(dut, pads, 0x80 | R_CORESEL, [0x01], probe)
    mid = s[ev["csfall"] + 1][0]
    assert [(mid >> (8 * k + 2)) & 1 for k in range(NC)] == [1, 0, 0]

    # ---- OWN: 16 data bytes; byte i lands at e_i + 5; bytes 14, 15 ignored
    pads.set_fw_inputs(0x08, 0xFF)              # ui[3] = 1
    await spi.write(R_LOOP, [0])
    await spi.write(R_PASS, [0x80 | 11] * 14)   # every output passed through from ui[3] (= 1)
    await ClockCycles(dut.clk, 10)
    assert iv(dut.uio_oe) == 0xFF and iv(dut.uo_out) >> 2 == 0x3F
    data = [0x03] * 14 + [0x00, 0x00]           # shared: pass-through off (18.2)
    ev, s = await txn(dut, pads, 0x80 | R_OWN, data, probe)
    for i in range(14):
        e = ev[("rise", 1 + i, 7)]
        if i < 8:
            f = (lambda p: lambda x: (x[4] >> p) & 1)(i)       # uio_oe[i]: 1 -> 0 (tiles' oe 0)
        else:
            f = (lambda q: lambda x: (x[3] >> q) & 1)(i - 6)   # uo[i-6]: 1 -> AND of tiles' 0
        c = first_change(s, f)
        assert c == e + 5, ("SEMANTICS 16.2: OWN 'data byte i (i = 0..13) sets own[pin(i)] ... at "
                            "the end of e + 4 of that byte'; byte %d changed its pad in %s, e = %d"
                            % (i, c, e))
    own = iv(top.own)
    assert all((own >> (3 * i)) & 7 == 3 for i in range(14)), \
        "SEMANTICS 16.2: 'bytes from 14 on ignored'"
    rb = await spi.read(R_OWN, 16)
    assert rb == [3] * 14 + [0, 0], "SEMANTICS 16.2: OWN read 'own[pin(i)] for i = 0..13, then 0': %s" % rb


@cocotb.test()
async def test_redteam_03_own_moves_while_driving(dut):
    """Tile 0 drives uio 4 push-pull 1; tile 1 has uio 4 open-drain pulling
    low; tile 2 has uio 4 open-drain released. OWN of pin 4 cycles through
    every value 0..7 (each OWN write lands at e + 5); every cycle the pad
    must follow the 16.3 table, and every tile's level[4] (the pin unit's
    synchronised level, owner or not) equals pad(c - 2) (16.1, 5.2)."""
    pads, spi = await start(dut)
    top = dut.user_project
    tiles = [getattr(top, "tile%d" % k).u_tile for k in range(NC)]
    fws = ["oen 4\nset 4\nhalt\n", "od 4\nclr 4\nhalt\n", "od 4\nset 4\nhalt\n"]
    for k in range(NC):
        await spi.write(R_CORESEL, [1 << k])
        words, _ = prog(fws[k])
        await spi.load_program(words)
        await spi.set_pc(0, 0)
        await spi.run(1)
    await ClockCycles(dut.clk, 20)
    segs = []
    errors = []

    def probe():
        oe, out = iv(dut.uio_oe) >> 4 & 1, iv(dut.uio_out) >> 4 & 1
        pad = iv(dut.uio_in) >> 4 & 1
        lv = [iv(t.u_pins.level) >> 4 & 1 for t in tiles]
        return (iv(top.own) >> 12 & 7, oe, out, pad, lv)

    # expected per owner set O: tile 0 (pp, 1): oe 1 out 1; tile 1 (od, low): oe 1 out 0;
    # tile 2 (od, released): oe 0 out 0.
    drive = {0: (1, 1), 1: (1, 0), 2: (0, 0)}
    prev = 1
    for O in (2, 1, 0, 3, 5, 6, 7, 4, 1, 0, 2):
        ev, s = await txn(dut, pads, 0x80 | R_OWN, [1, 1, 1, 1, O], probe)
        e = ev[("rise", 5, 7)]
        c = first_change(s, lambda x: x[0])
        assert c == (e + 5 if O != prev else None), \
            "SEMANTICS 16.2: OWN byte 4 'at the end of e + 4 of that byte' (e = %d, changed in %s)" % (e, c)
        prev = O
        segs.append(s)
    seen = set()
    for hist in segs:
        for c, (O, oe, out, pad, lv) in enumerate(hist):
            seen.add(O)
            owners = [k for k in range(NC) if O >> k & 1]
            if not owners:
                exp = (0, 0)
            elif len(owners) == 1:
                exp = drive[owners[0]]
            else:
                exp = (int(any(drive[k][0] and not drive[k][1] for k in owners)), 0)
            if (oe, out) != exp:
                errors.append("cycle %d own %d: oe/out %d/%d, 16.3 table gives %d/%d" % (c, O, oe, out, *exp))
            if c >= 2:
                for k in range(NC):
                    if lv[k] != hist[c - 2][3]:
                        errors.append("cycle %d tile %d level[4] %d != pad(c-2) %d (16.1, 5.2)"
                                      % (c, k, lv[k], hist[c - 2][3]))
    assert seen == set(range(8)), seen
    assert not errors, errors[:5]
