# SPDX-License-Identifier: Apache-2.0
"""Part B, pair 10 (docs/outside_cores.md): the OpenCores CAN core and
Keyer's fw/can.s, the core's tx_o reaching the bus through the crossbar
(partb.py); rows B14 and B15. The core and Keyer as in Part A
(test_10_can_oc.py: 250 kbit/s, BTR0 04 BTR1 2F; Keyer's records and
OUTBOX1). One cocotb test per row, each from a reset.

B14: the core sends a frame (seeded, at least two data bytes); the middle
bit of its data field (counted after destuffing, found in the clean run's
bit stream, sampled at the middle of each 200-cycle bit from SOF) is
inverted for one bit time on the core's contribution to the bus. The core
sees a bit error at once (a transmitter reads the bus back), sends an
error flag and sends the frame again; Keyer's report is its record status
(bit 0: a stuff, form, bit or ACK error; or a non-zero CRC residue).
B15: Keyer sends a frame (seeded); the core's ACK (its only low pulse on
tx_o in the clean run) is inverted for its whole length, so the ACK slot
stays recessive (the window: from 12 cycles into the pulse to 10 cycles
after it, since the core's ACK follows Keyer's SOF only to within one time
quantum of 10 cycles); Keyer's report is OUTBOX1's 0x02 and the automatic
retry.
Then the next clean transfer: one frame each way, checked as in Part A
(frames intact, OUTBOX1 1, good records, no new error in the core's IR).
"""
import cocotb
from cocotb.triggers import ClockCycles, with_timeout

import outside as o
import partb
from can_host import pack_frame
from test_10_can_oc import BIT, Core, Keyer, frame

PAIR = "B_10_can_oc"
IR_ERR = 0x80 | 0x20 | 0x08 | 0x04


def destuffed_index(bits, want):
    """The raw bit index (from SOF) of destuffed bit `want`."""
    run_v, run_n, d = None, 0, 0
    skip = False
    for m, b in enumerate(bits):
        if skip:
            skip = False
            run_v, run_n = b, 1
            continue
        if d == want:
            return m
        d += 1
        if b == run_v:
            run_n += 1
        else:
            run_v, run_n = b, 1
        if run_n == 5:
            skip = True
    raise AssertionError("destuffed bit %d not in %d bits" % (want, len(bits)))


async def setup(dut):
    host = await o.start(dut)
    prog, syms = o.assemble("can.s")
    assert syms["CAN_BIT"] * syms["CAN_DIV"] == BIT
    await o.release_core(dut)
    rig = partb.Rig(dut, host, ref=0, extra=("kd0",))  # ref: the bus at uio0
    await rig.setup()
    core = Core(dut)
    await core.init()
    await host.load_program(prog)
    await host.set_pc(0, syms["eng"])
    await host.set_pc(1, syms["feed"])
    await host.run(0b11)
    k = Keyer(host)
    await ClockCycles(dut.clk, 13 * BIT)
    return host, rig, core, k


def bus_runs(rig, t0):
    """The bus from its first fall after t0: alternating dominant and
    recessive runs in bit times (to a tenth), each dominant run marked K when
    Keyer drove it for most of its length, C when the core did, KC both."""
    bus = rig.events.since("refpad", t0)
    kd = rig.events.since("kd0", t0)
    raw = rig.events.since("raw", t0)

    def low_for(ev, a, b):
        lv, n, t = 1, 0, a
        for c, v in ev:
            if c <= a:
                lv = v
                continue
            if c >= b:
                break
            n += (c - t) if lv == 0 else 0
            lv, t = v, c
        return n + ((b - t) if lv == 0 else 0)

    out = []
    for (a, v), (b, _) in zip(bus, bus[1:]):
        n = round((b - a) / BIT, 1)
        if v == 0:
            who = ("K" if low_for(kd, a, b) * 2 > b - a else "") + ("C" if low_for(raw, a, b) * 2 > b - a else "")
            out.append("%sd%s" % (n, who))
        else:
            out.append("%sr" % n)
    return " ".join(out)


async def core_frames(core):
    out = []
    f = await core.receive()
    while f is not None:
        out.append(f)
        f = await core.receive()
    return out


async def drainer(dut, k):
    """Read OUTBOX0 and OUTBOX1 every 10 bit times, as a host would: after a
    fault more than one record (a frame and its retransmissions) can arrive
    before the transfer ends, and OUTBOX0 holds 16 bytes (SEMANTICS 8)."""
    while True:
        await ClockCycles(dut.clk, 10 * BIT)
        await k.poll()


async def quiet(dut, k, core, bits=40):
    await ClockCycles(dut.clk, bits * BIT)
    await k.poll()
    await core.poll_ir()


