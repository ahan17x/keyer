"""Crossbar v2 of the Keyer-N golden model (tools/keyersim_n.py) against
SEMANTICS 0.8 section 18 (DECISIONS D-071 stage 2, D-073): PASS (0x74),
LOOP (0x75), the crossbar's synchroniser, pass-through with XOR, loopback,
front-end version 2, the properties of 18.4 and the lineage of 18.5.
Run: python3 -m pytest tools/test_xbar_v2.py -q

Every expected value is computed here from the SEMANTICS text quoted next
to it, not from the model. The 0.6.1 model (section 16 only) is
tools/legacy/keyersim_n_v061_xbar2.py, a byte-identical copy of
tools/keyersim_n.py at branch `multi` (`keyer-s0`'s front end); 18.4 and
18.5 are checked against it on random traffic.

Cycle convention (tools/test_keyersim_n.py): what is set before step() of
cycle c is on the pads during c; m.pads(), m.xs(), m.tile_ui(k) describe
the coming cycle.
"""

import functools
import importlib.util
import os
import random
import sys

import pytest

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import keyersim_n as kn  # noqa: E402
from keyersim_n import KeyerN, OWN_PINS, own_pin  # noqa: E402
from test_keyersim_n import Spi, host, run  # noqa: E402

CORESEL, IRQSRC, OWN, MCID, PASS, LOOP = 0x70, 0x71, 0x72, 0x73, 0x74, 0x75
UIO_OUT = (0, 3, 7)                 # uio pins used as outputs below
UO_OUT = (18, 20, 23)               # uo2, uo4, uo7 (firmware pins 16 + q)


@functools.lru_cache(maxsize=None)
def legacy():
    """The 0.6.1 model, loaded from its file (tools/legacy has no package).
    Its tile host interface lands an IRQEN write at the end of e + 4, like
    every other write; SEMANTICS 0.12.1 (10.2, 10.3, D-096, BUGS 132) says
    every tile kind registers it at the end of e + 3, so section 16's chip,
    the reference of 18.4 and 18.5, does too. The file stays a byte copy;
    its KeyerN builds `TileHost` by name, which is rebound here to the
    fixture's class behind the current model's IrqenAtByteEnd."""
    path = os.path.join(TOOLS, "legacy", "keyersim_n_v061_xbar2.py")
    spec = importlib.util.spec_from_file_location("keyersim_n_v061_xbar2", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.TileHost = type("TileHost", (kn.IrqenAtByteEnd, mod.TileHost), {})
    return mod


def pad16(m):
    """pad(c)[15:0] of 5.1 for the coming cycle: uio pad levels, ui pads."""
    return m.uio_level() | ((m.ext_ui & 0xFF) << 8)


def out_bit(m, pin):
    """(level driven, oe) of output pin `pin` on the pads, coming cycle."""
    uo, out, oe = m.pads()
    if pin < 8:
        return (out >> pin) & 1, (oe >> pin) & 1
    return (uo >> (pin - 16)) & 1, 1


def set_ext_input(m, src, v):
    """Drive input pin src (0-15) from outside: a released uio pad's level
    or a ui pad."""
    if src < 8:
        m.ext_uio = (m.ext_uio & ~(1 << src) & 0xFF) | (v << src)
    else:
        b = src - 8
        m.ext_ui = (m.ext_ui & ~(1 << b) & 0xFF) | (v << b)


def poke_tiles(m, rng, uio=True, uo=True):
    """Random drive registers on every tile (tiles not running, so step()
    keeps them). od_mask stays 0, so uio_out & od_mask = 0 (5.3)."""
    for t in m.tiles:
        if uio:
            t.uio_out, t.uio_oe = rng.randrange(256), rng.randrange(256)
        if uo:
            t.uo_out = rng.randrange(64) << 2


# ---------------------------------------------------------------- 18, 16.2: registers

@pytest.mark.parametrize("n", [1, 2, 3, 8])
def test_reset_values_and_mcid_version_2(n):
    # 18: "Both registers reset to 0"; 16.2 (0.8): MCID is N, then 2, then 0
    m = KeyerN(n)
    assert m.pass_ == [0] * 24 and m.loop == [0] * 5
    assert m.xs() == 0
    h = host(m)
    assert run(h.read(PASS, 16)) == [0] * 16
    assert run(h.read(LOOP, 7)) == [0] * 7
    assert run(h.read(MCID, 4)) == [n, 2, 0, 0]
    assert run(h.mcid()) == (n, 2)
    run(h.passthru([0xFF] * 14))
    run(h.loop([0xFF] * 5))
    m.reset()                                        # 3.1, 18: back to 0 on rst_n
    assert m.pass_ == [0] * 24 and m.loop == [0] * 5 and m.xs() == 0


def test_pass_bytes_land_at_end_of_e_plus_4_and_read_back_as_written():
    # 18: "data byte i (i = 0..13) sets pass[pin(i)] to the byte, at the end
    # of e + 4 of that byte; bytes from 14 on ignored"; "Unused bits are
    # stored and read back as written"; read: pass[pin(i)], then 0
    rng = random.Random(18)
    vals = [rng.randrange(1, 256) | 0x30 for _ in range(14)] + [0xFF, 0xAA]   # bits 5:4 unused
    m = KeyerN(2)
    spi = Spi(m)
    spi.steps(5)
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, list(mm.pass_))
    spi.write(PASS, vals)
    for i in range(14):
        e, p = spi.rise8[1 + i], own_pin(i)
        assert rec[e + 4][p] == 0, i                 # still old while asserted
        assert rec[e + 5][p] == vals[i], i           # landed at the end of e + 4
    assert [m.pass_[p] for p in range(24) if p not in OWN_PINS] == [0] * 10
    spi.on_cycle = None
    assert spi.read(PASS, 18) == vals[:14] + [0] * 4
    assert run(host(m).passthru()) == vals[:14]


