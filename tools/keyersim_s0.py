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
models and adds the two things section 19 needs that the fixtures, as
loaded by the current tree, do not give:

1. **keyer-s0's encoding table: ISA version 3, no CRC unit.** The
   fixtures import the shared encoding table tools/keyer_isa.py, whose
   ISA_VERSION is 5 since 0.13 (4 from 0.7) and which names, since 0.13,
   the CRC unit's eight instructions (serializer function codes 6 to 13,
   15.10). keyer-s0's table said 3 and had no such names: a serializer
   function code it does not name completes with no effect (15.2 at the
   tag), and 15.10 applies to 512-word tiles only. Those are the only
   differences (tools/test_keyersim_hybrid.py checks the copy against the
   tag's table, encoding by encoding). They are loaded here with a copy of
   the table whose ISA_VERSION is 3, so ID's second byte is 3 (section 19:
   "ID's second byte is 3"; it is how a host tells the sizes apart), and
   whose INSTRUCTIONS and BY_NAME leave out the names of CRC_G, so codes 6
   to 13 decode as undefined and complete with no effect but PC + 1 (2.2).
   The copy's functions (decode, encode, disasm, ...) are today's, rebound
   to the copy's names; every other name is shared with
   tools/keyer_isa.py: there is still one encoding table (CLAUDE.md).
2. **CAP_CFG, CAP_BUF and REP_BUF written together when byte 1 completes**
   (section 19; spec-questions Q17, resolution 17: "a two-byte register is
   written once, when its byte 1 completes; a transaction ending after
   byte 0 changes nothing"; bytes 2 and up are ignored; D-077 keeps Q17 for
   CAP_CFG and reverses it for 0.7's CAP_BUF and REP_BUF only). The
   fixture's TileHost instead updates each half as its byte lands, a model
   choice it documents (Q26 (c)) that keyer-s0's RTL does not make.
   `TileHost256` is that TileHost with these three writes as Q17 says.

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

ISA_VERSION = 3                # keyer-s0's (SEMANTICS 17.3, 19)
MEM_WORDS = 256

_MODS = {}


# The names keyer_isa.py gained after keyer-s0: the CRC unit (15.10, 0.13).
LATER_NAMES = frozenset(keyer_isa.CRC_G)


def _isa_v061():
    """tools/keyer_isa.py as keyer-s0 had it: ISA_VERSION 3, without the
    instructions of LATER_NAMES (and without CRC_G, which names them);
    every other name shared. The module's functions are rebound to the
    copy's globals, so decode() searches the copy's INSTRUCTIONS."""
    m = types.ModuleType("keyer_isa_v061")
    d = m.__dict__
    d.update({k: v for k, v in vars(keyer_isa).items() if not k.startswith("__") and k != "CRC_G"})
    m.__doc__ = keyer_isa.__doc__
    m.ISA_VERSION = ISA_VERSION
    m.INSTRUCTIONS = tuple(i for i in keyer_isa.INSTRUCTIONS if i.name not in LATER_NAMES)
    m.BY_NAME = {i.name: i for i in m.INSTRUCTIONS}
    for k, v in list(d.items()):
        if isinstance(v, types.FunctionType) and v.__globals__ is vars(keyer_isa):
            f = types.FunctionType(v.__code__, d, v.__name__, v.__defaults__, v.__closure__)
            f.__kwdefaults__, f.__doc__ = v.__kwdefaults__, v.__doc__
            d[k] = f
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
        assert not LATER_NAMES & set(sim._EXEC)
        _MODS.update(sim=sim, simn=simn)
    return _MODS["sim"], _MODS["simn"]


_sim, _simn = load()
Machine = _sim.Machine


class Tile256(_simn.Tile):
    """A 256-word tile of Keyer-N (SEMANTICS 19): keyer-s0's tile."""
    mem_words = MEM_WORDS


class TileHost256(_simn.TileHost):
    """keyer-s0's tile host interface (sections 10.1 to 10.4 at 0.6.1): the
    fixture's TileHost, with CAP_CFG, CAP_BUF and REP_BUF written once, with
    {byte 1, byte 0}, at the end of e + 4 of byte 1 (Q17, section 19). A
    transaction that ends after byte 0 changes nothing; bytes 2 and up are
    ignored. Byte 0 is held until byte 1 in `held` (cleared when a
    transaction starts; one transaction addresses one register)."""

    _PAIRS = {_simn.R_CAP_CFG: "host_cap_cfg", _simn.R_CAP_BUF: "host_cap_buf",
              _simn.R_REP_BUF: "host_rep_buf"}

    def reset(self):
        _simn.TileHost.reset(self)
        self.held = 0

    def start(self):
        _simn.TileHost.start(self)
        self.held = 0

    def write_byte(self, reg, k, b):
        if reg in self._PAIRS:
            if k == 0:
                self.held = b & 0xFF
            elif k == 1:
                getattr(self.tile, self._PAIRS[reg])(self.held | (b & 0xFF) << 8)
            return
        _simn.TileHost.write_byte(self, reg, k, b)
