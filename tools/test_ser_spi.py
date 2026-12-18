"""pytest for the serializer's mode 3, the SPI master (SEMANTICS 0.11
section 15.8, DECISIONS D-087), on the golden model.

Written from SEMANTICS 15.8, 15.2, 5.2 and 5.3 and from the SPI convention
(CPOL is SCK's idle level; with CPHA = 0 data is sampled on the leading
edge of a bit and changed on the trailing one, with CPHA = 1 changed on the
leading edge and sampled on the trailing one), not from the model's code.
The slave below knows SPI and nothing about the engine: it watches SCK and
MOSI on the pads the model drives and drives MISO on a `ui` pin, `delay`
cycles after it sees its shift edge on the pad (0: in the same cycle).

The firmware example fw/spi_ser_master.s is run at the end.

Run: python3 -m pytest tools/ -q
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
from keyersim import Machine  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.join(HERE, "..", "fw")

# configuration (15.1, 15.8)
MODE3, CPOL, CPHA, RXEN, MSB = 3, 4, 8, 16, 32
IDLE, DATA, TAIL = 0, 1, 3                     # tx_state

# status bits (15.7)
ST_TXFULL, ST_TXBUSY, ST_RXVALID, ST_OVR = 1, 2, 4, 128

REPLY = [0xA5, 0x3C, 0x81, 0x6E, 0xF0, 0x17, 0x42, 0xD9]
DATA4 = [0x5A, 0xC3, 0x01, 0xFE]


def cfg_of(k, cpol, cpha, msb, rxen=1):
    return MODE3 | cpol * CPOL | cpha * CPHA | rxen * RXEN | msb * MSB | k << 6


def bits_of(data, msb):
    order = range(7, -1, -1) if msb else range(8)
    return [(b >> i) & 1 for b in data for i in order]


def bytes_of(bits, msb):
    out = []
    for j in range(len(bits) // 8):
        chunk = bits[8 * j:8 * j + 8]
        if msb:
            chunk = chunk[::-1]
        out.append(sum(b << i for i, b in enumerate(chunk)))
    return out


class SpiSlave:
    """An SPI slave of mode (cpol, cpha) on SCK = uio[2k], MOSI = uio[2k+1],
    MISO = ui[3 + k]. It records MOSI at every sampling edge and shifts
    `reply` out, one bit per shift edge (CPHA = 0: the first bit before the
    first edge, then one per trailing edge; CPHA = 1: one per leading
    edge). With `csn` (a firmware pin number) it is selected while that pad
    is low, and only in the `frame`-th selection (0-based) if `frame` is
    given; at each selection the bit counts restart at a byte boundary.
    Without `csn` it is always selected, and SCK has a pull resistor to
    cpol (so that firmware enabling the pin at cpol makes no edge)."""

    def __init__(self, k, cpol, cpha, msb, reply, delay=0, csn=None, frame=None):
        self.k, self.cpol, self.cpha, self.msb = k, cpol, cpha, msb
        self.out = bits_of(reply, msb)
        self.delay, self.csn, self.frame = delay, csn, frame
        self.j = 0                    # the next reply bit to present
        self.got = []                 # MOSI bits sampled
        self.samples = []             # (cycle, MOSI) at each sampling edge as seen on the pad
        self.sched = []               # (cycle, value) for MISO
        self.prev_sck = None
        self.prev_cs = 0              # uo pins are low from reset: a selection starts on a real 1 -> 0
        self.nsel = 0
        self.selected = csn is None
        if self.selected and cpha == 0:
            self._present(0)

    def _present(self, c):
        v = self.out[self.j] if self.j < len(self.out) else 1
        self.j += 1
        self.sched.append((c + self.delay, v))

    def on_cycle(self, m):
        p = 2 * self.k
        if self.csn is None:
            m.ext_uio = (m.ext_uio & ~(1 << p) & 0xFF) | (self.cpol << p)
        c, pad = m.cycle, m.pad()
        sck, mosi = (pad >> p) & 1, (pad >> (p + 1)) & 1
        if self.csn is not None:
            cs = (pad >> self.csn) & 1
            if self.prev_cs == 1 and cs == 0:
                mine = self.frame is None or self.nsel == self.frame
                self.nsel += 1
                if mine:
                    self.selected = True
                    self.j = -(-self.j // 8) * 8
                    self.got = self.got[:len(self.got) // 8 * 8]
                    if self.cpha == 0:
                        self._present(c)
            elif self.prev_cs == 0 and cs == 1:
                self.selected = False
            self.prev_cs = cs
        if self.selected and self.prev_sck is not None and sck != self.prev_sck:
            leading = sck != self.cpol
            if leading == (self.cpha == 0):
                self.got.append(mosi)
                self.samples.append((c, mosi))
            else:
                self._present(c)
        self.prev_sck = sck
        due = [x for x in self.sched if x[0] <= c]
        if due:
            self.sched = [x for x in self.sched if x[0] > c]
            b = 3 + self.k
            m.ext_ui = (m.ext_ui & ~(1 << b) & 0xFF) | (due[-1][1] << b)

    def received(self):
        return bytes_of(self.got, self.msb)


class Noise:
    """Random levels on every ui pin but MISO's, every cycle."""

    def __init__(self, keep_bit, seed=1):
        self.keep, self.r = 1 << keep_bit, random.Random(seed)

    def on_cycle(self, m):
        m.ext_ui = (m.ext_ui & self.keep) | (self.r.randrange(256) & ~self.keep)


