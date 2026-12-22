# SPDX-License-Identifier: Apache-2.0
"""Red team 12: the H3 fix (branch h3), the fetch-address bypass for a host
PC write that lands in the cycle the other thread commits START, on the
hybrid chip (NCORES = 3, MEM512 = 1: tile 0 has 512 words, tiles 1 and 2
are keyer-s0's 256-word tile plus D-100's fix). Written against
docs/SEMANTICS.md version 0.14 (sections 2.1, 2.3, 3.2, 7.6, 9, 10.2, 10.3,
10.5, 14.1, 14.5, 16.2, 19), docs/isa.md and src/ only.

Every probe drives the race at cycle level: a firmware thread (the
"starter") blocks in WT1 on pin 11 (or 12); the pin rises so that the
instruction under test (START, STOP, CAPC ...) commits in cycle S, and a host
transaction (built in `wave`, within 10.1's constraints, SCK half-period 4)
is timed so that the chosen data byte's side effect is asserted in cycle
A = e + 4 = S + delta (10.2). Expected results are worked out from the
spec text, cycle by cycle, and checked at the tile's firmware outputs uo_k
(16.1: 'A tile's outputs are uo_k[7:0]'; a SET is on the pads from the cycle
after its slot, 5.3) and by host reads (PC0/PC1, STAT, PINS, OUTBOX,
IMEM_DATA, CR_CTRL). Internal signals are used only to check the set-up
(START committed at S, the PC pulse asserted at A) and to explain a
failure.

Probes (tile 0 = 512 words, tile 1/2 = 256 words, selected with CORESEL):
  test_rt12_bypass_matrix           PC1 racing thread 0's START and PC0 racing
                                    thread 1's START; byte 0, byte 1, both
                                    bytes; delta -2..+2; bit 8 set and cleared
                                    (512); byte 1 ignored (256); tiles 0, 1, 2
  test_rt12_running_target          START on a running thread / STOP, with a
                                    PC write in that cycle (ignored), and the
                                    cycle after a STOP (applied)
  test_rt12_wrong_thread            PC write for the starter itself in its own
                                    START cycle (ignored, no bypass)
  test_rt12_no_start_no_disturb     PC writes for a stopped thread while the
                                    other thread runs a pin timeline and the
                                    replay engine runs: pads identical to a
                                    run without the write
  test_rt12_engine_at_start         replay (CAPC START) and capture (CAPC ARM)
                                    using the START cycle's fetch, PC write
                                    at S - 1, S, S + 1, S + 2; captured word's
                                    address; program words intact
  test_rt12_host_run                host RUN (CTRL) after a PC write, with and
                                    without soft reset; CTRL landing in the
                                    START cycle (host's run value wins)
  test_rt12_imem_around_pc_write    IMEM_DATA read / write right after PC
                                    writes (bypass active, threads stopped)
  test_rt12_halt_then_start         target HALTs the cycle before it is
                                    started; PC write in the HALT cycle
                                    (ignored) and the START cycle (applied)
  test_rt12_delay_waitd             target stopped inside DELAY / WAITD, then
                                    STARTed with and without a racing PC write
  test_rt12_ping_pong               thread 0 starts 1 with a racing PC1 write,
                                    then 1 starts 0 with a racing PC0 write
  test_rt12_call_lr                 first word at the written PC is CALL: LR
                                    is written PC + 1 (bit 8 included)
  test_rt12_multi_tile              tiles 0 and 1 (and 2) selected together:
                                    one PC write lands in every tile in the
                                    START cycle; byte 1 sets bit 8 in tile 0
                                    only
  test_rt12_ctrl_vs_start_halted    CTRL landing in the START cycle on a halted
                                    thread: running takes the host's value,
                                    halted follows START (2.3)

Result on origin/h3 (384d9a0, src as merged into qa at 16e8d61): every probe
passes; no disagreement with SEMANTICS 0.14 found. The harness's power was
checked on three mutants of the fix (redteam_12/mutants.diff, logs
redteam_12/mutant_m*.log): m1 (no bypass, the pre-fix RTL's fetch_addr =
pc_oth) fails 6 tests, m2 (bypass also while the thread runs) fails 3, m3
(bypass ignores byte 1's bit 8) fails 2.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import (Pads, SpiMaster, reset, R_CTRL, R_STAT, R_PC0, R_PC1,
                      R_IMEM_ADDR, R_IMEM_DATA, R_OUTBOX1, R_PINS)
from keyerasm import assemble

R_CORESEL = 0x70
R_NONE = 0x7F            # an unused register: "others: ignored" (10.3)
HALF = 4


def iv(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


def tile(dut, k):
    return getattr(dut.user_project, "tile%d" % k).u_tile


def is512(k):
    return k == 0        # MEM512 = 1: tile 0 only (SEMANTICS 19)


def wave(cmd, data, half=HALF, gap=4):
    """Per-cycle pad values (sck, mosi, csn, tag) of one transaction within
    SEMANTICS 10.1. Tags ('rise', byte, bit), byte 0 = command."""
    seq = [(0, 0, 0, "csfall")] + [(0, 0, 0, None)] * (half - 1)
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            seq += [(0, m, 0, None)] * half
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, None)] * half
    seq += [(0, 0, 1, "csrise")] + [(0, 0, 1, None)] * (gap - 1)
    return seq


async def boot(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=HALF)


async def fresh(dut, pads):
    """Hard reset (3.1) between cases; program memory is reloaded anyway."""
    await RisingEdge(dut.clk)
    pads.set_spi(0, 0, 1)
    pads.set_fw_inputs(0x00, 0xFF)
    await reset(dut, pads)
    await ClockCycles(dut.clk, 4)


async def load(spi, src):
    """Assemble and load only the defined words, in contiguous chunks."""
    w, sym, _ = assemble(src)
    addrs = sorted(w)
    chunks, cur = [], [addrs[0]]
    for a in addrs[1:]:
        if a == cur[-1] + 1:
            cur.append(a)
        else:
            chunks.append(cur)
            cur = [a]
    chunks.append(cur)
    for c in chunks:
        await spi.load_program([w[a] for a in c], base=c[0])
    return w, sym


def snap(t):
    c, h = t.u_core, t.u_host
    return dict(tid=iv(c.tid), exec=iv(c.exec), commit=iv(c.commit), pc_cur=iv(c.pc_cur),
                ir=iv(c.ir), pc_we=iv(h.pc_we), run_we=iv(h.run_we), running=iv(c.running),
                fetch_ok=iv(t.fetch_ok), uo=iv(t.uo_out) & 0xFC if iv(t.uo_out) >= 0 else -1,
                uio_out=iv(t.uio_out), imem_re=iv(h.imem_re), imem_we=iv(h.imem_we))


async def timed(dut, pads, cmd, data, anchor, delta, starter, lead, tiles=(0,), pin=0x08, tail=40):
    """Run one transaction (cmd, data) with data byte `anchor` asserted at
    A = e + 4 (10.2), and pin `pin` (ui bits) rising in cycle p = S - lead,
    where S = A - delta must have the parity of thread `starter` (the starter
    is blocked in WT1 on the pin; with lead = 2 + 2 j the j-th instruction
    after WT1 commits at S, 7.2). Returns (samples, S, A): samples[i][k] is
    tile k in the cycle of index i."""
    seq = wave(cmd, data)
    e = next(i for i, s in enumerate(seq) if s[3] == ("rise", anchor + 1, 7))
    A = e + 4
    S = A - delta
    p = S - lead
    assert p >= 1, "harness: pin edge before the transaction"
    c0 = tile(dut, 0).u_core
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        if (iv(c0.cyc) + 1 + S) % 2 == starter:
            break
    n = max(len(seq), S + tail)
    seq = seq + [(0, 0, 1, None)] * (n - len(seq))
    samples = []
    for i, (sck, mosi, csn, _tag) in enumerate(seq):
        await RisingEdge(dut.clk)
        pads.set_spi(sck, mosi, csn)
        if i == p:
            pads.set_fw_inputs((pads.ui & 0xF8) | pin, pads.uio_ext)
        await ReadOnly()
        samples.append({k: snap(tile(dut, k)) for k in tiles})
    await RisingEdge(dut.clk)
    return samples, S, A


def setup_check(samples, k, S, A, starter, start_word, pc_bit=None):
    """Set-up of a race (not a spec assertion): the starter commits
    start_word at S, and (if pc_bit) the PC pulse for that thread is asserted
    at A."""
    out = []
    st = [i for i, s in enumerate(samples)
          if s[k]["commit"] == 1 and s[k]["tid"] == starter and s[k]["ir"] == start_word]
    if S not in st:
        out.append("tile %d set-up: starter %d committed 0x%04x at %s, expected at S = %d"
                   % (k, starter, start_word, st[:4], S))
    if pc_bit is not None:
        pw = [i for i, s in enumerate(samples) if s[k]["pc_we"] > 0 and s[k]["pc_we"] & pc_bit]
        if A not in pw:
            out.append("tile %d set-up: PC pulse 0x%x at %s, expected at A = %d" % (k, pc_bit, pw, A))
    return out


def timeline(samples, k, lo, hi, want, what):
    """uo_k[7:2] in every cycle of [lo, hi) equals want(i); one message for
    the first difference."""
    for i in range(lo, min(hi, len(samples))):
        got, exp = samples[i][k]["uo"], want(i)
        if got != exp:
            x = [samples[j][k] for j in range(max(0, i - 3), i)]
            trace = "; ".join("i%d tid %d exec %d pc 0x%03x ir 0x%04x" % (max(0, i - 3) + n, s["tid"], s["exec"],
                                                                         s["pc_cur"], s["ir"]) for n, s in enumerate(x))
            return ["tile %d %s: uo[7:2] at cycle S%+d is 0x%02x, expected 0x%02x (%s)"
                    % (k, what, i - lo_ref[0], got, exp, trace)]
    return []


lo_ref = [0]


def pin_bit(p):
    """uo bit of firmware pin p (18..23 -> uo[2..7])."""
    return 1 << (p - 16)


async def sel(spi, mask):
    await spi.write(R_CORESEL, [mask])


async def read_pc(spi, t):
    b = await spi.read(R_PC0 + t, 2)
    return b[0] | (b[1] << 8), b


BASE = """
        .org 0x00
