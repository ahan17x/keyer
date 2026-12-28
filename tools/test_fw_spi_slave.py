"""fw/spi_slave.s on the golden model. The SPI_MODE 0 build against an SPI
master that knows only mode 0 (tools/protomodels_spi_slave.py); at the end of
the file every build (-D SPI_MODE=0 to 3) against a master of its own mode
(AnyModeMaster, below). The hidden judge of the four modes is
tools/judges/test_fwjudge_spi_slave.py.
Run: python3 -m pytest tools/test_fw_spi_slave.py -q
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyerasm  # noqa: E402
from keyersim import Machine  # noqa: E402
from protomodels_spi_slave import SpiMasterModel  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw", "spi_slave.s")
FILL = 0xFF
MODES = (0, 1, 2, 3)                # -D SPI_MODE=n: CPOL = n >> 1, CPHA = n & 1
# what the firmware's header asks of the master, in core cycles
HALF_MIN, CS_SETUP, CS_HOLD, CS_IDLE, AFTER_ABORT = 10, 20, 2, 32, 48


def machine():
    words, syms, _ = keyerasm.assemble(open(FW).read())
    m = Machine()
    m.load(keyerasm.to_list(words))
    m.host_run(0, True)
    return m, syms


def master(half=HALF_MIN, **kw):
    kw.setdefault("cs_setup", CS_SETUP)
    kw.setdefault("cs_hold", CS_HOLD)
    kw.setdefault("cs_idle", CS_IDLE)
    kw.setdefault("setup", 2)                 # the header promises 2 cycles at the minimum half period
    kw.setdefault("hold", 1)
    kw.setdefault("t_dis", 24)
    return SpiMasterModel(sck_ui_bit=3, mosi_ui_bit=4, csn_ui_bit=5, miso_pin=0, half=half, **kw)


def play(m, mm, extra=60, on_cycle=None):
    n = 0
    while mm.busy or extra:
        if not mm.busy:
            extra -= 1
        if on_cycle:
            on_cycle(m)
        mm.on_cycle(m)
        m.step()
        n += 1
        assert n < 200000
    return n


def outbox(m):
    out = []
    while m.threads[0].outbox:
        out.append(m.host_outbox_pop(0))
    return out


@pytest.mark.parametrize("half", [HALF_MIN, 11, 16, 37])
@pytest.mark.parametrize("phase", [0, 1])
def test_frames_in_both_directions(half, phase):
    """Several frames of several bytes at the fastest clock the firmware
    supports and at slower ones, with the SCK edges on either thread parity.
    Every MOSI byte reaches the outbox; the reply bytes go out in order, one
    per byte clocked, across frame boundaries."""
    m, _ = machine()
    mm = master(half)
    tx = [[0x9F], [0x03, 0x00, 0x10, 0xA5, 0x5A], [0x00, 0xFF, 0x80, 0x01]]
    reply = [0x81, 0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E, 0x3C, 0xC3]
    for b in reply:
        assert m.host_inbox_push(0, b)
    frames = [mm.send(f, align=(phase, 2)) for f in tx]
    play(m, mm)
    assert mm.errors == [], mm.errors[:3]
    assert [f.sent for f in frames] == tx
    assert outbox(m) == sum(tx, [])
    assert sum((f.received for f in frames), []) == reply
    for f in frames:
        assert 0 < f.miso_on - f.cs_fall <= 18, f.miso_on - f.cs_fall          # on the bus in time
        assert f.miso_off - f.cs_rise <= 24, f.miso_off - f.cs_rise            # and off it again
        # MISO moves only after a falling edge, 5 to 8 cycles after it
        for c in f.miso_changes:
            d = c - max(e for e in f.falling if e < c)
            assert 5 <= d <= 8, d
    t = m.threads[0]
    assert t.running and m.uio_oe & 1 == 0


def test_filler_when_the_inbox_is_empty_and_late_reply():
    """No reply queued: the master reads the filler. A reply queued while
    CS_n is high replaces a staged filler; the byte after it is taken at the
    seventh falling edge, so a byte queued during a frame's first byte is
    the frame's second."""
    m, _ = machine()
    mm = master()
    a = mm.send([0x11, 0x22])
    play(m, mm)
    assert a.received == [FILL, FILL] and outbox(m) == [0x11, 0x22]
    assert m.host_inbox_push(0, 0x42)
    b = mm.send([0x33, 0x44, 0x55])
    late = {"at": None}

    def feed(mach):
        if b.rising and late["at"] is None:                # the frame's first byte is being clocked
            late["at"] = mach.cycle
            mach.host_inbox_push(0, 0x99)

    play(m, mm, on_cycle=feed)
    assert b.received == [0x42, 0x99, FILL], b.received
    assert mm.errors == []


