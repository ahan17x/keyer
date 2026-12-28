#!/usr/bin/env python3
"""QA fuzz farm: the chip's RTL against the Keyer-N golden model, every pad,
every cycle, on random programs, random host traffic and random crossbar
settings (docs/QA.md, task 1).

Open loop. A *run* is a list of host events (hard resets, idle gaps, SPI
transactions) and a list of input-noise events (levels of ui[7:3] and of
the outside world on released uio pads). It is rendered to a per-cycle
stimulus (rst_n, ena, ui_in, uio_ext), which drives

  - the RTL: the top `tt_um_ahan17x_keyer` with the chip's parameters
    (NCORES = 3, MEM512 = 1, the hybrid of SEMANTICS 19) under Verilator
    (test/qa/fuzz/harness.cpp, built by test/qa/fuzz/build.sh), and
  - the model: tools/keyersim_n.KeyerN(n=3, mem512=1) with its pin-level
    host interfaces (tile_hosts=True), which decode SCK, MOSI and CS_n
    themselves.

and the pads (uo_out, uio_out, uio_oe) are compared in every cycle from
cycle 0 of every reset (SEMANTICS 1). Nothing of the RTL's state is
mirrored into the model: the host's reads come back on MISO (a pad), so the
tiles' host interfaces, which the cocotb lockstep mirrors from the RTL and
never compares, are compared here.

Where SEMANTICS leaves the result open, the comparison stands back, and the
run's record counts the cycles concerned:
  - MISO while a byte sampled from an empty outbox is shifted out (8: the
    stale head; see docs/QA.md for the open question on it);
  - from a host write of a capture or replay configuration register while
    that engine is active (14: "undefined results") to the next hard
    reset, nothing is compared (the run's `undefined` cycles);
  - an IMEM_DATA read while a thread of that tile runs (10.4) would be the
    same, but the generator always stops the threads first.
The host follows 10.1's rules: SCK half-periods of 4 to 12 cycles, SCK low
at both CS_n edges, CS_n high at least 4 cycles between transactions and
from two cycles before rst_n rises.

Usage:
  fuzz.py shard --seed S --budget SECONDS --out DIR [-j N] [--harness PATH]
  fuzz.py replay FILE.json [--harness PATH] [--vcd]   (exit 1 on divergence)
  fuzz.py minimise FILE.json --out FILE.min.json
  fuzz.py one --seed S [--cycles N]                   (one run, for a look)
"""

import argparse
import json
import multiprocessing as mp
import os
import random
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import keyer_isa as I  # noqa: E402
import keyerasm  # noqa: E402
import keyersim_n as KN  # noqa: E402

NCORES, MEM512 = 3, 1

# Known deviations, each reported in docs/QA.md with a reproducer that runs
# without it. While a fix is pending the farm runs with the model patched
# to the RTL's behaviour, so the same divergence is not found again and
# again; a reproducer stores its own list ("allow") and replays without.
#   irqen_e3: the RTL writes IRQEN at the end of e + 3; 10.2 said e + 4
#             (QA H1). Settled in SEMANTICS 0.12.1 (D-096) and the model
#             since; kept only so old reproducers replay as they did.
#   h2_sat:   MISO of read data bytes 255 on (not IMEM_DATA) is not
#             compared: the RTL repeats index 254's byte, SEMANTICS 0.12.2
#             and the model index 255's (QA H2a; H2 before 0.12.2).
KNOWN = ()      # h2_sat settled by SEMANTICS 0.12.4 (D-100); kept for old runs' "allow"
DEFAULT_HARNESS = os.path.join(ROOT, "test", "qa", "fuzz", "obj", "harness")

# tile registers (docs/isa.md 6, SEMANTICS 10.3, 10.4)
R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_IMEM_DATA = 0, 1, 2, 3, 4, 5
R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1, R_LEVELS, R_PINMODE = 6, 7, 8, 9, 10, 11
R_IRQEN, R_PINS, R_FIFOCLR, R_ID, R_PINOUT = 12, 13, 14, 15, 16
R_CR_CTRL, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT = 0x11, 0x12, 0x13, 0x14, 0x15, 0x16
R_CORESEL, R_IRQSRC, R_OWN, R_MCID, R_PASS, R_LOOP = 0x70, 0x71, 0x72, 0x73, 0x74, 0x75
READ_REGS = [R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1,
             R_LEVELS, R_PINMODE, R_IRQEN, R_PINS, R_FIFOCLR, R_ID, R_PINOUT, R_CR_CTRL, R_CAP_CFG,
             R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT, R_CORESEL, R_IRQSRC, R_OWN, R_MCID,
             R_PASS, R_LOOP]


# ---------------------------------------------------------------- generator

def _operand(rng, fname, major):
    lsb, width, signed = I.FIELDS[major][fname]
    if fname == "pin":
        r = rng.random()
        if r < 0.55:
            return rng.randrange(8)                  # uio: the pins that drive pads both ways
        if r < 0.8:
            return rng.randrange(18, 24)             # uo
        return rng.randrange(32)                     # anything, reserved 24-31 included
    if fname in ("rd", "rs", "r"):
        return rng.randrange(8)
    if signed:
        if fname.startswith("off") and rng.random() < 0.7:
            return rng.choice([-3, -2, -1, 1, 2, 3, 4])
        return rng.randrange(-(1 << (width - 1)), 1 << (width - 1))
    return rng.randrange(1 << width)


def gen_program(rng, length, words=512):
    """A random program: mostly encodable instructions with random operands
    (every instruction of the current table; a 256-word tile treats the
    ones keyer-s0 lacks as undefined encodings, 2.2), some raw words."""
    prog = []
    style = rng.random()
    for _ in range(length):
        r = rng.random()
        if r < 0.08:
            prog.append(rng.randrange(0x10000))
            continue
        if r < 0.1:
            prog.append(I.encode(rng.choice(["HALT", "START", "STOP"])))
            continue
        ins = rng.choice(I.INSTRUCTIONS)
        if style < 0.5 and ins.name in ("JMP", "CALL") and rng.random() < 0.7:
            continue
        ops = {}
        for opname, fname in ins.operands:
            if fname == "abs11":
                ops[opname] = rng.randrange(words) if rng.random() < 0.8 else rng.randrange(2048)
            else:
                ops[opname] = _operand(rng, fname, ins.major)
        try:
            prog.append(I.encode(ins.name, **ops))
        except ValueError:
            prog.append(rng.randrange(0x10000))
    return prog