e0:     WT1 11
s0:     START
        HALT
        .org 0x10
e1:     WT1 11
s1:     START
        HALT
        .org 0x40
old:    SET 18
        HALT
        .org 0x50
new:    SET 19
        HALT
"""
HI = """
        .org 0x140
oldhi:  SET 22
        HALT
        .org 0x150
newhi:  SET 21
        HALT
"""
START_W = assemble("START")[0][0]
STOP_W = assemble("STOP")[0][0]
CAPC_W = assemble("CAPC r1")[0][0]


async def race(dut, pads, spi, k, starter, init_pc, data, anchor, delta, src=None, lead=4,
               start_word=START_W, reg=None, tail=40, extra=None):
    """One case on tile k: thread `starter` at its entry (0x00 / 0x10), the
    target t = 1 - starter stopped at init_pc; the host writes data to PC[t]
    (or `reg`) with byte `anchor` at S + delta."""
    t = 1 - starter
    await fresh(dut, pads)
    if k:
        await sel(spi, 1 << k)
    w, sym = await load(spi, src or (BASE + (HI if is512(k) else "")))
    await spi.set_pc(t, init_pc)
    await spi.set_pc(starter, sym["e%d" % starter])
    if extra:
        await extra(spi, sym)
    await spi.run(1 << starter)
    await ClockCycles(dut.clk, 8)
    reg = (R_PC0 + t) if reg is None else reg
    samples, S, A = await timed(dut, pads, 0x80 | reg, data, anchor, delta, starter, lead,
                                tiles=(k,), tail=tail)
    lo_ref[0] = S
    return samples, S, A, w, sym


async def finals(spi, t):
    pc, _ = await read_pc(spi, t)
    stat = (await spi.read(R_STAT, 1))[0]
    uo = (await spi.read(R_PINS, 3))[2]
    return pc, stat, uo


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_bypass_matrix(dut):
    """Probe: SEMANTICS 9 (0.14): START 'executes from PC[other] as it stands
    in that slot. This includes a host PC write for the other thread that
    lands at the end of the START cycle ... the thread's first slot executes
    the word at the written PC'; 10.3: 'byte 0: PC[t] <= {0, byte}; byte 1:
    PC[t][8] <= bit 0 (bits 7:1 ignored); each only if thread t is not running
    during that cycle'; 19: the 256-word tile has 0.6.1's bytes (PC: byte 0
    only, 'Byte 1 ignored'). Each case: the target's first slot is S + 1, so
    its SET is on uo from S + 2; final PC = executed address + 2 (SET, HALT)
    plus any later byte that lands while it is halted."""
    pads, spi = await boot(dut)
    fails = []
    P18, P19, P21 = pin_bit(18), pin_bit(19), pin_bit(21)
    # (name, tile, starter, init PC of target, data, anchor, delta, uo bit, final PC)
    cases = [
        ("pc1 b0 at S", 0, 0, 0x40, [0x50], 0, 0, P19, 0x052),
        ("pc1 b0 at S-1", 0, 0, 0x40, [0x50], 0, -1, P19, 0x052),
        ("pc1 b0 at S-2", 0, 0, 0x40, [0x50], 0, -2, P19, 0x052),
        ("pc1 b0 at S+1 (running: ignored)", 0, 0, 0x40, [0x50], 0, 1, pin_bit(18), 0x042),
        ("pc1 b0 at S+2 (running: ignored)", 0, 0, 0x40, [0x50], 0, 2, pin_bit(18), 0x042),
        ("pc0 b0 at S", 0, 1, 0x40, [0x50], 0, 0, P19, 0x052),
        ("pc0 b0 at S-1", 0, 1, 0x40, [0x50], 0, -1, P19, 0x052),
        ("pc0 b0 at S+1", 0, 1, 0x40, [0x50], 0, 1, pin_bit(18), 0x042),
        ("pc1 b1=1 at S", 0, 0, 0x40, [0x50, 0x01], 1, 0, P21, 0x152),
        ("pc1 b1=0xFF at S", 0, 0, 0x40, [0x50, 0xFF], 1, 0, P21, 0x152),
        ("pc1 b1=0xFE at S", 0, 0, 0x40, [0x50, 0xFE], 1, 0, P19, 0x052),
        ("pc1 b1=1 at S-1", 0, 0, 0x40, [0x50, 0x01], 1, -1, P21, 0x152),
        ("pc1 b1=1 at S+1 (ignored)", 0, 0, 0x40, [0x50, 0x01], 1, 1, P19, 0x052),
        ("pc1 b0 at S clears bit 8", 0, 0, 0x140, [0x50], 0, 0, P19, 0x052),
        ("pc1 b1=0 at S clears bit 8", 0, 0, 0x140, [0x50, 0x00], 1, 0, P19, 0x052),
        ("pc1 b1=1 at S, old bit 8 set", 0, 0, 0x140, [0x50, 0x01], 1, 0, P21, 0x152),
        ("pc1 b0 at S then b1 while halted", 0, 0, 0x40, [0x50, 0x01], 0, 0, P19, 0x152),
        ("pc1 b0 at S, 3 bytes (byte 2 ignored)", 0, 0, 0x40, [0x50, 0x00, 0x01], 0, 0, P19, 0x052),
        ("pc0 b1=1 at S", 0, 1, 0x40, [0x50, 0x01], 1, 0, P21, 0x152),
        ("pc0 b1=1 at S+1 (ignored)", 0, 1, 0x40, [0x50, 0x01], 1, 1, P19, 0x052),
        ("pc0 b0 at S clears bit 8", 0, 1, 0x140, [0x50], 0, 0, P19, 0x052),
        # 256-word tiles: 0.6.1's PC row, byte 1 ignored
        ("pc1 b0 at S", 1, 0, 0x40, [0x50], 0, 0, P19, 0x52),
        ("pc1 b0 at S-1", 1, 0, 0x40, [0x50], 0, -1, P19, 0x52),
        ("pc1 b0 at S+1 (ignored)", 1, 0, 0x40, [0x50], 0, 1, pin_bit(18), 0x42),
        ("pc0 b0 at S", 1, 1, 0x40, [0x50], 0, 0, P19, 0x52),
        ("pc0 b0 at S+1 (ignored)", 1, 1, 0x40, [0x50], 0, 1, pin_bit(18), 0x42),
        ("pc1 byte 1 at S (ignored in 256)", 1, 0, 0x40, [0x50, 0x01], 1, 0, P19, 0x52),
        ("pc1 b0 at S, byte 1 later (ignored)", 1, 0, 0x40, [0x50, 0x01], 0, 0, P19, 0x52),
        ("pc1 b0 at S", 2, 0, 0x40, [0x50], 0, 0, P19, 0x52),
        ("pc0 b0 at S", 2, 1, 0x40, [0x50], 0, 0, P19, 0x52),
    ]
    for (name, k, s, init, data, anchor, delta, bit, fpc) in cases:
        t = 1 - s
        samples, S, A, w, sym = await race(dut, pads, spi, k, s, init, data, anchor, delta)
        tag = "[tile %d, %s]" % (k, name)
        expect_pulse = is512(k) or anchor == 0
        f = setup_check(samples, k, S, A, s, START_W, (1 << t) if expect_pulse else None)
        f += timeline(samples, k, S - 6, S + 30, lambda i: bit if i >= S + 2 else 0,
                      "%s: target's first slot S + 1 runs the word at the PC as it stands" % tag)
        pc, stat, uo = await finals(spi, t)
        if pc != fpc or stat != 0x0C or uo != bit:
            f.append("%s: after: PC%d = 0x%03x (expected 0x%03x), STAT 0x%02x (expected 0x0C), "
                     "PINS uo 0x%02x (expected 0x%02x)" % (tag, t, pc, fpc, stat, uo, bit))
        for m in f:
            dut._log.error(m)
        fails += [tag + " " + m if not m.startswith("tile") else m + " " + tag for m in f]
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_running_target(dut):
    """Probe: 10.3 'each only if thread t is not running during that cycle,
    else ignored'; 9 START on a running thread changes nothing but running;
    STOP 'Its PC stays where it is'. (a) both threads run; thread 1 sits in
    WT1 11 and executes SET 18 at S + 1 while thread 0 commits START (on the
    running thread 1) at S and a PC1 write lands at S: ignored, no bypass:
    uo[2] from S + 2, PC1 = 0x43. (b) thread 0 commits STOP at S on thread 1
    (looping at 0x40) with a PC1 write at S: ignored, PC1 = 0x40; at S + 1
    (thread 1 stopped during S + 1): applied, PC1 = 0x50."""
    pads, spi = await boot(dut)
    fails = []
    src_a = """
        .org 0x00
