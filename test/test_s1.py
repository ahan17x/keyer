# SPDX-License-Identifier: Apache-2.0
"""SEMANTICS 0.7 (D-072, stage 1): 512 words of program memory, 9-bit PC,
LR, JMPR, branch targets, IMEM_ADDR, capture and replay bases, lengths and
counts, and the host bytes that carry bit 8 (10.3, 10.4).

The pads-only tests check the RTL against the numbers SEMANTICS states,
through the SPI pads and the firmware pins; none reads the golden model.
Every one of them leaves the lineage constraint of section 17 (that is
what they test), so each clears tb.lineage_on first (test.lineage_off).
The last test runs the same kind of program under the lockstep harness,
which needs a 0.7 golden model.
"""

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge

import keyer_isa as isa
import keyerasm
from keyer_tb import (Lockstep, SpiMaster, R_CAP_BUF, R_CR_COUNT, R_ID, R_IMEM_ADDR,
                      R_IMEM_DATA, R_PC0, R_PC1, R_REP_BUF, R_STAT)
from test import GL, lineage_off, start


def image(src):
    """Assemble `src` (it places itself with .org) into {address: word}."""
    words, _, _ = keyerasm.assemble(src)
    return dict(words)


async def load_image(spi, img):
    """Load {address: word} as one IMEM_DATA transaction per contiguous run."""
    addrs = sorted(img)
    run = [addrs[0]]
    for a in addrs[1:] + [None]:
        if a is not None and a == run[-1] + 1:
            run.append(a)
            continue
        await spi.load_program([img[x] for x in run], base=run[0])
        if a is not None:
            run = [a]


async def read_words(spi, base, n):
    await spi.write(R_IMEM_ADDR, [base & 0xFF, (base >> 8) & 1])
    rb = await spi.read(R_IMEM_DATA, 2 * n)
    return [rb[2 * i] | (rb[2 * i + 1] << 8) for i in range(n)]


