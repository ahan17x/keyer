"""Keyer-N golden model (tools/keyersim_n.py) against SEMANTICS 16.
Run: python3 -m pytest tools/test_keyersim_n.py -q

Every expected value is worked out from the SEMANTICS text in the comment
next to it. Cycle numbers: the test drives the SPI pins itself (Spi below,
the same waveform as keyerhost.BitBangSPI) and records the pad cycle of
each edge: a pin set before step() of cycle c is on the pad during c.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import protomodels as pm  # noqa: E402
from keyersim import Machine  # noqa: E402
from keyersim_n import KeyerN, ModelTransport, OWN_PINS, own_pin  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")
CORESEL, IRQSRC, OWN, MCID = 0x70, 0x71, 0x72, 0x73


def asm(src):
    words, syms, _ = keyerasm.assemble(src)
    return keyerasm.to_list(words), syms


def load_fw(name, symbols=None):
    with open(os.path.join(FW, name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=symbols)
    return keyerasm.to_list(words), syms


class Spi:
    """Mode 0 master on ext_ui bits 0-2, recording pad cycles: rise8[b] is
    e for byte b (the command is byte 0), fall_after[b] the first falling
    edge after it, cs_low / cs_high the CS_n edges, miso the per-cycle uo[0]."""

    def __init__(self, m, half=4, on_cycle=None):
        self.m, self.half, self.on_cycle = m, half, on_cycle
        self.trace = []                 # (cycle, pads()) before each step

    def _pins(self, sck, mosi, csn):
        self.m.ext_ui = (self.m.ext_ui & 0xF8) | sck | (mosi << 1) | (csn << 2)

    def steps(self, n):
        for _ in range(n):
            if self.on_cycle:
                self.on_cycle(self.m)
            self.trace.append((self.m.cycle, self.m.pads()))
            self.m.step()

    def xfer(self, cmd, data):
        m, h = self.m, self.half
        self.rise8, self.fall_after, rx = [], [], []
        self._pins(0, 0, 0)
        self.cs_low = m.cycle
        self.steps(h)
        for b in [cmd] + list(data):
            got = 0
            for i in range(7, -1, -1):
                if i == 7 and self.rise8:
                    self.fall_after.append(m.cycle)     # SCK goes low here
                self._pins(0, (b >> i) & 1, 0)
                self.steps(h)
                self._pins(1, (b >> i) & 1, 0)
                if i == 0:
                    self.rise8.append(m.cycle)
                got = (got << 1) | (m.pads()[0] & 1)
                self.steps(h)
            rx.append(got)
        self.fall_after.append(m.cycle)
        self._pins(0, 0, 0)
        self.steps(h)
        self._pins(0, 0, 1)
        self.cs_high = m.cycle
        self.steps(2 * h)
        return rx[1:]

    def write(self, reg, data):
        return self.xfer(0x80 | reg, data)

    def read(self, reg, n):
        return self.xfer(reg, [0] * n)

    def step_to(self, c):
        """Step until the model is about to run cycle c."""
        assert self.m.cycle <= c
        self.steps(c - self.m.cycle)


def host(m, core=None):
    return kh.KeyerHost(ModelTransport(m), core=core)


def run(coro):
    return kh.run_sync(coro)


# ---------------------------------------------------------------- reset and 16.4

def test_reset_defaults():
    # 16.2 "After reset: sel = 1 (tile 0 only), own[p] = 1 for every p"
    m = KeyerN(2)
    assert m.sel == 1
    assert [m.own[p] for p in OWN_PINS] == [1] * 14
    assert OWN_PINS == tuple(range(8)) + tuple(range(18, 24))      # pin(i), 16.2
    assert own_pin(8) == 18 and own_pin(13) == 23
    # 16.1: cs_k = CS_n | ~sel[k]: tile 1 sees CS_n high even while it is low
    m.ext_ui = 0x00
    assert m.tile_cs(0) == 0 and m.tile_cs(1) == 1
    assert m.pads() == (0, 0, 0)            # 3.1: every output 0, IRQEN 0, MISO 0


def test_n_range():
    for n in (1, 8):
        assert len(KeyerN(n).tiles) == n
    for n in (0, 9):
        with pytest.raises(ValueError):
            KeyerN(n)


class TileFeeder:
    """protomodels.HostFeeder on one tile of the Keyer-N model."""

    def __init__(self, tile, tid, data):
        self.tile, self.f = tile, pm.HostFeeder(tid, data)

    def on_cycle(self, m):
        self.f.on_cycle(self.tile)


def _lockstep_against_single(words, start, models_for, cycles, irq_en):
    """16.4: with sel = 1 and own all tile 0 the pads equal the frozen
    design's (keyersim.Machine) in every cycle, given the same inputs."""
    one, chip = Machine(), KeyerN(2)
    one.ext_ui = chip.ext_ui = 0x04                 # CS_n parked high
    one.load(words)
    chip.tiles[0].load(words)
    for target in (one, chip.tiles[0]):
        for tid, pc in start:
            target.host_set_pc(tid, pc)
            target.host_run(tid, True)
        target.irq_en = irq_en
    mods_one, mods_chip = models_for(one, one), models_for(chip, chip.tiles[0])
    edges = 0
    t0 = chip.tiles[0]
    for c in range(cycles):
        for mod in mods_one:
            mod.on_cycle(one)
        for mod in mods_chip:
            mod.on_cycle(chip)
        assert (chip.ext_ui, chip.ext_uio) == (one.ext_ui, one.ext_uio), c
        uo, out, oe = chip.pads()
        assert (uo & 0xFC, out, oe) == (one.uo_out, one.uio_out, one.uio_oe), c
        assert (uo >> 1) & 1 == one.irq(), c
        assert uo & 1 == 0, c                           # MISO: no transaction
        assert [x.pc for x in t0.threads] == [x.pc for x in one.threads], c
        assert chip.tiles[1].threads[0].running == chip.tiles[1].threads[1].running == 0
        before = (one.uio_out, one.uio_oe, one.uo_out)
        one.step()
        chip.step()
        edges += before != (one.uio_out, one.uio_oe, one.uo_out)
    return one, chip, edges, mods_one, mods_chip


def test_reset_defaults_match_single_tile_i2c_master():
    Q = 40
    words, syms = load_fw("i2c_master.s", {"I2C_Q": Q})
    cmds = [0x01, 0x03, 3, 0xA0, 0x10, 0x5C, 0x02, 0x01, 0x03, 2, 0xA0, 0x10, 0x01, 0x03, 1, 0xA1, 0x04, 1, 0x02]

    def models(m, tile):
        return [TileFeeder(tile, 0, cmds) if tile is not m else pm.HostFeeder(0, cmds),
                pm.I2cSlaveModel(scl=2, sda=3, address=0x50, min_high=Q, min_low=Q)]

    one, chip, edges, mo, mc = _lockstep_against_single(words, [(0, 0)], models, 40000, irq_en=0x01)
    assert edges > 100                              # SCL and SDA moved
    assert mc[1].mem[0x10] == mo[1].mem[0x10] == 0x5C
    assert list(chip.tiles[0].threads[0].outbox) == list(one.threads[0].outbox) == [0, 0, 0, 0x5C]


def test_reset_defaults_match_single_tile_uart():
    P = 40
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    data = [0x55, 0xA3]

    def models(m, tile):
        feed = TileFeeder(tile, 0, data) if tile is not m else pm.HostFeeder(0, data)
        return [feed, pm.UartStimulus(ui_bit=3, period=P, data=[0x3C], start=30)]

    one, chip, edges, _, _ = _lockstep_against_single(words, [(0, 0), (1, syms["rx_init"])], models,
                                                      P * 14 * 2 + 400, irq_en=0x02)
    assert edges >= 6
    assert list(chip.tiles[0].threads[1].outbox) == list(one.threads[1].outbox) == [0x3C]