e0:     WT1 11
        START
        HALT
        .org 0x40
e1:     WT1 11
        SET 18
        HALT
        .org 0x50
        SET 19
        HALT
"""
    src_b = """
        .org 0x00
e0:     WT1 11
        STOP
        HALT
        .org 0x40
e1:     BRA e1
        .org 0x50
        SET 19
        HALT
"""
    for k in (0, 1):
        for delta in (0, -1):
            # (a) thread 1 running: thread 1's WT1 at p + 3, SET 18 at p + 5 = S + 1
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, src_a)
            await spi.set_pc(1, 0x40)
            await spi.run(0b11)
            await ClockCycles(dut.clk, 8)
            samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, delta, 0, 4, tiles=(k,))
            lo_ref[0] = S
            tag = "[tile %d, (a) START on running thread 1, PC1 write at S%+d]" % (k, delta)
            f = setup_check(samples, k, S, A, 0, START_W, 0b10)
            f += timeline(samples, k, S - 6, S + 30, lambda i: pin_bit(18) if i >= S + 2 else 0, tag)
            pc, stat, uo = await finals(spi, 1)
            if pc != 0x43 or uo != pin_bit(18):
                f.append("%s: PC1 0x%03x (expected 0x043), uo 0x%02x (expected 0x04)" % (tag, pc, uo))
            fails += f
        for delta, fpc in ((0, 0x40), (1, 0x50)):
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, src_b)
            await spi.set_pc(1, 0x40)
            await spi.run(0b11)
            await ClockCycles(dut.clk, 8)
            samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, delta, 0, 4, tiles=(k,))
            lo_ref[0] = S
            tag = "[tile %d, (b) STOP at S, PC1 write at S%+d]" % (k, delta)
            f = setup_check(samples, k, S, A, 0, STOP_W, 0b10)
            f += timeline(samples, k, S - 6, S + 30, lambda i: 0, tag)
            pc, stat, uo = await finals(spi, 1)
            if pc != fpc or stat & 3 != 0:
                f.append("%s: PC1 0x%03x (expected 0x%03x), STAT 0x%02x (both stopped)" % (tag, pc, fpc, stat))
            fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_wrong_thread(dut):
    """Probe: a PC write for the starter itself (running) in its own START
    cycle is ignored (10.3) and must not redirect the started thread's fetch:
    thread 1 runs its own PC1 = 0x40 (SET 18) at S + 1; PC0 reads 0x003."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for starter in (0, 1):
            t = 1 - starter
            samples, S, A, w, sym = await race(dut, pads, spi, k, starter, 0x40, [0x50], 0, 0,
                                               reg=R_PC0 + starter)
            tag = "[tile %d, PC%d write at thread %d's START cycle]" % (k, starter, starter)
            f = setup_check(samples, k, S, A, starter, START_W, 1 << starter)
            f += timeline(samples, k, S - 6, S + 30, lambda i: pin_bit(18) if i >= S + 2 else 0, tag)
            pcs, _ = await read_pc(spi, starter)
            pct, _ = await read_pc(spi, t)
            ent = sym["e%d" % starter] + 3
            if pcs != ent or pct != 0x42:
                f.append("%s: PC%d 0x%03x (expected 0x%03x, the write ignored), PC%d 0x%03x (expected 0x042)"
                         % (tag, starter, pcs, ent, t, pct))
            fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
