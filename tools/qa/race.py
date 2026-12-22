#!/usr/bin/env python3
"""QA race sweep (Ahan, 2026-12-22, QA_LOG Q-008 item 3).

H3 was one member of a class: a host write landing in the same cycle as a
firmware (or engine) action on the same state. This covers the class on
purpose. PAIRS is the table: each row is a host-writable register against
an instruction or engine that reads or writes the same state. For each
pair, on each tile kind it applies to, the host write is swept across every
cycle offset from -W to +W around the firmware action, one run per offset,
and each run is compared model against RTL on every pad in every cycle
(tools/qa/fuzz.py: the farm's harness, the same masks) and then reads the
affected state back through the host port, so a difference in state shows
on MISO even when no pin shows it.

The offset of a run is (cycle the host write's first data byte lands in the
model's host, i.e. its e + 4 end) minus (first cycle the action's
instruction is the executing thread's word). It is measured on the model
for the sweep's two ends and must be linear in the gap before the write
(checked); the sweep then picks the gaps that give every offset in [-W, W].

    python3 tools/qa/race.py list
    python3 tools/qa/race.py sweep [--only NAME,...] [-W 32] [-j N] [--harness PATH] --out DIR
    python3 tools/qa/race.py report DIR... [--md FILE]
"""
import argparse
import glob
import json
import multiprocessing as mp
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fuzz as F  # noqa: E402
import keyerasm  # noqa: E402  (fuzz put tools/ on the path)
import keyersim_n as KN  # noqa: E402

R = F
D0 = 160            # DELAY before the action (slots of the thread): about 320 cycles


class B(F.Gen):
    """The farm's event builder, without its random extra bytes."""

    def __init__(self):
        super().__init__(0, 0)

    def wr(self, reg, data):
        self.xfer(0x80 | reg, data)

    def rd(self, reg, n):
        self.xfer(reg & 0x7F, [0] * n)

    def stop_all(self):
        self.wr(R.R_CTRL, [0])

    key = 0                 # the swept write's data byte whose landing is the race

    def sweep_gap(self, g, key=0):
        """The gap before the swept host write, which is the next event;
        key: its data byte that decides the race (offsets count from its
        landing)."""
        self.gap(g)
        self.mark = len(self.ev)
        self.key = key


def asm(src):
    w, sym, _ = keyerasm.assemble(src)
    return w, sym


def delays(D):
    """DELAY D as instructions: a chain of DELAY 255 when D is larger."""
    out = []
    while D > 255:
        out.append("DELAY 255")
        D -= 255
    out.append("DELAY %d" % D)
    return "\n        ".join(out)


def words_at(w, lo, hi):
    return [w.get(a, 0) for a in range(lo, hi)]


# ------------------------------------------------------------------ the table
#
# Each pair: name, state, host (the register written), action (the firmware
# or engine action), tiles (tile indices it runs on: 0 is the 512-word tile,
# 1 a keyer-s0 tile), and build(b, k, D, g) -> (wreg, front, act_tid,
# act_addr): it appends the run's events to builder b for tile k with the
# DELAY count D and the gap g before the host write.

def _std(b, k, prog, pcs=(0, 0x80), run=0b01, pre=(), act="act", act_tid=0, D=D0):
    """Select tile k, load the program, set the PCs, the pre-writes, RUN."""
    w, sym = asm(prog.replace("DELAY {D}", delays(D)))
    b.reset(5)
    b.gap(8)
    b.coresel(1 << k)
    b.load(0, words_at(w, 0, max(w) + 1))
    if k:
        b.xfer(0x80 | R.R_OWN, [1 << k] * 14)          # tile k drives every output pin
    b.wr(R.R_PC0, [pcs[0] & 0xFF, pcs[0] >> 8])
    b.wr(R.R_PC1, [pcs[1] & 0xFF, pcs[1] >> 8])
    for reg, data in pre:
        b.xfer(reg, data)
    b.wr(R.R_CTRL, [run])
    return sym[act], act_tid


def _readback(b, regs):
    b.gap(300)
    for reg, n in regs:
        b.rd(reg, n)
    b.gap(20)


STATE = [(R.R_STAT, 1), (R.R_PC0, 2), (R.R_PC1, 2), (R.R_LEVELS, 4), (R.R_PINOUT, 2), (R.R_PINS, 4)]
CRS = [(R.R_CR_CTRL, 1), (R.R_CR_COUNT, 3), (R.R_CAP_CFG, 2), (R.R_CAP_BUF, 3)]


