# SPDX-License-Identifier: Apache-2.0
"""Pair 6 (docs/outside_cores.md): nandland's SPI_Slave (mode 0) against
Keyer as the master, with each of the two firmwares the registration names
(test_6a_*: fw/spi_master.s, bit-banged; test_6b_*: fw/spi_ser_master.s,
the serializer's mode 3), on tile 0, both at 50 MHz.

SCK: 1 MHz, the top of the range section 3 of the registration gives for
this pair ("Keyer's 250 kHz to 1 MHz") and well inside the core's limit
(its clock at least four times SCK): spi_master.s with SPI_HZ = 1 MHz
(SPI_HALF 25), spi_ser_master.s with SER_T = 25 (SCK = clk / (2 T)).
KEYER_SPI_HZ overrides it (spi_master.s SPI_HZ; for spi_ser_master.s
SER_T = 25 MHz / KEYER_SPI_HZ).

The core is driven as its header and testbench do: i_TX_DV with the byte
to send, the first one while CS_n is high (it is preloaded on MISO when
CS_n falls), each next one on the o_RX_DV of the byte before (the
testbench loops RX_DV into TX_DV the same way).

Part A: twenty frames of 1 to 4 bytes: each a write (Keyer's MOSI bytes,
returned by the core's o_RX_Byte) and a read (the core's reply bytes,
returned by Keyer's outbox): twenty writes and twenty reads.
"""
import os

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

import outside as o

def hx(b):
    return bytes(b).hex()


SPI_HZ = int(os.environ.get("KEYER_SPI_HZ", "1000000"))


class Replies:
    """Feeds the core's i_TX_Byte: load() before a frame, then one byte per o_RX_DV."""

    def __init__(self, dut):
        self.dut = dut
        self.q = []
        self.rx = []
        dut.tx_dv.value = 0
        dut.tx_byte.value = 0

    async def pulse(self, b):
        await FallingEdge(self.dut.clk)
        self.dut.tx_byte.value = b
        self.dut.tx_dv.value = 1
        await FallingEdge(self.dut.clk)
        self.dut.tx_dv.value = 0

    async def load(self, data):
        self.q = list(data[1:])
        await self.pulse(data[0])

    async def run(self):
        d = self.dut
        while True:
            await RisingEdge(d.rx_dv)
            await ReadOnly()
            self.rx.append(int(d.rx_byte.value))
            if self.q:
                await self.pulse(self.q.pop(0))


async def run(dut, pair, fw):
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        if fw == "spi_master.s":
            prog, syms = o.assemble(fw, SPI_HZ=SPI_HZ)
            half = syms["SPI_HALF"]
        else:
            prog, syms = o.assemble(fw, SER_T=o.CLK_HZ // (2 * SPI_HZ))
            half = syms["SER_T"]
        rec.notes.append("%s, SCK half period %d cycles (%.3f MHz)" % (fw, half, o.CLK_HZ / 2e6 / half))
        dut._log.info(rec.notes[-1])
        await host.load_program(prog)
        await host.set_pc(0, syms["spi_init"])
        rep = Replies(dut)
        await o.release_core(dut)
        await host.run(0b01)
        await ClockCycles(dut.clk, 100)
        assert int(dut.csn.value) == 1, "CS_n not high once spi_init ran"
        cocotb.start_soon(rep.run())
        bad, frames = [], []
        for i in range(o.TRANSFERS):
            n = r.randint(1, 4)
            mosi = [r.randrange(256) for _ in range(n)]
            miso = [r.randrange(256) for _ in range(n)]
            frames.append(mosi)
            await rep.load(miso)                       # while CS_n is high
            base = len(rep.rx)
            await host.push(0, [n] + mosi)
            got = await host.pop(0, n, wait=True)
            await o.until(dut, lambda: len(rep.rx) >= base + n and int(dut.csn.value) == 1,
                          4 * 8 * 2 * half + 400, step=20, what="the frame to end")
            # every frame is checked and the run goes on, so that a failure
            # is reported with its pattern over all twenty frames
            if rep.rx[base:] == mosi:
                rec.ok("write (Keyer->core)")
            else:
                bad.append("frame %d write: Keyer sent %s, the core got %s" % (i, hx(mosi), hx(rep.rx[base:])))
            if got == miso:
                rec.ok("read (core->Keyer)")
            else:
                bits = "".join("{:08b}".format(b) for b in miso)
                late = bits[0] + bits[:-1]              # every bit one bit late, the first one twice
                late = [int(late[k:k + 8], 2) for k in range(0, len(late), 8)]
                bad.append("frame %d read: the core replied %s, Keyer got %s%s" % (
                    i, hx(miso), hx(got), " (= the reply's bits one bit late)" if got == late else ""))
            dut._log.info("frame %d: MOSI %s, MISO %s" % (i, hx(mosi), hx(miso)))
        await ClockCycles(dut.clk, 200)
        edges = dict(rise=int(dut.miso_at_rise.value), fall=int(dut.miso_at_fall.value),
                     other=int(dut.miso_other.value))
        rec.notes.append({"core MISO changes while selected, at SCK": edges})
        dut._log.info("the core's MISO changed at SCK rising edges %(rise)d times, falling %(fall)d, "
                      "elsewhere %(other)d" % edges)
        assert len(rep.rx) == sum(len(x) for x in frames), "the core received %d bytes" % len(rep.rx)
        assert (await host.levels())[1] == 0, "Keyer's outbox not empty at the end"
        if bad:
            rec.notes += bad
            raise AssertionError("%d of %d checks failed:\n  %s" % (len(bad), 2 * o.TRANSFERS, "\n  ".join(bad)))
    await o.run_pair(dut, pair, body)