NODIST = """
        .org 0x00
e0:     LDI r3, 4
        LDI r2, 0x0F
        OUTOE r2
        WT1 11
        CAPC r3
        SET 18
        CLR 18
        SET 20
        SET 22
        CLR 20
        CLR 22
        SET 23
        CLR 23
        SET 18
        HALT
        .org 0x40
        SET 19
        HALT
        .org 0x50
        SET 21
        HALT
        .org 0x80
        .word 0x0025, 0x002A, 0x0025, 0x002A, 0x0025, 0x002A, 0x0025, 0x002A, 0x0025, 0x002A
"""


@cocotb.test()
async def test_rt12_no_start_no_disturb(dut):
    """Probe: a PC1 write that lands while thread 1 is stopped and no START
    commits (the fetch bypass is active, its fetch unused, 2.1) must not
    disturb thread 0 or the replay engine (14.1, 14.6, 14.7: the engine owns
    the port in free cycles, which are exactly thread 0's slots here). Thread 0
    starts a replay (CAPC, 10 entries of delta 2 on uio[3:0]) and toggles uo
    pins every slot; the PC1 write lands at each of six consecutive cycles.
    The tile's uo and uio_out in every cycle must equal those of a run whose
    transaction writes an unused register (R 0x7F, ignored, 10.3); afterwards
    the replay is done with no underrun (CR_CTRL 0x20 bits), and a host RUN of
    thread 1 executes from the written PC (0x50: SET 21)."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        ref = None
        for reg, delta in [(R_NONE, 0)] + [(R_PC1, d) for d in (-2, -1, 0, 1, 2, 3)]:
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, NODIST)
            await spi.rep_config(0, 0xF, 0x80, 10)
            await spi.set_pc(1, 0x40)
            await spi.run(0b01)
            await ClockCycles(dut.clk, 8)
            # pin rises at p; WT1 at p + 2; CAPC at p + 4; the write at A = S + delta, S = p + 10
            samples, S, A = await timed(dut, pads, 0x80 | reg, [0x50], 0, delta, 0, 10, tiles=(k,), tail=50)
            tl = [(s[k]["uo"], s[k]["uio_out"]) for s in samples[S - 12:S + 40]]
            tag = "[tile %d, PC1 write at S%+d, thread 1 stopped]" % (k, delta)
            if reg == R_NONE:
                ref = tl
                applies = [i - S for i in range(S - 12, S + 40)
                           if i > 0 and samples[i][k]["uio_out"] != samples[i - 1][k]["uio_out"]]
                dut._log.info("tile %d reference: uio_out changes at S%s", k, applies)
                if len(applies) != 10 or any(b - a != 2 for a, b in zip(applies, applies[1:])):
                    fails.append("tile %d reference: replay applies at %s, expected 10 two cycles apart" % (k, applies))
            else:
                if not any(s[k]["pc_we"] & 2 for s in samples[A:A + 1]):
                    fails.append(tag + " set-up: no PC1 pulse at A")
                for j, (a, b) in enumerate(zip(ref, tl)):
                    if a != b:
                        fails.append("%s: cycle S%+d uo/uio_out 0x%02x/0x%02x, reference 0x%02x/0x%02x"
                                     % (tag, j - 12, b[0], b[1], a[0], a[1]))
                        break
            crs = (await spi.read(0x11, 1))[0]
            if crs & 0x70 != 0x20:
                fails.append("%s: CR_CTRL 0x%02x, expected replay done without underrun (bits 6:4 = 010)" % (tag, crs))
            if reg != R_NONE:
                pc, _ = await read_pc(spi, 1)
                await spi.run(0b10)
                await ClockCycles(dut.clk, 8)
                uo = (await spi.read(R_PINS, 3))[2]
                if pc != 0x50 or not uo & pin_bit(21) or uo & pin_bit(19):
                    fails.append("%s: PC1 0x%03x (expected 0x050), then a host RUN: uo 0x%02x (expected SET 21, not SET 19)"
                                 % (tag, pc, uo))
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
ENGINE = """
        .org 0x00