def test_loop_bytes_land_at_end_of_e_plus_4_and_read_back_as_written():
    # 18: LOOP data byte j (0..4) sets loop[j] at the end of e + 4, bytes
    # from 5 on ignored; read loop[j] for j = 0..4, then 0; bits 6:3 unused
    vals = [0xF8, 0x79, 0x8A, 0x33, 0xC7, 0xFF, 0x81]
    m = KeyerN(2)
    spi = Spi(m)
    spi.steps(5)
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, list(mm.loop))
    spi.write(LOOP, vals)
    for j in range(5):
        e = spi.rise8[1 + j]
        assert rec[e + 4][j] == 0 and rec[e + 5][j] == vals[j], j
    assert m.loop == vals[:5]
    spi.on_cycle = None
    assert spi.read(LOOP, 8) == vals[:5] + [0, 0, 0]


def test_pass_takes_effect_on_the_pad_from_e_plus_5():
    m = KeyerN(2)
    m.ext_ui |= 0x08                                 # ui3 = pin 11 high
    spi = Spi(m)
    spi.steps(5)
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, mm.pads())
    spi.write(PASS, [0x80 | 11])                     # uio0 <- pin 11
    e = spi.rise8[1]
    assert rec[e + 4][1:] == (0, 0)                  # tile 0's uio0: released
    assert rec[e + 5][1:] == (1, 1)                  # passed through: oe 1, xs[11] = 1


def test_tiles_treat_pass_and_loop_as_others():
    # 18: "they treat 0x74 and 0x75 as others" (written: ignored, read: 0)
    m = KeyerN(2)
    h = host(m)
    run(h.coresel(0b11))                             # both tiles hear the transactions
    before = [(t.uio_out, t.uio_oe, t.od_mask, t.irq_en, t.uo_out) for t in m.tiles]
    run(h.passthru([0x9B] * 14))
    run(h.loop([0x86] * 5))
    assert [(t.uio_out, t.uio_oe, t.od_mask, t.irq_en, t.uo_out) for t in m.tiles] == before
    assert run(h.read(PASS, 15)) == [0x9B] * 14 + [0]    # no tile adds a bit (16.2: OR)
    assert run(h.read(LOOP, 6)) == [0x86] * 5 + [0]


# ---------------------------------------------------------------- 18.1 synchroniser

def test_crossbar_synchroniser_is_the_pad_two_cycles_back():
    # 18.1: xs(c)[s] = pad(c - 2)[s], 0 for cycles 0 and 1
    rng = random.Random(181)
    m = KeyerN(2)
    m.ext_uio, m.ext_ui = 0xFF, 0xFC                 # every pad high from cycle 0 (CS_n high)
    hist = []
    for c in range(400):
        m.ext_ui = 0x04 | (rng.randrange(32) << 3)
        m.ext_uio = rng.randrange(256)
        if c % 7 == 0:
            poke_tiles(m, rng, uo=False)             # tile 0 owns uio: its drive is the pad
        assert m.xs() == (hist[c - 2] if c >= 2 else 0), c
        hist.append(pad16(m))
        m.step()


# ---------------------------------------------------------------- 18.2 pass-through