class Rec:
    def __init__(self, m):
        self.cycle = m.cycle
        self.pad = m.pad()
        self.uio_out, self.uio_oe = m.uio_out, m.uio_oe
        s = m.ser
        self.ser = dict((n, getattr(s, n)) for n in s.FIELDS + ("rx_pend", "rx_pipe"))
        t = m.threads[s.owner]
        self.tick = int(t.period != 0 and t.prescale == 0)     # 15.1


def boot(src, t1=True, ext_ui=0xFF):
    words, syms, _ = keyerasm.assemble(src)
    m = Machine(trace=True)
    m.load(keyerasm.to_list(words))
    m.ext_ui = ext_ui
    m.got = ([], [])
    m.host_run(0, True)
    if t1 and "t1" in syms:
        m.host_set_pc(1, syms["t1"])
        m.host_run(1, True)
    return m, syms


def run(m, cycles, models=(), stop=None):
    recs = []
    for _ in range(cycles):
        for x in models:
            x.on_cycle(m)
        recs.append(Rec(m))
        m.step()
        for tid in (0, 1):
            while True:
                v = m.host_outbox_pop(tid)
                if v is None:
                    break
                m.got[tid].append(v)
        if stop is not None and stop(m):
            break
    return recs


def done_cycles(m, mnemonic):
    out = []
    for r in m.trace:
        ins = isa.decode(r.word)[0]
        if r.done and ins is not None and ins.name == mnemonic:
            out.append(r.cycle)
    return out


def start_ticks(recs):
    """Cycles c whose tick took a byte from IDLE (tx_state IDLE during c, DATA during c + 1)."""
    return [recs[i].cycle for i in range(len(recs) - 1)
            if recs[i].ser["tx_state"] == IDLE and recs[i + 1].ser["tx_state"] == DATA]


def edges(recs, pin, after):
    return [r.cycle for i, r in enumerate(recs)
            if i and r.cycle > after and ((r.pad ^ recs[i - 1].pad) >> pin) & 1]


def program(T, cfg, data, sck_idle, k, rx_thread=True, between="", pre="", post=""):
    """Thread 0: the timer, SCK at its idle level and driven, SERCFG, the
    bytes by SERI, SERWT, then HALT. Thread 1 (label t1): SERRX and PUSH
    forever."""
    sends = ("\n        %s\n" % between if between else "\n").join("        seri 0x%02X" % b for b in data)
    src = """
        ldi r1, %d
        sett r1
        %s uio%d
        oen uio%d
%s
        ldi r0, %d
        sercfg r0
%s
        serwt
%s
        halt
""" % (T, "set" if sck_idle else "clr", 2 * k, 2 * k, pre, cfg, sends, post)
    if rx_thread:
        src += """
t1:     serrx r3
        push r3
        bra t1
"""
    return src