e0:     LDI r1, {r1}
        WT1 11
        CAPC r1
s0:     START
        HALT
        .org 0x40
old:    SET 18
        HALT
        .org 0x50
new:    SET 19
        HALT
        .org 0x80
        .word 0x0010
"""


@cocotb.test()
async def test_rt12_engine_at_start(dut):
    """Probe: 9: 'if an engine used the START cycle's fetch, its slot after
    that, two cycles later', 'from PC[other] as it stands in that slot'; 14.1:
    cycle S is free (thread 1 is not running during S). Thread 0 commits CAPC
    at S - 2 and START at S. Replay (r1 = 4): rep_active from S - 1, S - 1 is
    not free (thread 0 runs at S), so the engine fetches at S. Capture
    (r1 = 1, tmask 0, len 1): triggers at S - 1, its entry is written at S, the
    first free cycle. Either way thread 1 first executes at S + 3, so SET is
    on uo from S + 4, at the PC written at S - 1 or S (applied: thread 1 not
    running), not one written at S + 1 or S + 2 (running). Capture: the
    entry {0, s} = 0x000F lands at cap_base 0x30 and words 0x40, 0x50 are
    intact (the bypass does not steer the engine's address)."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for eng in ("replay", "capture"):
            for delta, bit in ((-1, pin_bit(19)), (0, pin_bit(19)), (1, pin_bit(18)), (2, pin_bit(18))):
                r1 = 4 if eng == "replay" else 1

                async def extra(spi, sym, r1=r1, eng=eng):
                    if eng == "replay":
                        await spi.rep_config(6, 0, 0x80, 1)
                    else:
                        await spi.cap_config(0, 0xF, 0, 0, 0x30, 1)
                await fresh(dut, pads)
                if k:
                    await sel(spi, 1 << k)
                w, sym = await load(spi, ENGINE.replace("{r1}", str(r1)))
                await spi.set_pc(1, 0x40)
                await extra(spi, sym)
                await spi.run(0b01)
                await ClockCycles(dut.clk, 8)
                samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, delta, 0, 6, tiles=(k,))
                lo_ref[0] = S
                tag = "[tile %d, %s at S, PC1 write at S%+d]" % (k, eng, delta)
                f = setup_check(samples, k, S, A, 0, START_W, 0b10)
                if samples[S + 1][k]["fetch_ok"] != 0:
                    f.append(tag + " set-up: the engine did not use cycle S's fetch")
                f += timeline(samples, k, S - 6, S + 30, lambda i: bit if i >= S + 4 else 0, tag)
                pc, stat, uo = await finals(spi, 1)
                fpc = 0x52 if bit == pin_bit(19) else 0x42
                if pc != fpc or uo != bit:
                    f.append("%s: PC1 0x%03x (expected 0x%03x), uo 0x%02x (expected 0x%02x)" % (tag, pc, fpc, uo, bit))
                if eng == "capture":
                    await spi.write(R_IMEM_ADDR, [0x30, 0])
                    b = await spi.read(R_IMEM_DATA, 2)
                    await spi.write(R_IMEM_ADDR, [0x40, 0])
                    b40 = await spi.read(R_IMEM_DATA, 4)
                    await spi.write(R_IMEM_ADDR, [0x50, 0])
                    b50 = await spi.read(R_IMEM_DATA, 4)
                    got = [b[0] | b[1] << 8, b40[0] | b40[1] << 8, b40[2] | b40[3] << 8,
                           b50[0] | b50[1] << 8, b50[2] | b50[3] << 8]
                    exp = [0x000F, w[0x40], w[0x41], w[0x50], w[0x51]]
                    if got != exp:
                        f.append("%s: IMEM[0x30, 0x40, 0x41, 0x50, 0x51] = %s, expected %s"
                                 % (tag, [hex(x) for x in got], [hex(x) for x in exp]))
                fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_host_run(dut):
    """Probe: host RUN instead of START (2.3, 10.3): (a) PC1 = [0x50, 0x01]
    then CTRL 0x02 (or 0x0A with soft reset of thread 1, 3.2: PC unchanged):
    thread 1 runs from the written PC at its first slot after CTRL lands (A):
    0x150 (SET 21) in the 512-word tile, 0x50 (SET 19) in the 256-word tile
    where byte 1 is ignored. (b) CTRL landing in the cycle thread 0 commits
    START on thread 1: 'running takes the host's value for every thread':
    CTRL 0x0B (RUN 11, RST1) starts thread 1 at PC1 (SET 19 from S + 2);
    CTRL 0x09 (RUN 01, RST1) leaves it stopped (no SET)."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for ctrl in (0x02, 0x0A):
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, BASE + (HI if is512(k) else ""))
            await spi.set_pc(1, 0x40)
            await spi.write(R_PC1, [0x50, 0x01])
            seq_s, _, A = await timed(dut, pads, 0x80 | R_CTRL, [ctrl], 0, 0, 0, 4, tiles=(k,), pin=0)
            bit = pin_bit(21) if is512(k) else pin_bit(19)
            F = A + 1 if (A + 1) % 2 == 1 else A + 2      # thread 1's first slot after A
            lo_ref[0] = A
            tag = "[tile %d, PC1 then CTRL 0x%02x]" % (k, ctrl)
            if not seq_s[A][k]["run_we"]:
                fails.append(tag + " set-up: CTRL not asserted at A")
            fails += timeline(seq_s, k, A - 4, A + 30, lambda i: bit if i >= F + 1 else 0, tag)
        for ctrl, bit in ((0x0B, pin_bit(19)), (0x09, 0)):
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, BASE)
            await spi.set_pc(1, 0x50)
            await spi.set_pc(0, 0)
            await spi.run(0b01)
            await ClockCycles(dut.clk, 8)
            samples, S, A = await timed(dut, pads, 0x80 | R_CTRL, [ctrl], 0, 0, 0, 4, tiles=(k,))
            lo_ref[0] = S
            tag = "[tile %d, CTRL 0x%02x in thread 0's START cycle]" % (k, ctrl)
            f = setup_check(samples, k, S, A, 0, START_W)
            if not samples[A][k]["run_we"]:
                f.append(tag + " set-up: CTRL not asserted at A")
            f += timeline(samples, k, S - 6, S + 30, lambda i: bit if i >= S + 2 else 0, tag)
            stat = (await spi.read(R_STAT, 1))[0]
            exp = 0x0C if bit else 0x04
            if stat != exp:
                f.append("%s: STAT 0x%02x, expected 0x%02x" % (tag, stat, exp))
            fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_imem_around_pc_write(dut):
    """Probe: 10.3 / 10.4 / 10.5: with both threads stopped, IMEM_DATA writes
    and reads right after PC writes (the bypass active in each PC write's
    cycle, as the target is stopped) return and store the right words; and
    PC0/PC1 read back as written (10.4: PC[t][7:0], then {7'b0, PC[t][8]})."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1, 2):
        await fresh(dut, pads)
        if k:
            await sel(spi, 1 << k)
        words = [0x1111 * (i + 1) & 0xFFFF for i in range(8)]
        await spi.load_program(words, base=0x70)
        await spi.write(R_IMEM_ADDR, [0x70, 0])
        await spi.write(R_PC1, [0x72, 0x01])
        await spi.write(R_PC0, [0x73])
        rb = await spi.read(R_IMEM_DATA, 6)
        got = [rb[0] | rb[1] << 8, rb[2] | rb[3] << 8, rb[4] | rb[5] << 8]
        if got != words[:3]:
            fails.append("tile %d: IMEM_DATA read after PC writes %s, expected %s"
                         % (k, [hex(x) for x in got], [hex(x) for x in words[:3]]))
        await spi.write(R_IMEM_ADDR, [0x78, 0])
        await spi.write(R_PC1, [0x78, 0x00])
        await spi.write(R_IMEM_DATA, [0xCD, 0xAB, 0x34, 0x12])
        await spi.write(R_PC0, [0x79, 0x01])
        await spi.write(R_IMEM_ADDR, [0x76, 0])
        rb = await spi.read(R_IMEM_DATA, 8)
        got = [rb[2 * i] | rb[2 * i + 1] << 8 for i in range(4)]
        exp = words[6:8] + [0xABCD, 0x1234]
        if got != exp:
            fails.append("tile %d: IMEM_DATA after writes %s, expected %s"
                         % (k, [hex(x) for x in got], [hex(x) for x in exp]))
        p0, b0 = await read_pc(spi, 0)
        p1, b1 = await read_pc(spi, 1)
        e0 = 0x179 if is512(k) else 0x79
        e1 = 0x078
        if p0 != e0 or p1 != e1:
            fails.append("tile %d: PC0 %s PC1 %s, expected 0x%03x 0x%03x" % (k, b0, b1, e0, e1))
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
HALTSRC = """
        .org 0x00
e0:     WT1 11
s0:     START
        HALT
        .org 0x20
e1:     WT1 11
        HALT
        SET 20
        HALT
        .org 0x50
new:    SET 19
        HALT
"""


@cocotb.test()
async def test_rt12_halt_then_start(dut):
    """Probe: thread 1 commits HALT at S - 1 (PC <= 0x22, 9), thread 0 commits
    START at S. A PC1 write at S - 1 lands while thread 1 runs: ignored, so
    thread 1 restarts at 0x22 (SET 20) at S + 1. A PC1 write at S: thread 1 is
    not running during S, applied, so S + 1 runs 0x50 (SET 19). Pin rises at
    p with p + 2 odd: thread 1's WT1 at p + 2, HALT at p + 4; thread 0's WT1
    at p + 3, START at p + 5 = S."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for delta, bit, fpc in ((-1, pin_bit(20), 0x24), (0, pin_bit(19), 0x52)):
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, HALTSRC)
            await spi.set_pc(1, 0x20)
            await spi.run(0b11)
            await ClockCycles(dut.clk, 8)
            samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, delta, 0, 5, tiles=(k,))
            lo_ref[0] = S
            tag = "[tile %d, HALT at S-1, PC1 write at S%+d]" % (k, delta)
            f = setup_check(samples, k, S, A, 0, START_W, 0b10)
            h = [i for i, s in enumerate(samples) if s[k]["commit"] == 1 and s[k]["tid"] == 1
                 and s[k]["pc_cur"] == 0x21]
            if h[:1] != [S - 1]:
                f.append(tag + " set-up: thread 1's HALT at %s, expected S - 1" % h[:1])
            f += timeline(samples, k, S - 6, S + 30, lambda i: bit if i >= S + 2 else 0, tag)
            pc, stat, uo = await finals(spi, 1)
            if pc != fpc or stat != 0x0C:
                f.append("%s: PC1 0x%03x (expected 0x%03x), STAT 0x%02x (expected 0x0C)" % (tag, pc, fpc, stat))
            fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
DLYSRC = """
        .org 0x00
e0:     WT1 11
        NOP
        NOP
        NOP
        STOP
s0:     START
        HALT
        .org 0x20
e1:     WT1 11
        {wait}
        SET 18
        HALT
        .org 0x50
new:    DELAY 3
        SET 19
        HALT
"""


@cocotb.test()
async def test_rt12_delay_waitd(dut):
    """Probe: 7.6 'The thread's private count is cleared whenever ... the
    thread stops (... STOP ...)', 9, 10.3. Thread 1 enters DELAY 20 (at p + 5,
    p + 7, p + 9 it counts), thread 0 STOPs it at p + 10 and STARTs it at
    S = p + 12. PC1 write at S (applied): thread 1 runs DELAY 3 at 0x50 from
    S + 1, completing at S + 7, SET 19 at S + 9, on uo from S + 10. PC1 write
    at S + 1 (ignored): thread 1 re-runs DELAY 20 from a cleared count, S + 1
    to S + 41, SET 18 at S + 43, on uo from S + 44. With WAITD 5 and the timer
    off (6.2: blocks), the write at S gives SET 19 at S + 9 as above, the
    write at S + 1 leaves it blocked (no SET, STAT blocked[1])."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for wait in ("DELAY 20", "WAITD 5"):
            for delta in (0, 1):
                await fresh(dut, pads)
                if k:
                    await sel(spi, 1 << k)
                await load(spi, DLYSRC.replace("{wait}", wait))
                await spi.set_pc(1, 0x20)
                await spi.run(0b11)
                await ClockCycles(dut.clk, 8)
                samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, delta, 0, 12,
                                            tiles=(k,), tail=60)
                lo_ref[0] = S
                tag = "[tile %d, %s stopped, PC1 write at S%+d]" % (k, wait, delta)
                f = setup_check(samples, k, S, A, 0, START_W, 0b10)
                if delta == 0:
                    vis, bit = S + 10, pin_bit(19)
                elif wait.startswith("DELAY"):
                    vis, bit = S + 44, pin_bit(18)
                else:
                    vis, bit = 10 ** 9, 0
                f += timeline(samples, k, S - 6, S + 58, lambda i: bit if i >= vis else 0, tag)
                stat = (await spi.read(R_STAT, 1))[0]
                exp = 0x0C if bit else (0x04 | 0x02 | 0x20)
                if stat != exp:
                    f.append("%s: STAT 0x%02x, expected 0x%02x" % (tag, stat, exp))
                fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