def W(reg, data):
    return (0x80 | reg, list(data))


def pair_pc_start(b, k, D, g):          # H3
    prog = """
        .org 0
        DELAY {D}
act:    START
        HALT
        .org 0x40
        SET 19
        HALT
        .org 0x50
        SET 20
        HALT
"""
    a, t = _std(b, k, prog, pcs=(0, 0x40), pre=[W(R.R_PC1, [0x40, 0])], D=D)
    b.sweep_gap(g)
    b.wr(R.R_PC1, [0x50, 0])
    _readback(b, STATE)
    return R.R_PC1, False, t, a


def pair_pc_halt(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    HALT
        SET 18
        HALT
        .org 0x60
        SET 21
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_PC0, [0x60, 0])
    b.gap(200)
    b.wr(R.R_CTRL, [1])
    _readback(b, STATE)
    return R.R_PC0, False, t, a


def pair_pc_stop(b, k, D, g):
    prog = """
        .org 0
loop:   SET 18
        CLR 18
        JMP loop
        .org 0x60
        SET 21
        HALT
        .org 0x80
        DELAY {D}
act:    STOP
        HALT
"""
    a, t = _std(b, k, prog, run=0b11, act_tid=1, D=D)
    b.sweep_gap(g)
    b.wr(R.R_PC0, [0x60, 0])
    b.gap(200)
    b.wr(R.R_CTRL, [1])
    _readback(b, STATE)
    return R.R_PC0, False, t, a


def pair_run_halt(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    HALT
        SET 18
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x01])
    _readback(b, STATE)
    return R.R_CTRL, False, t, a


def _start_prog():
    return """
        .org 0
        DELAY {D}
act:    START
l0:     SET 18
        CLR 18
        JMP l0
        .org 0x80
l1:     SET 19
        CLR 19
        JMP l1
"""


def pair_stop_start(b, k, D, g):
    a, t = _std(b, k, _start_prog(), D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x00])
    _readback(b, STATE)
    return R.R_CTRL, False, t, a


def pair_softreset_start(b, k, D, g):
    a, t = _std(b, k, _start_prog(), D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x09])          # thread 0 runs, thread 1 stopped and soft reset
    _readback(b, STATE)
    return R.R_CTRL, False, t, a


def pair_stop_delay_end(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    SET 18
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x00])
    b.gap(100)
    b.wr(R.R_CTRL, [0x01])
    _readback(b, STATE)
    return R.R_CTRL, False, t, a


def pair_inbox_popnb(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    POPNB r1
        BCC no
        SET 18
        PUSH r1
no:     HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_INBOX0, [0xA5])
    _readback(b, STATE + [(R.R_OUTBOX0, 1)])
    return R.R_INBOX0, False, t, a


def pair_inbox_bfe(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    BFE e
        SET 18
e:      HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_INBOX0, [0x5A])
    _readback(b, STATE)
    return R.R_INBOX0, False, t, a