@pytest.mark.parametrize("src", range(16))
def test_pass_through_latency_is_exactly_two_cycles(src):
    # 18.2: "a level that appears on the source pad in cycle e appears on P
    # in cycle e + 2 (two cycles of latency, no more and no less)", for
    # uio and uo outputs; uio_oe = 1; x = 0 so the owner's bit is ignored.
    # The host interface stays quiet: SCK (8) and MOSI (9) move only with
    # CS_n high, CS_n (10) only with SCK low, so no byte is ever clocked.
    rng = random.Random(1000 + src)
    m = KeyerN(2)
    outs = [p for p in UIO_OUT + UO_OUT if p != src]
    for p in outs:
        m.pass_[p] = 0x80 | src
    hist = []
    for c in range(300):
        v = rng.randrange(2) if rng.random() < 0.4 else (hist[-1] >> src & 1 if hist else 1)
        set_ext_input(m, src, v)
        if src != 10:
            m.ext_ui |= 0x04                         # CS_n high: SCK and MOSI wiggles are ignored
        if src == 10:
            m.ext_ui &= ~0x03 & 0xFF                 # CS_n wiggles with SCK low: no byte
        poke_tiles(m, rng)                           # the owner (tile 0) moves: x = 0, ignored
        for p in outs:
            want = (hist[c - 2] >> src) & 1 if c >= 2 else 0
            assert out_bit(m, p) == (want, 1), (c, p)
        hist.append(pad16(m))
        m.step()
    # a one-cycle pulse stays one cycle long, two cycles later
    assert any(hist[c - 1] >> src & 1 != hist[c] >> src & 1 != hist[c + 1] >> src & 1
               for c in range(1, len(hist) - 1))


def test_xor_flips_exactly_the_exclusive_owners_one_cycles():
    # 18.2: b(c) = the exclusive owner's output bit (uio_out_k[p], uo_k[q])
    # when x = 1; the pin is xs[src] XOR b; other tiles do not matter
    rng = random.Random(182)
    m = KeyerN(3)
    m.own[3] = 0b100                                 # uio3: tile 2 alone
    m.own[20] = 0b010                                # uo4: tile 1 alone
    m.pass_[3] = 0xC0 | 11                           # x = 1, src ui3
    m.pass_[20] = 0xC0 | 12                          # x = 1, src ui4
    m.pass_[0] = 0x40 | 11                           # en = 0: not passed (16.3)
    hist, flips = [], 0
    for c in range(500):
        m.ext_ui = 0x04 | (rng.randrange(32) << 3)
        poke_tiles(m, rng)
        xs = m.xs()
        assert xs == (hist[c - 2] if c >= 2 else 0)
        b3 = (m.tiles[2].uio_out >> 3) & 1
        b20 = (m.tiles[1].uo_out >> 4) & 1
        assert out_bit(m, 3) == (((xs >> 11) & 1) ^ b3, 1), c
        assert out_bit(m, 20) == (((xs >> 12) & 1) ^ b20, 1), c
        assert out_bit(m, 0) == (m.tiles[0].uio_out & 1, m.tiles[0].uio_oe & 1), c
        flips += b3
        hist.append(pad16(m))
        m.step()
    assert 100 < flips < 400


def test_xor_bit_clear_ignores_the_owner():
    rng = random.Random(1821)
    m = KeyerN(2)
    m.own[19] = 0b10
    m.pass_[19] = 0x80 | 13                          # x = 0
    hist = []
    for c in range(200):
        m.ext_ui = 0x04 | (rng.randrange(32) << 3)
        poke_tiles(m, rng)
        assert out_bit(m, 19)[0] == ((m.xs() >> 13) & 1), c
        hist.append(pad16(m))
        m.step()


def test_owner_uio_oe_is_ignored_and_the_pin_is_driven():
    # 18.2: "uio_oe[p] = 1"; "The owner's uio_oe_k is ignored on a
    # passed-through pin", open-drain or push-pull, driving or released
    m = KeyerN(2)
    m.pass_[5] = 0xC0 | 13
    m.ext_ui = 0x04 | (1 << 5)                       # ui5 high
    m.ext_uio = 0x00                                 # nothing outside pulls the pad up
    t0 = m.tiles[0]
    for od, out, oe in ((0, 0, 0), (0, 0, 1 << 5), (1 << 5, 0, 0), (1 << 5, 0, 1 << 5), (0, 1 << 5, 0)):
        t0.od_mask, t0.uio_out, t0.uio_oe = od, out, oe
        m.step()
        m.step()
        m.step()
        want = 1 ^ ((out >> 5) & 1)                  # xs[13] = 1 XOR uio_out_0[5]
        assert out_bit(m, 5) == (want, 1), (od, out, oe)
        assert (m.uio_level() >> 5) & 1 == want      # the pad follows the drive


