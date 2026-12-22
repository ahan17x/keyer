#!/usr/bin/env python3
"""Keyer-N golden model: N tiles, the host front end and the pin crossbar.

Written from docs/SEMANTICS.md sections 16 and 18 (version 0.8; the tile
host interface of 10.3 and 10.4 as 0.7 widens it, D-072) and DECISIONS
D-062, D-070, D-071 and D-073 alone, independently of the RTL in src/
(DECISIONS D-012). The 0.6.1 front end (section 16 only) is kept,
unchanged, in tools/legacy/keyersim_n_v061_xbar2.py, for the tests of 18.4
and 18.5.

Program memory per tile (section 19, version 0.10, D-083, D-085): KeyerN
takes `mem512`, one bit per tile, as the top's `MEM512` parameter (default
every bit 1). Tile k with bit k = 1 is the 512-word tile below (`Tile`,
`TileHost`); with bit k = 0 it is keyer-s0's 256-word tile
(keyersim_s0.Tile256 and keyersim_s0.TileHost256: the 0.6.1 models of
tools/legacy/, loaded with ISA version 3 and Q17's two-byte writes). The
front end and the crossbar do not depend on it (section 19). Every tile has
`mem_words` (512 or 256), which also says which host_* API it has (the
0.6.1 tile has no byte-level methods; keyersim_s0's docstring).

Sections 1 to 15 describe one tile; each 512-word tile here is an instance of the
single-tile model `keyersim.Machine`, unchanged (a 256-word tile, of keyer-s0's
`Machine`, above). This file adds what section 16 adds and
nothing in keyersim.py changes, so the single-tile model and every test of
it are untouched (that is why Keyer-N lives in its own file).

One call to KeyerN.step() is one clock cycle c for the whole chip:

  1. Pads during c (16.3, 18.2), all combinational from registered state
     and the external levels: the crossbar's uio and uo drive from the
     tiles' drive state, `own`, `pass` and the crossbar's own synchroniser
     `xs` (18.1, pad(c - 2) of pins 0-15); uo[0] = the front end's MISO OR
     every tile's MISO; uo[1] = OR of the tiles' IRQs. The uio pad level is
     the crossbar's drive where its OE is set and `ext_uio` elsewhere (5.1).
  2. Tile inputs (16.1, 18.3): every tile gets that uio pad level and
     `ext_ui` with ui[2] replaced by cs_k = CS_n | ~sel[k] and, for each
     enabled `loop[j]`, ui[3 + j] replaced by the crossbar's uo[q] of step 1.
  3. The host ports act on what their synchronisers show during c (10.1,
     10.2): read bytes are sampled from the state during c, write effects
     asserted during c are noted.
  4. Every tile steps (keyersim.Machine.step()).
  5. The host effects asserted during c land at its end (after the tiles'
     commit, as keyersim's host_* calls do), the front end's `own`, `pass`,
     `loop` and `sel` updates included, and the synchronisers shift (`xs`
     takes the pads of step 1, pins 0-15: the uio pad levels and the ui
     pads, never a looped-back value).

No combinational loop (18.3 with 18.2). A tile's ui[3 + j] may be the
crossbar's uo[q] of the same cycle, and uo[q] may be a pass-through, but
uo[q] is a function of registered state only (the tiles' drive registers,
the MISO flops, the IRQ conditions, `own`, `pass` and `xs`), and `xs`
samples the pads, not what LOOP hands the tiles (18.1). So a pass-through
uo[q] whose source is ui[3 + j], looped back to ui[3 + j], gives the tiles
the outside pad of two cycles earlier; there is no path from a tile input
to a pad or to another tile input without at least two flops.

Host interface. keyersim.Machine has no SPI decoder: the cocotb lockstep
harness mirrors the RTL host interface's pulses into it (SEMANTICS 13). The
front end of 16.2 is new and is modelled here at the pin level, from the
SCK, MOSI and CS_n bits of `ext_ui`. For runs without the RTL (pytest, the
`ModelTransport` below) each tile also gets a pin-level model of its own
host interface, `TileHost`, written from sections 10.1 to 10.4, that turns
the bit stream it sees (with cs_k) into the same host_* calls. Pass
tile_hosts=False to leave the tiles' host effects to the caller (the
lockstep harness, which reads them from the RTL per tile, sets
`tiles[k].host_port_busy` and calls `tiles[k].host_*` between steps, exactly
as for one tile); the tiles' MISO then counts as `tile_miso` in uo[0]
(0 unless the caller sets it before the step, from the RTL), which LOOP
with q = 0 hands to the tiles.

Where TileHost goes beyond what section 10 pins down, it says so in its
docstring; nothing in the front end does.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
from keyersim import IMEM_WORDS, M8, Machine  # noqa: E402

FE_VERSION = 2                 # MCID byte 1, the front-end version (16.2: 2 from 0.8)

# front-end registers (16.2, 18)
R_CORESEL, R_IRQSRC, R_OWN, R_MCID = 0x70, 0x71, 0x72, 0x73
R_PASS, R_LOOP = 0x74, 0x75
FE_REGS = (R_CORESEL, R_IRQSRC, R_OWN, R_MCID, R_PASS, R_LOOP)
OWN_BYTES = 14
PASS_BYTES = 14                # PASS data byte i: pass[pin(i)], 16.2's order (18)
LOOP_BYTES = 5                 # LOOP data byte j: loop[j], input pin 11 + j = ui[3 + j] (18.3)
PASS_EN, PASS_XOR, PASS_SRC = 0x80, 0x40, 0x0F    # pass[P] bit 7, bit 6, bits 3:0 (18.2)
LOOP_EN, LOOP_Q = 0x80, 0x07                      # loop[j] bit 7, bits 2:0 (18.3)

# tile registers (docs/isa.md section 6, SEMANTICS 10.3, 10.4)
R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_IMEM_DATA = 0x00, 0x01, 0x02, 0x03, 0x04, 0x05
R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1, R_LEVELS, R_PINMODE = 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B
R_IRQEN, R_PINS, R_FIFOCLR, R_ID, R_PINOUT = 0x0C, 0x0D, 0x0E, 0x0F, 0x10
R_CR_CTRL, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT = 0x11, 0x12, 0x13, 0x14, 0x15, 0x16
ID_BYTE = 0x4B


def own_pin(i):
    """pin(i) of 16.2: OWN data byte i names firmware pin i (uio[i]) for
    i = 0..7 and 10 + i (uo[i - 6]) for i = 8..13."""
    return i if i < 8 else 10 + i


OWN_PINS = tuple(own_pin(i) for i in range(OWN_BYTES))


# ---------------------------------------------------------------- tiles

class Tile(Machine):
    """One tile: the single-tile model with its uio input taken from the
    chip's pads (16.1) instead of from its own drive. KeyerN sets `pad_uio`
    (the uio pad level during the coming cycle) and `ext_ui` (with cs_k in
    bit 2) before every step. Pins 16-23 still read the tile's own drive,
    as in Machine (5.2, 16.1)."""

    mem_words = IMEM_WORDS     # 512 (section 19); keyersim_s0.Tile256 has 256

    def __init__(self, k, trace=False):
        self.k = k
        self.pad_uio = None
        Machine.__init__(self, trace=trace)

    def pad(self):
        if self.pad_uio is None:
            return Machine.pad(self)
        return (self.pad_uio & M8) | ((self.ext_ui & M8) << 8) | ((self.uo_out & 0xFC) << 16)

    def level(self):
        """level(c) for the coming cycle, all 24 pins (5.2): pins 0-15 are
        the pads of two cycles earlier, pins 18-23 the tile's own drive."""
        return (self._pad2 & 0xFFFF) | ((self.uo_out & 0xFC) << 16)


