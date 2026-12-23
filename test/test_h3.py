# SPDX-License-Identifier: Apache-2.0
"""QA's H3, fixed in the chip (SEMANTICS 0.14, sections 9 and 10.3;
DECISIONS D-100): a host PC write for thread 1 that lands at the end of the
cycle in which thread 0 commits START on thread 1 is applied (thread 1 is
not running during that cycle), and thread 1's first slot executes the word
at the written PC. Before the fix the chip executed the word fetched in the
START cycle from the old PC once, with PC = the written value, so the word
at the written PC was skipped.

Thread 0 runs `DELAY 120; START; HALT`. Thread 1 is stopped with its PC at
word A (`SET 18; HALT`); the host writes PC1 = B (`SET 19; HALT`). Each
pin the threads can set is watched at the pads (uo[2] = pin 18, uo[3] =
pin 19, uo[4] = pin 20) from the CTRL write on.

The PC1 write is timed against START at the pins: a calibration run with no
PC write shows A's pin rising in cycle k, so thread 1 executed A at k - 1
(5.3: a pin set at slot c shows from c + 1) and START committed at s = k - 2
(9: the other thread executes at its next slot, the very next cycle). The
run is then repeated from reset with the same transactions and the PC1
write placed so that its byte completes in e + 3 and is asserted in
e + 4 = s + d (10.2), for
  d = 0   the race: expect B's pin, never A's;
  d = -1  the write lands the cycle before START (thread 1 stopped): B;
  d = +1  the write lands in thread 1's first slot (thread 1 running
          during that cycle, 10.3: ignored): A, never B.
Each run also checks, on the core's own signals, that START commits and the
PC write is asserted d cycles apart (d = 0: in the same cycle), as QA's red
team 5 does; those probes are a check on the set-up, not on the result.
At gate level (and with KEYER_PADS_ONLY=1) there are no such signals: the
Keyer-N model runs on the same pads from the reset (keyer_tb.PadLockstep,
every pad compared every cycle) and the set-up check reads the model's
START commit and PC write instead; the result is read at the pads as on
the RTL.

Tile kinds (section 19): tile 0 (512 words, every build), its PC byte-1
race too (PC1 byte 1 sets bit 8: B = 0x106, `SET 20`, while byte 0 alone
gives 0x006, `SET 19`), and tile 1 of the hybrid (256 words, keyer-s0's
tile with the fix; `make NCORES=3 MEM512=1`, skipped in other builds).
The lockstep tests are untouched: the golden model is changed separately
(D-100) and the lockstep across this race is checked after both merge.
"""
import os

import cocotb
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

import keyerasm
from keyer_tb import PADS_ONLY, PadLockstep, Pads, SpiMaster, clock, reset, ival, R_CTRL, R_PC1

N = int(os.environ.get("KEYER_NCORES", "2"))
MEM512 = int(os.environ.get("KEYER_MEM512", "255"))
R_CORESEL, R_OWN = 0x70, 0x72
HYB_SKIP = N < 2 or (MEM512 >> 1) & 1 == 1
HYB_REASON = "needs tile 1 built with 256 words (make NCORES=3 MEM512=1); this build has MEM512 = %d" % MEM512

SRC = """
        .org 0
t0:     DELAY 120
        START
        HALT
        .org 4
a:      SET 18
        HALT
b:      SET 19
        HALT
"""
SRC_HI = SRC + """
        .org 0x106
bhi:    SET 20
        HALT
"""
PINS = (18, 19, 20)
A = 4                                               # thread 1's PC before the write


def wave(cmd, data, half=4, gap=4):
    """Per-cycle pad values (sck, mosi, csn, tag) of one transaction within
    SEMANTICS 10.1 (half-period >= 4, SCK low at both CS_n edges, CS_n high
    >= 4 cycles after). Tag ("rise", byte, bit) on each SCK rise, byte 0 =
    the command byte."""
    seq = [(0, 0, 0, None)] * half
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            seq += [(0, m, 0, None)] * half
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, None)] * half
    seq += [(0, 0, 1, None)] * gap
    return seq


IDLE = (0, 0, 1, None)