# ---------------------------------------------------------------- CORESEL (16.2)

def test_coresel_applies_when_cs_n_high_is_acted_on():
    # the front end acts on CS_n high in cycle r + 2 (r = the pad edge, 10.1)
    # and sel takes the held value at the end of that cycle
    s2 = Spi(KeyerN(2))
    s2.steps(5)
    rec = []
    s2.on_cycle = lambda mm: rec.append((mm.cycle, mm.sel, mm.tile_cs(0), mm.tile_cs(1), (mm.ext_ui >> 2) & 1))
    s2.write(CORESEL, [0x02])
    e = s2.rise8[1]
    r = s2.cs_high
    by = {c: (sel, cs0, cs1, csn) for c, sel, cs0, cs1, csn in rec}
    # the data byte's write at e + 4 only holds the value
    assert by[e + 5][0] == 1
    assert by[r + 2][0] == 1                      # still old during the acting cycle
    assert by[r + 3][0] == 2                      # new from the next cycle
    # while CS_n was low, cs_0 = CS_n and cs_1 = 1 (sel was 1 throughout)
    for c in range(s2.cs_low, r):
        assert by[c] == (1, 0, 1, 0), c
    # the next transaction reaches tile 1 only
    rec.clear()
    assert s2.read(CORESEL, 2) == [2, 0]          # "sel, then 0"
    for c, sel, cs0, cs1, csn in rec:
        assert cs0 == 1, c
        assert cs1 == csn, c


def test_coresel_masks_to_n_bits_and_sel_zero_reaches_no_tile():
    m = KeyerN(2)
    spi = Spi(m)
    spi.steps(5)
    spi.write(CORESEL, [0xFE])                    # bits N-1:0 = 0b10
    assert m.sel == 0b10
    spi.write(CORESEL, [0x00])
    assert m.sel == 0
    spi.write(0x00, [0x01])                       # CTRL RUN0: reaches no tile
    spi.steps(10)
    assert not any(t.threads[0].running for t in m.tiles)
    assert spi.read(MCID, 2) == [2, 2]            # the front end still answers (version 2, 0.8)


def test_reads_with_several_tiles_selected_or_their_bytes():
    m = KeyerN(2)
    run(host(m, core=0).set_pc(0, 0x12))
    run(host(m, core=1).set_pc(0, 0x21))
    assert run(host(m, core=0).get_pc(0)) == 0x12
    assert run(host(m, core=1).get_pc(0)) == 0x21
    h = host(m)
    run(h.coresel(0b11))
    # 16.2: "a read with several tiles selected returns the bitwise OR of their bytes"
    assert run(h.read(0x02, 2)) == [0x33, 0]
    assert run(h.id())[0] == 0x4B


# ---------------------------------------------------------------- OWN and the crossbar (16.2, 16.3)

def test_own_byte_lands_at_end_of_e_plus_4_and_reads_back():
    m = KeyerN(2)
    t0, t1 = m.tiles
    t0.uio_out, t0.uio_oe = 0x00, 0x01            # tile 0 drives uio0 low (push-pull)
    t1.uio_out, t1.uio_oe = 0x01, 0x01            # tile 1 drives it high
    spi = Spi(m)
    spi.steps(5)
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, (mm.own[0], mm.own[1]) + mm.pads()[1:])
    spi.write(OWN, [0x02, 0x00])
    e0, e1 = spi.rise8[1], spi.rise8[2]
    # byte 0: own[0] = tile 1 at the end of e0 + 4, so the pad follows tile 1 from e0 + 5
    assert rec[e0 + 4][0] == 1 and rec[e0 + 4][2:] == (0x00, 0x01)
    assert rec[e0 + 5][0] == 2 and rec[e0 + 5][2] & 1 == 1 and rec[e0 + 5][3] & 1 == 1
    # byte 1: own[1] = nobody at the end of e1 + 4
    assert rec[e1 + 4][1] == 1 and rec[e1 + 5][1] == 0
    spi.steps(2)
    own = spi.read(OWN, 15)
    assert own == [2, 0] + [1] * 12 + [0]          # 14 bytes, "then 0"


def test_exclusive_pin_of_tile_1_and_both_tiles_read_the_pad():
    m = KeyerN(2)
    run(host(m).own([0x02]))                       # uio0 belongs to tile 1
    t0, t1 = m.tiles
    m.ext_uio = 0x00                               # no pull-up: a released pad reads 0
    t0.uio_out, t0.uio_oe = 0x00, 0x01             # tile 0 drives low: not its pin
    t1.uio_out, t1.uio_oe = 0x01, 0x00             # tile 1 released
    assert m.pads()[1:] == (0x01, 0x00)            # exclusive: its uio_out, uio_oe pass through
    assert m.uio_level() & 1 == 0                  # released: the outside level
    t1.uio_oe = 0x01                               # tile 1 now drives high
    c = m.cycle
    assert m.pads()[1:] == (0x01, 0x01) and m.uio_level() & 1 == 1
    m.step()
    m.step()
    # 5.2: level(c) = pad(c - 2), for every tile, whoever drives the pad
    assert t0.level() & 1 == 1 and t1.level() & 1 == 1
    assert m.cycle == c + 2


def test_unowned_pins_are_released():
    m = KeyerN(2)
    run(host(m).own([0x00] + [0x01] * 7 + [0x00]))    # uio0 and uo2 (pin 18) unowned
    t0 = m.tiles[0]
    t0.uio_out, t0.uio_oe, t0.uo_out = 0xFF, 0xFF, 0xFC
    uo, out, oe = m.pads()
    assert (out & 1, oe & 1) == (0, 0)             # unowned: oe 0, out 0
    assert (out, oe) == (0xFE, 0xFE)
    assert uo & 0xFC == 0xF8                       # uo2 unowned: 0; uo3..7 tile 0's
    m.ext_uio = 0x00
    assert m.uio_level() & 1 == 0


def test_shared_open_drain_pin_is_a_wired_and():
    m = KeyerN(2)
    run(host(m).own([0x01, 0x03]))                 # uio1 shared by tiles 0 and 1
    t0, t1 = m.tiles
    for t in (t0, t1):
        t.od_mask = 0x02                           # open-drain, released (5.3 OD)
    assert m.pads()[1:] == (0, 0) and m.uio_level() & 2 == 2   # pull-up
    t1.uio_oe = 0x02                               # tile 1 pulls low (open-drain driving 0)
    c = m.cycle
    assert m.pads()[1:] == (0, 0x02) and m.uio_level() & 2 == 0
    m.step()
    assert t0.level() & 2 == 2 and t1.level() & 2 == 2   # cycle c + 1: still pad(c - 1)
    t0.uio_oe = 0x02                               # both pull
    t1.uio_oe = 0x00                               # tile 1 lets go during c + 2: tile 0 still pulls
    m.step()
    # cycle c + 2: level = pad(c) = 0, in both tiles
    assert t0.level() & 2 == 0 and t1.level() & 2 == 0
    assert m.pads()[1:] == (0, 0x02)
    t0.uio_oe = 0x00                               # both released: the pull-up wins
    assert m.pads()[1:] == (0, 0) and m.uio_level() & 2 == 2
    assert m.cycle == c + 2