# ---------------------------------------------------------------- SPI timing (10.1, 10.2)

_IDLE = (0, 0, 1)              # (SCK, MOSI, CS_n) of a parked bus


class SpiPort:
    """The pin-level timing every host interface shares (10.1, 10.2):
    SCK, MOSI and CS_n pass two flops, so an edge on the pad in cycle e is
    acted on in cycle e + 2; a written byte's effect is asserted during
    e + 4 (e = the eighth rising SCK edge of the byte) and lands at its end
    (a tile's IRQEN at the end of e + 3 instead: IrqenAtByteEnd, 10.3);
    read byte k is sampled from the state during the cycle that acts on the
    first falling SCK edge after the last rising edge of the previous byte,
    and MISO carries its MSB from the following cycle, shifting one bit per
    acted falling edge. MISO is 0 after reset, between transactions,
    during the command byte and during writes; in a read it carries data up
    to and including the cycle that acts on CS_n high (pad rise + 2), still
    showing the bit the last acted falling edge put there, and is 0 from
    the cycle after (10.1, DECISIONS D-070): MISO is the register `miso_q`,
    cleared at the end of the acting cycle, with no gate on CS_n.

    Subclasses provide read_byte(reg, k) (sampled before the tiles step),
    pre_write(reg, k, byte) (before the tiles step, in the cycle the effect
    is asserted), write_byte(reg, k, byte) and read_done(reg, k) (after the
    tiles step: the effect lands at the end of the cycle), and end() (at
    the end of the cycle that acts on CS_n high)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.hist = [_IDLE, _IDLE, _IDLE]  # the pads in cycles c-1, c-2, c-3
        self.in_txn = False
        self.nbits = 0
        self.shreg = 0
        self.nbyte = -1                    # -1: the command byte is next
        self.cmd = None
        self.byte_done = False             # a byte ended; the next falling edge samples
        self.rd_k = 0
        self.tx = 0
        self.tx_i = 0
        self.miso_q = 0
        self.sched = []                    # (cycle, kind, reg, k, byte): effects asserted in cycle
        self._due = []
        self._end = False
        self._miso_next = 0

    def miso(self):
        """MISO during the coming cycle: the registered bit (10.1, D-070).
        In the cycle that acts on CS_n high it is still the last read bit;
        act() clears it at the end of that cycle, so it is 0 from the next
        one, and nothing sets it again until a read data byte is sampled."""
        return self.miso_q

    @property
    def is_read(self):
        return self.cmd is not None and not (self.cmd & 0x80)

    def act(self, c):
        """Cycle c, before the tiles step."""
        s, p = self.hist[1], self.hist[2]          # pad(c - 2), pad(c - 3)
        self._due = [x for x in self.sched if x[0] == c]
        self.sched = [x for x in self.sched if x[0] != c]
        self._end = False
        nxt = self.miso_q
        if p[2] and not s[2]:                       # CS_n falls: a transaction starts
            self.in_txn = True
            self.nbits = self.shreg = 0
            self.nbyte = -1
            self.cmd = None
            self.byte_done = False
            self.rd_k = 0
            nxt = 0
            self.start()
        elif s[2] and not p[2]:                     # CS_n rises: it ends
            self.in_txn = False
            self._end = True
            nxt = 0
        elif self.in_txn and not s[2]:
            if s[0] and not p[0]:                   # SCK rises: shift in
                self.shreg = ((self.shreg << 1) | s[1]) & M8
                self.nbits += 1
                if self.nbits == 8:
                    self.nbits = 0
                    b = self.shreg
                    if self.nbyte < 0:
                        self.cmd = b
                    else:
                        reg = self.cmd & 0x7F
                        kind = "w" if self.cmd & 0x80 else "r"
                        self.sched.append((c + 2, kind, reg, self.nbyte, b))
                    self.nbyte += 1
                    self.byte_done = True
            elif p[0] and not s[0]:                 # SCK falls: MISO
                if self.byte_done:
                    self.byte_done = False
                    if self.is_read:
                        self.tx = self.read_byte(self.cmd & 0x7F, self.rd_k) & M8
                        self.rd_k += 1
                        self.tx_i = 7
                        nxt = (self.tx >> 7) & 1
                    else:
                        nxt = 0
                elif self.is_read and self.rd_k and self.tx_i:
                    self.tx_i -= 1
                    nxt = (self.tx >> self.tx_i) & 1
        self._miso_next = nxt
        for _, kind, reg, k, b in self._due:
            if kind == "w":
                self.pre_write(reg, k, b)

    def land(self):
        """End of cycle c, after the tiles step."""
        for _, kind, reg, k, b in self._due:
            if kind == "w":
                self.write_byte(reg, k, b)
            else:
                self.read_done(reg, k)
        if self._end:
            self.end()
        self.miso_q = self._miso_next
        self._due = []

    def shift(self, pins):
        """The synchroniser takes this cycle's pads (SCK, MOSI, CS_n)."""
        self.hist = [pins, self.hist[0], self.hist[1]]

    # hooks
    def start(self):
        pass

    def end(self):
        pass

    def read_byte(self, reg, k):
        return 0

    def pre_write(self, reg, k, byte):
        pass

    def write_byte(self, reg, k, byte):
        pass

    def read_done(self, reg, k):
        pass


