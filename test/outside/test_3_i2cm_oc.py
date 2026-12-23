# SPDX-License-Identifier: Apache-2.0
"""Pair 3 (docs/outside_cores.md): the OpenCores I2C controller
(i2c_master_top) as the controller, Keyer's fw/i2c_slave.s as the target
(i2c_target.py has the transfers).

The core is driven through its Wishbone registers as its specification
(doc/src/I2C_specs.doc) and its testbench do: PRER = clk / (5 * SCL) - 1 =
99 for 100 kHz, CTR = 0x80 (core enabled, no interrupt, its slave mode
off); each byte is TXR then CR (STA, STO, RD, WR, ACK bits), then SR is
polled until TIP clears. Errors: SR.RxACK set after a byte the target
must ACK, SR.AL (arbitration lost).
"""
import cocotb

import i2c_target
import outside as o

PRERLO, PRERHI, CTR, TXR, CR = 0, 1, 2, 3, 4
RXR = 3
SR = 4
STA, STO, RD, WR, NACK = 0x80, 0x40, 0x20, 0x10, 0x08
TIP, AL, RXACK, BUSY = 0x02, 0x20, 0x80, 0x40


class Ctrl:
    def __init__(self, dut):
        self.dut = dut
        self.errs = []

    async def init(self):
        self.wb = o.Wishbone(self.dut)
        await self.wb.write(PRERLO, 99)
        await self.wb.write(PRERHI, 0)
        await self.wb.write(CTR, 0x80)
        assert await self.wb.read(CTR) == 0x80

    async def cmd(self, cr, what, expect_ack=True):
        await self.wb.write(CR, cr)
        n = 0
        while True:
            sr = await self.wb.read(SR)
            if not sr & TIP:
                break
            n += 1
            assert n < 100_000, "TIP never cleared (%s)" % what
        if sr & AL:
            self.errs.append("arbitration lost at %s" % what)
        if expect_ack and sr & RXACK:
            self.errs.append("no ACK at %s" % what)
        return sr

    async def byte(self, b, cr, what):
        await self.wb.write(TXR, b)
        await self.cmd(cr | WR, what)

    async def stop_done(self):
        n = 0
        while (await self.wb.read(SR)) & BUSY:
            n += 1
            assert n < 100_000, "the bus stayed busy after STOP"

    async def write(self, addr, data):
        await self.byte(addr << 1, STA, "address + W")
        for k, b in enumerate(data):
            await self.byte(b, STO if k == len(data) - 1 else 0, "write byte %d" % k)
        await self.stop_done()

    async def read(self, addr, ptr, n):
        await self.byte(addr << 1, STA, "address + W")
        await self.byte(ptr, 0, "pointer")
        await self.byte((addr << 1) | 1, STA, "address + R (repeated START)")
        got = []
        for k in range(n):
            last = k == n - 1
            await self.cmd(RD | ((NACK | STO) if last else 0), "read byte %d" % k, expect_ack=False)
            got.append(await self.wb.read(RXR))
        await self.stop_done()
        return got

    def errors(self):
        return self.errs


@cocotb.test(timeout_time=200, timeout_unit="ms")
async def test_i2cm_oc(dut):
    await i2c_target.run(dut, "3_i2cm_oc", Ctrl(dut))