class Gen:
    """Builds the host event list of one run from a seed."""

    def __init__(self, seed, cycles, gl=False):
        self.gl = gl
        self.rng = random.Random(seed)
        self.seed = seed
        self.target = cycles
        self.ev = []
        self.t = 0                                    # estimated cycles so far
        self.half = 4
        self.sel = 1
        self.ser_weight = self.rng.random() < 0.6

    def xfer(self, cmd, data=()):
        data = [d & 0xFF for d in data]
        self.ev.append(["x", cmd & 0xFF, data, self.half])
        self.t += self.half * (2 + 16 * (1 + len(data)) + 1) + 2 * self.half

    def gap(self, n):
        self.ev.append(["g", n])
        self.t += n

    def reset(self, n):
        self.ev.append(["r", n])
        self.t += n

    # registers with a fixed number of data bytes (SEMANTICS 10.3); a write
    # to one sometimes carries 1 to 3 further bytes (QA coverage: the
    # `data_idx != 0` arms of the host's write decode)
    FIXED_LEN = (R_CTRL, R_PC0, R_PC1, R_IMEM_ADDR, R_PINMODE, R_IRQEN, R_FIFOCLR,
                 R_CR_CTRL, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF)

    def wr(self, reg, data):
        if reg in self.FIXED_LEN and self.rng.random() < 0.04:
            data = list(data) + [self.rng.randrange(256) for _ in range(self.rng.randrange(1, 4))]
        self.xfer(0x80 | reg, data)

    def rd(self, reg, n):
        self.xfer(reg & 0x7F, [self.rng.randrange(256) if self.rng.random() < 0.3 else 0
                               for _ in range(n)])

    def coresel(self, mask):
        self.sel = mask
        self.wr(R_CORESEL, [mask])

    def stop_all(self):
        self.wr(R_CTRL, [self.rng.choice([0, 0, 0, 0x4, 0x8, 0xC])])

    def load(self, base, words):
        self.stop_all()
        self.wr(R_IMEM_ADDR, [base & 0xFF, (base >> 8) & 1])
        data = []
        for w in words:
            data += [w & 0xFF, w >> 8]
        self.wr(R_IMEM_DATA, data)

    def init_memories(self):
        """Every word of every tile written (for runs with random initial
        state: unwritten words are 0 in the model, 3.1)."""
        self.coresel(0b111)
        self.load(0, [0] * 512)

    def own_bytes(self):
        r = self.rng
        out = []
        style = r.random()
        for _ in range(14):
            if style < 0.4:
                out.append(1 << r.randrange(NCORES))
            elif style < 0.8:
                out.append(r.choice([1, 2, 4, 1, 2, 4, 3, 5, 6, 7, 0]))
            else:
                out.append(r.randrange(256))
        return out[:r.choice([14, 14, 14, r.randrange(1, 17)])]

    def pass_bytes(self):
        r = self.rng
        out = []
        for _ in range(14):
            if r.random() < 0.4:
                out.append(0x80 | (0x40 if r.random() < 0.5 else 0) | r.randrange(16)
                           | (r.randrange(4) << 4 if r.random() < 0.2 else 0))
            else:
                out.append(0 if r.random() < 0.7 else r.randrange(256))
        return out[:r.choice([14, 14, r.randrange(1, 17)])]

    def loop_bytes(self):
        r = self.rng
        out = []
        for _ in range(5):
            if r.random() < 0.4:
                out.append(0x80 | r.randrange(8) | (r.randrange(16) << 3 if r.random() < 0.2 else 0))
            else:
                out.append(0 if r.random() < 0.7 else r.randrange(256))
        return out[:r.choice([5, 5, r.randrange(1, 8)])]

    def program_tiles(self):
        r = self.rng
        mask = r.choice([1, 2, 4, 3, 5, 6, 7, 7])
        self.coresel(mask)
        words = 512 if mask & 1 else 256
        n = r.choice([r.randrange(1, 32), r.randrange(1, 128), r.randrange(1, words + 1)])
        base = r.randrange(words) if r.random() < 0.3 else 0
        self.load(base, gen_program(r, n, words))
        if r.random() < 0.6:
            for t in (0, 1):
                if r.random() < 0.5:
                    pc = r.randrange(words)
                    self.wr(R_PC0 + t, [pc & 0xFF, pc >> 8] if r.random() < 0.8 else [pc & 0xFF])

    def ser_scenario(self):
        """The serializer across the crossbar (15, 15.8, 15.9, 18): a
        transmitter tile and a receiver tile on pair k with one T; NRZI on
        the pair itself, Manchester into tile 0 through PASS and LOOP to
        ui[3 + k] (15.9 a), mode 3 on tile 0 with MISO looped from MOSI or
        left to the noise; sometimes capture and replay group 7 on tile 0
        (15.9 c). Random stuffing, CRC width, rxskip, aborts, timeouts."""
        r = self.rng
        k = r.randrange(4)
        P, N = 2 * k, 2 * k + 1
        T = r.choice([1, 2, 3, 3, 4, 4, 5, 6, 8, r.randrange(1, 20)])
        tx = r.choice([0, 0, 1, 2])
        mode = r.choice([1, 2, 3]) if tx == 0 else r.choice([1, 2])
        rx = r.choice([t for t in range(NCORES) if t != tx] + ([tx] if r.random() < 0.15 else []))
        if mode == 3:
            rx = tx
        stuff, crc32, rxskip = r.random() < 0.5, r.random() < 0.4, r.random() < 0.2
        cfg = mode | stuff << 2 | crc32 << 3 | 1 << 4 | rxskip << 5 | k << 6
        cfg_rx = cfg if r.random() < 0.85 else (cfg & ~0x2C) | (r.randrange(8) << 2 & 0x2C)
        if mode == 2 and rx != 0 and r.random() < 0.5:
            pass                                       # a 256-word tile receives Manchester on P
        # transmitter program
        lines = ["    ldi r0, %d" % T, "    sett r0", "    ldi r1, %d" % cfg, "    sercfg r1"]
        if mode == 2:
            lines += ["    clr uio%d" % P, "    clr uio%d" % N, "    oen uio%d" % P, "    oen uio%d" % N]
        if mode == 3:
            cpol = (cfg >> 2) & 1
            lines += ["    %s uio%d" % ("set" if cpol else "clr", P), "    oen uio%d" % P, "    oen uio%d" % N]
        lines.append("loop:")
        for _ in range(r.randrange(1, 4)):
            nbytes = r.choice([1, 2, 3, r.randrange(1, 14)])
            for _ in range(nbytes):
                b = r.choice([r.randrange(256), 0xFF, 0x00, 0x80, 0x7E])
                op = r.choice(["seri", "seri", "seric", "sertx", "sertxc"])
                if op in ("seri", "seric"):
                    lines.append("    %s %d" % (op, b))
                else:
                    lines += ["    ldi r2, %d" % b, "    %s r2" % op]
                if r.random() < 0.03:
                    lines.append("    sercfg r1")         # an abort mid-frame
            if r.random() < 0.3:
                lines += ["    setd %d" % r.randrange(1, 60), "    serwtt"]
            else:
                lines.append("    serwt")
            lines += ["    serst r3", "    pushnb r3", "    swap r3", "    pushnb r3"]   # both bytes of the status (bit 10 rx_drop)
            lines.append("    setd %d" % r.randrange(1, 40))
            lines.append("    waitd %d" % r.randrange(1, 30))
        lines.append("    jmp loop" if r.random() < 0.8 else "    halt")
        txp = "\n".join(lines)
        # receiver program
        lines = []
        if rx != tx:
            lines = ["    ldi r0, %d" % T, "    sett r0", "    ldi r1, %d" % cfg_rx, "    sercfg r1"]
        if rx == tx and r.random() < 0.4:
            # the other thread of the transmitting tile aborts with SERCFG at
            # an arbitrary cycle, e.g. while mode 3 captures MISO (15.2, 15.8)
            lines += ["    ldi r1, %d" % cfg] + ["    delay 255"] * r.randrange(0, 4) + \
                     ["    delay %d" % r.randrange(256), "    sercfg r1"]
        lines.append("rx:")
        if r.random() < 0.3:
            lines += ["    setd %d" % r.randrange(1, 200), "    serrxt r5"]
        else:
            lines.append("    serrx r5")
        lines.append("    pushnb r5")
        if r.random() < 0.5:
            lines += ["    swap r5", "    pushnb r5"]         # a frame end's status word: its high byte too
        if r.random() < 0.5:
            lines += ["    serst r6", "    pushnb r6", "    swap r6", "    pushnb r6"]
        if r.random() < 0.2:
            lines += ["    ldi r7, %d" % r.choice([1, 2, 4, 8, 5]), "    capc r7"]
        lines.append("    jmp rx")
        rxp = "\n".join(lines)
        try:
            tw, _, _ = keyerasm.assemble(txp)
            rw, _, _ = keyerasm.assemble(rxp)
        except Exception:                               # noqa: BLE001
            return
        tw = keyerasm.to_list(tw, max(tw) + 1)          # {address: word} to a list
        rw = keyerasm.to_list(rw, max(rw) + 1)
        words = 512 if tx == 0 else 256
        base_rx = 0 if rx != tx else len(tw) + 2
        self.coresel(1 << tx)
        self.load(0, tw)
        self.coresel(1 << rx)
        self.load(base_rx, rw)
        if rx == tx:
            self.wr(R_PC1, [base_rx])
        # the crossbar: the pair to the transmitter; Manchester and MISO into ui[3 + k]
        own = [1] * 14
        own[P] = own[N] = 1 << tx
        self.wr(R_OWN, own)
        q = r.randrange(2, 8)
        if (mode == 2 and rx == 0) or mode == 3:
            src = P if mode == 2 else (N if r.random() < 0.7 else r.randrange(16))
            pas = [0] * 14
            pas[6 + q] = 0x80 | src                     # PASS byte i = 6 + q is uo[q] (pin 16 + q)
            self.wr(R_PASS, pas)
            lp = [0] * 5
            lp[k] = 0x80 | q
            self.wr(R_LOOP, lp)
        elif r.random() < 0.5:
            self.wr(R_PASS, [0] * 14)
            self.wr(R_LOOP, [0] * 5)
        # capture and replay group 7 on tile 0
        if 0 in (tx, rx) and r.random() < 0.4:
            self.coresel(1)
            self.wr(R_CR_CTRL, [0x0A])
            if rx == 0 and r.random() < 0.7:
                self.wr(R_CAP_CFG, [7, r.randrange(256)])
                self.wr(R_CAP_BUF, [0x40, r.randrange(1, 64), 1])
                self.wr(R_CR_CTRL, [1])
            if tx == 0 and r.random() < 0.7:
                ents = [(r.random() < 0.3) << 8 | r.randrange(256) for _ in range(r.randrange(1, 24))]
                self.wr(R_IMEM_ADDR, [0xC0, 1])
                data = []
                for e in ents:
                    data += [e & 0xFF, e >> 8]
                self.wr(R_IMEM_DATA, data)
                self.wr(R_REP_CFG, [7])
                self.wr(R_REP_BUF, [0xC0, len(ents), 1] if r.random() < 0.8 else [0xC0, 0, 1])
        both = (1 << tx) | (1 << rx)
        self.coresel(both)
        self.wr(R_CTRL, [3 if rx == tx else 1])
        if 0 in (tx, rx) and r.random() < 0.3:
            self.coresel(1)
            self.wr(R_CR_CTRL, [4])                     # replay START
        self.gap(r.randrange(500, 30000))
        self.coresel(1 << rx)
        self.rd(R_OUTBOX0, r.randrange(1, 17))
        if r.random() < 0.5:
            self.rd(R_OUTBOX1, r.randrange(1, 17))

    def _asm_load(self, src, base=0):
        w, _, _ = keyerasm.assemble(src)
        lo, hi = min(w), max(w)
        self.load(lo, [w.get(a, 0) for a in range(lo, hi + 1)])

    def stopstart_scenario(self):
        """Thread 0 STOPs and STARTs thread 1 while thread 1 sits in DELAY
        and toggles a pin (9: STOP clears DELAY; START resumes at PC):
        found by the mutant run (Q-008 item 4: core-c5d1de32 missed)."""
        r = self.rng
        t = r.choice([0, 1, 2])
        self.coresel(1 << t)
        pin = r.choice([18, 19, 20, 21])
        src = ["    .org 0"]
        for _ in range(r.randrange(1, 5)):
            src += ["    delay %d" % r.randrange(0, 40), "    stop" if r.random() < 0.8 else "    nop",
                    "    delay %d" % r.randrange(0, 40), "    start"]
        src += ["    halt", "    .org 0x80", "l1:"]
        src += ["    delay %d" % r.randrange(1, 30), "    set %d" % pin,
                "    delay %d" % r.randrange(0, 6), "    clr %d" % pin, "    jmp l1"]
        self._asm_load("\n".join(src))
        self.wr(R_PC0, [0, 0])
        self.wr(R_PC1, [0x80, 0])
        self.wr(R_CTRL, [3])
        self.gap(r.randrange(200, 2000))
        self.rd(R_STAT, 1)
        self.rd(R_PC1, 2)

    def timer_scenario(self):
        """SETT with small periods, 0 included, then WAITD / SETD edges on a
        pin (11: NOW, DEADLINE): found by the mutant run (core-eb0259aa,
        prescale after SETT with A = 0, missed)."""
        r = self.rng
        t = r.choice([0, 0, 1, 2])
        self.coresel(1 << t)
        pin = r.choice([18, 19, 20, 21])
        src = ["    .org 0"]
        for _ in range(r.randrange(1, 4)):
            src += ["    ldi r0, %d" % r.choice([0, 0, 1, 2, 3, r.randrange(256)]), "    sett r0"]
            for _ in range(r.randrange(1, 5)):
                src += [r.choice(["    waitd %d" % r.randrange(0, 8), "    setd %d" % r.randrange(0, 8)]),
                        "    set %d" % pin, "    waitd %d" % r.randrange(0, 4), "    clr %d" % pin]
        src += ["    halt"]
        self._asm_load("\n".join(src))
        self.wr(R_PC0, [0, 0])
        self.wr(R_CTRL, [1])
        self.gap(r.randrange(100, 1500))

    def replay_scenario(self):
        """Replay in every group, 0 to 5, with random masks, on a tile that
        owns every output (14.5 to 14.7, 18): found by the mutant run
        (pins-bae6017d, group 4's uo mask, missed)."""
        r = self.rng
        t = r.choice([0, 0, 1, 2])
        words = 512 if t == 0 else 256
        self.coresel(1 << t)
        self.wr(R_CR_CTRL, [0x0A])
        self.wr(R_OWN, [1 << t] * 14)
        base = r.randrange(words - 32)
        ents = [(r.random() < 0.1) << 8 | r.randrange(1, 16) << 4 | r.randrange(16)
                for _ in range(r.randrange(1, 24))]
        self.wr(R_IMEM_ADDR, [base & 0xFF, base >> 8])
        data = []
        for e in ents:
            data += [e & 0xFF, e >> 8]
        self.wr(R_IMEM_DATA, data)
        group = r.choice([0, 1, 2, 3, 4, 4, 5, 5, r.randrange(8)])
        self.wr(R_REP_CFG, [group | r.randrange(16) << 4])
        self.wr(R_REP_BUF, [base & 0xFF, len(ents), base >> 8])
        if r.random() < 0.5:
            self.wr(R_PINMODE, [r.randrange(256)])
        self.wr(R_CR_CTRL, [0x04])
        self.gap(r.randrange(50, 800))
        self.rd(R_CR_CTRL, 1)
        self.rd(R_CR_COUNT, 3)

    def step(self):
        r = self.rng
        k = r.random() * 100
        if k < 3 and self.ser_weight:
            self.ser_scenario()
            return
        if 97 <= k < 98:
            self.stopstart_scenario()
            return
        if 98 <= k < 99:
            self.timer_scenario()
            return
        if 99 <= k:
            self.replay_scenario()
            return
        if k < 8:
            self.coresel(r.choice([1, 2, 4, 3, 5, 6, 7, 0, r.randrange(256)]))
        elif k < 13:
            self.program_tiles()
        elif k < 21:
            self.wr(R_CTRL, [r.choice([1, 2, 3, 3, 3, 0, r.randrange(16)])] +
                    ([r.randrange(256)] if r.random() < 0.1 else []))
        elif k < 24:
            t = r.randrange(2)
            pc = r.randrange(512)
            self.wr(R_PC0 + t, [pc & 0xFF, pc >> 8][:r.choice([1, 2, 2])])
        elif k < 31:
            self.wr(r.choice([R_INBOX0, R_INBOX1]), [r.randrange(256) for _ in range(r.randrange(1, 18))])
        elif k < 38:
            self.rd(r.choice([R_OUTBOX0, R_OUTBOX1]), r.randrange(1, 18))
        elif k < 50:
            # rarely past data byte 255 (10.2 "any number of data bytes"; H2)
            self.rd(r.choice(READ_REGS), r.randrange(256, 300) if r.random() < 0.02 else
                    r.choice([1, 1, 2, 2, 3, 4, r.randrange(1, 20)]))
        elif k < 53:
            self.wr(R_PINMODE, [r.randrange(256) if r.random() < 0.5 else r.choice([0, 0xFF, 0x0F])])
        elif k < 55:
            self.wr(R_IRQEN, [r.randrange(256)])
        elif k < 57:
            self.wr(R_FIFOCLR, [r.randrange(16)])
        elif k < 63:
            # capture / replay configuration; usually with the engines stopped first
            if r.random() < 0.85:
                self.wr(R_CR_CTRL, [0x0A])            # DISARM, replay STOP
            reg = r.choice([R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF])
            n = {R_CAP_CFG: 2, R_CAP_BUF: r.choice([2, 3]), R_REP_CFG: 1, R_REP_BUF: r.choice([2, 3])}[reg]
            words = 512 if self.sel & 1 else 256
            if reg in (R_CAP_BUF, R_REP_BUF):
                base, ln = r.randrange(words), r.choice([r.randrange(1, 16), r.randrange(words), 0])
                data = [base & 0xFF, ln & 0xFF, (base >> 8) | ((ln >> 8) << 1)][:n]
            else:
                data = [r.randrange(256) for _ in range(n)]
            self.wr(reg, data)
        elif k < 68:
            self.wr(R_CR_CTRL, [r.choice([1, 4, 5, 2, 8, 0x0A, r.randrange(256)])])
        elif k < 73:
            self.wr(R_OWN, self.own_bytes())
        elif k < 77:
            self.wr(R_PASS, self.pass_bytes())
        elif k < 81:
            self.wr(R_LOOP, self.loop_bytes())
        elif k < 82:
            reg = r.randrange(128)
            if reg in (R_IMEM_DATA,):
                self.stop_all()
            if r.random() < 0.5:
                self.wr(reg, [r.randrange(256) for _ in range(r.randrange(0, 6))])
            else:
                self.rd(reg, r.randrange(0, 6))
        elif k < 84:
            # read program memory back (threads stopped first, 10.4)
            self.stop_all()
            base = r.randrange(512)
            self.wr(R_IMEM_ADDR, [base & 0xFF, base >> 8])
            self.rd(R_IMEM_DATA, r.choice([2, 4, r.randrange(1, 40)]) if r.random() < 0.95 else
                    r.randrange(256, 700))
        elif k < 84.3:
            self.reset(r.randrange(3, 12))
            self.sel = 1
        elif k < 84.4:
            self.reset(r.choice([1, 2]))             # 3.1 states no minimum length
            self.sel = 1
        elif k < 84.5:
            # outside 10.1's rules: nothing is compared until a hard reset
            # and every memory word rewritten (reset must recover the chip
            # from whatever state the garbage left it in)
            self.ev.append(["a", r.randrange(20, 3000), r.randrange(1 << 30)])
            self.t += self.ev[-1][1]
            self.reset(r.randrange(3, 12))
            self.sel = 1
            self.init_memories()
        elif k < 85:
            self.half = r.choice([4, 4, 4, 5, 6, 7, 8, 12])
        else:
            self.gap(r.choice([4, 10, 50, r.randrange(4, 400), r.randrange(4, 4000)]))

    def build(self):
        r = self.rng
        self.reset(r.randrange(3, 8))
        xinit = None
        if self.gl:
            self.init_memories()                   # Icarus starts the SRAM models at X
        elif r.random() < 0.5:
            xinit = r.randrange(1, 1 << 30)
            self.init_memories()
        prefix = len(self.ev)
        if self.gl:
            xinit = "gl"
        while self.t < self.target:
            self.step()
        noise = gen_noise(r, self.t)
        return {"seed": self.seed, "xinit": xinit, "prefix": prefix, "events": self.ev, "noise": noise}


