# SPDX-License-Identifier: Apache-2.0
"""Red team 06: stage 3b (SEMANTICS 15.9) and the SPI master of mode 3
(15.8) on tile 0 (512 words) of the hybrid chip (NCORES = 3, MEM512 = 1).
Written from docs/SEMANTICS.md, docs/isa.md and src/ only.

No failing test: every probe below passes on the tree of 2026-12-21.

test_redteam_06_eth_recipe_end_to_end: the 15.9 'Firmware use' recipe at
  T = 3 (firmware redteam_06/eth.s): a 24-byte frame (CRC-32 FCS) on pin 11
  is captured (cap_w 24, entries {8'h00, byte}), SERRX returns the status
  (rx_end, rx_cok), and the replay sends it behind a SERI preamble: P matches
  the Manchester waveform of preamble + SFD + frame + tail cycle for cycle,
  no gap; CR_CTRL 0x26, rep_k 24.
test_redteam_06_spi_group7_stream: mode 3 with replay and capture group 7,
  every cpol / cpha / msb at T = 1, 2, 3, against a zero-delay slave on the
  pads: MOSI bytes, captured MISO bytes, SCK half period exactly T with no
  gap between bytes, SCK ends at cpol, CR_CTRL 0x26.
test_redteam_06_rx_disarmed_and_short_buffer: bytes of a frame with the
  capture not armed go to rx_hold; with cap_len 4 the first four bytes go to
  memory and the rest to rx_hold (SERRX Z = 0), then the status.
test_redteam_06_group7_underrun: both threads running (no free cycle), the
  replay never fetches; the run-out after one SERI byte sets rep_under in
  the run-out cycle (modes 2 and 3, cpol 0 and 1), rep_k 0, nothing applied.
test_redteam_06_back_to_back_frames: a frame with a bad FCS and a 3-bit
  tail (rx_ferr, rx_cok 0) is captured and disarms the capture; the next
  frame 7 half-bits later goes to rx_hold.
"""
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

from keyer_tb import Pads, SpiMaster, reset, R_OUTBOX0
from keyerasm import assemble


