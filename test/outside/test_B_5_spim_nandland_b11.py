# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 5, row B11 (docs/outside_cores.md): nandland's SPI master
built with CLKS_PER_HALF_BIT 50 (SCK at clk / 100; the Makefile's
B_5_spim_nandland_b11), Keyer's fw/spi_slave.s (spis_b.py)."""
import os

import cocotb

import spis_b
from test_B_5_spim_nandland import Core

PAIR = "B_5_spim_nandland_b11"
os.environ["B_HALF"] = "50"


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B11(dut):
    await spis_b.row(dut, PAIR, "B11", Core(dut), 50)
