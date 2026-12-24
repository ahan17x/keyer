# SPDX-License-Identifier: Apache-2.0
"""Pair 10 (docs/outside_cores.md): the OpenCores CAN controller (can_top,
SJA1000-compatible) and Keyer's fw/can.s (tile 0), 250 kbit/s, both at
50 MHz.

The core is driven like an SJA1000 in PeliCAN mode (its registers follow
the SJA1000 data sheet), polled: in reset mode CDR = 0x80 (PeliCAN), the
acceptance filter open (ACR 0, AMR 0xFF), IER = 0xFF (so that IR records
every event), BTR0 = 0x04 (SJW 1 tq, BRP 4: tq = 2 * (4 + 1) = 10 clocks),
BTR1 = 0x2F (TSEG1 16 tq, TSEG2 3 tq, single sampling): a bit is
1 + 16 + 3 = 20 tq = 200 clocks = 250 kbit/s, sampled at 17 / 20 = 85%
(Keyer's fw/can.s: 200 clocks, sample at 176, 88%); then MOD = 0. Send:
frame information, ID, data at 16.., CMR = TR, wait for SR.TCS. Receive:
SR.RBS, read 16.., CMR = RRB. Errors: IR.BEI, EPI, DOI, EI; RXERR and
TXERR at the end; SR.ES and BS.

Keyer: INBOX1 takes the frame packed by tools/can_host.py pack_frame;
OUTBOX1 says 1 (sent, ACKed) or 2 (sent again); OUTBOX0 holds a record of
every frame on the bus (its own too), parsed with parse_records.

Part A: twenty frames Keyer to core, twenty core to Keyer (standard
11-bit IDs, 0 to 8 data bytes, all from the seeded generator), then one
arbitration: while the core sends a frame A, Keyer's frame B is queued
and, as soon as A is done, the core's frame C; after A's intermission B
and C start together and the lower ID wins; the loser receives the
winner's frame and sends again. Pass: every frame arrives intact on the
other side (and in Keyer's own record), Keyer's OUTBOX1 says 1 for each
frame it sent (a 2 only for the frame that lost the arbitration), the
core's IR shows no error and its error counters stay 0, and every Keyer
record is a good one (CRC residue 0, no error bit).
"""
import cocotb
from cocotb.triggers import ClockCycles

import outside as o
from can_host import pack_frame, parse_records

PAIR = "10_can_oc"
MOD, CMR, SR, IR, IER, BTR0, BTR1, OCR = 0, 1, 2, 3, 4, 6, 7, 8
ALC, ECC, RXERR, TXERR, BUF, CDR = 11, 12, 14, 15, 16, 31
IR_ERR = 0x80 | 0x20 | 0x08 | 0x04            # BEI, EPI, DOI, EI
IR_ALI = 0x40
BIT = 200                                     # clocks per bit at 250 kbit/s


class Core:
    def __init__(self, dut):
        self.dut = dut
        self.wb = o.Wishbone(dut)
        self.ir = 0                            # every IR bit seen
        self.errors = []

    async def init(self):
        w = self.wb
        assert (await w.read(MOD)) & 1, "the core is not in reset mode after its reset"
        await w.write(CDR, 0x80)               # PeliCAN
        for k in range(4):
            await w.write(16 + k, 0x00)        # acceptance code
            await w.write(20 + k, 0xFF)        # acceptance mask: every frame
        await w.write(IER, 0xFF)
        await w.write(BTR0, 0x04)
        await w.write(BTR1, 0x2F)
        await w.write(OCR, 0x1A)               # normal output mode (SJA1000 data sheet; tx_o is direct here)
        assert await w.read(BTR0) == 0x04 and await w.read(BTR1) == 0x2F
        await w.write(MOD, 0x00)
        assert (await w.read(MOD)) & 1 == 0

    async def poll_ir(self):
        v = await self.wb.read(IR)
        self.ir |= v
        if v & IR_ERR:
            self.errors.append("IR %02X" % v)
        return v

    async def send(self, ident, data):
        w = self.wb
        while not (await w.read(SR)) & 0x04:   # TBS
            pass
        await w.write(BUF, len(data))          # FF 0 (standard), RTR 0, DLC
        await w.write(BUF + 1, ident >> 3)
        await w.write(BUF + 2, (ident & 7) << 5)
        for k, b in enumerate(data):
            await w.write(BUF + 3 + k, b)
        await w.write(CMR, 0x01)               # TR

    async def sent(self):
        """After a TR: wait for TCS to clear (the request taken), then for TCS and TBS."""
        n = 0
        while (await self.wb.read(SR)) & 0x08:
            n += 1
            assert n < 1000, "TCS never cleared after TR"
        while not await self.tx_done():
            await ClockCycles(self.dut.clk, 20)

    async def tx_done(self):
        sr = await self.wb.read(SR)
        return bool(sr & 0x08) and bool(sr & 0x04)   # TCS and TBS

    async def receive(self):
        """One frame from the receive buffer, or None."""
        w = self.wb
        if not (await w.read(SR)) & 0x01:      # RBS
            return None
        fi = await w.read(BUF)
        ident = (await w.read(BUF + 1)) << 3 | (await w.read(BUF + 2)) >> 5
        n = min(fi & 15, 8)
        data = bytes([await w.read(BUF + 3 + k) for k in range(n)])
        await w.write(CMR, 0x04)               # RRB
        return dict(ff=fi >> 7, rtr=(fi >> 6) & 1, id=ident, data=data)


class Keyer:
    def __init__(self, host):
        self.host = host
        self.rx = []          # OUTBOX0 bytes
        self.tx = []          # OUTBOX1 bytes

    async def poll(self):
        lv = await self.host.levels()
        if lv[1]:
            self.rx += await self.host.read(0x07, lv[1])
        if lv[3]:
            self.tx += await self.host.read(0x09, lv[3])

    def records(self):
        return parse_records(self.rx)[0]


