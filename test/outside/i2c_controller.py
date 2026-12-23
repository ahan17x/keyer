# SPDX-License-Identifier: Apache-2.0
"""Keyer as the I2C controller: fw/i2c_master.s on tile 0 (pairs 2 and 4),
driven with its inbox bytecode (0x01 START, 0x02 STOP, 0x03 n b.. WRITE,
which pushes a status byte, 0 = every byte ACKed; 0x04 n READ, which
pushes the n bytes), I2C_HZ 100 kHz (I2C_Q 167 at 50 MHz).

Part A for a controller: twenty writes and twenty reads, alternating,
from the seeded generator. The pair supplies `target`, an object with
async init(), async write_check(i, data, got_status) and
async read_prepare(rng, n) -> the bytes the target will send, and
async read_check(i, want, got), plus errors() -> list.
"""
from cocotb.triggers import ClockCycles

import outside as o

START, STOP, WRITE, READ = 1, 2, 3, 4


async def run(dut, pair, target, addr, write_frame, read_frame):
    """write_frame(rng) -> the data bytes after the address byte of a write;
    read_frame(rng) -> (the bytes written before the repeated START, or [],
    the number of bytes to read)."""
    async def body(rec):
        r = o.rng()
        host = await o.start(dut)
        prog, syms = o.assemble("i2c_master.s")
        rec.notes.append("I2C_Q %d cycles: a bit of about 3 * I2C_Q + 20 cycles, %.0f kHz (fw/i2c_master.s)" % (
            syms["I2C_Q"], o.CLK_HZ / (3 * syms["I2C_Q"] + 20) / 1e3))
        await host.load_program(prog)
        await host.set_pc(0, syms["i2c_init"])
        await host.run(0b01)
        await o.release_core(dut)
        await target.init()
        for i in range(o.TRANSFERS):
            data = write_frame(r)
            await host.push(0, [START, WRITE, len(data) + 1, addr << 1] + data + [STOP])
            st = await host.pop(0, 1, wait=True)
            assert st == [0], "write %d: Keyer's status %s (0 = every byte ACKed)" % (i, st)
            await target.write_check(i, data)
            rec.ok("write (Keyer->target)")
            pre, n = read_frame(r)
            want = await target.read_prepare(r, n)
            cmd = [START]
            if pre:
                cmd += [WRITE, len(pre) + 1, addr << 1] + pre + [START]
            cmd += [WRITE, 1, (addr << 1) | 1, READ, n, STOP]
            await host.push(0, cmd)
            got = await host.pop(0, n + 1 + (1 if pre else 0), wait=True)
            sts, got = got[:len(got) - n], got[len(got) - n:]
            assert all(s == 0 for s in sts), "read %d: Keyer's status %s (0 = every byte ACKed)" % (i, sts)
            await target.read_check(i, want, got)
            rec.ok("read (target->Keyer)")
            dut._log.info("transfer %d: wrote %s; read %s%s" % (i, bytes(data).hex(), bytes(got).hex(),
                                                                " after %s" % bytes(pre).hex() if pre else ""))
            errs = target.errors()
            assert not errs, "transfer %d: the target reports %s" % (i, errs)
        await ClockCycles(dut.clk, 2000)
        assert (await host.levels())[1] == 0, "Keyer pushed bytes nobody asked for"
    await o.run_pair(dut, pair, body)
