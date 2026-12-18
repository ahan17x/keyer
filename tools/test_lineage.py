"""Lineage of SEMANTICS 0.7 (section 17, DECISIONS D-071, D-072): under the
constraint of section 17 a 0.7 tile is cycle-identical to a 0.6.1 tile.

The 0.6.1 models are kept as fixtures, unchanged: tools/legacy/keyersim_v061.py
and tools/legacy/keyersim_n_v061.py are `git show multi:tools/keyersim.py`
and `git show multi:tools/keyersim_n.py` (multi at fcacfac, the code tag
`keyer-s0` is to carry). They import `keyer_isa`, which _legacy() (through
keyersim_s0.load()) points at keyer-s0's table while they load: today's
table with ISA_VERSION 3 and without the CRC unit's eight names (15.10,
0.13), so serializer function codes 6 to 13 complete with no effect there,
as in 0.6.1; and the legacy Keyer-N model imports `keyersim`, which it
points at the 0.6.1 copy.

1. Every fw/*.s image (60 MHz, the default CLK_HZ), at the Machine level:
   both threads started at the firmware's entry points, random pin levels,
   random inbox pushes and outbox pops, a stop / PC write / restart of
   thread 1, and, where the program leaves room, a capture and a replay in
   words below 256. The full state of both models is compared after every
   cycle, the trace and the pin events at the end. The test also checks it
   stays inside the constraint (no PC or LR of 256 or more in the 0.7 model).
2. Host sequences at the pin level, through keyerhost on Keyer-N
   (keyersim_n.ModelTransport) with one and two tiles: program loads and
   read-backs, PC writes and reads, FIFOs, capture and replay through the
   host registers, reads of CAP_BUF and CR_COUNT of at most two bytes and
   of ID of one byte (17.3). Every byte read and every pad event agree.
3. The constraint is needed: outside it the two differ, in the byte 17
   names (CR_COUNT's third byte) and in two cases 17 does not name (a CALL
   at word 255, an IMEM_DATA transfer that ends at word 255; spec
   questions Q27 and Q28 in docs/spec-questions.md), and in a third:
   the serializer's mode 3 (SEMANTICS 0.11 section 15.8), which 0.6.1
   treats as off. Firmware that selects it (MODE3_FW) is left out of 1
   (spec-questions Q43: section 17 does not yet exclude mode 3). So is
   firmware that uses stage 3b (SEMANTICS 0.12 15.9: mode-2 receive on pin
   11 + k, capture and replay group 7; constraints 6 and 7), STAGE3B_FW.
   And the CRC unit (SEMANTICS 0.13 15.10, constraint 8): a CRC instruction
   computes in 0.7 and does nothing in 0.6.1; no firmware in 1 uses one
   (the firmware that does, STAGE3A_FW, is left out of 1).
"""

import importlib.util
import os
import random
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

FW = os.path.join(HERE, "..", "fw")
LEGACY = os.path.join(HERE, "legacy")

_LEGACY_MODS = {}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _legacy():
    """(keyersim 0.6.1, keyersim_n 0.6.1), loaded once, with keyer-s0's
    encoding table (keyersim_s0.load(): ISA version 3, no CRC unit). The
    fixtures cannot load with today's table: their dispatch table has no
    handler for the CRC unit's names (0.13)."""
    if not _LEGACY_MODS:
        sim, simn = keyersim_s0.load()
        assert sim.IMEM_WORDS == 256 and simn.Machine is sim.Machine
        assert os.path.samefile(sim.__file__, os.path.join(LEGACY, "keyersim_v061.py"))
        assert os.path.samefile(simn.__file__, os.path.join(LEGACY, "keyersim_n_v061.py"))
        _LEGACY_MODS.update(sim=sim, simn=simn)
    return _LEGACY_MODS["sim"], _LEGACY_MODS["simn"]


def test_the_fixtures_are_the_0_6_1_models():
    sim, simn = _legacy()
    assert keyersim.IMEM_WORDS == 512 and sim.IMEM_WORDS == 256
    assert len(sim.Machine().imem) == 256 and len(keyersim.Machine().imem) == 512
    assert "version 0.6.1" in simn.__doc__ and "version 0.5" in sim.__doc__


# ---------------------------------------------------------------- state

_THREAD = ("regs", "pc", "lr", "z", "c", "period", "prescale", "now", "deadline",
           "running", "halted", "blocked", "delay_left")
