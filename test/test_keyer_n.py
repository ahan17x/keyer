# SPDX-License-Identifier: Apache-2.0
"""Keyer-N (SEMANTICS 16 and 18, D-062, D-073) in lockstep: the RTL top against the
Keyer-N golden model (tools/keyersim_n.py), every cycle, every tile.

The model's front end is pin level (it decodes SCK, MOSI and CS_n itself),
so CORESEL, OWN, the select gating of 16.1 and the crossbar of 16.3 are
compared with the RTL independently. Each tile's own host interface is
mirrored from the RTL into its keyersim.Machine, as the single-tile
lockstep does (keyer_tb.Lockstep; tile_hosts=False in the model).

Compared every cycle: the pads (uo, uio_out, uio_oe), `sel`, `own`, `pass`
and `loop` (18), every tile's ui_in (16.1, 18.3: the CS_n gating and the
loopback), and for every tile everything keyer_tb.Lockstep compares for
tile 0 (pins,
running, PCs, timers, capture/replay and serializer state, the execution
record, registers after write-back).

The number of tiles follows the build: test/Makefile passes NCORES (default
2) to tb.v and exports it as KEYER_NCORES. The N = 2 tests use tiles 0 and
1 and pass at any NCORES >= 2 (the other tiles stay idle and are still
compared); the N = 3 tests (D-069) need `make NCORES=3` and are skipped in
any other build.
"""
import os
import sys

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import keyerasm  # noqa: E402
import keyersim_n  # noqa: E402
import protomodels_can as pc  # noqa: E402
from can_host import pack_frame, parse_records  # noqa: E402
from keyer_tb import (PADS_ONLY, Lockstep, PadLockstep, Pads, SpiMaster, clock, ival, reset,  # noqa: E402
                      R_ID, R_INBOX0, R_OUTBOX0, R_LEVELS)

GL = os.environ.get("GATES") == "yes"
FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")
N = int(os.environ.get("KEYER_NCORES", "2"))   # tiles in the build (test/Makefile NCORES)
MEM512 = int(os.environ.get("KEYER_MEM512", "255"))   # per-tile memory (test/Makefile MEM512, SEMANTICS 19)
R_CORESEL, R_IRQSRC, R_OWN, R_MCID, R_PASS, R_LOOP = 0x70, 0x71, 0x72, 0x73, 0x74, 0x75
R_IRQEN = 0x0C

# The N = 3 tests run only in a three-tile build: `make NCORES=3` (or the
# hybrid, NCORES=3 MEM512=1) on the RTL, and the gate-level netlist, which
# is the three-tile hybrid (src/config.json). cocotb.skipif (2.1) records
# the reason; with cocotb 2.0 the plain skip flag does the same.
N3_SKIP = N != 3
N3_REASON = "needs a three-tile build (make NCORES=3); this build has %d" % N


def n3_test(f):
    t = cocotb.test(skip=N3_SKIP)(f)
    if hasattr(cocotb, "skipif"):
        t = cocotb.skipif(N3_SKIP, reason=N3_REASON)(t)
    return t


# The N = 8 test (Q23, D-070) runs only in an eight-tile RTL build; the
# gate-level netlist has three tiles.
N8_SKIP = N != 8
N8_REASON = "needs an eight-tile RTL build (make NCORES=8); this build has %d%s" % (
    N, " (the gate-level netlist is the three-tile chip)" if GL else "")


def n8_test(f):
    t = cocotb.test(skip=N8_SKIP)(f)
    if hasattr(cocotb, "skipif"):
        t = cocotb.skipif(N8_SKIP, reason=N8_REASON)(t)
    return t