def check_frame(recs, m, k, cpol, cpha, msb, T, data, c_cfg, slave, back_to_back=True):
    """The SCK and MOSI waveforms and the capture times of 15.8."""
    p = 2 * k
    sck = edges(recs, p, c_cfg)
    starts = [s for s in start_ticks(recs) if s > c_cfg]
    n = len(data)
    assert len(sck) == 16 * n                                   # 16 edges per byte
    # SCK is at cpol from the cycle after SERCFG to the first edge, and after the last
    for r in recs:
        if c_cfg < r.cycle < sck[0] or r.cycle >= sck[-1]:
            assert (r.pad >> p) & 1 == cpol, r.cycle
    # the start tick writes no SCK; the first edge is on the pad T + 1 cycles after it
    assert sck[0] == starts[0] + T + 1
    if back_to_back:
        assert len(starts) == 1
        assert all(b - a == T for a, b in zip(sck, sck[1:]))     # half period T, no gap
    else:
        for j in range(n):
            byte = sck[16 * j:16 * j + 16]
            assert all(b - a == T for a, b in zip(byte, byte[1:]))
    # leading edges go away from cpol, trailing ones back
    rec_at = dict((r.cycle, r) for r in recs)
    for i, e in enumerate(sck):
        assert (rec_at[e].pad >> p) & 1 == (1 - cpol if i % 2 == 0 else cpol)
    # MOSI: the right bit, stable from T cycles before each sampling edge to T - 1 after
    want = bits_of(data, msb)
    samp = sck[cpha::2]
    assert len(samp) == len(want)
    for e, b in zip(samp, want):
        for c in range(e - T, e + T):
            if c in rec_at:
                assert (rec_at[c].pad >> (p + 1)) & 1 == b, (e, c)
    # MISO: bit i is captured T + 1 cycles after its sampling edge reaches the pad
    # (the next tick is T - 1 cycles after the pad shows the edge; the pipe takes 2)
    caps = [r.cycle for r in recs if r.cycle > c_cfg and r.ser["rx_pipe"] == 1]
    assert caps == [e + T + 1 for e in samp]
    # the slave saw what was sent
    assert slave.received() == list(data)


# ---------------------------------------------------------------- the four modes, T = 1, 2, 5, both bit orders

@pytest.mark.parametrize("msb", [0, 1])
@pytest.mark.parametrize("T", [1, 2, 5])
@pytest.mark.parametrize("cpha", [0, 1])
@pytest.mark.parametrize("cpol", [0, 1])
def test_full_duplex_in_every_mode(cpol, cpha, T, msb):
    k = (2 * cpol + cpha + T) % 4
    cfg = cfg_of(k, cpol, cpha, msb)
    m, _ = boot(program(T, cfg, DATA4, cpol, k))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 64 * T + 120, [slave])
    (c_cfg,) = done_cycles(m, "SERCFG")
    check_frame(recs, m, k, cpol, cpha, msb, T, DATA4, c_cfg, slave)
    assert m.got[1] == REPLY[:4]                       # the master received what the slave sent
    assert not m.threads[0].running                    # SERWT completed, HALT
    s = m.ser
    assert (s.tx_state, s.tx_full, s.rx_ovr, s.rx_valid, s.rx_n, s.rx_pipe, s.rx_pend) == (IDLE, 0, 0, 0, 0, 0, 0)


# ---------------------------------------------------------------- MISO timing against the slave's delay

@pytest.mark.parametrize("cpha", [0, 1])
@pytest.mark.parametrize("T,delay", [(1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2), (2, 3), (2, 4),
                                     (5, 9), (5, 10)])