def pair_inbox_full_popnb(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    POPNB r1
        HALT
"""
    a, t = _std(b, k, prog, pre=[W(R.R_INBOX0, list(range(1, 17)))], D=D)
    b.sweep_gap(g)
    b.wr(R.R_INBOX0, [0x77])
    _readback(b, STATE)
    b.wr(R.R_CTRL, [0])
    b.wr(R.R_PC0, [0x20, 0])
    return R.R_INBOX0, False, t, a


def pair_outbox_pop_pushnb(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 0x33
        LDI r2, 16
fill:   PUSH r1
        DJNZ r2, fill
        DELAY {D}
act:    PUSHNB r1
        BCC n
        SET 18
n:      HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.rd(R.R_OUTBOX0, 1)
    _readback(b, STATE)
    return R.R_OUTBOX0, False, t, a


def pair_fifoclr_popnb(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    POPNB r1
        BCC n
        SET 18
        PUSH r1
n:      HALT
"""
    a, t = _std(b, k, prog, pre=[W(R.R_INBOX0, [1, 2])], D=D)
    b.sweep_gap(g)
    b.wr(R.R_FIFOCLR, [0x01])
    _readback(b, STATE + [(R.R_OUTBOX0, 1)])
    return R.R_FIFOCLR, False, t, a


def pair_fifoclr_pushnb(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 0x44
        DELAY {D}
act:    PUSHNB r1
        BCC n
        SET 18
n:      HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_FIFOCLR, [0x02])
    _readback(b, STATE + [(R.R_OUTBOX0, 1)])
    return R.R_FIFOCLR, False, t, a


def pair_pinmode_set(b, k, D, g):
    prog = """
        .org 0
        OEN 0
        DELAY {D}
act:    SET 0
        CLR 0
        SET 0
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_PINMODE, [0x01])
    _readback(b, STATE + [(R.R_PINMODE, 1)])
    return R.R_PINMODE, False, t, a


def pair_pinmode_outoe(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 0xFF
        LDI r2, 0xA5
        DELAY {D}
act:    OUTOE r1
        OUTB r2
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_PINMODE, [0xF0])
    _readback(b, STATE + [(R.R_PINMODE, 1)])
    return R.R_PINMODE, False, t, a


def pair_pinmode_pp(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    PP 3
        OEN 3
        SET 3
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_PINMODE, [0x08])
    _readback(b, STATE + [(R.R_PINMODE, 1)])
    return R.R_PINMODE, False, t, a


def pair_irqen_push(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 7
        DELAY {D}
act:    PUSH r1
        HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_IRQEN, [0x01])
    _readback(b, STATE + [(R.R_IRQSRC, 1), (R.R_OUTBOX0, 1)])
    return R.R_IRQEN, False, t, a


def pair_irqen_halt(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.sweep_gap(g)
    b.wr(R.R_IRQEN, [0x04])
    _readback(b, STATE + [(R.R_IRQSRC, 1)])
    return R.R_IRQEN, False, t, a


def pair_arm_disarm(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 2
        DELAY {D}
act:    CAPC r1
        HALT
"""
    pre = [W(R.R_CAP_CFG, [0xF0, 0x00]), W(R.R_CAP_BUF, [0x90, 4, 0])]
    a, t = _std(b, k, prog, pre=pre, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CR_CTRL, [0x01])
    _readback(b, STATE + CRS)
    return R.R_CR_CTRL, False, t, a


def _rep_entries():
    return [(4 << 4) | 0xF, (4 << 4) | 0x0, (4 << 4) | 0x5, (4 << 4) | 0xA, (4 << 4) | 0x3, (4 << 4) | 0xC]


def pair_repstart_repstop(b, k, D, g):
    prog = """
        .org 0
        LDI r1, 8
        DELAY {D}
act:    CAPC r1
        HALT
"""
    w, _ = asm(prog.replace("{D}", "1"))
    b.reset(5)
    b.gap(8)
    b.coresel(1 << k)
    b.load(0xA0, _rep_entries())
    pre = [W(R.R_REP_CFG, [0xF0]), W(R.R_REP_BUF, [0xA0, 6, 0])]
    a, t = _std_noreset(b, prog, pre, D)
    b.sweep_gap(g)
    b.wr(R.R_CR_CTRL, [0x04])
    _readback(b, STATE + [(R.R_CR_CTRL, 1), (R.R_CR_COUNT, 3)])
    return R.R_CR_CTRL, False, t, a


def _std_noreset(b, prog, pre, D, run=0b01, act_tid=0):
    w, sym = asm(prog.replace("DELAY {D}", delays(D)))
    b.load(0, words_at(w, 0, max(w) + 1))
    b.wr(R.R_PC0, [0, 0])
    b.wr(R.R_PC1, [0x80, 0])
    for reg, data in pre:
        b.xfer(reg, data)
    b.wr(R.R_CTRL, [run])
    return sym["act"], act_tid


def pair_arm_trigger(b, k, D, g):
    prog = """
        .org 0
        OEN 0
        CLR 0
        DELAY {D}
act:    SET 0
        CLR 0
        SET 0
        HALT
"""
    # group 0 (uio 0-3), watch pin 0, trigger when pin 0 = 1
    pre = [W(R.R_CAP_CFG, [0x10, 0x11]), W(R.R_CAP_BUF, [0x90, 4, 0])]
    a, t = _std(b, k, prog, pre=pre, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CR_CTRL, [0x01])
    _readback(b, STATE + CRS)
    return R.R_CR_CTRL, False, t, a


def pair_capbuf_capture_end(b, k, D, g):
    prog = """
        .org 0
        OEN 0
        LDI r1, 1
        CAPC r1
        DELAY {D}
act:    SET 0
        CLR 0
        HALT
"""
    pre = [W(R.R_CAP_CFG, [0x10, 0x00]), W(R.R_CAP_BUF, [0x90, 3, 0])]
    a, t = _std(b, k, prog, pre=pre, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CAP_BUF, [0x98, 3, 0])
    _readback(b, STATE + CRS)
    return R.R_CAP_BUF, False, t, a


def pair_own_pin(b, k, D, g):
    """tile 0 clears pin 18 while the host moves pin 18 to tile 1 (which holds it high)."""
    t0 = """
        .org 0
        SET 18
        DELAY {D}
act:    CLR 18
        HALT
"""
    t1 = """
        .org 0
        SET 18
        HALT
"""
    b.reset(5)
    b.gap(8)
    w1, _ = asm(t1)
    b.coresel(0b10)
    b.load(0, words_at(w1, 0, max(w1) + 1))
    b.wr(R.R_PC0, [0, 0])
    b.coresel(0b01)
    w0, sym = asm(t0.replace("DELAY {D}", delays(D)))
    b.load(0, words_at(w0, 0, max(w0) + 1))
    b.wr(R.R_PC0, [0, 0])
    b.coresel(0b11)
    b.wr(R.R_CTRL, [0x01])
    b.sweep_gap(g, key=8)
    b.xfer(0x80 | R.R_OWN, [1] * 8 + [2, 1, 1, 1])
    b.coresel(0b01)
    _readback(b, STATE)
    return R.R_OWN, True, 0, sym["act"]


def pair_pass_pin(b, k, D, g):
    prog = """
        .org 0
        SET 18
        DELAY {D}
act:    CLR 18
        SET 18
        HALT
"""
    a, t = _std(b, 0, prog, D=D)
    b.sweep_gap(g, key=8)
    b.xfer(0x80 | R.R_PASS, [0] * 8 + [0x80 | 11])
    _readback(b, STATE)
    return R.R_PASS, True, t, a


def pair_loop_sample(b, k, D, g):
    prog = """
        .org 0
        SET 18
        DELAY {D}
act:    RDC 11
        WRC 19
        CLR 18
        RDC 11
        WRC 20
        HALT
"""
    a, t = _std(b, 0, prog, D=D)
    b.sweep_gap(g)
    b.xfer(0x80 | R.R_LOOP, [0x80 | 2])          # pin 11 of every tile <- uo[2] (pin 18)
    _readback(b, STATE)
    return R.R_LOOP, True, t, a


def pair_coresel_cs(b, k, D, g):
    """tile 1 samples its CS_n (pin 10) while CORESEL moves the selection to it."""
    prog = """
        .org 0
        DELAY {D}
act:    RDC 10
        WRC 19
        RDC 10
        WRC 20
        RDC 10
        WRC 21
        HALT
"""
    b.reset(5)
    b.gap(8)
    w, sym = asm(prog.replace("DELAY {D}", delays(D)))
    b.coresel(0b10)
    b.load(0, words_at(w, 0, max(w) + 1))
    b.wr(R.R_PC0, [0, 0])
    b.wr(R.R_CTRL, [0x01])
    b.sweep_gap(g)
    b.coresel(0b01)
    b.rd(R.R_ID, 2)
    b.coresel(0b10)
    _readback(b, STATE)
    return R.R_CORESEL, True, 0, sym["act"]


def pair_imem_write_halt(b, k, D, g):
    prog = """
        .org 0
        DELAY {D}
act:    HALT
"""
    a, t = _std(b, k, prog, D=D)
    b.wr(R.R_IMEM_ADDR, [0x70, 0])
    b.sweep_gap(g, key=1)
    b.wr(R.R_IMEM_DATA, [0x34, 0x12])
    b.gap(300)
    b.wr(R.R_CTRL, [0])
    b.wr(R.R_IMEM_ADDR, [0x70, 0])
    _readback(b, STATE + [(R.R_IMEM_DATA, 2), (R.R_IMEM_ADDR, 2)])
    return R.R_IMEM_DATA, False, t, a


def pair_run_engine_fetch(b, k, D, g):
    """Host RUN of thread 0 while the capture engine writes (2.1: a thread
    started at the end of a cycle an engine used the fetch runs two cycles
    later); thread 1 makes the capture entries by toggling pin 0."""
    prog = """
        .org 0
        SET 18
        HALT
        .org 0x80
        OEN 0
        DELAY {D}
act:    SET 0
        CLR 0
        SET 0
        CLR 0
        HALT
"""
    pre = [W(R.R_CAP_CFG, [0x10, 0x00]), W(R.R_CAP_BUF, [0x90, 8, 0]), W(R.R_CR_CTRL, [0x01])]
    a, t = _std(b, k, prog, run=0b10, pre=pre, act_tid=1, D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x03])
    _readback(b, STATE + CRS)
    return R.R_CTRL, False, t, a