async def wait_halted(dut, spi, tid=0, limit=4000):
    for _ in range(limit // 50):
        await ClockCycles(dut.clk, 50)
        if (await spi.read(R_STAT, 1))[0] & (4 << tid):
            return
    raise AssertionError("thread %d did not halt" % tid)


# Thread 0 starts at 0 and walks across the 255/256 boundary: CALL to a
# subroutine above 255 returning below it, a fall-through from 255 to 256,
# CALL above 255 from above 255, RDLR of an LR with bit 8 set (zero-
# extended), JMPR to a register with bit 8 set, CALL below 256 from above
# 255 (RET back across the boundary). Each step pushes a marker.
ACROSS = """
        .org 0
        call sub_hi         ; 0: LR = 1, PC = 450
        jmp  253            ; 1
        .org 253
        ldi  r0, 0x11       ; 253
        push r0             ; 254
        ldi  r0, 0x22       ; 255: falls through to 256 (0.6.1: to 0)
        push r0             ; 256
        call sub_400        ; 257: LR = 258
        push r0             ; 258: 0x33
        rdlr r1             ; 259: r1 = 258 = 0x0102
        push r1             ; 260: 0x02
        swap r1             ; 261
        push r1             ; 262: 0x01 (LR bit 8, zero-extended above it)
        ldi  r2, 0x2C       ; 263
        ldih r2, 0x01       ; 264: r2 = 0x012C = 300
        jmpr r2             ; 265: PC = 300 (0.6.1: 0x2C)
        .org 300
        call sub_lo         ; 300: LR = 301, PC = 100
        push r0             ; 301: 0x44
        halt                ; 302: PC becomes 303
        .org 100
sub_lo: ldi  r0, 0x44
        ret                 ; to 301
        .org 400
sub_400: ldi r0, 0x33
        ret                 ; to 258
        .org 450
sub_hi: ldi  r0, 0x10
        push r0
        ret                 ; to 1
"""
ACROSS_OUT = [0x10, 0x11, 0x22, 0x33, 0x02, 0x01, 0x44]


@cocotb.test()
async def test_s1_id_version(dut):
    """ID reads 0x4B then the ISA version, 5 (SEMANTICS 10.4; 4 before 0.13), period 2."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    assert isa.ISA_VERSION == 5
    assert await spi.read(R_ID, 4) == [0x4B, 5, 0x4B, 5]


@cocotb.test()
async def test_s1_program_across_255(dut):
    """Fall-through 255 -> 256, JMP / CALL to >= 256, CALL from >= 256 to
    < 256 and RET back, RDLR of a 9-bit LR (zero-extended), JMPR with bit 8
    (SEMANTICS 2.4, 12); PC0 reads back bit 8 in its second byte (10.4)."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    await load_image(spi, image(ACROSS))
    await spi.run(0b01)
    await wait_halted(dut, spi)
    assert await spi.drain_outbox(0) == ACROSS_OUT
    assert await spi.read(R_PC0, 2) == [303 & 0xFF, 1]
    assert await spi.read(R_PC0, 4) == [303 & 0xFF, 1, 303 & 0xFF, 1]   # period 2


@cocotb.test()
async def test_s1_wrap_511_to_0(dut):
    """Every address is mod 512 (2.4): the host starts thread 0 at 508 with
    PC0 byte 1; a forward branch at 510 lands on 2 (510 + 1 + 3 = 514), a
    backward branch at 4 lands on 511 (4 + 1 - 6 = -1), and 511 falls
    through to 0."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    img = image("""
        .org 508
        ldi  r0, 0x51       ; 508
        push r0             ; 509
        .org 511
        ldi  r0, 0x53       ; 511: falls through to 0
        .org 0
        push r0             ; 0
        halt                ; 1
        ldi  r0, 0x52       ; 2
        push r0             ; 3
    """)
    img[510] = isa.encode("BRA", off=3)          # 510 + 1 + 3 = 514 -> 2
    img[4] = isa.encode("BRA", off=-6)           # 4 + 1 - 6 = -1 -> 511
    await load_image(spi, img)
    await spi.set_pc(0, 508)
    assert await spi.read(R_PC0, 2) == [508 & 0xFF, 1]
    await spi.run(0b01)
    await wait_halted(dut, spi)
    assert await spi.drain_outbox(0) == [0x51, 0x52, 0x53]
    assert await spi.read(R_PC0, 2) == [2, 0]


@cocotb.test()
async def test_s1_host_pc_and_imem_addr_bytes(dut):
    """PC0 / PC1 and IMEM_ADDR (10.3): byte 0 sets bits 7:0 and clears bit
    8, byte 1 bit 0 sets bit 8 (bits 7:1 ignored), further bytes ignored; a
    PC write is ignored while the thread runs. Reads (10.4): bits 7:0, then
    bit 8."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    for reg in (R_PC1, R_IMEM_ADDR, R_PC0):
        await spi.write(reg, [0xAB, 0x01])
        assert await spi.read(reg, 2) == [0xAB, 1], reg
        await spi.write(reg, [0xCD])                  # byte 0 alone: bit 8 cleared
        assert await spi.read(reg, 2) == [0xCD, 0], reg
        await spi.write(reg, [0x12, 0xFF, 0x00])      # byte 1 bit 0; byte 2 ignored
        assert await spi.read(reg, 2) == [0x12, 1], reg
        await spi.write(reg, [0x34, 0xFE])            # bits 7:1 of byte 1 ignored
        assert await spi.read(reg, 2) == [0x34, 0], reg
    # PC0 is 0x34 (thread 0 stopped); a loop at 0x34 keeps it running
    await spi.load_program([isa.encode("BRA", off=-1)], base=0x34)
    await spi.run(0b01)
    await spi.write(R_PC0, [0x00, 0x01])              # running: ignored
    assert await spi.read(R_PC0, 2) == [0x34, 0]
    await spi.run(0)


@cocotb.test()
async def test_s1_imem_data_streaming(dut):
    """IMEM_DATA advances the address mod 512 (10.3, 10.4): a write and a
    read across 255 -> 256 and across 511 -> 0, IMEM_ADDR reading bit 8
    after them, words 256 to 511 distinct from 0 to 255, and all 512 words
    in one write and one read transaction."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    a = [0x1111, 0x2222, 0x3333, 0x4444]
    await spi.load_program(a, base=254)               # 254, 255, 256, 257
    assert await spi.read(R_IMEM_ADDR, 2) == [2, 1]   # 258
    b = [0xA0A0, 0xB1B1, 0xC2C2, 0xD3D3]
    await spi.load_program(b, base=510)               # 510, 511, 0, 1
    assert await spi.read(R_IMEM_ADDR, 2) == [2, 0]   # 2
    assert await read_words(spi, 254, 4) == a
    assert await spi.read(R_IMEM_ADDR, 2) == [2, 1]
    assert await read_words(spi, 510, 4) == b
    assert await read_words(spi, 0, 2) == b[2:]
    assert await read_words(spi, 256, 2) == a[2:]
    # words 5 and 261 (5 + 256) are different words
    await spi.load_program([0x0505], base=5)
    await spi.load_program([0x0605], base=261)
    assert await read_words(spi, 5, 1) == [0x0505]
    assert await read_words(spi, 261, 1) == [0x0605]
    # a whole 512-word image, written and read back in one transaction each
    import random
    rng = random.Random(512)
    words = [rng.randrange(0x10000) for _ in range(512)]
    await spi.load_program(words, base=0)
    assert await spi.read(R_IMEM_ADDR, 2) == [0, 0]   # 511 + 1 = 0 mod 512
    got = await read_words(spi, 0, 512)
    assert got == words, [i for i in range(512) if got[i] != words[i]][:8]
    if not GL and hasattr(dut.user_project.tile0.u_tile.u_imem, "mem"):
        for i in (0, 255, 256, 511):
            assert int(dut.user_project.tile0.u_tile.u_imem.mem[i].value) == words[i], i


@cocotb.test()
async def test_s1_buf_registers_byte_2(dut):
    """CAP_BUF and REP_BUF (10.3, 10.4): byte 2 bit 0 is base[8], bit 1
    len[8], bits 7:2 ignored; bytes 0 and 1 clear the bit 8 they own (a
    two-byte write); reads give base[7:0], len[7:0], {len[8], base[8]}, 0,
    period 4. CR_COUNT reads cap_w[7:0], rep_k[7:0], {rep_k[8], cap_w[8]},
    0."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    assert await spi.read(R_CR_COUNT, 8) == [0] * 8
    for reg in (R_CAP_BUF, R_REP_BUF):
        await spi.write(reg, [0x10, 0x20, 0x03])
        assert await spi.read(reg, 8) == [0x10, 0x20, 0x03, 0] * 2, reg
        await spi.write(reg, [0x11, 0x22])            # bit 8 of both cleared
        assert await spi.read(reg, 4) == [0x11, 0x22, 0, 0], reg
        await spi.write(reg, [0x01, 0x02, 0xFE])      # len[8] = 1, base[8] = 0
        assert await spi.read(reg, 3) == [0x01, 0x02, 0x02], reg
        await spi.write(reg, [0x05, 0x06, 0x01, 0x03])   # byte 3 ignored
        assert await spi.read(reg, 3) == [0x05, 0x06, 0x01], reg
    if not GL:
        cr = dut.user_project.tile0.u_tile.u_cr
        assert (int(cr.cap_base.value), int(cr.cap_len.value)) == (0x105, 0x06)
        assert (int(cr.rep_base.value), int(cr.rep_len.value)) == (0x105, 0x06)


@cocotb.test()
async def test_s1_capture_400_and_replay(dut):
    """A capture of 400 entries (more than 0.6.1's 255) into words 100 to
    499, then a replay with rep_len 0, which replays cap_w = 400 entries
    (14.5). Capture: pin 11 (ui[3], group 2, mask 8), trigger at once,
    toggled every P cycles 399 times. CR_COUNT's third byte carries bit 8 of
    cap_w and rep_k. Replay: group 5 mask 8, pin 23 (uo[7]) follows the
    recorded edges P cycles apart."""
    P = 9
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    await spi.cap_config(group=2, mask=0x8, tpat=0, tmask=0, base=100, length=400)
    assert await spi.read(R_CAP_BUF, 3) == [100, 400 & 0xFF, 0x02]
    await spi.cr_ctrl(0b0001)                          # ARM
    await ClockCycles(dut.clk, 20)
    level = 0
    for _ in range(399):
        level ^= 1
        pads.set_fw_inputs(level << 3, 0xFF)
        await ClockCycles(dut.clk, P)
    await ClockCycles(dut.clk, 20)
    st = await spi.cr_status()
    assert st & 0b1111 == 0b0110, "status %02X" % st   # triggered, done, no overflow, not active
    assert await spi.cr_count(3) == [400 & 0xFF, 0, 0x01]
    assert await spi.read(R_CR_COUNT, 4) == [400 & 0xFF, 0, 0x01, 0]
    ent = await read_words(spi, 100, 400)
    assert ent[0] == 0x0000                            # trigger entry: delta 0, pin low
    assert ent[1] & 0xF == 8                           # first toggle (delta: ARM to toggle)
    for k in range(2, 400):
        assert ent[k] == (P << 4) | (8 if k % 2 else 0), (k, "%04X" % ent[k])
    # replay with length 0: the last capture's 400 entries
    await spi.rep_config(group=5, mask=0x8, base=100, length=0)
    edges = []

    async def watch():
        prev, cyc = None, 0
        while True:
            await RisingEdge(dut.clk)
            cyc += 1
            v = (int(dut.uo_out.value) >> 7) & 1
            if v != prev:
                edges.append(cyc)
                prev = v

    w = cocotb.start_soon(watch())
    await spi.cr_ctrl(0b0100)                          # START
    await ClockCycles(dut.clk, 400 * P + 200)
    w.cancel()
    st = await spi.cr_status()
    assert st & 0b0111_0000 == 0b0010_0000, "status %02X" % st   # done, no underrun
    assert await spi.cr_count(3) == [400 & 0xFF, 400 & 0xFF, 0x03]
    gaps = [b - a for a, b in zip(edges[1:], edges[2:])]
    assert len(gaps) == 398 and set(gaps) == {P}, (len(gaps), sorted(set(gaps)))


@cocotb.test(skip=GL)
async def test_s1_lockstep_across_255(dut):
    """The program of test_s1_program_across_255 and the wrap of
    test_s1_wrap_511_to_0, a PC0 byte-1 write, and a capture and replay
    configured with byte 2, under the lockstep harness: every cycle the
    0.7 golden model and the RTL agree on PC, LR, registers, the capture
    engine's 9-bit state and the pads."""
    pads = await start(dut)
    lineage_off(dut)
    spi = SpiMaster(dut, pads, half=4)
    ls = Lockstep(dut, pads)

    async def drive():
        await load_image(spi, image(ACROSS))
        await spi.run(0b01)
        await ClockCycles(dut.clk, 400)
        assert await spi.drain_outbox(0) == ACROSS_OUT
        await spi.set_pc(1, 0x1F0)
        await load_image(spi, image(".org 0x1F0\n halt"))
        await spi.run(0b10)
        await ClockCycles(dut.clk, 40)
        assert await spi.read(R_PC1, 2) == [0xF1, 1]
        await spi.cap_config(group=2, mask=0x8, tpat=0, tmask=0, base=0x1F0, length=300)
        await spi.cr_ctrl(0b0001)
        await ClockCycles(dut.clk, 100)
        await spi.rep_config(group=5, mask=0x8, base=0x1F0, length=0)
        await spi.cr_ctrl(0b0010)                      # DISARM
        await ClockCycles(dut.clk, 10)
        await spi.cr_ctrl(0b0100)                      # START
        await ClockCycles(dut.clk, 100)
        done["ok"] = True

    done = {}
    cocotb.start_soon(drive())
    await ls.run(60000, until=lambda _: done.get("ok"))
    assert done.get("ok"), "the host traffic did not finish"
