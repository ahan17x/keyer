# SPDX-License-Identifier: Apache-2.0
"""Red team 04: the capture and replay engines, their memory port and their
host registers on the hybrid chip (NCORES = 3, MEM512 = 1), tile 0.
Written from docs/SEMANTICS.md, docs/isa.md and src/ only.

test_redteam_04_imem_read_samples_early (fails on the tree of 2026-12-21):
SEMANTICS 10.2 says read data byte k "is sampled from the state during the
cycle in which the interface acts on the first SCK falling edge after the
last rising edge of the previous byte", and 10.4 makes IMEM_DATA reads valid
whenever both threads are stopped. keyer_host.v reads the whole word from
the memory once, at e + 4 of the command byte (or of the previous word's
high byte), and shifts both bytes out of imem_rd_q later. With both threads
stopped the capture engine may write the word in between (14.1, 10.5): the
high byte the host receives is then the old one, though the state at its
sampling cycle holds the new one.

test_redteam_04_cap_cfg_one_byte (fails): SEMANTICS 14 says the
configuration registers are "read back as written" and 10.4 that a CAP_CFG
read returns "the bytes last written"; 10.3 lists CAP_CFG as "bytes 0, 1"
with no rule that byte 0 waits for byte 1. keyer_host.v pulses cap_cfg_we
only when data byte 1 completes, so a one-byte CAP_CFG write changes
nothing: neither the read-back nor the group and mask the capture uses.

Passing tests (probes):
test_redteam_04_capture_replay_wrap: a capture of 4 entries at base 510
  writes words 510, 511, 0, 1 (14.4: IMEM[(cap_base + cap_w) mod 512]);
  CR_COUNT's three bytes give cap_w = 4; a replay with rep_len = 0 (n_rep =
  cap_w, 14.5) from the same base reads them back across the wrap and applies
  them to group 0 with the recorded spacing (14.7), pins in push-pull, and a
  replay of length 511 (the maximum), entries one cycle apart with the
  threads stopped, completes without underrun (14.6) and CR_COUNT's third
  byte carries rep_k[8].
test_redteam_04_replay_on_od_pins: replay group 0 onto pins that PINMODE
  makes open-drain mid-replay: every cycle, uio_out & od_mask = 0 and an
  open-drain pin's uio_oe is the complement of the entry's bit (5.3, 14.7).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import (Pads, SpiMaster, reset, R_IMEM_ADDR, R_IMEM_DATA, R_CAP_CFG,
                      R_CR_COUNT, R_PINMODE)


def iv(sig):
    return int(sig.value)


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def wave(cmd, data, half=4, gap=4):
    """Per-cycle pad values (sck, mosi, csn, tag) of one transaction within
    SEMANTICS 10.1: half-periods of `half` >= 4 cycles, SCK low at both CS_n
    edges, CS_n high `gap` >= 4 cycles after. Tags: ('rise', byte, bit),
    ('fall', byte, bit) (byte 0 = command), 'csfall', 'csrise'."""
    seq = [(0, 0, 0, "csfall")] + [(0, 0, 0, None)] * (half - 1)
    for bi, b in enumerate([cmd] + list(data)):
        for i in range(7, -1, -1):
            m = (b >> i) & 1
            tag = ("fall", bi - 1, 7) if (i == 7 and bi > 0) else (("fall", bi, 6 - i) if i < 7 else None)
            seq += [(0, m, 0, tag)] + [(0, m, 0, None)] * (half - 1)
            seq += [(1, m, 0, ("rise", bi, 7 - i))] + [(1, m, 0, None)] * (half - 1)
    seq += [(0, 0, 0, ("fall", len(data), 7))] + [(0, 0, 0, None)] * (half - 1)
    seq += [(0, 0, 1, "csrise")] + [(0, 0, 1, None)] * (gap - 1)
    return seq


async def txn(dut, pads, cmd, data, probe, at=None, half=4, gap=4):
    """Drive one transaction cycle by cycle. `at` maps a tag to a callback
    run in that cycle before the pads settle. Returns (events, samples,
    bytes read): samples[c] = probe() during cycle c; a data byte bit is MISO
    during the cycle its SCK rise is on the pad (the master samples there)."""
    ev, samples = {}, []
    at = at or {}
    rx = [0] * len(data)
    for c, (sck, mosi, csn, tag) in enumerate(wave(cmd, data, half, gap)):
        await RisingEdge(dut.clk)
        pads.set_spi(sck, mosi, csn)
        if tag in at:
            at[tag]()
        await ReadOnly()
        if tag is not None:
            ev[tag] = c
            if tag[0] == "rise" and tag[1] >= 1:
                rx[tag[1] - 1] = (rx[tag[1] - 1] << 1) | (iv(dut.uo_out) & 1)
        samples.append(probe())
    await RisingEdge(dut.clk)
    return ev, samples, rx


@cocotb.test()
async def test_redteam_04_imem_read_samples_early(dut):
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    cr, host = t0.u_cr, t0.u_host
    B = 100
    await spi.write_entries(B, [0xFFFF])
    # capture group 0, watch all four pins, trigger when pin 0 reads 0 after 1
    await spi.cap_config(group=0, mask=0xF, tpat=0x0, tmask=0x1, base=B, length=1)
    await spi.cr_ctrl(0x01)                                  # ARM
    await ClockCycles(dut.clk, 8)
    assert iv(cr.cap_armed) == 1 and iv(cr.cap_trig) == 0 and iv(t0.running) == 0
    await spi.write(R_IMEM_ADDR, [B, 0])

    def drop_pin0():
        pads.set_fw_inputs(pads.ui & 0xF8, 0xFE)            # uio[0] low, 1-3 stay high

    def probe():
        return (iv(cr.cap_w), iv(host.imem_re), iv(t0.u_cr.mem_we))

    # read IMEM_DATA, two data bytes; pin 0 falls during the low byte
    ev, s, rx = await txn(dut, pads, R_IMEM_DATA, [0, 0], probe, at={("rise", 1, 3): drop_pin0})
    wr = [c for c in range(len(s)) if s[c][2]]
    rd = [c for c in range(len(s)) if s[c][1]]
    # the cycles the interface acts on the falling edges that load bytes 0 and 1 (10.2)
    samp0 = ev[("fall", 0, 7)] + 2
    samp1 = ev[("fall", 1, 7)] + 2
    assert len(wr) == 1 and samp0 < wr[0] < samp1, \
        "set-up: the capture writes word %d (cycle %s) between the sampling cycles of bytes 0 (%d) and 1 (%d)" \
        % (B, wr, samp0, samp1)
    pads.set_fw_inputs(pads.ui & 0xF8, 0xFF)
    await ClockCycles(dut.clk, 8)
    assert (await spi.read_entries(B, 1)) == [0x000E], "the capture entry {0, s} with s = 1110b"
    dut._log.info("host read requests at cycles %s, capture write at %d, byte samples at %d and %d; bytes %s",
                  rd, wr[0], samp0, samp1, ["%02x" % b for b in rx])
    assert rx[0] == 0xFF, "byte 0 is sampled before the capture write: the old low byte"
    assert rx[1] == 0x00, (
        "SEMANTICS 10.2: read data byte k 'is sampled from the state during the cycle in which "
        "the interface acts on the first SCK falling edge after the last rising edge of the previous "
        "byte'; 10.4 IMEM_DATA returns 'IMEM[address] low byte, high byte' (valid while both threads "
        "are stopped). IMEM[%d] is 0x000E from cycle %d on, byte 1 is sampled in cycle %d, so the high "
        "byte must be 0x00; the chip returned 0x%02X, the high byte of the word it read at cycle %s "
        "(keyer_host.v imem_rd_q)" % (B, wr[0] + 1, samp1, rx[1], rd[0]))


@cocotb.test()
async def test_redteam_04_cap_cfg_one_byte(dut):
    pads, spi = await start(dut)
    cr = dut.user_project.tile0.u_tile.u_cr
    await spi.write(R_CAP_CFG, [0x30, 0x00])                 # group 0, mask 0011, tpat 0, tmask 0
    assert await spi.read(R_CAP_CFG, 2) == [0x30, 0x00]
    await spi.write(R_CAP_CFG, [0x51])                       # byte 0 only: group 1, mask 0101
    got = await spi.read(R_CAP_CFG, 2)
    dut._log.info("after a one-byte CAP_CFG write of 0x51: read back %s, cap_group %d, cap_mask %d",
                  got, iv(cr.cap_group), iv(cr.cap_mask))
    assert got[0] == 0x51 and iv(cr.cap_group) == 1 and iv(cr.cap_mask) == 5, (
        "SEMANTICS 14: configuration registers are 'read back as written'; 10.4: CAP_CFG reads "
        "'the bytes last written'; 10.3: CAP_CFG 'bytes 0, 1', byte 0 = cap_group (bits 2:0) and "
        "cap_mask (bits 7:4). After a one-byte write of 0x51 the read gave %s and the engine kept "
        "cap_group %d, cap_mask %d (keyer_host.v pulses cap_cfg_we only at data byte 1)"
        % (["%02x" % b for b in got], iv(cr.cap_group), iv(cr.cap_mask)))


@cocotb.test()
async def test_redteam_04_capture_replay_wrap(dut):
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    cr = t0.u_cr
    await spi.write_entries(508, [0xAAAA] * 4)
    await spi.write_entries(0, [0xAAAA] * 4)
    # group 0, mask 1111, trigger at once (tmask 0), base 510, length 4
    await spi.cap_config(group=0, mask=0xF, tpat=0, tmask=0, base=510, length=4)
    await spi.cr_ctrl(0x01)
    # three changes of the nibble, 20 and 30 cycles apart
    await ClockCycles(dut.clk, 10)
    pads.set_fw_inputs(pads.ui & 0xF8, 0xFE)
    await ClockCycles(dut.clk, 20)
    pads.set_fw_inputs(pads.ui & 0xF8, 0xFC)
    await ClockCycles(dut.clk, 30)
    pads.set_fw_inputs(pads.ui & 0xF8, 0xFF)
    await ClockCycles(dut.clk, 20)
    st = await spi.cr_status()
    assert st & 0x05 == 0x04, "capture done, not active (14.8): status %02x" % st
    cnt = await spi.cr_count(3)
    assert cnt[0] | ((cnt[2] & 1) << 8) == 4, "CR_COUNT cap_w = 4: %s" % cnt
    ent = await spi.read_entries(510, 2) + await spi.read_entries(0, 2)
    assert [e & 0xF for e in ent] == [0xF, 0xE, 0xC, 0xF], ent
    assert ent[0] >> 4 == 0 and [e >> 4 for e in ent[2:]] == [20, 30], ent
    assert (await spi.read_entries(508, 2)) == [0xAAAA] * 2 and (await spi.read_entries(2, 2)) == [0xAAAA] * 2, \
        "14.4: words outside base .. base + cap_w - 1 mod 512 are not written"
    # replay the four entries onto group 0 (pins 0-3), push-pull, outputs enabled
    await spi.rep_config(group=0, mask=0xF, base=510, length=0)
    pads.set_fw_inputs(pads.ui & 0xF8, 0x00)                 # the pads would read 0 when released
    seen = []

    async def watch():
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            seen.append(iv(t0.uio_out) & 0xF)
    task = cocotb.start_soon(watch())
    await spi.cr_ctrl(0x04)                                  # START
    await ClockCycles(dut.clk, 120)
    task.cancel()
    st = await spi.cr_status()
    assert st & 0x70 == 0x20, "replay done, not active, no underrun: status %02x" % st
    cnt = await spi.cr_count(3)
    assert cnt[1] | ((cnt[2] >> 1) << 8) == 4, "CR_COUNT rep_k = 4: %s" % cnt
    ch = [(i, v) for i, v in enumerate(seen) if i == 0 or v != seen[i - 1]]
    vals = [v for _, v in ch]
    assert vals[-4:] == [0xF, 0xE, 0xC, 0xF] or vals[-3:] == [0xE, 0xC, 0xF], ch
    times = [i for i, _ in ch][-3:]
    assert [times[1] - times[0], times[2] - times[1]] == [20, 30], \
        "14.7: entry k applied max(delta_k, 1) cycles after entry k - 1: %s" % ch
    # the maximum length: 511 entries of delta 1, base 0, threads stopped
    await spi.write_entries(0, [0x0010 | (i & 1) for i in range(511)])
    await spi.rep_config(group=0, mask=0x1, base=0, length=511)
    await spi.cr_ctrl(0x04)
    await ClockCycles(dut.clk, 600)
    st = await spi.cr_status()
    cnt = await spi.cr_count(3)
    assert st & 0x70 == 0x20 and cnt[1] | ((cnt[2] >> 1) << 8) == 511, \
        "511 entries replayed one cycle apart without underrun (14.6): status %02x count %s" % (st, cnt)


@cocotb.test()
async def test_redteam_04_replay_on_od_pins(dut):
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    pins = t0.u_pins
    # entries on pins 4-7 (group 1): alternate 0101 / 1010, delta 64
    ent = [0x0005] + [0x040A if i & 1 else 0x0405 for i in range(1, 8)]
    await spi.write_entries(200, ent)
    await spi.rep_config(group=1, mask=0xF, base=200, length=len(ent))
    bad = []
    trace = []

    async def watch():
        prev = None
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            o, e, od = iv(pins.uio_out), iv(pins.uio_oe), iv(pins.od_mask)
            trace.append((o, e, od))
            if o & od:
                bad.append(("uio_out & od_mask", len(trace), o, e, od))
    task = cocotb.start_soon(watch())
    await spi.cr_ctrl(0x04)
    await spi.write(R_PINMODE, [0x50])                       # pins 4 and 6 open-drain mid-replay
    await ClockCycles(dut.clk, 500)
    task.cancel()
    assert any(od == 0x50 and (e >> 4) & 0x5 for _, e, od in trace), "the replay drives an open-drain pin low after PINMODE"
    assert not bad, "5.3 invariant uio_out & od_mask == 0: %s" % bad[:4]
    st = await spi.cr_status()
    assert st & 0x70 == 0x20, "replay done: %02x" % st
    o, e, od = trace[-1]
    # last entry 0xA on pins 4-7: pin 5 = 1, pin 7 = 1 push-pull; pins 4, 6 open-drain bit 0 -> driven low
    assert od == 0x50 and (o >> 4) == 0xA and (e >> 4) & 0x5 == 0x5, \
        "last entry 1010b: push-pull pins 5, 7 out 1; open-drain pins 4, 6 bit 0 -> uio_oe 1 (%02x %02x %02x)" % (o, e, od)