def _ser_prog():
    return """
        .org 0
        LDI r0, 3
        SETT r0
        LDI r1, 0x01
        SERCFG r1
        DELAY {D}
act:    SERI 0xA5
        SERI 0x3C
        SERWT
        HALT
"""


def pair_pinmode_ser(b, k, D, g):
    """PINMODE makes the serializer's pair open-drain mid-frame: its pin
    writes stop taking effect (15.1, Pin writes: od_mask')."""
    a, t = _std(b, k, _ser_prog(), D=D)
    b.sweep_gap(g)
    b.wr(R.R_PINMODE, [0x03])
    _readback(b, STATE + [(R.R_PINMODE, 1)])
    return R.R_PINMODE, False, t, a


def pair_stop_ser(b, k, D, g):
    """A host CTRL write stopping and soft-resetting the thread mid-frame:
    the serializer is not touched (15: a soft reset, RUN write, HALT and
    STOP do not touch it), so the frame continues."""
    a, t = _std(b, k, _ser_prog(), D=D)
    b.sweep_gap(g)
    b.wr(R.R_CTRL, [0x04])
    _readback(b, STATE)
    return R.R_CTRL, False, t, a


PAIRS = [
    # name, state, host write, firmware or engine action, tiles, builder
    ("pc_start", "PC[1]", "PC1", "START by thread 0 (H3)", (0, 1), pair_pc_start),
    ("pc_halt", "PC[0]", "PC0", "HALT of thread 0", (0, 1), pair_pc_halt),
    ("pc_stop", "PC[0]", "PC0", "STOP of thread 0 by thread 1", (0, 1), pair_pc_stop),
    ("run_halt", "running[0]", "CTRL run", "HALT", (0, 1), pair_run_halt),
    ("stop_start", "running[1]", "CTRL stop", "START", (0, 1), pair_stop_start),
    ("softreset_start", "thread 1", "CTRL soft reset 1", "START of thread 1", (0, 1), pair_softreset_start),
    ("stop_delay_end", "DELAY[0]", "CTRL stop", "DELAY expiring", (0, 1), pair_stop_delay_end),
    ("inbox_popnb", "inbox 0", "INBOX0 push", "POPNB (empty)", (0, 1), pair_inbox_popnb),
    ("inbox_bfe", "inbox 0", "INBOX0 push", "BFE", (0, 1), pair_inbox_bfe),
    ("inbox_full_popnb", "inbox 0", "INBOX0 push (full)", "POPNB", (0, 1), pair_inbox_full_popnb),
    ("outbox_pop_pushnb", "outbox 0", "OUTBOX0 read (pop, full)", "PUSHNB", (0, 1), pair_outbox_pop_pushnb),
    ("fifoclr_popnb", "inbox 0", "FIFOCLR inbox 0", "POPNB", (0, 1), pair_fifoclr_popnb),
    ("fifoclr_pushnb", "outbox 0", "FIFOCLR outbox 0", "PUSHNB", (0, 1), pair_fifoclr_pushnb),
    ("pinmode_set", "uio 0", "PINMODE", "SET/CLR on a driven pin", (0, 1), pair_pinmode_set),
    ("pinmode_outoe", "uio 4-7", "PINMODE", "OUTOE, OUTB", (0, 1), pair_pinmode_outoe),
    ("pinmode_pp", "od_mask[3]", "PINMODE", "PP, OEN, SET", (0, 1), pair_pinmode_pp),
    ("irqen_push", "IRQ", "IRQEN", "PUSH (outbox non-empty)", (0, 1), pair_irqen_push),
    ("irqen_halt", "IRQ", "IRQEN", "HALT (halted)", (0, 1), pair_irqen_halt),
    ("arm_disarm", "cap_armed", "CR_CTRL ARM", "CAPC DISARM", (0, 1), pair_arm_disarm),
    ("repstart_repstop", "rep_active", "CR_CTRL START replay", "CAPC STOP replay", (0, 1), pair_repstart_repstop),
    ("arm_trigger", "cap_trig", "CR_CTRL ARM", "pin change that triggers", (0, 1), pair_arm_trigger),
    ("capbuf_capture_end", "cap_base, cap_len", "CAP_BUF", "the capture's last entry", (0, 1), pair_capbuf_capture_end),
    ("run_engine_fetch", "running[0], fetch", "CTRL run", "capture write (fetch used)", (0, 1), pair_run_engine_fetch),
    ("imem_write_halt", "IMEM", "IMEM_DATA pair", "HALT (both stopped)", (0, 1), pair_imem_write_halt),
    ("pinmode_ser", "serializer pins 0, 1", "PINMODE", "SERI frame in flight", (0, 1), pair_pinmode_ser),
    ("stop_ser", "serializer", "CTRL stop + soft reset 0", "SERI frame in flight", (0, 1), pair_stop_ser),
    ("own_pin", "uo pin 18", "OWN", "CLR 18 in the old owner", (0,), pair_own_pin),
    ("pass_pin", "uo pin 18", "PASS", "CLR/SET 18", (0,), pair_pass_pin),
    ("loop_sample", "tile input pin 11", "LOOP", "RDC 11", (0,), pair_loop_sample),
    ("coresel_cs", "cs_k of tile 1", "CORESEL", "RDC 10 in tile 1", (0,), pair_coresel_cs),
]


