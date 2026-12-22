# SPDX-License-Identifier: Apache-2.0
"""Red team 05: the core's fetch against host PC writes, thread control and
the IRQ pin on the hybrid chip (NCORES = 3, MEM512 = 1). Written from
docs/SEMANTICS.md, docs/isa.md and src/ only.

test_redteam_05_pc_write_races_start (SEMANTICS 0.14, D-100: the H3 fix;
  fails on trees before branch h3, which run the old PC's word once; passed
  against 0.12.2 and 0.12.3, which stated that behaviour; failed against
  0.12, as below):
SEMANTICS 2.1: "During cycle c the memory port presents IMEM[PC[t](c)] for
the thread t = c mod 2, fetched in cycle c - 1"; 9: START "The other thread
executes from PC[other] at its next slot (the very next cycle)"; 10.3: a PC
write lands "only if thread t is not running during that cycle". A host
PC1 write whose e + 4 is the slot in which thread 0 commits START is
accepted (thread 1 is stopped during that cycle), so PC[1] is the new value
when thread 1 first executes, one cycle later. The core fetched in the START
cycle from the old PC (keyer_core.v fetch_addr = pc_oth, the PC during the
cycle before), so thread 1 executes the word at the old PC with pc_cur equal
to the new PC, and then continues at new PC + 1: the instruction at the new
PC is skipped and the one at the old PC runs in its place. Same structure in
the 256-word tiles (keyer_s0_core.v fetch_addr = pc_oth).

Firmware (redteam_05/race.s): thread 0 waits for pin 11 (ui[3]) high, then
START, HALT; word 0x40 SET 18, HALT; word 0x50 SET 19, HALT. PC1 = 0x40,
then the host writes PC1 = 0x50 timed so that pin 11 rises in e, WT1 11 completes at slot
e + 2 and START commits at slot e + 4.

Passing tests (probes):
test_redteam_05_irq_or_and_irqsrc: tiles 0 (512 words) and 1 (256 words)
  started by one CTRL write with both selected; tile 1's IRQ (halted[0])
  rises the cycle after its HALT commits, tile 0's (outbox 0 non-empty) the
  cycle after its PUSH commits, uo[1] is their OR in every cycle, IRQSRC
  reads 0x03, and after the host pops tile 0's byte, 0x02 with uo[1] still
  high (11, 16.2).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset, R_PC1
from keyerasm import assemble

SRC = """
        .org 0
t0:     WT1 11
        START
        HALT
        .org 0x40
old:    SET 18
        HALT
        .org 0x50
new:    SET 19
        HALT
