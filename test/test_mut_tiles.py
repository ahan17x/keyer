# SPDX-License-Identifier: Apache-2.0
"""The same directed program on every tile of the build, in lockstep with
the Keyer-N model (test_keyer_n.LockstepN: every tile's registers, flags,
PCs, timers, pins and engines, every cycle).

Mutation run 51012965098 (branch h3, `src/keyer_core.v src/keyer_s0_core.v`,
BUGS 161) left 63 survivors: instruction case items that BUGS 158 made
mutable and no test executed with an observable result (NEG, a taken BFNE,
INB, INW in keyer_core.v), and in keyer_s0_core.v, which a mutant reaches
only in the hybrid build (`make NCORES=3 MEM512=1`, tiles 1 and 2 are
keyer-s0's 256-word tile, SEMANTICS 19), the same items plus the soft
reset, the host and instruction stops and the DELAY count: the hybrid
suite drives tiles 1 and 2 with protocol firmware only. Every test here
selects every tile (CORESEL, 16.2), loads one program into all of them and
starts them together, so in the default build it runs on two 512-word
tiles, in `NCORES=3` on three, and in the hybrid on tile 0 and both
256-word tiles. Each test also checks, from SEMANTICS alone, the values
its comments give; the lockstep checks the rest against the model.
"""

import os

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge

import keyer_isa as I
import keyerasm
from keyer_tb import SpiMaster, R_CTRL, R_INBOX0
from test_keyer_n import GL, N, LockstepN, start, with_host

R_CORESEL, R_MCID = 0x70, 0x73
ALL = (1 << N) - 1


def asm(src):
    """Assemble; the words up to the last one used (no padding to 256)."""
    words, syms, _ = keyerasm.assemble(src)
    return [words.get(a, 0) for a in range(max(words) + 1)], syms


def w(name, **ops):
    """One instruction as a `.word` line (the assembler rejects the reserved
    pin indices 24-31)."""
    return ".word 0x%04X" % I.encode(name, **ops)


class Trace:
    """Records, for every tile and thread, the state as it is during the
    first cycle the thread's PC holds each address: the state after the
    instruction before that address completed (the model's, which the
    lockstep holds equal to the RTL's), and the cycles of every PC change."""

    def __init__(self, n):
        self.first = [[{}, {}] for _ in range(n)]
        self.log = [[[], []] for _ in range(n)]          # (cycle, pc, running) on every change

    def __call__(self, lsn):
        for k, tile in enumerate(lsn.model.tiles):
            for t in (0, 1):
                th = tile.threads[t]
                rec = (lsn.cycle, th.pc, bool(th.running))
                log = self.log[k][t]
                if not log or log[-1][1:] != rec[1:]:
                    log.append(rec)
                if th.running and th.pc not in self.first[k][t]:
                    self.first[k][t][th.pc] = dict(regs=list(th.regs), z=th.z, c=th.c, lr=th.lr,
                                                   period=th.period, prescale=th.prescale, now=th.now,
                                                   deadline=th.deadline, cycle=lsn.cycle)

    def at(self, k, pc, t=0):
        assert pc in self.first[k][t], "tile %d thread %d never reached %d" % (k, t, pc)
        return self.first[k][t][pc]

    def reach(self, k, pc, t=0, after=0):
        """The first cycle >= after in which thread t's PC is pc."""
        return next(c for c, p, _ in self.log[k][t] if p == pc and c >= after)


async def every_tile(dut, words, extra, pc1=None, inbox0=(), setup=None, body=None, half=4, watch=()):
    """Reset; select every tile; load `words` into all of them; PC1, inbox 0,
    `setup(spi)` before RUN0 and `body(spi, lsn)` after it; then `extra`
    cycles, all in lockstep, with the callables `watch` (lsn) called first
    in every cycle. Returns (lsn, trace)."""
    pads = await start(dut)
    if hasattr(dut, "lineage_on"):
        # the programs stay inside SEMANTICS 17 (words 0-255, 0.6.1's
        # registers), so tb.v's 0.7 and 0.6.1 tiles, which see the same
        # transactions, run them too and must agree at their pads
        dut.lineage_on.value = 1
    spi = SpiMaster(dut, pads, half=half)
    lsn = LockstepN(dut, pads)
    trace = Trace(N)
    lsn.on_cycle += list(watch) + [trace]

    async def host():
        await spi.write(R_CORESEL, [ALL])
        await spi.load_program(words)
        if pc1 is not None:
            await spi.set_pc(1, pc1)
        if inbox0:
            await spi.write(R_INBOX0, list(inbox0))
        if setup:
            await setup(spi)
        await spi.run(0b01)
        if body:
            await body(spi, lsn)

    await with_host(lsn, host(), extra=extra)
    for k in range(N):
        assert lsn.ls[k].retired > 0, k
    return lsn, trace