# ------------------------------------------------------------------ model-side offset

def build(pair, k, D, g):
    b = B()
    wreg, front, tid, addr = pair[5](b, k, D, g)
    e = b.ev[b.mark]
    nth = sum(1 for x in b.ev[:b.mark] if x[0] == "x" and (x[1] & 0x7F) == wreg and (x[1] & 0x80) == (e[1] & 0x80))
    run = {"seed": 0, "xinit": None, "prefix": 0, "events": b.ev, "noise": [[0, 0, 0xFF]],
           "pair": pair[0], "tile": k, "D": D, "g": g}
    return run, (wreg, front, tid, addr, nth, "w" if e[1] & 0x80 else "r", b.key)


def model_times(run, info, k):
    """Step the model alone; return (land, act) cycles, either None if not seen."""
    wreg, front, tid, addr, nth, kind, key = info
    stim = F.render(run)
    m = KN.KeyerN(n=F.NCORES, mem512=F.MEM512, tile_hosts=True)
    seen = {"land": None, "act": None}
    lands = []
    act_tile = 1 if run["pair"] == "coresel_cs" else (k if not front else 0)

    def hook_host(h):
        orig = h.land

        def land():
            if any(x[1] == kind and x[2] == wreg and x[3] == key for x in h._due):
                lands.append(m.cycle)
                if len(lands) == nth + 1:
                    seen["land"] = m.cycle
            orig()
        h.land = land

    hook_host(m.fe if front else m.hosts[k])
    t = m.tiles[act_tile]
    orig_step = t.step

    def step():
        th = t.threads[t.cycle & 1]
        if seen["act"] is None and th.tid == tid and th.running and (th.pc & 0x1FF) == addr:
            seen["act"] = m.cycle
        return orig_step()
    t.step = step
    in_reset = True
    for c in range(len(stim) // 3):
        f, ui, ext = stim[3 * c], stim[3 * c + 1], stim[3 * c + 2]
        if not f & 1:
            in_reset = True
            continue
        if in_reset:
            m.reset()
            in_reset = False
        m.ext_ui = ui
        m.ext_uio = ext
        m.step()
        if seen["land"] is not None and seen["act"] is not None and m.cycle > max(seen.values()) + 2:
            break
    return seen["land"], seen["act"]


def plan(pair, k, Wd):
    """The gaps that give offsets -Wd..Wd: [(offset, g)], D.

    The action's cycle is taken from a run whose host write lands long
    after it (a write that lands first may stop or move the action: that
    is the race); the landing cycle from runs at both ends of the gap
    range, which must be the g = 0 landing plus g."""
    D = D0
    for _ in range(6):
        big = 4 * D + 800
        _, act = model_times(*build(pair, k, D, big), k)
        land0, _ = model_times(*build(pair, k, D, 0), k)
        if act is None or land0 is None:
            raise RuntimeError("%s tile %d: the model never saw the action (%s) or the write land (%s)" % (
                pair[0], k, act, land0))
        o0 = land0 - act
        if o0 <= -Wd:
            break
        D += (o0 + Wd) // 2 + 8
    else:
        raise RuntimeError("%s: cannot centre" % pair[0])
    g_lo, g_hi = -Wd - o0, Wd - o0
    for g in (g_lo, g_hi):
        land, a2 = model_times(*build(pair, k, D, g), k)
        if land != land0 + g:
            raise RuntimeError("%s tile %d: landing not linear in the gap (g %d: %s, expected %d)" % (
                pair[0], k, g, land, land0 + g))
        if g == g_hi and a2 != act:
            raise RuntimeError("%s tile %d: the action moved (%s, expected %d) with the write after it" % (
                pair[0], k, a2, act))
    return [(o0 + g, g) for g in range(g_lo, g_hi + 1)], D


# ------------------------------------------------------------------ sweep

def _one(args):
    name, k, D, off, g, harness, allow = args
    pair = next(p for p in PAIRS if p[0] == name)
    run, _ = build(pair, k, D, g)
    run["allow"] = list(allow)
    t0 = time.time()
    try:
        res = F.check(run, harness)
    except Exception as e:      # noqa: BLE001
        res = {"cycles": 0, "compared": 0, "error": repr(e), "divergence": None}
    res.update(pair=name, tile=k, offset=off, g=g, D=D, secs=round(time.time() - t0, 2))
    if res.get("divergence"):
        run["offset"] = off
        res["run"] = run
    return res


def sweep(a):
    os.makedirs(a.out, exist_ok=True)
    only = set(a.only.split(",")) if a.only else None
    jobs = []
    plans = {}
    for p in PAIRS:
        if only and p[0] not in only:
            continue
        for k in p[4]:
            if a.tiles is not None and k not in a.tiles:
                continue
            offs, D = plan(p, k, a.W)
            plans["%s/%d" % (p[0], k)] = {"D": D, "g": [offs[0][1], offs[-1][1]]}
            jobs += [(p[0], k, D, off, g, a.harness, a.allow) for off, g in offs]
    print("%d runs over %d pair-tiles" % (len(jobs), len(plans)), file=sys.stderr)
    with open(os.path.join(a.out, "plan.json"), "w") as f:
        json.dump(plans, f, indent=1)
    out = open(os.path.join(a.out, "results.jsonl"), "w")
    with mp.Pool(a.j) as pool:
        for res in pool.imap_unordered(_one, jobs):
            run = res.pop("run", None)
            if run is not None:
                fn = os.path.join(a.out, "div_%s_%d_%+d.json" % (res["pair"], res["tile"], res["offset"]))
                with open(fn, "w") as f:
                    json.dump(run, f)
            out.write(json.dumps(res) + "\n")
            out.flush()
    out.close()
    report([a.out], None)


def report(dirs, md):
    rows = {}
    for d in dirs:
        for fn in glob.glob(os.path.join(d, "results.jsonl")):
            for line in open(fn):
                r = json.loads(line)
                key = (r["pair"], r["tile"])
                x = rows.setdefault(key, {"runs": 0, "compared": 0, "undefined": 0, "div": [], "err": 0,
                                          "off": [10 ** 9, -10 ** 9]})
                x["runs"] += 1
                x["compared"] += r.get("compared", 0)
                x["undefined"] += r.get("undefined", 0)
                x["err"] += 1 if r.get("error") else 0
                x["off"] = [min(x["off"][0], r["offset"]), max(x["off"][1], r["offset"])]
                if r.get("divergence"):
                    x["div"].append(r["offset"])
    names = {p[0]: p for p in PAIRS}
    lines = ["| Pair | State | Host write | Firmware or engine action | Tile | Offsets | Runs | Compared cycles | Not compared (undefined) | Divergences |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    tot = {"runs": 0, "compared": 0, "div": 0}
    for (name, k), x in sorted(rows.items(), key=lambda kv: ([p[0] for p in PAIRS].index(kv[0][0]), kv[0][1])):
        p = names[name]
        dv = ("%d (offsets %s)" % (len(x["div"]), ", ".join("%+d" % o for o in sorted(x["div"])))) if x["div"] else "0"
        if x["err"]:
            dv += "; %d errors" % x["err"]
        lines.append("| %s | %s | %s | %s | %d (%s) | %+d..%+d | %d | %s | %s | %s |" % (
            name, p[1], p[2], p[3], k, "512 words" if k == 0 else "keyer-s0", x["off"][0], x["off"][1], x["runs"],
            "{:,}".format(x["compared"]), "{:,}".format(x["undefined"]), dv))
        tot["runs"] += x["runs"]
        tot["compared"] += x["compared"]
        tot["div"] += len(x["div"])
    lines.append("| **total** | | | | %d pair-tiles | | %d | %s | | %d |" % (
        len(rows), tot["runs"], "{:,}".format(tot["compared"]), tot["div"]))
    text = "\n".join(lines)
    if md:
        with open(md, "w") as f:
            f.write(text + "\n")
    print(text)
    return tot


def _signature(run, act, Wd, g):
    """What the model's pads showed: every change of the non-MISO pads
    (uo[7:1], uio_out, uio_oe) with its cycle while it falls within the
    race window (up to act + Wd + 60), and after it the run-length-
    compressed sequence of all pad states (so the bytes read back count,
    with its cycle less the gap g, so the read-back bytes, which move with
    the write, line up). Two offsets with different signatures ended
    differently."""
    stim = F.render(run)
    m = KN.KeyerN(n=F.NCORES, mem512=F.MEM512, tile_hosts=True)
    sig, last, in_reset = [], None, True
    for c in range(len(stim) // 3):
        f, ui, ext = stim[3 * c], stim[3 * c + 1], stim[3 * c + 2]
        if not f & 1:
            in_reset = True
            continue
        if in_reset:
            m.reset()
            in_reset = False
        m.ext_ui, m.ext_uio = ui, ext
        m.step()
        st = m._last_pads
        if st != last:
            if m.cycle <= act + Wd + 60:
                if last is None or (st[0] & 0xFE, st[1], st[2]) != (last[0] & 0xFE, last[1], last[2]):
                    sig.append((m.cycle, st[0] & 0xFE, st[1], st[2]))
            else:
                sig.append((m.cycle - g,) + tuple(st))
            last = st
    return hash(tuple(sig))


def _outcome(args):
    name, k, D, off, g, act, Wd = args
    pair = next(p for p in PAIRS if p[0] == name)
    run, _ = build(pair, k, D, g)
    return name, k, off, _signature(run, act, Wd, g)


def outcomes(a):
    """Model only: at which offsets does a pair's outcome change? A pair
    whose outcome never changes across the window does not race anything
    observable, and its sweep proves little."""
    only = set(a.only.split(",")) if a.only else None
    jobs = []
    for p in PAIRS:
        if only and p[0] not in only:
            continue
        for k in p[4]:
            offs, D = plan(p, k, a.W)
            _, act = model_times(*build(p, k, D, 4 * D + 800), k)
            jobs += [(p[0], k, D, off, g, act, a.W) for off, g in offs if abs(off) <= a.near or abs(off) == a.W]
    res = {}
    with mp.Pool(a.j) as pool:
        for name, k, off, sg in pool.imap_unordered(_outcome, jobs):
            res.setdefault((name, k), {})[off] = sg
    out = {}
    for (name, k), d in sorted(res.items()):
        offs = sorted(d)
        changes = [o for o0, o in zip(offs, offs[1:]) if d[o0] != d[o]]
        out["%s/%d" % (name, k)] = {"outcomes": len(set(d.values())), "changes_at": changes}
        print("%-20s tile %d  %d outcomes  change between offsets at %s" % (name, k, len(set(d.values())), changes))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    s = sub.add_parser("sweep")
    s.add_argument("--only")
    s.add_argument("--tiles", type=lambda x: [int(v) for v in x.split(",")])
    s.add_argument("-W", type=int, default=32)
    s.add_argument("-j", type=int, default=2)
    s.add_argument("--harness", default=F.DEFAULT_HARNESS)
    s.add_argument("--allow", type=lambda x: [v for v in x.split(",") if v], default=list(F.KNOWN),
                   help="model patches (fuzz.KNOWN by default); a sensitivity check adds irqen_e3")
    s.add_argument("--out", required=True)
    o = sub.add_parser("outcomes")
    o.add_argument("--only")
    o.add_argument("-W", type=int, default=32)
    o.add_argument("--near", type=int, default=8)
    o.add_argument("-j", type=int, default=2)
    o.add_argument("--json")
    r = sub.add_parser("report")
    r.add_argument("dirs", nargs="+")
    r.add_argument("--md")
    a = ap.parse_args()
    if a.cmd == "list":
        for p in PAIRS:
            print("%-20s %-18s %-26s %-32s tiles %s" % (p[0], p[1], p[2], p[3], p[4]))
    elif a.cmd == "sweep":
        sweep(a)
    elif a.cmd == "outcomes":
        outcomes(a)
    else:
        tot = report(a.dirs, a.md)
        return 1 if tot["div"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