def test_unowned_pin_passes_the_source_through_unchanged():
    # 18.2: O empty, so b = 0 whatever x: "An unowned pin passes the source
    # through unchanged"; for a uio pin also uio_oe = 1 (16.3 would release it)
    rng = random.Random(1822)
    m = KeyerN(2)
    for p in (1, 22):
        m.own[p] = 0
        m.pass_[p] = 0xC0 | 14
    hist = []
    for c in range(200):
        m.ext_ui = 0x04 | (rng.randrange(32) << 3)
        poke_tiles(m, rng)
        want = (hist[c - 2] >> 14) & 1 if c >= 2 else 0
        assert out_bit(m, 1) == (want, 1) and out_bit(m, 22) == (want, 1), c
        hist.append(pad16(m))
        m.step()


def _xbar16(m):
    """Section 16.3, computed here from the table, for a pin that is not
    passed through: (uio_out, uio_oe, uo[7:2])."""
    out = oe = uo = 0
    for p in range(8):
        own = [t for t in m.tiles if m.own[p] >> t.k & 1]
        if len(own) == 1:
            out |= own[0].uio_out & (1 << p)
            oe |= own[0].uio_oe & (1 << p)
        elif len(own) > 1 and any(t.uio_oe >> p & 1 and not t.uio_out >> p & 1 for t in own):
            oe |= 1 << p
    for q in range(2, 8):
        own = [t for t in m.tiles if m.own[q + 16] >> t.k & 1]
        if own and all(t.uo_out >> q & 1 for t in own):
            uo |= 1 << q
    return out, oe, uo


def test_shared_pins_ignore_pass():
    # 18.2: "If en = 0, or O has two or more bits (a shared pin), the pin is
    # as in 16.3"; 18.4: "a shared pin is never driven high, passed through or not"
    rng = random.Random(1823)
    for n in (2, 3, 8):
        m = KeyerN(n)
        for p in OWN_PINS:
            m.own[p] = rng.choice([x for x in range(1 << n) if bin(x).count("1") >= 2])
            m.pass_[p] = rng.randrange(256) | 0x80
        for c in range(200):
            m.ext_ui = 0x04 | (rng.randrange(32) << 3)
            m.ext_uio = rng.randrange(256)
            poke_tiles(m, rng)
            uo, out, oe = m.pads()
            assert (out, oe, uo & 0xFC) == _xbar16(m), (n, c)
            assert out == 0                          # never driven high
            m.step()


# ---------------------------------------------------------------- 18.3 loopback

def _drive_uo(m, rng, q):
    """Move uo[q]: q >= 2 from its owner, q = 1 from the IRQs, q = 0 from
    the front end's MISO register (10.1, held by SpiPort while idle)."""
    if q >= 2:
        poke_tiles(m, rng)
    elif q == 1:
        for t in m.tiles:
            t.irq_en = rng.choice([0x00, 0x10])      # 0x10: inbox 0 empty, true here (11)
    else:
        m.fe.miso_q = rng.randrange(2)


@pytest.mark.parametrize("q", range(8))
@pytest.mark.parametrize("j", range(5))
def test_loop_gives_every_tile_uo_q_of_the_same_cycle(j, q):
    # 18.3: if en, every tile receives as ui[3 + j] the crossbar's uo[q]
    # during the same cycle in place of the pad; its own synchroniser
    # applies, so level[11 + j] shows it two cycles later. The other inputs
    # are as in 16.1 (pads, cs_k).
    rng = random.Random(100 * j + q)
    m = KeyerN(3)
    m.own[19] = 0b010                                # uo3 belongs to tile 1, the others to tile 0
    m.loop[j] = 0x80 | 0x78 | q                      # unused bits 6:3 set
    uo_hist, ui_hist = [], []
    for c in range(160):
        m.ext_ui = 0x04 | (rng.randrange(32) << 3)
        _drive_uo(m, rng, q)
        uo = m.pads()[0]
        want = (uo >> q) & 1
        for k in range(3):
            ui = m.tile_ui(k)
            assert (ui >> (3 + j)) & 1 == want, (c, k)
            others = 0xF8 & ~(1 << (3 + j))
            assert ui & others == m.ext_ui & others
            assert ui & 3 == m.ext_ui & 3 and (ui >> 2) & 1 == m.tile_cs(k)
        if c >= 2:
            for t in m.tiles:
                assert (t.level() >> (11 + j)) & 1 == (uo_hist[c - 2] >> q) & 1, c
                assert t.level() & 0xF800 & ~(1 << (11 + j)) == (ui_hist[c - 2] << 8) & 0xF800 & ~(1 << (11 + j))
        uo_hist.append(uo)
        ui_hist.append(m.ext_ui)
        m.step()
        for k, t in enumerate(m.tiles):                # what step() handed the tile
            assert (t.ext_ui >> (3 + j)) & 1 == want
    assert len(set((u >> q) & 1 for u in uo_hist)) == 2      # uo[q] did move