def gen_noise(rng, length):
    """Level changes of ui[7:3] and of the outside of the uio pads."""
    out = []
    c = 0
    ui, uio = 0, 0xFF
    out.append([0, ui, uio])
    while c < length:
        mode = rng.random()
        seg = rng.randrange(100, 20000)
        end = min(length, c + seg)
        if mode < 0.25:
            c = end                                     # quiet
            continue
        if mode < 0.6:
            step = (5, 500)
        else:
            step = (1, 6)
        while c < end:
            c += rng.randrange(*step)
            if rng.random() < 0.5:
                ui = (ui ^ (1 << rng.randrange(3, 8))) & 0xF8
            else:
                uio ^= 1 << rng.randrange(8)
            if rng.random() < 0.05:
                ui, uio = rng.randrange(256) & 0xF8, rng.randrange(256)
            out.append([c, ui, uio])
    return out


# ---------------------------------------------------------------- render

def render(run):
    """Per-cycle stimulus, 3 bytes a cycle: {ena, rst_n}, ui_in, uio_ext."""
    spi = []                       # (flags, sck/mosi/csn bits) per cycle
    IDLE = 0x04

    def put(flags, bits, n):
        spi.extend([(flags, bits)] * n)

    events = run["events"]
    if not events or events[0][0] != "r":
        events = [["r", 4]] + list(events)          # every run starts from a hard reset
    for e in events:
        if e[0] == "r":
            put(0x2, IDLE, e[1])           # rst_n low, CS_n high
        elif e[0] == "a":
            # garbage on SCK, MOSI and CS_n, any timing; flag bit 2: not compared
            g = random.Random(e[2])
            bits = IDLE
            for _ in range(e[1]):
                if g.random() < 0.3:
                    bits = g.randrange(8)
                spi.append((0x7, bits))
            put(0x7, IDLE, 2)              # CS_n high before the reset that follows
        elif e[0] == "g":
            put(0x3, IDLE, e[1])
        else:
            _, cmd, data, half = e
            put(0x3, 0x00, half)           # CS_n low, SCK low
            for b in [cmd] + list(data):
                for i in range(7, -1, -1):
                    bit = (b >> i) & 1
                    put(0x3, bit << 1, half)
                    put(0x3, 1 | bit << 1, half)
            put(0x3, 0x00, half)           # SCK low before CS_n rises (D-047)
            put(0x3, IDLE, 2 * half)       # CS_n high >= 4 cycles
    put(0x3, IDLE, 8)
    n = len(spi)
    noise = run["noise"]
    stim = bytearray(3 * n)
    j, ui, uio = 0, 0, 0xFF
    for c in range(n):
        while j < len(noise) and noise[j][0] <= c:
            ui, uio = noise[j][1], noise[j][2]
            j += 1
        f, bits = spi[c]
        stim[3 * c] = f
        stim[3 * c + 1] = (ui & 0xF8) | bits
        stim[3 * c + 2] = uio
    return bytes(stim)