class ModelProbe(PadLockstep):
    """The pads-only stand-in for the core and host probes: a PadLockstep
    that also records, for each cycle c, what the probes give on the RTL:
    CYC, the slot's thread, whether the tile committed, the word it
    executed, and the threads whose PC a host write asserted in c (bit t),
    all from the model."""

    def __init__(self, dut, pads, tile):
        PadLockstep.__init__(self, dut, pads, tile=tile)
        self.rec = {}
        self._pcw = 0
        t = self.m
        for name in ("host_pc_byte", "host_set_pc"):      # 512-word tile, 256-word tile
            orig = getattr(t, name, None)
            if orig is not None:
                def noted(tid, *a, _orig=orig):
                    self._pcw |= 1 << tid
                    return _orig(tid, *a)
                setattr(t, name, noted)

    def step_in_readonly(self):
        t, c = self.m, self.chip.cycle
        tid = c & 1
        th = t.threads[tid]
        ir = t.imem[th.pc % len(t.imem)]
        cyc, before = t.cyc, self.retired
        self._pcw = 0
        PadLockstep.step_in_readonly(self)
        self.rec[c] = dict(cyc=cyc, tid=tid, commit=int(self.retired != before),
                           ir=ir if t.executed else -1, pc_we=self._pcw)


async def setup(dut, tile, words, lineage):
    """Reset, select the tile (and give it pins 18 to 20), load the program
    (segments (base, words)), PC1 = A. Returns the pads and the tile's core
    and host."""
    pads = Pads(dut)
    await reset(dut, pads)
    if hasattr(dut, "lineage_on"):
        # after the reset, as test.start() does (BUGS 119). tb.v compares the
        # 0.7 tile with src/keyer_s0_tile, which has the D-100 fix too, so the
        # race itself is inside that comparison; the byte-1 case uses words
        # and a PC past 255 (SEMANTICS 17.1, 17.2) and turns it off
        dut.lineage_on.value = int(lineage)
    spi = SpiMaster(dut, pads, half=4)
    if tile != 0:
        await spi.write(R_CORESEL, [1 << tile])
        own = [0b001] * 14
        own[8] = own[9] = own[10] = 1 << tile           # uo2, uo3, uo4 (pins 18 to 20)
        await spi.write(R_OWN, own)
    for base, seg in words:
        await spi.load_program(seg, base=base)
    await spi.set_pc(1, A)
    await ClockCycles(dut.clk, 8)
    t = getattr(dut.user_project, "tile%d" % tile).u_tile
    return pads, t.u_core, t.u_host


async def setup_pads(dut, tile, words, lineage):
    """setup() at the pads: the same reset and transactions with a
    ModelProbe following from the reset. Returns (pads, probe, None)."""
    pads = Pads(dut)
    await reset(dut, pads)
    if hasattr(dut, "lineage_on"):              # RTL with KEYER_PADS_ONLY=1: as setup()
        dut.lineage_on.value = int(lineage)
    probe = ModelProbe(dut, pads, tile)

    async def host():
        spi = SpiMaster(dut, pads, half=4)
        if tile != 0:
            await spi.write(R_CORESEL, [1 << tile])
            own = [0b001] * 14
            own[8] = own[9] = own[10] = 1 << tile
            await spi.write(R_OWN, own)
        for base, seg in words:
            await spi.load_program(seg, base=base)
        await spi.set_pc(1, A)
        await ClockCycles(dut.clk, 8)

    task = cocotb.start_soon(host())
    await probe.run(10 ** 6, until=lambda _: task.done())
    return pads, probe, None


async def drive(dut, pads, core, host, seq, tail):
    """Drive seq cycle by cycle (index i = the cycle the values are on the
    pads), then `tail` idle cycles. Returns per-cycle samples."""
    out = []
    probe = core if isinstance(core, ModelProbe) else None
    if probe is not None:                           # the cycle setup_pads() ended in
        await ReadOnly()
        probe.step_in_readonly()
    for i, (sck, mosi, csn, _) in enumerate(seq + [IDLE] * tail):
        await RisingEdge(dut.clk)
        pads.set_spi(sck, mosi, csn)
        await ReadOnly()
        if probe is not None:
            probe.cycle += 1
            c = probe.chip.cycle
            probe.step_in_readonly()                # compares every pad with the model
            out.append(dict(probe.rec[c], uo=ival(dut.uo_out)))
        else:
            out.append(dict(cyc=ival(core.cyc), tid=ival(core.tid), commit=ival(core.commit),
                            ir=ival(core.ir), pc_we=ival(host.pc_we), uo=ival(dut.uo_out)))
    await RisingEdge(dut.clk)                       # out of the read-only phase
    return out


def pins_seen(samples):
    """Firmware pins 18 to 20 that were ever high at the pads."""
    seen = set()
    for s in samples:
        assert s["uo"] >= 0, "uo_out has X or Z bits"
        for p in PINS:
            if (s["uo"] >> (p - 16)) & 1:
                seen.add(p)
    return seen


