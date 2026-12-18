"""SEMANTICS 19 (version 0.10, DECISIONS D-083, D-085): program memory per
tile in the Keyer-N golden model, keyersim_n.KeyerN(mem512=...).

Bit k of `mem512` (the top's MEM512) gives tile k 512 words (the 0.7 tile)
or 256 (keyer-s0's tile exactly, keyersim_s0). The hybrid of D-083 is
NCORES = 3, MEM512 = 1. Everything here goes through the host interface at
the pin level (keyerhost over keyersim_n.ModelTransport), as the other
Keyer-N tests do; expected values are worked out from the SEMANTICS text in
the comments.
"""

import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import keyersim  # noqa: E402
import keyersim_n  # noqa: E402
import keyersim_s0  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402
from test_lineage import _CR, _trace, snapshot  # noqa: E402

E = isa.encode
HYBRID = 1                     # D-083: tile 0 512 words, tiles 1 and 2 256


def host(chip, core, on_cycle=None):
    return kh.KeyerHost(ModelTransport(chip, on_cycle=on_cycle), core=core)


def run(coro):
    return kh.run_sync(coro)


def image_of(placed, size):
    img = [0] * size
    for a, w in placed.items():
        img[a] = w
    return img


# ---------------------------------------------------------------- the mask

def test_default_is_every_tile_512_words():
    # 19: "In the RTL every bit defaults to 1"; the model's default too
    for n in range(1, 9):
        m = KeyerN(n)
        assert m.mem512 == (1 << n) - 1
        assert all(type(t) is keyersim_n.Tile and t.mem_words == 512 for t in m.tiles)
        assert all(type(h) is keyersim_n.TileHost for h in m.hosts)
        assert all(isinstance(t, keyersim.Machine) for t in m.tiles)


def test_the_mask_builds_each_tile():
    m = KeyerN(3, mem512=HYBRID)
    assert m.mem512 == 1 and [t.mem_words for t in m.tiles] == [512, 256, 256]
    assert isinstance(m.tiles[0], keyersim.Machine)
    assert [isinstance(t, keyersim_s0.Machine) for t in m.tiles] == [False, True, True]
    assert [len(t.imem) for t in m.tiles] == [512, 256, 256]
    assert [type(h).__name__ for h in m.hosts] == ["TileHost", "TileHost256", "TileHost256"]
    m = KeyerN(4, mem512=0b1010)
    assert [t.mem_words for t in m.tiles] == [256, 512, 256, 512]
    assert KeyerN(2, mem512=0xFF).mem512 == 3                # bits from n up are ignored
    assert KeyerN(3, mem512=1, tile_hosts=False).hosts == []
    for bad in (-1, 1.0, "1", True):
        with pytest.raises(ValueError):
            KeyerN(3, mem512=bad)


def test_loading_keyer_s0_leaves_the_current_models_alone():
    # the loader points keyer_isa and keyersim at the 0.6.1 copies only while
    # it loads them
    sim, simn = keyersim_s0.load()
    assert sys.modules["keyersim"] is keyersim and sys.modules["keyer_isa"] is isa
    assert isa.ISA_VERSION == 5 and sim.isa.ISA_VERSION == simn.isa.ISA_VERSION == 3
    # one encoding table: the 0.6.1 copy's entries are today's entries, less
    # the CRC unit's (15.10, a 512-word tile only)
    assert all(i is isa.BY_NAME[i.name] for i in sim.isa.INSTRUCTIONS)
    assert {i.name for i in isa.INSTRUCTIONS} - {i.name for i in sim.isa.INSTRUCTIONS} == set(isa.CRC_G)
    assert not hasattr(sim.isa, "CRC_G") and simn.isa is sim.isa
    assert keyersim.IMEM_WORDS == 512 and sim.IMEM_WORDS == 256
    assert "version 0.6.1" in simn.__doc__