def test_slave_delay_limit(T, delay, cpha):
    """15.8: from the shift edge on the pad to the sample is 2 T - 1 cycles.
    A slave whose MISO changes d cycles after it sees the edge is read right
    for d <= 2 T - 1: up to 1 at T = 1, up to 3 at T = 2 (the "three
    cycles" T >= 2 leaves); one more and every bit is the one before."""
    k, cpol, msb = 1, cpha, 1
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), DATA4, cpol, k))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY, delay=delay)
    run(m, 64 * T + 120, [slave])
    assert slave.received() == DATA4
    if delay <= 2 * T - 1:
        assert m.got[1] == REPLY[:4]
    else:
        assert m.got[1] != REPLY[:4]
        # every bit is read one late: the stream shifted by one bit
        assert bits_of(m.got[1], msb)[1:] == bits_of(REPLY[:4], msb)[:-1]


# ---------------------------------------------------------------- gaps

def test_back_to_back_bytes_have_no_gap():
    """SERI keeps tx_hold full: one start tick, SCK edges every T cycles
    across all bytes, tx_state DATA from the start to the last trailing edge."""
    T, k, cpol, cpha, msb = 3, 2, 0, 0, 0
    data = [0x11, 0x22, 0x33, 0x44, 0x55, 0x66]
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), data, cpol, k))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 16 * T * len(data) + 120, [slave])
    (c_cfg,) = done_cycles(m, "SERCFG")
    check_frame(recs, m, k, cpol, cpha, msb, T, data, c_cfg, slave)
    (s,) = start_ticks(recs)
    busy = [r.ser["tx_state"] for r in recs if s < r.cycle <= s + 16 * T * len(data)]
    assert set(busy) == {DATA}
    assert m.got[1] == REPLY[:len(data)]


def test_a_late_sertx_leaves_a_gap():
    """SERWT between the bytes: each byte is a frame of its own, ending in
    TAIL then IDLE with SCK at cpol, and the gap is longer than T."""
    T, k, cpol, cpha, msb = 2, 0, 1, 1, 1
    data = [0x96, 0x0F, 0xE1]
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), data, cpol, k, between="serwt"))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 400, [slave])
    (c_cfg,) = done_cycles(m, "SERCFG")
    check_frame(recs, m, k, cpol, cpha, msb, T, data, c_cfg, slave, back_to_back=False)
    sck = edges(recs, 2 * k, c_cfg)
    starts = [s for s in start_ticks(recs) if s > c_cfg]
    assert len(starts) == 3
    for j in (1, 2):
        assert sck[16 * j] - sck[16 * j - 1] > T
        between = [r.ser["tx_state"] for r in recs if sck[16 * j - 1] <= r.cycle < starts[j]]
        assert TAIL in between and IDLE in between
    assert m.got[1] == REPLY[:3]


# ---------------------------------------------------------------- receive registers and status

def test_rxen_0_keeps_nothing():
    T, k, cpol, cpha, msb = 2, 3, 0, 1, 0
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb, rxen=0), DATA4, cpol, k, post="serst r5\npush r5"),
                t1=False)
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 300, [slave])
    (c_cfg,) = done_cycles(m, "SERCFG")
    check_frame(recs, m, k, cpol, cpha, msb, T, DATA4, c_cfg, slave)
    for r in recs[c_cfg + 1:]:
        assert (r.ser["rx_valid"], r.ser["rx_hold"], r.ser["rx_ovr"]) == (0, 0, 0)
    # the shift register and the bit count run all the same (15.8)
    assert m.ser.rx_sh == REPLY[3] and m.ser.rx_n == 0
    assert m.got[0] == [0]


