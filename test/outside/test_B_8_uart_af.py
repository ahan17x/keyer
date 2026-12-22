# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 8 (docs/outside_cores.md): alexforencich's uart sends,
Keyer's fw/uart.s receives through the crossbar; rows B1 to B3 (uart_b.py).
One cocotb test per row, each from a reset."""
import cocotb

import outside as o
import uart_b
from test_8_uart_af import axis_send

PAIR = "B_8_uart_af"


class Core:
    def __init__(self, dut):
        self.dut = dut
        self.rx = []
        dut.s_tvalid.value = 0
        dut.s_tdata.value = 0

    async def init(self):
        cocotb.start_soon(o.watch_strobe(self.dut.m_tvalid, self.dut.m_tdata, self.rx))

    async def send(self, data):
        await axis_send(self.dut, data)

    async def wait_rx(self, n, limit):
        await o.until(self.dut, lambda: len(self.rx) >= n, limit, what="the core to receive")

    def errors(self):
        d = self.dut
        e = []
        if int(d.n_frame_err.value):
            e.append("rx_frame_error x%d" % int(d.n_frame_err.value))
        if int(d.n_overrun_err.value):
            e.append("rx_overrun_error x%d" % int(d.n_overrun_err.value))
        return e


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B1(dut):
    await uart_b.row(dut, PAIR, "B1", Core(dut))


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B2(dut):
    await uart_b.row(dut, PAIR, "B2", Core(dut))


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B3(dut):
    await uart_b.row(dut, PAIR, "B3", Core(dut))