class FrontEnd(SpiPort):
    """The host front end of 16.2 and 18: CORESEL, IRQSRC, OWN, MCID, PASS
    and LOOP. `pass_` has 24 entries by firmware pin (only OWN's 14 pins
    are written), `loop` 5; every bit is stored as written (18)."""

    def __init__(self, chip):
        self.chip = chip
        SpiPort.__init__(self)

    def reset(self):
        SpiPort.reset(self)
        self.sel = 1                                  # tile 0 only
        self.own = [1 if p in OWN_PINS else 0 for p in range(24)]   # tile 0 owns every output
        self.held = None                              # CORESEL value waiting for CS_n high
        self.pass_ = [0] * 24                         # 18: reset 0, section 16's crossbar
        self.loop = [0] * LOOP_BYTES

    @property
    def mask(self):
        return (1 << self.chip.n) - 1

    def start(self):
        self.held = None

    def end(self):
        if self.held is not None:
            self.sel = self.held
            self.held = None

    def read_byte(self, reg, k):
        if reg == R_CORESEL:
            return self.sel if k == 0 else 0
        if reg == R_IRQSRC:
            return self.chip.irqsrc() if k == 0 else 0
        if reg == R_OWN:
            return self.own[own_pin(k)] if k < OWN_BYTES else 0
        if reg == R_MCID:
            return (self.chip.n, FE_VERSION)[k] if k < 2 else 0
        if reg == R_PASS:
            return self.pass_[own_pin(k)] if k < PASS_BYTES else 0
        if reg == R_LOOP:
            return self.loop[k] if k < LOOP_BYTES else 0
        return 0                                      # not a front-end register: MISO stays 0

    def write_byte(self, reg, k, byte):
        if reg == R_CORESEL and k == 0:
            self.held = byte & self.mask
        elif reg == R_OWN and k < OWN_BYTES:
            self.own[own_pin(k)] = byte & self.mask
        elif reg == R_PASS and k < PASS_BYTES:
            self.pass_[own_pin(k)] = byte & M8           # unused bits stored too (18)
        elif reg == R_LOOP and k < LOOP_BYTES:
            self.loop[k] = byte & M8


