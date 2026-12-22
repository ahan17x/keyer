#!/usr/bin/env python3
"""The 256-word tile of SEMANTICS 19 (version 0.10, DECISIONS D-083,
D-085): keyer-s0's tile, for the tiles of a Keyer-N model whose `MEM512`
bit is 0 (keyersim_n.KeyerN(mem512=...)).

Written from docs/SEMANTICS.md section 19 alone, independently of the RTL
in src/ (DECISIONS D-012). Section 19: a tile with 256 words "is a tile of
version 0.6.1, the tile of tag keyer-s0, exactly", with no constraint. The
repo keeps keyer-s0's models unchanged as fixtures: tools/legacy/
keyersim_v061.py (the tile, `git show keyer-s0:tools/keyersim.py`) and
tools/legacy/keyersim_n_v061.py (its Keyer-N, with the tile's pin-level
host interface `TileHost`). This module loads them beside the current
models and adds the four things section 19 needs that the fixtures, as
loaded by the current tree, do not give:

1. **ISA version 3.** The fixtures import the shared encoding table
   tools/keyer_isa.py, whose ISA_VERSION is 4 since 0.7; keyer-s0's table
   said 3, and that is the only line that differs (tools/test_keyersim_hybrid.py
   checks it against the tag). They are loaded here with a copy of the
   table whose ISA_VERSION is 3, so ID's second byte is 3 (section 19: "ID's
   second byte is 3"; it is how a host tells the sizes apart). The copy
   shares every encoding table and function with tools/keyer_isa.py: there
   is still one encoding table (CLAUDE.md).
2. **CAP_CFG, CAP_BUF and REP_BUF written together when byte 1 completes**
   (section 19; spec-questions Q17, resolution 17: "a two-byte register is
   written once, when its byte 1 completes; a transaction ending after
   byte 0 changes nothing"; bytes 2 and up are ignored; D-077 keeps Q17 for
   CAP_CFG and reverses it for 0.7's CAP_BUF and REP_BUF only). The
   fixture's TileHost instead updates each half as its byte lands, a model
   choice it documents (Q26 (c)) that keyer-s0's RTL does not make.
   `TileHost256` is that TileHost with these three writes as Q17 says.
3. **0.12.2's and 0.12.3's read rules and START fetch** (D-097, D-098):
   `TileHost256` also takes `keyersim_n.TileReads` (10.4: the read byte
   index saturates at 254, D-100; an IMEM_DATA word is read once; its address
   advances at a high byte's e + 3 only while both threads are stopped,
   replacing the fixture's advance at e + 4), and `Tile256` wraps the
   fixture's step() for section 9's START fetch (its docstring). 0.12.3's
   S6, S7 and S8 (group byte bit 3, START after an engine used the fetch,
   ARM with cap_len 0) the fixture already does.
4. **IRQEN registered at the end of e + 3** (SEMANTICS 0.12.1 10.2, 10.3,
   DECISIONS D-096, BUGS 132: both tile kinds do it). The fixture's
   TileHost lands it at e + 4, like every other write. `TileHost256` takes
   the current model's `keyersim_n.IrqenAtByteEnd` as its first base, the
   same lines that give the 512-word TileHost this timing; the fixture is
   not edited (it is a copy of the tagged file).

Everything else is the fixtures' code, unchanged: `Tile256` is the
fixture's Keyer-N tile (keyersim_v061.Machine with its uio input from the
chip's pads, 16.1) and `TileHost256` its TileHost. A 256-word tile's model
API is therefore the 0.6.1 one (SEMANTICS 13 at keyer-s0): `host_set_pc`,
`host_cap_cfg(word)`, `host_cap_buf(word)` and `host_rep_buf(word)` with
16-bit words, 256-entry `imem`, 8-bit PC and LR; there are no byte-level
host_*_byte methods. `mem_words` (256) tells a caller which API a tile has.
"""

import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
LEGACY = os.path.join(HERE, "legacy")
sys.path.insert(0, HERE)
import keyer_isa  # noqa: E402
import keyersim_n as _kn  # noqa: E402  (the current Keyer-N model, before load() swaps any name)

ISA_VERSION = 3                # keyer-s0's (SEMANTICS 17.3, 19)
MEM_WORDS = 256

_MODS = {}


