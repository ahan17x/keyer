# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 7 (docs/outside_cores.md): the OpenCores SPI master
(spi_top), Keyer's fw/spi_slave.s; rows B10 to B12 (spis_b.py). The core
as in Part A (ASS, TX_NEGEDGE, DIVIDER = half - 1: 9 for clk / 20, 49 for
B11's clk / 100). One cocotb test per row, each from a reset."""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o
import spis_b
from test_7_spim_oc import ASS, CTRL, DIVIDER, GO, RX0, SS, TX0, TX_NEG

PAIR = "B_7_spim_oc"


class Core:
    def __init__(self, dut):
        self.dut = dut

    async def init(self, half):
        self.wb = wb = o.Wishbone(self.dut)
        await wb.write(CTRL, ASS | TX_NEG | 8)
        await wb.write(DIVIDER, half - 1)
        await wb.write(SS, 1)
        assert int(self.dut.csn.value) == 1
        assert await wb.read(DIVIDER) == half - 1

    async def frame(self, data):
        wb, n = self.wb, len(data)
        ctrl = ASS | TX_NEG | (8 * n)
        await wb.write(CTRL, ctrl)
        await wb.write(TX0, int.from_bytes(bytes(data), "big"))
        await wb.write(CTRL, ctrl | GO)
        waited = 0
        while (await wb.read(CTRL)) & GO:
            waited += 1
            assert waited < 4000, "GO never cleared"
        rx = await wb.read(RX0)
        await ClockCycles(self.dut.clk, 40)
        return list((rx & ((1 << (8 * n)) - 1)).to_bytes(n, "big"))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B10(dut):
    await spis_b.row(dut, PAIR, "B10", Core(dut), 10)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B11(dut):
    await spis_b.row(dut, PAIR, "B11", Core(dut), 50)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B12(dut):
    await spis_b.row(dut, PAIR, "B12", Core(dut), 10)