def test_shared_pin_push_pull_high_does_not_reach_the_pad():
    m = KeyerN(2)
    run(host(m).own([0x01, 0x03]))
    t0, t1 = m.tiles
    m.ext_uio = 0x00                               # outside holds the line low
    t0.uio_out, t0.uio_oe = 0x02, 0x02             # push-pull high on the shared pin
    assert m.pads()[1:] == (0, 0)                  # released, never driven high
    assert m.uio_level() & 2 == 0
    m.step()
    m.step()
    assert t0.level() & 2 == 0 and t1.level() & 2 == 0
    t0.uio_out = 0x00                              # push-pull low: pulls the line
    assert m.pads()[1:] == (0, 0x02)


def test_shared_uo_pin_is_the_and_of_the_owners():
    m = KeyerN(2)
    run(host(m).own([0x01] * 8 + [0x01, 0x03]))    # uo3 (pin 19) shared
    t0, t1 = m.tiles
    t0.uo_out, t1.uo_out = 0x08, 0x00
    assert m.pads()[0] & 0x08 == 0
    t1.uo_out = 0x08
    assert m.pads()[0] & 0x08 == 0x08
    # 16.1: pins 16-23 read the tile's own drive, not the pad
    t1.uo_out, t0.uo_out = 0x08, 0x00
    assert m.pads()[0] & 0x08 == 0
    assert (t1.level() >> 19) & 1 == 1 and (t0.level() >> 19) & 1 == 0


def test_shared_bus_with_firmware_on_both_tiles():
    """Tile 0 waits for uio1 low, then sets uo2; tile 1 pulls uio1 low.
    Both see the pad: tile 0's wait ends only because tile 1 pulled."""
    m = KeyerN(2)
    p0, _ = asm("od uio1\nwt0 uio1\nset uo2\nhalt\n")
    p1, _ = asm("od uio1\ndelay 50\nclr uio1\nhalt\n")
    h0, h1, h = host(m, core=0), host(m, core=1), host(m)
    run(h0.load_program(p0))
    run(h1.load_program(p1))
    run(h.own([0x01, 0x03]))                       # uio1 shared; uo2 still tile 0's
    run(h.coresel(0b11))
    run(h.run(0b01))                               # one CTRL write starts both tiles
    for _ in range(40):
        m.step()
    assert m.pads()[0] & 0x04 == 0                 # tile 1 still in its delay
    for _ in range(100):
        m.step()
    assert m.pads()[1:] == (0, 0x02)               # tile 1 pulls uio1 low
    assert m.pads()[0] & 0x04 == 0x04              # tile 0 saw it and set uo2
    assert m.tiles[0].threads[0].halted and m.tiles[1].threads[0].halted


# ---------------------------------------------------------------- synchronised start (16.2)

def test_broadcast_ctrl_write_starts_both_tiles_in_the_same_cycle():
    m = KeyerN(2, trace=True)
    prog, _ = asm("nop\nhalt\n")
    run(host(m, core=0).load_program(prog))
    run(host(m, core=1).load_program(prog))
    run(host(m).coresel(0b11))
    spi = Spi(m)
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, [t.threads[0].running for t in mm.tiles])
    for t in m.tiles:
        t.trace.clear()
    spi.write(0x00, [0x01])
    e = spi.rise8[1]
    # 10.2: the CTRL write lands at the end of e + 4, so both run from e + 5
    assert rec[e + 4] == [False, False]
    assert rec[e + 5] == [True, True]
    first = [t.trace[0] for t in m.tiles]
    assert first[0].cycle == first[1].cycle            # same cycle, same slot parity
    assert first[0].cycle == (e + 5 if (e + 5) % 2 == 0 else e + 6)   # thread 0: even cycles (2.1)


# ---------------------------------------------------------------- IRQ and IRQSRC (11, 16.2)

def test_irqsrc_and_uo1():
    m = KeyerN(2)
    halt, _ = asm("halt\n")
    h1 = host(m, core=1)
    run(h1.load_program(halt))
    run(h1.irq_enable(0x04))                       # tile 1: IRQ on halted[0]
    h = host(m)
    assert run(h.irqsrc()) == 0 and m.pads()[0] & 2 == 0
    run(h1.run(0b01))
    run(h.t.idle(10))
    assert m.tiles[1].threads[0].halted
    assert m.pads()[0] & 2 == 2                    # uo[1] = OR of the tiles' IRQs
    assert run(h.irqsrc()) == 0b10
    run(host(m, core=0).irq_enable(0x10))          # tile 0: IRQ on inbox 0 empty (true)
    assert run(h.irqsrc()) == 0b11
    assert run(h.read(IRQSRC, 3)) == [0b11, 0, 0]  # "then 0"


@pytest.mark.parametrize("mem512, words", [(0b11, 512), (0b01, 256)])
def test_irqen_registered_at_e_plus_3(mem512, words):
    # 10.2 (0.12.1, D-096): "Let e be the cycle of the pad rising edge of
    # the eighth SCK pulse of a byte. [...] the register's side effect is
    # [...] registered at the end of e + 4, so it is observable from cycle
    # e + 5; the one exception is IRQEN, registered at the end of e + 3 and
    # so observable (at uo[1]) from cycle e + 4." 10.3: "both tile kinds do
    # this (section 19)". Tile 1 is selected (16.2), 512 or 256 words.
    m = KeyerN(2, mem512=mem512)
    assert m.tiles[1].mem_words == words
    spi = Spi(m)
    spi.steps(8)
    spi.write(CORESEL, [0b10])                      # sel = tile 1 at CS_n high (16.2)
    spi.steps(8)
    assert m.sel == 0b10

    def irq(c):                                     # uo[1] during cycle c (11, 16.2: OR of the tiles)
        return [(p[0] >> 1) & 1 for cc, p in spi.trace if cc == c][0]

    # 11: 0x9A enables bits 1, 3, 4, 7: outbox 1 non-empty, halted[1],
    # inbox 0 empty, replay done. 3.1: after reset every FIFO is empty and
    # halted, rep_done are 0, so only bit 4 (inbox 0 empty) is true.
    spi.write(0x0C, [0x9A])
    e = spi.rise8[1]                                # byte 0 is the command
    spi.steps(4)
    assert all(irq(c) == 0 for c in range(e - 20, e + 4)), [irq(c) for c in range(e, e + 6)]
    assert all(irq(c) == 1 for c in range(e + 4, m.cycle)), [irq(c) for c in range(e, e + 6)]
    assert m.tiles[1].irq_en == 0x9A and m.tiles[0].irq_en == 0
    assert spi.read(0x0C, 1) == [0x9A]              # 10.4: IRQEN reads the mask

    # Control, every other register keeps e + 4: an INBOX0 byte is pushed
    # at the end of e + 4 (8, 10.3), so inbox 0 empty (bit 4, the only true
    # condition) holds through e + 4 and uo[1] falls from e + 5 (11:
    # combinational from registered state).
    spi.write(0x06, [0x55])
    e = spi.rise8[1]
    spi.steps(4)
    assert all(irq(c) == 1 for c in range(e - 20, e + 5)), [irq(c) for c in range(e, e + 7)]
    assert all(irq(c) == 0 for c in range(e + 5, m.cycle)), [irq(c) for c in range(e, e + 7)]
    assert list(m.tiles[1].threads[0].inbox) == [0x55]

    # The same with CTRL (10.3, 11 bit 2 halted[0]): tile 1 runs a HALT
    # from word 0; IRQEN 0x04. CTRL lands at the end of e + 4, thread 0
    # runs from e + 5 and halts in its first even slot c >= e + 5 (2.1),
    # so halted[0] and uo[1] are 1 from that slot + 1.
    halt, _ = asm("halt\n")
    spi.write(0x04, [0, 0])                         # IMEM_ADDR 0
    spi.write(0x05, [halt[0] & 0xFF, halt[0] >> 8])
    spi.write(0x0C, [0x04])
    spi.steps(4)
    assert irq(m.cycle - 1) == 0
    spi.write(0x00, [0x01])                         # CTRL: run thread 0
    e = spi.rise8[1]
    s = e + 5 if (e + 5) % 2 == 0 else e + 6        # thread 0's first slot (2.1)
    spi.steps(4)
    assert all(irq(c) == 0 for c in range(e, s + 1))
    assert all(irq(c) == 1 for c in range(s + 1, m.cycle))
    assert m.tiles[1].threads[0].halted