def frame(r):
    return r.randrange(0x800), bytes(r.randrange(256) for _ in range(r.randint(0, 8)))


@cocotb.test(timeout_time=400, timeout_unit="ms")
async def test_can_oc(dut):
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("can.s")
        assert syms["CAN_BIT"] * syms["CAN_DIV"] == BIT, syms
        rec.notes.append("Keyer: bit %d clocks, sample at %d; core: BTR0 04 BTR1 2F, sample at 170" % (
            BIT, syms["CAN_SP"] * syms["CAN_DIV"]))
        await o.release_core(dut)
        core = Core(dut)
        await core.init()
        await host.load_program(prog)
        await host.set_pc(0, syms["eng"])
        await host.set_pc(1, syms["feed"])
        await host.run(0b11)
        k = Keyer(host)
        await ClockCycles(dut.clk, 13 * BIT)  # both through bus integration (11 recessive bits)
        on_bus = []                            # every frame expected on the bus, in order

        async def wait(cond, what, limit=200 * BIT):
            n = 0
            while True:
                await k.poll()
                await core.poll_ir()
                if await cond():
                    return
                n += 2000
                assert n < limit, "timeout waiting for %s" % what
                await ClockCycles(dut.clk, 2000)

        got_core = []

        async def core_rx():
            f = await core.receive()
            while f is not None:
                got_core.append(f)
                f = await core.receive()

        for i in range(o.TRANSFERS):
            # Keyer -> core
            ident, data = frame(r)
            await host.push(1, pack_frame(ident, data))
            on_bus.append((ident, data))
            n0 = len(got_core)

            async def kc():
                await core_rx()
                return len(got_core) > n0 and k.tx.count(1) >= i + 1 and len(k.records()) >= len(on_bus)
            await wait(kc, "Keyer->core frame %d" % i)
            f = got_core[-1]
            assert (f["ff"], f["rtr"], f["id"], f["data"]) == (0, 0, ident, data), \
                "transfer %d Keyer->core: sent %03X %s, the core got %s" % (i, ident, data.hex(), f)
            assert k.tx[-1:] == [1], "transfer %d: Keyer's OUTBOX1 %s" % (i, k.tx)
            rec.ok("Keyer->core")
            # core -> Keyer
            ident2, data2 = frame(r)
            await core.send(ident2, data2)
            on_bus.append((ident2, data2))
            await core.sent()

            async def ck():
                return len(k.records()) >= len(on_bus) and await core.tx_done()
            await wait(ck, "core->Keyer frame %d" % i)
            rec.ok("core->Keyer")
            dut._log.info("transfer %d: Keyer->core %03X %s, core->Keyer %03X %s" % (
                i, ident, data.hex(), ident2, data2.hex()))

        # arbitration: A from the core; B (Keyer) and C (the core) queued, released together after A
        a, b, c = frame(r), frame(r), frame(r)
        if b[0] == c[0]:
            c = (c[0] ^ 1, c[1])                   # two nodes never send one ID
        win, lose = (b, c) if b[0] < c[0] else (c, b)
        await core_rx()
        ir0 = core.ir
        await core.send(*a)
        await host.push(1, pack_frame(*b))
        await core.sent()                          # A on the bus; C as soon as it is done
        await core.send(*c)
        on_bus += [a, win, lose]

        async def arb():
            await core_rx()
            return len(k.records()) >= len(on_bus) and await core.tx_done() and k.tx.count(1) >= o.TRANSFERS + 1
        await wait(arb, "the arbitration")
        await ClockCycles(dut.clk, 20 * BIT)
        await k.poll()
        await core_rx()
        core_lost = bool((core.ir & ~ir0) & IR_ALI)
        keyer_lost = 2 in k.tx
        rec.notes.append("arbitration: Keyer %03X vs core %03X; core lost: %s (ALC read %02X), Keyer lost: %s" % (
            b[0], c[0], core_lost, await core.wb.read(ALC), keyer_lost))
        dut._log.info(rec.notes[-1])
        assert core_lost != keyer_lost, "not one loser: %s" % rec.notes[-1]
        assert core_lost == (c is lose), "the wrong node lost: %s" % rec.notes[-1]
        assert got_core[-1]["id"] == b[0] and got_core[-1]["data"] == b[1], "the core's last frame %s" % got_core[-1]
        rec.ok("arbitration (both at once)")

        # every frame on the bus, as Keyer recorded it
        recs = k.records()
        assert [(x["id"], x["data"]) for x in recs] == on_bus, "Keyer's records %s, the bus %s" % (
            [(hex(x["id"]), x["data"].hex()) for x in recs], [(hex(i_), d.hex()) for i_, d in on_bus])
        assert all(x["ok"] and not x["error"] and x["rtr"] == 0 for x in recs), \
            "a bad Keyer record: %s" % [x for x in recs if not x["ok"] or x["error"]]
        assert k.tx == [1] * o.TRANSFERS + ([2, 1] if keyer_lost else [1]), "Keyer's OUTBOX1 %s" % k.tx
        assert len(got_core) == o.TRANSFERS + 1, "the core received %d frames" % len(got_core)
        await core.poll_ir()
        sr = await core.wb.read(SR)
        rxerr, txerr = await core.wb.read(RXERR), await core.wb.read(TXERR)
        assert not core.errors, "the core's IR reported errors: %s" % core.errors
        assert (rxerr, txerr) == (0, 0), "the core's error counters RX %d TX %d" % (rxerr, txerr)
        assert sr & 0xC0 == 0, "the core's SR %02X (error or bus-off status)" % sr
    await o.run_pair(dut, PAIR, body)
