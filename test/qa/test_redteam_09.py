# SPDX-License-Identifier: Apache-2.0
"""Red team 09: SEMANTICS.md read against itself (and isa.md), on the hybrid
chip (NCORES = 3, MEM512 = 1). Written from docs/SEMANTICS.md, docs/isa.md
and src/ only. Firmware: redteam_09/start.s (keyerasm.py -o start.hex).

test_redteam_09_start_next_cycle (fails on the tree of 2026-12-21):
  SEMANTICS 9 says START's other thread "executes from PC[other] at its next
  slot (the very next cycle)"; 2.1 says a thread started at the end of a
  cycle in which a capture or replay engine used its fetch "first executes
  two cycles later". On tile 0 thread 0 runs SET 18; START with thread 1
  stopped and capture group 4 armed, so the entry SET 18 produces is
  written to memory in the START cycle (14.1: that cycle's fetch serves the
  stopped thread 1). Thread 1's SET 19 then reaches the pad 5 cycles after
  SET 18's, not 3 (the control run without capture gives 3).

test_redteam_09_arm_len0_clears_done (fails on the tree of 2026-12-21):
  SEMANTICS 14.2: "At the end of the cycle in which ARM lands:
  cap_armed <= 1, ..., cap_done <= 0"; 14.4: "cap_done <= 1 at the end of
  any cycle after which cap_armed = 0, the queue is empty and
  cap_was_armed = 1; ARM clears it" and "If cap_len = 0, ARM produces no
  entries: the engine is done at once." With cap_len = 0 the two cannot both
  hold in the ARM cycle. keyer_capture.v takes "done at once"
  (armed_n = cap_len != 0, cap_done <= ~armed_n & ... & was_n in the ARM
  cycle), so cap_done is never cleared: with IRQEN bit 6 and an earlier
  capture done, the IRQ pad stays high through an ARM with cap_len = 0,
  where 14.2 / "ARM clears it" make it low in the cycle after the ARM.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset, R_STAT, R_IRQEN, R_CR_CTRL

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


def hexwords(path):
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


class Mon:
    """Per-cycle record of tile 0 and the pads, sampled in ReadOnly after
    each rising edge (the values during the cycle that edge starts)."""

    def __init__(self, dut):
        self.dut, self.rows, self.on = dut, [], True
        self.t0 = dut.user_project.tile0.u_tile

    async def run(self):
        n = 0
        while self.on:
            await RisingEdge(self.dut.clk)
            await ReadOnly()
            t = self.t0
            self.rows.append(dict(
                n=n, cyc=iv(t.u_core.cyc), uo=iv(self.dut.uo_out),
                running=iv(t.u_core.running),
                tid=iv(t.u_core.tid), mem_we=iv(t.u_cr.mem_we), mem_re=iv(t.u_cr.mem_re),
                cr_we=iv(t.u_host.cr_ctrl_we), cap_armed=iv(t.u_cr.cap_armed),
                cap_done=iv(t.u_cr.cap_done)))
            n += 1


async def run_start_prog(dut, spi, arm):
    """PC0 = 0, PC1 = 16, optionally arm capture group 4, run thread 0 alone.
    Returns (gap, rows): gap = first cycle uo[3] is 1 minus first cycle uo[2]
    is 1, in pad cycles."""
    await spi.set_pc(0, 0)
    await spi.set_pc(1, 16)
    if arm:
        # group 4 (pins 16-19), all watched, trigger at once, 32 entries at 0x100
        await spi.cap_config(group=4, mask=0xF, tpat=0, tmask=0, base=0x100, length=32)
        await spi.cr_ctrl(0x01)
        await ClockCycles(dut.clk, 20)          # trigger entry written long before
    mon = Mon(dut)
    task = cocotb.start_soon(mon.run())
    await spi.run(0x1)
    await ClockCycles(dut.clk, 60)
    mon.on = False
    await task
    await FallingEdge(dut.clk)          # leave the ReadOnly phase
    r2 = next(r for r in mon.rows if r["uo"] >= 0 and r["uo"] & 0x04)
    r3 = next(r for r in mon.rows if r["uo"] >= 0 and r["uo"] & 0x08)
    stat = (await spi.read(R_STAT, 1))[0]
    assert stat & 0x0F == 0x0C, "both threads halted (STAT 0x%02X)" % stat
    return r3["n"] - r2["n"], mon.rows, r2


@cocotb.test()
async def test_redteam_09_start_next_cycle(dut):
    pads, spi = await start(dut)
    words = hexwords(os.path.join(HERE, "redteam_09", "start.hex"))
    await spi.load_program([words.get(a, 0) for a in range(0x14)], base=0)

    # control: no engine uses the port; thread 1 executes the cycle after START
    gap0, _, _ = await run_start_prog(dut, spi, arm=False)
    dut._log.info("control (capture off): uo[3] rises %d cycles after uo[2]", gap0)
    assert gap0 == 3, "control: SET 18 at s, START at s + 2, thread 1's SET 19 at s + 3 (gap %d)" % gap0

    # capture group 4 armed: SET 18's entry is written in the START cycle
    gap1, rows, r2 = await run_start_prog(dut, spi, arm=True)
    i = r2["n"]
    for r in rows[max(0, i - 3):i + 6]:
        dut._log.info("n %3d cyc %5d uo %02X running %d mem_we %d", r["n"], r["cyc"], r["uo"],
                      r["running"], r["mem_we"])
    # the START cycle is s + 2 = (pad cycle of uo[2] rise) + 1
    start_row = rows[i + 1]
    dut._log.info("capture armed: uo[3] rises %d cycles after uo[2]; engine write in the START "
                  "cycle: %d", gap1, start_row["mem_we"])
    assert gap1 == 3, (
        "SEMANTICS 9: 'START: running[other] <= 1, halted[other] <= 0 at the end of the slot. "
        "The other thread executes from PC[other] at its next slot (the very next cycle).' "
        "versus SEMANTICS 2.1: 'the only way a running thread loses a slot is to be started "
        "(host RUN or START) at the end of a cycle in which an engine used its fetch: it then "
        "first executes two cycles later.' Tile 0, thread 0 SET 18 at s, START at s + 2 with "
        "capture group 4 armed (engine write in the START cycle: mem_we = %d): thread 1's "
        "first instruction (SET 19) is on the pad %d cycles after SET 18's, not 3 "
        "(control without capture: %d)" % (start_row["mem_we"], gap1, gap0))


@cocotb.test()
async def test_redteam_09_arm_len0_clears_done(dut):
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    # a capture of 1 entry (group 0, trigger at once) so that cap_done = 1
    await spi.cap_config(group=0, mask=0xF, tpat=0, tmask=0, base=0x80, length=1)
    await spi.cr_ctrl(0x01)
    await ClockCycles(dut.clk, 20)
    st = (await spi.read(R_CR_CTRL, 1))[0]
    assert st & 0x05 == 0x04, "first capture done, not active (CR_CTRL 0x%02X)" % st
    await spi.write(R_IRQEN, [0x40])                     # IRQ = cap_done (11, 14.8)
    await ClockCycles(dut.clk, 4)
    assert iv(dut.uo_out) & 0x02, "IRQ high: cap_done = 1, IRQEN bit 6"
    # cap_len = 0, then ARM
    await spi.write(0x13, [0x80, 0x00])                  # CAP_BUF base 0x80, length 0
    mon = Mon(dut)
    task = cocotb.start_soon(mon.run())
    await spi.cr_ctrl(0x01)
    await ClockCycles(dut.clk, 10)
    mon.on = False
    await task
    await FallingEdge(dut.clk)          # leave the ReadOnly phase
    k = next(i for i, r in enumerate(mon.rows) if r["cr_we"] == 1)   # the ARM cycle
    for r in mon.rows[k - 1:k + 4]:
        dut._log.info("n %3d cr_we %d cap_armed %d cap_done %d IRQ %d", r["n"], r["cr_we"],
                      r["cap_armed"], r["cap_done"], (r["uo"] >> 1) & 1)
    after = mon.rows[k + 1]
    st = (await spi.read(R_CR_CTRL, 1))[0]
    dut._log.info("CR_CTRL after the ARM with cap_len 0: 0x%02X", st)
    assert after["cap_done"] == 0 and not (after["uo"] & 0x02), (
        "SEMANTICS 14.2: 'At the end of the cycle in which ARM lands: cap_armed <= 1, "
        "cap_trig <= 0, cap_done <= 0, ...' and 14.4: 'cap_done <= 1 at the end of any cycle "
        "after which cap_armed = 0, the queue is empty and cap_was_armed = 1; ARM clears it' "
        "versus 14.4: 'If cap_len = 0, ARM produces no entries: the engine is done at once.' "
        "Tile 0, ARM (host CR_CTRL) with cap_len = 0 after a finished capture, IRQEN = 0x40: in "
        "the cycle after the ARM cycle cap_armed = %d, cap_done = %d and the IRQ pad is %d; "
        "ARM never clears cap_done (keyer_capture.v: armed_n = (cap_len != 0) and cap_done <= "
        "~armed_n & ... & was_n in the ARM cycle)"
        % (after["cap_armed"], after["cap_done"], (after["uo"] >> 1) & 1))