# ---------------------------------------------------------------- SEMANTICS 0.12.2 (D-097), both tile kinds

KINDS = [(0b11, 512, 4), (0b01, 256, 3)]      # (MEM512, tile 1's words, ID's second byte, section 19)
ID_REG, PINS_REG, IMEM_ADDR_REG, IMEM_DATA_REG, CAP_CFG_REG, PC1_REG = 0x0F, 0x0D, 0x04, 0x05, 0x12, 0x03
CAP_BUF_REG = 0x13


def _tile1(mem512, words):
    """A two-tile chip with tile 1 selected (16.2), and its Spi driver."""
    m = KeyerN(2, mem512=mem512)
    assert m.tiles[1].mem_words == words
    spi = Spi(m)
    spi.steps(8)
    spi.write(CORESEL, [0b10])
    spi.steps(8)
    assert m.sel == 0b10
    return m, spi


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_h2_read_index_saturates_at_254(mem512, words, ver):
    # 10.4 (0.12.4, D-100, BUGS 152): "The byte index counts the data bytes
    # of a read from 0 and saturates at 254: from data byte 254 on, every
    # byte is the one the register gives for index 254, sampled as 10.2
    # says." (0.12.2 said 255; the model gave index 255 for data byte 255.)
    m, spi = _tile1(mem512, words)
    # ID: 0x4B, then the ISA version, by index mod 2 (10.4, section 19);
    # index 254 is even, so data bytes 250..263 are 4B v 4B v 4B 4B 4B ...
    # (QA's H2a). Data byte 255 is 0x4B, where the 255 reading gives v.
    got = spi.read(ID_REG, 300)
    assert got[:254] == [(0x4B, ver)[i % 2] for i in range(254)]
    assert got[250:264] == [0x4B, ver, 0x4B, ver] + [0x4B] * 10
    assert got[255] == 0x4B
    assert got[254:] == [0x4B] * 46
    # PINS: level[7:0], level[15:8], uo_out & 0xFC, 0, by index mod 4,
    # sampled anew. The uio pads float high (ext_uio 0xFF, every tile's uio
    # released, 3.1), so every position-0 byte is 0xFF; index 254 is
    # position 2, so from data byte 254 on every byte is position 2's (uo
    # with the tile idle), and byte 256 would be 0xFF without saturation.
    got = spi.read(PINS_REG, 300)
    assert [got[i] for i in range(0, 254, 4)] == [0xFF] * 64
    assert [got[i] for i in range(3, 254, 4)] == [0] * 63
    assert got[254:] == [got[250]] * 46
    assert got[250] == m.tiles[1].uo_out & 0xFC


def test_h2_read_index_saturates_at_254_cap_buf():
    # 512-word tile (CAP_BUF reads have period 4 there, 10.4; the 256-word
    # tile's have period 2, section 19 constraint 3): base 0x1A5, length
    # 0x103 read A5 03 03 00 by index mod 4. Index 254 is position 2,
    # {len[8], base[8]} = 3; index 255 would be position 3, 0.
    m, spi = _tile1(0b11, 512)
    spi.write(CAP_BUF_REG, [0xA5, 0x03, 0x03])
    spi.steps(8)
    got = spi.read(CAP_BUF_REG, 260)
    assert got[:254] == [(0xA5, 0x03, 0x03, 0x00)[i % 4] for i in range(254)]
    assert got[254:] == [0x03] * 6


def _host_state(t):
    """The state a host write to PINMODE, IRQEN, FIFOCLR or the capture and
    replay registers can change, of tile t."""
    cr = {k: (list(v) if hasattr(v, "__iter__") else v) for k, v in vars(t.cr).items()}
    return (t.od_mask, t.irq_en, t.uio_oe, t.uio_out,
            [(list(th.inbox), list(th.outbox)) for th in t.threads], cr)


# (register, the bytes its row lists, further bytes that would change the
# state if applied as any byte of the row); CAP_BUF and REP_BUF take three
# bytes in the 512-word tile and two in the 256-word tile (section 19)
S9_ROWS = [(0x0B, [0x0F], [0xF0, 0xAA]),            # PINMODE
           (0x0C, [0x12], [0x9A, 0xFF]),            # IRQEN
           (0x0E, [0x01], [0x04, 0x0F]),            # FIFOCLR
           (0x11, [0x02], [0x01, 0x05]),            # CR_CTRL: DISARM; ARM, ARM + START
           (0x12, [0x12, 0x34], [0x56, 0x78]),      # CAP_CFG
           (0x13, [0x21, 0x07, 0x00], [0x44, 0x09, 0x03]),   # CAP_BUF
           (0x14, [0x21], [0x53, 0xF6]),            # REP_CFG
           (0x15, [0x31, 0x05, 0x00], [0x66, 0x0B, 0x03])]   # REP_BUF


@pytest.mark.parametrize("mem512, words, ver", KINDS)
@pytest.mark.parametrize("reg, listed, extra", S9_ROWS)
def test_s9_further_write_bytes_ignored(mem512, words, ver, reg, listed, extra):
    # 10.3 (0.12.4, D-100, BUGS 153): "A write carrying more data bytes
    # than its row lists ignores the further bytes." Three chips, the same
    # but for one transaction: the listed bytes; the listed bytes and the
    # further ones; and, as a control that the further bytes are not
    # inert, the further bytes as a write of their own. Inboxes 0 and 1
    # hold a byte each so FIFOCLR has something to clear.
    if words == 256 and reg in (0x13, 0x15):
        listed, extra = listed[:2], extra[:2] + [0x01]      # 0.6.1's CAP_BUF / REP_BUF: bytes 0, 1
    states = []
    for data in (listed, listed + extra, extra):
        m, spi = _tile1(mem512, words)
        spi.write(0x06, [0x11])
        spi.write(0x08, [0x22])
        spi.steps(8)
        spi.write(reg, data)
        spi.steps(8)
        states.append(_host_state(m.tiles[1]))
    assert states[1] == states[0]
    assert states[2] != states[0]