_CR = keyersim.CaptureReplay.CONFIG + (
    "cap_armed", "cap_trig", "cap_done", "cap_ovf", "cap_was_armed", "cap_last", "cap_prev",
    "cap_dt", "cap_n", "cap_w", "rep_active", "rep_done", "rep_under", "rep_k", "rep_f",
    "rep_dt", "rep_n", "pf_inflight", "pf_word")


def snapshot(m):
    """Every architectural and engine state the two models share (13)."""
    th = tuple((tuple(t.regs),) + tuple(int(getattr(t, n)) for n in _THREAD[1:])
               + (tuple(t.inbox), tuple(t.outbox)) for t in m.threads)
    cr = m.cr
    return (m.cycle, m.uio_out, m.uio_oe, m.uo_out, m.od_mask, m.irq_en, m.status(), m.irq(),
            m.pad(), m.executed, th,
            tuple(getattr(cr, n) for n in _CR) + (tuple(cr.queue), tuple(cr.pf)),
            tuple(getattr(m.ser, n) for n in keyersim.Serializer.FIELDS))


RETIRE = ("cycle", "tid", "pc", "word", "done")


def _trace(m):
    return [tuple(getattr(r, f) for f in RETIRE) for r in m.trace]


def in_constraint(m):
    """17.1, seen from the 0.7 model: no PC or LR has reached 256."""
    return all(t.pc < 256 and t.lr < 256 for t in m.threads)


# ---------------------------------------------------------------- 1. firmware at the Machine level

CYCLES = 20000
# Firmware written for keyer-s1's 512-word tile 0 (SEMANTICS 17: a program
# past word 255 leaves the lineage constraint by design). They are checked
# against tile 0 instead: test_tile0_only_firmware_fits_512_words below.
TILE0_ONLY = ("usb_hid_keyboard.s",)
FW_FILES = sorted(f for f in os.listdir(FW) if f.endswith(".s") and f not in TILE0_ONLY)
# Firmware that uses the serializer's mode 3 (15.8, from 0.11): outside the
# lineage (spec-questions Q43); test_outside_the_constraint_mode_3_differs.
# A new mode-3 program not listed here fails test_firmware_runs_identically.
MODE3_FW = ("spi_ser_master.s",)
# Firmware that uses stage 3b (15.9, from 0.12): outside constraints 6, 7;
# test_outside_the_constraint_stage_3b_differs.
STAGE3B_FW = ("eth_10bt_echo.s",)
# Firmware that uses the CRC unit (15.10, from 0.13): outside constraint 8;
# test_outside_the_constraint_crc_unit_differs. A new one not listed here
# fails test_lineage_firmware_uses_no_crc_instruction.
STAGE3A_FW = ("usb_power_delivery_crc.s",)
LINEAGE_FW = [f for f in FW_FILES if f not in MODE3_FW + STAGE3B_FW + STAGE3A_FW]
T1_ENTRY = ("feed", "t1_init", "rx_init", "cap_demo")      # the thread-1 entry points the fw tests use