def undefined_alu():
    """ALU2 functions 10-15 and ALU1 functions 11-15 on r7 (docs/isa.md):
    encodings the table does not define (SEMANTICS 2.2: no effect but PC + 1)."""
    words = [(7 << 9) | (fn << 2) for fn in range(10, 16)] + [(1 << 12) | (7 << 9) | (fn << 5) for fn in range(11, 16)]
    assert all(I.decode(x)[0] is None for x in words), [hex(x) for x in words if I.decode(x)[0] is not None]
    return "\n".join(".word 0x%04X" % x for x in words)


@cocotb.test(skip=GL)
async def test_every_tile_alu_flags_branches_status(dut):
    """SEMANTICS 4 and 12 on every tile: AND; ADC and SBC with C = 0 and
    C = 1 and C changing; NOT; NEG of 3 and of 0 (C = rd != 0); DEC of 0
    and of 5; the Z of ADDI and ORI on results 1 and 0; undefined ALU2 and
    ALU1 functions with Z = 0 and a non-zero register (no effect); CLC;
    every branch condition taken and not taken, BFE and BFNE with the inbox
    non-empty and empty; POPNB; RDS in both threads with the other running
    (11: bits 5 and 6, 15:9 zero); RDCYC; RDT; SETT 0 and SETT 3, SETD,
    WAITD (6.2); TSTP, INR, WT0T and WTFT on reserved pin 24 (5.1: reads
    0); TSTP on a high and a low pin; INB with the pull-ups; DELAY 0 and 3;
    SERTX with the holding register empty (15.2: completes).
    Kills core-73efeed8, core-7a512b2f (NEG), core-418938a1 (BFNE) and, in
    the hybrid, s0_core-6d1446ed, -97fa22d8 (RDS bit 5), -9addda32,
    -cdd6ace7 (pin 24), -7503ef8a (RDS bits 15:9), -6c73ee6a (AND),
    -bf51ec9e, -0fd4e21c, -3f846964, -f6d2c6c0 (ADC), -8d5e78c3, -92ba15e4,
    -f4cd58dd, -27ef4290, -91c1e06c, -af9e2d0f (SBC), -7d62f1df, -12275587,
    -037d62df, -2b82efa8 (undefined functions), -ab1304d0 (NOT),
    -b40f6076, -984abe9b, -1e38845d, -ec76aa06 (NEG), -e014df23 (DEC),
    -d52cb1e3, -20a51fb8 (ADDI Z), -78f3bc9b, -2ebdb5bc (ORI Z), -cebac5d5,
    -7e1a46e4, -c3781284, -57899b48 (BFNE), -4625f7e3, -c96158b6 (TSTP),
    -2a8835a0 (RDCYC), -ba5d8974 (RDT), -e67a86b9 (POPNB), -2f8b62ed,
    -6bfb992a (INB), -22795ca2 (SERTX), -c955b85b (DELAY 0), -ff56d698,
    -67630bb7 (CLC), -439cdf0c, -39ef8e60, -f7d678ba (timer)."""
    words, s = asm("""
            ldi   r5, 0x77
            rdt   r5            ; NOW - DEADLINE = 0 - 0
            rdcyc r6            ; CYC, not 0
    a_rd:   ldi   r0, 0x0F
            ldih  r0, 0xF0      ; r0 = 0xF00F
            ldi   r1, 0x3C
            ldih  r1, 0x3C      ; r1 = 0x3C3C
            mov   r2, r0
            and   r2, r1        ; 0x300C (OR: 0xFC3F)
    a_and:  ldi   r3, 0
            ldih  r3, 0xF0
            ldi   r4, 0
            ldih  r4, 0x20
            clc
            adc   r3, r4        ; 0xF000 + 0x2000 + 0 = 0x1_1000: 0x1000, C = 1
    a_adc1: ldi   r3, 0x34
            ldih  r3, 0x12
            ldi   r4, 1
            adc   r3, r4        ; 0x1234 + 1 + 1 = 0x1236, C = 0
    a_adc2: ldi   r3, 0
            ldih  r3, 0x10
            ldi   r4, 0
            ldih  r4, 0x20
            sbc   r3, r4        ; 0x1000 - 0x2000 - 0 = 0xF000, borrow: C = 1
    a_sbc1: ldi   r3, 0
            ldih  r3, 0x50
            ldi   r4, 0
            ldih  r4, 0x10
            sbc   r3, r4        ; 0x5000 - 0x1000 - 1 = 0x3FFF, C = 0
    a_sbc2: ldi   r3, 0xFF
            not   r3            ; 0xFF00
    a_not:  ldi   r3, 3
            neg   r3            ; 0xFFFD, C = 1 (was 0)
    a_neg1: ldi   r3, 0
            neg   r3            ; 0, Z = 1, C = 0 (was 1)
    a_neg2: ldi   r3, 0
            dec   r3            ; 0xFFFF, borrow: C = 1 (was 0)
    a_dec1: ldi   r3, 5
            dec   r3            ; 4, C = 0 (was 1)
    a_dec2: cmpi  r7, 0         ; r7 = 0: Z = 1
            addi  r7, 1         ; 1: Z = 0, C = 0
    a_addi: addi  r7, -1        ; 0: Z = 1, C = 1
            addi  r7, 1         ; 1: Z = 0, C = 0
            cmpi  r7, 1         ; Z = 1
            ori   r7, 1         ; 1: Z = 0
    a_ori:  ldi   r7, 0
            ori   r7, 0         ; 0: Z = 1
            ori   r7, 1         ; 1: Z = 0
    a_und0:
    %(und)s
    a_und1: bne   b1            ; Z = 0: taken
            halt
    b1:     beq   bad
            bcc   b2            ; C = 0: taken
            halt
    b2:     bcs   bad
            setc
            bcs   b3            ; taken
            halt
    b3:     bcc   bad
            clc                 ; C = 0 (was 1)
    a_clc:  bcs   bad
            cmpi  r7, 1         ; Z = 1, C = 0
            beq   b4
            halt
    b4:     bne   bad
            bra   b5
            halt
    b5:     bdr   b6            ; NOW = DEADLINE = 0: reached
            halt
    b6:     setd  5             ; timer off: DEADLINE = 5, not reached
            bdr   bad
            bfe   bad           ; inbox 0 holds two bytes
            bfne  f1
            halt
    f1:     popnb r4            ; 0xA5, C = 1
            popnb r4            ; 0x5A, C = 1
    a_pop:  bfne  bad           ; empty
            bfe   f2
            halt
    f2:     ldi   r4, 0x33
            popnb r4            ; empty: r4 unchanged, C = 0
    a_popx: start               ; thread 1: RDS, HALT
            rds   r3            ; thread 1 is running
    a_rds:  delay 0
            delay 3
            rds   r2            ; thread 1 has halted
    a_rds2: ldi   r0, 0
            sett  r0            ; period 0: prescale 0, NOW = DEADLINE = 0
            bdr   t0
            halt
    t0:     ldi   r0, 3
            sett  r0
            waitd 2             ; NOW = 2, DEADLINE = 2
            rdt   r1
            ori   r7, 1         ; Z = 0
            %(tstp24)s          ; reserved pin: level 0, Z = 1
    p1:     tstp  uio0          ; pull-up: Z = 0
    p2:     tstp  ui3           ; low: Z = 1
    p3:     ori   r7, 1         ; Z = 0
            %(inr24)s           ; r1 = 0, Z = 1
    p4:     clc
            %(wtft24)s          ; no edge, deadline reached: C = 1
    p5:     %(wt0t24)s          ; level 0: C = 0
    p6:     inb   r1            ; uio pads pulled up: 0x00FF, Z = 0
    p7:     sertx r0
    end:    halt
    bad:    halt
    t1:     rds   r3            ; thread 1, thread 0 running
            halt
    """ % dict(und=undefined_alu(), tstp24=w("TSTP", pin=24), inr24=w("INR", rd=1, pin=24),
               wtft24=w("WTFT", pin=24), wt0t24=w("WT0T", pin=24)))
    assert len(words) <= 256
    lsn, tr = await every_tile(dut, words, 600, pc1=s["t1"], inbox0=[0xA5, 0x5A])
    for k in range(N):
        t0, t1 = lsn.model.tiles[k].threads
        assert t0.halted and t0.pc == s["end"] + 1, (k, t0.pc, s)
        assert t1.halted and t1.regs[3] == 0x0075, (k, t1.regs)       # inbox, outbox empty, reached, other running, id 1

        def at(label, **want):
            st = tr.at(k, s[label])
            got = {key: (st["regs"][int(key[1])] if key[0] == "r" else st[key]) for key in want}
            assert got == want, (k, label, got, want)

        at("a_rd", r5=0)
        assert tr.at(k, s["a_rd"])["regs"][6] != 0
        at("a_and", r2=0x300C, z=0)
        at("a_adc1", r3=0x1000, c=1, z=0)
        at("a_adc2", r3=0x1236, c=0)
        at("a_sbc1", r3=0xF000, c=1)
        at("a_sbc2", r3=0x3FFF, c=0)
        at("a_not", r3=0xFF00, z=0)
        at("a_neg1", r3=0xFFFD, c=1, z=0)
        at("a_neg2", r3=0x0000, c=0, z=1)
        at("a_dec1", r3=0xFFFF, c=1, z=0)
        at("a_dec2", r3=0x0004, c=0, z=0)
        at("a_addi", r7=1, z=0, c=0)
        at("a_ori", r7=1, z=0)
        before, after = tr.at(k, s["a_und0"]), tr.at(k, s["a_und1"])
        assert before["regs"] == after["regs"] and after["regs"][7] == 1, (k, before, after)
        assert (before["z"], before["c"], after["z"], after["c"]) == (0, 0, 0, 0), (k, before, after)
        at("a_clc", c=0)
        at("a_pop", r4=0x5A, c=1)
        at("a_popx", r4=0x33, c=0)
        at("a_rds", r3=0x0025)              # inbox 0 empty, outbox empty, other running; DEADLINE 5 not reached
        at("a_rds2", r2=0x0005)
        at("p1", z=1)
        at("p2", z=0)
        at("p3", z=1)
        at("p4", r1=0, z=1)
        at("p5", c=1)
        at("p6", c=0)
        at("p7", r1=0x00FF, z=0)