@pytest.mark.parametrize("mem512, words, ver", KINDS)
@pytest.mark.parametrize("word, delta, old", [(0, 4, False), (0, 5, True), (1, 4, False), (1, 5, True)])
def test_s4_imem_data_word_read_once(mem512, words, ver, word, delta, old):
    # 10.4 (0.12.2): "each word is read from memory once, at e + 4 of the
    # command byte or of the previous word's high byte, and both its bytes
    # come from that read". Word 0 is read during e + 4 of the command byte,
    # word 1 during e + 4 of byte 1 (word 0's high byte). A change to the
    # word in memory during cycle e + 4 or earlier is read; one from e + 5
    # on (before either of its bytes is sampled: byte 2k at the cycle that
    # acts on the falling edge after e, e + 6 with half-period 4) is not.
    # The change is a direct write to the model's memory, standing for a
    # capture writing it (14.4) while both threads are stopped.
    m, spi = _tile1(mem512, words)
    t = m.tiles[1]
    t.imem[0x10], t.imem[0x11] = 0x1234, 0x5678
    spi.write(IMEM_ADDR_REG, [0x10])
    spi.steps(8)
    probe = Spi(KeyerN(1))
    probe.steps(8)
    c0 = probe.m.cycle
    probe.read(IMEM_DATA_REG, 4)
    e = (probe.rise8[0] if word == 0 else probe.rise8[2]) - c0      # e of the command byte / byte 1
    new = 0xABCD if word == 0 else 0x9876
    start = m.cycle

    def poke(mm):
        if mm.cycle == start + e + delta:
            t.imem[0x10 + word] = new
    spi.on_cycle = poke
    got = spi.read(IMEM_DATA_REG, 4)
    spi.on_cycle = None
    want = [0x1234, 0x5678]
    if not old:
        want[word] = new
    assert got == [want[0] & 0xFF, want[0] >> 8, want[1] & 0xFF, want[1] >> 8]
    # the address advanced by one per word returned (10.4): two words read
    assert spi.read(IMEM_ADDR_REG, 1) == [0x12]


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_s5_cap_cfg_written_when_byte_1_completes(mem512, words, ver):
    # 10.3 (0.12.2): CAP_CFG is "written as a whole when byte 1 completes; a
    # write that ends after byte 0 changes nothing" (BUGS 139's sequence)
    m, spi = _tile1(mem512, words)
    spi.write(CAP_CFG_REG, [0x30, 0x00])
    spi.write(CAP_CFG_REG, [0x51])
    assert spi.read(CAP_CFG_REG, 2) == [0x30, 0x00]
    assert m.tiles[1].cr.cap_group == 0


def test_s3_unselected_tile_reads_cs_n_as_1():
    # 16.1 (0.12.2): every tile reads pin 10 (CS_n) as cs_k = CS_n | ~sel[k],
    # "1 for ever in a tile that is not selected". Tile 0 is selected (16.2).
    m = KeyerN(2)
    seen = []
    spi = Spi(m, on_cycle=lambda mm: seen.append((mm.ext_ui >> 2 & 1, [t.level() >> 10 & 1 for t in mm.tiles])))
    spi.steps(8)                                            # past reset's synchroniser state (3.1)
    del seen[:]
    spi.read(ID_REG, 2)
    spi.steps(4)
    assert any(pad == 0 for pad, _ in seen)                 # CS_n was low on the pad
    assert all(lv[1] == 1 for _, lv in seen)                # tile 1 never sees it low
    assert any(lv[0] == 0 for _, lv in seen)                # tile 0 does (two cycles later, 5.2)


H3_PROG = """
        delay 200
        start
        halt
    .org 8
        set 18          ; A: uo[2]
        halt
    .org 16
        set 19          ; B: uo[3]
        halt
"""


def _h3_run(mem512, words, d):
    """Tile 1: thread 0 runs DELAY; START; HALT, thread 1's PC is A = 8. A
    one-byte PC1 write of B = 16 is timed to land at the end of the START
    cycle S + d (10.2: e + 4 of its data byte; d = None: no write). Returns
    the chip, S, and thread 1's (running, pc) during each cycle."""
    m, spi = _tile1(mem512, words)
    prog, _ = asm(H3_PROG)
    m.tiles[1].load(prog[:words])                 # to_list pads to 512; a 256-word load wraps
    spi.write(PC1_REG, [8])
    rec = {}
    spi.on_cycle = lambda mm: rec.__setitem__(mm.cycle, (bool(mm.tiles[1].threads[1].running), mm.tiles[1].threads[1].pc))
    spi.write(0x00, [0x01])                         # CTRL: run thread 0
    if d is not None:
        probe = Spi(KeyerN(1))
        c0 = probe.m.cycle
        probe.write(PC1_REG, [16])
        land = probe.rise8[1] + 4 - c0              # e + 4 of data byte 0, from CS_n low
        s_cycle = _h3_run.start_cycle[(mem512, words)]
        spi.step_to(s_cycle + d - land)
        spi.write(PC1_REG, [16])
    spi.steps(1200 - m.cycle if m.cycle < 1200 else 4)
    starts = [c for c in sorted(rec) if rec[c][0] and not rec[c - 1][0]]
    return m, starts[0] - 1, rec


_h3_run.start_cycle = {}


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_h3_pc_write_landing_in_the_start_cycle(mem512, words, ver):
    # Section 9 (0.14, D-100): the started thread executes "from PC[other]
    # as it stands in that slot. This includes a host PC write for the other
    # thread that lands at the end of the START cycle (10.3: it is accepted,
    # the thread is not yet running): the thread's first slot executes the
    # word at the written PC". 0.12.2 and 0.12.3 described the chip before
    # the fix: A's word at PC B. Section 19: the 256-word tile has the same
    # fix. Thread 1 ends halted one past the HALT it reaches (9: HALT does
    # PC + 1); its slots are S + 1, S + 3 (2.1: one per two cycles).
    m, s_cycle, rec = _h3_run(mem512, words, None)        # no write: find S, the START cycle
    _h3_run.start_cycle[(mem512, words)] = s_cycle
    t1 = m.tiles[1]
    assert rec[s_cycle] == (False, 8) and rec[s_cycle + 1] == (True, 8)
    assert (t1.uo_out >> 2) & 3 == 0b01 and t1.threads[1].pc == 10      # A's word, then A + 1
    # the write lands at the end of S: thread 1's first slot (S + 1) runs B's
    # word (uo[3], not A's uo[2]), then B + 1 (the HALT) at S + 3
    m, s2, rec = _h3_run(mem512, words, 0)
    t1 = m.tiles[1]
    assert s2 == s_cycle
    assert rec[s_cycle] == (False, 8) and rec[s_cycle + 1] == (True, 16)   # the write landed in S
    assert rec[s_cycle + 2] == (True, 17) and rec[s_cycle + 3] == (True, 17)
    assert rec[s_cycle + 4] == (False, 18)                  # B + 1's HALT at S + 3
    assert (t1.uo_out >> 2) & 3 == 0b10                     # B's word ran (uo[3]), A's did not
    assert t1.threads[1].pc == 18 and t1.threads[1].halted
    # control, one cycle earlier: PC is B during S, so B's word runs, the same
    m, s2, rec = _h3_run(mem512, words, -1)
    t1 = m.tiles[1]
    assert rec[s_cycle] == (False, 16) and rec[s_cycle + 2] == (True, 17)
    assert (t1.uo_out >> 2) & 3 == 0b10 and t1.threads[1].pc == 18
    # control, one cycle later: thread 1 runs during S + 1, the write is ignored (10.3)
    m, s2, rec = _h3_run(mem512, words, 1)
    t1 = m.tiles[1]
    assert rec[s_cycle + 1] == (True, 8) and rec[s_cycle + 2] == (True, 9)
    assert (t1.uo_out >> 2) & 3 == 0b01 and t1.threads[1].pc == 10


# ---------------------------------------------------------------- SEMANTICS 0.12.3 (D-098), both tile kinds

CTRL_REG, IRQEN_REG, CR_CTRL_REG, CAP_BUF_REG, REP_CFG_REG = 0x00, 0x0C, 0x11, 0x13, 0x14


