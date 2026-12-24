# SPDX-License-Identifier: Apache-2.0
"""Part B for Keyer as the SPI slave (pairs 5 and 7): rows B10 to B12 of
docs/outside_cores.md section 2, on one of the master core's three outputs
through the crossbar (partb.py): MOSI (B10), SCK (B11), CS_n (B12).

Keyer runs fw/spi_slave.s as in Part A (replies queued in its inbox before
the frame, received bytes in its outbox). The faulted transfer is a frame
of two bytes each way from the seeded generator. Times come from its clean
run, read off Keyer's SCK and CS_n pads (rise k = the k-th SCK rising edge
of the frame, from 0). The faults are in byte 1, around rise 11 (its bit 3,
MSB first): the frame's middle, and late enough for fault_at.s's shortest
delay (80 cycles; byte 0's bit 3 comes 70 cycles after CS_n falls):
  B10  MOSI bit 3 of byte 1 inverted: from the middle of the
       SCK low before rise 11, for one SCK period (20 cycles at clk / 20;
       fault_at.s's shortest landed width is 22, so 22, centred on that
       period: the neighbouring bits' sampling instants are outside it);
  B11  one extra SCK pulse inside byte 1: 24 cycles high, centred in the
       SCK low phase before rise 11. At Part A's clk / 20 the low phase is
       10 cycles, too short to hold a pulse fault_at.s can make (22 at
       least) with Keyer's 10-cycle minimum on each side, so B11 runs the
       master at clk / 100 (low phase 50: 13 low, 24 high, 13 low). With
       SCK passed through, the top delays MOSI and CS_n by the same two
       cycles (its comment says why);
  B12  CS_n high inside byte 1, over rise 11, for one bit time: the same
       window as B10 (22 cycles).
Then the next clean frame (1 to 4 bytes each way, seeded), checked as in
Part A.

The pair gives a master core with async init(half) and async frame(mosi)
-> the bytes the core received on MISO (returns once CS_n is high again).
"""
from cocotb.triggers import ClockCycles

import outside as o
import partb

MIN_W = 22            # fault_at.s's shortest landed width (16 asked + its overhead)
PULSE = 24
SEL = {"B10": 0, "B11": 1, "B12": 2}
ROWS = {
    "B10": dict(fault="MOSI bit 3 of byte 1 inverted", detectable=False),
    "B11": dict(fault="one extra %d-cycle SCK pulse inside byte 1 (SCK at clk / 100)" % PULSE,
                detectable=False),
    "B12": dict(fault="CS_n high for one bit time inside byte 1", detectable=False),
}


async def row(dut, pair, rid, core, half):
    async def body(rw):
        rw.update(ROWS[rid])
        rw["line"] = ["MOSI", "SCK", "CS_n"][SEL[rid]]
        rw["sck_half_period"] = half
        dut.sel.value = SEL[rid]
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("spi_slave.s")
        await host.load_program(prog)
        await host.set_pc(0, syms["ss_init"])
        rig = partb.Rig(dut, host, ref=13, extra=["sck_k", "csn_k"])     # ref: CS_n, ui5
        await rig.setup()
        await host.run(0b01)
        await o.release_core(dut)
        await core.init(half)
        mosi = [r.randrange(256) for _ in range(2)]
        miso = [r.randrange(256) for _ in range(2)]

        async def transfer():
            await host.push(0, miso)
            got = await core.frame(mosi)
            await ClockCycles(dut.clk, 200)
            kg = await host.pop(0)
            lv = await host.levels()
            return dict(keyer=kg, core=got, inbox_left=lv[0])

        res = await rig.measure(transfer)
        assert res == dict(keyer=mosi, core=miso, inbox_left=0), \
            "the clean run: %s; MOSI %s, MISO %s" % (res, mosi, miso)
        rw["clean_run"] = "MOSI %s, MISO %s: both delivered" % (bytes(mosi).hex(), bytes(miso).hex())
        t_cs = rig.events.since("csn_k", rig.t_m)[0][0]
        sck = rig.events.since("sck_k", t_cs)
        rises = [c for c, v in sck if v == 1]
        falls = [c for c, v in sck if v == 0]
        k = 11                                  # byte 1, bit 3
        fb = max(f for f in falls if f < rises[k])
        if rid == "B11":
            low = rises[k] - fb
            start, width = fb + (low - PULSE) // 2, PULSE
            rw["sck_low_phase"] = low
        else:
            period = rises[k + 1] - rises[k]
            width = max(period, MIN_W)
            start = (fb + rises[k]) // 2 - (width - period) // 2
            rw["sck_period"] = period
        rw["chosen"] = dict(start_after_cs_fall=start - rig.fe_m, width=width,
                            rise11_after_cs_fall=rises[k] - rig.fe_m)
        res = await rig.fault(transfer, start, width)
        rw["fault_cycles"] = rig.flipped
        rw["keyer_outbox"] = bytes(res["keyer"]).hex()
        rw["keyer_inbox_left"] = res["inbox_left"]
        rw["core_report"] = "the core received %s on MISO (Keyer's replies %s)" % (
            bytes(res["core"]).hex(), bytes(miso).hex())
        rw["keyer_report"] = "outbox %s (MOSI was %s), %d reply bytes left in the inbox" % (
            rw["keyer_outbox"], bytes(mosi).hex(), res["inbox_left"])
        st = await host.status()
        rw["hung"] = not st["running"][0]
        rw["reported"] = False
        # the next clean frame, as in Part A
        n = r.randint(1, 4)
        mosi = [r.randrange(256) for _ in range(n)]
        miso = [r.randrange(256) for _ in range(n)]
        dut._log.info("next clean frame: MOSI %s, MISO %s" % (bytes(mosi).hex(), bytes(miso).hex()))
        await host.push(0, miso)
        got = await core.frame(mosi)
        dut._log.info("next clean frame: the core got %s" % bytes(got).hex())
        await ClockCycles(dut.clk, 2000)
        kg = await host.pop(0)              # every byte has long arrived (the slave pushes at the byte's end)
        lv = await host.levels()
        st = await host.status()
        rw["next_clean_thread"] = dict(running=st["running"][0], blocked=st["blocked"][0])
        holds = []
        for c, v in rig.events.since("csn_k", rig.t_m):
            if v == 1:
                f = [x for x, w in rig.events.since("sck_k", rig.t_m) if w == 0 and x < c]
                if f:
                    holds.append(c - f[-1])
        rw["cs_hold_after_last_sck_fall"] = holds     # every frame of the row, in order
        rw["next_clean"] = dict(mosi=bytes(mosi).hex(), keyer_got=bytes(kg).hex(), miso=bytes(miso).hex(),
                                core_got=bytes(got).hex(), levels_after=lv)
        rw["next_clean_ok"] = kg == mosi and got == miso and lv[0] == 0 and lv[1] == 0
    await partb.run_row(dut, pair, rid, body)