async def race(dut, tile, byte1=False):
    clock(dut)
    if hasattr(dut, "compat_on") and tile != 0:
        dut.compat_on.value = 0                     # the host addresses the front end (16.4)
    w, sym, _ = keyerasm.assemble(SRC_HI if byte1 else SRC)
    assert sym["a"] == A
    segs = sorted({a & ~0xFF for a in w})
    words = [(b, [w.get(a, 0) for a in range(b, max(x for x in w if x & ~0xFF == b) + 1)]) for b in segs]
    start_word = w[1]
    ctrl = wave(0x80 | R_CTRL, [0b01])
    pc_data = [sym["b"], 1] if byte1 else [sym["b"]]
    pcw = wave(0x80 | R_PC1, pc_data)
    last = len(pc_data)                             # the byte whose e + 4 is placed
    e = next(i for i, s in enumerate(pcw) if s[3] == ("rise", last, 7))
    a_pin, b_pin = (19, 20) if byte1 else (18, 19)

    async def set_up():
        if PADS_ONLY:
            return await setup_pads(dut, tile, words, not byte1)
        return await setup(dut, tile, words, not byte1)

    # calibration: CTRL RUN = 01 and no PC write
    pads, core, host = await set_up()
    cal = await drive(dut, pads, core, host, ctrl, 400)
    k = next(i for i, s in enumerate(cal) if (s["uo"] >> 2) & 1)
    s_start = k - 2
    st = [i for i, s in enumerate(cal) if s["commit"] == 1 and s["tid"] == 0 and s["ir"] == start_word]
    assert st == [s_start], "calibration: pin 18 rose in cycle %d, START committed in %s" % (k, st)
    cyc0 = cal[0]["cyc"]

    for d in (0, -1, 1):
        gap = s_start + d - (len(ctrl) + e + 4)
        assert gap >= 4, "DELAY too short for the PC write (gap %d)" % gap
        pads, core, host = await set_up()
        seq = ctrl + [IDLE] * gap + pcw
        run = await drive(dut, pads, core, host, seq, 200)
        assert run[0]["cyc"] == cyc0, "the run starts at cycle %d, the calibration at %d" % (run[0]["cyc"], cyc0)
        st = [i for i, s in enumerate(run) if s["commit"] == 1 and s["tid"] == 0 and s["ir"] == start_word]
        pw = [i for i, s in enumerate(run) if s["pc_we"] > 0 and (s["pc_we"] & 2)]
        assert st == [s_start] and pw[-1] == s_start + d, \
            "set-up, d = %d: START committed in %s, PC1 write pulses in %s, expected the last at %d" \
            % (d, st, pw, s_start + d)
        seen = pins_seen(run)
        want = {a_pin} if d == 1 else {b_pin}
        dut._log.info("tile %d%s d = %+d: START and the PC1 write in cycles %d, %d; pins set %s",
                      tile, " (PC byte 1)" if byte1 else "", d, st[0], pw[-1], sorted(seen))
        assert seen == want, (
            "tile %d%s, PC1 write landing %+d cycle(s) from START: SEMANTICS 9 / 10.3 (D-100) give "
            "pin %s only, the pads showed %s" % (tile, " (PC byte 1)" if byte1 else "", d,
                                                 sorted(want), sorted(seen)))


@cocotb.test()
async def test_h3_tile0_pc_write_in_start_cycle(dut):
    """Tile 0 (512 words): a PC1 byte-0 write in the START cycle takes effect
    for thread 1's first slot; one cycle earlier too; one cycle later is
    ignored."""
    await race(dut, 0)


@cocotb.test()
async def test_h3_tile0_pc_byte1_in_start_cycle(dut):
    """Tile 0 (512 words): PC1 byte 1 (bit 8) in the START cycle takes effect
    for thread 1's first slot (word 0x150, not 0x050); controls as above."""
    await race(dut, 0, byte1=True)


def hyb_test(f):
    t = cocotb.test(skip=HYB_SKIP)(f)
    if hasattr(cocotb, "skipif"):
        t = cocotb.skipif(HYB_SKIP, reason=HYB_REASON)(t)
    return t


@hyb_test
async def test_h3_tile1_256_pc_write_in_start_cycle(dut):
    """Tile 1 of the hybrid (256 words, keyer-s0's tile with the D-100 fix):
    the same race and controls as tile 0."""
    await race(dut, 1)