class LockstepN:
    """The RTL top and keyersim_n.KeyerN, cycle by cycle (module docstring).

    With PADS_ONLY (gate level) the constructor returns a
    keyer_tb.PadLockstep on the same model: every pad compared every cycle,
    each tile's host interface modelled at the pins instead of mirrored
    from the RTL, nothing inside the top read. The tests use model, ls[k]
    (m, retired), cycle, pads, on_cycle and level_log, which both have."""

    def __new__(cls, dut, pads, n=N):
        if PADS_ONLY:
            return PadLockstep(dut, pads, n=n, mem512=MEM512)
        return super().__new__(cls)

    def __init__(self, dut, pads, n=N):
        self.dut, self.pads, self.n = dut, pads, n
        self.model = keyersim_n.KeyerN(n=n, tile_hosts=False, mem512=MEM512)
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
        pas = ival(getattr(self.top, "pass"))   # a Python keyword
        for i in range(keyersim_n.OWN_BYTES):
            got = (own >> (i * self.n)) & ((1 << self.n) - 1)
            exp = m.fe.own[keyersim_n.own_pin(i)]
            if got != exp:
                self._fail("own byte %d" % i, exp, got)
            got = (pas >> (i * 8)) & 0xFF
            exp = m.fe.pass_[keyersim_n.own_pin(i)]
            if got != exp:
                self._fail("pass byte %d" % i, exp, got)
        loop = ival(self.top.loop)
        for j in range(keyersim_n.LOOP_BYTES):
            if (loop >> (j * 8)) & 0xFF != m.fe.loop[j]:
                self._fail("loop byte %d" % j, m.fe.loop[j], (loop >> (j * 8)) & 0xFF)
        ui_t = self.top.ui_t.value
        for k in range(self.n):
            got = str(ui_t)[8 * (self.n - 1 - k):8 * (self.n - k)]
            exp = "{:08b}".format(m.tile_ui(k))
            if got != exp:
                self._fail("tile %d ui_in" % k, exp, got)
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
            # the tiles' MISO (tile_hosts=False): the model needs it for
            # uo[0] and for LOOP of q = 0 (18.3); an X (see _check_top) is
            # taken as 0, and the ui_in comparison would catch it looped
            miso = "".join(str(getattr(self.top, "tile%d" % k).u_tile.uo_out.value)[-1] for k in range(self.n))
            m.tile_miso = int("1" in miso)
            self.ui_hist.append(ival(dut.ui_in) & 7)
            for ls in self.ls:
                ls.sync_irq_en()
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
    clock(dut)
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


@cocotb.test()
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
    prog = keyerasm.to_list(words, 256)

    async def host():
        mcid = await spi.read(R_MCID, 3)
        assert mcid == [N, 2, 0], mcid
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
    for k in range(2):                                   # tiles 0 and 1 run
        assert lsn.ls[k].retired > 50, (k, lsn.ls[k].retired)


async def can_exchange(dut, ta, tb, side=None, dump_name=None):
    """fw/can.s on tiles ta and tb, uio0 shared by the two (wired-AND,
    16.3): ta sends 0x244, tb 0x245; 0x244 wins arbitration, tb receives,
    ACKs and sends again, ta ACKs. RTL and model in lockstep throughout;
    the frames are checked with the independent CAN decoder on the pad and
    with the records both tiles return (D-064). Every other output stays
    with tile 0, except what `side` (an object with mask, own(list),
    async load(spi), on_cycle(lsn)) gives the tile it runs on. Returns
    (lsn, spi, the cycle the tiles started, (the first and the last edge
    of the CAN wire after it))."""
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    if side is not None:
        lsn.on_cycle.append(side.on_cycle)
    with open(os.path.join(FW, "can.s")) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 50_000_000})
    prog = keyerasm.to_list(words, 256)
    bit, sample = syms["CAN_BIT"] * syms["CAN_DIV"], syms["CAN_SP"] * syms["CAN_DIV"]
    a, b = (0x244, b"\x01\x02\x03"), (0x245, b"\xAA")
    both = (1 << ta) | (1 << tb)
    import sigrok_dump
    dump = sigrok_dump.start(dut, dump_name, {"can": 0}) if dump_name else None

    async def setup():
        await spi.write(R_CORESEL, [both])
        await spi.load_program(prog)
        await spi.set_pc(1, syms["feed"])
        await spi.write(R_CORESEL, [0b01])
        own = [0b01] * 14
        own[0] = both                                    # the CAN wire, shared
        if side is not None:
            side.own(own)
        await spi.write(R_OWN, own)
        await spi.write(R_CORESEL, [1 << ta])
        await spi.write(R_INBOX0 + 2, pack_frame(*a))    # INBOX1 of tile ta
        await spi.write(R_CORESEL, [1 << tb])
        await spi.write(R_INBOX0 + 2, pack_frame(*b))    # INBOX1 of tile tb
        if side is not None:
            await side.load(spi)
        await spi.write(R_CORESEL, [both | (side.mask if side else 0)])
        await spi.run(0b11)                              # every tile, the same cycle
        await spi.write(R_CORESEL, [0b00])               # no tile selected while the bus runs

    await with_host(lsn, setup())
    t_run = lsn.cycle
    rx, tx = {ta: [], tb: []}, {ta: [], tb: []}

    async def poll(until_cycle):
        """The host drains both CAN tiles' outboxes while the bus runs
        (each frame's record is 8 or 10 bytes; an outbox holds 16)."""
        from cocotb.triggers import ClockCycles
        while lsn.cycle < until_cycle:
            for k in (ta, tb):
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

    assert tx[ta] == [0x01], tx[ta]                     # tile ta sent at once
    assert tx[tb] == [0x02, 0x01], tx[tb]               # tile tb lost, retried, sent
    for k in (ta, tb):                                  # both tiles record every frame
        recs, _ = parse_records(rx[k])
        assert [(r["id"], bytes(r["data"]), r["ok"]) for r in recs] == [a + (True,), b + (True,)], (k, recs)
        assert lsn.ls[k].retired > 1000
    if dump is not None:
        meant = []
        for ident, data in (a, b):
            meant += ["ID %03X" % ident] + ["D %02X" % x for x in data]
            meant += ["CRC %04X" % pc.crc15(pc.frame_fields(ident, data)[:-15]), "ACK"]
        dump.finish(params={"bit_cycles": bit, "sample_cycles": sample}, meant={"can": meant})
    edges = [c for c, _ in log if c >= t_run]
    return lsn, spi, t_run, (edges[0], edges[-1])


