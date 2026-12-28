"""The Tang Primer 25K wrapper's UART-to-SPI bridge in simulation (RTL):
tools/keyerhost.py's BridgeTransport speaks to it over the wrapper's UART
pins at the bitstream's bit time, and drives the chip behind it. Run by
`make -f Makefile.bridge` (fpga/tangprimer25k/README.md).

With PLL60=1 the wrapper is the 60 MHz build's (keyer_tangprimer25k_pll60
behind sim_plla.v): the UART here still counts the 50 MHz input clock, 434
clocks a bit, against the bridge's 521 clocks of 60 MHz (CPB x 6 / 5), so
the two bit times meet as they do on the board; the chip is told 60 MHz;
and the reset is checked to hold until the PLL's lock.

SPDX-License-Identifier: Apache-2.0
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from cocotb.utils import get_sim_time

import keyerhost as kh
from keyer_isa import ISA_VERSION

CLOCK_NS = 20                  # 50 MHz
PLL60 = os.environ.get("PLL60") == "1"
CORE_HZ = 60_000_000 if PLL60 else 10**9 // CLOCK_NS


class Uart:
    """Both directions of the bridge's serial port, 8N1, cpb clocks per bit."""

    def __init__(self, dut):
        self.dut, self.cpb = dut, int(dut.CPB.value)
        self.got = bytearray()
        self.framing_errors = 0
        cocotb.start_soon(self._rx())

    async def send(self, data):
        for b in bytes(data):
            for bit in [0] + [(b >> k) & 1 for k in range(8)] + [1]:
                self.dut.uart_rx.value = bit
                await ClockCycles(self.dut.clk, self.cpb)

    async def _rx(self):
        while True:
            await FallingEdge(self.dut.uart_tx)
            await ClockCycles(self.dut.clk, self.cpb // 2)
            if int(self.dut.uart_tx.value):
                continue                                 # a glitch, not a start bit
            b = 0
            for k in range(8):
                await ClockCycles(self.dut.clk, self.cpb)
                b |= int(self.dut.uart_tx.value) << k
            await ClockCycles(self.dut.clk, self.cpb)
            if not int(self.dut.uart_tx.value):
                self.framing_errors += 1
            self.got.append(b)

    async def recv(self, n, limit_bytes=8):
        """n bytes, or KeyerTimeout after (n + limit_bytes) byte times of silence."""
        for _ in range((n + limit_bytes) * 10):
            if len(self.got) >= n:
                break
            await ClockCycles(self.dut.clk, self.cpb)
        if len(self.got) < n:
            raise kh.KeyerTimeout("bridge sim: %d of %d bytes" % (len(self.got), n))
        out, self.got[:] = bytes(self.got[:n]), self.got[n:]
        return out


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    dut.uart_rx.value = 1
    dut.s1.value = 0
    dut.s2.value = 0
    dut.j6_ui.value = 0
    await ClockCycles(dut.clk, 300)                      # the power-on reset counter
    if PLL60 and not int(dut.pll_lock.value):
        # the first test only (the simulator is not restarted between tests,
        # so the PLL locks once): the power-on count (255 clocks of 60 MHz)
        # is over, the model's PLL has not locked, and the board and the
        # chip are still in reset
        assert int(dut.dut.u_board.por.value) == 0xFF
        assert (int(dut.sys_rst_n.value), int(dut.chip_rst.value)) == (0, 0)
        await RisingEdge(dut.pll_lock)
        assert int(dut.sys_rst_n.value) == 0
        await RisingEdge(dut.sys_rst_n)
        await ClockCycles(dut.clk, 4)
    uart = Uart(dut)

    async def wait_us(us):
        await ClockCycles(dut.clk, max(1, us * 1000 // CLOCK_NS))
    # the Dock's clock (50 MHz), not keyerhost's default, the chip's 60 MHz (D-066)
    return uart, kh.KeyerHost(kh.BridgeTransport(uart.send, uart.recv, wait_us, clock_hz=CORE_HZ))


@cocotb.test()
async def test_bridge_identify_and_flags(dut):
    """'I' answers K B version flags; a stray byte sets flag bit 1; 'I' clears it."""
    uart, host = await start(dut)
    assert await host.t.identify() == (1, 0)
    await uart.send(b"?")
    assert await host.t.identify() == (1, 2)
    assert await host.t.identify() == (1, 0)
    assert uart.framing_errors == 0


@cocotb.test()
async def test_bridge_reset_and_selftests(dut):
    """The driver's self-tests through the bridge (ID, all 256 program words,
    PCs, FIFO echo, capture and replay), after a bridge reset that keeps CS_n
    high from at least two clocks before the chip's reset is released
    (SEMANTICS 10.1)."""
    uart, host = await start(dut)
    since_csn_fell, worst = [0], [None]

    async def watch():
        while True:
            await RisingEdge(dut.core_clk if PLL60 else dut.clk)
            since_csn_fell[0] = since_csn_fell[0] + 1 if int(dut.spi_csn.value) else 0
            if int(dut.chip_rst.value) == 0:
                pending[0] = True
            elif pending[0]:
                pending[0] = False
                worst[0] = since_csn_fell[0] if worst[0] is None else min(worst[0], since_csn_fell[0])
    pending = [False]
    cocotb.start_soon(watch())
    await host.reset()
    assert worst[0] is not None and worst[0] >= 2, worst
    assert await kh.selftest_all(host) == ISA_VERSION
    await host.reset()
    assert await host.id() == (kh.ID_BYTE, ISA_VERSION)
    assert worst[0] >= 2, worst
    assert uart.framing_errors == 0
    assert await host.t.identify() == (1, 0)              # no answer byte dropped, no stray byte


if PLL60:
    @cocotb.test()
    async def test_pll60_core_clock(dut):
        """600 core clocks take the time of 500 clocks of the 50 MHz input
        (10 us): the wrapper's PLL parameters give 6/5 by the formula of
        sim_plla.v. A check of the parameters against that formula, not of
        the FPGA's PLL."""
        await start(dut)
        await RisingEdge(dut.core_clk)
        t0 = get_sim_time("ps")
        await ClockCycles(dut.core_clk, 600)
        took = get_sim_time("ps") - t0
        assert abs(took - 500 * CLOCK_NS * 1000) <= 1000, took