def test_rx_ovr_when_firmware_does_not_take_a_byte():
    """No reader: the first byte waits in rx_hold, the next ones are lost
    and set rx_ovr. SERST during the frame (busy, one byte queued), then
    after it; SERRX returns the first byte; rx_ovr stays (only SERCFG
    clears it in mode 3)."""
    T, k, cpol, cpha, msb = 1, 0, 0, 0, 1
    post = """
        serst r5
        push r5
        swap r5
        push r5
        serrx r6
        push r6
        serst r5
        push r5
        swap r5
        push r5
"""
    src = program(T, cfg_of(k, cpol, cpha, msb), [], cpol, k, rx_thread=False, post=post)
    src = src.replace("        serwt\n", """        seri 0x5A
        seri 0xC3
        serst r5
        push r5
        swap r5
        push r5
        seri 0x01
        serwt
""", 1)
    m, _ = boot(src, t1=False)
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 300, [slave])
    assert slave.received() == [0x5A, 0xC3, 0x01]
    st_mid = m.got[0][0] | m.got[0][1] << 8
    assert st_mid == ST_TXFULL | ST_TXBUSY                       # 0x0003
    st_end = m.got[0][2] | m.got[0][3] << 8
    assert st_end == ST_RXVALID | ST_OVR                         # 0x0084: bits 3-6, 8-10 stay 0
    assert m.got[0][4] == REPLY[0]
    st_after = m.got[0][5] | m.got[0][6] << 8
    assert st_after == ST_OVR
    seen_ovr = [r.cycle for r in recs if r.ser["rx_ovr"]]
    assert seen_ovr                                              # set by the second byte


def test_serrx_returns_bytes_and_the_status_bits_of_15_7():
    """Every status word seen during a run in mode 3 has only bits 0, 1, 2
    and 7 (15.8); bit 1 is tx_state != IDLE."""
    T, k, cpol, cpha, msb = 2, 1, 1, 0, 0
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), DATA4, cpol, k))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 300, [slave])
    assert m.got[1] == REPLY[:4]
    for r in recs:
        s = r.ser
        assert (s["rx_state"], s["rx_end"], s["rx_c5ok"], s["rx_cok"], s["rx_serr"], s["rx_ferr"],
                s["rx_drop"]) == (0,) * 7
    assert any(r.ser["tx_state"] == TAIL for r in recs)


# ---------------------------------------------------------------- abort

@pytest.mark.parametrize("wait", range(0, 12))
def test_abort_leaves_sck_at_the_old_cpol_and_the_next_frame_starts_clean(wait):
    """SERCFG mid-byte (15.2, 15.8): idle(3, P, N) of the configuration
    replaced writes SCK = its cpol and leaves MOSI; rx_n, rx_pend and rx_pipe
    are 0 after it. The new configuration (other cpol, cpha, bit order) then
    sends a frame that both sides get right. CS_n is uo5 (pin 21)."""
    T, k = 2, 2
    a = dict(cpol=1, cpha=0, msb=1)
    b = dict(cpol=0, cpha=1, msb=0)
    p = 2 * k
    src = """
        ldi r1, %d
        sett r1
        set uo5
        set uio%d
        oen uio%d
        ldi r0, %d
        sercfg r0
        clr uo5
        seri 0xA5
        seri 0x5A
        ldi r2, %d
w:      dec r2
        bne w
        ldi r0, %d
        sercfg r0               ; the abort
        set uo5
        clr uio%d               ; SCK to the new cpol
        nop
        clr uo5
        seri 0x3C
        seri 0xC3
        serwt
        set uo5
        halt
t1:     serrx r3
        push r3
        bra t1
""" % (T, p, p, cfg_of(k, **a), wait + 1, cfg_of(k, **b), p)
    m, _ = boot(src)
    s1 = SpiSlave(k, reply=[0xFF, 0xFF], csn=21, frame=0, **a)
    s2 = SpiSlave(k, reply=[0x81, 0x7E], csn=21, frame=1, **b)
    recs = run(m, 400, [s1, s2])
    c1, c2 = done_cycles(m, "SERCFG")
    r_c, r_n = recs[c2], recs[c2 + 1]
    assert r_c.ser["tx_state"] == DATA                          # an abort, mid-byte
    assert (r_n.pad >> p) & 1 == a["cpol"]                      # SCK at the replaced cpol
    assert (r_n.uio_oe >> p) & 1 == 1
    assert (r_n.pad >> (p + 1)) & 1 == (r_c.pad >> (p + 1)) & 1    # MOSI not written
    assert (r_n.ser["rx_n"], r_n.ser["rx_pend"], r_n.ser["rx_pipe"], r_n.ser["tx_full"],
            r_n.ser["rx_valid"]) == (0, 0, 0, 0, 0)
    assert r_n.ser["rx_sh"] == 0xFF and r_n.ser["cfg"] == cfg_of(k, **b)
    # the second frame
    check_frame(recs[c2:], m, k, b["cpol"], b["cpha"], b["msb"], T, [0x3C, 0xC3],
                done_cycles(m, "CLR")[-1], s2)
    assert m.got[1][-2:] == [0x81, 0x7E]
    assert s1.got and len(s1.got) < 16                          # the first frame was cut