def test_aborted_frame_resynchronises():
    """CS_n rises in the middle of a byte: the partial byte is not reported,
    the reply byte that was partly shifted out is used up, and the next frame
    starts on a byte boundary with the next reply byte."""
    for bits in (1, 3, 7, 9, 12, 15):
        m, _ = machine()
        mm = master()
        for b in (0xA1, 0xB2, 0xC3, 0xD4):
            m.host_inbox_push(0, b)
        bad = mm.send([0x5A, 0xC3], bits=bits)
        good = mm.send([0x12, 0x34], gap=AFTER_ABORT - CS_IDLE)
        play(m, mm)
        assert mm.errors == [], (bits, mm.errors[:3])
        whole = bits // 8
        assert bad.partial == bits % 8
        assert outbox(m) == [0x5A, 0xC3][:whole] + [0x12, 0x34], bits
        assert bad.received == [0xA1, 0xB2][:whole]
        # the aborted byte's reply is gone; the good frame gets the two after it
        assert good.received == [0xA1, 0xB2, 0xC3, 0xD4][whole + 1:whole + 3], (bits, good.received)


def test_next_frame_too_soon_after_an_abort_gets_the_filler_not_garbage():
    """After an aborted frame the thread needs up to 48 cycles of CS_n high
    to stage the next reply. A frame that starts after only 32 is still
    received whole, and its first reply byte is the filler or the next reply
    byte, never a mixture; the reply stream stays in order."""
    for bits in (3, 7, 12):
        m, _ = machine()
        mm = master()
        for b in (0xA1, 0xB2, 0xC3, 0xD4):
            m.host_inbox_push(0, b)
        mm.send([0x5A, 0xC3], bits=bits)
        good = mm.send([0x12, 0x34])
        play(m, mm)
        rest = [0xA1, 0xB2, 0xC3, 0xD4][bits // 8 + 1:]
        assert outbox(m)[-2:] == [0x12, 0x34] and mm.errors == []
        assert good.received in (rest[:2], [FILL, rest[0]]), (bits, good.received)


def test_frame_ending_on_a_byte_boundary_keeps_the_staged_reply():
    m, _ = machine()
    mm = master()
    for b in (1, 2, 3):
        m.host_inbox_push(0, b)
    a, b = mm.send([0xEE]), mm.send([0xDD, 0xCC])
    play(m, mm)
    assert a.received == [1] and b.received == [2, 3] and mm.errors == []


def test_traffic_for_another_slave_is_ignored():
    """SCK and MOSI move with CS_n high: nothing received, MISO never driven,
    no reply byte consumed."""
    m, _ = machine()
    mm = master()
    m.host_inbox_push(0, 0x77)
    other = mm.send([0xDE, 0xAD, 0xBE, 0xEF], select=False)
    mine = mm.send([0x01])
    play(m, mm)
    assert other.miso_on is None and mm.errors == []
    assert outbox(m) == [0x01] and mine.received == [0x77]


def test_master_that_breaks_off_with_sck_high():
    """A broken master raises CS_n during the high phase of a pulse, at any
    bit: the thread leaves the frame, releases MISO, and the next frame works."""
    for bits in (1, 4, 8, 13, 16):
        m, _ = machine()
        mm = master(t_dis=30)
        for b in (0x10, 0x20, 0x30, 0x40):
            m.host_inbox_push(0, b)
        mm.send([0xFF, 0x00], bits=bits, cs_high_abort=True)
        good = mm.send([0x6B, 0x7C], gap=10)
        play(m, mm)
        assert [e for e in mm.errors if e[0] == "miso driven while cs high"] == [], (bits, mm.errors)
        assert outbox(m)[-2:] == [0x6B, 0x7C], bits
        assert len(good.received) == 2 and good.miso_off - good.cs_rise <= 24


def test_full_outbox_drops_bytes_and_never_blocks():
    """17 bytes with nobody reading: the first 16 stay, the thread keeps
    following the clock, and after the host drains the outbox the next frame
    arrives whole."""
    m, _ = machine()
    mm = master()
    data = list(range(0x40, 0x51))
    mm.send(data)
    play(m, mm)
    assert outbox(m) == data[:16]
    mm.send([0xAB, 0xCD])
    play(m, mm)
    assert outbox(m) == [0xAB, 0xCD] and not m.threads[0].blocked


def test_long_frame_with_a_host_that_keeps_up():
    """More bytes than either FIFO holds: the host refills the inbox and
    drains the outbox while the frame runs (one byte per 160 cycles here)."""
    m, _ = machine()
    mm = master()
    data = [(37 * i + 5) & 0xFF for i in range(40)]
    reply = [(91 * i + 17) & 0xFF for i in range(40)]
    pending, got = list(reply), []

    def host(mach):
        while pending and mach.host_inbox_push(0, pending[0]):
            pending.pop(0)
        while True:                                        # a byte pushed in the last cycle is not
            b = mach.host_outbox_pop(0)                    # visible to the host yet (SEMANTICS 8)
            if b is None:
                break
            got.append(b)

    for _ in range(40):                                    # the inbox is full before the frame starts
        host(m)
    fr = mm.send(data)
    play(m, mm, on_cycle=host)
    host(m)
    assert got == data and fr.received == reply and mm.errors == []


def test_half_period_below_the_minimum_is_caught_by_the_model():
    """The control for the timing checks: at a half period of 6 the slave
    cannot keep MISO stable before the rising edge, and the model says so."""
    m, _ = machine()
    mm = master(half=6)
    for b in (0x55, 0xAA, 0x33):
        m.host_inbox_push(0, b)
    mm.send([0x0F, 0xF0, 0x3C])
    play(m, mm)
    assert any(e[0] == "miso setup" for e in mm.errors)


def test_image_size():
    """91 words in every clock mode (the frame loop of the other clock phase
    is in the image and never run). The 55 words the SPI_MODE 0 build runs
    are, word for word, the image the file gave when it knew mode 0 only."""
    import zlib
    src = open(FW).read()
    words, _, _ = keyerasm.assemble(src)
    assert sorted(words) == list(range(91))
    old = b"".join(words[a].to_bytes(2, "big") for a in range(55))
    assert zlib.crc32(old) == 0x0A689906
    for mode in MODES:
        w, _, _ = keyerasm.assemble(src, symbols={"SPI_MODE": mode})
        assert sorted(w) == list(range(91)), mode
        assert (w == words) == (mode == 0)


@pytest.mark.parametrize("clk", [50_000_000, 60_000_000])
def test_fastest_sck_at_clk_hz(clk):
    """No constant of the slave depends on the clock (D-063): the image is
    the same for any CLK_HZ, and the fastest master the header allows is
    clk / 20, 2.5 MHz at 50 MHz and 3 MHz at 60 MHz."""
    src = open(FW).read()
    assert keyerasm.assemble(src, symbols={"CLK_HZ": clk})[0] == keyerasm.assemble(src)[0]
    m, _ = machine()
    mm = master(HALF_MIN)
    tx = [0x03, 0x00, 0x10]
    for b in [0x81, 0x7E, 0x3C]:
        assert m.host_inbox_push(0, b)
    f = mm.send(tx)
    play(m, mm)
    assert mm.errors == [] and f.sent == tx and f.received == [0x81, 0x7E, 0x3C]
    assert clk / (2 * HALF_MIN) == {50_000_000: 2_500_000, 60_000_000: 3_000_000}[clk]


# ---------------------------------------------------------------- modes 0 to 3 (-D SPI_MODE=n)
#
# The master of these tests is written from the definition of the four modes
# (docs/FACTS_PROTOCOLS.md, the judge's rows on CPOL and CPHA): SCK idles at
# CPOL; with CPHA 0 both sides sample on the leading edge and shift on the
# trailing edge, with CPHA 1 the other way round. It keeps each MOSI bit for
# 8 cycles after its sampling edge and then inverts it, so a slave that
# samples later than the header says reads wrong bytes.

class AnyModeMaster:
    def __init__(self, mode, half=HALF_MIN, cs_setup=CS_SETUP, cs_hold=CS_HOLD):
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.half, self.cs_setup, self.cs_hold = half, cs_setup, cs_hold
        self.plan = {}              # cycle -> (sck, mosi, csn)
        self.frames = []            # dicts: fall, rise, samp, shift (absolute cycles), data, bits
        self.t = 64                 # CS_n first falls 64 cycles after the thread starts
        self.cur = {"sck": self.cpol, "mosi": 0, "csn": 1}

    def frame(self, data, bits=None, gap=CS_IDLE, lone=None):
        """Queue a frame `gap` cycles after the last CS_n rise. bits: the
        number of whole clock pulses (default all). lone = (d, back): one
        more leading edge, CS_n high d cycles after it, SCK back at idle
        `back` cycles after that (a master that breaks off in mid-pulse)."""
        n = 8 * len(data) if bits is None else bits
        stream = [(b >> (7 - i)) & 1 for b in data for i in range(8)] + [1]
        f0 = self.t + (gap if self.frames else 0)
        ev = {f0: {"csn": 0}}

        def at(c, **kw):
            ev.setdefault(c, {}).update(kw)
        if not self.cpha:
            at(f0, mosi=stream[0])
        samp, shift, t = [], [], f0 + self.cs_setup
        for i in range(n):
            le, te = t, t + self.half
            at(le, sck=1 - self.cpol)
            at(te, sck=self.cpol)
            if self.cpha:
                shift.append(le), samp.append(te)
                at(le, mosi=stream[i])
                at(te + 8, mosi=1 - stream[i])
            else:
                samp.append(le), shift.append(te)
                at(le + 8, mosi=1 - stream[i])
                at(te, mosi=stream[i + 1])
            t = te + self.half
        if lone:
            d, back = lone
            at(t, sck=1 - self.cpol)
            rise = t + d
            at(rise + back, sck=self.cpol)
        else:
            rise = (t - self.half + self.cs_hold) if n else f0 + self.cs_setup
        at(rise, csn=1)
        for c in range(f0, max(ev) + 1):
            self.cur.update(ev.get(c, {}))
            self.plan[c] = (self.cur["sck"], self.cur["mosi"], self.cur["csn"])
        fr = dict(fall=f0, rise=rise, samp=samp, shift=shift, data=list(data), bits=n)
        self.frames.append(fr)
        self.t = rise
        return fr

    def play(self, m, on_cycle=None, extra=80, invert_sck=False):
        """Run the machine through the plan; returns per cycle the MISO pad
        and whether it is driven. Fills each frame's 'miso' (bits at the
        sampling edges) and 'rx' (the whole bytes of them)."""
        cur = (self.cpol, 0, 1)
        pads, oes = [], []
        for c in range(max(self.plan) + 1 + extra):
            assert m.cycle == c
            cur = self.plan.get(c, cur)
            sck = cur[0] ^ (1 if invert_sck else 0)
            m.ext_ui = (sck << 3) | (cur[1] << 4) | (cur[2] << 5)
            if on_cycle:
                on_cycle(m)
            pads.append(m.pad() & 1)
            oes.append(m.uio_oe & 1)
            m.step()
        for fr in self.frames:
            fr["miso"] = [pads[c] for c in fr["samp"]]
            fr["rx"] = [int("".join(map(str, fr["miso"][i:i + 8])), 2)
                        for i in range(0, len(fr["miso"]) - len(fr["miso"]) % 8, 8)]
        return pads, oes


def machine_mode(mode, replies=()):
    words, syms, _ = keyerasm.assemble(open(FW).read(), symbols={"SPI_MODE": mode})
    m = Machine()
    m.load(keyerasm.to_list(words))
    m.ext_ui = ((mode >> 1) << 3) | (1 << 5)           # SCK idle, CS_n high before the thread starts
    for b in replies:
        assert m.host_inbox_push(0, b)
    m.host_run(0, True)
    return m


def check_miso(fr, pads, oes, t_dis=24):
    """The header's promises on one frame's MISO, on the pads."""
    f0, rise = fr["fall"], fr["rise"]
    on = next(c for c in range(f0, rise + 1) if oes[c])
    assert 0 < on - f0 <= 18, on - f0
    assert all(oes[on:rise + 1])
    off = next(c for c in range(rise, rise + 60) if not oes[c])
    assert off - rise <= t_dis, off - rise
    for c in fr["samp"]:                               # stable 2 cycles before and 1 after a sampling edge
        assert pads[c - 2] == pads[c - 1] == pads[c] == pads[c + 1], c - f0
    for c in range(f0 + 19, rise + 1):                 # it moves only 5 to 8 cycles after a shifting edge
        if pads[c] != pads[c - 1]:
            before = [e for e in fr["shift"] if e < c]
            assert before and 5 <= c - before[-1] <= 8, (c - f0, before[-1:] and c - before[-1])


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("half", [HALF_MIN, 11, 16, 37])
@pytest.mark.parametrize("phase", [0, 1])
def test_every_mode_frames_in_both_directions(mode, half, phase):
    """The header's limits are the same in every mode: half period 10, CS_n
    low 20 cycles before the first edge, high 2 cycles after the last, high
    32 between frames. Every MOSI byte reaches the outbox, the replies go
    out in order, MISO keeps the header's times."""
    tx = [[0x9F], [0x03, 0x00, 0x10, 0xA5, 0x5A], [0x00, 0xFF, 0x80, 0x01]]
    reply = [0x81, 0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E, 0x3C, 0xC3]
    m = machine_mode(mode, reply)
    mm = AnyModeMaster(mode, half)
    mm.t += phase
    frames = [mm.frame(f, gap=CS_IDLE + (i & phase)) for i, f in enumerate(tx)]
    pads, oes = mm.play(m)
    assert outbox(m) == sum(tx, [])
    assert sum((f["rx"] for f in frames), []) == reply
    for f in frames:
        check_miso(f, pads, oes)
    assert m.threads[0].running and m.uio_oe & 1 == 0


@pytest.mark.parametrize("pair", [(0, 2), (3, 1)])
def test_inverted_clock_is_the_other_mode_cycle_for_cycle(pair):
    """Modes 0 and 2, and modes 3 and 1, differ only in SCK's polarity: the
    build of the second, fed the first one's waveform with SCK inverted,
    gives the same MISO pad, the same drive and the same outbox in every
    cycle (the instructions run are the same, with BP0 and BP1 on SCK
    exchanged)."""
    a, b = pair
    runs = []
    for mode, inv in ((a, False), (b, True)):
        m = machine_mode(mode, [0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0x96])
        mm = AnyModeMaster(a, HALF_MIN)
        m.ext_ui = ((mode >> 1) << 3) | (1 << 5)
        mm.frame([0x12, 0x34, 0x56])
        mm.frame([0x5A, 0xC3], bits=11, gap=CS_IDLE + 1)
        mm.frame([0x77], gap=AFTER_ABORT)
        mm.frame([0x0F, 0xF0], bits=15, lone=(5, 2) if a & 1 else None, gap=CS_IDLE)
        mm.frame([0x99, 0x66], gap=AFTER_ABORT + 1)
        seen = []
        pads, oes = mm.play(m, on_cycle=lambda mach: seen.append(len(mach.threads[0].outbox)), invert_sck=inv)
        runs.append((pads, oes, seen, outbox(m)))
    assert runs[0] == runs[1]
    assert runs[0][3] == [0x12, 0x34, 0x56, 0x5A, 0x77, 0x0F, 0x99, 0x66]


@pytest.mark.parametrize("mode", MODES)
def test_every_mode_aborted_frame_resynchronises(mode):
    """As test_aborted_frame_resynchronises, in every mode: CS_n rises 2
    cycles after the trailing edge of a bit that is not a byte's eighth."""
    for bits in (1, 3, 7, 9, 12, 15):
        for phase in (0, 1):
            m = machine_mode(mode, [0xA1, 0xB2, 0xC3, 0xD4])
            mm = AnyModeMaster(mode)
            mm.t += phase
            bad = mm.frame([0x5A, 0xC3], bits=bits)
            good = mm.frame([0x12, 0x34], gap=AFTER_ABORT)
            pads, oes = mm.play(m)
            whole = bits // 8
            assert outbox(m) == [0x5A, 0xC3][:whole] + [0x12, 0x34], (bits, phase)
            assert bad["rx"] == [0xA1, 0xB2][:whole]
            assert good["rx"] == [0xA1, 0xB2, 0xC3, 0xD4][whole + 1:whole + 3], (bits, phase, good["rx"])
            check_miso(bad, pads, oes), check_miso(good, pads, oes)


@pytest.mark.parametrize("mode", [1, 3])
def test_cpha_1_byte_is_in_the_outbox_before_the_next_edge(mode):
    """With CPHA 1 a byte is complete at its eighth sampling edge. A master
    that then stops the clock with CS_n still low finds the byte in the
    outbox 16 cycles after that edge, and the frame goes on afterwards."""
    m = machine_mode(mode, [0x3C, 0xC3])
    mm = AnyModeMaster(mode)
    a = mm.frame([0xA7], gap=0)
    for c in range(a["rise"], a["rise"] + 400):             # hold CS_n low and the clock idle
        mm.plan[c] = (mm.cpol, 0xA7 & 1, 0)                 # (and the last MOSI bit on the line)
    mm.plan[a["rise"] + 400] = (mm.cpol, 0, 1)
    seen = {}

    def look(mach):
        if mach.cycle == a["samp"][7] + 16:
            seen["at16"] = list(mach.threads[0].outbox)

    pads, oes = mm.play(m, on_cycle=look)
    assert seen["at16"] == [0xA7] and a["rx"] == [0x3C]
    assert all(oes[a["fall"] + 18:a["rise"] + 400])         # still on the bus while selected


@pytest.mark.parametrize("mode", [1, 3])
def test_cpha_1_pulse_cut_short_is_no_bit(mode):
    """With CPHA 1 a bit is sampled at the trailing edge. A master that
    raises CS_n after a leading edge and lets SCK go back to idle 2 cycles
    later has not clocked that bit: after seven bits the byte is not
    reported, however soon CS_n rises after the edge; MISO is released
    within 30 cycles; the next frame is whole with the replies in order.
    (SCK back 1 cycle after CS_n is the case the header leaves open.)"""
    for d in (1, 2, 3, 5, 8, 9, 12):
        for phase in (0, 1):
            m = machine_mode(mode, [0xA1, 0xB2, 0xC3, 0xD4])
            mm = AnyModeMaster(mode)
            mm.t += phase
            bad = mm.frame([0x5A], bits=7, lone=(d, 2))
            good = mm.frame([0x12, 0x34], gap=AFTER_ABORT)
            pads, oes = mm.play(m)
            assert outbox(m) == [0x12, 0x34], (d, phase)
            assert good["rx"] == [0xB2, 0xC3], (d, phase, good["rx"])
            off = next(c for c in range(bad["rise"], bad["rise"] + 60) if not oes[c])
            assert off - bad["rise"] <= 30
            check_miso(good, pads, oes)


@pytest.mark.parametrize("mode", MODES)
def test_every_mode_filler_then_late_reply(mode):
    """No reply queued: the filler. A reply queued while CS_n is high
    replaces the staged filler; a reply queued during a frame's first byte
    is the frame's second byte."""
    m = machine_mode(mode)
    mm = AnyModeMaster(mode)
    a = mm.frame([0x11, 0x22])
    b = mm.frame([0x33, 0x44, 0x55], gap=200)

    def feed(mach):
        if mach.cycle == a["rise"] + 100:
            assert mach.host_inbox_push(0, 0x42)
        if mach.cycle == b["samp"][1]:
            assert mach.host_inbox_push(0, 0x99)

    pads, oes = mm.play(m, on_cycle=feed)
    assert a["rx"] == [FILL, FILL] and b["rx"] == [0x42, 0x99, FILL]
    assert outbox(m) == [0x11, 0x22, 0x33, 0x44, 0x55]
    check_miso(a, pads, oes), check_miso(b, pads, oes)
