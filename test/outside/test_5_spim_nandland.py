# SPDX-License-Identifier: Apache-2.0
"""Pair 5 (docs/outside_cores.md): nandland's SPI_Master_With_Single_CS
(mode 0, CLKS_PER_HALF_BIT 10: SCK 2.5 MHz, clk / 20) and Keyer's
fw/spi_slave.s (tile 0), both at 50 MHz.

Part A: twenty frames of 1 to 4 bytes. SPI is full duplex, so every frame
is a write (the core's MOSI bytes, which Keyer's outbox must return) and
a read (Keyer's reply bytes, queued in its inbox before the frame, which
the core's o_RX_Byte must return): twenty writes and twenty reads. The
core is driven as its header says: i_TX_Count, then one i_TX_DV pulse per
byte while o_TX_Ready.
"""
import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

import outside as o

PAIR = "5_spim_nandland"


async def frame(dut, data):
    dut.tx_count.value = len(data)
    for b in data:
        while True:
            await FallingEdge(dut.clk)
            if int(dut.tx_ready.value):
                break
        dut.tx_byte.value = b
        dut.tx_dv.value = 1
        await FallingEdge(dut.clk)
        dut.tx_dv.value = 0


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def test_spim_nandland(dut):
    async def body(rec):
        r = o.rng()
        dut.tx_dv.value = 0
        dut.tx_count.value = 0
        dut.tx_byte.value = 0
        host = await o.start(dut)
        prog, syms = o.assemble("spi_slave.s")
        await host.load_program(prog)
        await host.set_pc(0, syms["ss_init"])
        await host.run(0b01)
        await o.release_core(dut)
        core_rx = []
        cocotb.start_soon(o.watch_strobe(dut.rx_dv, dut.rx_byte, core_rx))
        for i in range(o.TRANSFERS):
            n = r.randint(1, 4)
            mosi = [r.randrange(256) for _ in range(n)]
            miso = [r.randrange(256) for _ in range(n)]
            await host.push(0, miso)                    # the replies, before the frame
            base = len(core_rx)
            await frame(dut, mosi)
            await o.until(dut, lambda: len(core_rx) >= base + n and int(dut.csn.value) == 1,
                          (n + 2) * 8 * 2 * 10 + 200, step=20, what="the frame to end")
            got = await host.pop(0, n, wait=True)
            assert got == mosi, "frame %d write: the core sent %s, Keyer got %s" % (i, mosi, got)
            rec.ok("write (core->Keyer)")
            assert core_rx[base:] == miso, "frame %d read: Keyer replied %s, the core got %s" % (i, miso, core_rx[base:])
            rec.ok("read (Keyer->core)")
            dut._log.info("frame %d: MOSI %s, MISO %s" % (i, bytes(mosi).hex(), bytes(miso).hex()))
            await ClockCycles(dut.clk, 40)
        o.spi_timing_note(dut, rec)
        lv = await host.levels()
        assert lv[0] == 0 and lv[1] == 0, "Keyer's inbox/outbox not empty at the end: %s" % lv
    await o.run_pair(dut, PAIR, body, diag=o.spi_timing_note)
