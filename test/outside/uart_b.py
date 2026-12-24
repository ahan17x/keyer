# SPDX-License-Identifier: Apache-2.0
"""Part B for the UART pairs (8 and 9): rows B1 to B3 of
docs/outside_cores.md section 2, on the line from the core's TX into
Keyer's RX (fw/uart.s thread 1), through the crossbar (partb.py).

The faulted transfer is the core sending 0x55 0x55: every bit boundary of
both frames is an edge, so the unit interval and every bit of the clean
run are read off the line itself (faults.md rule 3's way). The fault is
in the second byte:
  B1  data bit 4 of the second byte, one unit interval;
  B2  the second byte's stop bit, one unit interval;
  B3  the first half of the second byte's start bit (UI / 2 cycles from
      its falling edge): the start edge half a bit late.
Then the next clean transfer: Part A's transfer 0 (seeded generator), full
duplex, checked as in Part A.

The core side is an object with init(), send(data) (returns once the
bytes are handed to the core), rx (bytes the core received, a list kept
current by wait_rx(n, limit)) and errors() (the core's error reports).
"""
from cocotb.triggers import ClockCycles

import outside as o
import partb
from keyerhost import uart_unmark

BIT = 434                       # Keyer's BAUD_DIV at 50 MHz
DATA = [0x55, 0x55]
ROWS = {
    "B1": dict(fault="data bit 4 of the second byte inverted", detectable=False),
    "B2": dict(fault="the second byte's stop bit inverted", detectable=True),
    "B3": dict(fault="the first half of the second byte's start bit inverted", detectable=False),
}


async def row(dut, pair, rid, core):
    async def body(rw):
        rw.update(ROWS[rid])
        rw["line"] = "core TX -> Keyer RX (ui3)"
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("uart.s")
        assert syms["BAUD_DIV"] == BIT, syms["BAUD_DIV"]
        await host.load_program(prog)
        await host.set_pc(1, syms["rx_init"])
        await host.run(0b11)
        await ClockCycles(dut.clk, 50)
        assert int(dut.uo_out.value[2]) == 1
        await o.release_core(dut)
        await core.init()
        rig = partb.Rig(dut, host, ref=partb.SRC)
        await rig.setup()

        async def transfer():
            await core.send(DATA)
            await ClockCycles(dut.clk, (len(DATA) + 2) * 10 * BIT)
            return await host.pop(1)

        clean = await rig.measure(transfer)
        rw["clean_run_keyer_got"] = [hex(b) for b in clean]
        assert uart_unmark(clean) == (DATA, []), "the clean run: the core sent %s, Keyer got %s" % (DATA, clean)
        ch = [c for c, _ in rig.events.since("raw", rig.t_m)]
        assert len(ch) == 20, "0x55 0x55: 20 edges expected, saw %d" % len(ch)
        ui = min(b - a for a, b in zip(ch, ch[1:]))
        rw["unit_interval"] = ui
        lat = 2
        if rid == "B1":
            start, width = ch[15] + lat, ch[16] - ch[15]
        elif rid == "B2":
            start, width = ch[19] + lat, ui
        else:
            start, width = ch[10] + lat, ui // 2
        got = await rig.fault(transfer, start, width)
        rw["fault_cycles"] = rig.flipped
        rw["keyer_outbox"] = [hex(b) for b in got]
        rw["core_report"] = core.errors() or "none (the core is the sender)"
        # fw/uart.s marks a byte with a low stop bit as termios PARMRK does
        # (0xFF 0x00 byte); before 2026-12-21 it did not mark it at all
        data, errs = uart_unmark(got)
        rw["keyer_bytes"] = [hex(b) for b in data]
        rw["keyer_framing_errors_at"] = errs
        rw["reported"] = bool(errs)
        rw["keyer_report"] = "outbox %s: bytes %s, framing error at byte %s" % (
            rw["keyer_outbox"], rw["keyer_bytes"], errs or "none")
        st = await host.status()
        rw["threads_running_after_fault"] = st["running"]
        rw["hung"] = not (st["running"][0] and st["running"][1])
        # the next clean transfer: Part A's transfer 0
        k2c = [r.randrange(256) for _ in range(r.randint(1, 4))]
        c2k = [r.randrange(256) for _ in range(r.randint(1, 4))]
        base = len(core.rx)
        import cocotb
        sender = cocotb.start_soon(core.send(c2k))
        await host.push(0, k2c)
        limit = (max(len(k2c), len(c2k)) + 3) * 10 * BIT
        try:
            kg = await host.pop(1, len(c2k), wait=True)
        except Exception as e:      # noqa: BLE001
            kg = "timeout: %s" % e
        await core.wait_rx(base + len(k2c), limit)
        await sender
        await ClockCycles(dut.clk, 2 * 10 * BIT)
        extra = await host.pop(1)
        if not isinstance(kg, str):     # a data byte 0xFF arrives as 0xFF 0xFF
            kg, ke = uart_unmark(kg + extra)
            extra = kg[len(c2k):] + [("framing error at %d" % i) for i in ke]
            kg = kg[:len(c2k)]
        rw["next_clean"] = dict(keyer_to_core=bytes(k2c).hex(), core_got=bytes(core.rx[base:]).hex(),
                                core_to_keyer=bytes(c2k).hex(), keyer_got=kg if isinstance(kg, str) else bytes(kg).hex(),
                                keyer_extra=repr(extra), core_errors=core.errors())
        rw["next_clean_ok"] = kg == c2k and core.rx[base:] == k2c and extra == [] and not core.errors()
        if rid == "B2":
            # the registered prediction was that fw/uart.s cannot report a
            # framing error (it could not: a Keyer bug, fixed 2026-12-21);
            # the row fails if the mark is missing
            rw["keyer_side_failure"] = not rw["reported"]
    await partb.run_row(dut, pair, rid, body)