def _isa_v061():
    """tools/keyer_isa.py as keyer-s0 had it: every name shared, ISA_VERSION 3."""
    m = types.ModuleType("keyer_isa_v061")
    m.__dict__.update({k: v for k, v in vars(keyer_isa).items() if not k.startswith("__")})
    m.__doc__ = keyer_isa.__doc__
    m.ISA_VERSION = ISA_VERSION
    return m


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load():
    """(keyersim 0.6.1, keyersim_n 0.6.1), loaded once, with keyer-s0's ISA
    version. While they load, `keyer_isa` names the copy and `keyersim` the
    0.6.1 tile (keyersim_n_v061 does `from keyersim import ...`); both names
    are restored afterwards, so the current models are untouched."""
    if not _MODS:
        names = ("keyer_isa", "keyersim")
        saved = {n: sys.modules.get(n) for n in names}
        try:
            sys.modules["keyer_isa"] = isa = _isa_v061()
            sim = _load("keyersim_v061", os.path.join(LEGACY, "keyersim_v061.py"))
            sys.modules["keyersim"] = sim
            simn = _load("keyersim_n_v061", os.path.join(LEGACY, "keyersim_n_v061.py"))
        finally:
            for n, mod in saved.items():
                if mod is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = mod
        assert sim.IMEM_WORDS == MEM_WORDS and simn.Machine is sim.Machine
        assert sim.isa is isa and simn.isa is isa and isa.ISA_VERSION == ISA_VERSION
        _MODS.update(sim=sim, simn=simn)
    return _MODS["sim"], _MODS["simn"]


_sim, _simn = load()
Machine = _sim.Machine


class Tile256(_simn.Tile):
    """A 256-word tile of Keyer-N (SEMANTICS 19): keyer-s0's tile, with
    section 9's START fetch (0.12.2, D-097, BUGS 136): the word a started
    thread executes at its first slot is the one fetched during the START
    cycle, from its PC as it stood then, so a host PC write landing at the
    end of the START cycle gives one slot that evaluates the old PC's word
    with the written PC. keyersim.Machine does this inside step(); the
    fixture's Machine is not edited, so step() here wraps it: when START
    is about to commit it notes IMEM[PC[other]] as it is during the cycle,
    and at the next step it puts that word at the slot thread's PC for the
    duration of the step (nothing else touches that word in that cycle:
    the host uses the port only while both threads are stopped and the
    engines only when the next slot's thread is not running, 2.1, 14.1)."""
    mem_words = MEM_WORDS

    def reset(self):
        super().reset()
        self._start_fetch = None

    def step(self):
        c = self.cycle
        t, o = self.threads[c & 1], self.threads[(c + 1) & 1]
        start_fetch, self._start_fetch = getattr(self, "_start_fetch", None), None
        o_word = self.imem[o.pc & 0xFF] & 0xFFFF            # the fetch for o, during c (2.1)
        swap = None
        if start_fetch is not None and start_fetch[0] == t.tid:
            pc = t.pc & 0xFF
            swap = (pc, self.imem[pc])
            self.imem[pc] = start_fetch[1]
        ins, _ = _sim.decode(self.imem[t.pc & 0xFF] & 0xFFFF)
        starts = bool(t.running) and not self._port_used_prev and ins is not None and ins.name == "START"
        try:
            r = super().step()
        finally:
            if swap is not None:
                self.imem[swap[0]] = swap[1]
        if starts and self.executed:
            self._start_fetch = (o.tid, o_word)
        return r


class TileHost256(_kn.IrqenAtByteEnd, _kn.ImemWriteAtE3, _kn.TileReads, _simn.TileHost):
    """keyer-s0's tile host interface (sections 10.1 to 10.4 at 0.6.1): the
    fixture's TileHost, with CAP_CFG, CAP_BUF and REP_BUF written once, with
    {byte 1, byte 0}, at the end of e + 4 of byte 1 (Q17, section 19). A
    transaction that ends after byte 0 changes nothing; bytes 2 and up are
    ignored. Byte 0 is held until byte 1 in `held` (cleared when a
    transaction starts; one transaction addresses one register). IRQEN is
    registered at the end of e + 3 (10.3, D-096), by the mixin
    keyersim_n.IrqenAtByteEnd, and reads follow 10.4 of 0.12.2 (byte index
    saturating at 254 (D-100), one memory read per IMEM_DATA word, D-097), by
    keyersim_n.TileReads, as in the 512-word TileHost."""

    _PAIRS = {_simn.R_CAP_CFG: "host_cap_cfg", _simn.R_CAP_BUF: "host_cap_buf",
              _simn.R_REP_BUF: "host_rep_buf"}

    def reset(self):
        super().reset()
        self.held = 0

    def start(self):
        super().start()
        self.held = 0

    def write_byte(self, reg, k, b):
        if reg in self._PAIRS:
            if k == 0:
                self.held = b & 0xFF
            elif k == 1:
                getattr(self.tile, self._PAIRS[reg])(self.held | (b & 0xFF) << 8)
            return
        _simn.TileHost.write_byte(self, reg, k, b)
