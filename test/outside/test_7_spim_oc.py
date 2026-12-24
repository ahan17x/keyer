# SPDX-License-Identifier: Apache-2.0
"""Pair 7 (docs/outside_cores.md): the OpenCores SPI master (freecores/spi
spi_top) and Keyer's fw/spi_slave.s (tile 0), both at 50 MHz.

The core is driven through its Wishbone registers as its documentation
(doc/src/spi.doc) and its testbench lay out: DIVIDER = 9 (f_sclk =
f_clk / ((DIVIDER + 1) * 2) = 2.5 MHz, clk / 20, the fastest Keyer's
slave allows), SS = 1, CTRL = ASS | TX_NEGEDGE | CHAR_LEN (mode 0: MOSI
changes on the falling edge, MISO sampled on the rising edge, slave
select automatic), the frame's bytes MSB first in TX0, then CTRL with GO;
wait until GO reads 0, read RX0.

Part A: twenty frames of 1 to 4 bytes (one transfer of 8 to 32 bits),
each a write (MOSI bytes, returned by Keyer's outbox) and a read (Keyer's
reply bytes, read from RX0): twenty writes and twenty reads.
"""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o

PAIR = "7_spim_oc"
RX0 = TX0 = 0x00
CTRL, DIVIDER, SS = 0x10, 0x14, 0x18
GO, LSB, TX_NEG, RX_NEG, ASS = 1 << 8, 1 << 11, 1 << 10, 1 << 9, 1 << 13


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def test_spim_oc(dut):
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        wb = o.Wishbone(dut)
        prog, syms = o.assemble("spi_slave.s")
        await host.load_program(prog)
        await host.set_pc(0, syms["ss_init"])
        await host.run(0b01)
        await o.release_core(dut)
        # ASS before SS: with ASS clear, a set SS bit drives its slave
        # select low at once (spi_top.v ss_pad_o), which would start a frame
        await wb.write(CTRL, ASS | TX_NEG | 8)
        await wb.write(DIVIDER, 9)
        await wb.write(SS, 1)
        assert int(dut.csn.value) == 1
        assert await wb.read(DIVIDER) == 9
        for i in range(o.TRANSFERS):
            n = r.randint(1, 4)
            mosi = [r.randrange(256) for _ in range(n)]
            miso = [r.randrange(256) for _ in range(n)]
            await host.push(0, miso)                    # the replies, before the frame
            word = int.from_bytes(bytes(mosi), "big")
            ctrl = ASS | TX_NEG | (8 * n)
            await wb.write(CTRL, ctrl)
            await wb.write(TX0, word)
            await wb.write(CTRL, ctrl | GO)
            waited = 0
            while (await wb.read(CTRL)) & GO:
                waited += 1
                assert waited < 2000, "frame %d: GO never cleared" % i
            got_rx = await wb.read(RX0)
            mask = (1 << (8 * n)) - 1
            core_got = list((got_rx & mask).to_bytes(n, "big"))
            await ClockCycles(dut.clk, 40)              # CS_n high time between frames
            got = await host.pop(0, n, wait=True)
            assert got == mosi, "frame %d write: the core sent %s, Keyer got %s" % (i, mosi, got)
            rec.ok("write (core->Keyer)")
            assert core_got == miso, "frame %d read: Keyer replied %s, the core got %s" % (i, miso, core_got)
            rec.ok("read (Keyer->core)")
            dut._log.info("frame %d: MOSI %s, MISO %s" % (i, bytes(mosi).hex(), bytes(miso).hex()))
        o.spi_timing_note(dut, rec)
        lv = await host.levels()
        assert lv[0] == 0 and lv[1] == 0, "Keyer's inbox/outbox not empty at the end: %s" % lv
    await o.run_pair(dut, PAIR, body, diag=o.spi_timing_note)