def test_abort_at_some_wait_flips_sck():
    """At least one of the waits above aborts with SCK away from cpol."""
    flips = 0
    for wait in range(0, 14, 3):
        T, k, p = 2, 0, 0
        src = """
        ldi r1, %d
        sett r1
        set uio0
        oen uio0
        ldi r0, %d
        sercfg r0
        seri 0xA5
        ldi r2, %d
w:      dec r2
        bne w
        ldi r0, 0
        sercfg r0
        halt
""" % (T, cfg_of(k, 1, 0, 1), wait + 1)
        m, _ = boot(src, t1=False)
        recs = run(m, 120)
        c2 = done_cycles(m, "SERCFG")[1]
        if recs[c2].pad & 1 == 0:
            flips += 1
            assert recs[c2 + 1].pad & 1 == 1
        assert all(r.pad & 1 == 1 for r in recs[c2 + 1:])
    assert flips


# ---------------------------------------------------------------- T = 1, CPHA = 1: the late capture

def _t1_cpha1_two_frames(gap):
    """Frame 1 (one byte), then a SERI after `gap` + 4 NOPs. Checks the bytes
    on both sides; returns whether frame 1's last capture fell after frame
    2's start tick."""
    T, k, cpol, cpha, msb = 1, 3, 1, 1, 1
    src = program(T, cfg_of(k, cpol, cpha, msb), [0x96], cpol, k)
    src = src.replace("        serwt\n", "        nop\n" * (gap + 4) + "        seri 0x69\n        serwt\n", 1)
    m, _ = boot(src)
    slave = SpiSlave(k, cpol, cpha, msb, [0x3C, 0xA6])
    recs = run(m, 200, [slave])
    assert slave.received() == [0x96, 0x69]
    assert m.got[1] == [0x3C, 0xA6]
    caps = [r.cycle for r in recs if r.ser["rx_pipe"] == 1]
    starts = start_ticks(recs)
    assert len(caps) == 16
    return int(len(starts) == 2 and caps[7] > starts[1])


GAPS = range(0, 10)


@pytest.mark.parametrize("gap", GAPS)
def test_t1_cpha1_late_capture_lands_in_the_right_byte(gap):
    """15.8: at T = 1 with cpha = 1 the last capture of a frame can fall
    after the next frame's start tick, and lands in the right byte (rx_sh
    and rx_n are not cleared at a start). Every placement of the second
    SERI gives the right bytes."""
    _t1_cpha1_two_frames(gap)


def test_t1_cpha1_late_capture_occurs():
    """Some placement of the sweep above makes the overlap happen, and some
    do not (the second byte is then back to back or later)."""
    hits = [g for g in GAPS if _t1_cpha1_two_frames(g)]
    assert hits and len(hits) < len(GAPS), hits


# ---------------------------------------------------------------- pins