PINGSRC = """
        .org 0x00
e0:     WT1 11
s0:     START
        HALT
        .org 0x40
        SET 18
        HALT
        .org 0x50
new:    SET 19
        WT1 12
s1:     START
        HALT
        .org 0x60
        SET 20
        HALT
"""


@cocotb.test()
async def test_rt12_ping_pong(dut):
    """Probe: both threads start each other in turn, each START raced by a PC
    write for the started thread (9, 10.3). Race 1: thread 0 STARTs thread 1
    at S with PC1 = 0x50 written at S: thread 1 runs SET 19 at S + 1 then waits
    on pin 12; thread 0 HALTs (PC0 = 3). Race 2: thread 1 STARTs thread 0 at
    S2 (odd) with PC0 = 0x60 written at S2 (thread 0 halted, not running):
    thread 0 runs SET 20 at S2 + 1, on uo from S2 + 2. Without the write
    thread 0 would run word 3 (0: no effect)."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        await fresh(dut, pads)
        if k:
            await sel(spi, 1 << k)
        await load(spi, PINGSRC)
        await spi.set_pc(1, 0x40)
        await spi.run(0b01)
        await ClockCycles(dut.clk, 8)
        samples, S, A = await timed(dut, pads, 0x80 | R_PC1, [0x50], 0, 0, 0, 4, tiles=(k,))
        lo_ref[0] = S
        tag = "[tile %d, race 1]" % k
        f = setup_check(samples, k, S, A, 0, START_W, 0b10)
        f += timeline(samples, k, S - 6, S + 30, lambda i: pin_bit(19) if i >= S + 2 else 0, tag)
        samples, S2, A2 = await timed(dut, pads, 0x80 | R_PC0, [0x60], 0, 0, 1, 4, tiles=(k,), pin=0x10)
        lo_ref[0] = S2
        tag = "[tile %d, race 2]" % k
        f += setup_check(samples, k, S2, A2, 1, START_W, 0b01)
        f += timeline(samples, k, S2 - 6, S2 + 30,
                      lambda i: pin_bit(19) | (pin_bit(20) if i >= S2 + 2 else 0), tag)
        p0, _ = await read_pc(spi, 0)
        p1, _ = await read_pc(spi, 1)
        if p0 != 0x62 or p1 != 0x54:
            f.append("tile %d: PC0 0x%03x PC1 0x%03x, expected 0x062 0x054" % (k, p0, p1))
        fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
CALLSRC = """
        .org 0x00
