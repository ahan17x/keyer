# SPDX-License-Identifier: Apache-2.0
"""Keyer as the I2C target: fw/i2c_slave.s on tile 0 (pairs 1 and 3), with
its host side as the file's header describes: a 64-byte table loaded at
TABLE as LDI r0, byte / RET pairs; every (pointer, byte) pair the target
pushes for a write is applied by the host while the bus is idle (stop the
thread, write the table entry, run it again: it resumes where it was).

Part A for a target: twenty writes and twenty reads, alternating, from the
seeded generator: a write is START, 0x50 + W, pointer, 1 to 4 data bytes,
STOP; a read is START, 0x50 + W, pointer, repeated START, 0x50 + R, 1 to
4 bytes (the last NACKed), STOP. A write passes when Keyer's outbox gives
the (pointer, byte) pairs the controller sent; a read when the controller
receives the table as the writes before it left it.
"""
import keyer_isa
from cocotb.triggers import ClockCycles

import outside as o

ADDR = 0x50


class Target:
    def __init__(self, dut, host):
        self.dut, self.host = dut, host
        self.table = []

    async def load(self, rng):
        prog, syms = o.assemble("i2c_slave.s")
        self.syms = syms
        self.n = syms["TABLE_BYTES"]
        self.table = [rng.randrange(256) for _ in range(self.n)]
        await self.host.load_program(prog)
        await self.host.load_program(self.words(self.table), base=syms["TABLE"])
        await self.host.set_pc(0, syms["i2c_init"])
        await self.host.run(0b01)
        await ClockCycles(self.dut.clk, 40)          # it listens 18 cycles after its start

    @staticmethod
    def words(data):
        w = []
        for b in data:
            w += [keyer_isa.encode("LDI", rd=0, imm=b), keyer_isa.encode("RET")]
        return w

    async def apply(self, pairs):
        """Write the target's (pointer, byte) pairs into its table, as its header says."""
        h, s = self.host, self.syms
        for _ in range(50):
            await h.stop()
            pc = await h.get_pc(0)
            if s["clk"] <= pc < s["listen"]:          # following the idle bus from `idle`
                break
            await h.run(0b01)
            await ClockCycles(self.dut.clk, 500)
        else:
            raise AssertionError("the target never came back to its idle loop (pc 0x%X)" % pc)
        for p, b in pairs:
            await h.load_program(self.words([b]), base=s["TABLE"] + 2 * p)
            self.table[p] = b
        await h.run(0b01)

    def expect(self, ptr, n):
        return [self.table[(ptr + j) % self.n] for j in range(n)]


async def run(dut, pair, ctrl):
    """ctrl: the controller under test, with async write(addr, data) -> None
    and async read(addr, ptr, n) -> bytes, and errors() -> list."""
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        t = Target(dut, host)
        await t.load(r)
        await o.release_core(dut)
        await ctrl.init()
        for i in range(o.TRANSFERS):
            # write
            ptr = r.randrange(t.n)
            data = [r.randrange(256) for _ in range(r.randint(1, 4))]
            await ctrl.write(ADDR, [ptr] + data)
            got = await host.pop(0, 2 * len(data), wait=True)
            want = []
            for j, b in enumerate(data):
                want += [(ptr + j) % t.n, b]
            assert got == want, "write %d: pointer %d data %s; the target pushed %s" % (i, ptr, data, got)
            await t.apply(list(zip(got[0::2], got[1::2])))
            rec.ok("write (controller->Keyer)")
            # read
            ptr = r.randrange(t.n)
            n = r.randint(1, 4)
            got = await ctrl.read(ADDR, ptr, n)
            assert got == t.expect(ptr, n), "read %d: pointer %d, table %s; the controller got %s" % (
                i, ptr, t.expect(ptr, n), got)
            rec.ok("read (Keyer->controller)")
            dut._log.info("transfer %d: wrote %s at %d; read %s at %d" % (i, bytes(data).hex(), want[0],
                                                                       bytes(got).hex(), ptr))
            errs = ctrl.errors()
            assert not errs, "transfer %d: the controller reports %s" % (i, errs)
        await ClockCycles(dut.clk, 2000)
        assert (await host.levels())[1] == 0, "the target pushed bytes nobody wrote"
        st = await host.status()
        assert st["running"][0], "the target thread stopped"
    await o.run_pair(dut, pair, body)