@pytest.mark.parametrize("k", [0, 1, 2, 3])
def test_pins_of_pair_k(k):
    """SCK on uio[2k], MOSI on uio[2k+1], MISO from pin 11 + k (ui[3 + k]);
    noise on every other ui pin is ignored, and no other uio pin is driven."""
    T, cpol, cpha, msb = 2, 0, 0, 1
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), DATA4, cpol, k))
    slave = SpiSlave(k, cpol, cpha, msb, REPLY)
    recs = run(m, 300, [Noise(3 + k, seed=k), slave])
    (c_cfg,) = done_cycles(m, "SERCFG")
    check_frame(recs, m, k, cpol, cpha, msb, T, DATA4, c_cfg, slave)
    assert m.got[1] == REPLY[:4]
    mine = 3 << (2 * k)
    assert all(r.uio_oe & ~mine == 0 for r in recs)
    assert all(r.uio_oe & mine in (0, 1 << 2 * k, mine) for r in recs)
    assert recs[-1].uio_oe == mine


def test_open_drain_sck_is_not_driven():
    """write() respects od_mask' (15.1): with P open-drain the engine leaves
    SCK alone (the pull-up shows 1) and still drives MOSI."""
    T, k, cpol, cpha, msb = 2, 0, 1, 0, 0        # cpol 1: SET of an open-drain pin releases it
    m, _ = boot(program(T, cfg_of(k, cpol, cpha, msb), [0x00], cpol, k), t1=False)
    m.host_pinmode(1)
    recs = run(m, 120)
    assert all(r.uio_oe & 1 == 0 and r.pad & 1 == 1 for r in recs[1:])
    assert any(r.uio_oe & 2 for r in recs)


# ---------------------------------------------------------------- the firmware example

def _load_fw(symbols=None):
    with open(os.path.join(FW, "spi_ser_master.s")) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=symbols)
    assert max(words) < 256
    return keyerasm.to_list(words), syms


@pytest.mark.parametrize("T", [2, 1])
def test_fw_spi_ser_master_four_bytes(T):
    """fw/spi_ser_master.s: a 4-byte full-duplex transfer in mode 0, MSB
    first, CS_n on uo5, then a second frame of 2. The bytes of a frame have
    no gap, CS_n is low around every SCK edge, and SCK is idle low when CS_n
    falls and rises."""
    words, syms = _load_fw({"SER_T": T})
    m = Machine(trace=True)
    m.load(words)
    m.got = ([], [])
    frames = [[0x9F, 0x03, 0x00, 0x10], [0xAA, 0x55]]
    for fr in frames:
        m.host_inbox_push(0, len(fr))
        for b in fr:
            m.host_inbox_push(0, b)
    m.host_run(0, True)
    reply = [0xEF, 0x40, 0x18, 0x11, 0x22, 0x33]
    s0 = SpiSlave(0, 0, 0, 1, reply[:4], csn=21, frame=0)
    s1 = SpiSlave(0, 0, 0, 1, reply[4:], csn=21, frame=1)
    recs = run(m, 600, [s0, s1])
    assert s0.received() == frames[0] and s1.received() == frames[1]
    assert m.got[0] == reply
    # CS_n: two low periods, SCK low at both ends, every SCK edge inside one
    cs = [(r.pad >> 21) & 1 for r in recs]
    falls = [i for i in range(1, len(cs)) if cs[i - 1] == 1 and cs[i] == 0]
    rises = [i for i in range(falls[0], len(cs)) if cs[i - 1] == 0 and cs[i] == 1]
    assert len(falls) == 2 and len(rises) == 2
    c_cfg = done_cycles(m, "SERCFG")[0]
    sck = edges(recs, 0, c_cfg)
    assert len(sck) == 16 * 6
    for f, r_ in zip(falls, rises):
        assert recs[f].pad & 1 == 0 and recs[r_].pad & 1 == 0
        inside = [e for e in sck if f < e < r_]
        n = 16 * (4 if f == falls[0] else 2)
        assert len(inside) == n
        assert all(b - a == T for a, b in zip(inside, inside[1:]))    # no gap within the frame
    assert m.ser.rx_ovr == 0
