# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 5 (docs/outside_cores.md): nandland's SPI master, Keyer's
fw/spi_slave.s; rows B10 and B12 at Part A's SCK (clk / 20). B11 is in
test_B_5_spim_nandland_b11.py (its own build, SCK at clk / 100); spis_b.py
has the rows. One cocotb test per row, each from a reset."""
import os

import cocotb
from cocotb.triggers import ClockCycles

import outside as o
import spis_b
from test_5_spim_nandland import frame

PAIR = "B_5_spim_nandland"


class Core:
    def __init__(self, dut):
        self.dut = dut
        self.rx = []
        dut.tx_dv.value = 0
        dut.tx_count.value = 0
        dut.tx_byte.value = 0

    async def init(self, half):
        cocotb.start_soon(o.watch_strobe(self.dut.rx_dv, self.dut.rx_byte, self.rx))

    async def frame(self, data):
        d = self.dut
        base = len(self.rx)
        await frame(d, data)
        n = len(data)
        half = int(os.environ.get("B_HALF", "10"))
        await o.until(d, lambda: len(self.rx) >= base + n and int(d.csn.value) == 1,
                      (n + 2) * 8 * 2 * half + 400, step=20, what="the frame to end")
        await ClockCycles(d.clk, 40)
        return self.rx[base:]


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B10(dut):
    await spis_b.row(dut, PAIR, "B10", Core(dut), 10)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B12(dut):
    await spis_b.row(dut, PAIR, "B12", Core(dut), 10)
