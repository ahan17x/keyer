# SPDX-License-Identifier: Apache-2.0
"""Part B for Keyer as the I2C controller (pairs 2 and 4): rows B4 to B7 of
docs/outside_cores.md section 2, on the target core's drive of SDA (B4 to
B6, through the crossbar: partb.py) or of SCL (B7, held low by the top).

Keyer runs fw/i2c_master.s as in Part A (i2c_controller.py's bytecode,
100 kHz). Times come from a clean run of the same transfer, read off the
bus lines (scl, sda) and the core's drive (raw):
  B4  a write; the core's first low pulse (its ACK of the address) is
      inverted for exactly its length: Keyer sees a NACK, which
      fw/i2c_master.s reports as status 1 (byte 1 NACKed);
  B5  a write; the core's second low pulse (its ACK of the first byte
      after the address) inverted: status 2;
  B6  a read; bit 3 (MSB first) of the first byte the core sends, inverted
      from the middle of the SCL low before that bit's rising edge to the
      middle of the SCL low after it (one bit period, the bit's whole SCL
      high phase inside): no check covers it, Keyer gets a different byte;
  B7  a write; from the middle of the SCL low before bit 3 of the first
      data byte, the target side's SCL drive is held low for 26 ms
      (hold_scl in the top), longer than fw/i2c_master.s's 25 ms stretch
      timeout: status 0xFF. Not through the crossbar: fault_at.s's width is
      16 bits (65,535 cycles, 1.3 ms at 50 MHz).
Then the next clean transfer: a write and a read from the seeded
generator, checked as in Part A.

The pair gives a `target` as i2c_controller.py describes (init,
write_check, read_check, errors) plus draw(rng, n) -> the bytes a read
will return (drawn, not yet offered), async again(want) (offer them for one
read), seen() -> what the core shows after a transfer (bytes it output or
its registers) and async resync() after the fault.
"""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o
import partb

START, STOP, WRITE, READ = 1, 2, 3, 4
HOLD = 26 * o.CLK_HZ // 1000          # B7: 26 ms
ROWS = {
    "B4": dict(fault="the target's ACK of the address inverted", detectable=True),
    "B5": dict(fault="the target's ACK of the first written byte inverted", detectable=True),
    "B6": dict(fault="bit 3 of the first byte the target sends inverted", detectable=False),
    "B7": dict(fault="SCL held low by the target's side for 26 ms (Keyer's stretch timeout 25 ms)",
               detectable=True),
}


def rises_after_last_start(ev_scl, ev_sda, t0):
    """SCL rising and falling edges after the last START (SDA falling while
    SCL is high) at or after t0: (rises, falls)."""
    ev = sorted([(c, "scl", v) for c, v in ev_scl if c >= t0] + [(c, "sda", v) for c, v in ev_sda if c >= t0])
    scl, last_start = 1, None
    for c, n, v in ev:
        if n == "scl":
            scl = v
        elif v == 0 and scl == 1:
            last_start = c
    assert last_start is not None, "no START on the bus"
    rises = [c for c, v in ev_scl if c > last_start and v == 1]
    falls = [c for c, v in ev_scl if c > last_start and v == 0]
    return rises, falls


def bit_window(rises, falls, k):
    """From the middle of the SCL low before rise k (1-based) to the middle
    of the SCL low after it."""
    fall_before = max(f for f in falls if f < rises[k - 1])
    fall_after = min(f for f in falls if f > rises[k - 1])
    a = (fall_before + rises[k - 1]) // 2
    b = (fall_after + rises[k]) // 2
    return a, b - a