def _during(spi, m, k=1):
    """Record, before every step, the state during that cycle: tile k's
    cap_armed, cap_done and the chip's uo[1] (the IRQ, section 11)."""
    rec = {}

    def on(mm):
        cr = mm.tiles[k].cr
        rec[mm.cycle] = (cr.cap_armed, cr.cap_done, mm.pads()[0] >> 1 & 1)
    spi.on_cycle = on
    return rec


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_s6_group_byte_bit_3_reads_0(mem512, words, ver):
    # 10.4 (0.12.3): CAP_CFG and REP_CFG read back "the bytes last written,
    # except bit 3 of the group byte (CAP_CFG byte 0, REP_CFG byte 0), which
    # is not stored and reads 0". CAP_CFG byte 1 keeps all 8 bits.
    m, spi = _tile1(mem512, words)
    spi.write(CAP_CFG_REG, [0xFF, 0xFF])
    spi.write(REP_CFG_REG, [0xFF])
    assert spi.read(CAP_CFG_REG, 2) == [0xF7, 0xFF]
    assert spi.read(REP_CFG_REG, 1) == [0xF7]
    # control: the other bits are stored (bit 3 0 written, every other bit varies)
    spi.write(CAP_CFG_REG, [0x05, 0x3C])
    spi.write(REP_CFG_REG, [0xA2])
    assert spi.read(CAP_CFG_REG, 2) == [0x05, 0x3C]
    assert spi.read(REP_CFG_REG, 1) == [0xA2]
    spi.write(CAP_CFG_REG, [0x08, 0x08])                # bit 3 alone: group byte 0, byte 1 keeps it
    spi.write(REP_CFG_REG, [0x08])
    assert spi.read(CAP_CFG_REG, 2) == [0x00, 0x08]
    assert spi.read(REP_CFG_REG, 1) == [0x00]


S7_PROG = """
        ldi   r1, {arm}
        delay 40
        capc  r1        ; ARM (r1 = 1) or nothing (r1 = 0)
        start           ; thread 1
        halt
    .org 8
        nop
        halt
"""


def _s7_run(mem512, words, arm):
    """Tile 1, threads stopped, capture group 0 with trigger mask 0 and
    cap_len 4 at base 0x40. Thread 0 runs CAPC r1; START; HALT. Returns
    the START cycle S, the first cycle thread 1 executes, and cap_w after
    each cycle."""
    m, spi = _tile1(mem512, words)
    t = m.tiles[1]
    prog, _ = asm(S7_PROG.format(arm=arm))
    t.load(prog[:words])
    spi.write(CAP_CFG_REG, [0x00, 0x00])
    spi.write(CAP_BUF_REG, [0x40, 4, 0])
    spi.write(PC1_REG, [8])
    log = []
    step = t.step

    def logged():
        c, tid, pc = t.cycle, t.cycle & 1, t.threads[t.cycle & 1].pc
        r = step()
        log.append((c, tid, pc, t.executed, t.cr.cap_w))
        return r
    t.step = logged
    spi.write(CTRL_REG, [0x01])
    spi.steps(300)
    s = [c for c, tid, pc, ex, _ in log if tid == 0 and ex and pc == 3]      # START at word 3
    f = [c for c, tid, pc, ex, _ in log if tid == 1 and ex]
    assert len(s) == 1 and f
    cap_w = {c: w for c, _, _, _, w in log}
    return s[0], f[0], cap_w, t


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_s7_start_after_an_engine_used_the_fetch(mem512, words, ver):
    # Section 9 (0.12.3) with 2.1: START's other thread "executes from
    # PC[other] at its next slot (the very next cycle; if an engine used the
    # START cycle's fetch, its slot after that, two cycles later, 2.1)".
    # Thread 0 commits CAPC (ARM) at slot S - 2: ARM lands at its end (14.2);
    # S - 1 triggers (trigger mask 0, 14.3) and queues the entry {0, s}; S is
    # free (14.1: thread 1, the owner of S + 1, is not running during S) and
    # the capture writes the entry then, so the fetch for S + 1 is invalid.
    s, f, cap_w, t = _s7_run(mem512, words, 1)
    assert cap_w[s - 1] == 0 and cap_w[s] == 1              # the engine wrote memory in S
    assert f == s + 3                                       # two cycles later than S + 1
    assert t.threads[1].halted and t.threads[1].pc == 10    # NOP, HALT ran
    # control: no capture, the very next cycle
    s0, f0, cap_w0, t0 = _s7_run(mem512, words, 0)
    assert s0 == s and cap_w0[s0] == 0
    assert f0 == s0 + 1
    assert t0.threads[1].halted and t0.threads[1].pc == 10


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_s8_arm_with_cap_len_0(mem512, words, ver):
    # 14.2 (0.12.3): at the end of the ARM cycle, "with cap_len = 0:
    # cap_armed <= 0 and cap_done <= 1"; 14.4: "ARM clears it, except an ARM
    # with cap_len = 0, after which it is 1". ARM from a CR_CTRL write lands
    # at the end of e + 4 (10.2); IRQ bit 6 is cap_done (14.8, 11), so uo[1]
    # is 1 from e + 5 with IRQEN = 0x40.
    m, spi = _tile1(mem512, words)
    spi.write(IRQEN_REG, [0x40])
    spi.write(CAP_CFG_REG, [0x00, 0x00])                # group 0, trigger mask 0
    spi.write(CAP_BUF_REG, [0x40, 0, 0])                # cap_len 0
    rec = _during(spi, m)
    spi.write(CR_CTRL_REG, [0x01])                      # ARM
    e = spi.rise8[1]
    assert rec[e + 4] == (0, 0, 0)                      # never armed before: done 0, IRQ 0
    assert rec[e + 5] == (0, 1, 1)                      # done at once
    assert all(rec[c] == (0, 1, 1) for c in rec if c >= e + 5)
    assert spi.read(CR_CTRL_REG, 1) == [0x04]           # 14.8: done, not active
    # control: ARM with cap_len 1 clears cap_done; the capture records one
    # entry (trigger at e + 5, written at e + 6, the port free) and is done
    # again at the end of e + 6
    spi.write(CAP_BUF_REG, [0x40, 1, 0])
    rec = _during(spi, m)
    spi.write(CR_CTRL_REG, [0x01])
    e = spi.rise8[1]
    assert rec[e + 4] == (0, 1, 1)
    assert rec[e + 5] == (1, 0, 0) and rec[e + 6] == (0, 0, 0) and rec[e + 7] == (0, 1, 1)
    # after that finished capture, an ARM with cap_len 0 does not clear
    # cap_done: the IRQ stays 1 in every cycle
    spi.write(CAP_BUF_REG, [0x40, 0, 0])
    rec = _during(spi, m)
    spi.write(CR_CTRL_REG, [0x01])
    e = spi.rise8[1]
    assert e + 6 in rec and all(rec[c] == (0, 1, 1) for c in rec)
    assert spi.read(CR_CTRL_REG, 1) == [0x04]
    spi.on_cycle = None


Q50_SPIN = """
    top: jmp top
"""
Q50_HALT = """
        delay 250
        halt
"""
Q50_WORDS = {0x10: 0x1234, 0x11: 0x5678, 0x12: 0x9ABC, 0x13: 0xDEF0}