def _fw_image(name):
    with open(os.path.join(FW, name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": 60000000})
    return words, syms


def test_every_firmware_image_is_within_words_0_to_255_and_unchanged_by_512_word_images():
    """17.1's static part and the assembler's: every image fits in 256
    words, and the 512-word image is the 256-word one followed by zeros."""
    assert len(FW_FILES) >= 15
    for name in FW_FILES:
        words, _ = _fw_image(name)
        assert max(words) < 256, name
        full = keyerasm.to_list(words)
        assert len(full) == 512 and full[:256] == keyerasm.to_list(words, size=256) and not any(full[256:])


def test_tile0_only_firmware_fits_512_words():
    """Each TILE0_ONLY image assembles within keyer-s1 tile 0's 512 words
    and really needs them (else it belongs in FW_FILES)."""
    for name in TILE0_ONLY:
        words, _ = _fw_image(name)
        assert 255 < max(words) < 512, name


def _drive(rng, models, cycles, pc1, capture_room):
    """Step both models with the same random stimulus, comparing the full
    state after every cycle. models = (new, old)."""
    new = models[0]
    popped = []
    stop_at = rng.randrange(cycles // 4, cycles // 2)
    cap_at = rng.randrange(100, cycles // 4)
    for i in range(cycles):
        if i % rng.choice((3, 7, 11)) == 0:
            ui, uio = rng.randrange(256), rng.randrange(256)
            for m in models:
                m.ext_ui, m.ext_uio = ui, uio
        for m in models:
            m.step()
        # host effects of the cycle just stepped, identical on both
        if rng.random() < 0.1:
            tid, b = rng.randrange(2), rng.randrange(256)
            assert len({m.host_inbox_push(tid, b) for m in models}) == 1
        if rng.random() < 0.05:
            tid = rng.randrange(2)
            got = {m.host_outbox_pop(tid) for m in models}
            assert len(got) == 1
            popped.append(got.pop())
        if pc1 is not None and i == stop_at:
            for m in models:
                m.host_run(1, False)
        if pc1 is not None and i == stop_at + 3:
            assert len({m.host_set_pc(1, pc1) for m in models}) == 1
            for m in models:
                m.threads[1].soft_reset()
        if pc1 is not None and i == stop_at + 5:
            for m in models:
                m.host_run(1, True)
        if capture_room and i == cap_at:
            base, length = capture_room
            for m in models:
                m.host_cap_cfg(0x10 | (0xF << 4))           # group 0 (uio0-3), all four watched
                m.host_cap_buf(base | (length << 8))        # 16-bit: bytes 0 and 1 (17.2)
                m.host_rep_cfg(0x01 | (0x0 << 4))           # group 1, drive mask 0: no pin effect
                m.host_rep_buf(base | (0 << 8))             # length 0: the capture's count
                m.host_cr_ctrl(1)
        if capture_room and i == cap_at + cycles // 8:
            for m in models:
                m.host_cr_ctrl(2 | 4)                       # DISARM, START
        assert in_constraint(new), "the stimulus left the lineage constraint at cycle %d" % new.cycle
        a, b = snapshot(models[0]), snapshot(models[1])
        assert a == b, "cycle %d: 0.7 %r\n0.6.1 %r" % (new.cycle, a, b)
    return popped


@pytest.mark.parametrize("name", LINEAGE_FW)
def test_firmware_runs_identically_on_0_6_1_and_0_7(name):
    sim, _ = _legacy()
    words, syms = _fw_image(name)
    image = keyerasm.to_list(words, size=256)
    new, old = keyersim.Machine(trace=True), sim.Machine(trace=True)
    new.load(image)
    old.load(image)
    assert new.imem[:256] == old.imem and not any(new.imem[256:])
    pc1 = next((syms[s] for s in T1_ENTRY if s in syms), None)
    for m in (new, old):
        m.host_run(0, True)
        if pc1 is not None:
            m.host_set_pc(1, pc1)
            m.host_run(1, True)
    top = max(words) + 1
    capture_room = (top, min(48, 256 - top)) if 256 - top >= 16 else None
    rng = random.Random(name)
    _drive(rng, (new, old), CYCLES, pc1, capture_room)
    assert new.cycle == old.cycle == CYCLES and new.trace
    assert _trace(new) == _trace(old)
    assert new.pin_events == old.pin_events
    assert new.imem[:256] == old.imem and not any(new.imem[256:])


# ---------------------------------------------------------------- 2. host sequences at the pin level

def _chips(n):
    _, simn = _legacy()
    return keyersim_n.KeyerN(n, trace=True), simn.KeyerN(n, trace=True)


def _both(n, seq):
    """Run the host coroutine seq(host, chip) on a 0.7 and a 0.6.1 Keyer-N;
    returns the two results and the chips. Each chip gets `pads_seen`, its
    pads (uo, uio_out, uio_oe) during every cycle, and `rd_k_seen`, tile
    0's (command, read bytes sampled) during every cycle."""
    out = []
    chips = _chips(n)
    for chip in chips:
        chip.pads_seen, chip.rd_k_seen = [], []

        def on_cycle(m):
            m.pads_seen.append(m.pads())
            m.rd_k_seen.append((m.hosts[0].cmd, m.hosts[0].rd_k))
        h = kh.KeyerHost(keyersim_n.ModelTransport(chip, on_cycle=on_cycle))
        out.append(kh.run_sync(seq(h, chip)))
    return out, chips


def _same_chips(chips):
    new, old = chips
    assert new.pads_seen == old.pads_seen
    assert new.pad_events == old.pad_events
    assert new.cycle == old.cycle
    for tn, to in zip(new.tiles, old.tiles):
        assert snapshot(tn) == snapshot(to)
        assert _trace(tn) == _trace(to)
        assert tn.imem[:256] == to.imem and not any(tn.imem[256:])


def _src(name):
    words, syms = _fw_image(name)
    return keyerasm.to_list(words, size=max(words) + 1), syms


async def _seq_uart(h, chip):
    """Load, read back, PCs, FIFOs, pins, soft reset: every read within 17.3."""
    words, syms = _src("uart.s")
    log = []
    await h.stop()
    await h.load_program(words)
    log.append(await h.read_program(0, len(words)))
    log.append(await h.read(kh.R_IMEM_ADDR, 2))
    await h.set_pc(0, 0)
    await h.set_pc(1, syms["rx_init"])
    log.append((await h.get_pc(0), await h.get_pc(1), await h.read(kh.R_PC1, 4)))
    log.append(await h.read(kh.R_ID, 1))
    await h.run(0b11)
    await h.push(0, [0x55, 0xA3, 0x0F])
    await h.t.idle(3000)
    log.append((await h.levels(), await h.status(), await h.pins(), await h.pinout()))
    log.append(await h.pop(0) + await h.pop(1))
    await h.write(kh.R_PC0, [0x20, 0])                     # ignored: thread 0 runs
    await h.stop()
    log.append(await h.read(kh.R_PC0, 2))
    await h.soft_reset(0b11)
    await h.write(kh.R_PC0, [0x07, 0x00])
    log.append((await h.read(kh.R_PC0, 2), await h.read(kh.R_STAT, 1), await h.read(kh.R_CTRL, 1)))
    await h.write(kh.R_IMEM_ADDR, [0x10, 0x00])
    log.append(await h.read(kh.R_IMEM_ADDR, 4))
    return log


def test_host_sequence_uart_is_identical():
    (a, b), chips = _both(1, _seq_uart)
    assert a == b
    _same_chips(chips)


async def _seq_capture(h, chip):
    """A replay on uo2/uo3 captured by the same group, as selftest_capture_replay,
    with the reads of 17.3 (CAP_BUF and CR_COUNT two bytes, no ID version).
    Byte 0 of every two-byte CAP_BUF, REP_BUF and CR_COUNT read is below
    0x80: the falling SCK edge after byte 1 samples byte 2 onto MISO
    (10.1), and 0.6.1's byte 2 repeats byte 0 (spec question Q29)."""
    log = []
    await h.stop()
    wave = [(0, 0x4), (5, 0xC), (3, 0x8), (9, 0x0), (40, 0x4), (2, 0xC), (7, 0x0)]
    await h.replay_load(wave, base=0x40)
    await h.replay_config(group=4, mask=0xC, base=0x40, length=len(wave))
    await h.capture_config(group=4, mask=0xC, trigger_pattern=0x4, trigger_mask=0xC, base=0x70, length=len(wave))
    await h.capture_arm()
    log.append(await h.cr_status())
    await h.replay_start()
    for _ in range(50):
        if (await h.cr_status())["capture_done"]:
            break
        await h.t.idle(50)
    log.append(await h.cr_status())
    log.append(await h.read(kh.R_CR_COUNT, 2))
    log.append(await h.read(kh.R_CAP_BUF, 2))
    log.append(await h.read(kh.R_REP_BUF, 2))
    log.append(await h.read(kh.R_CAP_CFG, 2))
    log.append(await h.read_program(0x70, 7))
    # replay of the capture with length 0 (n_rep = cap_w = 7: 0x70 + 7 <= 256)
    await h.replay_config(group=4, mask=0xC, base=0x70, length=0)
    await h.replay_start()
    await h.t.idle(400)
    log.append((await h.cr_status(), await h.read(kh.R_CR_COUNT, 2)))
    return log


def test_host_sequence_capture_and_replay_is_identical():
    (a, b), chips = _both(1, _seq_capture)
    assert a == b
    assert a[2] == [7, 7]
    _same_chips(chips)


async def _seq_two_tiles(h, chip):
    """Keyer-N, two tiles: a 256-word program (can.s, which ends at word
    255) on both, PCs, a run, the front end; IMEM_ADDR written again before
    any IMEM_ADDR read or IMEM_DATA access (Q28)."""
    words, syms = _src("can.s")
    assert len(words) == 256
    log = []
    both = kh.KeyerHost(kh.CoreSelect(h.t, 0b11))
    t1 = kh.KeyerHost(h.t, core=1)
    await both.stop()
    await both.load_program(words)
    await both.set_pc(1, syms["feed"])
    log.append(await t1.read_program(0xF0, 8))              # IMEM_ADDR written first (Q28); ends at word 0xF7
    log.append(await t1.read(kh.R_IMEM_ADDR, 2))
    await h.own([0b11] + [0b01] * 13)
    await both.run(0b11)
    await t1.push(1, [0x12, 0x34, 0x56])
    await h.t.idle(2000)
    # MCID's first byte only: its second, the front-end version, is 2 from
    # 0.8 and 1 in 0.6.1, and SEMANTICS 18.5 excludes it (BUGS 115)
    log.append((await t1.status(), await t1.levels(), await h.irqsrc(), (await h.read(kh.R_MCID, 1))[0],
                await h.coresel()))
    await both.stop()
    log.append((await t1.get_pc(0), await t1.get_pc(1), await t1.read(kh.R_CR_COUNT, 2)))
    return log


def test_host_sequence_two_tiles_is_identical():
    (a, b), chips = _both(2, _seq_two_tiles)
    assert a == b
    _same_chips(chips)


# ---------------------------------------------------------------- 3. outside the constraint they differ

def test_outside_the_constraint_cr_count_byte_2_differs():
    """17.3: CR_COUNT's third byte is the one 17 excludes (0.6.1 repeats cap_w)."""
    async def seq(h, chip):
        await h.write(kh.R_CAP_BUF, [0x80, 3])
        await h.write(kh.R_CAP_CFG, [0x00, 0x00])
        await h.write(kh.R_CR_CTRL, [kh.CR_ARM])
        await h.t.idle(20)
        return await h.read(kh.R_CR_COUNT, 3)
    (a, b), _ = _both(1, seq)
    assert a[:2] == b[:2] and a[0] != 0
    assert a[2] == 0 and b[2] == b[0]


def test_outside_the_constraint_mode_3_differs():
    """Mode 3 (15.8, 0.11) is the SPI master in a 0.7 tile and off in
    0.6.1: the same program drives SCK in one and nothing in the other
    (spec-questions Q43)."""
    sim, _ = _legacy()
    src = """
        ldi r1, 2
        sett r1
        ldi r0, 0x33            ; mode 3, rxen, MSB first, pair 0
        sercfg r0
        seri 0xA5
        serwt
        halt
"""
    words, _, _ = keyerasm.assemble(src)
    image = keyerasm.to_list(words, size=256)
    new, old = keyersim.Machine(), sim.Machine()
    for m in (new, old):
        m.load(image)
        m.host_run(0, True)
        m.run(200)
    assert old.pin_events == [] and old.threads[0].running          # SERWT never completes
    assert len([e for e in new.pin_events if e[2] & 1]) and not new.threads[0].running


def test_outside_the_constraint_stage_3b_differs():
    """Stage 3b (15.9, 0.12) is outside constraints 6 and 7: with the
    Manchester receiver on and capture group 7, a 0.7 tile records the
    frame on pin 11 into memory; a 0.6.1 tile watches P and records
    nothing of it."""
    import protomodels_eth_10bt as eth
    sim, _ = _legacy()
    frame = eth.frame_bytes([1] * 6, [2] * 6, 0x88B5, list(range(46)))
    halves = []
    for byte in eth.PREAMBLE + frame:
        for i in range(8):
            halves += [0, 1] if (byte >> i) & 1 else [1, 0]
    levels = [0] * 30 + [h for h in halves + [1] * 6 for _ in range(3)] + [0] * 60
    src = """
        ldi r1, 3
        sett r1
        ldi r0, 0x1A            ; mode 2, CRC-32, rxen, pair 0
        sercfg r0
        ldi r0, 1
        capc r0                 ; ARM
        serrx r0
        halt
"""
    words, _, _ = keyerasm.assemble(src)
    image = keyerasm.to_list(words, size=256)
    new, old = keyersim.Machine(), sim.Machine()
    for m in (new, old):
        m.load(image)
        m.host_cap_cfg(0x0007)
        m.host_cap_buf(64 | (100 << 8))
        m.host_run(0, True)
        for v in levels:
            m.ext_ui = v << 3
            m.step()
    assert new.cr.cap_w == len(frame) and not new.threads[0].running
    assert [new.imem[64 + i] for i in range(len(frame))] == frame
    assert old.cr.cap_w != len(frame) and old.threads[0].running      # SERRX never completes


def _crc_words(words):
    """Addresses of the words that decode, in today's table, as one of the
    CRC unit's instructions (serializer function codes 6 to 13, 15.10)."""
    return [a for a, w in enumerate(words)
            if getattr(isa.decode(w)[0], "name", None) in isa.CRC_G]


def test_lineage_firmware_uses_no_crc_instruction():
    """17.8's static part: no image of 1 contains a word that decodes as a
    CRC instruction (a .word of the same bits would be one too)."""
    for name in LINEAGE_FW:
        words, _ = _fw_image(name)
        assert _crc_words(keyerasm.to_list(words, size=256)) == [], name


def test_outside_the_constraint_crc_unit_differs():
    """Constraint 8 (15.10, 0.13): serializer function codes 6 to 13 are
    the CRC unit in a 0.7+ tile and complete with no effect in 0.6.1. The
    same program computes a reflected CRC-8 (crc_p = 0x8C) of 0x01 and one
    more bit in one and leaves r2 and Z alone in the other. The timing is
    the same: each CRC instruction completes in its slot in both."""
    sim, _ = _legacy()
    src = """
        ldi r0, 0x8C
        crcpl r0                ; crc_p = 0x0000008C
        ldi r1, 0x01
        crcb r1                 ; crc_r = 0x5E
        crc1 r1                 ; and one more step with bit 1
        ldi r2, 0x77
        ldi r3, 0
        cmp r3, r3              ; Z = 1
        crcrl r2                ; r2 = crc_r[15:0], Z = (r2 = 0) = 0
        crcrh r4                ; r4 = 0, Z = 1
        crcrl r5
        halt
"""
    words, _, _ = keyerasm.assemble(src)
    image = keyerasm.to_list(words, size=256)
    assert len(_crc_words(image)) == 6
    new, old = keyersim.Machine(trace=True), sim.Machine(trace=True)
    for m in (new, old):
        m.load(image)
        m.host_run(0, True)
        m.run(60)
    a, b = new.threads[0], old.threads[0]
    assert a.halted and b.halted and _trace(new) == _trace(old)
    x = 0
    for bit in [(0x01 >> i) & 1 for i in range(8)] + [1]:   # 15.10's cstep, rs[0] first
        x = (x >> 1) ^ (0x8C if (x ^ bit) & 1 else 0)
    assert x != 0
    assert (new.ser.crc_p, new.ser.crc_r) == (0x8C, x)
    assert (a.regs[2], a.regs[4], a.regs[5], a.z) == (x, 0, x, 0)
    assert (b.regs[2], b.regs[4], b.regs[5], b.z) == (0x77, 0, 0, 1)
    assert not hasattr(old.ser, "crc_r")


def test_two_byte_read_differs_on_miso_after_the_last_byte_only():
    """Spec question Q29: a two-byte CAP_BUF read with base[7] = 1. The host
    gets the same two bytes, but the falling SCK edge after byte 1 samples
    byte 2, whose bit 7 is on MISO until CS_n high is acted on (10.1, D-070):
    0.6.1's byte 2 is base again (bit 7 = 1), 0.7's is {len[8], base[8]}
    (bit 7 = 0). Every other pad in every cycle is the same."""
    async def seq(h, chip):
        await h.write(kh.R_CAP_BUF, [0xF0, 0x07])
        return await h.read(kh.R_CAP_BUF, 2)
    (a, b), (new, old) = _both(1, seq)
    assert a == b == [0xF0, 0x07]
    diff = [c for c, (x, y) in enumerate(zip(new.pads_seen, old.pads_seen)) if x != y]
    assert diff and len(new.pads_seen) == len(old.pads_seen)
    for c in diff:
        x, y = new.pads_seen[c], old.pads_seen[c]
        assert x[1:] == y[1:] and x[0] ^ y[0] == 1 and (x[0] & 1, y[0] & 1) == (0, 1)
        assert new.rd_k_seen[c] == (kh.R_CAP_BUF, 3)           # byte 2 sampled: after the host's last byte


def test_outside_the_constraint_call_at_word_255_differs_in_lr():
    """Spec question Q27: a CALL at word 255 sets LR to 256 in 0.7 and to 0
    in 0.6.1; RDLR shows it without a RET. 17.1 does not exclude it (no
    next PC of 256 is computed)."""
    sim, _ = _legacy()
    src = """
        jmp 255
        .org 0x40
    sub: rdlr r1
         halt
        .org 255
         call sub
    """
    words, _, _ = keyerasm.assemble(src)
    image = keyerasm.to_list(words, size=256)
    res = []
    for m in (keyersim.Machine(), sim.Machine()):
        m.load(image)
        m.host_run(0, True)
        m.run(20)
        res.append((m.threads[0].lr, m.threads[0].regs[1], m.threads[0].halted))
    assert res == [(256, 256, True), (0, 0, True)]


def test_outside_the_constraint_imem_data_ending_at_word_255_differs_in_the_address():
    """Spec question Q28: an IMEM_DATA transfer that ends at word 255 leaves
    the address at 256 in 0.7 (bit 8 set) and at 0 in 0.6.1: an IMEM_ADDR
    read differs in byte 1, and a further IMEM_DATA write goes to word 256
    instead of word 0. 17.2 and 17.3 do not exclude it."""
    async def seq(h, chip):
        await h.load_program([0x1111] * 256)                # words 0..255: within 17.2 as written
        first = await h.read(kh.R_IMEM_ADDR, 2)
        await h.write(kh.R_IMEM_DATA, [0x22, 0x22])         # no new IMEM_ADDR
        return first, chip.tiles[0].imem[0], chip.tiles[0].imem[256 % len(chip.tiles[0].imem)]
    (a, b), _ = _both(1, seq)
    assert a == ([0x00, 0x01], 0x1111, 0x2222)
    assert b == ([0x00, 0x00], 0x2222, 0x2222)


def test_id_version_byte_is_5_and_is_the_byte_17_excludes():
    # 17.3: the ISA version, 3 in 0.6.1, 5 now (4 from 0.7 to 0.12; 19)
    async def seq(h, chip):
        return await h.read(kh.R_ID, 4)
    (a, b), _ = _both(1, seq)
    assert a == [0x4B, 5, 0x4B, 5] and isa.ISA_VERSION == 5
    assert b == [0x4B, 3, 0x4B, 3]


def test_outside_the_constraint_replay_length_0_past_word_255_differs():
    """Spec question Q30: 17.2 asks for replay buffers with base + len <= 256;
    with rep_len = 0 the replay length is cap_w (14.5), and base + cap_w > 256
    reads past word 255 (0.7) or wraps to word 0 (0.6.1). Read as: len is
    n_rep, the length the replay uses."""
    sim, _ = _legacy()
    res = []
    for m in (keyersim.Machine(), sim.Machine()):
        for a in range(256):
            m.imem[a] = (1 << 4) | (a & 1)          # entries one cycle apart, pin alternating
        m.cr.cap_w = 200                            # as after a capture of 200 entries
        m.step()                                    # START samples cap_w during the cycle (14.5)
        m.host_rep_cfg(0x01 | (0x1 << 4))           # group 1, uio4
        m.host_rep_buf(0xC0 | (0 << 8))             # base 0xC0, length 0: n_rep = 200
        m.host_cr_ctrl(4)
        m.run(600)
        res.append((m.cr.rep_k, m.cr.rep_done, m.cr.rep_under, list(m.pin_events)))
    new, old = res
    assert new[1:3] == old[1:3] == (1, 0) and old[0] == 200
    assert new[3] != old[3]                          # words 0x100.. are 0 in 0.7, entries in 0.6.1


@pytest.mark.parametrize("seed,quarter,hold", [(1, 8, None), (5, 30, 1)])
def test_i2c_slave_transactions_pass_on_the_0_6_1_model_too(monkeypatch, seed, quarter, hold):
    """fw/i2c_slave.s computed its table entry with `ADDI r3, TABLE`, a
    negative simm8 for TABLE = 128, and relied on JMPR taking rs[7:0]
    (outside 17.1); its new LDI / ADD / ADD form (same length and timing)
    stays below 256. Its random transactions, written against 0.6.1, pass on
    the 0.7 model (test_fw_i2c_slave.py) and, here, on the 0.6.1 model."""
    sim, _ = _legacy()
    import test_fw_i2c_slave as t
    monkeypatch.setattr(t, "Machine", sim.Machine)
    monkeypatch.setattr(keyerasm.to_list, "__defaults__", (256,))   # 256-word images for the 256-word model
    t.test_random_transactions(seed, quarter, hold)