@cocotb.test(skip=GL)
async def test_every_tile_inb_inw_levels(dut):
    """SEMANTICS 5.2, 12 and 16.1 on every tile: INB and INW read the pad
    levels (pins 0-15, pin 10 the tile's CS_n) and set Z. The uio pads are
    driven 0x01, 0x00, 0x80, 0xFF while the host reads MCID with every tile
    selected (CS_n low; MOSI low in the data bytes), so INW sees 0x0001 and
    0x0000 and INB 0x01 and 0x00, and with CS_n high 0x04FF.
    Kills core-fd23ab42, core-9bcc421a (INB Z), core-272f393f,
    core-bcf7db82 (INW Z) and, in the hybrid, s0_core-2f8b62ed,
    -6bfb992a, -4b31d9b9, -edf662cb, -5ff49ad6 (INB)."""
    words, s = asm("""
            ldi   r1, 0x55
            ldih  r1, 0x55
            ldi   r2, 0x55
            ldih  r2, 0x55
    loop:   inb   r1
    a_inb:  inw   r2
    a_inw:  jmp   loop
    """)
    seen = [dict(inb=set(), inw=set()) for _ in range(N)]

    def watch(lsn):
        for k, tile in enumerate(lsn.model.tiles):
            th = tile.threads[0]
            if th.pc == s["a_inb"]:
                seen[k]["inb"].add((th.regs[1], th.z))
            elif th.pc == s["a_inw"]:
                seen[k]["inw"].add((th.regs[2], th.z))

    async def body(spi, lsn):
        for lv in (0x01, 0x00, 0x80, 0xFF):
            spi.pads.set_fw_inputs(0, lv)
            await spi.read(R_MCID, 3)
            await ClockCycles(dut.clk, 40)

    lsn, _ = await every_tile(dut, words, 100, body=body, half=8, watch=[watch])
    for k in range(N):
        inb, inw = seen[k]["inb"], seen[k]["inw"]
        assert {(0x0001, 0), (0x0000, 1), (0x0080, 0), (0x00FF, 0)} <= inb, (k, sorted(inb))
        assert {(0x0001, 0), (0x0000, 1), (0x04FF, 0)} <= inw, (k, sorted(inw))
        assert all(v >> 8 == 0 for v, _ in inb) and all(z == (v == 0) for v, z in inb | inw), (k, inb, inw)


