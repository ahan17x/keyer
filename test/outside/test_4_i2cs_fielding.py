# SPDX-License-Identifier: Apache-2.0
"""Pair 4 (docs/outside_cores.md): the OpenCores i2cSlave (Fielding;
address 0x3C) as the target, Keyer's fw/i2c_master.s as the controller
(i2c_controller.py has the transfers).

The core is a register file (its specification and testbench): a write
is START, 0x3C + W, register address, data bytes (the address increments;
registers 0 to 3 are written, myReg0..3 outputs); a read is START,
0x3C + W, register address, repeated START, 0x3C + R, data bytes (0 to 3
as written, 4 to 7 the myReg4..7 inputs, which the test sets from the
seeded generator). Writes go to registers 0 to 3 only (4 to 7 are not
writable). A read covers registers 0 to 7 already given a value; myReg0..3
have no reset value, so a read that would cover one never written reads
the range just written instead. The core has no error output; the checks
are the data, the core's register outputs after every write, and Keyer's
status bytes.
"""
import cocotb

import i2c_controller
import outside as o


class Target:
    def __init__(self, dut):
        self.dut = dut
        self.regs = [None] * 8
        self.last = (0, 1)

    async def init(self):
        pass

    def set_inputs(self, r):
        for k in range(4, 8):
            self.regs[k] = r.randrange(256)
            getattr(self.dut, "reg%d" % k).value = self.regs[k]

    async def write_check(self, i, data):
        ptr, vals = data[0], data[1:]
        for k, b in enumerate(vals):
            self.regs[ptr + k] = b
        got = [str(getattr(self.dut, "reg%d" % k).value) for k in range(4)]   # X until written
        want = self.regs[:4]
        assert all(w is None or g == "{:08b}".format(w) for g, w in zip(got, want)), \
            "write %d: register %d <- %s; the core's registers 0-3 are %s" % (i, ptr, vals, got)
        self.last = (ptr, len(vals))

    async def read_prepare(self, r, n):
        return self.expect

    async def read_check(self, i, want, got):
        assert got == want, "read %d at register %d: want %s, Keyer got %s" % (i, self.ptr, want, got)

    def errors(self):
        return []


@cocotb.test(timeout_time=200, timeout_unit="ms")
async def test_i2cs_fielding(dut):
    t = Target(dut)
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
            ptr, n = t.last                      # a register never written: read back the last write
        t.ptr = ptr
        t.expect = t.regs[ptr:ptr + n]
        return [ptr], n

    await i2c_controller.run(dut, "4_i2cs_fielding", t, 0x3C, write_frame, read_frame)
