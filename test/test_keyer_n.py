# SPDX-License-Identifier: Apache-2.0
"""Keyer-N (SEMANTICS 16, D-062) in lockstep: the RTL top against the
Keyer-N golden model (tools/keyersim_n.py), every cycle, every tile.

The model's front end is pin level (it decodes SCK, MOSI and CS_n itself),
so CORESEL, OWN, the select gating of 16.1 and the crossbar of 16.3 are
compared with the RTL independently. Each tile's own host interface is
mirrored from the RTL into its keyersim.Machine, as the single-tile
lockstep does (keyer_tb.Lockstep; tile_hosts=False in the model).

Compared every cycle: the pads (uo, uio_out, uio_oe), `sel` and `own`, and
for every tile everything keyer_tb.Lockstep compares for tile 0 (pins,
running, PCs, timers, capture/replay and serializer state, the execution
record, registers after write-back).
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import keyerasm  # noqa: E402
import keyersim_n  # noqa: E402
import protomodels_can as pc  # noqa: E402
from can_host import pack_frame, parse_records  # noqa: E402
from keyer_tb import Lockstep, Pads, SpiMaster, ival, reset, R_INBOX0, R_OUTBOX0, R_LEVELS  # noqa: E402

GL = os.environ.get("GATES") == "yes"
FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")
N = 2
R_CORESEL, R_OWN, R_MCID = 0x70, 0x72, 0x73


class LockstepN:
    """The RTL top and keyersim_n.KeyerN, cycle by cycle (module docstring)."""

    def __init__(self, dut, pads, n=N):
        self.dut, self.pads, self.n = dut, pads, n
        self.model = keyersim_n.KeyerN(n=n, tile_hosts=False)
        self.ls = [Lockstep(dut, pads, tile=k, m=self.model.tiles[k]) for k in range(n)]
        self.top = dut.user_project
        self.cycle = 0
        self.level_log = []         # (cycle, uio pad level) on every change
        self.on_cycle = []          # callables(self) before each cycle
        self.ui_hist = []
        self.miso_x = 0             # cycles with a tile's MISO X (see _check_top)

    def _fail(self, what, exp, got):
        raise AssertionError("cycle %d: %s: model=%s RTL=%s" % (self.cycle, what, exp, got))

    def _check_top(self):
        m = self.model
        sel = ival(self.top.sel)
        if sel != m.fe.sel:
            self._fail("sel", m.fe.sel, sel)
        own = ival(self.top.own)
        for i in range(keyersim_n.OWN_BYTES):
            got = (own >> (i * self.n)) & ((1 << self.n) - 1)
            exp = m.fe.own[keyersim_n.own_pin(i)]
            if got != exp:
                self._fail("own byte %d" % i, exp, got)
        uo, uio_out, uio_oe = m.pads()
        # The model leaves the tiles' MISO to the caller (tile_hosts=False):
        # uo[0] = the front end's MISO | every tile's (16.2), the tiles' from
        # the RTL tile outputs, which the per-tile host check covers.
        # A tile's MISO is X after the last byte of an outbox read, when the
        # FIFO's next slot was never written (an unsampled cycle; silicon
        # shows a stale value; SpiMaster fails if it ever samples an X):
        # then the pad's bit 0 may be X and only bits 7..1 are compared.
        miso = [str(getattr(self.top, "tile%d" % k).u_tile.uo_out.value)[-1] for k in range(self.n)]
        mask = 0xFF
        if all(b in "01" for b in miso):
            uo = (uo & 0xFE) | (uo & 1) | int("1" in miso)
        else:
            mask = 0xFE
            self.miso_x += 1
        for name, exp, sig in (("uo_out", uo, self.dut.uo_out), ("uio_out", uio_out, self.dut.uio_out),
                               ("uio_oe", uio_oe, self.dut.uio_oe)):
            got = ival(sig) if mask == 0xFF or name != "uo_out" else int(str(sig.value)[:7], 2) << 1
            if got != (exp & (mask if name == "uo_out" else 0xFF)):
                tiles = " ".join("t%d uo=%s" % (k, getattr(self.top, "tile%d" % k).u_tile.uo_out.value)
                                 for k in range(self.n))
                self._fail(name, "%02X" % exp, "%s (%s; ui_in %s, recent %s)" % (
                    sig.value, tiles, self.dut.ui_in.value, self.ui_hist[-40:]))

    async def run(self, cycles, until=None):
        dut, m = self.dut, self.model
        pending = [None] * self.n
        for _ in range(cycles):
            for f in self.on_cycle:
                f(self)
            await ReadOnly()
            m.ext_ui = ival(dut.ui_in)
            m.ext_uio = ival(dut.uio_ext)
            self.ui_hist.append(ival(dut.ui_in) & 7)
            self._check_top()
            lvl = ival(dut.uio_in)
            if not self.level_log or self.level_log[-1][1] != lvl:
                self.level_log.append((self.cycle, lvl))
            recs = []
            for k, ls in enumerate(self.ls):
                ls.cycle = self.cycle
                ls._check_state()
                if pending[k] is not None:
                    ls._check_regs(pending[k])
                    pending[k] = None
                tid = ival(ls.core.tid)
                th = ls.m.threads[tid]
                snap = ls._snapshot_host()
                ls.m.host_port_busy = bool(snap["imem_we"] or snap["imem_re"])
                recs.append((tid, th.pc, ls.m.imem[th.pc], ival(ls.core.exec), ival(ls.core.commit),
                             ival(ls.core.pc_cur), ival(ls.core.ir), snap))
            done = m.step()
            for k, (ls, (tid, exp_pc, exp_ir, exec_, commit, pc_, ir, snap)) in enumerate(zip(self.ls, recs)):
                exp_exec = 1 if ls.m.executed else 0
                if exec_ != exp_exec:
                    self._fail("tile %d exec T%d pc=%02X" % (k, tid, exp_pc), exp_exec, exec_)
                if exec_:
                    if pc_ != exp_pc:
                        self._fail("tile %d pc_cur T%d" % (k, tid), "%02X" % exp_pc, "%02X" % pc_)
                    if ir != exp_ir:
                        self._fail("tile %d ir T%d" % (k, tid), "%04X" % exp_ir, "%04X" % ir)
                    if commit != (1 if done[k] else 0):
                        self._fail("tile %d commit T%d pc=%02X" % (k, tid, exp_pc), int(done[k]), commit)
                    if commit:
                        ls.retired += 1
                        pending[k] = tid
                ls._apply_host(snap)
            await RisingEdge(dut.clk)
            self.cycle += 1
            if until and until(self):
                return


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    # The host addresses the front end, so the frozen-design comparison of
    # tb.v (16.4) does not apply here.
    if hasattr(dut, "compat_on"):
        dut.compat_on.value = 0
    pads = Pads(dut)
    await reset(dut, pads)
    return pads


async def with_host(lsn, coro, extra=0):
    """Run the lockstep while the host coroutine runs, then `extra` cycles."""
    task = cocotb.start_soon(coro)
    while not task.done():
        await lsn.run(200)
    await lsn.run(extra)
    return task.result()


@cocotb.test(skip=GL)
async def test_n_front_end_lockstep(dut):
    """MCID, CORESEL (one tile, the other, both), OWN read back, a program
    loaded into both tiles at once and a different word into each, both
    tiles running, all in lockstep with the model."""
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    words, _, _ = keyerasm.assemble("""
        ldi r1, 0x12
    l:  inc r1
        jmp l
    """)
    prog = keyerasm.to_list(words)

    async def host():
        mcid = await spi.read(R_MCID, 3)
        assert mcid == [N, 1, 0], mcid
        await spi.write(R_CORESEL, [0b11])
        await spi.load_program(prog)                     # both tiles
        await spi.write(R_CORESEL, [0b10])
        await spi.load_program([0x0000], base=0x80)      # tile 1 only
        await spi.write(R_CORESEL, [0b01])
        own = [0b01] * 14
        own[0] = 0b11                                    # uio0 shared
        own[1] = 0b10                                    # uio1 to tile 1
        await spi.write(R_OWN, own)
        got = await spi.read(R_OWN, 15)
        assert got == own + [0], got
        await spi.write(R_CORESEL, [0b11])
        await spi.run(0b01)
        await spi.write(R_CORESEL, [0b01])

    await with_host(lsn, host(), extra=300)
    for k in range(N):
        assert lsn.ls[k].retired > 50, (k, lsn.ls[k].retired)


@cocotb.test(skip=GL)
async def test_n_can_two_tiles_lockstep(dut):
    """fw/can.s on both tiles, uio0 shared (wired-AND, 16.3): 0x244 beats
    0x245 in arbitration, the loser receives, ACKs and sends again, the
    winner ACKs. RTL and model in lockstep throughout; the frames are
    checked with the independent CAN decoder on the pad and with the
    records both tiles return (D-064)."""
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    with open(os.path.join(FW, "can.s")) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 50_000_000})
    prog = keyerasm.to_list(words)
    bit, sample = syms["CAN_BIT"] * syms["CAN_DIV"], syms["CAN_SP"] * syms["CAN_DIV"]
    a, b = (0x244, b"\x01\x02\x03"), (0x245, b"\xAA")
    import sigrok_dump
    dump = sigrok_dump.start(dut, "can_pair", {"can": 0})

    async def setup():
        await spi.write(R_CORESEL, [0b11])
        await spi.load_program(prog)
        await spi.set_pc(1, syms["feed"])
        await spi.write(R_CORESEL, [0b01])
        own = [0b01] * 14
        own[0] = 0b11                                    # the CAN wire, shared
        await spi.write(R_OWN, own)
        await spi.write(R_INBOX0 + 2, pack_frame(*a))    # INBOX1 of tile 0
        await spi.write(R_CORESEL, [0b10])
        await spi.write(R_INBOX0 + 2, pack_frame(*b))    # INBOX1 of tile 1
        await spi.write(R_CORESEL, [0b11])
        await spi.run(0b11)                              # both tiles, the same cycle
        await spi.write(R_CORESEL, [0b00])               # no tile selected while the bus runs

    await with_host(lsn, setup())
    t_run = lsn.cycle
    rx, tx = [[] for _ in range(N)], [[] for _ in range(N)]

    async def poll(until_cycle):
        """The host drains every tile's outboxes while the bus runs (each
        frame's record is 8 or 10 bytes; an outbox holds 16)."""
        from cocotb.triggers import ClockCycles
        while lsn.cycle < until_cycle:
            for k in range(N):
                await spi.write(R_CORESEL, [1 << k])
                c0 = lsn.cycle
                lv = await spi.read(R_LEVELS, 4)
                dut._log.info("poll tile %d at %d: levels %s (now %d)" % (k, c0, lv, lsn.cycle))
                if lv[1]:
                    rx[k] += await spi.read(R_OUTBOX0, lv[1])
                if lv[3]:
                    tx[k] += await spi.read(R_OUTBOX0 + 2, lv[3])
            await ClockCycles(dut.clk, 2000)

    await with_host(lsn, poll(t_run + int(2.6 * 130 * bit)))
    await with_host(lsn, poll(lsn.cycle + 1))          # one more pass after the bus is idle

    # the wire, decoded by the protocol model
    dec = pc.CanDecoder(bit, sample)
    log = [(c, v & 1) for c, v in lsn.level_log]
    prev, j = 1, 0
    for c in range(t_run, lsn.cycle):
        while j < len(log) and log[j][0] <= c:
            prev = log[j][1]
            j += 1
        dec.on_level(c, prev)
    assert len(dec.frames) == 2, dec.errors
    for f, (ident, data) in zip(dec.frames, (a, b)):
        assert f["errors"] == [], f["errors"]
        assert (f["id"], bytes(f["data"]), f["crc_ok"], f["acked"]) == (ident, data, True, True), f

    assert tx[0] == [0x01], tx[0]                       # tile 0 sent at once
    assert tx[1] == [0x02, 0x01], tx[1]                 # tile 1 lost, retried, sent
    for k in range(N):                                  # every tile records every frame
        recs, _ = parse_records(rx[k])
        assert [(r["id"], bytes(r["data"]), r["ok"]) for r in recs] == [a + (True,), b + (True,)], (k, recs)
        assert lsn.ls[k].retired > 1000
    meant = []
    for ident, data in (a, b):
        meant += ["ID %03X" % ident] + ["D %02X" % x for x in data]
        meant += ["CRC %04X" % pc.crc15(pc.frame_fields(ident, data)[:-15]), "ACK"]
    dump.finish(params={"bit_cycles": bit, "sample_cycles": sample}, meant={"can": meant})


