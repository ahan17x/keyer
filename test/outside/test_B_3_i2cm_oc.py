# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 3 (docs/outside_cores.md): the OpenCores i2c_master_top as
the controller, Keyer's fw/i2c_slave.s as the target; rows B8 and B9
(i2c_tgt_b.py), the core driven as in Part A (its errors: SR.RxACK after a
byte the target must ACK, SR.AL). One cocotb test per row, each from a
reset."""
import cocotb

import i2c_tgt_b
from test_3_i2cm_oc import Ctrl

PAIR = "B_3_i2cm_oc"


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def test_B8(dut):
    await i2c_tgt_b.row(dut, PAIR, "B8", Ctrl(dut))


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def test_B9(dut):
    await i2c_tgt_b.row(dut, PAIR, "B9", Ctrl(dut))