@cocotb.test(skip=GL)
async def test_every_tile_soft_reset_and_stops_clear_delay(dut):
    """SEMANTICS 3.2, 7.6, 9 and 10.3 on every tile: a soft reset with
    RUN = 1 (CTRL 0b0101) inside DELAY 150 clears LR, Z, C, the timer
    (period, prescale, NOW, DEADLINE) and the DELAY count, so the DELAY
    starts over; host RUN = 0 inside DELAY 150 and RUN = 1 again starts it
    over; STOP of thread 1 inside its DELAY 100 and START again start that
    over.
    Kills, in the hybrid, s0_core-e4a4dc93, -a176f85f, -c1d61806,
    -cc715794, -5f1985a6 (timer reset), -f91082e2, -e5c01214, -624ecf42,
    -4705cff8, -699a9f2f (LR, Z, C, DELAY), -b7363844 (host RUN = 0),
    -72a6b6a7 (STOP)."""
    words, s = asm("""
            ldi   r1, 7
            sett  r1            ; period 7
            setd  40
            call  sub           ; LR != 0
            cmpi  r1, 7         ; Z = 1
            setc                ; C = 1
    long1:  delay 150           ; soft reset with RUN = 1 here
    a_rst:  ldi   r1, 7
            sett  r1
    long2:  delay 150           ; RUN = 0, then RUN = 1 here
    a_run:  start               ; thread 1: DELAY 100
            delay 20
            stop                ; thread 1 inside its DELAY
            delay 3
    a_st2:  start               ; thread 1 again
            halt
    sub:    ret
    t1:     delay 100
    t1_end: ldi   r2, 0x99
            halt
    """)
    at = {}

    async def in_delay(lsn, pc, slots):
        """Wait until thread 0 of tile 0 has been in the DELAY at pc for
        `slots` slots."""
        th = lsn.model.tiles[0].threads[0]
        while not (th.pc == pc and th.delay_left and th.delay_left < 150 - slots):
            await RisingEdge(dut.clk)

    async def body(spi, lsn):
        await in_delay(lsn, s["long1"], 20)
        await spi.write(R_CTRL, [0b0101])
        at["rst"] = lsn.cycle
        await in_delay(lsn, s["long2"], 20)
        await spi.run(0)
        at["stop"] = lsn.cycle
        await ClockCycles(dut.clk, 30)
        await spi.run(0b01)
        at["run"] = lsn.cycle

    lsn, tr = await every_tile(dut, words, 900, pc1=s["t1"], body=body)
    for k in range(N):
        t0, t1 = lsn.model.tiles[k].threads
        assert t0.halted and t1.halted and t1.regs[2] == 0x99, (k, t0.pc, t1.pc)
        st = tr.at(k, s["a_rst"])
        assert (st["lr"], st["z"], st["c"], st["period"], st["prescale"], st["now"], st["deadline"]) == (0,) * 7, (k, st)
        # DELAY 150 takes 151 slots (302 cycles) from its restart, which
        # is 12 cycles before the CTRL transaction ends (10.2: e + 4 against
        # e + 16 with half = 4); without it, under 150 cycles were left
        assert st["cycle"] - at["rst"] > 250, (k, st["cycle"], at)
        assert tr.at(k, s["a_run"])["cycle"] - at["run"] > 250, (k, tr.at(k, s["a_run"]), at)
        # thread 1's DELAY 100 starts over at the second START: 101 slots
        s2 = tr.at(k, s["a_st2"])["cycle"]
        assert tr.reach(k, s["t1_end"], t=1) - s2 > 195, (k, s2, tr.log[k][1])