class IrqenAtByteEnd:
    """The one exception to 10.2's e + 4 (SEMANTICS 0.12.1, DECISIONS D-096,
    BUGS 132): an IRQEN write is registered at the end of e + 3, the cycle
    its byte completes, so the IRQ at uo[1] (section 11, combinational from
    registered state) reflects the new mask from e + 4. Every other tile
    register, and every front-end register (16.2), keeps e + 4.

    A mixin for a tile's host interface, placed before an SpiPort subclass
    in the bases: after SpiPort.act(c) has scheduled a byte for c + 2 (c =
    e + 2, the cycle that acts on the eighth rising edge), an IRQEN write is
    moved to c + 1, so its write_byte() runs in land() at the end of e + 3.
    It is a mixin, and not a change to SpiPort, so the same lines serve
    both tile kinds of section 19: TileHost below and
    keyersim_s0.TileHost256, whose base is keyer-s0's TileHost in the
    tools/legacy/ fixture (a copy of the tagged file that stays unedited;
    its SpiPort schedules writes exactly as this file's does). 10.3 says
    both tile kinds register IRQEN at e + 3."""

    def act(self, c):
        super().act(c)
        self.sched = [(c + 1,) + x[1:] if x[0] == c + 2 and x[1] == "w" and x[2] == R_IRQEN else x
                      for x in self.sched]


class TileReads:
    """Two read rules both tile kinds share (SEMANTICS 0.12.2 to 0.12.4
    10.4, DECISIONS D-097, D-098, D-100) that keyer-s0's TileHost in the
    tools/legacy/ fixture does not have. A mixin, before an SpiPort subclass
    in the bases, for the reason IrqenAtByteEnd is one: the same lines serve
    TileHost and keyersim_s0.TileHost256.

    - **The read byte index saturates at 254** (BUGS 135, 152; 10.4 as
      0.12.4 states it, D-100): from data byte 254 on, every byte is the
      one the register gives for index 254, sampled as 10.2 says (the
      interface's count includes the command byte and stops at 255).
      IMEM_DATA and OUTBOX0 / OUTBOX1 advance on their own and keep the
      true index.
    - **An IMEM_DATA word is read once** (BUGS 138), at e + 4 of the command
      byte (the first word) or of the previous word's high byte, and both
      its bytes are shifted out from that read (10.4, D-097).
    - **When the IMEM_DATA address advances** (10.4 as 0.12.3 states it,
      D-098, settling spec-questions Q50): a byte completes in e + 3 (10.2).
      If both threads are stopped during the e + 3 of a high byte, the
      address advances at the end of that cycle and the word at the
      advanced address is read at e + 4; if a thread runs during it, the
      address does not advance and no read is made. The command byte's
      read likewise is made at its e + 4 only if both threads are stopped
      during its e + 3 (no advance there). A read made uses the memory port
      in its cycle (10.5; both threads are still stopped then: nothing can
      start a thread at the end of e + 3 inside a transaction). Without a
      read the word shifted out is the last one read: the bytes are
      unspecified then (10.4, D-038), and this is only the model's pick.
      So n words read with the threads stopped leave the address at
      start + n; the word read at the last high byte is never shifted out
      and does not move it again."""

    def reset(self):
        super().reset()
        self.word_q = 0
        self._imem_adv = False

    def act(self, c):
        before = self.nbyte
        super().act(c)
        if self.nbyte != before and self.cmd == R_IMEM_DATA:
            # an IMEM_DATA read's command byte (before = -1) or a high byte
            # (data byte `before`, odd) was acted on in c = e + 2: it is
            # complete in c + 1 = e + 3 (10.2)
            if before < 0 or before % 2 == 1:
                self.sched.append((c + 1, "imem_e3", R_IMEM_DATA, before < 0, 0))
        m = self.tile
        for _, kind, reg, first, _b in self._due:
            if kind == "imem_e3":                              # e + 3
                if not m.threads[0].running and not m.threads[1].running:
                    self._imem_adv = not first                 # a high byte: the address advances at the end of e + 3
                    self.sched.append((c + 1, "imem_rd", R_IMEM_DATA, None, 0))
            elif kind == "imem_rd":                            # e + 4: the read, at the address as it stands now
                m.host_port_busy = True
                self.word_q = m.imem[self.addr % m.mem_words] & 0xFFFF

    def read_byte(self, reg, k):
        if reg == R_IMEM_DATA:
            return (self.word_q & M8, self.word_q >> 8)[k % 2]
        if reg not in (R_OUTBOX0, R_OUTBOX1):
            k = min(k, 254)
        return super().read_byte(reg, k)

    def read_done(self, reg, k):
        """End of the cycle. IMEM_DATA's data-byte events (e + 4) do
        nothing here: the base classes' advance at e + 4 is replaced by the
        one at the end of e + 3 (above)."""
        if self._imem_adv:
            self._imem_adv = False
            self.addr = (self.addr + 1) % self.tile.mem_words
        if reg != R_IMEM_DATA:
            super().read_done(reg, k)


