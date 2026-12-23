# SPDX-License-Identifier: Apache-2.0
"""Pair 6 with fw/spi_master.s (spis_nandland.py has the test)."""
import cocotb

import spis_nandland


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def test_spis_nandland_bitbang(dut):
    await spis_nandland.run(dut, "6a_spis_nandland", "spi_master.s")