def iv(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    pads = Pads(dut)
    await reset(dut, pads)
    return pads, SpiMaster(dut, pads, half=4)


def words_of(src):
    w, sym, _ = assemble(src)
    return [w.get(a, 0) for a in range(max(w) + 1)], sym


def set_r(pads, v, k=0):
    """Pin 11 + k (ui[3 + k]) to v, the other firmware inputs unchanged."""
    ui = pads.ui & 0xF8
    ui = (ui & ~(1 << (3 + k))) | ((v & 1) << (3 + k))
    pads.set_fw_inputs(ui, pads.uio_ext)


def manchester(data, T):
    """Per-cycle levels of a Manchester line (15.3 emit: first half ~b,
    second half b; LSB first), T cycles per half-bit."""
    out = []
    for byte in data:
        for i in range(8):
            b = (byte >> i) & 1
            out += [1 - b] * T + [b] * T
    return out


async def drive_line(dut, pads, levels, k=0):
    for v in levels:
        await RisingEdge(dut.clk)
        set_r(pads, v, k)


async def wait_halt(dut, core, tid=0, limit=20000):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if not (iv(core.running) >> tid) & 1:
            await RisingEdge(dut.clk)
            return True
    return False


with open(__file__.replace("test_redteam_06.py", "redteam_06/eth.s")) as _f:
    ETH_FW = _f.read()
PRE = [0x55] * 7 + [0xD5]


@cocotb.test()
async def test_redteam_06_eth_recipe_end_to_end(dut):
    """15.9 'Firmware use' at T = 3: a frame received on pin 11 goes to
    program memory, and is sent back behind a SERI preamble with no gap."""
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    core, cr, ser = t0.u_core, t0.u_cr, t0.u_ser
    T = 3
    payload = bytes(range(0x10, 0x10 + 20))
    fcs = zlib.crc32(payload).to_bytes(4, "little")
    frame = list(payload + fcs)
    base, blen = 300, 64
    words, _ = words_of(ETH_FW)
    await spi.load_program(words)
    await spi.cap_config(group=7, mask=0, tpat=0, tmask=0, base=base, length=blen)
    await spi.rep_config(group=7, mask=0, base=base, length=0)
    set_r(pads, 0)
    await spi.run(0b01)
    await ClockCycles(dut.clk, 60)
    assert iv(ser.cfg) == 0x1A and iv(cr.cap_armed) == 1, "set-up: SERCFG and ARM done"

    trace = []

    async def mon():
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            trace.append((iv(dut.uio_out) & 3, iv(dut.uio_oe) & 3, iv(ser.tx_state), iv(cr.rep_under)))
    mtask = cocotb.start_soon(mon())
    await drive_line(dut, pads, [0] * 10 + manchester(PRE + frame, T))
    ok = await wait_halt(dut, core, 0, 8000)
    await ClockCycles(dut.clk, 40)
    mtask.cancel()
    assert ok, "thread 0 halts after SERWT"

    st = await spi.read(R_OUTBOX0, 2)
    status = st[0] | (st[1] << 8)
    dut._log.info("SERRX status 0x%04x", status)
    assert status & ~0x20 == 0x50, (
        "15.9 Firmware use: 'no byte reaches rx_hold, so the SERRX completes at the frame end with "
        "the status word (15.7: rx_cok is the FCS verdict)': expected rx_end and rx_cok, got 0x%04x" % status)
    crs = await spi.cr_status()
    cnt = await spi.cr_count(3)
    cap_w = cnt[0] | ((cnt[2] & 1) << 8)
    rep_k = cnt[1] | (((cnt[2] >> 1) & 1) << 8)
    dut._log.info("CR_CTRL 0x%02x, cap_w %d, rep_k %d", crs, cap_w, rep_k)
    assert cap_w == len(frame), (
        "15.9 c: 'cap_w (once capture active is 0) is the frame's length in bytes, from the byte "
        "after the sync byte to the end, the FCS included': %d, expected %d" % (cap_w, len(frame)))
    ent = await spi.read_entries(base, len(frame))
    assert ent == frame, "15.9 c: entries {8'h00, v}: %s" % [hex(e) for e in ent]
    assert crs == 0x26, "14.8 CR_CTRL: cap_trig, cap_done, rep_done, no overflow or underrun: 0x%02x" % crs
    assert rep_k == len(frame), "14.8 CR_COUNT rep_k = n_rep = cap_w: %d" % rep_k

    # the replayed frame on P = uio[0] (N = uio[1] is its complement)
    exp = manchester(PRE + frame, T) + [1] * (6 * T) + [0] * (4 * T)
    p = [o & 1 for o, _, _, _ in trace]
    first = next(i for i, (o, e, s, _) in enumerate(trace) if s != 0)
    # first symbol: P low for the first half of bit 0 (b = 1), as the idle pair
    i0 = next(i for i in range(first, len(p)) if p[i] == 1)
    got = p[i0:i0 + len(exp) - T]
    bad = [j for j in range(len(got)) if got[j] != exp[T + j]]
    assert not bad, (
        "15.9 c: 'the replay feeds the frame behind them with no gap'; 15.3 emit and tail: first "
        "mismatch of P at half-bit %d (cycle %d after the first rise)" % ((bad[0] + T) // T, bad[0]))
    assert all(((o >> 1) & 1) == 1 - (o & 1) and e == 3 for o, e, _, _ in trace[i0:i0 + len(exp) - 4 * T - T]), \
        "15.1 line(s): N = ~P, both driven, through the frame and tail"


SPI_FW = """
        .org 0
        LDI r0, {T}
        SETT r0
        {sck0} 0
        OEN 0
        OEN 1
        SET 2
        OEN 2                 ; CS_n (pin 2) high, SCK at cpol
        LDI r1, {cfg}
        SERCFG r1
        CLR 2
        LDI r2, 5
        CAPC r2               ; ARM capture and START replay, group 7
        LDW r5, 0x0180
wt:     RDS r4
        AND r4, r5
        BNE wt                ; capture and replay both inactive
        SERWT
        SET 2
        HALT
"""


class SpiSlave:
    """SPI slave on the pads: SCK uio[0], MOSI uio[1], CS_n uio[2], MISO
    ui[3] (pin 11). Zero clock-to-out: it reads the pads 1 ns after the clock
    edge and changes MISO in the same cycle."""

    def __init__(self, dut, pads, cpol, cpha, msb, tx):
        self.dut, self.pads = dut, pads
        self.cpol, self.cpha, self.msb = cpol, cpha, msb
        self.tx = list(tx)
        self.rx = []
        self.sck_trace = []

    def _out(self):
        if not self.tx:
            return 0
        b = self.tx[0]
        i = self.nbit
        return (b >> (7 - i)) & 1 if self.msb else (b >> i) & 1

    async def run(self):
        from cocotb.triggers import Timer
        prev_sck, prev_cs = None, 1
        self.nbit, self.cur = 0, 0
        while True:
            await RisingEdge(self.dut.clk)
            await Timer(1, "ns")
            pad = iv(self.dut.uio_in)
            sck, mosi, cs = pad & 1, (pad >> 1) & 1, (pad >> 2) & 1
            self.sck_trace.append(sck if cs == 0 else None)
            if cs == 0 and prev_cs == 1:
                self.nbit, self.cur = 0, 0
                if self.cpha == 0:
                    set_r(self.pads, self._out())
            if cs == 0 and prev_sck is not None and sck != prev_sck:
                leading = (sck != self.cpol)
                sample = leading if self.cpha == 0 else not leading
                if sample:
                    self.cur = (self.cur << 1 | mosi) if self.msb else (self.cur | (mosi << self.nbit))
                    self.nbit += 1
                    if self.nbit == 8:
                        self.rx.append(self.cur)
                        self.cur, self.nbit = 0, 0
                        if self.tx:
                            self.tx.pop(0)
                    if self.cpha == 0 and self.nbit == 0:
                        pass
                else:
                    # shift edge: present the next bit
                    set_r(self.pads, self._out())
            prev_sck, prev_cs = sck, cs


@cocotb.test()
async def test_redteam_06_spi_group7_stream(dut):
    """15.8 with 15.9 c: replay group 7 feeds the SPI master from memory and
    capture group 7 records MISO, every cpol / cpha / msb, T = 1, 2, 3."""
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    core, cr = t0.u_core, t0.u_cr
    n = 6
    mosi_bytes = [0xA5, 0x3C, 0x01, 0x80, 0xFF, 0x5A]
    miso_bytes = [0x96, 0x0F, 0xC3, 0x7E, 0x00, 0xE1]
    RB, CB = 260, 400
    fails = []
    for T in (1, 2, 3):
        for cpol in (0, 1):
            for cpha in (0, 1):
                for msb in (0, 1):
                    cfg = 3 | (cpol << 2) | (cpha << 3) | (1 << 4) | (msb << 5)
                    words, _ = words_of(SPI_FW.format(T=T, cfg=cfg, sck0="SET" if cpol else "CLR"))
                    await spi.load_program(words)
                    await spi.write_entries(RB, mosi_bytes)
                    await spi.write_entries(CB, [0xEEEE] * (n + 1))
                    await spi.cap_config(group=7, mask=0, tpat=0, tmask=0, base=CB, length=n)
                    await spi.rep_config(group=7, mask=0, base=RB, length=n)
                    set_r(pads, 0)
                    slave = SpiSlave(dut, pads, cpol, cpha, msb, miso_bytes)
                    task = cocotb.start_soon(slave.run())
                    await spi.set_pc(0, 0)
                    await spi.run(0b01)
                    ok = await wait_halt(dut, core, 0, 4000)
                    await ClockCycles(dut.clk, 4)
                    task.cancel()
                    crs = await spi.cr_status()
                    got = [e & 0x1FF for e in await spi.read_entries(CB, n + 1)]
                    tr = slave.sck_trace
                    # SCK edges while CS_n is low (the firmware sets SCK to cpol before)
                    edges = [i for i in range(1, len(tr)) if None not in (tr[i], tr[i - 1]) and tr[i] != tr[i - 1]]
                    tr = [x for x in tr if x is not None]
                    gaps = sorted(set(edges[i + 1] - edges[i] for i in range(len(edges) - 1)))
                    tag = "T=%d cpol=%d cpha=%d msb=%d" % (T, cpol, cpha, msb)
                    dut._log.info("%s: halt %s, CR_CTRL %02x, slave got %s, captured %s, SCK edges %d gaps %s, idle %d",
                                  tag, ok, crs, [hex(b) for b in slave.rx], [hex(b) for b in got],
                                  len(edges), gaps, tr[-1])
                    if not ok:
                        fails.append("%s: firmware did not halt" % tag)
                        continue
                    if slave.rx != mosi_bytes:
                        fails.append("%s: 15.8 MOSI bytes at the slave %s" % (tag, [hex(b) for b in slave.rx]))
                    if got != miso_bytes + [0xEEEE & 0x1FF]:
                        fails.append("%s: 15.9 c capture of MISO bytes %s" % (tag, [hex(b) for b in got]))
                    if crs != 0x26:
                        fails.append("%s: CR_CTRL 0x%02x, expected cap_trig, cap_done, rep_done (0x26)" % (tag, crs))
                    if len(edges) != 16 * n or gaps != [T]:
                        fails.append("%s: 15.8 SCK half period T with no gap: %d edges, gaps %s" % (tag, len(edges), gaps))
                    if tr[-1] != cpol:
                        fails.append("%s: 15.8 'Every frame ends with SCK at cpol'" % tag)
    assert not fails, "\n".join(fails)


RX_FW = """
        .org 0
        LDI r0, 3
        SETT r0
        LDI r1, 0x1A          ; mode 2, crc32, rxen, k = 0
        SERCFG r1
loop:   SERRX r3
        PUSH r3
        BNE loop              ; Z = 0: a byte
        SWAP r3
        PUSH r3
        HALT
"""


@cocotb.test()
async def test_redteam_06_rx_disarmed_and_short_buffer(dut):
    """15.9 c: a byte that completes while the capture is not armed goes to
    rx_hold; a capture whose cap_len ends inside the frame records cap_len
    bytes and the rest go to rx_hold (SERRX returns them, Z = 0)."""
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    core, cr = t0.u_core, t0.u_cr
    T = 3
    payload = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x02])
    frame = list(payload + zlib.crc32(payload).to_bytes(4, "little"))
    words, _ = words_of(RX_FW)
    base = 480
    for armed, clen in ((False, 0), (True, 4)):
        await spi.load_program(words)
        await spi.set_pc(0, 0)
        await spi.write_entries(base, [0xEEEE] * 8)
        await spi.cap_config(group=7, mask=0, tpat=0, tmask=0, base=base, length=clen if armed else 8)
        set_r(pads, 0)
        await spi.run(0b01)
        await ClockCycles(dut.clk, 30)
        if armed:
            await spi.cr_ctrl(0x01)
        await drive_line(dut, pads, [0] * 10 + manchester(PRE + frame, T))
        ok = await wait_halt(dut, core, 0, 2000)
        assert ok, "firmware halts at the frame end"
        got = await spi.drain_outbox(0)
        cnt = await spi.cr_count(3)
        ent = await spi.read_entries(base, 6)
        nmem = clen if armed else 0
        dut._log.info("armed %s cap_len %d: SERRX gave %s, cap_w %d, memory %s", armed, clen,
                      [hex(b) for b in got], cnt[0], [hex(e) for e in ent])
        assert got[:-2] == frame[nmem:] and (got[-2] & ~0x20) == 0x50 and got[-1] == 0, (
            "15.9 c: 'A byte that completes in any other cycle (capture not armed, ...) goes to rx_hold "
            "by 15.5'; cap_len ran out after %d bytes: SERRX returned %s" % (nmem, [hex(b) for b in got]))
        assert cnt[0] == nmem and ent[:nmem] == frame[:nmem] and all(e == 0xEEEE for e in ent[nmem:]), \
            "14.4 / 15.9 c: cap_w = %d and the entries: %s %s" % (nmem, cnt, [hex(e) for e in ent])


UNDER_FW = """
        .org 0
        OEN 0
        OEN 1
        LDI r0, {T}
        SETT r0
        LDI r1, {cfg}
        SERCFG r1
        SERI 0xA5
        LDI r2, 4
        CAPC r2               ; START replay group 7
        SERWT
        HALT
        .org 0x40
spin:   BRA spin
"""


@cocotb.test()
async def test_redteam_06_group7_underrun(dut):
    """15.9 c underrun: with both threads running no cycle is free (14.1),
    the replay never fetches, and the transmitter's run-out at the end of the
    SERI byte is the underrun (modes 2 and 3)."""
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    core, cr, ser = t0.u_core, t0.u_cr, t0.u_ser
    for cfg in (0x02, 0x07, 0x0F):
        words, sym = words_of(UNDER_FW.format(T=2, cfg=cfg))
        await spi.load_program(words)
        await spi.write_entries(300, [0x11, 0x22, 0x33, 0x44])
        await spi.rep_config(group=7, mask=0, base=300, length=4)
        await spi.set_pc(0, 0)
        await spi.set_pc(1, sym["spin"])
        tr = []

        async def mon():
            while True:
                await RisingEdge(dut.clk)
                await ReadOnly()
                tr.append((iv(ser.tx_state), iv(ser.tx_n), iv(ser.tx_full), iv(cr.rep_under),
                           iv(cr.rep_active), iv(dut.uio_out) & 3))
        task = cocotb.start_soon(mon())
        await spi.run(0b11)
        ok = await wait_halt(dut, core, 0, 3000)
        await ClockCycles(dut.clk, 20)
        task.cancel()
        await spi.run(0b00)
        crs = await spi.cr_status()
        cnt = await spi.cr_count(2)
        ro = [i for i in range(1, len(tr)) if tr[i - 1][0] == 1 and tr[i][0] in (2, 3) or
              (tr[i - 1][0] == 1 and tr[i][0] == 3)]
        ur = [i for i in range(1, len(tr)) if tr[i][3] and not tr[i - 1][3]]
        dut._log.info("cfg %02x: halt %s, CR_CTRL %02x, rep_k %d, run-out ends at %s, rep_under rises at %s",
                      cfg, ok, crs, cnt[1], ro, ur)
        assert ok and crs == 0x60 and cnt[1] == 0, \
            "15.9 c underrun: 'rep_under <= 1, rep_active <= 0, rep_done <= 1': CR_CTRL 0x%02x rep_k %d" % (crs, cnt[1])
        assert ro and ur == [ro[0]], \
            "15.9 c: the underrun is set in the run-out cycle: run-out %s, rep_under %s" % (ro, ur)
        assert all(t[2] == 0 for t in tr[ro[0]:]), "'the entries not yet sent are not'"


RX2_FW = """
        .org 0
        LDI r0, 3
        SETT r0
        LDI r1, 0x1A          ; mode 2, crc32, rxen, k = 0
        SERCFG r1
        LDI r2, 1
        CAPC r2               ; ARM group 7
        LDI r6, 2             ; two frame ends
loop:   SERRX r3
        PUSH r3
        BNE loop              ; Z = 0: a byte
        SWAP r3
        PUSH r3
        DJNZ r6, loop
        HALT
"""


@cocotb.test()
async def test_redteam_06_back_to_back_frames(dut):
    """15.9 c: 'a capture armed before a frame records that one frame and
    stops'. A second frame 7 half-bits after the first one's end goes to
    rx_hold; the first frame has a bad FCS and a 3-bit tail (rx_ferr)."""
    pads, spi = await start(dut)
    t0 = dut.user_project.tile0.u_tile
    core = t0.u_core
    T = 3
    p1 = bytes([0x11, 0x22, 0x33])
    f1 = list(p1 + (zlib.crc32(p1) ^ 1).to_bytes(4, "little"))       # FCS wrong in bit 0
    p2 = bytes([0x44, 0x55])
    f2 = list(p2 + zlib.crc32(p2).to_bytes(4, "little"))
    words, _ = words_of(RX2_FW)
    base = 200
    await spi.load_program(words)
    await spi.write_entries(base, [0xEEEE] * 10)
    await spi.cap_config(group=7, mask=0, tpat=0, tmask=0, base=base, length=20)
    set_r(pads, 0)
    await spi.run(0b01)
    await ClockCycles(dut.clk, 40)
    line1 = manchester(PRE + f1, T)
    tail = [0, 1, 0, 1, 1, 0]                                         # 3 more bits: 1, 1, 0
    tail = sum(([v] * T for v in tail), [])
    last = tail[-1]
    # end() comes 1.5 T + 2 T after the last mid-bit edge; the next frame
    # starts 2 half-bits later at idle low, then its preamble
    gap = [last] * (4 * T + 2) + [0] * (2 * T)
    await drive_line(dut, pads, [0] * 10 + line1 + tail + gap + manchester(PRE + f2, T))
    ok = await wait_halt(dut, core, 0, 3000)
    assert ok, "firmware halts after two frame ends"
    got = await spi.drain_outbox(0)
    cnt = await spi.cr_count(2)
    ent = await spi.read_entries(base, 9)
    dut._log.info("SERRX gave %s, cap_w %d, memory %s", [hex(b) for b in got], cnt[0], [hex(e) for e in ent])
    st1 = got[0] | (got[1] << 8)
    assert cnt[0] == len(f1) and ent[:len(f1)] == f1, "15.9 c: frame 1 in memory, cap_w = %d" % cnt[0]
    assert st1 & 0x2F0 == 0x210, (
        "15.5 end(): rx_end, rx_ferr (rx_n != 0), rx_cok = 0 for the bad FCS: status 0x%04x" % st1)
    assert got[2:-2] == f2 and (got[-2] & ~0x20) == 0x50, (
        "15.9 c: 'a capture armed before a frame records that one frame and stops'; the next frame's "
        "bytes go to rx_hold: %s" % [hex(b) for b in got])