def is_gl(harness):
    return harness.endswith(".vvp") or os.path.basename(harness).startswith("gl_")


def run_rtl(stim, xinit, harness, vcd=None):
    if is_gl(harness):
        return run_gl(stim, harness)
    with tempfile.TemporaryDirectory() as d:
        si, so = os.path.join(d, "stim"), os.path.join(d, "out")
        with open(si, "wb") as f:
            f.write(stim)
        args = [harness, si, so]
        if isinstance(xinit, int) and xinit:
            args += ["+verilator+seed+%d" % xinit, "+verilator+rand+reset+2"]
        cov = os.environ.get("QA_COV_DIR")       # a harness built with coverage (build.sh --coverage-...)
        env = None
        if cov:
            env = dict(os.environ, QA_COV_DAT=os.path.join(d, "run.dat"))
        subprocess.run(args, check=True, env=env)
        if cov and os.path.exists(env["QA_COV_DAT"]):
            # fold this run's points into the worker's accumulator (counts
            # do not matter, only whether a point was reached)
            acc = os.path.join(cov, "acc_%d.dat" % os.getpid())
            srcs = [acc, env["QA_COV_DAT"]] if os.path.exists(acc) else [env["QA_COV_DAT"]]
            subprocess.run(["verilator_coverage", "--write", acc + ".new"] + srcs, check=True,
                           stdout=subprocess.DEVNULL)
            os.replace(acc + ".new", acc)
        with open(so, "rb") as f:
            return f.read()