def _q50_setup(mem512, words, prog):
    m, spi = _tile1(mem512, words)
    t = m.tiles[1]
    if prog is not None:
        p, _ = asm(prog)
        t.load(p[:words])
    for a, w in Q50_WORDS.items():
        t.imem[a] = w
    spi.write(IMEM_ADDR_REG, [0x10])
    return m, spi, t


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_q50_imem_data_read_while_a_thread_runs(mem512, words, ver):
    # 10.4 (0.12.3): "a high byte that completes while a thread runs neither
    # advances the address nor starts a read". Thread 0 spins through two
    # words read (bytes unspecified, D-038); stopped afterwards, IMEM_ADDR
    # still reads the start address.
    m, spi, t = _q50_setup(mem512, words, Q50_SPIN)
    spi.write(CTRL_REG, [0x01])
    assert t.threads[0].running
    spi.read(IMEM_DATA_REG, 4)
    spi.write(CTRL_REG, [0x00])
    assert not t.threads[0].running
    assert spi.read(IMEM_ADDR_REG, 2) == [0x10, 0x00]
    # control: the same read with both threads stopped returns the words and
    # leaves start + 2 (10.4: "after n words read with the threads stopped
    # the address is start + n")
    m, spi, t = _q50_setup(mem512, words, None)
    assert spi.read(IMEM_DATA_REG, 4) == [0x34, 0x12, 0x78, 0x56]
    assert spi.read(IMEM_ADDR_REG, 2) == [0x12, 0x00]


def _q50_halt_run(mem512, words, d):
    """Thread 0 runs DELAY 250; HALT: H is the HALT cycle, the last cycle it
    runs. d = None: find H. Otherwise read two IMEM_DATA words timed so
    that data byte 1 (word 0's high byte) completes in H + d (its e + 3,
    10.2), then return (bytes, IMEM_ADDR's two bytes)."""
    m, spi, t = _q50_setup(mem512, words, Q50_HALT)
    run = {}
    spi.on_cycle = lambda mm: run.__setitem__(mm.cycle, bool(mm.tiles[1].threads[0].running))
    spi.write(CTRL_REG, [0x01])
    if d is None:
        spi.steps(700)
        h = max(c for c in run if run[c])
        assert not run[h + 1] and t.threads[0].halted
        return h
    probe = Spi(KeyerN(1))
    c0 = probe.m.cycle
    probe.read(IMEM_DATA_REG, 4)
    e1 = probe.rise8[2] - c0                            # e of data byte 1, from CS_n low
    h = _q50_halt_run.h[(mem512, words)]
    spi.step_to(h + d - 3 - e1)
    got = spi.read(IMEM_DATA_REG, 4)
    assert spi.rise8[2] + 3 == h + d
    assert run[h] and not run[h + 1]
    spi.on_cycle = None
    return got, spi.read(IMEM_ADDR_REG, 2)


_q50_halt_run.h = {}


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_q50_imem_data_advance_needs_threads_stopped_at_e_plus_3(mem512, words, ver):
    # 10.4 (0.12.3): the address advances "at the end of the cycle each high
    # byte completes (e + 3), if both threads are stopped during that
    # cycle, so the word read at that byte's e + 4 is the one at the
    # advanced address". Thread 0 halts at the end of H. Word 0's bytes are
    # unspecified (the command byte completed while it ran) and not checked.
    _q50_halt_run.h[(mem512, words)] = _q50_halt_run(mem512, words, None)
    # byte 1 completes in H + 1, both threads stopped: advance to 0x11, read
    # 0x11 at e + 4 (bytes 2, 3); byte 3 then advances to 0x12
    got, addr = _q50_halt_run(mem512, words, 1)
    assert got[2:] == [0x78, 0x56]
    assert addr == [0x12, 0x00]
    # byte 1 completes in H, thread 0 running during it (stopped from H + 1,
    # e + 4): no advance and no read; byte 3, stopped, advances to 0x11
    got, addr = _q50_halt_run(mem512, words, 0)
    assert addr == [0x11, 0x00]


def _q51_write_run(mem512, words, d):
    """As _q50_halt_run, for a one-pair IMEM_DATA write of 0xBEEF at 0x20
    timed so that its high byte (data byte 1) completes in H + d (e + 3,
    10.2). Returns (IMEM[0x20], IMEM_ADDR's two bytes); d = None: H."""
    m, spi, t = _q50_setup(mem512, words, Q50_HALT)
    t.imem[0x20] = 0x1111
    spi.write(IMEM_ADDR_REG, [0x20])
    run = {}
    spi.on_cycle = lambda mm: run.__setitem__(mm.cycle, bool(mm.tiles[1].threads[0].running))
    spi.write(CTRL_REG, [0x01])
    if d is None:
        spi.steps(700)
        h = max(c for c in run if run[c])
        assert not run[h + 1] and t.threads[0].halted
        return h
    probe = Spi(KeyerN(1))
    c0 = probe.m.cycle
    probe.write(IMEM_DATA_REG, [0xEF, 0xBE])
    e1 = probe.rise8[2] - c0
    h = _q51_write_run.h[(mem512, words)]
    spi.step_to(h + d - 3 - e1)
    spi.write(IMEM_DATA_REG, [0xEF, 0xBE])
    assert spi.rise8[2] + 3 == h + d
    assert run[h] and not run[h + 1]
    spi.on_cycle = None
    return t.imem[0x20], spi.read(IMEM_ADDR_REG, 2)


_q51_write_run.h = {}


@pytest.mark.parametrize("mem512, words, ver", KINDS)
def test_q51_imem_data_write_needs_threads_stopped_when_the_pair_completes(mem512, words, ver):
    # 10.3: "after each pair, if both threads were stopped when the pair
    # completed: IMEM[address] <= {hi, lo} then address <= address + 1";
    # 10.2: "The byte is complete in cycle e + 3." Thread 0 halts at the end
    # of H. Spec-questions Q51.
    _q51_write_run.h[(mem512, words)] = _q51_write_run(mem512, words, None)
    # the pair completes in H + 1, both threads stopped: written, address + 1
    assert _q51_write_run(mem512, words, 1) == (0xBEEF, [0x21, 0x00])
    # completes in H, thread 0 running (stopped from H + 1, when the write
    # is asserted at e + 4): dropped, the address unchanged
    assert _q51_write_run(mem512, words, 0) == (0x1111, [0x20, 0x00])
    # control: completes in H - 1, running in e + 3 and e + 4: dropped
    assert _q51_write_run(mem512, words, -1) == (0x1111, [0x20, 0x00])


# ---------------------------------------------------------------- MCID and MISO (16.2, 10.1)

@pytest.mark.parametrize("n", [1, 2, 5, 8])
def test_mcid(n):
    m = KeyerN(n)
    # 16.2 (0.8): N, then the front-end version, 2 from 0.8, then 0
    assert run(host(m).read(MCID, 4)) == [n, 2, 0, 0]
    assert run(host(m).mcid()) == (n, 2)


def test_front_end_miso_timing():
    m = KeyerN(8)
    spi = Spi(m)
    spi.steps(5)
    spi.write(OWN, [0x80])                         # own[uio0] = tile 7
    assert all(p[0] & 1 == 0 for _, p in spi.trace)   # a write never moves MISO
    spi.trace.clear()
    got = spi.read(OWN, 2)
    assert got == [0x80, 0x01]
    f = spi.fall_after[0]                          # first SCK fall after the command byte
    g = spi.fall_after[0] + 2 * spi.half           # the next fall
    miso = {c: p[0] & 1 for c, p in spi.trace}
    # 10.2: sampled in f + 2 (the acting cycle), MSB on MISO from f + 3; the
    # next acted fall (g + 2) shifts in bit 6 = 0 from g + 3
    ones = [c for c in sorted(miso) if miso[c]]
    # byte 1 = own[uio1] = 0x01, sampled in fall_after[1] + 2: its LSB is
    # on MISO after the seventh shift, until the fall before CS_n high
    # samples byte 2 (own[uio2] = 0x01, MSB 0)
    f1, f2 = spi.fall_after[1], spi.fall_after[2]
    lsb = f1 + 7 * 2 * spi.half
    assert ones == list(range(f + 3, g + 3)) + list(range(lsb + 3, f2 + 3))
    assert f2 + 3 < spi.cs_high + 2