"""


def iv(sig):
    """int, or -1 for a value with X or Z bits (the macro model's read data
    after a write, for instance)."""
    try:
        return int(sig.value)
    except ValueError:
        return -1


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def wave(cmd, data, half=4, gap=4):
    """Per-cycle pad values (sck, mosi, csn, tag) of one transaction within
    SEMANTICS 10.1 (half-period >= 4, SCK low at both CS_n edges, CS_n high
    >= 4 cycles after). Tags ('rise', byte, bit), byte 0 = command."""
    seq = [(0, 0, 0, "csfall")] + [(0, 0, 0, None)] * (half - 1)
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            seq += [(0, m, 0, None)] * half
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, None)] * half
    seq += [(0, 0, 1, "csrise")] + [(0, 0, 1, None)] * (gap - 1)
    return seq


@cocotb.test()
async def test_redteam_05_pc_write_races_start(dut):
    pads, spi = await start(dut)
    tile = dut.user_project.tile0.u_tile
    core, host = tile.u_core, tile.u_host
    w, sym, _ = assemble(SRC)
    words = [w.get(a, 0) for a in range(max(w) + 1)]
    await spi.load_program(words)
    await spi.set_pc(1, sym["old"])
    await spi.run(0b01)                       # thread 0 runs, blocks in WT1 11
    await ClockCycles(dut.clk, 8)

    seq = wave(0x80 | R_PC1, [sym["new"]])
    e = next(i for i, s in enumerate(seq) if s[3] == ("rise", 1, 7))
    # align: the index i cycle is (cyc now) + 1 + i; e + 4 must be thread 0's slot
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        if (iv(core.cyc) + 1 + e + 4) % 2 == 0:
            break
    samples = []
    for i, (sck, mosi, csn, tag) in enumerate(seq + [(0, 0, 1, None)] * 12):
        await RisingEdge(dut.clk)
        pads.set_spi(sck, mosi, csn)
        if i == e:
            pads.set_fw_inputs(0x08, 0xFF)    # pin 11 rises in e: WT1 completes at e + 2, START at e + 4
        await ReadOnly()
        samples.append(dict(i=i, tid=iv(core.tid), exec=iv(core.exec), commit=iv(core.commit),
                            pc_cur=iv(core.pc_cur), ir=iv(core.ir), pc_we=iv(host.pc_we),
                            running=iv(core.running), uo=iv(dut.uo_out)))
    st = [s["i"] for s in samples if s["commit"] and s["tid"] == 0 and s["ir"] == words[1]]
    pw = [s["i"] for s in samples if s["pc_we"] & 2]
    assert st == [e + 4] and pw == [e + 4], \
        "set-up: START committed at %s and the PC1 write asserted at %s, both expected at e + 4 = %d" \
        % (st, pw, e + 4)
    x = samples[e + 5]
    dut._log.info("cycle e + 5: tid %d exec %d pc_cur 0x%03x ir 0x%04x (IMEM[0x40] = 0x%04x, IMEM[0x50] = 0x%04x)",
                  x["tid"], x["exec"], x["pc_cur"], x["ir"], words[0x40], words[0x50])
    assert x["tid"] == 1 and x["exec"] == 1 and x["pc_cur"] == sym["new"], \
        "SEMANTICS 10.3 / 9: the PC1 write lands (thread 1 not running during e + 4) and thread 1 " \
        "executes from PC[1] = 0x%03x at e + 5; got tid %d exec %d pc_cur 0x%03x" \
        % (sym["new"], x["tid"], x["exec"], x["pc_cur"])
    uo = iv(dut.uo_out)
    nxt = [s["pc_cur"] for s in samples[e + 6:] if s["tid"] == 1 and s["exec"]][:1]
    assert x["ir"] == words[sym["new"]] and (uo >> 2) & 3 == 0b10 and nxt == [sym["new"] + 1], (
        "SEMANTICS 9 (0.14, D-100): START: the other thread executes 'from PC[other] as it stands "
        "in that slot'; 'This includes a host PC write for the other thread that lands at the end "
        "of the START cycle': 'the thread's first slot executes the word at the written PC'. "
        "Thread 1 at e + 5: PC[1] = 0x%03x, word 0x%04x (expected IMEM[0x%03x] = 0x%04x, SET 19); "
        "uo[3:2] = %d%d (expected 10); thread 1's next PC %s (expected 0x%03x)"
        % (x["pc_cur"], x["ir"], sym["new"], words[sym["new"]], (uo >> 3) & 1, (uo >> 2) & 1,
           ["0x%03x" % p for p in nxt], sym["new"] + 1))


R_CORESEL, R_IRQSRC = 0x70, 0x71


async def watch(dut, n, probe):
    out = []
    for _ in range(n):
        await RisingEdge(dut.clk)
        await ReadOnly()
        out.append(probe())
    return out


@cocotb.test()
async def test_redteam_05_irq_or_and_irqsrc(dut):
    """Probe (passes): uo[1] is the OR of the tiles' IRQs and IRQSRC names
    them (16.2), each tile's IRQ following its registered state by one cycle
    (11): tile 1 (256 words) raises halted[0] the cycle after HALT commits;
    tile 0 (512 words) raises 'outbox 0 non-empty' the cycle after PUSH
    commits and drops it the cycle after the host's pop at e + 4 (10.2)."""
    from keyer_tb import R_CTRL, R_IRQEN, R_OUTBOX0
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    t1 = dut.user_project.tile1.u_tile
    halt = assemble("HALT")[0][0]
    w0, _, _ = assemble("LDI r1, 0x5A\nDELAY 20\nPUSH r1\nHALT")
    w0 = [w0[a] for a in range(len(w0))]
    # tile 1: one HALT, IRQEN = halted[0]
    await spi.write(R_CORESEL, [0x02])
    await spi.load_program([halt])
    await spi.write(R_IRQEN, [0x04])
    # tile 0: push a byte, IRQEN = outbox 0 non-empty
    await spi.write(R_CORESEL, [0x01])
    await spi.load_program(w0)
    await spi.write(R_IRQEN, [0x01])
    await ClockCycles(dut.clk, 4)
    assert iv(dut.uo_out) & 2 == 0, "11: no enabled condition holds, IRQ is 0"
    assert (await spi.read(R_IRQSRC, 2)) == [0, 0]

    # both tiles selected: one CTRL write starts thread 0 of each (16.2)
    await spi.write(R_CORESEL, [0x03])
    task = cocotb.start_soon(spi.write(R_CTRL, [0x01]))
    s = await watch(dut, 400, lambda: dict(
        c1=iv(t1.u_core.commit) and iv(t1.u_core.tid) == 0 and iv(t1.u_core.ir) == halt,
        c0=iv(t0.u_core.commit) and iv(t0.u_core.tid) == 0 and iv(t0.u_core.ir) == w0[2],
        i0=iv(t0.uo_out) >> 1 & 1, i1=iv(t1.uo_out) >> 1 & 1, irq=iv(dut.uo_out) >> 1 & 1))
    await task
    await RisingEdge(dut.clk)                 # leave the read-only phase
    h = [i for i, x in enumerate(s) if x["c1"]]
    p = [i for i, x in enumerate(s) if x["c0"]]
    assert len(h) == 1 and len(p) == 1, "HALT in tile 1 at %s, PUSH in tile 0 at %s" % (h, p)
    for i, x in enumerate(s):
        assert x["i1"] == (i > h[0]), "11: tile 1 IRQ (halted[0]) 'follows a change by one cycle': cycle %d" % i
        assert x["i0"] == (i > p[0]), "11: tile 0 IRQ (outbox 0 non-empty) follows by one cycle: cycle %d" % i
        assert x["irq"] == (x["i0"] | x["i1"]), "16.2: 'uo[1] = the OR over k of uo_k[1]': cycle %d" % i
    assert (await spi.read(R_IRQSRC, 2)) == [0x03, 0], "16.2 IRQSRC: bit k = uo_k[1]"
    # pop tile 0's byte: its IRQ drops, tile 1 keeps the pin high
    await spi.write(R_CORESEL, [0x01])
    assert (await spi.read(R_OUTBOX0, 1)) == [0x5A]
    assert iv(t0.uo_out) >> 1 & 1 == 0 and iv(dut.uo_out) >> 1 & 1 == 1
    assert (await spi.read(R_IRQSRC, 2)) == [0x02, 0], "16.2 IRQSRC after the pop: tile 1 only"
