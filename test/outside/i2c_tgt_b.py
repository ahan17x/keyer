# SPDX-License-Identifier: Apache-2.0
"""Part B for Keyer as the I2C target (pairs 1 and 3): rows B8 and B9 of
docs/outside_cores.md section 2, on the controller core's drive of SDA
(B8) or SCL (B9), through the crossbar (partb.py).

Keyer runs fw/i2c_slave.s as in Part A (i2c_target.py: the table, the
host applying each written (pointer, byte) pair). The faulted transfer is a
write (START, 0x50 + W, pointer, 1 to 4 data bytes, STOP) from the seeded
generator. Times come from its clean run, read off the bus lines:
  B8  bit 3 (MSB first) of the address byte, inverted from the middle of
      the SCL low before its rising edge to the middle of the SCL low
      after it: the address becomes 0x58, Keyer is not addressed and does
      not ACK (the protocol's answer; nothing for Keyer to report);
  B9  one extra low pulse on SCL, 24 cycles (fault_at.s's shortest width
      is 16 asked, 22 landed), centred in the SCL high phase of bit 3 of
      the first data byte: Keyer's slave sees one more clock than the
      controller sent (it needs 16 cycles low and high, so it counts it).
Then the next clean transfer: a write and a read, checked as in Part A.

The pair gives a controller as i2c_target.py describes (init, write,
read, errors).
"""
import cocotb
from cocotb.triggers import ClockCycles, with_timeout

import i2c_target
import outside as o
import partb
from i2c_ctrl_b import bit_window, rises_after_last_start

ADDR = 0x50
PULSE = 24
ROWS = {
    "B8": dict(fault="bit 3 of the controller's address byte inverted", detectable=False),
    "B9": dict(fault="one extra %d-cycle low pulse on SCL inside the first data byte" % PULSE,
               detectable=False),
}