def test_miso_is_zero_outside_reads_and_after_cs_high():
    m = KeyerN(2)
    spi = Spi(m)
    spi.steps(5)
    spi.write(OWN, [0x03, 0x03, 0x03])
    spi.trace.clear()
    assert spi.read(OWN, 1) == [0x03]
    # byte 1 (sampled by the fall before CS_n rises) is 0x03: its MSB is 0;
    # the line is 0 again once the front end acts on CS_n high
    r = spi.cs_high
    assert all(p[0] & 1 == 0 for c, p in spi.trace if c >= r + 2)
    assert all(p[0] & 1 == 0 for c, p in spi.trace if c <= spi.fall_after[0] + 2)


def _miso_ones(spi):
    return [c for c, p in spi.trace if p[0] & 1]


def test_front_end_miso_holds_the_last_bit_through_the_acting_cycle():
    # 10.1 (0.6.1, D-070): in a read MISO carries data up to and including
    # the cycle that acts on CS_n high (pad rise r + 2), still showing the
    # bit the last acted SCK fall put there, and is 0 from r + 3. Only a
    # byte with bit 7 set shows it, so N = 8 and tile 7 owns uio0 and uio1.
    m = KeyerN(8)
    spi = Spi(m)
    spi.steps(5)
    spi.write(OWN, [0x80, 0x80])
    assert _miso_ones(spi) == []                   # a write never moves MISO
    spi.trace.clear()
    assert spi.read(OWN, 1) == [0x80]
    h, r = spi.half, spi.cs_high
    f0, f1 = spi.fall_after                        # f1: the fall before CS_n rises
    assert r == f1 + h
    # byte 0 = 0x80: sampled in f0 + 2, MSB from f0 + 3 until the next acted
    # fall shifts in bit 6 (f0 + 2h + 3); byte 1 = own[uio1] = 0x80 is
    # sampled by f1 (in f1 + 2), its MSB on MISO from f1 + 3 through r + 2
    assert _miso_ones(spi) == list(range(f0 + 3, f0 + 2 * h + 3)) + list(range(f1 + 3, r + 3))
    miso = {c: p[0] & 1 for c, p in spi.trace}
    assert (miso[r + 1], miso[r + 2], miso[r + 3]) == (1, 1, 0)
    # 0 between transactions and through the next write's command and data
    spi.trace.clear()
    spi.steps(10)
    spi.write(OWN, [0x80])
    assert _miso_ones(spi) == []


def test_front_end_miso_read_ending_on_a_zero_bit_stays_zero():
    # the same read one byte longer: the byte sampled by the fall before
    # CS_n rises is own[uio2] = 0x01 (MSB 0), so MISO is 0 from the cycle
    # that bit 0 of byte 1 (0) is shifted out, through and after r + 2
    m = KeyerN(8)
    spi = Spi(m)
    spi.steps(5)
    spi.write(OWN, [0x80, 0x80, 0x01])
    spi.trace.clear()
    assert spi.read(OWN, 2) == [0x80, 0x80]
    h, r = spi.half, spi.cs_high
    f0, f1, f2 = spi.fall_after
    assert _miso_ones(spi) == list(range(f0 + 3, f0 + 2 * h + 3)) + list(range(f1 + 3, f1 + 2 * h + 3))
    assert f1 + 2 * h + 3 < f2 + 3 < r + 2
    spi.trace.clear()
    spi.steps(10)
    assert _miso_ones(spi) == []


def test_tile_miso_holds_the_last_bit_through_the_acting_cycle():
    # 10.1 holds for every tile too (TileHost shares the timing): IMEM_ADDR
    # reads "address, then 0", repeating (10.4), so the byte sampled by the
    # fall before CS_n rises in a two-byte read is the address, 0x80
    m = KeyerN(1)
    spi = Spi(m)
    spi.steps(5)
    spi.write(0x04, [0x80])                        # IMEM_ADDR
    assert _miso_ones(spi) == []
    spi.trace.clear()
    assert spi.read(0x04, 2) == [0x80, 0x00]
    h, r = spi.half, spi.cs_high
    f0, _, f2 = spi.fall_after
    assert _miso_ones(spi) == list(range(f0 + 3, f0 + 2 * h + 3)) + list(range(f2 + 3, r + 3))
    spi.trace.clear()
    spi.steps(10)
    assert _miso_ones(spi) == []


def test_without_tile_hosts_the_front_end_still_decodes():
    """tile_hosts=False (the lockstep harness mirrors the tiles' host
    effects from the RTL): a CTRL write reaches no tile here, the front end
    still takes CORESEL and OWN and answers MCID."""
    m = KeyerN(2, tile_hosts=False)
    spi = Spi(m)
    spi.steps(5)
    spi.write(0x00, [0x01])
    spi.write(CORESEL, [0x03])
    spi.write(OWN, [0x02])
    assert not m.tiles[0].threads[0].running
    assert (m.sel, m.own[0]) == (0x03, 0x02)
    assert spi.read(MCID, 2) == [2, 2]


# ---------------------------------------------------------------- keyerhost on the model

def test_keyerhost_core_option_loads_one_tile():
    m = KeyerN(2)
    t = ModelTransport(m)
    h = kh.KeyerHost(t)
    out = run(kh.command(h, ["--core", "1", "load", "1234", "5678"]))
    assert out == "loaded 2 words"
    assert m.tiles[1].imem[:2] == [0x1234, 0x5678]
    assert m.tiles[0].imem[:2] == [0, 0]
    assert m.sel == 0b01                           # --core puts the tile select back (BUGS 142)
    assert run(kh.command(h, ["mcid"])) == "tiles 2 front end version 2"
    assert run(kh.command(h, ["coresel", "1"])) == "coresel 01"
    assert run(kh.command(h, ["irqsrc"])) == "irqsrc 00"
    assert run(kh.command(h, ["own", "2"])).startswith("own 02 01")


def test_keyerhost_selftest_on_tile_1():
    m = KeyerN(2)
    assert run(kh.selftest_all(host(m, core=1))) == isa.ISA_VERSION == 4
    assert m.tiles[0].imem == [0] * 512            # tile 0 never saw a write
    assert m.tiles[1].imem[511] == (511 * 0x1357 + 0x2468) & 0xFFFF   # the whole 512 words (ISA 4)


def test_pc_main_core_prefix_reaches_every_board_call():
    calls = []

    def call(av, capture=False):
        calls.append(av)
        return 0, ""

    assert kh._pc_main(["--core", "1", "id"], call=call) == 0
    assert calls == [["--core", "1", "id"]]


def test_core_select_batch_prefixes_one_coresel_write():
    seen = []

    class T:
        async def xfer(self, cmd, data):
            seen.append((cmd, data))
            return [0] * len(data)

        async def xfer_batch(self, ops):
            seen.extend(ops)
            return [[0] * len(d) for _, d in ops]

        async def idle(self, n):
            pass

        async def reset(self):
            pass

    h = kh.KeyerHost(T(), core=2)
    assert run(h.batch([("w", 0, [1]), ("r", 1, 1)])) == [None, [0]]
    assert seen == [(0xF0, [0x04]), (0x80, [1]), (0x01, [0])]
