# SPDX-License-Identifier: Apache-2.0
"""Pair 9 (docs/outside_cores.md): the OpenCores 16550 (olofk/uart16550
uart_top) and Keyer's fw/uart.s (tile 0), 8N1 at 115200 baud, both at 50 MHz.

The 16550 is driven like a 16550 driver, polled (IER = 0): LCR = 0x83,
divisor latch 27 (50 MHz / (16 * 115200) = 27.1: 115741 baud, +0.47%),
LCR = 0x03 (8N1), FCR = 0x07 (FIFOs on and cleared, RX trigger 1); send by
writing THR while LSR.THRE (bit 5) is set; receive by reading RBR while
LSR.DR (bit 0) is set. Every LSR read is checked for OE, PE, FE, BI and
the FIFO error bit (bits 1 to 4 and 7).

Part A as pair 8: twenty transfers in each direction, full duplex, 1 to 4
bytes each from the seeded generator.
"""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o

PAIR = "9_uart_16550"
BIT = 434
THR = RBR = DLL = 0
DLM = 1
FCR = 2
LCR = 3
LSR = 5
LSR_ERR = 0x9E


class Uart16550:
    def __init__(self, dut):
        self.wb = o.Wishbone(dut)
        self.lsr_errors = []
        self.rx = []

    async def lsr(self):
        v = await self.wb.read(LSR)
        if v & LSR_ERR:
            self.lsr_errors.append(v)
        return v

    async def init(self, divisor):
        await self.wb.write(LCR, 0x83)
        await self.wb.write(DLL, divisor & 0xFF)
        await self.wb.write(DLM, divisor >> 8)
        await self.wb.write(LCR, 0x03)
        await self.wb.write(FCR, 0x07)
        assert await self.wb.read(LCR) == 0x03

    async def send(self, data):
        for b in data:
            while not (await self.lsr()) & 0x20:
                pass
            await self.wb.write(THR, b)

    async def poll_rx(self):
        while (await self.lsr()) & 0x01:
            self.rx.append(await self.wb.read(RBR))


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def test_uart_16550(dut):
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        u = Uart16550(dut)
        prog, syms = o.assemble("uart.s")
        assert syms["BAUD_DIV"] == BIT, syms["BAUD_DIV"]
        await host.load_program(prog)
        await host.set_pc(1, syms["rx_init"])
        await host.run(0b11)
        await ClockCycles(dut.clk, 50)
        assert int(dut.uo_out.value[2]) == 1          # Keyer's TX idles high
        await o.release_core(dut)
        await u.init(27)
        assert (await u.lsr()) & 0x60 == 0x60, "16550 not idle after init"

        sent = 0
        for i in range(o.TRANSFERS):
            k2c = [r.randrange(256) for _ in range(r.randint(1, 4))]
            c2k = [r.randrange(256) for _ in range(r.randint(1, 4))]
            base = len(u.rx)
            sent += len(k2c)
            await host.push(0, k2c)
            await u.send(c2k)
            limit = (max(len(k2c), len(c2k)) + 3) * 10 * BIT

            async def core_side():
                waited = 0
                while len(u.rx) < base + len(k2c):
                    assert waited < limit, "transfer %d: the 16550 received %s of %s" % (i, u.rx[base:], k2c)
                    await u.poll_rx()
                    await ClockCycles(dut.clk, 200)
                    waited += 200
            cs = cocotb.start_soon(core_side())
            # fw/uart.s marks its stream (termios PARMRK): a data byte 0xFF arrives as 0xFF 0xFF
            want = [b for x in c2k for b in ([x, x] if x == 0xFF else [x])]
            got = await host.pop(1, len(want), wait=True)
            await cs
            assert got == want, "transfer %d core->Keyer: sent %s, Keyer got %s" % (i, c2k, got)
            rec.ok("core->Keyer")
            assert u.rx[base:] == k2c, "transfer %d Keyer->core: sent %s, core got %s" % (i, k2c, u.rx[base:])
            rec.ok("Keyer->core")
            dut._log.info("transfer %d: Keyer->core %s, core->Keyer %s" % (i, bytes(k2c).hex(), bytes(c2k).hex()))
        await ClockCycles(dut.clk, 2 * 10 * BIT)
        await u.poll_rx()
        assert len(u.rx) == sent, "the 16550 received %d bytes, %d were sent" % (len(u.rx), sent)
        extra = await host.pop(1)
        assert extra == [], "Keyer received bytes nobody sent: %s" % extra
        lsr = await u.lsr()
        assert lsr & 0x60 == 0x60, "16550 transmitter not empty at the end: LSR %02X" % lsr
        assert u.lsr_errors == [], "16550 LSR reported errors: %s" % ["%02X" % v for v in u.lsr_errors]
    await o.run_pair(dut, PAIR, body)
