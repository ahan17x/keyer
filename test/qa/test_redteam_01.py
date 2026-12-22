# SPDX-License-Identifier: Apache-2.0
"""Red team 01 finding (S2): SEMANTICS 16.4 contradicted section 18 until
0.12.1 (DECISIONS D-096), which names 0x70 to 0x75. The test now checks the
reason: a PASS write alone changes a pad the frozen design leaves released
(passes on 0.12.1 and later). The text it was written against (0.12):

16.4 (Backward compatibility) promises: "While the host never addresses
registers 0x70 to 0x73, `sel` = 1 and `own` = all tile 0, so tile 0 sees
exactly the pads' inputs, tiles 1 to N-1 see CS_n high and never run ..., and
the pads equal those of the frozen design given the same inputs, in every
cycle."

Section 18 (0.8) added PASS (0x74) and LOOP (0x75), outside 0x70..0x73. A
host that writes PASS, and never addresses 0x70..0x73, drives a uio pad the
frozen design leaves released (18.2: `uio_oe[p] = 1`, `uio_out[p] = xs[src]
XOR b`), and a LOOP write changes tile 0's inputs (18.3), so 16.4's premise
no longer implies its conclusion. 18.4's first bullet states the correct
condition (every pass[P][7] = 0 and loop[j][7] = 0); 16.4 was not updated.

The frozen design's pads are tile 0's own outputs here (16.1, 16.3: with
own = tile 0 everywhere the crossbar passes them through), so the test
compares the chip's pads to tile 0's outputs.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset

R_PASS, R_LOOP = 0x74, 0x75


@cocotb.test()
async def test_redteam_01_s16_4_ignores_pass_and_loop(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    tile0 = dut.user_project.tile0.u_tile
    pads.set_fw_inputs(0xF8, 0xFF)                 # ui[3..7] high, uio pulled up
    # The host addresses only 0x74 (PASS): uio[0] passed through from ui[3]
    # (firmware pin 11). It never addresses 0x70..0x73.
    await spi.write(R_PASS, [0x80 | 11])
    await ClockCycles(dut.clk, 4)
    await RisingEdge(dut.clk)
    await ReadOnly()
    frozen_oe = int(tile0.uio_oe.value)
    frozen_out = int(tile0.uio_out.value)
    pad_oe, pad_out = int(dut.uio_oe.value), int(dut.uio_out.value)
    assert (pad_oe & 1, pad_out & 1, frozen_oe & 1) == (1, 1, 0), (
        "SEMANTICS 18.2: a PASS write alone drives uio[0] (uio_oe 1, uio_out = ui[3] = 1) "
        "where the frozen design (tile 0) leaves it released, which is why 16.4 (0.12.1) names "
        "0x70 to 0x75; got pad uio_oe/uio_out %02x/%02x, tile 0 %02x/%02x"
        % (pad_oe, pad_out, frozen_oe, frozen_out))