class GLOut(bytes):
    """Pads from the gate-level harness: the bytes, with X bits as 0, and
    `xs`, {cycle: (uo, uio_out, uio_oe) masks of the X bits}."""
    xs = {}


def run_gl(stim, harness):
    """The gate-level netlist under Icarus (test/qa/fuzz/gl_tb.v)."""
    with tempfile.TemporaryDirectory() as d:
        si, so = os.path.join(d, "stim"), os.path.join(d, "out")
        with open(si, "wb") as f:
            f.write(stim)
        subprocess.run(["vvp", "-n", harness, "+stim=" + si, "+out=" + so], check=True,
                       stdout=subprocess.DEVNULL)
        out = bytearray()
        xs = {}
        with open(so) as f:
            for c, line in enumerate(f):
                vals, masks = [], []
                for h in line.split():
                    v = m = 0
                    for ch in h:
                        v <<= 4
                        m <<= 4
                        if ch in "xXzZ":
                            m |= 0xF
                        else:
                            v |= int(ch, 16)
                    vals.append(v)
                    masks.append(m)
                out += bytes(vals)
                if any(masks):
                    xs[c] = tuple(masks)
        r = GLOut(bytes(out))
        r.xs = xs
        return r


# ---------------------------------------------------------------- model side

class _TaintMem(list):
    """A tile's program memory that remembers the words written while the
    run is unspecified. Program memory survives rst_n (3.1), so such a word
    is still unspecified after the reset that ends the stretch; reading it
    (a fetch, a replay fetch, a host IMEM_DATA read) makes the run
    unspecified again (farm run 50953568879, shard 0: capture entries
    recorded from a looped-back unspecified MISO bit, read after the next
    reset). A defined write clears the mark."""

    def __init__(self, words, watch, k):
        super().__init__(words)
        self.w, self.k, self.tainted = watch, k, set()

    def __setitem__(self, i, v):
        w = self.w
        # a host IMEM_DATA write stores the bytes the host sent: defined,
        # unless the host itself is outside 10.1 (an abuse segment)
        host_ok = w.host_writing and not (w.undefined and w.undefined[1].startswith("host outside"))
        if w.undefined is not None and not host_ok:
            self.tainted.add(i)
        else:
            self.tainted.discard(i)
        super().__setitem__(i, v)

    def __getitem__(self, i):
        if self.tainted and i in self.tainted and self.w.undefined is None:
            self.w.note("tile %d reads word %d, written while the run was unspecified (3.1)" % (self.k, i))
        return super().__getitem__(i)


