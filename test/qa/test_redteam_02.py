# SPDX-License-Identifier: Apache-2.0
"""Red team 02: reset and the host port, on the hybrid chip (NCORES = 3,
MEM512 = 1). Written from docs/SEMANTICS.md and src/ only.

test_redteam_02_long_read_pattern (fails on the tree of 2026-12-22, against
  SEMANTICS 0.12.2; it first failed against 0.12 as QA's H2):
  SEMANTICS 10.4 (0.12.2, D-097): ID is "0x4B ('K'), then the ISA version
  (4)"; "Reading past the listed bytes returns the pattern given by the
  byte index modulo its period"; "The byte index counts the data bytes of
  a read from 0 and saturates at 255: from data byte 255 on, every byte is
  the one the register gives for index 255". Index 255 of ID is odd: 4.
  keyer_host's byte_idx is 0 for the command byte and k + 1 for data byte
  k, and it saturates at 0xFF, so the data index stops at 254: from data
  byte 254 on every byte is index 254's (ID: 0x4B for ever). Off by one
  from 0.12.2's text (QA H2a).

test_redteam_02_reset_one_cycle (passes): from the simulator's all-X
  power-up state, a single cycle of rst_n low (CS_n high throughout, 10.1)
  gives the 3.1 / 16.2 / 18 reset state at every pad from cycle 0 on, and
  the host port works at once on every tile and the front end.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset, R_ID, R_PINS

R_CORESEL, R_MCID = 0x70, 0x73


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


@cocotb.test()
async def test_redteam_02_reset_one_cycle(dut):
    # first in the module, so the design starts from Icarus's all-X state
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    pads = Pads(dut)
    dut.ena.value = 1
    # one cycle of rst_n low, CS_n high since before (10.1)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 0
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    for c in range(64):
        await ReadOnly()
        uo, uio, oe = str(dut.uo_out.value), str(dut.uio_out.value), str(dut.uio_oe.value)
        assert uo == "0" * 8 and uio == "0" * 8 and oe == "0" * 8, (
            "SEMANTICS 3.1 'uio_out = uio_oe = od_mask = 0 ... firmware outputs uo[2..7] are 0; "
            "IRQEN is 0'; 10.1 'MISO is 0 after reset': cycle %d after a one-cycle reset "
            "uo_out=%s uio_out=%s uio_oe=%s" % (c, uo, uio, oe))
        await RisingEdge(dut.clk)
    spi = SpiMaster(dut, pads, half=4)
    assert await spi.read(R_MCID, 3) == [3, 2, 0], "16.2/18: MCID reads N = 3, version 2, then 0"
    assert await spi.read(R_CORESEL, 2) == [1, 0], "16.2 'After reset: sel = 1'"
    assert await spi.read(R_ID, 2) == [0x4B, 4], "10.4 ID of the 512-word tile 0"
    for k in (1, 2):
        await spi.write(R_CORESEL, [1 << k])
        assert await spi.read(R_ID, 2) == [0x4B, 3], "19: ID of 256-word tile %d" % k


@cocotb.test()
async def test_redteam_02_long_read_pattern(dut):
    pads, spi = await start(dut)
    pads.set_fw_inputs(0x00, 0xFF)      # uio pulled up, all inputs after reset: level[7:0] = 0xFF
    await ClockCycles(dut.clk, 8)

    n = 264
    ident = await spi.read(R_ID, n)
    want = [0x4B if min(k, 255) % 2 == 0 else 4 for k in range(n)]
    bad = [(k, ident[k]) for k in range(n) if ident[k] != want[k]]
    pins = await spi.read(R_PINS, n)
    # PINS index 255 is the fourth byte (0) and index 4j is level[7:0] = 0xFF
    bad_p = [(k, pins[k]) for k in range(n)
             if (min(k, 255) % 4 == 0 and pins[k] != 0xFF) or (min(k, 255) % 4 == 3 and pins[k] != 0)]
    dut._log.info("ID bytes 250..263: %s", [hex(b) for b in ident[250:]])
    dut._log.info("PINS bytes 250..263: %s", [hex(b) for b in pins[250:]])
    assert not bad, (
        "SEMANTICS 10.4 (0.12.2): ID is '0x4B, then the ISA version (4)', and the byte index "
        "'saturates at 255: from data byte 255 on, every byte is the one the register gives for "
        "index 255' (odd: 4): a %d-byte ID read of tile 0 returned wrong bytes (index, value) %s"
        % (n, bad[:6]))
    assert not bad_p, (
        "SEMANTICS 10.4 (0.12.2) PINS with the index saturated at 255 (index 255 is the fourth "
        "byte, 0): a %d-byte PINS read (uio pulled up, so level[7:0] = 0xFF) returned wrong "
        "bytes %s" % (n, bad_p[:6]))
