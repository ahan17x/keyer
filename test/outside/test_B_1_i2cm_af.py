# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 1 (docs/outside_cores.md): alexforencich's i2c_master as
the controller, Keyer's fw/i2c_slave.s as the target; rows B8 and B9
(i2c_tgt_b.py). One cocotb test per row, each from a reset."""
import cocotb

import i2c_tgt_b
from test_1_i2cm_af import Ctrl as CtrlA

PAIR = "B_1_i2cm_af"


class Ctrl(CtrlA):
    def errors(self):
        return ["missed_ack"] * int(self.dut.n_missed_ack.value)


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def test_B8(dut):
    await i2c_tgt_b.row(dut, PAIR, "B8", Ctrl(dut))


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def test_B9(dut):
    await i2c_tgt_b.row(dut, PAIR, "B9", Ctrl(dut))