async def row(dut, pair, rid, target, addr, write_frame, read_frame):
    async def body(rw):
        rw.update(ROWS[rid])
        rw["line"] = "the target's SCL drive" if rid == "B7" else "the target's SDA drive"
        if hasattr(dut, "sel"):
            dut.sel.value = 0
        dut.hold_scl.value = 0
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("i2c_master.s")
        await host.load_program(prog)
        await host.set_pc(0, syms["i2c_init"])
        await host.run(0b01)
        await o.release_core(dut)
        await target.init()
        rig = partb.Rig(dut, host, ref=2, extra=["scl", "sda"])     # ref: SCL, uio2
        await rig.setup()

        async def wait_status(n, limit):
            got, waited = [], 0
            while len(got) < n:
                lv = await host.levels()
                if lv[1]:
                    got += await host.pop(0, min(lv[1], n - len(got)))
                    continue
                if waited >= limit:
                    return got, True
                await ClockCycles(dut.clk, 2000)
                waited += 2000
            return got, False

        if rid == "B6":
            data0 = write_frame(r)          # a clean write first, so that there is something to read
            await host.push(0, [START, WRITE, len(data0) + 1, addr << 1] + data0 + [STOP])
            assert await host.pop(0, 1, wait=True) == [0]
            await target.write_check(0, data0)
            pre, n = read_frame(r)
            want = target.draw(r, n)
            cmd = [START]
            if pre:
                cmd += [WRITE, len(pre) + 1, addr << 1] + pre + [START]
            cmd += [WRITE, 1, (addr << 1) | 1, READ, n, STOP]
            nst = 1 + (1 if pre else 0)

            async def transfer():
                await target.again(want)
                await host.push(0, cmd)
                got, late = await wait_status(nst + n, 400_000)
                await ClockCycles(dut.clk, 3000)
                return got, late
        else:
            data = write_frame(r)
            cmd = [START, WRITE, len(data) + 1, addr << 1] + data + [STOP]

            async def transfer():
                await host.push(0, cmd)
                got, late = await wait_status(1, 2_000_000 if rid == "B7" else 400_000)
                await ClockCycles(dut.clk, 3000)
                return got, late

        # the clean run (tile 1 acts with the XOR clear)
        (got, late) = await rig.measure(transfer)
        if rid == "B6":
            assert not late and got[:nst] == [0] * nst and got[nst:] == want, \
                "the clean run: statuses and bytes %s, want %s" % (got, want)
            await target.read_check(0, want, got[nst:])
        else:
            assert not late and got == [0], "the clean run: Keyer's status %s" % got
            await target.write_check(0, data)
        rw["clean_run"] = "Keyer %s; the core %s" % (got, target.seen())
        ev = rig.events
        if rid in ("B4", "B5"):
            pulses = rig.copy_low_pulses(rig.t_m)
            assert len(pulses) >= 2, "the core's drive: %d low pulses" % len(pulses)
            f, rr = pulses[0 if rid == "B4" else 1]
            start, width = f + 2, rr - f
        else:
            rises, falls = rises_after_last_start(ev.since("scl", rig.t_m), ev.since("sda", rig.t_m), rig.t_m)
            start, width = bit_window(rises, falls, 13)   # rise 13: bit 3 of the first byte after the address
        rw["chosen"] = dict(start_after_first_scl_fall=start - rig.fe_m, width=width)

        if rid == "B7":
            rel = start - rig.fe_m
            await target.resync()
            t_push = partb.cycle()
            await host.push(0, cmd)
            while not ev.since("scl", t_push):
                await ClockCycles(dut.clk, 1)
            t_fe = ev.since("scl", t_push)[0][0]
            await ClockCycles(dut.clk, t_fe + rel - partb.cycle())
            t_hold = partb.cycle()
            dut.hold_scl.value = 1

            async def release():
                await ClockCycles(dut.clk, HOLD)
                dut.hold_scl.value = 0
            rel_task = cocotb.start_soon(release())
            got, late = await wait_status(1, HOLD + 400_000)
            await rel_task
            t_rel = partb.cycle()
            more, _ = await wait_status(16, 50_000)
            got += more
            await ClockCycles(dut.clk, 3000)
            rw["fault_cycles"] = dict(hold_from=t_hold - t_fe, hold_cycles=t_rel - t_hold,
                                      by="the top's hold_scl, timed by the test from the first SCL fall")
        else:
            got, late = await rig.fault(transfer, start, width, between=target.resync)
            rw["fault_cycles"] = rig.flipped
            more, _ = await wait_status(16, 20_000)      # nothing more should come
            got += more
        rw["keyer_outbox"] = got
        rw["status_late"] = late
        rw["core_report"] = "%s; %s" % (target.seen(), target.errors() or "no error output")
        st = await host.status()
        rw["thread_running_after_fault"] = st["running"][0]
        rw["hung"] = bool(late) or not st["running"][0]
        if rid == "B4":
            rw["reported"] = got[:1] == [1]
        elif rid == "B5":
            rw["reported"] = got[:1] == [2]
        elif rid == "B7":
            rw["reported"] = 0xFF in got
        else:
            rw["reported"] = False
        rw["keyer_report"] = "outbox %s%s" % (got, " (status late: no answer in the limit)" if late else "")
        await target.resync()
        # the next clean transfer: a write and a read, as in Part A
        nxt = {}
        ok = True
        data = write_frame(r)
        await host.push(0, [START, WRITE, len(data) + 1, addr << 1] + data + [STOP])
        st, late2 = await wait_status(1, 400_000)
        try:
            assert st == [0], "status %s" % st
            await target.write_check(1, data)
            nxt["write"] = "%s status %s ok" % (bytes(data).hex(), st)
        except AssertionError as e:
            ok = False
            nxt["write"] = "FAILED: %s" % e
        pre, n = read_frame(r)
        want = await target.read_prepare(r, n)
        cmd = [START]
        if pre:
            cmd += [WRITE, len(pre) + 1, addr << 1] + pre + [START]
        cmd += [WRITE, 1, (addr << 1) | 1, READ, n, STOP]
        await host.push(0, cmd)
        nst = 1 + (1 if pre else 0)
        g, late3 = await wait_status(nst + n, 400_000)
        try:
            assert g[:nst] == [0] * nst, "statuses %s" % g[:nst]
            await target.read_check(1, want, g[nst:])
            nxt["read"] = "%s ok" % bytes(g[nst:]).hex()
        except AssertionError as e:
            ok = False
            nxt["read"] = "FAILED: %s (Keyer %s)" % (e, g)
        await ClockCycles(dut.clk, 2000)
        extra = (await host.levels())[1]
        ok = ok and not late2 and not late3 and extra == 0 and not target.errors()
        nxt["extra_outbox_bytes"] = extra
        rw["next_clean"] = nxt
        rw["next_clean_ok"] = ok
    await partb.run_row(dut, pair, rid, body)