class Watch:
    """Hooks on the model's host interfaces and tiles that note where
    SEMANTICS leaves the result open (module docstring). Installed on one
    KeyerN instance."""

    def __init__(self, m, allow=KNOWN, mask_stale=True):
        self.m = m
        self.allow = set(allow)
        self.mask_stale = mask_stale
        self.undefined = None          # reason, from the cycle it was noted
        self.host_writing = False      # inside a host register write (program memory taint)
        self.miso_mask = [False] * len(m.hosts)
        self.mask_until = 0
        for i, h in enumerate(m.hosts):
            self._wrap_host(i, h)
        for t in m.tiles:
            self._wrap_tile(t)

    def _wrap_host(self, i, h):
        orig_read, orig_start, orig_end = h.read_byte, h.start, h.end
        w = self

        def read_byte(reg, k):
            t = h.tile
            stale = False
            if reg in (R_OUTBOX0, R_OUTBOX1):
                th = t.threads[(reg - R_OUTBOX0) // 2]
                stale = not th.outbox
            elif reg == R_IMEM_DATA and (t.threads[0].running or t.threads[1].running):
                w.note("IMEM_DATA read while tile %d runs" % t.k)
            w.miso_mask[i] = stale and w.mask_stale
            if "h2_sat" in w.allow and k >= 255 and reg != R_IMEM_DATA:
                # H2: the RTL's byte count saturates at 255 (10.4 says modulo)
                w.miso_mask[i] = True
            return orig_read(reg, k)

        def start():
            w.miso_mask[i] = False
            return orig_start()

        def end():
            if w.miso_mask[i]:
                w.mask_until = w.m.cycle + 3
            w.miso_mask[i] = False
            return orig_end()

        h.read_byte, h.start, h.end = read_byte, start, end

        orig_write = h.write_byte

        def write_byte(reg, k, b):
            w.host_writing = True
            try:
                return orig_write(reg, k, b)
            finally:
                w.host_writing = False
        h.write_byte = write_byte

        if "irqen_e3" in self.allow:
            orig_land = h.land

            def land():
                orig_land()
                c = w.m.cycle
                for x in h.sched:
                    if x[0] == c + 1 and x[1] == "w" and x[2] == R_IRQEN and x[3] == 0:
                        h.tile.irq_en = x[4]
            h.land = land

    def _wrap_tile(self, t):
        w = self
        cr = t.cr
        t.imem = _TaintMem(t.imem, w, t.k)

        def guard(name, engine):
            orig = getattr(t, name, None)
            if orig is None:
                return

            def f(*a):
                active = (cr.cap_armed or cr.q_count) if engine == "cap" else cr.rep_active
                if active:
                    w.note("%s on tile %d while the %s engine is active (14)" % (name, t.k, engine))
                return orig(*a)
            setattr(t, name, f)

        for name in ("host_cap_cfg", "host_cap_buf", "host_cap_buf_byte"):
            guard(name, "cap")
        for name in ("host_rep_cfg", "host_rep_buf", "host_rep_buf_byte"):
            guard(name, "rep")

    def note(self, why):
        if self.undefined is None:
            self.undefined = (self.m.cycle, why)

    def miso_masked(self):
        return any(self.miso_mask) or self.m.cycle < self.mask_until


class LoopKeyerN(KN.KeyerN):
    """The model, with the value of a looped MISO bit handed in for the
    cycles where the spec leaves that bit open (compare())."""
    qa_miso = None

    def _looped_ui(self, ui, uo):
        b = self.qa_miso
        return super()._looped_ui(ui, uo if b is None else lambda: (uo() & 0xFE) | b)


def compare(run, out, stim, stop_at_first=True, trace=None):
    """Step the model on the stimulus and compare its pads with the RTL's.
    Returns a dict: cycles, compared, masked, undefined, divergence (or None)."""
    m = LoopKeyerN(n=NCORES, mem512=MEM512, tile_hosts=True)
    w = Watch(m, run.get("allow", KNOWN), run.get("mask_stale", True))
    n = len(stim) // 3
    res = {"cycles": n, "compared": 0, "masked_miso": 0, "undefined": 0, "resets": 0,
           "undefined_why": [], "divergence": None}
    in_reset = True
    seg_start = 0
    for c in range(n):
        f, ui, ext = stim[3 * c], stim[3 * c + 1], stim[3 * c + 2]
        if f & 4 and f & 1:
            w.note("host outside 10.1 (abuse segment)")
        if not f & 1:
            in_reset = True
            continue
        if in_reset:
            m.reset()
            in_reset = False
            res["resets"] += 1
            seg_start = c
            if w.undefined is not None:
                res["undefined_why"].append(w.undefined[1])
            w.undefined = None
            w.miso_mask = [False] * len(m.hosts)
            w.mask_until = 0
        exp = m._last_pads
        got = (out[3 * c], out[3 * c + 1], out[3 * c + 2])
        # An unspecified MISO bit looped back into the tiles (LOOP q = 0,
        # 18.3): the model's tiles get the RTL's bit, so both sides run on
        # the same input and the comparison goes on. Until 2026-12-28 the run
        # was written off as undefined to the next reset instead (farm run
        # 50953568879); a word only the RTL had written from that bit then
        # outlived the reset and was read back as a false divergence (farm
        # run 52148559429). A gate-level X has no value to hand over, so
        # there the cycles stay undefined.
        m.qa_miso = None
        if w.miso_masked() and isinstance(got[0], int) and (exp[0] ^ got[0]) & 1 and \
                any(l & KN.LOOP_EN and (l & KN.LOOP_Q) == 0 for l in m.fe.loop):
            if getattr(out, "xs", {}).get(c, (0,))[0] & 1:
                if w.undefined is None:
                    w.note("an unspecified MISO bit looped back into the tiles (LOOP q = 0, 18.3)")
            else:
                m.qa_miso = got[0] & 1
                res["looped_miso"] = res.get("looped_miso", 0) + 1
        if w.undefined is not None:
            res["undefined"] += 1
        else:
            mask = 0xFE if w.miso_masked() else 0xFF
            if mask != 0xFF:
                res["masked_miso"] += 1
            xm = getattr(out, "xs", {}).get(c)
            if xm is not None and (xm[0] & mask or xm[1] or xm[2]):
                got = tuple("X%02X" % x if x else got[i] for i, x in enumerate(xm))
            if (exp[0] & mask, exp[1], exp[2]) != (got[0] & mask if isinstance(got[0], int) else got[0],
                                                   got[1], got[2]):
                d = {"cycle": c, "chip_cycle": c - seg_start,
                     "model": ["%02X" % x for x in exp],
                     "rtl": [x if isinstance(x, str) else "%02X" % x for x in got],
                     "pads": ["uo_out", "uio_out", "uio_oe"]}
                res["divergence"] = d
                if stop_at_first:
                    return res
            res["compared"] += 1
        if trace is not None:
            trace.append((c, c - seg_start, ui, ext, exp, got))
        m.ext_ui = ui
        m.ext_uio = ext
        m.step()
    if w.undefined is not None:
        res["undefined_why"].append(w.undefined[1])
    return res


def check(run, harness, stop_at_first=True):
    stim = render(run)
    out = run_rtl(stim, run.get("xinit"), harness)
    return compare(run, out, stim, stop_at_first)


# ---------------------------------------------------------------- minimise

def _diverges(run, harness):
    try:
        return check(run, harness)["divergence"] is not None
    except subprocess.CalledProcessError:
        return False


def _truncate(run, harness):
    """Drop host events after the divergence and noise after it."""
    res = check(run, harness)
    d = res["divergence"]
    if d is None:
        return run
    c = d["cycle"]
    stim_len = 0
    keep = []
    for e in run["events"]:
        keep.append(e)
        stim_len += len(render({"events": [e], "noise": [[0, 0, 0xFF]]})) // 3 - 8
        if stim_len > c + 50:
            break
    new = dict(run, events=keep, noise=[x for x in run["noise"] if x[0] <= c + 50])
    return new if _diverges(new, harness) else run


def ddmin(items, test, budget_s):
    """Zeller's ddmin on a list; test(list) -> True if it still fails."""
    t0 = time.time()
    n = 2
    while len(items) >= 2 and time.time() - t0 < budget_s:
        chunk = max(1, len(items) // n)
        reduced = False
        for i in range(0, len(items), chunk):
            cand = items[:i] + items[i + chunk:]
            if cand and test(cand):
                items = cand
                n = max(n - 1, 2)
                reduced = True
                break
            if time.time() - t0 > budget_s:
                break
        if not reduced:
            if n >= len(items):
                break
            n = min(len(items), 2 * n)
    return items


def minimise(run, harness, budget_s=1800):
    t0 = time.time()
    run = _truncate(run, harness)
    # noise first: none at all, or a reduced list
    quiet = dict(run, noise=[[0, 0, 0xFF]])
    if _diverges(quiet, harness):
        run = quiet
    else:
        nz = ddmin(run["noise"][1:], lambda L: _diverges(dict(run, noise=run["noise"][:1] + L), harness),
                   budget_s / 4)
        run = dict(run, noise=run["noise"][:1] + nz)
    if isinstance(run.get("xinit"), int):
        cand = dict(run, xinit=None)
        if _diverges(cand, harness):
            run = cand
    # the reset and memory initialisation of a random-state run stay
    pre = run.get("prefix", 0) if run.get("xinit") else 0
    head = run["events"][:pre]
    left = budget_s - (time.time() - t0)
    ev = ddmin(run["events"][pre:], lambda L: _diverges(dict(run, events=head + L), harness),
               max(60, left * 0.7))
    run = dict(run, events=head + ev, prefix=pre)
    # shorter gaps
    for i, e in enumerate(run["events"]):
        if e[0] == "g" and e[1] > 4:
            for v in (4, e[1] // 4, e[1] // 2):
                cand = [list(x) for x in run["events"]]
                cand[i][1] = max(4, v)
                if _diverges(dict(run, events=cand), harness):
                    run = dict(run, events=cand)
                    break
    run = _truncate(run, harness)
    return run


def describe(run):
    """A readable listing of a run's host events."""
    names = {v: k for k, v in globals().items() if k.startswith("R_") and isinstance(v, int)}
    lines = []
    for e in run["events"]:
        if e[0] == "r":
            lines.append("reset %d cycles" % e[1])
        elif e[0] == "g":
            lines.append("idle %d" % e[1])
        else:
            _, cmd, data, half = e
            reg = cmd & 0x7F
            lines.append("%s %s [%s] (half %d)" % ("write" if cmd & 0x80 else "read ",
                                                  names.get(reg, "0x%02X" % reg),
                                                  " ".join("%02X" % b for b in data), half))
    return lines


# ---------------------------------------------------------------- shards

def _worker(args):
    seed, budget, out, harness, wid, cycles = args
    t_end = time.time() + budget
    log = open(os.path.join(out, "w%d.jsonl" % wid), "a")
    i = 0
    stop = os.path.join(out, "YIELD")
    while time.time() < t_end and not os.path.exists(stop):
        rs = seed * 1_000_000 + wid * 100_000 + i
        rng = random.Random(rs)
        run = Gen(rs, rng.choice([cycles // 4, cycles // 2, cycles]), gl=is_gl(harness)).build()
        t0 = time.time()
        try:
            res = check(run, harness)
        except Exception as e:      # noqa: BLE001 - a crash is a finding too
            res = {"cycles": 0, "compared": 0, "error": repr(e)}
        res["run_seed"] = rs
        res["secs"] = round(time.time() - t0, 1)
        if res.get("divergence") or res.get("error"):
            path = os.path.join(out, "div_%d.json" % rs)
            with open(path, "w") as f:
                json.dump(run, f)
            if res.get("divergence") and time.time() < t_end - 600:
                try:
                    mn = minimise(run, harness, budget_s=min(1800, t_end - time.time() - 300))
                    mres = check(mn, harness)
                    mn["divergence"] = mres["divergence"]
                    mn["listing"] = describe(mn)
                    with open(os.path.join(out, "min_%d.json" % rs), "w") as f:
                        json.dump(mn, f, indent=1)
                    res["minimised_events"] = len(mn["events"])
                except Exception as e:  # noqa: BLE001
                    res["minimise_error"] = repr(e)
        log.write(json.dumps(res) + "\n")
        log.flush()
        i += 1
    log.close()


def _yield_watch(cmd, every, out):
    """Write out/YIELD (the workers stop before their next run) once `cmd`
    exits 0: another session's run is waiting for runners (QA_LOG Q-008)."""
    import threading

    def loop():
        while not os.path.exists(os.path.join(out, "YIELD")):
            time.sleep(every)
            if subprocess.call(cmd, shell=True) == 0:
                with open(os.path.join(out, "YIELD"), "w") as f:
                    f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
    threading.Thread(target=loop, daemon=True).start()


def shard(a):
    os.makedirs(a.out, exist_ok=True)
    if a.yield_cmd:
        _yield_watch(a.yield_cmd, a.yield_every, a.out)
    jobs = [(a.seed, a.budget, a.out, a.harness, w, a.cycles) for w in range(a.j)]
    with mp.Pool(a.j) as p:
        p.map(_worker, jobs)
    summarise(a.out, a.seed)


def summarise(out, seed):
    """summary.json from the workers' w*.jsonl (also for a shard cut short:
    each finished run is one line)."""
    import glob as _glob
    tot = {"seed": seed, "runs": 0, "cycles": 0, "compared": 0, "masked_miso": 0, "undefined": 0,
           "divergences": 0, "errors": 0, "undefined_why": {}}
    for fn in sorted(_glob.glob(os.path.join(out, "w*.jsonl"))):
        with open(fn) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:                  # a line cut by the cancel
                    continue
                tot["runs"] += 1
                for k in ("cycles", "compared", "masked_miso", "undefined"):
                    tot[k] += r.get(k, 0)
                tot["divergences"] += 1 if r.get("divergence") else 0
                tot["errors"] += 1 if r.get("error") else 0
                for why in r.get("undefined_why", []):
                    key = why.split(" on tile")[0].split(" while")[0]
                    tot["undefined_why"][key] = tot["undefined_why"].get(key, 0) + 1
    y = os.path.join(out, "YIELD")
    if os.path.exists(y):
        with open(y) as f:
            tot["yielded_at"] = f.read().strip()
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(tot, f, indent=1)
    print(json.dumps(tot, indent=1))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shard")
    s.add_argument("--seed", type=int, required=True)
    s.add_argument("--budget", type=float, default=600)
    s.add_argument("--out", required=True)
    s.add_argument("-j", type=int, default=os.cpu_count() or 1)
    s.add_argument("--cycles", type=int, default=400_000)
    s.add_argument("--harness", default=DEFAULT_HARNESS)
    s.add_argument("--yield-cmd", help="shell command checked every --yield-every s; exit 0 stops the shard")
    s.add_argument("--yield-every", type=float, default=300)
    r = sub.add_parser("replay")
    r.add_argument("file")
    r.add_argument("--harness", default=DEFAULT_HARNESS)
    r.add_argument("--context", type=int, default=0, help="print this many cycles before the divergence")
    sm = sub.add_parser("summarise", help="summary.json from a shard directory's w*.jsonl")
    sm.add_argument("out")
    sm.add_argument("--seed", type=int, default=0)
    mn = sub.add_parser("minimise")
    mn.add_argument("file")
    mn.add_argument("--out", required=True)
    mn.add_argument("--budget", type=float, default=1800)
    mn.add_argument("--harness", default=DEFAULT_HARNESS)
    o = sub.add_parser("one")
    o.add_argument("--seed", type=int, required=True)
    o.add_argument("--cycles", type=int, default=100_000)
    o.add_argument("--harness", default=DEFAULT_HARNESS)
    a = p.parse_args()
    if a.cmd == "shard":
        shard(a)
    elif a.cmd == "summarise":
        summarise(a.out, a.seed)
    elif a.cmd == "one":
        run = Gen(a.seed, a.cycles, gl=is_gl(a.harness)).build()
        t0 = time.time()
        res = check(run, a.harness)
        res["secs"] = round(time.time() - t0, 2)
        print(json.dumps(res, indent=1))
        sys.exit(1 if res["divergence"] else 0)
    elif a.cmd == "minimise":
        with open(a.file) as f:
            run = json.load(f)
        mnr = minimise(run, a.harness, a.budget)
        mnr["divergence"] = check(mnr, a.harness)["divergence"]
        mnr["listing"] = describe(mnr)
        with open(a.out, "w") as f:
            json.dump(mnr, f, indent=1)
        print("\n".join(mnr["listing"]))
        print(mnr["divergence"])
    elif a.cmd == "replay":
        with open(a.file) as f:
            run = json.load(f)
        stim = render(run)
        out = run_rtl(stim, run.get("xinit"), a.harness)
        tr = [] if a.context else None
        res = compare(run, out, stim, trace=tr)
        if tr:
            for c, cc, ui, ext, exp, got in tr[-a.context:]:
                print("%7d chip %7d ui %02X ext %02X model %s rtl %s%s" % (
                    c, cc, ui, ext, " ".join("%02X" % x for x in exp), " ".join("%02X" % x for x in got),
                    "" if exp == got else "  <-"))
        print(json.dumps(res, indent=1))
        sys.exit(1 if res["divergence"] else 0)


if __name__ == "__main__":
    main()
