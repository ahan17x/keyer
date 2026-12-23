# SPDX-License-Identifier: Apache-2.0
"""Pair 1 (docs/outside_cores.md): alexforencich's i2c_master as the
controller, Keyer's fw/i2c_slave.s as the target (i2c_target.py has the
transfers). The core: prescale = Fclk / (FI2Cclk * 4) = 125 for 100 kHz
(its header), commands on s_axis_cmd, write data on s_axis_data (tlast on
the last byte), read data from m_axis_data (tready held 1). An error is a
missed_ack strobe (counted in the top).

A write: one write_multiple command with start and stop. A read: a write
command with start for the pointer byte, then read commands (start on the
first: the repeated START; stop on the last, which the core NACKs).
"""
import cocotb
from cocotb.triggers import ClockCycles

import i2c_target
import outside as o


class Ctrl:
    def __init__(self, dut):
        self.dut = dut
        self.rx = []

    async def init(self):
        d = self.dut
        for s in (d.cmd_valid, d.cmd_start, d.cmd_read, d.cmd_write, d.cmd_write_multiple, d.cmd_stop,
                  d.s_tvalid, d.s_tlast):
            s.value = 0
        d.cmd_address.value = 0
        d.s_tdata.value = 0
        cocotb.start_soon(o.watch_strobe(d.m_tvalid, d.m_tdata, self.rx))

    async def cmd(self, addr, start=0, read=0, write=0, multiple=0, stop=0):
        d = self.dut
        await o.handshake(d.clk, d.cmd_valid, d.cmd_ready, {
            d.cmd_address: addr, d.cmd_start: start, d.cmd_read: read, d.cmd_write: write,
            d.cmd_write_multiple: multiple, d.cmd_stop: stop})

    async def data(self, data):
        d = self.dut
        for k, b in enumerate(data):
            await o.handshake(d.clk, d.s_tvalid, d.s_tready, {d.s_tdata: b, d.s_tlast: int(k == len(data) - 1)})

    async def idle(self):
        await o.until(self.dut, lambda: not int(self.dut.busy.value) and not int(self.dut.bus_active.value),
                      200_000, step=50, what="the controller to finish")

    async def write(self, addr, data):
        cocotb.start_soon(self.cmd(addr, start=1, multiple=1, stop=1))
        await self.data(data)
        await ClockCycles(self.dut.clk, 10)
        await self.idle()

    async def read(self, addr, ptr, n):
        base = len(self.rx)
        await self.cmd(addr, start=1, write=1)
        await self.data([ptr])
        for k in range(n):
            await self.cmd(addr, start=int(k == 0), read=1, stop=int(k == n - 1))
        await o.until(self.dut, lambda: len(self.rx) >= base + n, 200_000, step=50, what="the read bytes")
        await self.idle()
        return self.rx[base:]

    def errors(self):
        n = int(self.dut.n_missed_ack.value)
        return ["missed_ack x%d" % n] if n else []


@cocotb.test(timeout_time=200, timeout_unit="ms")
async def test_i2cm_af(dut):
    await i2c_target.run(dut, "1_i2cm_af", Ctrl(dut))