def test_loop_disabled_and_ui_0_to_2_never_looped():
    # 18.3: en = 0: the pad; "The host interface's pins ui[0..2] are never looped back"
    rng = random.Random(183)
    m = KeyerN(2)
    m.loop[:] = [0x07, 0x06, 0x05, 0x04, 0x03]       # en = 0 everywhere
    for c in range(100):
        m.ext_ui = rng.randrange(256) | 0x04
        poke_tiles(m, rng)
        for k in range(2):
            assert m.tile_ui(k) == ((m.ext_ui & 0xFB) | (m.tile_cs(k) << 2))
        m.step()
    m.loop[:] = [0x80 | q for q in (2, 3, 4, 5, 7)]  # every loop on
    for c in range(100):
        m.ext_ui = rng.randrange(256) | 0x04
        poke_tiles(m, rng)
        uo = m.pads()[0]
        for k in range(2):
            ui = m.tile_ui(k)
            assert ui & 3 == m.ext_ui & 3 and (ui >> 2) & 1 == m.tile_cs(k)
            assert [(ui >> (3 + j)) & 1 for j in range(5)] == [(uo >> q) & 1 for q in (2, 3, 4, 5, 7)]
        m.step()


def test_loop_of_miso_during_a_real_read():
    # q = 0 gives MISO: an OWN read on N = 8 with tile 7 owning pins puts
    # ones on MISO; every tile's ui3 equals uo[0] in every cycle
    m = KeyerN(8)
    spi = Spi(m)
    spi.steps(5)
    spi.write(LOOP, [0x80])                          # ui3 <- uo[0]
    spi.write(OWN, [0xFF, 0x80, 0x81])
    seen = []
    spi.on_cycle = lambda mm: seen.append((mm.pads()[0] & 1, [mm.tile_ui(k) >> 3 & 1 for k in range(8)]))
    assert spi.read(OWN, 3) == [0xFF, 0x80, 0x81]
    assert sum(u for u, _ in seen) > 10
    assert all(ts == [u] * 8 for u, ts in seen)


def test_loop_of_irq_from_a_halted_tile_reaches_firmware():
    # q = 1 gives IRQ: tile 1 halts with IRQEN on halted[0]; tile 0 waits on
    # ui4 (pin 12) looped from uo[1] and then sets uo2 (pin 18)
    m = KeyerN(2)
    p0, _ = keyerasm.assemble("wt1 ui4\nset uo2\nhalt\n")[:2]
    p1, _ = keyerasm.assemble("delay 40\nhalt\n")[:2]
    h0, h1, h = host(m, core=0), host(m, core=1), host(m)
    run(h0.load_program(keyerasm.to_list(p0)))
    run(h1.load_program(keyerasm.to_list(p1)))
    run(h1.irq_enable(0x04))
    run(h.loop([0, kh.loop_byte(1)]))
    run(h0.run(1))
    run(h.t.idle(20))
    assert m.pads()[0] & 0x04 == 0                   # tile 0 still waiting
    run(h1.run(1))
    run(h.t.idle(200))
    assert m.tiles[1].threads[0].halted and m.pads()[0] & 0x02
    assert m.pads()[0] & 0x04 and m.tiles[0].threads[0].halted


def test_loop_of_a_pin_passed_through_from_the_same_input_is_not_a_loop():
    # 18.1 samples the pad, 18.3 replaces only what the tiles receive: with
    # uo5 passed through from ui3 (pin 11) and ui3 looped from uo5, the
    # tiles get the outside ui3 pad of two cycles earlier (xs), and read it
    # four cycles late. No combinational path (see keyersim_n's docstring).
    rng = random.Random(1830)
    m = KeyerN(2)
    m.pass_[21] = 0x80 | 11
    m.loop[0] = 0x80 | 5
    ext = []
    for c in range(200):
        m.ext_ui = 0x04 | (rng.randrange(2) << 3)
        ext.append((m.ext_ui >> 3) & 1)
        want = ext[c - 2] if c >= 2 else 0
        assert (m.pads()[0] >> 5) & 1 == want
        assert all((m.tile_ui(k) >> 3) & 1 == want for k in range(2))
        if c >= 4:
            assert all((t.level() >> 11) & 1 == ext[c - 4] for t in m.tiles)
        m.step()