e0:     WT1 11
s0:     START
        HALT
        .org 0x40
        SET 18
        HALT
        .org 0x50
        CALL sub
        HALT
        .org 0x60
sub:    RDLR r2
        PUSH r2
        SWAP r2
        PUSH r2
        HALT
"""


@cocotb.test()
async def test_rt12_call_lr(dut):
    """Probe: 2.4 'CALL a registers LR <= PC + 1': the first word executed at
    the written PC is a CALL; LR must be the written PC + 1 (the PC register
    in that slot is the written PC, not only the fetched word). 512-word tile:
    PC1 written [0x50, 0x01] with byte 1 at S, word 0x150 = CALL sub: outbox 1
    holds LR = 0x151 as [0x51, 0x01]. 256-word tile: byte 0 at S, LR 0x51."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        src = CALLSRC + ("\n        .org 0x150\n        CALL sub\n        HALT\n" if is512(k) else "")
        data, anchor = ([0x50, 0x01], 1) if is512(k) else ([0x50], 0)
        samples, S, A, w, sym = await race(dut, pads, spi, k, 0, 0x40, data, anchor, 0, src=src)
        f = setup_check(samples, k, S, A, 0, START_W, 0b10)
        ob = await spi.read(R_OUTBOX1, 2)
        exp = [0x51, 0x01] if is512(k) else [0x51, 0x00]
        if ob != exp:
            f.append("tile %d: outbox 1 (LR of the CALL at the written PC) %s, expected %s" % (k, ob, exp))
        fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_multi_tile(dut):
    """Probe: 16.2 'a CTRL write ... takes effect in every selected tile at the
    end of the same cycle' and likewise a PC write: with tiles 0, 1, 2
    selected, the same program runs in each, thread 0 STARTs thread 1 in the
    same cycle S in every tile, and one PC1 write lands at S in every tile.
    [0x50, 0x01] with byte 1 at S: tile 0 runs 0x150 (SET 21), tiles 1 and 2
    run 0x50 (SET 19, byte 1 ignored, 19). Byte 0 at S: all run SET 19."""
    pads, spi = await boot(dut)
    fails = []
    for data, anchor, bits in (([0x50, 0x01], 1, {0: pin_bit(21), 1: pin_bit(19), 2: pin_bit(19)}),
                               ([0x50], 0, {0: pin_bit(19), 1: pin_bit(19), 2: pin_bit(19)})):
        await fresh(dut, pads)
        for k in (0, 1, 2):
            await sel(spi, 1 << k)
            await load(spi, BASE + (HI if is512(k) else ""))
        await sel(spi, 0x07)
        await spi.write(R_PC1, [0x40, 0x00])
        await spi.write(R_PC0, [0x00, 0x00])
        await spi.run(0b01)
        await ClockCycles(dut.clk, 8)
        samples, S, A = await timed(dut, pads, 0x80 | R_PC1, data, anchor, 0, 0, 4, tiles=(0, 1, 2))
        lo_ref[0] = S
        for k in (0, 1, 2):
            tag = "[tile %d of 3 selected, PC1 %s byte %d at S]" % (k, data, anchor)
            fails += setup_check(samples, k, S, A, 0, START_W, 0b10 if (is512(k) or anchor == 0) else None)
            fails += timeline(samples, k, S - 6, S + 30, lambda i, k=k: bits[k] if i >= S + 2 else 0, tag)
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)