@cocotb.test()
async def test_n_can_two_tiles_lockstep(dut):
    """fw/can.s on tiles 0 and 1, uio0 shared (wired-AND, 16.3): 0x244
    beats 0x245 in arbitration, the loser receives, ACKs and sends again,
    the winner ACKs. RTL and model in lockstep throughout; the frames are
    checked with the independent CAN decoder on the pad and with the
    records both tiles return (D-064)."""
    await can_exchange(dut, 0, 1, dump_name="can_pair")


@cocotb.test()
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
        await spi.load_program(keyerasm.to_list(mw, 256))
        await spi.write(R_CORESEL, [0b10])
        await spi.load_program(keyerasm.to_list(sw, 256))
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


# ---------------------------------------------------------------- N = 3 (D-069)

@n3_test
async def test_n3_front_end_lockstep(dut):
    """Three tiles (make NCORES=3), in lockstep with the model: MCID reports
    3; CORESEL selects each tile alone, each pair and all three (a word
    written to program memory lands only in the selected tiles; a read
    with a pair selected returns the OR of the two; sel = 0 reaches no
    tile); OWN gives uio1 and uo3 to tile 2 and reads back; tile 2 drives
    them while tile 0 drives uo3 high unseen; uo3 shared by tiles 0 and 2
    is the AND, then tile 0's alone; IRQSRC names tile 2, then tiles 0
    and 2, then tile 0."""
    from cocotb.triggers import ClockCycles
    assert N == 3, N3_REASON
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    w01, _, _ = keyerasm.assemble("""
        set   uo3                 ; tile 0 drives uo3 high; it shows only when tile 0 owns it
        ldi   r1, 0x12
    l:  inc   r1
        jmp   l
    """)
    w2, s2, _ = keyerasm.assemble("""
        oen   uio1
    l:  set   uo3
        set   uio1
        nop
        clr   uo3
        clr   uio1
        jmp   l
    irqt:
        ldi   r0, 0x5A            ; thread 1: one byte to outbox 1 (the IRQ), then halt
        push  r0
        halt
    """)
    phase = ["load"]
    seen = {}                                            # phase -> {(uo3, uio1 oe, uio1 out)}

    def watch(l):
        m = l.model
        seen.setdefault(phase[0], set()).add(((m.pad_uo >> 3) & 1, (m.pad_uio_oe >> 1) & 1,
                                             (m.pad_uio_out >> 1) & 1))
    lsn.on_cycle.append(watch)
    exp = {0: [0x1111, 0x0303, 0x0505, 0x0000],
           1: [0x2222, 0x0303, 0x0000, 0x0606],
           2: [0x3333, 0x0000, 0x0505, 0x0606]}

    async def host():
        assert await spi.read(R_MCID, 3) == [3, 2, 0]
        assert await spi.read(R_CORESEL, 2) == [0b001, 0]
        await spi.write(R_CORESEL, [0b111])
        assert await spi.read(R_CORESEL, 2) == [0b111, 0]
        # all three tiles; 0xF4 too: reading 0xF0-0xF3 also reads 0xF4, whose
        # first bit is on MISO as CS_n rises (SEMANTICS 10.1, 10.4), and memory
        # survives reset, so it must not be left to an earlier test (BUGS 189)
        await spi.write_entries(0xF0, [0] * 5)
        for k in range(3):                               # each tile alone
            await spi.write(R_CORESEL, [1 << k])
            await spi.write_entries(0xF0, [0x1111 * (k + 1)])
        for mask, addr, word in ((0b011, 0xF1, 0x0303), (0b101, 0xF2, 0x0505), (0b110, 0xF3, 0x0606)):
            await spi.write(R_CORESEL, [mask])           # each pair
            await spi.write_entries(addr, [word])
        for k in range(3):
            await spi.write(R_CORESEL, [1 << k])
            got = await spi.read_entries(0xF0, 4)
            assert got == exp[k], (k, got)
        for mask in (0b011, 0b101, 0b110, 0b111):        # a read from several: the OR
            await spi.write(R_CORESEL, [mask])
            got = await spi.read_entries(0xF0, 4)
            want = [0] * 4
            for k in range(3):
                if mask >> k & 1:
                    want = [x | y for x, y in zip(want, exp[k])]
            assert got == want, (mask, got, want)
        await spi.write(R_CORESEL, [0b000])              # no tile: a tile register reads 0
        assert await spi.read(R_ID, 1) == [0]
        await spi.write(R_CORESEL, [0b100])
        assert await spi.read(R_ID, 1) == [keyersim_n.ID_BYTE]

        await spi.write(R_CORESEL, [0b011])
        await spi.load_program(keyerasm.to_list(w01, 256))    # tiles 0 and 1
        await spi.write(R_CORESEL, [0b100])
        await spi.load_program(keyerasm.to_list(w2, 256))     # tile 2
        await spi.set_pc(1, s2["irqt"])
        await spi.write(R_IRQEN, [0x02])                 # outbox 1 non-empty
        await spi.write(R_CORESEL, [0b001])
        own = [0b001] * 14
        own[0] = 0b111                                   # uio0 shared by all three (none drives it)
        own[1] = 0b100                                   # uio1 to tile 2
        own[2] = 0b110                                   # uio2 shared by tiles 1 and 2
        own[9] = 0b100                                   # uo3 (pin 19) to tile 2
        await spi.write(R_OWN, own)
        assert await spi.read(R_OWN, 15) == own + [0]
        assert await spi.read(R_IRQSRC, 2) == [0, 0]
        await spi.write(R_CORESEL, [0b111])
        await spi.run(0b01)                              # thread 0 of every tile, the same cycle
        await spi.write(R_CORESEL, [0b100])
        await spi.run(0b11)                              # and tile 2's thread 1
        await ClockCycles(dut.clk, 200)
        phase[0] = "tile 2"
        assert await spi.read(R_IRQSRC, 2) == [0b100, 0]
        await spi.write(R_CORESEL, [0b001])
        await spi.write(R_IRQEN, [0x10])                 # inbox 0 empty: tile 0 raises IRQ too
        assert await spi.read(R_IRQSRC, 1) == [0b101]
        await spi.write(R_CORESEL, [0b100])
        assert await spi.drain_outbox(1) == [0x5A]
        assert await spi.read(R_IRQSRC, 1) == [0b001]
        await spi.write(R_CORESEL, [0b001])
        await spi.write(R_IRQEN, [0x00])
        assert await spi.read(R_IRQSRC, 1) == [0]
        phase[0] = "-"
        own[9] = 0b101                                   # uo3 shared by tiles 0 and 2
        await spi.write(R_OWN, own)
        phase[0] = "shared"
        await ClockCycles(dut.clk, 300)
        phase[0] = "-"
        own[9] = 0b001                                   # uo3 back to tile 0
        await spi.write(R_OWN, own)
        phase[0] = "tile 0"
        await ClockCycles(dut.clk, 300)

    await with_host(lsn, host(), extra=50)
    # (uo3, uio1 OE, uio1 out): tile 2's toggling while it owns uo3; the AND
    # with tile 0's 1 while shared; tile 0's constant 1 when it owns uo3
    assert {u for u, _, _ in seen["tile 2"]} == {0, 1}, seen["tile 2"]
    assert {u for u, _, _ in seen["shared"]} == {0, 1}, seen["shared"]
    assert {u for u, _, _ in seen["tile 0"]} == {1}, seen["tile 0"]
    for ph in ("tile 2", "shared", "tile 0"):
        assert {(oe, o) for _, oe, o in seen[ph]} == {(1, 0), (1, 1)}, (ph, seen[ph])
    for k in range(3):
        assert lsn.ls[k].retired > 50, (k, lsn.ls[k].retired)
    assert lsn.ls[2].m.threads[1].halted