class ImemWriteAtE3:
    """10.3's IMEM_DATA write rule in both tile kinds: "if both threads were
    stopped when the pair completed", and a byte completes in e + 3 (10.2).
    So the condition is the threads' state during e + 3 of the high byte;
    the write is still asserted during e + 4 and registered at its end
    (10.2), with the port used in e + 4 (10.5). Before this, both tile
    kinds tested the threads during e + 4 (spec-questions Q26 (a)); they
    differ only for a thread that stops at the end of e + 3 (HALT, or the
    other thread's STOP): 10.3 drops that pair. Spec-questions Q51.

    A mixin, before an SpiPort subclass whose pre_write() asks _pair_ok(),
    as _TileHostBase and the tools/legacy/ fixture's TileHost both do."""

    def reset(self):
        super().reset()
        self._pair_stopped = False

    def act(self, c):
        before = self.nbyte
        super().act(c)
        if self.nbyte != before and before >= 0 and before % 2 == 1 and self.cmd == 0x80 | R_IMEM_DATA:
            self.sched.append((c + 1, "imem_w3", R_IMEM_DATA, None, 0))   # the pair completes in e + 3
        for _, kind, _reg, _k, _b in self._due:
            if kind == "imem_w3":
                th = self.tile.threads
                self._pair_stopped = not th[0].running and not th[1].running

    def _pair_ok(self):
        return self._pair_stopped

    def read_done(self, reg, k):
        if not (reg == R_IMEM_DATA and k is None and not self.is_read):
            super().read_done(reg, k)