async def row(dut, pair, rid, ctrl):
    async def body(rw):
        rw.update(ROWS[rid])
        rw["line"] = "the controller's SCL drive" if rid == "B9" else "the controller's SDA drive"
        dut.sel.value = 1 if rid == "B9" else 0
        r = o.rng()
        host = await o.start(dut)
        t = i2c_target.Target(dut, host)
        await t.load(r)
        await o.release_core(dut)
        await ctrl.init()
        rig = partb.Rig(dut, host, ref=2, extra=["scl", "sda", "ksda"])
        await rig.setup()
        ptr = r.randrange(t.n)
        data = [r.randrange(256) for _ in range(r.randint(1, 4))]
        want = []
        for j, b in enumerate(data):
            want += [(ptr + j) % t.n, b]

        async def bus_idle(limit):
            """Both lines high for 2000 cycles; False after `limit` cycles."""
            quiet, waited = 0, 0
            while quiet < 2000:
                if int(dut.scl.value) and int(dut.sda.value):
                    quiet += 100
                else:
                    quiet = 0
                if waited >= limit:
                    return False
                await ClockCycles(dut.clk, 100)
                waited += 100
            return True

        def longest_low(ev, t0):
            longest, fall = 0, None
            for c, v in ev:
                if v == 0:
                    fall = c
                elif fall is not None:
                    longest, fall = max(longest, c - fall), None
            return longest

        async def transfer():
            note = None
            t0 = partb.cycle()
            try:
                await with_timeout(ctrl.write(ADDR, [ptr] + data), 20, "ms")
            except Exception as e:      # noqa: BLE001 - the core's side, recorded
                note = "the controller's write did not finish: %s: %s" % (type(e).__name__, e)
            idle = await bus_idle(45 * o.CLK_HZ // 1000)
            got = await host.pop(0)
            pairs = list(zip(got[0::2], got[1::2]))
            applied = None
            if pairs:
                try:
                    await t.apply(pairs)
                    applied = True
                except AssertionError as e:
                    applied = "FAILED: %s" % e
            sda = rig.events.since("sda", t0)
            ch = rig.events.since("scl", t0) + sda
            return dict(got=got, idle=idle, note=note, applied=applied,
                        bus_busy_cycles=max(c for c, _ in ch) - t0 if ch else 0,
                        longest_sda_low=longest_low(sda, t0),
                        longest_keyer_sda_low=longest_low(rig.events.since("ksda", t0), t0))

        e0 = list(ctrl.errors())
        res = await rig.measure(transfer)
        rw["clean_bus_busy_cycles"] = res["bus_busy_cycles"]
        assert res["got"] == want and res["idle"] and res["note"] is None and ctrl.errors() == e0, \
            "the clean run: %s, want %s, controller errors %s" % (res, want, ctrl.errors())
        rw["clean_run"] = "Keyer pushed %s" % res["got"]
        ev = rig.events
        rises, falls = rises_after_last_start(ev.since("scl", rig.t_m), ev.since("sda", rig.t_m), rig.t_m)
        if rid == "B8":
            start, width = bit_window(rises, falls, 4)       # rise 4: address bit 3
        else:
            k = 9 + 9 + 4                                   # rise 22: bit 3 of the first data byte
            hi = rises[k - 1]
            lo = min(f for f in falls if f > hi)
            start, width = (hi + lo) // 2 - PULSE // 2, PULSE
            rw["scl_high_phase"] = (hi - rig.fe_m, lo - hi)
        rw["chosen"] = dict(start_after_first_scl_fall=start - rig.fe_m, width=width)
        e1 = list(ctrl.errors())

        async def between():
            nonlocal e1
            e1 = list(ctrl.errors())
        res = await rig.fault(transfer, start, width, between=between)
        rw["fault_cycles"] = rig.flipped
        new_err = ctrl.errors()[len(e1):] if isinstance(ctrl.errors(), list) else ctrl.errors()
        rw["keyer_outbox"] = res["got"]
        rw["core_report"] = "%s%s" % (new_err or "no error", "; " + res["note"] if res["note"] else "")
        rw["keyer_report"] = "outbox %s (pairs applied: %s); bus idle afterwards: %s" % (
            res["got"], res["applied"], res["idle"])
        rw["fault_bus_busy_cycles"] = res["bus_busy_cycles"]
        rw["fault_longest_sda_low"] = res["longest_sda_low"]
        rw["fault_longest_keyer_sda_low"] = res["longest_keyer_sda_low"]
        st = await host.status()
        rw["hung"] = not res["idle"] or not st["running"][0] or (isinstance(res["applied"], str))
        rw["reported"] = False
        # the next clean transfer: a write and a read, as in Part A
        nxt, ok = {}, True
        e2 = list(ctrl.errors())
        ptr = r.randrange(t.n)
        data = [r.randrange(256) for _ in range(r.randint(1, 4))]
        try:
            await with_timeout(ctrl.write(ADDR, [ptr] + data), 20, "ms")
            got = await host.pop(0, 2 * len(data), wait=True)
            want = []
            for j, b in enumerate(data):
                want += [(ptr + j) % t.n, b]
            assert got == want, "pushed %s, want %s" % (got, want)
            await t.apply(list(zip(got[0::2], got[1::2])))
            nxt["write"] = "%s at %d ok" % (bytes(data).hex(), ptr)
        except Exception as e:      # noqa: BLE001
            ok = False
            nxt["write"] = "FAILED: %s: %s" % (type(e).__name__, e)
        ptr = r.randrange(t.n)
        n = r.randint(1, 4)
        try:
            got = await with_timeout(ctrl.read(ADDR, ptr, n), 20, "ms")
            assert got == t.expect(ptr, n), "read %s, table %s" % (got, t.expect(ptr, n))
            nxt["read"] = "%s at %d ok" % (bytes(got).hex(), ptr)
        except Exception as e:      # noqa: BLE001
            ok = False
            nxt["read"] = "FAILED: %s: %s" % (type(e).__name__, e)
        await ClockCycles(dut.clk, 2000)
        lv = (await host.levels())[1]
        nxt["controller_errors"] = ctrl.errors()[len(e2):]
        nxt["extra_outbox_bytes"] = lv
        rw["next_clean"] = nxt
        rw["next_clean_ok"] = ok and lv == 0 and not ctrl.errors()[len(e2):]
    await partb.run_row(dut, pair, rid, body)