@n3_test
async def test_n3_can_tiles_0_2_uart_tile_1(dut):
    """CAN between tiles 0 and 2 (fw/can.s, uio0 shared by the two) while
    tile 1 runs fw/uart.s at 115200 baud on the same chip at the same time:
    uo2 (its TX) is owned by tile 1 and looped back to ui3 (its RX) by an
    external wire. All three tiles start in the same cycle and run in
    lockstep with the model; the CAN frames are decoded on the uio0 pad
    and checked against both tiles' records, the UART bytes are decoded on
    the uo2 pad and come back through tile 1's outbox, and the UART frames
    overlap the CAN traffic."""
    import protomodels as pm
    assert N == 3, N3_REASON
    from cocotb.triggers import ClockCycles
    with open(os.path.join(FW, "uart.s")) as f:
        uw, us, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 50_000_000})
    data = list(b"Keyer-N x3!\n")

    class Uart:
        mask = 0b010

        def __init__(self):
            self.pads = None
            self.dec = pm.UartDecoder(pin=18, period=us["BAUD_DIV"])  # uo2 on the pad

        def own(self, own):
            own[8] = 0b010                               # uo2 (pin 18) to tile 1

        async def load(self, spi):
            await spi.write(R_CORESEL, [0b010])
            await spi.load_program(keyerasm.to_list(uw, 256))
            await spi.set_pc(1, us["rx_init"])
            await spi.write(R_INBOX0, data)

        def on_cycle(self, lsn):
            m, pads = lsn.model, lsn.pads
            tx = (m.pad_uo >> 2) & 1                     # the wire: uo2 -> ui3
            pads.set_fw_inputs((pads.ui & 0xF7) | (tx << 3), pads.uio_ext)
            self.dec.on_cycle(m)

    uart = Uart()
    lsn, spi, t_run, (c0, c1) = await can_exchange(dut, 0, 2, side=uart)

    async def drain():
        await ClockCycles(dut.clk, 200)
        await spi.write(R_CORESEL, [0b010])
        return await spi.drain_outbox(1)

    got = await with_host(lsn, drain())
    assert got == data, got
    assert uart.dec.errors == [], uart.dec.errors
    assert uart.dec.bytes == data, uart.dec.bytes
    during = [c for c in uart.dec.starts if c0 <= c <= c1]
    assert len(during) >= 3, (uart.dec.starts, c0, c1, t_run)
    assert lsn.ls[1].retired > 1000, lsn.ls[1].retired