def test_the_encoding_table_is_keyer_s0_s_but_for_the_version():
    """keyersim_s0 gives the 0.6.1 models today's tools/keyer_isa.py with
    ISA_VERSION 3 and without the names added since the tag (the CRC unit
    of 0.13, 15.10). That copy must be keyer-s0's table: the same entries
    and the same decoding of every 16-bit word, so codes 6 to 13 of the
    serializer decode as undefined (no effect, 15.2 at the tag) in a
    256-word tile. A stage that changes an existing encoding fails here."""
    try:
        old_src = subprocess.run(["git", "show", "keyer-s0:tools/keyer_isa.py"], cwd=HERE,
                                 capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("tag keyer-s0 not available (shallow clone)")
    old = {"__name__": "keyer_isa_at_keyer_s0"}
    exec(compile(old_src, "keyer-s0:tools/keyer_isa.py", "exec"), old)
    sim, _ = keyersim_s0.load()
    cur = sim.isa
    assert "ISA_VERSION = 0x03" in old_src.splitlines() and cur.ISA_VERSION == old["ISA_VERSION"] == 3
    assert tuple(cur.INSTRUCTIONS) == tuple(old["INSTRUCTIONS"])     # namedtuples: by value
    for name in ("FIELDS", "SUB_FIELD", "ALIASES", "COND", "SER_G", "PIN_NAMES"):
        assert getattr(cur, name) == old[name], name
    for w in range(0x10000):
        a, b = cur.decode(w), old["decode"](w)
        assert (a[0] and a[0].name, a[1]) == (b[0] and b[0].name, b[1]), hex(w)
    # and today's table differs from it in exactly the CRC unit's eight
    names = {w: getattr(isa.decode(w)[0], "name", None) for w in range(0x10000)}
    crc = [w for w, n in names.items() if n in isa.CRC_G]
    assert len(crc) == 8 * 8 * 2                     # eight names, rs/rd 3 bits, timeout bit free
    assert all(cur.decode(w) == (None, {}) for w in crc)
    assert all(getattr(cur.decode(w)[0], "name", None) == n for w, n in names.items() if n not in isa.CRC_G)


# ---------------------------------------------------------------- 19: telling the sizes apart

@pytest.mark.parametrize("n, mask, versions", [
    (3, HYBRID, [5, 3, 3]),
    (3, None, [5, 5, 5]),
    (3, 0, [3, 3, 3]),
    (3, 0b101, [5, 3, 5]),
    (1, 0, [3]),
])
def test_id_version_per_tile(n, mask, versions):
    # 19: "select one tile with CORESEL and read two bytes of ID. Version 5
    # (4 before 0.13) means 512 words; version 3 means 256."
    m = KeyerN(n, mem512=mask)
    got = []
    for k in range(n):
        h = host(m, k)
        got.append(run(h.read(kh.R_ID, 2)))
        assert run(h.wide()) == (versions[k] == 5)
    assert got == [[keyersim_n.ID_BYTE, v] for v in versions]


# ---------------------------------------------------------------- 19: PC width

def test_tile0_runs_a_program_above_word_255():
    # tile 0 of the hybrid is the 0.7 tile: JMP takes 9 bits (2.4)
    words, syms, _ = keyerasm.assemble("""
        jmp far
    .org 0x150
    far: ldi r0, 0x5A
         push r0
         halt
    """)
    img = keyerasm.to_list(words)
    assert syms["far"] == 0x150 and img[0] == E("JMP", addr=0x150)
    m = KeyerN(3, trace=True, mem512=HYBRID)
    h = host(m, 0)

    async def seq():
        await h.load_program(img)
        await h.set_pc(0, 0)
        await h.run(1)
        await h.wait_halted(0)
        return (await h.pop(0), await h.read(kh.R_PC0, 2), await h.read_program(0x150, 3))
    out, pc, back = run(seq())
    assert out == [0x5A]
    assert pc == [0x53, 1]                                   # halted at 0x152, PC = 0x153
    assert back == img[0x150:0x153]
    assert [r.pc for r in m.tiles[0].trace if r.done] == [0, 0x150, 0x151, 0x152]


# A program for a 256-word tile that leaves words 0 to 255 every way 0.6.1
# wrapped (17.1 lists them): a branch whose PC + 1 + offset passes 255, a
# JMP field with bit 8 set, JMPR from a register with bit 8 set, and a
# fall-through from word 255. Each leg pushes a byte.
WRAP = {
    250: E("LDI", rd=0, imm=0xA5),
    251: E("PUSH", rs=0),
    252: E("BRA", off=5),               # 253 + 5 = 258 -> 2 (mod 256)
    2: E("LDI", rd=0, imm=0xB6),
    3: E("PUSH", rs=0),
    4: E("JMP", addr=0x1F0),            # field 0x1F0 -> 0xF0
    0xF0: E("LDI", rd=0, imm=0xC7),
    0xF1: E("PUSH", rs=0),
    0xF2: E("LDI", rd=2, imm=0xFE),
    0xF3: E("LDIH", rd=2, imm=0x01),    # r2 = 0x01FE
    0xF4: E("JMPR", rs=2),              # rs[7:0] = 0xFE
    0xFE: E("LDI", rd=0, imm=0xD8),
    0xFF: E("PUSH", rs=0),              # falls through to 0
    0: E("HALT"),
}


def _run_wrap(m, core):
    h = host(m, core)

    async def seq():
        size = 256 if core else 512
        await h.load_program(image_of(WRAP, 256)[:size])
        await h.set_pc(0, 250)
        await h.run(1)
        await h.wait_halted(0)
        return await h.pop(0), await h.read(kh.R_PC0, 4)
    return run(seq())


def test_tile1_pc_wraps_mod_256():
    m = KeyerN(3, trace=True, mem512=HYBRID)
    out, pc = _run_wrap(m, 1)
    assert out == [0xA5, 0xB6, 0xC7, 0xD8]
    # halted at word 0, PC = 1; 0.6.1's PC read is PC, then 0, period 2 (10.4 at 0.6.1)
    assert pc == [1, 0, 1, 0]
    t = m.tiles[1]
    assert [r.pc for r in t.trace if r.done] == [250, 251, 252, 2, 3, 4, 0xF0, 0xF1, 0xF2, 0xF3, 0xF4,
                                                  0xFE, 0xFF, 0]
    assert t.threads[0].halted and t.threads[0].pc == 1


def test_tile0_does_not_wrap_the_same_program():
    # the same image on the 512-word tile: the BRA goes to 258, which holds 0
    # (ADD r0, r0) like every word up to 511, then 511 -> 0 (HALT)
    m = KeyerN(3, trace=True, mem512=HYBRID)
    out, pc = _run_wrap(m, 0)
    assert out == [0xA5]
    assert pc == [1, 0, 1, 0]                                # halted at 0: PC 1, bit 8 0
    assert [r.pc for r in m.tiles[0].trace if r.done] == [250, 251, 252] + list(range(258, 512)) + [0]


def test_call_at_word_255_leaves_lr_0_on_a_256_word_tile():
    # 17.1: a CALL at word 255 has LR 256 in 0.7, 0 in 0.6.1; RDLR reads it
    placed = {255: E("CALL", addr=0x10), 0x10: E("RDLR", rd=1), 0x11: E("PUSH", rs=1), 0x12: E("HALT")}
    outs = []
    for core in (0, 1):
        m = KeyerN(3, mem512=HYBRID)
        h = host(m, core)

        async def seq():
            await h.load_program(image_of(placed, 256))
            await h.set_pc(0, 255)
            await h.run(1)
            await h.wait_halted(0)
            return await h.pop(0)
        outs.append(run(seq()))
        assert m.tiles[core].threads[0].lr == (256 if core == 0 else 0)
    assert outs == [[0x00], [0x00]]                          # RDLR's low byte is 0 either way


# ---------------------------------------------------------------- 19: the host registers' bytes

def _changes(log):
    """Cycles in which the logged value changed."""
    return [log[i][0] for i in range(1, len(log)) if log[i][1] != log[i - 1][1]]


@pytest.mark.parametrize("reg, fields", [
    (kh.R_CAP_BUF, ("cap_base", "cap_len")),
    (kh.R_REP_BUF, ("rep_base", "rep_len")),
])
def test_buf_registers_on_a_256_word_tile(reg, fields):
    # 19: "CAP_BUF and REP_BUF take two bytes, written together when byte 1
    # completes"; Q17: a one-byte write changes nothing, bytes 2 on ignored;
    # 10.4 at 0.6.1: base, length, period 2.
    m = KeyerN(3, mem512=HYBRID)
    logs = {0: [], 1: []}

    def on_cycle(chip):
        for k in (0, 1):
            cr = chip.tiles[k].cr
            logs[k].append((chip.cycle, tuple(getattr(cr, f) for f in fields)))
    h1, h0 = host(m, 1, on_cycle), host(m, 0, on_cycle)

    async def seq():
        out = {}
        await h1.write(reg, [0x40, 0x10])
        await h0.write(reg, [0x40, 0x10])
        out["two"] = (await h1.read(reg, 4), await h0.read(reg, 4))
        await h1.write(reg, [0x22])
        await h0.write(reg, [0x22])
        out["one"] = (await h1.read(reg, 4), await h0.read(reg, 4))
        await h1.write(reg, [0x30, 0x05, 0x03, 0x77])
        await h0.write(reg, [0x30, 0x05, 0x03, 0x77])
        out["four"] = (await h1.read(reg, 6), await h0.read(reg, 6))
        return out
    out = run(seq())
    assert out["two"] == ([0x40, 0x10, 0x40, 0x10], [0x40, 0x10, 0x00, 0x00])
    # one byte: nothing on the 256-word tile; base <= {0, 0x22} on the 512 (10.3, D-077)
    assert out["one"] == ([0x40, 0x10, 0x40, 0x10], [0x22, 0x10, 0x00, 0x00])
    # four bytes: 0.6.1 takes bytes 0 and 1; 0.7 takes byte 2's bit 8s (base 0x130, len 0x105)
    assert out["four"] == ([0x30, 0x05, 0x30, 0x05, 0x30, 0x05], [0x30, 0x05, 0x03, 0x00, 0x30, 0x05])
    assert tuple(getattr(m.tiles[1].cr, f) for f in fields) == (0x30, 0x05)
    assert tuple(getattr(m.tiles[0].cr, f) for f in fields) == (0x130, 0x105)
    # timing: on the 256-word tile base and length change in the same cycle,
    # twice (the two-byte write and the four-byte one); on the 512-word tile
    # each written byte lands on its own
    assert len(_changes(logs[1])) == 2
    assert len(_changes(logs[0])) == 6                      # 0x40, 0x10; 0x22; 0x30, 0x05, the bit 8s
    before = [v for c, v in logs[1]]
    assert (0x40, 0x00) not in before and (0x00, 0x10) not in before


def test_cap_cfg_on_a_256_word_tile():
    # Q17 (resolution 17; D-077 keeps it for CAP_CFG): written once, at byte 1
    m = KeyerN(3, mem512=HYBRID)
    h = host(m, 1)

    async def seq():
        await h.write(kh.R_CAP_CFG, [0xC4, 0xA5])
        a = await h.read(kh.R_CAP_CFG, 4)
        await h.write(kh.R_CAP_CFG, [0x31])
        return a, await h.read(kh.R_CAP_CFG, 2)
    a, b = run(seq())
    assert a == [0xC4, 0xA5, 0xC4, 0xA5]
    assert b == [0xC4, 0xA5]


def test_pc_and_imem_addr_on_a_256_word_tile():
    # 10.3 at 0.6.1: PC0/PC1 and IMEM_ADDR take byte 0, byte 1 ignored;
    # reads: the value, then 0
    m = KeyerN(3, mem512=HYBRID)
    h = host(m, 1)

    async def seq():
        await h.write(kh.R_PC1, [0x9C, 0x01])
        await h.write(kh.R_IMEM_ADDR, [0xFE, 0x01])
        a = (await h.read(kh.R_PC1, 4), await h.read(kh.R_IMEM_ADDR, 4))
        await h.write(kh.R_IMEM_DATA, [0x11, 0x22, 0x33, 0x44, 0x55, 0x66])     # 0xFE, 0xFF, wraps to 0
        b = await h.read(kh.R_IMEM_ADDR, 2)
        return a, b
    a, b = run(seq())
    assert a == ([0x9C, 0, 0x9C, 0], [0xFE, 0, 0xFE, 0])
    assert b == [0x01, 0]
    t = m.tiles[1]
    assert (t.imem[0xFE], t.imem[0xFF], t.imem[0]) == (0x2211, 0x4433, 0x6655)
    assert t.threads[1].pc == 0x9C


# ---------------------------------------------------------------- against the reference models

_CR_CFG = keyersim.CaptureReplay.CONFIG
_CFG_REGS = (kh.R_CAP_CFG, kh.R_CAP_BUF, kh.R_REP_BUF)


def _cfg_state(m, core):
    """Tile `core`'s snapshot(), and whether a CAP_CFG, CAP_BUF or REP_BUF
    write is in flight at its host interface (from the cycle that acts on
    CS_n low to the one that acts on CS_n high). keyer-s0's Keyer-N fixture
    writes these byte by byte (its TileHost's choice, Q26 (c)); a 256-word
    tile writes them when byte 1 completes (Q17, 19). Inside such a write
    the configuration, and the capture's `cap_prev` sampled under the new
    mask, may differ between the two for a few cycles; outside it every
    field must agree."""
    h = m.hosts[core]
    busy = h.in_txn and h.cmd is not None and h.cmd & 0x80 and (h.cmd & 0x7F) in _CFG_REGS
    return bool(busy), snapshot(m.tiles[core])


def _masked(snap):
    cr = list(snap[11])
    for i in range(len(_CR_CFG)):
        cr[i] = None
    cr[_CR.index("cap_prev")] = None
    return snap[:11] + (tuple(cr),) + snap[12:]


def _same_state(a, b):
    """Compare two _cfg_state logs: every field, except inside a
    configuration write and the cycle after it (_cfg_state)."""
    assert len(a) == len(b)
    window = 0
    for i, ((ba, sa), (bb, sb)) in enumerate(zip(a, b)):
        window = 2 if (ba or bb) else max(0, window - 1)
        if window:
            assert _masked(sa) == _masked(sb), "cycle %d (configuration write)" % i
        else:
            assert sa == sb, "cycle %d" % i
    assert window == 0


def _fw(name):
    with open(os.path.join(HERE, "..", "fw", name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 60000000})
    return keyerasm.to_list(words, size=max(words) + 1), syms


async def _seq_256(h, chip):
    """Everything a host does to one tile, with no constraint (19): OWN of
    the outputs to the tile, a program that wraps every way, PCs, FIFOs,
    pins, a capture and a replay through two-byte CAP_BUF and REP_BUF
    writes, and reads past every pattern (ID two bytes, CAP_BUF, REP_BUF,
    CR_COUNT, PC four)."""
    k = h.core
    log = []
    await h.own([1 << k] * keyersim_n.OWN_BYTES)
    log.append(await h.read(kh.R_ID, 4))
    await h.stop()
    await h.load_program(image_of(WRAP, 256))
    log.append(await h.read_program(0xF0, 16))
    await h.set_pc(0, 250)
    await h.run(1)
    await h.wait_halted(0)
    log.append((await h.pop(0), await h.read(kh.R_PC0, 4), await h.read(kh.R_STAT, 2)))
    words, syms = _fw("uart.s")
    await h.load_program(words)
    await h.set_pc(0, 0)
    await h.set_pc(1, syms["rx_init"])
    log.append((await h.get_pc(0), await h.read(kh.R_PC1, 4), await h.read(kh.R_IMEM_ADDR, 4)))
    await h.run(0b11)
    await h.push(0, [0x55, 0xA3, 0x0F])
    await h.t.idle(3000)
    log.append((await h.levels(), await h.status(), await h.pins(), await h.pinout()))
    log.append(await h.pop(0) + await h.pop(1))
    await h.stop()
    await h.soft_reset(0b11)
    wave = [(0, 0x4), (5, 0xC), (3, 0x8), (9, 0x0), (40, 0x4), (2, 0xC), (7, 0x0)]
    await h.replay_load(wave, base=0xF8)                     # words 248 to 254
    await h.replay_config(group=4, mask=0xC, base=0xF8, length=len(wave))
    await h.capture_config(group=4, mask=0xC, trigger_pattern=0x4, trigger_mask=0xC, base=0xC0, length=len(wave))
    await h.capture_arm()
    await h.replay_start()
    for _ in range(50):
        if (await h.cr_status())["capture_done"]:
            break
        await h.t.idle(50)
    log.append(await h.cr_status())
    log.append([await h.read(r, 5) for r in (kh.R_CR_COUNT, kh.R_CAP_BUF, kh.R_REP_BUF, kh.R_CAP_CFG)])
    log.append(await h.read_program(0xC0, 7))
    await h.replay_config(group=4, mask=0xC, base=0xC0, length=0)
    await h.replay_start()
    await h.t.idle(400)
    log.append((await h.cr_status(), await h.read(kh.R_CR_COUNT, 4), await h.read(kh.R_MCID, 1)))
    return log


def _lockstep(chips, core, seq, compare):
    """Run seq on every chip through tile `core`, recording the pads during
    every cycle and compare(chip) before every step."""
    out = []
    for chip in chips:
        chip.pads_seen, chip.state_seen = [], []

        def on_cycle(m):
            m.pads_seen.append(m.pads())
            m.state_seen.append(compare(m))
        out.append(run(seq(host(chip, core, on_cycle), chip)))
    return out


@pytest.mark.parametrize("core", [1, 2])
def test_a_256_word_tile_is_keyer_s0_s_tile(core):
    """19: "The tile's outputs equal those of keyer-s0's tile at every pin,
    in every cycle, for every input, MISO included." The same host sequence
    on the hybrid and on keyer-s0's Keyer-N model (tools/legacy/
    keyersim_n_v061.py, ISA version 3): every byte read, the pads in every
    cycle (MISO included), the tile's state in every cycle and its trace."""
    _, simn = keyersim_s0.load()
    hyb, s0 = KeyerN(3, trace=True, mem512=HYBRID), simn.KeyerN(3, trace=True)
    a, b = _lockstep((hyb, s0), core, _seq_256, lambda m: _cfg_state(m, core))
    assert a == b
    assert a[0] == [keyersim_n.ID_BYTE, 3, keyersim_n.ID_BYTE, 3]
    assert a[2][0] == [0xA5, 0xB6, 0xC7, 0xD8]
    assert a[7][0][:2] == [7, 7]                             # the capture recorded the 7 entries
    assert hyb.cycle == s0.cycle and len(hyb.pads_seen) == hyb.cycle
    assert hyb.pads_seen == s0.pads_seen
    assert hyb.pad_events == s0.pad_events
    _same_state(hyb.state_seen, s0.state_seen)
    th, ts = hyb.tiles[core], s0.tiles[core]
    assert snapshot(th) == snapshot(ts)                      # configuration included, at the end
    assert _trace(th) == _trace(ts) and th.pin_events == ts.pin_events
    assert th.imem == ts.imem
    assert any(e[1] & 0x0C for e in hyb.pad_events)         # the replay reached uo2/uo3 on the pads


async def _seq_512(h, chip):
    """Tile 0 of the hybrid: a program above word 255, nine-bit PCs and
    buffers (CAP_BUF and REP_BUF with byte 2), ID and the patterns of 10.4."""
    log = []
    log.append(await h.read(kh.R_ID, 4))
    await h.stop()
    words, syms, _ = keyerasm.assemble("""
        jmp far
    .org 0x1A0
    far: ldi r0, 0x5A
         push r0
         set 18
         call sub
         clr 18
         halt
    .org 0x1F0
    sub: rdlr r1
         push r1
         ret
    """)
    img = keyerasm.to_list(words)
    await h.load_program(img)
    await h.set_pc(0, 0)
    await h.run(1)
    await h.wait_halted(0)
    log.append((await h.pop(0), await h.read(kh.R_PC0, 4)))
    await h.set_pc(1, 0x1F0)
    log.append((await h.get_pc(1), await h.read(kh.R_PC1, 4), await h.read(kh.R_IMEM_ADDR, 4)))
    wave = [(0, 0x4), (5, 0xC), (3, 0x8), (9, 0x0), (40, 0x4), (2, 0xC), (7, 0x0)]
    await h.replay_load(wave, base=0x120)
    await h.replay_config(group=4, mask=0xC, base=0x120, length=len(wave))
    await h.capture_config(group=4, mask=0xC, trigger_pattern=0x4, trigger_mask=0xC, base=0x1C0, length=len(wave))
    await h.capture_arm()
    await h.replay_start()
    for _ in range(50):
        if (await h.cr_status())["capture_done"]:
            break
        await h.t.idle(50)
    log.append([await h.read(r, 5) for r in (kh.R_CR_COUNT, kh.R_CAP_BUF, kh.R_REP_BUF, kh.R_CAP_CFG)])
    log.append(await h.read_program(0x1C0, 7))
    return log


def test_the_512_word_tile_is_the_current_tile():
    """19: "A tile with 512 words is a tile of this document." Tile 0 of
    the hybrid against tile 0 of the all-512 model: bytes, pads, state and
    trace, cycle for cycle; tiles 1 and 2 stay at reset in both."""
    hyb, ref = KeyerN(3, trace=True, mem512=HYBRID), KeyerN(3, trace=True)
    a, b = _lockstep((hyb, ref), 0, _seq_512, lambda m: snapshot(m.tiles[0]))
    assert a == b
    assert a[0] == [keyersim_n.ID_BYTE, 5, keyersim_n.ID_BYTE, 5]
    assert a[1][0] == [0x5A, 0xA4]                           # LR = 0x1A4 (CALL at 0x1A3)
    assert a[2][1] == [0xF0, 1, 0xF0, 1]
    assert a[3][1][:3] == [0xC0, 7, 1]                       # CAP_BUF base 0x1C0
    assert hyb.pads_seen == ref.pads_seen and hyb.pad_events == ref.pad_events
    assert hyb.state_seen == ref.state_seen
    assert _trace(hyb.tiles[0]) == _trace(ref.tiles[0])
    assert hyb.tiles[0].imem == ref.tiles[0].imem
    for k in (1, 2):
        assert not any(hyb.tiles[k].imem) and not hyb.tiles[k].trace
        assert not any(t.running for t in hyb.tiles[k].threads)


def test_the_front_end_does_not_depend_on_the_sizes():
    # 19: sections 16 and 18 unchanged. MCID, OWN, PASS, LOOP and CORESEL
    # read the same on the hybrid and the all-512 model.
    outs = []
    for mask in (HYBRID, None):
        m = KeyerN(3, mem512=mask)
        h = kh.KeyerHost(ModelTransport(m))

        async def seq():
            await h.write(kh.R_OWN, [1, 2, 4, 3, 0, 7, 1, 1, 2, 2, 4, 4, 0, 1])
            await h.write(0x74, [0x85, 0, 0xC9])
            await h.write(0x75, [0x82])
            await h.write(kh.R_CORESEL, [0b110])
            return [await h.read(r, 16) for r in (kh.R_CORESEL, kh.R_OWN, kh.R_MCID, 0x74, 0x75, kh.R_IRQSRC)]
        outs.append((run(seq()), m.pads()))
    assert outs[0] == outs[1]
    assert outs[0][0][2][:3] == [3, keyersim_n.FE_VERSION, 0]


def test_synchronised_start_of_a_512_and_a_256_word_tile():
    # 16.2: with tiles 0 and 1 selected, one CTRL write starts both in the
    # same cycle; within words 0 to 255 they run the same program alike (17)
    m = KeyerN(3, trace=True, mem512=HYBRID)
    words, _ = _fw("uart.s")
    h = kh.KeyerHost(kh.CoreSelect(ModelTransport(m), 0b011))

    async def seq():
        await h.load_program(words)
        await h.set_pc(0, 0)
        await h.run(1)
        await h.t.idle(500)
    run(seq())
    t0, t1 = m.tiles[0], m.tiles[1]
    assert t0.trace and _trace(t0) == _trace(t1)


def test_without_tile_hosts_each_tile_has_its_own_model_api():
    """For the cocotb lockstep (tile_hosts=False), which mirrors the RTL's
    host pulses into tiles[k]: a 512-word tile takes 0.7's byte-level
    calls, a 256-word tile 0.6.1's whole-word calls (keyersim_s0)."""
    m = KeyerN(3, mem512=HYBRID, tile_hosts=False)
    assert m.hosts == [] and [t.mem_words for t in m.tiles] == [512, 256, 256]
    t0, t1 = m.tiles[0], m.tiles[1]
    assert hasattr(t0, "host_pc_byte") and hasattr(t0, "host_cap_buf_byte")
    assert not hasattr(t1, "host_pc_byte") and not hasattr(t1, "host_cap_buf_byte")
    m.step()
    assert t1.host_set_pc(0, 0x1F3) and t1.threads[0].pc == 0xF3          # 8-bit PC
    assert t0.host_set_pc(0, 0x1F3) and t0.threads[0].pc == 0x1F3
    t1.host_cap_buf(0x0740)
    t1.host_rep_buf(0x0541)
    assert (t1.cr.cap_base, t1.cr.cap_len, t1.cr.rep_base, t1.cr.rep_len) == (0x40, 7, 0x41, 5)
    t1.imem[0] = E("HALT")
    t1.host_set_pc(0, 0)
    t1.host_run(0, True)
    m.run(6)
    assert t1.threads[0].halted and m.tile_ui(1) & 4                     # sel = 1: tile 1 sees CS_n high
