# SPDX-License-Identifier: Apache-2.0
"""Pair 2 (docs/outside_cores.md): alexforencich's i2c_slave (address 0x50)
as the target, Keyer's fw/i2c_master.s as the controller
(i2c_controller.py has the transfers).

The core: bytes written over I2C come out of m_axis_data (tready held 1),
delayed by one byte so that the last is marked with tlast (its header);
for a read it stretches SCL until a byte is presented on s_axis_data, so
the test presents the read's bytes there, one valid/ready handshake each.
A write: START, 0x50 + W, 1 to 4 data bytes, STOP. A read: START,
0x50 + R, 1 to 4 bytes (Keyer NACKs the last), STOP. The core has no
error output for a target; the checks are the data, tlast on each
write's last byte, and that the core takes exactly the bytes read.
"""
import cocotb
from cocotb.triggers import RisingEdge, ReadOnly

import i2c_controller
import outside as o


class Target:
    def __init__(self, dut):
        self.dut = dut
        self.rx = []          # (byte, tlast)
        self.taken = 0
        self.errs = []

    async def watch(self):
        d = self.dut
        while True:
            await RisingEdge(d.m_tvalid)
            await ReadOnly()
            self.rx.append((int(d.m_tdata.value), int(d.m_tlast.value)))

    async def init(self):
        d = self.dut
        d.s_tvalid.value = 0
        d.s_tlast.value = 0
        d.s_tdata.value = 0
        import cocotb as c
        c.start_soon(self.watch())
        self.base = 0

    async def write_check(self, i, data):
        await o.until(self.dut, lambda: len(self.rx) >= self.base + len(data), 100_000, what="the core's bytes")
        got = self.rx[self.base:]
        self.base = len(self.rx)
        want = [(b, int(k == len(data) - 1)) for k, b in enumerate(data)]
        assert got == want, "write %d: Keyer sent %s, the core gave (byte, tlast) %s" % (i, data, got)

    async def read_prepare(self, r, n):
        self.want = [r.randrange(256) for _ in range(n)]
        import cocotb as c
        self.feeder = c.start_soon(self.feed(self.want))
        return self.want

    async def feed(self, data):
        d = self.dut
        for k, b in enumerate(data):
            await o.handshake(d.clk, d.s_tvalid, d.s_tready, {d.s_tdata: b, d.s_tlast: int(k == len(data) - 1)})
            self.taken += 1

    async def read_check(self, i, want, got):
        assert self.feeder.done(), "read %d: the core did not take every byte offered" % i
        assert int(self.dut.n_s_taken.value) == self.taken, "the core took %d bytes, %d were offered" % (
            int(self.dut.n_s_taken.value), self.taken)
        assert got == want, "read %d: the core sent %s, Keyer got %s" % (i, want, got)
        assert len(self.rx) == self.base, "the core output bytes during a read: %s" % self.rx[self.base:]

    def errors(self):
        return self.errs


@cocotb.test(timeout_time=200, timeout_unit="ms")
async def test_i2cs_af(dut):
    t = Target(dut)
    await i2c_controller.run(dut, "2_i2cs_af", t, 0x50,
                             lambda r: [r.randrange(256) for _ in range(r.randint(1, 4))],
                             lambda r: ([], r.randint(1, 4)))