class Corner:
    """The capture's trigger entry (0x0000) lands over the DELAY at `pc`
    while thread 0 is counting in it, in every tile."""

    def __init__(self, pc):
        self.pc, self.hit = pc, set()

    def __call__(self, lsn):
        for k, tile in enumerate(lsn.model.tiles):
            th = tile.threads[0]
            if tile.imem[self.pc] == 0 and th.delay_left > 0 and th.pc == self.pc:
                self.hit.add(k)


@cocotb.test(skip=GL)
async def test_every_tile_delay_count_cleared_under_a_rewritten_word(dut):
    """SEMANTICS 7.6 and 14.4 on every tile (test_mut_core's test on tile 0
    alone): the capture writes its trigger entry (0x0000, ADD r0, r0) over
    a DELAY 200 that thread 0 has just started; the thread executes the new
    word, which completes and clears the count, so the following DELAY 3
    takes 4 slots.
    Kills, in the hybrid, s0_core-55124a9c (the count is not cleared on
    completion)."""
    words, s = asm("""
            ldi   r0, 7
            ldi   r1, 1
            capc  r1            ; ARM: no trigger mask, triggers in the next cycle
    long:   delay 200
            delay 3
            halt
    """)
    corner = Corner(s["long"])

    async def setup(spi):
        await spi.cap_config(group=0, mask=0x0, tpat=0, tmask=0, base=s["long"], length=1)

    lsn, tr = await every_tile(dut, words, 300, setup=setup, watch=[corner])
    assert corner.hit == set(range(N)), corner.hit
    for k in range(N):
        t = lsn.model.tiles[k].threads[0]
        assert t.halted and t.regs[0] == 14, (k, t.halted, t.regs)
        a = tr.reach(k, s["long"] + 1)
        assert tr.reach(k, s["long"] + 2, after=a) - a == 8, (k, tr.log[k][0])


