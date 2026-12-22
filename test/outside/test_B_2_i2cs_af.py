# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 2 (docs/outside_cores.md): alexforencich's i2c_slave (0x50)
as the target, Keyer's fw/i2c_master.s as the controller; rows B4 to B7
(i2c_ctrl_b.py). One cocotb test per row, each from a reset."""
import cocotb

import i2c_ctrl_b
import outside as o
from test_2_i2cs_af import Target as TargetA

PAIR = "B_2_i2cs_af"


class Target(TargetA):
    def draw(self, r, n):
        self.want = [r.randrange(256) for _ in range(n)]
        return self.want

    async def again(self, want):
        self.feeder = cocotb.start_soon(self.feed(want))

    def seen(self):
        return "output (byte, tlast) %s, took %d bytes to send" % (
            self.rx[self.base:], int(self.dut.n_s_taken.value) - self.taken)

    async def resync(self):
        await o.until(self.dut, lambda: not int(self.dut.busy.value), 100_000, what="the core idle")
        self.base = len(self.rx)
        self.taken = int(self.dut.n_s_taken.value)


def wf(r):
    return [r.randrange(256) for _ in range(r.randint(1, 4))]


def rf(r):
    return [], r.randint(1, 4)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B4(dut):
    await i2c_ctrl_b.row(dut, PAIR, "B4", Target(dut), 0x50, wf, rf)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B5(dut):
    await i2c_ctrl_b.row(dut, PAIR, "B5", Target(dut), 0x50, wf, rf)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B6(dut):
    await i2c_ctrl_b.row(dut, PAIR, "B6", Target(dut), 0x50, wf, rf)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_B7(dut):
    await i2c_ctrl_b.row(dut, PAIR, "B7", Target(dut), 0x50, wf, rf)