# ---------------------------------------------------------------- 18.4 properties

def _random_state(m, rng):
    n = m.n
    for p in OWN_PINS:
        m.own[p] = rng.randrange(1 << n)
        m.pass_[p] = rng.randrange(256)
    m.loop[:] = [rng.randrange(256) for _ in range(5)]
    for t in m.tiles:
        t.od_mask = rng.randrange(256)
        t.uio_out = rng.randrange(256) & ~t.od_mask
        t.uio_oe = rng.randrange(256)
        t.uo_out = rng.randrange(64) << 2
        t.irq_en = rng.choice([0, 0x10])
    m.ext_ui = rng.randrange(256)
    m.ext_uio = rng.randrange(256)
    m.fe.miso_q = rng.randrange(2)


def test_properties_of_18_4_on_random_states():
    rng = random.Random(184)
    for trial in range(300):
        n = rng.choice([1, 2, 3, 8])
        m = KeyerN(n)
        _random_state(m, rng)
        for _ in range(3):                           # fill xs with random pads
            m.step()
            _random_state(m, rng) if rng.random() < 0.3 else None
        uo, out, oe = m.pads()
        xs = m.xs()
        for p in OWN_PINS:
            ones = bin(m.own[p]).count("1")
            d, e = out_bit(m, p)
            if m.passed(p):
                # a passed-through pad equals xs[src] XOR b
                cfg = m.pass_[p]
                b = 0
                if cfg & 0x40 and ones == 1:
                    t = m.tiles[m.own[p].bit_length() - 1]
                    b = (t.uio_out >> p) & 1 if p < 8 else (t.uo_out >> (p - 16)) & 1
                assert (d, e) == (((xs >> (cfg & 15)) & 1) ^ b, 1)
            if ones >= 2:
                assert not m.passed(p)
                if p < 8:                            # a shared uio pin is never driven high
                    assert not (d and e)             # (a shared uo pin is the AND, 16.3; Q34)
                else:
                    assert d == min((t.uo_out >> (p - 16)) & 1 for t in m.tiles if m.own[p] >> t.k & 1)
            if p < 8 and d and e:                    # a uio pad driven high: one owner or passed
                assert ones == 1 or m.passed(p)
            if not m.passed(p) and ones == 0:
                assert (d, e) == (0, 0) if p < 8 else d == 0   # 16.3: unowned is released
        # a passed-through pad depends on no tile other than its exclusive owner
        before = {p: out_bit(m, p) for p in OWN_PINS if m.passed(p)}
        owners = {p: m.own[p] for p in before}
        for t in m.tiles:
            mine = [p for p in before if owners[p] >> t.k & 1]
            uio_keep = sum(1 << p for p in mine if p < 8)
            uo_keep = sum(1 << (p - 16) for p in mine if p >= 16)
            t.uio_out = (t.uio_out & uio_keep) | (rng.randrange(256) & ~uio_keep & ~t.od_mask & 0xFF)
            t.uio_oe = (t.uio_oe & uio_keep) | (rng.randrange(256) & ~uio_keep & 0xFF)
            t.uo_out = (t.uo_out & uo_keep) | (rng.randrange(64) << 2 & ~uo_keep & 0xFC)
        assert {p: out_bit(m, p) for p in before} == before
        # a tile's inputs: the pads, CS_n and sel, and through LOOP the uo outputs
        uo = m.pads()[0]
        for k in range(n):
            want = m.ext_ui & 0xFB
            for j, cfg in enumerate(m.loop):
                if cfg & 0x80:
                    want = (want & ~(1 << (3 + j))) | (((uo >> (cfg & 7)) & 1) << (3 + j))
            want |= (((m.ext_ui >> 2) | ~(m.sel >> k)) & 1) << 2
            assert m.tile_ui(k) == want


# ---------------------------------------------------------------- random traffic against 0.6.1

