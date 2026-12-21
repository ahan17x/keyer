# SPDX-License-Identifier: Apache-2.0
"""QA bench smoke test: the hybrid chip (make -C test/qa) answers MCID and
each tile's ID with its size (SEMANTICS 16.2, 19)."""
import cocotb
from cocotb.clock import Clock

from keyer_tb import Pads, SpiMaster, reset

R_ID, R_CORESEL, R_MCID = 0x0F, 0x70, 0x73


@cocotb.test()
async def test_hybrid_ids(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    assert await spi.read(R_MCID, 2) == [3, 2]
    for k, ver in ((0, 4), (1, 3), (2, 3)):
        await spi.write(R_CORESEL, [1 << k])
        assert await spi.read(R_ID, 2) == [0x4B, ver], k
