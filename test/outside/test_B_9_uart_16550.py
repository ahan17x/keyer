# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 9 (docs/outside_cores.md): the OpenCores 16550 sends,
Keyer's fw/uart.s receives through the crossbar; rows B1 to B3 (uart_b.py).
The 16550 as in Part A (divisor 27, 8N1, FIFOs on, polled; every LSR read
checked for errors). One cocotb test per row, each from a reset."""
import cocotb
from cocotb.triggers import ClockCycles

import uart_b
from test_9_uart_16550 import Uart16550

PAIR = "B_9_uart_16550"


class Core:
    def __init__(self, dut):
        self.dut = dut
        self.u = Uart16550(dut)
        self.rx = self.u.rx

    async def init(self):
        await self.u.init(27)
        assert (await self.u.lsr()) & 0x60 == 0x60, "16550 not idle after init"

    async def send(self, data):
        await self.u.send(data)

    async def wait_rx(self, n, limit):
        waited = 0
        while len(self.rx) < n:
            assert waited < limit, "the 16550 received %s, %d bytes expected" % (self.rx, n)
            await self.u.poll_rx()
            await ClockCycles(self.dut.clk, 200)
            waited += 200

    def errors(self):
        return ["LSR %02X" % v for v in self.u.lsr_errors]


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B1(dut):
    await uart_b.row(dut, PAIR, "B1", Core(dut))


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B2(dut):
    await uart_b.row(dut, PAIR, "B2", Core(dut))


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_B3(dut):
    await uart_b.row(dut, PAIR, "B3", Core(dut))