TILE_PROG = """
l:      inw   r0              ; level[15:0]: uio pads, ui (cs_k, ui3..7 through LOOP)
        xori  r0, K
        outb  r0              ; uio drive from it
        mov   r1, r0
        swap  r1
        outoe r1
        outr  uo2, r1
        shr   r1
        outr  uo3, r1
        shr   r1
        outr  uo4, r1
        shr   r1
        outr  uo5, r1
        rcr   r0
        outr  uo6, r0
        shr   r0
        outr  uo7, r0
        bra   l
"""


def _spi_wave(cmd, data, half=4):
    """(SCK, MOSI, CS_n) per cycle, the waveform of Spi.xfer, and the cycle
    count after CS_n rises."""
    w = [(0, 0, 0)] * half
    for b in [cmd] + list(data):
        for i in range(7, -1, -1):
            v = (b >> i) & 1
            w += [(0, v, 0)] * half + [(1, v, 0)] * half
    w += [(0, 0, 0)] * half + [(0, 0, 1)] * (2 * half)
    return w


def _random_traffic(rng, n, v2):
    """A list of transactions. v2: also PASS and LOOP with every enable 0,
    and MCID reads of any length (18.4); else neither 0x74 nor 0x75, and
    MCID reads of at most one byte (18.5). No PC0 / PC1 writes, so no
    write lands in a START cycle (section 17 constraint 8, section 19's
    assumption, D-100)."""
    ops = []
    for _ in range(rng.randrange(40, 60)):
        r = rng.random()
        if r < 0.12:
            ops.append((0x80 | OWN, [rng.randrange(256) for _ in range(rng.randrange(1, 16))]))
        elif r < 0.2:
            ops.append((0x80 | CORESEL, [rng.choice([1, 2, 3, 5, 0xFF, rng.randrange(256)])]))
        elif r < 0.3:
            ops.append((0x80, [rng.choice([1, 2, 3, 3, 0])]))       # CTRL: run threads
        elif r < 0.38:
            ops.append((0x80 | 0x0B, [rng.randrange(256)]))       # PINMODE
        elif r < 0.44:
            ops.append((0x80 | 0x0C, [rng.choice([0, 0x10, 0x04, 0xFF])]))   # IRQEN
        elif r < 0.62:
            reg = rng.choice([CORESEL, IRQSRC, OWN, 0x0D, 0x01, 0x10] + ([MCID, PASS, LOOP] if v2 else []))
            ops.append((reg, [0] * rng.randrange(1, 17)))
        elif r < 0.7:
            ops.append((MCID, [0] * (rng.randrange(1, 5) if v2 else 1)))
        elif v2 and r < 0.85:
            reg = rng.choice([PASS, LOOP])
            ops.append((0x80 | reg, [rng.randrange(128) for _ in range(rng.randrange(1, 17))]))
        else:
            ops.append(("idle", rng.randrange(10, 300)))
    return ops


def _compare_with_v061(seed, n, v2, cycles_after=400):
    rng = random.Random(seed)
    new = KeyerN(n)
    old = legacy().KeyerN(n)
    for k in range(n):
        words, _, _ = keyerasm.assemble(TILE_PROG, symbols={"K": 0x35 * (k + 1) & 0xFF})
        prog = keyerasm.to_list(words)
        new.tiles[k].load(prog)
        old.tiles[k].load(prog)
    wave = [(0, 0, 1)] * 6
    fe_read = [False] * 6                     # cycles of a read of 0x73-0x75 (+ 3 after CS_n high)
    for cmd, data in _random_traffic(rng, n, v2):
        if cmd == "idle":
            wave += [(0, 0, 1)] * data
            fe_read += [False] * data
            continue
        w = _spi_wave(cmd, data)
        wave += w
        rd = cmd in (MCID, PASS, LOOP)
        fe_read += [rd] * len(w)
    wave += [(0, 0, 1)] * cycles_after
    fe_read += [False] * cycles_after
    differ = ran = 0
    for c, ((sck, mosi, csn), rd) in enumerate(zip(wave, fe_read)):
        if c % 5 == 0:
            ui_hi = rng.randrange(32) << 3
            uio = rng.randrange(256)
        for m in (new, old):
            m.ext_ui = ui_hi | sck | (mosi << 1) | (csn << 2)
            m.ext_uio = uio
        pn, po = new.pads(), old.pads()
        if rd and v2:                         # 18.4's MISO caveat (docs/spec-questions.md Q33)
            differ += (pn[0] ^ po[0]) & 1
            pn, po = (pn[0] & 0xFE,) + pn[1:], (po[0] & 0xFE,) + po[1:]
        assert pn == po, (seed, c)
        for k in range(n):
            assert new.tile_ui(k) == old.tile_ui(k), (seed, c, k)
        new.step()
        old.step()
        for k in range(n):
            a, b = new.tiles[k], old.tiles[k]
            assert (a.ext_ui, a.pad_uio) == (b.ext_ui, b.pad_uio), (seed, c, k)
            assert (a.uio_out, a.uio_oe, a.uo_out, a.od_mask, a.irq_en) == \
                   (b.uio_out, b.uio_oe, b.uo_out, b.od_mask, b.irq_en), (seed, c, k)
            assert [t.pc for t in a.threads] == [t.pc for t in b.threads], (seed, c, k)
        assert (new.sel, [new.own[p] for p in OWN_PINS]) == (old.sel, [old.own[p] for p in OWN_PINS])
        ran += any(t.threads[0].running or t.threads[1].running for t in new.tiles)
    return len(wave), differ, ran, new