@n8_test
async def test_n8_miso_in_the_cycle_that_acts_on_csn_high(dut):
    """Q23 (SEMANTICS 10.1, D-070), in an eight-tile build (make NCORES=8),
    in lockstep: the front end's MISO carries data up to and including the
    cycle that acts on CS_n high and is 0 from the next. Only here can a
    front-end byte have bit 7 set (a pin given to tile 7), so a read of OWN
    that stops just before such a byte leaves its MSB on MISO, loaded by
    the last SCK fall, in that acting cycle. uo[0] is compared every cycle,
    so the model and the RTL must agree on it; reads of every length 1 to
    14, against a table that alternates bit 7."""
    pads = await start(dut)
    spi = SpiMaster(dut, pads, half=4)
    lsn = LockstepN(dut, pads)
    own = [0x80 if i % 2 else 0x01 for i in range(14)]   # odd pins to tile 7 alone
    own[13] = 0x81                                       # the last pin shared by tiles 0 and 7

    async def host():
        assert await spi.read(R_MCID, 3) == [8, 2, 0]
        await spi.write(R_OWN, own)
        for k in range(1, 15):
            got = await spi.read(R_OWN, k)
            assert got == own[:k], (k, got)
        await spi.write(R_OWN, [0x01] * 14)

    await with_host(lsn, host(), extra=50)
