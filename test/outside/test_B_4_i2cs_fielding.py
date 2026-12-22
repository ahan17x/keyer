# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 4 (docs/outside_cores.md): the Fielding i2cSlave (0x3C) as
the target, Keyer's fw/i2c_master.s as the controller; rows B4 to B7
(i2c_ctrl_b.py), with pair 4's register-file transfers (test_4_*). One
cocotb test per row, each from a reset."""
import cocotb

import i2c_ctrl_b
from test_4_i2cs_fielding import Target as TargetA

PAIR = "B_4_i2cs_fielding"


class Target(TargetA):
    def draw(self, r, n):
        return self.expect

    async def again(self, want):
        pass

    def regs03(self):
        out = []
        for k in range(4):
            v = getattr(self.dut, "reg%d" % k).value
            out.append(int(v) if v.is_resolvable else None)
        return out

    def seen(self):
        return "registers 0-3 %s" % ["%02X" % v if v is not None else "X" for v in self.regs03()]

    async def resync(self):
        """After the fault the test's copy of registers 0-3 follows the core's."""
        for k, v in enumerate(self.regs03()):
            self.regs[k] = v


def frames(t):
    r0 = [None]

    def write_frame(r):
        if r0[0] is None:
            r0[0] = r
            t.set_inputs(r)
        ptr = r.randrange(4)
        return [ptr] + [r.randrange(256) for _ in range(r.randint(1, 4 - ptr))]

    def read_frame(r):
        ptr = r.randrange(8)
        n = r.randint(1, min(4, 8 - ptr))
        if any(t.regs[k] is None for k in range(ptr, ptr + n)):
            ptr, n = t.last
        t.ptr = ptr
        t.expect = t.regs[ptr:ptr + n]
        return [ptr], n
    return write_frame, read_frame


async def run(dut, rid):
    t = Target(dut)
    wf, rf = frames(t)
    await i2c_ctrl_b.row(dut, PAIR, rid, t, 0x3C, wf, rf)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B4(dut):
    await run(dut, "B4")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B5(dut):
    await run(dut, "B5")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_B6(dut):
    await run(dut, "B6")


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_B7(dut):
    await run(dut, "B7")