@pytest.mark.parametrize("seed", range(4))
def test_18_4_every_enable_zero_equals_section_16(seed):
    # 18.4: "With every pass[P][7] = 0 and every loop[j][7] = 0, the pads
    # and every tile's inputs are those of section 16", on random host
    # traffic that writes PASS and LOOP with bit 7 clear (their other bits
    # random), OWN, CORESEL, tile registers, with tiles running firmware
    # whose outputs follow their inputs. MISO is exempt during reads of
    # MCID, PASS and LOOP (Q33: they return 2 and the stored bytes there).
    n = (2, 3, 8, 1)[seed]
    cycles, differ, ran, new = _compare_with_v061(7000 + seed, n, v2=True)
    assert cycles > 10000 and ran > 2000 and differ   # firmware ran; Q33's MISO bytes were read
    assert any(new.pass_) or any(new.loop)          # the registers were written, enables 0
    assert all(not (b & 0x80) for b in new.pass_ + new.loop)


@pytest.mark.parametrize("seed", range(4))
def test_18_5_lineage_equals_v061_cycle_for_cycle(seed):
    # 18.5: cycle-identical to keyer-s0 (0.6.1) while the host never
    # addresses 0x74 or 0x75 and no read takes MCID's second byte: every
    # pad, MISO included, every tile input and state, every cycle
    n = (2, 3, 8, 1)[seed]
    cycles, differ, ran, _ = _compare_with_v061(8000 + seed, n, v2=False)
    assert cycles > 10000 and differ == 0 and ran > 2000


def test_mcid_second_byte_is_where_the_lineage_ends():
    # 18.5 names the one visible difference: MCID's second byte (1 before, 2 now)
    new, old = KeyerN(2), legacy().KeyerN(2)
    assert run(host(new).read(MCID, 2)) == [2, 2]
    assert run(host(old).read(MCID, 2)) == [2, 1]
    assert legacy().FE_VERSION == 1 and kn.FE_VERSION == 2


# ---------------------------------------------------------------- keyerhost helpers

def test_keyerhost_pass_and_loop_helpers():
    assert kh.pass_byte(11) == 0x8B and kh.pass_byte(0, xor=True) == 0xC0
    assert kh.pass_byte(15, xor=True, enable=False) == 0x4F
    assert kh.loop_byte(3) == 0x83 and kh.loop_byte(0, enable=False) == 0
    for bad in (lambda: kh.pass_byte(16), lambda: kh.loop_byte(8)):
        with pytest.raises(kh.KeyerError):
            bad()
    assert (kh.R_PASS, kh.R_LOOP, kh.PASS_BYTES, kh.LOOP_BYTES) == (0x74, 0x75, 14, 5)
    m = KeyerN(2)
    h = host(m)
    assert run(h.passthru([0x8B, 0xC0])) == [0x8B, 0xC0] + [0] * 12
    assert run(h.loop([0x83])) == [0x83, 0, 0, 0, 0]
    assert m.pass_[0] == 0x8B and m.pass_[1] == 0xC0 and m.loop[0] == 0x83
    with pytest.raises(kh.KeyerError):
        run(h.passthru([0] * 15))
    with pytest.raises(kh.KeyerError):
        run(h.loop([0] * 6))
    assert run(kh.command(h, ["pass"])) == "pass 8B C0" + " 00" * 12
    assert run(kh.command(h, ["pass", "0", "0", "8b"])) == "pass 00 00 8B" + " 00" * 11
    assert run(kh.command(h, ["loop", "85", "1"])) == "loop 85 01 00 00 00"
    assert m.pass_[2] == 0x8B and m.loop[:2] == [0x85, 0x01]
    assert run(kh.command(h, ["mcid"])) == "tiles 2 front end version 2"