async def next_clean(dut, r, k, core, rw):
    """One frame each way, as in Part A."""
    nxt, ok = {}, True
    ir0 = core.ir
    n_rec, n_tx, n_rx = len(k.records()), len(k.tx), len(k.rx)
    ident, data = frame(r)
    await k.host.push(1, pack_frame(ident, data))
    got = []
    for _ in range(100):
        await ClockCycles(dut.clk, 2000)
        await k.poll()
        got += await core_frames(core)
        if got and 1 in k.tx[n_tx:]:
            break
    await quiet(dut, k, core, 20)
    got += await core_frames(core)
    ok = ok and [(f["id"], f["data"]) for f in got] == [(ident, data)] and k.tx[n_tx:] == [1]
    nxt["keyer_to_core"] = dict(sent="%03X %s" % (ident, data.hex()), core_got=["%03X %s" % (f["id"], f["data"].hex()) for f in got],
                                outbox1=k.tx[n_tx:])
    ident2, data2 = frame(r)
    await core.send(ident2, data2)
    try:
        await with_timeout(core.sent(), 10, "ms")
    except Exception as e:      # noqa: BLE001
        ok = False
        nxt["core_send"] = "FAILED: %s" % e
    await quiet(dut, k, core, 20)
    recs = k.records()[n_rec:]
    want = [(ident, data), (ident2, data2)]
    ok = ok and [(x["id"], x["data"]) for x in recs] == want and all(x["ok"] and not x["error"] for x in recs)
    nxt["keyer_outbox0_bytes"] = bytes(k.rx[n_rx:]).hex()
    nxt["core_to_keyer"] = dict(sent="%03X %s" % (ident2, data2.hex()))
    nxt["keyer_records"] = ["%03X %s ok=%s err=%s" % (x["id"], x["data"].hex(), x["ok"], x["error"]) for x in recs]
    new_ir = core.ir & ~ir0 & IR_ERR
    nxt["core_ir_new_errors"] = "%02X" % new_ir
    nxt["core_rxerr_txerr"] = (await core.wb.read(14), await core.wb.read(15))
    ok = ok and not new_ir
    rw["next_clean"] = nxt
    rw["next_clean_ok"] = ok


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def test_B14(dut):
    async def body(rw):
        rw.update(fault="the middle bit of the core's data field inverted (one bit time)", detectable=True,
                  line="the core's tx_o")
        r = o.rng()
        host, rig, core, k = await setup(dut)
        ident, data = frame(r)
        while len(data) < 2:
            ident, data = frame(r)

        async def transfer():
            ir0 = core.ir
            n_rec = len(k.records())
            n_rx = len(k.rx)
            drain = cocotb.start_soon(drainer(dut, k))
            await core.send(ident, data)
            try:
                await with_timeout(core.sent(), 10, "ms")
                late = False
            except Exception:           # noqa: BLE001
                late = True
            drain.cancel()
            await quiet(dut, k, core)
            return dict(records=k.records()[n_rec:], late=late, ir_new=core.ir & ~ir0,
                        outbox0=bytes(k.rx[n_rx:]).hex())

        res = await rig.measure(transfer)
        recs = res["records"]
        assert not res["late"] and [(x["id"], x["data"]) for x in recs] == [(ident, data)] and recs[0]["ok"] \
            and not recs[0]["error"] and not res["ir_new"] & IR_ERR, "the clean run: %s" % res
        rw["clean_run"] = "the core sent %03X %s; Keyer's record good" % (ident, data.hex())
        raw = rig.events.since("raw", rig.t_m)
        sof = raw[0][0]
        assert raw[0][1] == 0
        assert all(abs((c - sof) - BIT * round((c - sof) / BIT)) <= 1 for c, _ in raw), "edges off the bit grid"
        last = raw[-1][0]
        nbits = (last - sof) // BIT + 1
        lv, bits, i = 1, [], 0
        for m in range(nbits):
            t = sof + m * BIT + BIT // 2
            while i < len(raw) and raw[i][0] <= t:
                lv = raw[i][1]
                i += 1
            bits.append(lv)
        want_d = 19 + (8 * len(data)) // 2
        m = destuffed_index(bits, want_d)
        start, width = sof + m * BIT + 2, BIT
        rw["chosen"] = dict(destuffed_bit=want_d, raw_bit=m, start_after_sof=start - rig.fe_m, width=width,
                            core_bit_value=bits[m])
        res = await rig.fault(transfer, start, width)
        rw["fault_cycles"] = rig.flipped
        recs = res["records"]
        rw["keyer_records"] = ["%03X %s ok=%s err=%s residue=%04X" % (x["id"], x["data"].hex(), x["ok"], x["error"],
                                                                      x["residue"]) for x in recs]
        rw["keyer_outbox0_bytes"] = res["outbox0"]
        runs = bus_runs(rig, rig.t_arm)
        rw["bus_after_fault"] = runs
        # frames on the bus from the faulted one on: they are separated by 11
        # recessive bits or more (error delimiter and intermission). The core
        # sends the frame twice (the faulted one and one retransmission) if
        # Keyer, the only other node, acknowledges the retransmission.
        frames = 1 + sum(1 for x in runs.split() if x.endswith("r") and float(x[:-1]) >= 10.5)
        rw["core_frames_on_bus"] = frames
        rw["keyer_missed_retransmissions"] = frames - 2
        if frames > 2:
            rw["keyer_bug"] = ("Keyer did not acknowledge or record the core's first %d retransmission(s): "
                               "fw/can.s's error path pads and flushes the record after the error flag "
                               "and only then counts 11 recessive bits, so the count ends after the "
                               "retransmission's SOF" % (frames - 2))
        rw["reported"] = any(x["error"] or not x["ok"] for x in recs)
        rw["keyer_report"] = "records %s" % rw["keyer_records"]
        ce = await core.wb.read(12)
        rw["core_report"] = "IR bits seen %02X, ECC %02X, RXERR %d TXERR %d; send finished: %s" % (
            res["ir_new"], ce, await core.wb.read(14), await core.wb.read(15), not res["late"])
        rw["recovered_frame"] = bool(recs) and (recs[-1]["id"], recs[-1]["data"]) == (ident, data) and recs[-1]["ok"]
        st = await host.status()
        rw["hung"] = res["late"] or not (st["running"][0] and st["running"][1])
        await next_clean(dut, r, k, core, rw)
    await partb.run_row(dut, PAIR, "B14", body)


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def test_B15(dut):
    async def body(rw):
        rw.update(fault="the core's ACK of Keyer's frame inverted", detectable=True, line="the core's tx_o")
        r = o.rng()
        host, rig, core, k = await setup(dut)
        ident, data = frame(r)

        async def transfer():
            ir0 = core.ir
            n_rec, n_tx = len(k.records()), len(k.tx)
            await host.push(1, pack_frame(ident, data))
            got, late = [], True
            for _ in range(100):
                await ClockCycles(dut.clk, 2000)
                await k.poll()
                got += await core_frames(core)
                if 1 in k.tx[n_tx:]:
                    late = False
                    break
            await quiet(dut, k, core)
            got += await core_frames(core)
            return dict(tx=k.tx[n_tx:], records=k.records()[n_rec:], core=got, late=late, ir_new=core.ir & ~ir0)

        res = await rig.measure(transfer)
        assert not res["late"] and res["tx"] == [1] and [(f["id"], f["data"]) for f in res["core"]] == [(ident, data)] \
            and not res["ir_new"] & IR_ERR, "the clean run: %s" % res
        rw["clean_run"] = "Keyer sent %03X %s; OUTBOX1 [1]; the core got it" % (ident, data.hex())
        pulses = rig.copy_low_pulses(rig.t_m)
        assert len(pulses) == 1, "the core's tx_o: %d low pulses in the clean run" % len(pulses)
        f, rr = pulses[0]
        # the core follows Keyer's SOF to within one time quantum (10
        # cycles: its bit timing restarts on the SOF edge at its prescaler's
        # phase), so its ACK can move by up to a quantum between runs: the
        # window starts 12 cycles into the pulse and ends 10 after it, which
        # keeps the ACK slot's sample points (Keyer 176, the core 170 of
        # 200) inside it whatever the phase
        start, width = f + 2 + 12, rr - f - 2
        rw["chosen"] = dict(ack_after_sof=f - rig.fe_m, ack_cycles=rr - f, start_after_sof=start - rig.fe_m,
                            width=width)
        res = await rig.fault(transfer, start, width, tol=10)
        rw["fault_cycles"] = rig.flipped
        rw["keyer_outbox1"] = res["tx"]
        rw["keyer_records"] = ["%03X %s ok=%s err=%s" % (x["id"], x["data"].hex(), x["ok"], x["error"])
                               for x in res["records"]]
        rw["reported"] = 2 in res["tx"]
        rw["keyer_report"] = "OUTBOX1 %s; records %s" % (res["tx"], rw["keyer_records"])
        rw["core_report"] = "received %s; IR bits seen %02X, ECC %02X, RXERR %d TXERR %d" % (
            ["%03X %s" % (x["id"], x["data"].hex()) for x in res["core"]], res["ir_new"],
            await core.wb.read(12), await core.wb.read(14), await core.wb.read(15))
        st = await host.status()
        rw["hung"] = res["late"] or not (st["running"][0] and st["running"][1])
        await next_clean(dut, r, k, core, rw)
    await partb.run_row(dut, PAIR, "B15", body)