class _TileHostBase(SpiPort):
    """A tile's host interface, sections 10.1 to 10.4, for runs without the
    RTL. Effects go through the tile's host_* methods, which already define
    when they land and what they observe (keyersim docstring). Writes land
    at the end of e + 4 (10.2), except IRQEN at the end of e + 3
    (IrqenAtByteEnd, 10.3). Reads index bytes as 10.4 says, saturating at
    254 (D-100), and read each IMEM_DATA word once (TileReads, 10.4).
    CAP_CFG is written as a whole when byte 1 lands (10.3, D-097, BUGS
    139; Q17).

    Where section 10 leaves the cycle open, this model chooses (the lockstep
    harness does not use this class, so none of it is compared with the
    RTL):
    - IMEM_DATA write: the pair is written if both threads are stopped
      during e + 3 of the high byte, the cycle the pair completes (10.2,
      10.3; ImemWriteAtE3, spec-questions Q51), and the port is busy in
      e + 4, the cycle the write is asserted (10.5).
    - IMEM_DATA read: TileReads (which word each read fetches).
    - CAP_BUF, REP_BUF, PC0/PC1 and IMEM_ADDR: each data byte acts
      as it lands, as the byte rules of 10.3 say (byte 0 also clears bit 8,
      a later byte sets it).
    - OUTBOX read of an empty outbox returns the last byte popped (0 if
      none since reset). Sections 8 and 10.4 leave the byte unspecified,
      always (DECISIONS D-091 2, D-096); this is only the model's pick, and
      no test may compare it with the RTL.
    - Reading past the listed bytes repeats the listed pattern (10.4: the
      byte index, saturated at 254 by TileReads, modulo the pattern's
      period; 4 for CAP_BUF, REP_BUF and CR_COUNT, whose fourth byte is
      0)."""

    def __init__(self, tile):
        self.tile = tile
        SpiPort.__init__(self)

    def reset(self):
        SpiPort.reset(self)
        self.addr = 0
        self.lo = 0
        self.last_pop = [0, 0]
        self._we = False
        self.cfg_lo = 0

    def start(self):
        self.lo = 0
        self.cfg_lo = 0

    def read_byte(self, reg, k):
        m = self.tile
        th = m.threads
        cr = m.cr
        if reg == R_CTRL:
            return int(bool(th[0].running)) | int(bool(th[1].running)) << 1
        if reg == R_STAT:
            return m.status()
        if reg in (R_PC0, R_PC1):
            pc = th[reg - R_PC0].pc
            return (pc & M8, (pc >> 8) & 1)[k % 2]
        if reg == R_IMEM_ADDR:
            return (self.addr & M8, (self.addr >> 8) & 1)[k % 2]
        if reg in (R_OUTBOX0, R_OUTBOX1):
            t = th[(reg - R_OUTBOX0) // 2]
            return t.outbox[0] if t.outbox else self.last_pop[t.tid]
        if reg == R_LEVELS:
            return (len(th[0].inbox), len(th[0].outbox), len(th[1].inbox), len(th[1].outbox))[k % 4]
        if reg == R_PINMODE:
            return m.od_mask
        if reg == R_IRQEN:
            return m.irq_en
        if reg == R_PINS:
            lv = m.level()
            return (lv & M8, (lv >> 8) & M8, m.uo_out & 0xFC, 0)[k % 4]
        if reg == R_ID:
            return (ID_BYTE, isa.ISA_VERSION)[k % 2]
        if reg == R_PINOUT:
            return (m.uio_out, m.uio_oe)[k % 2]
        if reg == R_CR_CTRL:
            return cr.status()
        if reg == R_CAP_CFG:
            return ((cr.cap_group | cr.cap_mask << 4), (cr.cap_tpat | cr.cap_tmask << 4))[k % 2]
        if reg == R_CAP_BUF:
            return cr.cap_buf_byte(k)
        if reg == R_REP_CFG:
            return cr.rep_group | cr.rep_mask << 4
        if reg == R_REP_BUF:
            return cr.rep_buf_byte(k)
        if reg == R_CR_COUNT:
            return cr.count_byte(k)
        return 0

    def _pair_ok(self):
        th = self.tile.threads
        return not th[0].running and not th[1].running

    def pre_write(self, reg, k, byte):
        if reg == R_IMEM_DATA and k % 2 == 1 and self._pair_ok():
            self.tile.host_port_busy = True
            self._we = True
        elif reg == R_IMEM_DATA and k % 2 == 1:
            self._we = False

    def write_byte(self, reg, k, b):
        m = self.tile
        if reg == R_CTRL and k == 0:
            for t in (0, 1):
                m.host_run(t, bool(b >> t & 1))
            for t in (0, 1):
                if b >> (2 + t) & 1:
                    m.threads[t].soft_reset()
        elif reg in (R_PC0, R_PC1) and k < 2:
            m.host_pc_byte(reg - R_PC0, k, b)
        elif reg == R_IMEM_ADDR and k == 0:
            self.addr = b & M8                                   # {0, byte}
        elif reg == R_IMEM_ADDR and k == 1:
            self.addr = (self.addr & M8) | (b & 1) << 8          # address[8] <= bit 0
        elif reg == R_IMEM_DATA:
            if k % 2 == 0:
                self.lo = b
            elif self._we:
                m.imem[self.addr] = (b << 8) | self.lo
                self.addr = (self.addr + 1) % IMEM_WORDS
        elif reg in (R_INBOX0, R_INBOX1):
            m.host_inbox_push((reg - R_INBOX0) // 2, b)
        elif reg == R_PINMODE and k == 0:
            m.host_pinmode(b)
        elif reg == R_IRQEN and k == 0:
            m.irq_en = b
        elif reg == R_FIFOCLR and k == 0:
            m.host_fifo_clear(b)
        elif reg == R_CR_CTRL and k == 0:
            m.host_cr_ctrl(b)
        elif reg == R_CAP_CFG and k == 0:
            self.cfg_lo = b & M8                                 # held until byte 1 (10.3)
        elif reg == R_CAP_CFG and k == 1:
            m.host_cap_cfg(self.cfg_lo | (b & M8) << 8)          # written as a whole
        elif reg == R_CAP_BUF:
            m.host_cap_buf_byte(k, b)
        elif reg == R_REP_CFG and k == 0:
            m.host_rep_cfg(b)
        elif reg == R_REP_BUF:
            m.host_rep_buf_byte(k, b)

    def read_done(self, reg, k):
        m = self.tile
        if reg in (R_OUTBOX0, R_OUTBOX1):
            tid = (reg - R_OUTBOX0) // 2
            v = m.host_outbox_pop(tid)
            if v is not None:
                self.last_pop[tid] = v
        elif reg == R_IMEM_DATA and k % 2 == 1:
            self.addr = (self.addr + 1) % IMEM_WORDS


class TileHost(IrqenAtByteEnd, ImemWriteAtE3, TileReads, _TileHostBase):
    """The 512-word tile's host interface: _TileHostBase (sections 10.1 to
    10.4, its docstring) behind the two mixins keyersim_s0.TileHost256
    shares, so their methods come before the base's in the MRO."""


# ---------------------------------------------------------------- the chip

class KeyerN:
    """Keyer-N (SEMANTICS 16, 18, 19): `n` tiles, the host front end, the crossbar.

    Inputs, set before each step(): `ext_ui` (ui[7:0]: SCK, MOSI, CS_n in
    bits 0-2, firmware inputs in 3-7) and `ext_uio` (the external level on
    released uio pads). Pads during the coming cycle: `pads()` ->
    (uo, uio_out, uio_oe), `pad_uo`, `pad_uio_out`, `pad_uio_oe`, and
    `pad()`, the 24-bit vector of 5.1 seen from outside (uio pad levels,
    ui, uo[7:2]; bits 16 and 17 read 0 as in Machine.pad()) for the
    protocol models. Per tile: `tiles[k]` (a keyersim.Machine, every
    attribute of SEMANTICS 13), `tiles[k].level()`, and `tile_ui(k)`,
    `tile_cs(k)`. Front end: `sel`, `own` and `pass_` (24 entries, by
    firmware pin), `loop` (5 entries), `irqsrc()`, `fe`. Crossbar: `xs()`
    (its synchroniser, 18.1), `passed(P)` (18.2). With tile_hosts=False,
    `tile_miso` is the OR of the tiles' MISO for the coming cycle, set by
    the caller (16.2's uo[0] and 18.3's q = 0).

    `mem512` is the top's `MEM512` (section 19): an int, bit k = 1 gives
    tile k 512 words (the tile of sections 1 to 15 as 0.7 widened them),
    bit k = 0 gives it 256 (keyer-s0's tile, keyersim_s0). None (the
    default) is every bit 1. Bits from n up are ignored. `mem512` and
    `tiles[k].mem_words` read it back."""

    def __init__(self, n=2, trace=False, tile_hosts=True, mem512=None):
        if not 1 <= n <= 8:
            raise ValueError("NCORES is 1 to 8 (SEMANTICS 16)")
        if mem512 is None:
            mem512 = (1 << n) - 1
        if isinstance(mem512, bool) or not isinstance(mem512, int) or mem512 < 0:
            raise ValueError("MEM512 is a bit mask, one bit per tile (SEMANTICS 19): %r" % (mem512,))
        self.n = n
        self.mem512 = mem512 & ((1 << n) - 1)
        s0 = None
        if self.mem512 != (1 << n) - 1:
            import keyersim_s0 as s0          # loads keyer-s0's tile model (tools/legacy/)
        self.tiles = [Tile(k, trace=trace) if self.mem512 >> k & 1 else s0.Tile256(k, trace=trace)
                      for k in range(n)]
        self.tile_hosts = bool(tile_hosts)
        self.hosts = ([TileHost(t) if t.mem_words == IMEM_WORDS else s0.TileHost256(t) for t in self.tiles]
                      if self.tile_hosts else [])
        self.fe = FrontEnd(self)
        self.ext_ui = 0x04                 # CS_n parked high
        self.ext_uio = 0xFF                # pull-ups
        self.tile_miso = 0                 # tile_hosts=False: the tiles' MISO, from the caller
        self.reset()

    def reset(self):
        """Hard reset (3.1, 16.2). Program memories are preserved."""
        self.cycle = 0
        for t in self.tiles:
            t.reset()
        for h in self.hosts:
            h.reset()
        self.fe.reset()
        self._xs1 = 0                      # pad(c - 1), pins 0-15 (18.1)
        self._xs2 = 0                      # pad(c - 2): xs(c)
        self.pad_events = []
        self._last_pads = self.pads()

    # -- front end state
    @property
    def sel(self):
        return self.fe.sel

    @property
    def own(self):
        return self.fe.own

    @property
    def pass_(self):
        return self.fe.pass_

    @property
    def loop(self):
        return self.fe.loop

    def xs(self):
        """The crossbar's synchroniser during the coming cycle (18.1):
        xs(c)[s] = pad(c - 2)[s] for pins 0-15, 0 in cycles 0 and 1."""
        return self._xs2

    def irqsrc(self):
        """IRQSRC: bit k = uo_k[1] during the coming cycle."""
        v = 0
        for t in self.tiles:
            v |= t.irq() << t.k
        return v

    # -- crossbar (16.3, 18.2)
    def passed(self, pin):
        """18.2: output pin `pin` (0-7 or 18-23) is passed through: PASS
        enabled and at most one owner (a shared pin ignores PASS)."""
        return bool(self.fe.pass_[pin] & PASS_EN) and bin(self.fe.own[pin]).count("1") <= 1

    def _pass_bit(self, pin, owner_bit):
        """xs(c)[src] XOR b(c) of 18.2 for a passed-through pin; owner_bit(t)
        is tile t's output bit for the pin (uio_out_k[p] or uo_k[q])."""
        cfg = self.fe.pass_[pin]
        v = (self._xs2 >> (cfg & PASS_SRC)) & 1
        if cfg & PASS_XOR:
            owners = [t for t in self.tiles if self.fe.own[pin] >> t.k & 1]
            if len(owners) == 1:
                v ^= owner_bit(owners[0])
        return v

    def _xbar_uio(self):
        out = oe = 0
        for p in range(8):
            bit = 1 << p
            if self.passed(p):                     # 18.2: driven, the owner's uio_oe_k ignored
                oe |= bit
                out |= self._pass_bit(p, lambda t: (t.uio_out >> p) & 1) << p
                continue
            owners = [t for t in self.tiles if self.fe.own[p] >> t.k & 1]
            if len(owners) == 1:
                t = owners[0]
                out |= t.uio_out & bit
                oe |= t.uio_oe & bit
            elif len(owners) > 1:
                if any(t.uio_oe & bit and not t.uio_out & bit for t in owners):
                    oe |= bit
        return out, oe

    def _xbar_uo(self):
        uo = 0
        for q in range(2, 8):
            bit = 1 << q
            if self.passed(q + 16):                # 18.2
                uo |= self._pass_bit(q + 16, lambda t: (t.uo_out >> q) & 1) << q
                continue
            owners = [t for t in self.tiles if self.fe.own[q + 16] >> t.k & 1]
            if owners and all(t.uo_out & bit for t in owners):
                uo |= bit
        miso = self.fe.miso()
        for h in self.hosts:
            miso |= h.miso()
        if not self.tile_hosts:
            miso |= self.tile_miso & 1
        irq = 0
        for t in self.tiles:
            irq |= t.irq()
        return uo | miso | irq << 1

    def pads(self):
        """(uo_out, uio_out, uio_oe) on the pads during the coming cycle."""
        out, oe = self._xbar_uio()
        return self._xbar_uo(), out, oe

    @property
    def pad_uo(self):
        return self._xbar_uo()

    @property
    def pad_uio_out(self):
        return self._xbar_uio()[0]

    @property
    def pad_uio_oe(self):
        return self._xbar_uio()[1]

    def uio_level(self):
        out, oe = self._xbar_uio()
        return ((out & oe) | (self.ext_uio & ~oe)) & M8

    def pad(self):
        """The 24-bit pad vector of 5.1 during the coming cycle, as seen
        from outside: uio levels, ui, uo[7:2] (bits 16 and 17 read 0)."""
        return self.uio_level() | ((self.ext_ui & M8) << 8) | ((self._xbar_uo() & 0xFC) << 16)

    def tile_cs(self, k):
        """cs_k = CS_n | ~sel[k] during the coming cycle (16.1)."""
        return ((self.ext_ui >> 2) | ~(self.fe.sel >> k)) & 1

    def _looped_ui(self, ui, uo):
        """ui[7:0] with ui[3 + j] replaced by uo[q] for every enabled
        loop[j] (18.3); ui[0..2] are never looped back. `uo` is a
        callable giving the crossbar's uo, evaluated only if a loop is on."""
        if not any(cfg & LOOP_EN for cfg in self.fe.loop):
            return ui & M8
        uo = uo()
        for j, cfg in enumerate(self.fe.loop):
            if cfg & LOOP_EN:
                b = 1 << (3 + j)
                ui = (ui & ~b) | (((uo >> (cfg & LOOP_Q)) & 1) << (3 + j))
        return ui & M8

    def tile_ui(self, k):
        """Tile k's ui input during the coming cycle (16.1, 18.3)."""
        ui = self._looped_ui(self.ext_ui & M8, self._xbar_uo)
        return (ui & 0xFB) | (self.tile_cs(k) << 2)

    @property
    def cyc(self):
        return self.cycle & 0xFFFF

    # -- the clock
    def step(self):
        """One cycle of the whole chip. Returns the tiles' step() results."""
        c = self.cycle
        ui = self.ext_ui & M8
        lvl = self.uio_level()
        pad16 = lvl | (ui << 8)                    # pads of pins 0-15 during c (18.1)
        tui = self._looped_ui(ui, self._xbar_uo)    # 18.3: uo of this same cycle
        spi = (ui & 1, (ui >> 1) & 1, (ui >> 2) & 1)
        cs = [self.tile_cs(k) for k in range(self.n)]
        for k, t in enumerate(self.tiles):
            t.ext_ui = (tui & 0xFB) | (cs[k] << 2)
            t.ext_uio = self.ext_uio & M8
            t.pad_uio = lvl
        self.fe.act(c)
        for h in self.hosts:
            h.act(c)
        done = [t.step() for t in self.tiles]
        self.fe.land()
        for h in self.hosts:
            h.land()
        self.fe.shift(spi)
        for k, h in enumerate(self.hosts):
            h.shift((spi[0], spi[1], cs[k]))
        self._xs2, self._xs1 = self._xs1, pad16
        self.cycle = c + 1
        now = self.pads()
        if now != self._last_pads:
            self.pad_events.append((self.cycle,) + now)
            self._last_pads = now
        return done

    def run(self, cycles, on_cycle=None):
        for _ in range(cycles):
            if on_cycle is not None:
                on_cycle(self)
            self.step()


# ---------------------------------------------------------------- host transport

class ModelTransport:
    """keyerhost transport (xfer, idle, reset) on a KeyerN model: the same
    BitBangSPI that runs on the board and in cocotb drives `ext_ui`, each
    half period is `half` model cycles. on_cycle(m), if given, is called
    before every step (protocol models). Use with keyerhost.KeyerHost and
    keyerhost.run_sync."""

    def __init__(self, m, half=4, on_cycle=None):
        import keyerhost
        self.m, self.half_cycles, self.on_cycle = m, half, on_cycle
        self._kh = keyerhost
        self.spi = keyerhost.BitBangSPI(self._set_sck, self._set_mosi, self._set_csn,
                                        self._get_miso, self._half)

    def _set(self, bit, v):
        self.m.ext_ui = (self.m.ext_ui & ~(1 << bit) & M8) | ((v & 1) << bit)

    def _set_sck(self, v):
        self._set(0, v)

    def _set_mosi(self, v):
        self._set(1, v)

    def _set_csn(self, v):
        self._set(2, v)

    def _get_miso(self):
        return self.m.pad_uo & 1

    def _steps(self, n):
        for _ in range(n):
            if self.on_cycle is not None:
                self.on_cycle(self.m)
            self.m.step()

    async def _half(self):
        self._steps(self.half_cycles)

    async def xfer(self, cmd, data):
        return await self.spi.xfer(cmd, data)

    async def idle(self, cycles):
        self._steps(max(1, cycles))

    async def reset(self, cycles=5):
        self.spi.park()
        self.m.reset()
        self._steps(self._kh.RESET_GUARD)