# --------------------------------------------------------------------------
@cocotb.test()
async def test_rt12_ctrl_vs_start_halted(dut):
    """Probe: 2.3 'If a host RUN write and a core-initiated change land in the
    same cycle, running takes the host's value for every thread ...; halted
    is cleared by a RUN bit of 1 ..., and otherwise follows the core's change
    (START clears it)'. Thread 1 has HALTed (halted[1] = 1, PC1 then written
    to 0x50); thread 0 commits START on it at S while a CTRL write lands at S.
    CTRL 0x01: thread 1 stays stopped, halted[1] cleared by START, no SET:
    STAT = 0x04 once thread 0 halts. CTRL 0x03: thread 1 runs SET 19 at
    S + 1 (from the PC written before): STAT = 0x0C."""
    pads, spi = await boot(dut)
    fails = []
    for k in (0, 1):
        for ctrl, bit, exp in ((0x01, 0, 0x04), (0x03, pin_bit(19), 0x0C)):
            await fresh(dut, pads)
            if k:
                await sel(spi, 1 << k)
            await load(spi, BASE + "\n        .org 0x30\n        HALT\n")
            await spi.set_pc(1, 0x30)
            await spi.run(0b10)
            await ClockCycles(dut.clk, 8)
            st0 = (await spi.read(R_STAT, 1))[0]
            await spi.set_pc(1, 0x50)
            await spi.set_pc(0, 0)
            await spi.run(0b01)
            await ClockCycles(dut.clk, 8)
            samples, S, A = await timed(dut, pads, 0x80 | R_CTRL, [ctrl], 0, 0, 0, 4, tiles=(k,))
            lo_ref[0] = S
            tag = "[tile %d, thread 1 halted, CTRL 0x%02x at thread 0's START cycle]" % (k, ctrl)
            f = [] if st0 == 0x08 else ["%s set-up: STAT after thread 1's HALT 0x%02x" % (tag, st0)]
            f += setup_check(samples, k, S, A, 0, START_W)
            f += timeline(samples, k, S - 6, S + 30, lambda i: bit if i >= S + 2 else 0, tag)
            stat = (await spi.read(R_STAT, 1))[0]
            if stat != exp:
                f.append("%s: STAT 0x%02x, expected 0x%02x" % (tag, stat, exp))
            fails += f
    for m in fails:
        dut._log.error(m)
    assert not fails, "\n".join(fails)
