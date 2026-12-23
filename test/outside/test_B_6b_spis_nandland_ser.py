# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 6b (docs/outside_cores.md): Keyer's fw/spi_ser_master.s
(serializer mode 3, SCK 1 MHz as in Part A) and nandland's SPI_Slave,
whose MISO reaches Keyer through the crossbar (partb.py); row B13. Pair 6b,
not 6a: fw/spi_master.s cannot pass a clean transfer with this core
(section 5, Part A).

The faulted transfer is a frame of two bytes each way from the seeded
generator. B13: MISO bit 3 (MSB first) of byte 0 inverted, from the middle
of the SCK high phase of bit 3 to the middle of that of bit 4 (one SCK
period, 50 cycles): the core changes MISO just after each SCK rising edge
and the serializer samples the last value before the falling edge
(SEMANTICS 15.8), so the window holds bit 3's sample and no other. SPI has
no check: Keyer gets a different byte. Then the next clean frame (1 to 4
bytes each way, seeded), checked as in Part A.
"""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o
import partb
from spis_nandland import SPI_HZ, Replies

PAIR = "B_6b_spis_nandland_ser"


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_B13(dut):
    async def body(rw):
        rw.update(fault="MISO bit 3 of byte 0 inverted", detectable=False, line="the core's MISO")
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("spi_ser_master.s", SER_T=o.CLK_HZ // (2 * SPI_HZ))
        half = syms["SER_T"]
        rw["sck_half_period"] = half
        await host.load_program(prog)
        await host.set_pc(0, syms["spi_init"])
        rig = partb.Rig(dut, host, ref=0)                 # ref: SCK, uio0
        await rig.setup()
        rep = Replies(dut)
        await o.release_core(dut)
        await host.run(0b01)
        await ClockCycles(dut.clk, 100)
        assert int(dut.csn.value) == 1
        cocotb.start_soon(rep.run())
        mosi = [r.randrange(256) for _ in range(2)]
        miso = [r.randrange(256) for _ in range(2)]

        async def frame(mosi, miso):
            await rep.load(miso)
            base = len(rep.rx)
            await host.push(0, [len(mosi)] + mosi)
            try:
                got = await host.pop(0, len(mosi), wait=True)
            except Exception as e:      # noqa: BLE001 - recorded as a hang
                got = "timeout: %s" % e
            await o.until(dut, lambda: len(rep.rx) >= base + len(mosi) and int(dut.csn.value) == 1,
                          4 * 8 * 2 * half + 400, step=20, what="the frame to end")
            await ClockCycles(dut.clk, 100)
            return dict(keyer=got, core=rep.rx[base:])

        async def transfer():
            return await frame(mosi, miso)

        res = await rig.measure(transfer)
        assert res == dict(keyer=miso, core=mosi), "the clean run: %s; MOSI %s, MISO %s" % (res, mosi, miso)
        rw["clean_run"] = "MOSI %s, MISO %s: both delivered" % (bytes(mosi).hex(), bytes(miso).hex())
        sck = rig.events.since("refpad", rig.t_m)
        rises = [c for c, v in sck if v == 1]
        start = rises[3] + half // 2
        width = rises[4] - rises[3]
        rw["chosen"] = dict(start_after_first_sck_rise=start - rig.fe_m, width=width)
        res = await rig.fault(transfer, start, width)
        rw["fault_cycles"] = rig.flipped
        kg = res["keyer"]
        rw["keyer_outbox"] = kg if isinstance(kg, str) else bytes(kg).hex()
        rw["keyer_report"] = "outbox %s (the core sent %s)" % (rw["keyer_outbox"], bytes(miso).hex())
        rw["core_report"] = "the core received %s on MOSI (Keyer sent %s)" % (bytes(res["core"]).hex(),
                                                                             bytes(mosi).hex())
        st = await host.status()
        rw["hung"] = isinstance(kg, str) or not st["running"][0]
        rw["reported"] = False
        n = r.randint(1, 4)
        mosi = [r.randrange(256) for _ in range(n)]
        miso = [r.randrange(256) for _ in range(n)]
        res = await frame(mosi, miso)
        lv = await host.levels()
        rw["next_clean"] = dict(mosi=bytes(mosi).hex(), core_got=bytes(res["core"]).hex(), miso=bytes(miso).hex(),
                                keyer_got=res["keyer"] if isinstance(res["keyer"], str) else bytes(res["keyer"]).hex(),
                                levels_after=lv)
        rw["next_clean_ok"] = res == dict(keyer=miso, core=mosi) and lv == [0, 0, 0, 0]
    await partb.run_row(dut, PAIR, "B13", body)