@cocotb.test(skip=GL)
async def test_n_i2c_pair_lockstep(dut):
    """An I2C controller (fw/i2c_master.s, tile 0) and target (fw/i2c_slave.s,
    tile 1) on uio2/uio3, both tiles owning both pins (wired-AND, 16.3): a
    write of one data byte, then a pointer write and a repeated-START read.
    RTL and model in lockstep; the passive decoder of tools/protomodels.py
    and (KEYER_SIGROK_DIR) sigrok's i2c decoder read the pads."""
    import keyer_isa
    import protomodels as pm
    import sigrok_dump
    from cocotb.triggers import ClockCycles
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    Q = 30
    with open(os.path.join(FW, "i2c_master.s")) as f:
        mw, _, _ = keyerasm.assemble(f.read(), symbols={"I2C_Q": Q, "CLK_HZ": 50_000_000})
    with open(os.path.join(FW, "i2c_slave.s")) as f:
        sw, ssyms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 50_000_000})
    table = [(0x35 * i + 0x1B) & 0xFF for i in range(ssyms["TABLE_BYTES"])]
    twords = []
    for b in table:
        twords += [keyer_isa.encode("LDI", rd=0, imm=b), keyer_isa.encode("RET")]
    cmds = ([0x01, 0x03, 3, 0xA0, 0x10, 0x5C, 0x02]        # write 0x5C at 0x10
            + [0x01, 0x03, 2, 0xA0, 0x10]                 # set the pointer
            + [0x01, 0x03, 1, 0xA1, 0x04, 1, 0x02])       # repeated START, read 1
    dec = pm.I2cDecoder(scl=2, sda=3)
    lsn.on_cycle.append(lambda l: dec.on_cycle(l.model))
    dump = sigrok_dump.start(dut, "i2c_pair", {"scl": 2, "sda": 3})

    async def host():
        await spi.write(R_CORESEL, [0b01])
        await spi.load_program(keyerasm.to_list(mw))
        await spi.write(R_CORESEL, [0b10])
        await spi.load_program(keyerasm.to_list(sw))
        await spi.load_program(twords, base=ssyms["TABLE"])
        await spi.write(R_CORESEL, [0b01])
        own = [0b01] * 14
        own[2] = own[3] = 0b11                           # SCL, SDA shared
        await spi.write(R_OWN, own)
        await spi.write(R_CORESEL, [0b11])
        await spi.run(0b01)                              # thread 0 of both tiles
        await spi.write(R_CORESEL, [0b01])
        for b in cmds:
            while (await spi.levels())[0] >= 14:
                await ClockCycles(dut.clk, 200)
            await spi.write(R_INBOX0, [b])
        await ClockCycles(dut.clk, 20000)
        out = await spi.drain_outbox(0)
        await spi.write(R_CORESEL, [0b10])
        tgt = await spi.drain_outbox(0)
        return out, tgt

    out, tgt = await with_host(lsn, host())
    assert out == [0, 0, 0, table[0x10]], out             # three ACKed writes, the old byte
    assert tgt == [0x10, 0x5C], tgt                       # the target hands the write to its host
    assert dec.errors == [], dec.errors
    got = [(t[0], t[1], t[2], t[3], [b for b, _ in t[4]], t[5]) for t in dec.transfers]
    assert got == [("start", 0x50, 0, 0, [0x10, 0x5C], "stop"),
                   ("start", 0x50, 0, 0, [0x10], "restart"),
                   ("restart", 0x50, 1, 0, [table[0x10]], "stop")], got
    dump.finish(params={"i2c_q": Q},
                meant={"i2c": ["S", "AW 50", "ACK", "DW 10", "ACK", "DW 5C", "ACK", "P",
                               "S", "AW 50", "ACK", "DW 10", "ACK",
                               "Sr", "AR 50", "ACK", "DR %02X" % table[0x10], "NACK", "P"]})