@cocotb.test(skip=GL)
async def test_every_tile_delay_count_untouched_while_blocked(dut):
    """SEMANTICS 7.1, 7.6 and 14.4 on every tile (test_mut_core's test on
    tile 0 alone): a blocked wait leaves the zero DELAY count alone. Thread
    0 blocks on WT1 ui5; the capture's second entry {0xF4F, 1} = DELAY 241
    (ui4 rises 3919 cycles after the trigger) is written over the wait; the
    thread then occupies exactly 242 slots in it.
    Kills, in the hybrid, s0_core-08bf27e7 (delay_dec set by default) and
    s0_core-e0b66b3b (the count decremented whenever delay_load is 0)."""
    words, s = asm("""
            ldi   r1, 1
            capc  r1            ; ARM: capture group 3, watch ui4, no trigger mask
    first:  nop                 ; the trigger entry {0, 0} is written here
    wait:   wt1   ui5           ; ui5 stays low; the second entry is written here
            halt
    """)
    delta = 0xF4F
    entry = (delta << 4) | 1
    assert I.decode(entry)[0].name == "DELAY" and I.decode(entry)[1]["n"] == 241
    written = [None] * N
    state = dict(up=False)

    def ui4(lsn):
        cr = lsn.model.tiles[0].cr
        if cr.cap_trig and cr.cap_armed and cr.cap_dt == delta - 2:
            state["up"] = True
        lsn.pads.set_fw_inputs(0x10 if state["up"] else 0, lsn.pads.uio_ext)
        for k, tile in enumerate(lsn.model.tiles):
            if written[k] is None and tile.imem[s["wait"]] == entry:
                written[k] = lsn.cycle

    async def setup(spi):
        await spi.cap_config(group=3, mask=0x1, tpat=0, tmask=0, base=s["first"], length=2)

    lsn, tr = await every_tile(dut, words, 4600, setup=setup, watch=[ui4])
    for k in range(N):
        t = lsn.model.tiles[k].threads[0]
        wr = written[k]
        assert t.halted and wr is not None and wr % 2 == 1, (k, t.pc, wr)
        assert tr.reach(k, s["wait"] + 1) - wr == 2 * 241 + 2, (k, wr, tr.log[k][0])
