"""pytest for stage 3b of the golden model: SEMANTICS 0.12 section 15.9
(DECISIONS D-092), in the 512-word tile; a 256-word tile (section 19) is
keyer-s0's and has none of it.

Written from docs/SEMANTICS.md (15.9 with 14, 15.1 to 15.8 and 19), not
from the model's code. The line coders and CRCs are the independent ones of
tools/test_iss_ser.py (CRC-32 against binascii.crc32). Every expectation
below is derived from the text of 15.9; where a test needs the cycle in
which something happens (a byte completing, an apply, a run-out), it finds
that cycle in a reference run and then lands the action there.

  (a) mode 2 receives on pin R = 11 + k (ui[3 + k]); rx_lr(c + 1) =
      level(c)[11 + k] in every cycle; mode 1 still reads P.
  (b) the reload after a mid-bit edge is T + (T >> 1) - 2 + (T & 1): edges
      are ignored up to and including c + T + (T >> 1) - 1 + (T & 1).
  (c) capture group 7 takes received bytes as {8'h00, byte}; replay group 7
      loads entries {7'b0, m, byte} into the transmitter's holding register.

Run: python3 -m pytest tools/ -q
"""

import binascii
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyerasm  # noqa: E402
from keyersim import Machine  # noqa: E402
from test_iss_ser import (manchester_halves, lsb_bits, usb_packet_syms, PN, J,  # noqa: E402
                          with_pair)

NRZI, MANCH, SPI = 1, 2, 3
STUFF, CRC32, RXEN = 4, 8, 16
ST_RXVALID, ST_END, ST_COK, ST_OVR, ST_FERR = 4, 16, 64, 128, 512
ARM, DISARM, START, STOP = 1, 2, 4, 8
IDLE, DATA, CRC, TAIL = 0, 1, 2, 3
PREAMBLE = [0x55] * 7 + [0xD5]
SENTINEL = 0xBEEF


def pair(k):
    return k << 6


def asm(src):
    words, syms, _ = keyerasm.assemble(src)
    words = keyerasm.to_list(words)
    used = max([i for i, w in enumerate(words) if w] + [0]) + 1
    return words[:used], syms                             # a 256-word tile's load() would wrap the rest


def fcs(data):
    return list(binascii.crc32(bytes(data)).to_bytes(4, "little"))


def machine(src, t1=None, ext_ui=0, cls=Machine):
    m = cls(trace=True)
    words, syms = asm(src)
    m.load(words)
    m.ext_ui = ext_ui
    m.got = []
    m.host_run(0, True)
    if t1 is not None:
        m.host_set_pc(1, syms[t1])
        m.host_run(1, True)
    return m, syms


class RLine:
    """Drives one ui pin from cycle c0 on with (level, cycles) segments,
    `idle` before; the last level is held afterwards."""

    def __init__(self, bit, segs, c0, idle=0):
        self.bit, self.c0, self.idle = bit, c0, idle
        self.lv = [v for v, n in segs for _ in range(n)]

    def at(self, c):
        if c < self.c0 or not self.lv:
            return self.idle
        return self.lv[min(c - self.c0, len(self.lv) - 1)]

    def __call__(self, m):
        b = self.bit
        m.ext_ui = (m.ext_ui & ~(1 << b) & 0xFF) | (self.at(m.cycle) << b)


def segs_of(halves, T, late=0, early_odd=0):
    """Manchester half-bits, T cycles each. `late`: every bit-boundary edge
    comes that many cycles late (the half before it longer, the half after
    it shorter); `early_odd`: the mid-bit edge of every odd-numbered bit
    comes that many cycles early."""
    d = [T] * len(halves)
    for i in range(1, len(halves) - 1, 2):            # the boundary after half i (end of bit i // 2)
        if halves[i] != halves[i + 1]:
            d[i] += late
            d[i + 1] -= late
    for j in range(1, len(halves) // 2, 2):
        d[2 * j] -= early_odd
        d[2 * j + 1] += early_odd
    assert min(d) >= 1
    return list(zip(halves, d))


def man_frame(data, T, **kw):
    return segs_of(manchester_halves(lsb_bits(PREAMBLE + data)), T, **kw)


def run(m, cycles, drivers=(), after=None, rec=None):
    """Step `cycles` cycles. drivers(m) set the inputs before each step;
    after(m, c) is called after the step of cycle c (host effects asserted
    during c); rec(m) is appended to m.recs before each step."""
    m.recs = getattr(m, "recs", [])
    for _ in range(cycles):
        c = m.cycle
        for d in drivers:
            d(m)
        if rec is not None:
            m.recs.append(rec(m))
        m.step()
        if after is not None:
            after(m, c)
        while True:
            v = m.host_outbox_pop(0)
            if v is None:
                break
            m.got.append(v)
    return m


def done_at(m, syms, label):
    """The cycles in which the instruction at `label` completed."""
    return [r.cycle for r in m.trace if r.done and r.pc == syms[label]]


SER = ("tx_hold", "tx_hold_c", "tx_full", "tx_state", "tx_n", "rx_state", "rx_sh", "rx_w", "rx_cnt",
       "rx_n", "rx_hold", "rx_valid", "rx_end", "rx_ovr", "rx_cok", "rx_lr", "rx_last")
CR = ("cap_armed", "cap_trig", "cap_done", "cap_ovf", "cap_last", "cap_prev", "cap_dt", "cap_n", "cap_w",
      "q_count", "rep_active", "rep_done", "rep_under", "rep_k", "rep_f", "rep_dt", "pf_count")


class Snap:
    def __init__(self, m):
        self.cycle = m.cycle
        self.pad = m.pad()
        self.ui = m.ext_ui
        for n in SER:
            setattr(self, n, getattr(m.ser, n))
        for n in CR:
            setattr(self, n, getattr(m.cr, n))


def at(m, c):
    """The record of cycle c (state during c)."""
    r = m.recs[c - m.recs[0].cycle]
    assert r.cycle == c
    return r


RX_FW = """
        ldi   r1, {T}
        sett  r1
        ldi   r0, {cfg}
        sercfg r0
        {arm}
rxl:    serrx r2
        beq   rxend
        push  r2
        bra   rxl
rxend:  ldi   r3, 0xEE
        push  r3
        push  r2
        swap  r2
        push  r2
        bra   rxl
"""


def frames(box):
    """Outbox bytes of RX_FW -> list of (bytes, status)."""
    res, cur, i = [], [], 0
    while i < len(box):
        if box[i] == 0xEE and i + 2 < len(box):
            res.append((cur, box[i + 1] | box[i + 2] << 8))
            cur, i = [], i + 3
        else:
            cur.append(box[i])
            i += 1
    assert not cur, cur
    return res


def receive(T, k, segs, cfg=MANCH | CRC32 | RXEN, arm="", c0=80, extra=None, cycles=None, **mk):
    m, syms = machine(RX_FW.format(T=T, cfg=cfg | pair(k), arm=arm), **mk)
    drv = RLine(3 + k, segs, c0)
    n = cycles if cycles is not None else c0 + len(drv.lv) + 20 * T
    run(m, n, [drv] + list(extra or ()), rec=Snap)
    return m, syms


# ================================================================ (a) the input pin

def test_rx_lr_follows_pin_11_plus_k_in_every_cycle():
    """rx_lr(c + 1) = level(c)[11 + k], k from cfg(c), whatever the mode and
    whether or not the receiver runs; SERCFG does not alter it (it uses the
    k it replaces); rx_last keeps following P (15.1)."""
    import random
    rng = random.Random(3)
    src = """
            ldi   r1, 2
            sett  r1
    """
    cfgs = [MANCH | RXEN | pair(0), NRZI | RXEN | pair(3), 0 | pair(2), SPI | RXEN | pair(1),
            MANCH | pair(2), MANCH | RXEN | pair(3)]
    for i, cfg in enumerate(cfgs):
        src += "ldi r0, %d\nsercfg r0\ndelay 7\n" % cfg
    src += "halt\n"
    m, _ = machine(src)
    uis = {}

    def drv(mm):
        mm.ext_ui = rng.randrange(256) & 0xF8
        mm.ext_uio = rng.randrange(256)
        uis[mm.cycle] = mm.pad()
    run(m, 140, [drv], rec=lambda mm: (mm.cycle, mm.ser.cfg, mm.ser.rx_lr, mm.ser.rx_last))
    recs = m.recs
    seen_k = set()
    for (c, cfg, _, _), (c1, _, lr1, last1) in zip(recs, recs[1:]):
        if c < 2:
            continue
        k = (cfg >> 6) & 3
        seen_k.add(k)
        level = uis[c - 2]                               # level(c) = pad(c - 2) (5.2)
        assert lr1 == (level >> (11 + k)) & 1, c
        assert last1 == (level >> (2 * k)) & 1, c
    assert seen_k == {0, 1, 2, 3}


def test_mode_2_receives_on_pin_r_and_not_on_p():
    T, k = 4, 1
    data = [0x10, 0x32, 0x54, 0xFF, 0x00]
    body = data + fcs(data)
    # on R, with noise on the uio pair (P and N are not read in mode 2)
    import random
    rng = random.Random(5)

    def noise(mm):
        mm.ext_uio = rng.randrange(256)
    m, _ = receive(T, k, man_frame(body, T), extra=[noise])
    got = frames(m.got)
    assert len(got) == 1 and got[0][0] == body
    assert got[0][1] & (ST_END | ST_COK | ST_FERR | ST_OVR) == ST_END | ST_COK
    # the same frame on P, R held low: nothing at all
    m2, _ = machine(RX_FW.format(T=T, cfg=MANCH | CRC32 | RXEN | pair(k), arm=""))
    lv = [v for v, n in man_frame(body, T) for _ in range(n)]

    def on_p(mm):
        i = mm.cycle - 80
        pv = lv[i] if 0 <= i < len(lv) else 0
        mm.ext_uio = with_pair(0xFF, k, pv, 1 - pv)
        mm.ext_ui = 0
    run(m2, 80 + len(lv) + 20 * T, [on_p], rec=Snap)
    assert m2.got == []
    assert all(r.rx_state == 0 and r.rx_n == 0 and not r.rx_valid for r in m2.recs)


def test_mode_1_still_reads_p_and_ignores_r():
    """15.9 (a): mode 1 is unchanged (P and rx_last)."""
    import random
    rng = random.Random(9)
    T, k = 4, 2
    pkt = [0xC3, 0x01, 0x02]
    syms = [J] * 4 + usb_packet_syms(pkt) + [J] * 8
    m, _ = machine(RX_FW.format(T=T, cfg=NRZI | STUFF | RXEN | pair(k), arm=""))

    def drv(mm):
        i = (mm.cycle - 60) // T
        s = syms[i] if 0 <= i < len(syms) else J
        mm.ext_uio = with_pair(0xFF, k, *PN[s])
        mm.ext_ui = rng.randrange(256) & 0xF8            # R is noise
    run(m, 60 + len(syms) * T + 40, [drv])
    got = frames(m.got)
    assert len(got) == 1 and got[0][0] == pkt and got[0][1] & ST_END


# ================================================================ (b) the window

def edge_outcome(T, d, k=0):
    """A falling mid-bit edge observed in cycle c (R from 1 to 0), then a
    rising edge observed d cycles later. Returns (c, machine)."""
    m, _ = machine("""
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            halt
    """ % (T, MANCH | RXEN | pair(k)))
    F = 60
    drv = RLine(3 + k, [(0, d), (1, 1)], F, idle=1)
    run(m, F + d + 4 * T + 40, [drv], rec=Snap)
    c = F + 2                                             # level(c) = pad(c - 2)
    return c, m


@pytest.mark.parametrize("T", [2, 3, 4, 5, 6, 7])
def test_window_after_a_mid_bit_edge(T):
    """15.6 with 15.9 (b): after a mid-bit edge in cycle c the receiver
    ignores edges up to and including c + T + (T >> 1) - 1 + (T & 1),
    accepts the next edge as the next mid-bit transition, and ends the
    frame if none comes for a further 2 T cycles. Even T is as before
    0.12; odd T ends one cycle later."""
    W = T + (T >> 1) - 1 + (T & 1)
    if T % 2 == 0:
        assert W == T + (T >> 1) - 1                      # unchanged at even T
    for d in range(1, W + 2 * T + 3):
        c, m = edge_outcome(T, d)
        a = at(m, c)
        assert (a.rx_lr, a.rx_sh, a.rx_w) == (1, 0xFF, 1)
        b = at(m, c + 1)
        assert (b.rx_sh, b.rx_w) == (0x7F, 0)             # bit(0): the level after a falling edge
        assert b.rx_cnt == T + (T >> 1) - 2 + (T & 1)     # 15.9 (b)'s reload
        after = at(m, c + d + 1)
        if d <= W:                                        # ignored: no bit taken
            assert after.rx_sh == 0x7F, (T, d)
            assert after.rx_w == (1 if d == W else 0), (T, d)   # c + W re-opens the window (rx_w <= 1)
        elif d <= W + 2 * T:                              # the next mid-bit transition: bit(1)
            assert after.rx_sh == 0xBF and after.rx_w == 0, (T, d)
        else:                                             # end() came first (rx_sh 0xFF), then a fresh bit(1)
            assert at(m, c + W + 2 * T + 1).rx_sh == 0xFF, (T, d)
            assert after.rx_sh == 0xFF and after.rx_w == 0, (T, d)


@pytest.mark.parametrize("T,late,early,ok", [
    (3, 0, 0, True),
    (3, 1, 0, True),     # 15.9 (b): at T = 3 a bit-boundary edge may come one cycle late
    (3, 0, 1, True),     # and a mid-bit edge one cycle early
    (3, 2, 0, False),    # two cycles late is taken as a mid-bit edge
    (2, 0, 0, True),
    (4, 1, 0, True),     # T = 4 unchanged: one cycle late, as before 0.12
    (4, 0, 1, True),
    (4, 2, 0, False),
])
def test_frame_with_shifted_edges(T, late, early, ok):
    data = [0x00, 0xFF, 0x0F, 0xF0, 0xA5, 0x5A, 0x33, 0xCC]
    body = data + fcs(data)
    m, _ = receive(T, 2, man_frame(body, T, late=late, early_odd=early))
    got = frames(m.got)
    good = [f for f in got if f[0] == body and f[1] & ST_COK and not f[1] & (ST_FERR | ST_OVR)]
    assert bool(good) == ok, got


# ================================================================ (c) capture, group 7

def cap_fw(T, k, cfg=MANCH | CRC32 | RXEN):
    return RX_FW.format(T=T, cfg=cfg | pair(k), arm="ldi r0, 1\n        capc r0")


def setup_cap(m, base, length, fill=48):
    for a in range(base, base + fill):
        assert m.imem[a & 0x1FF] == 0                    # not the program
        m.imem[a & 0x1FF] = SENTINEL
    # group 7; watch mask F, trigger pattern 5 under mask F: never met by
    # nib = 0, but 15.9 (c) does not read them
    m.host_cap_cfg(0xF5F7)
    m.host_cap_buf((base & 0xFF) | (length & 0xFF) << 8 | (base >> 8 & 1) << 16 | (length >> 8 & 1) << 17)


def test_capture_a_received_frame_into_memory():
    T, k, base = 3, 0, 0x140
    data = list(range(0x20, 0x3C))                         # 28 bytes
    body = data + fcs(data)
    m, _ = machine(cap_fw(T, k))
    setup_cap(m, base, 64)
    run(m, 1, rec=Snap)
    drv = RLine(3 + k, man_frame(body, T), 80)
    run(m, 80 + len(drv.lv) + 30 * T, [drv], rec=Snap)
    # SERRX completes only at the frame end, with the status word
    got = frames(m.got)
    assert len(got) == 1 and got[0][0] == []
    assert got[0][1] & (ST_END | ST_COK | ST_FERR | ST_OVR | ST_RXVALID) == ST_END | ST_COK
    assert m.ser.rx_cok == 1
    n = len(body)
    assert [m.imem[(base + i) & 0x1FF] for i in range(n)] == body       # {8'h00, byte}
    assert m.imem[(base + n) & 0x1FF] == SENTINEL
    cr = m.cr
    assert (cr.cap_w, cr.cap_n, cr.cap_armed, cr.cap_trig, cr.cap_done, cr.cap_ovf, cr.q_count) == \
        (n, n, 0, 1, 1, 0, 0)
    assert cr.status() & 1 == 0                             # capture active is 0
    recs = m.recs
    assert not any(r.rx_valid or r.rx_ovr for r in recs)
    assert all(r.cap_last == 0 and r.cap_dt == 0 and r.cap_prev == 0 for r in recs)
    # cap_trig rises with the first entry; the end of the frame (end() from DATA) disarms
    first = next(r.cycle for r in recs if r.cap_n == 1)
    assert at(m, first - 1).cap_trig == 0 and at(m, first).cap_trig == 1
    off = next(r.cycle for r in recs if r.cycle > first and not r.cap_armed)
    assert at(m, off - 1).rx_state == DATA and at(m, off).rx_state == 0 and at(m, off).rx_end == 1
    # armed through the idle line before the frame (end() from HUNT does not disarm)
    armed = next(r.cycle for r in recs if r.cap_armed)
    assert all(r.cap_armed for r in recs if armed <= r.cycle < first)
    assert first - armed > 100


def test_capture_takes_one_frame_and_the_next_goes_to_rx_hold():
    T, k, base = 4, 3, 0x20
    d1, d2 = [1, 2, 3], [4, 5]
    f1, f2 = d1 + fcs(d1), d2 + fcs(d2)
    segs = man_frame(f1, T) + [(0, 30 * T)] + man_frame(f2, T)
    m, _ = machine(cap_fw(T, k))
    setup_cap(m, base, 100)
    drv = RLine(3 + k, segs, 60)
    run(m, 60 + len(drv.lv) + 30 * T, [drv], rec=Snap)
    got = frames(m.got)
    assert [g[0] for g in got] == [[], f2]
    assert all(g[1] & ST_COK for g in got)
    assert m.cr.cap_w == len(f1) and [m.imem[base + i] for i in range(len(f1))] == f1


def test_capture_cap_len_stops_it_and_the_rest_goes_to_rx_hold():
    """cap_len-th entry: cap_armed <= 0 (14.4); later bytes go to rx_hold by
    15.5 (rx_valid, then rx_ovr as nobody reads them)."""
    T, k, base = 3, 1, 0x1F0                             # 9-bit base, wraps past word 511
    data = [0x11 * i for i in range(1, 9)]
    body = data + fcs(data)
    m, _ = machine("""
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            ldi   r0, 1
            capc  r0
            halt
    """ % (T, MANCH | CRC32 | RXEN | pair(k)))
    setup_cap(m, base, 3, fill=12)
    drv = RLine(3 + k, man_frame(body, T), 70)
    run(m, 70 + len(drv.lv) + 30 * T, [drv], rec=Snap)
    assert [m.imem[(base + i) & 0x1FF] for i in range(4)] == body[:3] + [SENTINEL]
    cr = m.cr
    assert (cr.cap_w, cr.cap_n, cr.cap_armed, cr.cap_done) == (3, 3, 0, 1)
    assert m.ser.rx_valid == 1 and m.ser.rx_hold == body[3] and m.ser.rx_ovr == 1
    assert m.ser.rx_end == 1 and m.ser.rx_cok == 1


def test_capture_queue_overflow():
    """Both threads running: the port is never free (14.1), entries wait in
    the two-entry queue; the third byte is lost (cap_ovf, disarm) and does
    not go to rx_hold; the fourth does. The queue drains once the threads
    stop."""
    T, k, base = 3, 0, 0x80
    data = [0xA1, 0xB2, 0xC3, 0xD4, 0xE5]
    body = data + fcs(data)
    m, syms = machine("""
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            ldi   r0, 1
            capc  r0
    spin:   bra   spin
    t1:     bra   t1
    """ % (T, MANCH | CRC32 | RXEN | pair(k)), t1="t1")
    setup_cap(m, base, 50)
    drv = RLine(3 + k, man_frame(body, T), 70)
    run(m, 70 + len(drv.lv) + 30 * T, [drv], rec=Snap)
    cr, s = m.cr, m.ser
    assert (cr.cap_n, cr.cap_ovf, cr.cap_armed, cr.q_count, cr.cap_w) == (3, 1, 0, 2, 0)
    assert (s.rx_valid, s.rx_hold, s.rx_ovr) == (1, body[3], 1)    # the 4th held, the 5th on lost
    # the lost third byte never reached rx_hold
    third = next(r.cycle for r in m.recs if r.cap_n == 3)
    assert at(m, third).rx_valid == 0
    m.host_run(0, False)
    m.host_run(1, False)
    run(m, 10)
    assert (cr.cap_w, cr.q_count, cr.cap_done) == (2, 0, 1)
    assert [m.imem[base + i] for i in range(3)] == body[:2] + [SENTINEL]


def _first_byte_cycle(T, k, body, c0, fw_src):
    """Reference run, capture not armed: the cycle in which the first byte
    after the sync byte completes (rx_valid rises at its end)."""
    m, _ = machine(fw_src)
    drv = RLine(3 + k, man_frame(body, T), c0)
    run(m, c0 + 200 * T, [drv], rec=Snap)
    return next(r.cycle for r in m.recs if r.rx_valid) - 1


def test_host_arm_in_the_cycle_a_byte_completes():
    """15.9 (c): the capture takes bytes in c only if no ARM lands in c; with
    one landing (a re-ARM of an armed capture, so cap_armed(c) = 1), the
    byte goes to rx_hold (15.5) and the capture starts again with the next
    byte. One cycle earlier, the capture takes it."""
    T, k, base = 3, 2, 0x60
    data = [0x5A, 0x6B, 0x7C]
    body = data + fcs(data)
    src = """
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            halt
    """ % (T, MANCH | CRC32 | RXEN | pair(k))
    cb = _first_byte_cycle(T, k, body, 70, src)
    for when, taken in ((cb, False), (cb - 1, True)):
        m, _ = machine(src)
        setup_cap(m, base, 40)
        drv = RLine(3 + k, man_frame(body, T), 70)

        def after(mm, c, when=when):
            if c in (3, when):                            # armed early, re-armed at `when`
                mm.host_cr_ctrl(ARM)
        run(m, 70 + len(drv.lv) + 30 * T, [drv], after=after, rec=Snap)
        nxt = at(m, cb + 1)
        assert at(m, cb).cap_armed == 1
        if taken:
            assert (nxt.rx_valid, nxt.cap_n, nxt.cap_trig) == (0, 1, 1)
            assert [m.imem[base + i] for i in range(len(body))] == body
        else:
            assert (nxt.rx_valid, nxt.rx_hold, nxt.cap_n, nxt.cap_armed, nxt.q_count, nxt.cap_trig) == \
                (1, body[0], 0, 1, 0, 0)
            assert [m.imem[base + i] for i in range(len(body))] == body[1:] + [SENTINEL]
            assert m.ser.rx_hold == body[0] and m.ser.rx_ovr == 0     # later bytes went to memory
        assert m.cr.cap_armed == 0 and m.ser.rx_end == 1


@pytest.mark.parametrize("action", [ARM, DISARM, ARM | DISARM])
def test_capc_arm_in_the_cycle_a_byte_completes(action):
    """The same with CAPC (14.2): an ARM in c (with or without DISARM, ARM
    wins) means the byte goes to rx_hold; a DISARM alone in c does not stop
    the capture taking it (cap_armed(c) = 1), and then disarms."""
    T, k, base = 3, 0, 0x30
    data = [0x99, 0x88]
    body = data + fcs(data)
    src = """
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            ldi   r0, 1
            capc  r0
            ldi   r0, %d
            delay 255
            delay 255
    act:    capc  r0
            halt
    """ % (T, MANCH | CRC32 | RXEN | pair(k), action)
    m0, syms = machine(src)
    run(m0, 1500)
    cc = done_at(m0, syms, "act")[0]
    cb = _first_byte_cycle(T, k, body, 100, src.replace("capc  r0\n            halt", "nop\n            halt")
                           .replace("ldi   r0, 1\n            capc  r0", "nop\n            nop"))
    c0 = 100 + cc - cb
    assert c0 > 40
    m, _ = machine(src)
    setup_cap(m, base, 40)
    drv = RLine(3 + k, man_frame(body, T), c0)
    run(m, c0 + len(drv.lv) + 30 * T, [drv], rec=Snap)
    nxt = at(m, cc + 1)
    assert at(m, cc).cap_armed == 1
    if action & ARM:
        assert (nxt.rx_valid, nxt.rx_hold, nxt.cap_n, nxt.cap_armed) == (1, body[0], 0, 1)
        assert m.cr.cap_w == len(body) - 1
    else:
        assert (nxt.rx_valid, nxt.cap_n, nxt.cap_armed, nxt.cap_trig) == (0, 1, 0, 1)
        assert m.cr.cap_w == 1 and m.ser.rx_hold == body[1]


def test_capture_of_nrzi_bytes_mode_1():
    """A byte completes in mode 1 too (15.5); end() at the SE0 disarms."""
    T, k, base = 4, 1, 0x90
    pkt = [0xC3, 0x10, 0x20, 0x30]
    syms = [J] * 4 + usb_packet_syms(pkt) + [J] * 8
    m, _ = machine(cap_fw(T, k, NRZI | STUFF | RXEN))
    setup_cap(m, base, 20)

    def drv(mm):
        i = (mm.cycle - 60) // T
        mm.ext_uio = with_pair(0xFF, k, *PN[syms[i] if 0 <= i < len(syms) else J])
    run(m, 60 + len(syms) * T + 40, [drv])
    got = frames(m.got)
    assert len(got) == 1 and got[0][0] == [] and got[0][1] & ST_END
    assert m.cr.cap_w == len(pkt) and [m.imem[base + i] for i in range(5)] == pkt + [SENTINEL]
    assert m.cr.cap_armed == 0


@pytest.mark.parametrize("miso", [0, 1])
def test_capture_of_spi_bytes_mode_3(miso):
    """15.8's MISO capture with rx_n = 7 and rxen = 1 is a completed byte;
    mode 3 has no end(), so the capture stays armed."""
    T, k, base = 2, 2, 0x50
    m, _ = machine("""
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            ldi   r0, 1
            capc  r0
            seri  0x12
            seri  0x34
            seri  0x56
            serwt
            delay 20
            halt
    """ % (T, SPI | RXEN | pair(k)), ext_ui=miso << (3 + k))
    setup_cap(m, base, 10)
    run(m, 400, rec=Snap)
    b = 0xFF if miso else 0x00
    assert [m.imem[base + i] for i in range(4)] == [b] * 3 + [SENTINEL]
    assert (m.cr.cap_w, m.cr.cap_armed) == (3, 1)
    assert not any(r.rx_valid for r in m.recs)


# ================================================================ (c) replay, group 7

def decode_tx(recs, k):
    """Manchester bits from the pair as recorded (P per half-bit, T from the
    first change), up to the first (1, 1) half pair (the tail's K)."""
    p = 2 * k
    pn = [((r.pad >> p) & 1, (r.pad >> (p + 1)) & 1) for r in recs]
    low = next(i for i, v in enumerate(pn) if v == (0, 0))   # mode 2's idle: both driven low
    t0 = next(i for i, v in enumerate(pn) if i > low and v != (0, 0))
    return pn, t0


def tx_bits(recs, k, T):
    pn, t0 = decode_tx(recs, k)
    bits, i = [], t0
    while i + 2 * T <= len(pn):
        a, b = pn[i + T // 2], pn[i + T + T // 2]
        assert a[1] == 1 - a[0] and b[1] == 1 - b[0], (i, a, b)
        if a[0] == b[0]:
            break                                         # not a Manchester bit: the tail
        bits.append(b[0])
        i += 2 * T
    return bits


def to_bytes(bits):
    return [sum(bits[8 * j + i] << i for i in range(8)) for j in range(len(bits) // 8)]


TX_FW = """
            ldi   r1, {T}
            sett  r1
            oen   uio{p}
            oen   uio{n}
            ldi   r0, {cfg}
            sercfg r0
            {lead}
            {pre}
            ldi   r0, 4
    go:     capc  r0
            serwt
            halt
    t1:     bra   t1
"""


def tx_machine(T, k, pre, entries, base=0x100, rep_len=None, cfg=MANCH | CRC32, t1=None, nops=0):
    src = TX_FW.format(T=T, p=2 * k, n=2 * k + 1, cfg=cfg | pair(k), lead="nop\n" * nops,
                       pre="\n".join("seri 0x%02X" % b for b in pre))
    m, syms = machine(src, t1=t1)
    for i, e in enumerate(entries):
        m.imem[(base + i) & 0x1FF] = e
    n = len(entries) if rep_len is None else rep_len
    m.host_rep_cfg(0x07)
    m.host_rep_buf((base & 0xFF) | (n & 0xFF) << 8 | (base >> 8 & 1) << 16 | (n >> 8 & 1) << 17)
    return m, syms


@pytest.mark.parametrize("T", [3, 2, 5])
def test_replay_feeds_the_transmitter_with_no_gap(T):
    """The preamble and SFD by SERI, then CAPC START: the replay feeds the
    frame behind them with no gap; the marked entries are in the CRC,
    unmarked ones are not, bits 15:9 are ignored."""
    k = 1
    data = [0x00, 0xFF, 0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC, 0xDE, 0xF0]
    marks = [0, 0] + [1] * 8
    junk = [0x0000, 0xFE00, 0x0200, 0x8400, 0, 0, 0xFE00, 0, 0, 0x4000]
    entries = [j & 0xFE00 | m << 8 | b for j, m, b in zip(junk, marks, data)]
    m, syms = tx_machine(T, k, PREAMBLE, entries)
    run(m, 60 + (len(PREAMBLE) + len(data) + 4 + 4) * 16 * T, rec=Snap)
    marked = [b for b, mk in zip(data, marks) if mk]
    got = to_bytes(tx_bits(m.recs, k, T))
    assert got == PREAMBLE + data + fcs(marked)
    busy = [r.cycle for r in m.recs if r.tx_state != IDLE]
    assert busy == list(range(busy[0], busy[-1] + 1))      # one frame, no gap
    cr = m.cr
    assert (cr.rep_k, cr.rep_active, cr.rep_done, cr.rep_under) == (len(data), 0, 1, 0)
    # each apply: tx_hold <= byte, tx_hold_c <= m, tx_full <= 1, rep_dt <= 1
    applies = [r.cycle for r0, r in zip(m.recs, m.recs[1:]) if r.rep_k == r0.rep_k + 1]
    assert len(applies) == len(data)
    for i, c in enumerate(applies):
        r0, r = at(m, c - 1), at(m, c)
        assert r0.tx_full == 0 and (r.tx_full, r.tx_hold, r.tx_hold_c, r.rep_dt) == (1, data[i], marks[i], 1)


def test_replay_length_0_replays_the_last_capture():
    """REP_BUF length 0: n_rep is cap_w at START (14.5). The capture is
    group 7 too: a frame received, then sent back."""
    T, k, base = 3, 0, 0x100
    data = [0x01, 0x23, 0x45, 0x67, 0x89]
    body = data + fcs(data)
    src = """
            ldi   r1, {T}
            sett  r1
            oen   uio{p}
            oen   uio{n}
            ldi   r0, {rx}
            sercfg r0
            ldi   r0, 1
            capc  r0
    wt:     serrx r2
            bne   wt
            ldi   r3, 0x80
    act:    rds   r4
            and   r4, r3
            bne   act
            ldi   r0, {tx}
            sercfg r0
            {pre}
            ldi   r0, 4
            capc  r0
            serwt
            halt
    """.format(T=T, p=2 * k, n=2 * k + 1, rx=MANCH | CRC32 | RXEN | pair(k), tx=MANCH | CRC32 | pair(k),
               pre="\n".join("seri 0x%02X" % b for b in PREAMBLE))
    m, _ = machine(src)
    setup_cap(m, base, 64)
    m.host_rep_cfg(0x07)
    m.host_rep_buf((base & 0xFF) | (1 << 16))             # length 0
    drv = RLine(3 + k, man_frame(body, T), 80)
    run(m, 80 + len(drv.lv) + (len(PREAMBLE) + len(body) + 4) * 16 * T, [drv], rec=Snap)
    tx = [r for r in m.recs if r.cycle > 80 + len(drv.lv)]
    # the frame was not marked: the FCS goes out as data, and no CRC is appended
    assert to_bytes(tx_bits(tx, k, T)) == PREAMBLE + body
    assert (m.cr.rep_k, m.cr.rep_done, m.cr.rep_under) == (len(body), 1, 0)


def _runout_cycle(recs):
    """The cycle of the tick whose rule is 15.3 rule 4 with tx_n = 7 and
    tx_full = 0: DATA during c, CRC or TAIL during c + 1."""
    return next(r0.cycle for r0, r in zip(recs, recs[1:]) if r0.tx_state == DATA and r.tx_state in (CRC, TAIL))


def test_underrun_when_the_port_is_never_free():
    """Both threads running: no fetch, so no entry ever arrives; the SERI'd
    bytes run out with the replay active: rep_under, rep_active <= 0,
    rep_done at the end of that very cycle. The frame ends as 15.3 says."""
    T, k = 3, 0
    m, syms = tx_machine(T, k, [0x55, 0xD5], [0x0101, 0x0102], t1="t1")
    run(m, 40 + 5 * 16 * T, rec=Snap)
    c = _runout_cycle(m.recs)
    assert at(m, c).rep_active == 1 and at(m, c).pf_count == 0
    assert (at(m, c + 1).rep_under, at(m, c + 1).rep_active, at(m, c + 1).rep_done) == (1, 0, 1)
    assert all(r.rep_under == 0 for r in m.recs if r.cycle <= c)
    assert m.cr.rep_k == 0 and m.ser.tx_state == IDLE
    assert to_bytes(tx_bits(m.recs, k, T)) == [0x55, 0xD5]


@pytest.mark.parametrize("action", [START, STOP])
def test_underrun_and_a_host_start_or_stop_in_the_same_cycle(action):
    """'and no START lands in c': a START wins (a fresh replay); a STOP does
    not stop the underrun being flagged."""
    T, k = 3, 0
    m0, _ = tx_machine(T, k, [0x55, 0xD5], [0x0101, 0x0102], t1="t1")
    run(m0, 40 + 5 * 16 * T, rec=Snap)
    c = _runout_cycle(m0.recs)
    m, _ = tx_machine(T, k, [0x55, 0xD5], [0x0101, 0x0102], t1="t1")

    def after(mm, cy):
        if cy == c:
            mm.host_cr_ctrl(action)
    run(m, c + 3, after=after, rec=Snap)
    r = at(m, c + 1)
    if action == START:
        assert (r.rep_under, r.rep_active, r.rep_done, r.rep_k, r.rep_f) == (0, 1, 0, 0, 0)
    else:
        assert (r.rep_under, r.rep_active, r.rep_done) == (1, 0, 1)


def test_no_apply_in_the_cycle_the_data_runs_out():
    """A head first present in the run-out cycle is not applied there
    (15.9 (c)): underrun, tx_full stays 0, rep_k stays 0. With thread 0
    running, fetches are in even cycles (14.1), so the run-out tick is moved
    to an even cycle with leading NOPs."""
    T, k = 3, 0
    for nops in range(3):
        ref, _ = tx_machine(T, k, [0xAA], [0x0155], cfg=MANCH, nops=nops)
        ref.host_rep_cfg(0)                               # no replay of group 7 in the reference
        run(ref, 40 + 3 * 16 * T, rec=Snap)
        c = _runout_cycle(ref.recs)
        if c % 2 == 0:
            break
    assert c % 2 == 0
    hit = None
    for s in range(c - 12, c):                            # a host START after the step of cycle s
        m, syms = tx_machine(T, k, [0xAA], [0x0155], cfg=MANCH, nops=nops)
        m.imem[syms["go"]] = asm("nop")[0][0]             # no CAPC START: the host starts it

        def after(mm, cy, s=s):
            if cy == s:
                mm.host_cr_ctrl(START)
        run(m, c + 4, after=after, rec=Snap)
        r = at(m, c)
        if r.pf_count >= 1 and r.rep_k == 0 and r.tx_full == 0 and r.tx_state == DATA:
            hit = m
            break
    assert hit is not None
    m = hit
    assert _runout_cycle(m.recs) == c
    nxt = at(m, c + 1)
    assert (nxt.tx_full, nxt.rep_k, nxt.rep_under, nxt.rep_active, nxt.rep_done) == (0, 0, 1, 0, 1)
    assert at(m, c - 1).pf_count == 0                     # first present in c


def test_mode_0_the_byte_waits_and_rep_dt_saturates():
    """'A replay applies whatever the mode. In mode 0 the byte waits in the
    holding register.' No timing underrun: rep_dt counts to 4095 and stays."""
    m, _ = machine("halt")
    m.imem[0x40] = 0x01AB
    m.imem[0x41] = 0x00CD
    m.host_rep_cfg(0x07)
    m.host_rep_buf(0x40 | 2 << 8)
    run(m, 3)
    m.host_cr_ctrl(START)
    run(m, 4200, rec=Snap)
    s, cr = m.ser, m.cr
    assert (s.tx_full, s.tx_hold, s.tx_hold_c) == (1, 0xAB, 1)
    assert (cr.rep_k, cr.rep_active, cr.rep_under, cr.rep_done, cr.rep_dt, cr.pf_count) == (1, 1, 0, 0, 4095, 1)
    dts = [r.rep_dt for r in m.recs]
    i = [r.rep_k for r in m.recs].index(1)                # the cycle after the apply
    assert dts[i:i + 5] == [1, 2, 3, 4, 5]
    assert dts[0] == 0                                    # START: rep_dt <= 0


ENTRIES4 = (0x0177, 0x0088, 0x0199, 0x00AA)


def _mode0_apply_cycle(src, start_at, cycles=80):
    """Mode 0, thread 0 running `src`; a host START after the step of
    `start_at`. The first apply cycle (rep_k rises at its end)."""
    m, syms = machine(src)
    for i, e in enumerate(ENTRIES4):
        m.imem[0x1C0 + i] = e
    m.host_rep_cfg(0x07)
    m.host_rep_buf(0xC0 | 4 << 8 | 1 << 16)

    def after(mm, c):
        if c == start_at:
            mm.host_cr_ctrl(START)
    run(m, cycles, after=after, rec=Snap)
    rk = [r.rep_k for r in m.recs]
    return (rk.index(1) - 1 if 1 in rk else None), m, syms


@pytest.mark.parametrize("action", [STOP, START])
def test_no_apply_when_a_host_start_or_stop_lands(action):
    src = "halt"
    ca, ref, _ = _mode0_apply_cycle(src, 5)
    assert ca is not None and at(ref, ca + 1).tx_full == 1
    m, _ = machine(src)
    for i, e in enumerate(ENTRIES4):
        m.imem[0x1C0 + i] = e
    m.host_rep_cfg(0x07)
    m.host_rep_buf(0xC0 | 4 << 8 | 1 << 16)

    def after(mm, c):
        if c == 5:
            mm.host_cr_ctrl(START)
        if c == ca:
            mm.host_cr_ctrl(action)
    run(m, ca + 20, after=after, rec=Snap)
    r0, r = at(m, ca), at(m, ca + 1)
    assert r0.rep_active == 1 and r0.pf_count >= 1 and r0.tx_full == 0
    assert (r.tx_full, r.rep_k) == (0, 0)
    if action == STOP:
        assert (r.rep_active, r.rep_done, r.rep_dt) == (0, 1, min(r0.rep_dt + 1, 4095))
        # 14.6 with no apply in ca: the head still counts (both threads halted: every cycle free)
        inflight = r0.rep_f - at(m, ca - 1).rep_f
        fetch = int(r0.rep_f < 4 and r0.pf_count + inflight < 2)
        assert r0.pf_count + inflight == 2                # the case where the apply's room mattered
        assert r.rep_f == r0.rep_f + fetch
        assert m.ser.tx_full == 0 and m.cr.rep_k == 0
    else:
        assert (r.rep_active, r.rep_done, r.rep_k, r.rep_f, r.rep_dt) == (1, 0, 0, 0, 0)
        assert m.ser.tx_full == 1 and m.ser.tx_hold == 0x77 and m.cr.rep_k == 1   # applied later


@pytest.mark.parametrize("ins,blocks", [
    ("sertx r1", True), ("sertxc r1", True), ("seri 0x5E", True), ("seric 0x5E", True),
    ("sertxt r1", True), ("sercfg r2", True), ("capc r3", True), ("capc r4", True), ("nop", False),
])
def test_no_apply_when_a_tx_instruction_sercfg_or_capc_completes(ins, blocks):
    """The head is applied iff tx_full(c) = 0, no SERCFG, SERTX, SERTXC,
    SERTXT, SERTXCT, SERI or SERIC completes in c, and no START or STOP
    lands in c. The instruction's cycle is found by search over the host
    START time."""
    src = """
            ldi   r1, 0x5E
            ldi   r2, 0
            ldi   r3, 8
            ldi   r4, 4
            setd  50
            delay 60
    hit:    %s
            halt
    """ % ins
    m0, syms = machine(src)
    run(m0, 300)
    cc = done_at(m0, syms, "hit")[0]
    found = None
    for s in range(cc - 20, cc):
        ca, _, _ = _mode0_apply_cycle(src.replace(ins, "nop"), s, cycles=cc + 20)
        if ca == cc:
            found = s
            break
    assert found is not None
    ca, m, _ = _mode0_apply_cycle(src, found, cycles=cc + 30)
    r0, r = at(m, cc), at(m, cc + 1)
    assert r0.pf_count >= 1 and r0.tx_full == 0 and r0.rep_active == 1
    if not blocks:
        assert ca == cc and (r.tx_hold, r.tx_hold_c, r.rep_k) == (0x77, 1, 1)
        return
    assert ca != cc and r.rep_k == 0
    if ins.startswith(("sert", "seri")):
        mark = int(ins.startswith(("sertxc", "seric")))
        assert (r.tx_full, r.tx_hold, r.tx_hold_c) == (1, 0x5E, mark)
        assert m.cr.rep_k == 0                            # the head waits behind it (mode 0)
    elif ins.startswith("sercfg"):
        assert r.tx_full == 0
        assert ca == cc + 1                               # applied in the next cycle
    elif ins == "capc r3":                                # STOP
        assert (r.tx_full, r.rep_active, r.rep_done) == (0, 0, 1)
    else:                                                 # START
        assert (r.tx_full, r.rep_active, r.rep_k, r.rep_f) == (0, 1, 0, 0)


# ================================================================ a 256-word tile has none of it

def test_a_256_word_tile_ignores_15_9():
    """Section 19: keyer-s0's tile. Mode 2 reads P (a frame on R is not
    received), the window at T = 3 gives a late boundary edge no cycle,
    capture group 7 records pins 28-31 (which read 0) with its trigger and
    lets the bytes reach rx_hold, and replay group 7 does not touch the
    transmitter."""
    import keyersim_n
    import keyersim_s0
    chip = keyersim_n.KeyerN(n=3, mem512=1)
    assert isinstance(chip.tiles[1], keyersim_s0.Machine) and chip.tiles[1].mem_words == 256
    assert not hasattr(keyersim_s0.Machine().ser, "rx_lr")

    T, k = 3, 1
    data = [0x10, 0x20, 0x30]
    body = data + fcs(data)
    lv = [v for v, n in man_frame(body, T) for _ in range(n)]
    lv_late = [v for v, n in man_frame(body, T, late=1) for _ in range(n)]

    def rx(levels, on_r, cap):
        m, _ = machine(RX_FW.format(T=T, cfg=MANCH | CRC32 | RXEN | pair(k), arm="ldi r0, 1\ncapc r0" if cap else ""),
                       cls=keyersim_s0.Machine)
        if cap:
            m.host_cap_cfg(0x0007)                        # group 7, trigger mask 0: triggers at once
            m.host_cap_buf(0x80 | 4 << 8)

        def drv(mm):
            i = mm.cycle - 80
            pv = levels[i] if 0 <= i < len(levels) else 0
            if on_r:
                mm.ext_ui = pv << (3 + k)
            else:
                mm.ext_uio = with_pair(0xFF, k, pv, 1 - pv)
        run(m, 80 + len(levels) + 20 * T, [drv])
        return m, frames(m.got)

    assert rx(lv, True, False)[1] == []                   # R is not the input
    m, got = rx(lv, False, True)                          # P is; group 7 does not take the bytes
    assert len(got) == 1 and got[0][0] == body and got[0][1] & ST_COK
    assert m.cr.cap_trig == 1 and m.imem[0x80] == 0x0000 and m.cr.cap_w >= 1
    late = rx(lv_late, False, False)[1]
    assert not any(f[0] == body and f[1] & ST_COK for f in late)   # 0.6.1's window at T = 3

    m, _ = machine("halt", cls=keyersim_s0.Machine)
    m.imem[0x40] = 0x01AB
    m.host_rep_cfg(0x07)
    m.host_rep_buf(0x40 | 1 << 8)
    run(m, 3)
    m.host_cr_ctrl(START)
    run(m, 20)
    assert m.ser.tx_full == 0 and m.cr.rep_done == 1 and m.cr.rep_k == 1


# ================================================================ spec-questions Q48: a SERCFG in the same cycle

def _sercfg_at(T, k, body, target_of, extra_src=""):
    """Thread 0 commits a SERCFG (the same configuration) after a delay; the
    stimulus start is shifted so that target_of(reference machine) (a cycle
    found with the SERCFG replaced by a NOP) is the SERCFG's cycle."""
    cfg = MANCH | CRC32 | RXEN | pair(k)
    src = """
            ldi   r1, %d
            sett  r1
            ldi   r0, %d
            sercfg r0
            ldi   r2, 1
            capc  r2
            delay 255
            delay 255
    hit:    sercfg r0
            halt
    """ % (T, cfg)
    m0, syms = machine(src)
    run(m0, 1200)
    cc = done_at(m0, syms, "hit")[0]
    ref, rsyms = machine(src)
    ref.imem[rsyms["hit"]] = asm("nop")[0][0]
    setup_cap(ref, 0x80, 40)
    drv = RLine(3 + k, man_frame(body, T), 100)
    run(ref, cc + len(drv.lv), [drv], rec=Snap)
    c0 = 100 + cc - target_of(ref)
    assert c0 > 40
    m, _ = machine(src)
    setup_cap(m, 0x80, 40)
    drv = RLine(3 + k, man_frame(body, T), c0)
    run(m, c0 + len(drv.lv) + 40 * T, [drv], rec=Snap)
    return m, cc


def test_q48_sercfg_in_the_cycle_a_byte_completes_the_capture_still_takes_it():
    """spec-questions Q48 (the reading chosen): a committing SERCFG overrides
    the serializer's own updates (15.2) but not 15.9 (c)'s capture: the byte
    that completes in that cycle is still taken. The receiver restarts in
    HUNT, so the rest of the frame is not received."""
    T, k = 3, 0
    data = [0x42, 0x43]
    body = data + fcs(data)
    m, cc = _sercfg_at(T, k, body, lambda r: next(x.cycle for x in r.recs if x.cap_n == 1) - 1)
    r0, r = at(m, cc), at(m, cc + 1)
    assert r0.rx_state == DATA and r0.rx_n == 7 and r0.cap_armed == 1
    assert (r.cap_n, r.cap_trig, r.rx_state, r.rx_valid) == (1, 1, 0, 0)
    assert m.imem[0x80] == body[0] and m.cr.cap_w == 1 and m.cr.cap_armed == 1


def test_q48_sercfg_in_the_cycle_of_end_still_disarms():
    T, k = 3, 1
    data = [0x42, 0x43]
    body = data + fcs(data)
    m, cc = _sercfg_at(T, k, body, lambda r: next(x.cycle for x in r.recs if x.cap_n and not x.cap_armed) - 1)
    r0, r = at(m, cc), at(m, cc + 1)
    assert r0.rx_state == DATA and r0.cap_armed == 1
    assert r.cap_armed == 0 and r.rx_end == 0 and r.rx_cok == 0    # the SERCFG wins for the serializer
    assert m.cr.cap_w == len(body)


def test_q48_sercfg_in_the_run_out_cycle_is_still_an_underrun():
    T, k = 3, 0
    for nops in range(3):
        ref, syms = tx_machine(T, k, [0x55, 0xD5], [0x0101], cfg=MANCH, t1="t1", nops=nops)
        run(ref, 40 + 4 * 16 * T, rec=Snap)
        c = _runout_cycle(ref.recs)
        if c % 2 == 0:
            break
    assert c % 2 == 0
    hit = None
    for n in range(0, 120):
        m, syms = tx_machine(T, k, [0x55, 0xD5], [0x0101], cfg=MANCH, t1="t1", nops=nops)
        w = syms["go"] + 1                                # serwt, halt -> delay n, sercfg r5 (then t1's loop)
        assert syms["t1"] == w + 2
        m.imem[w:w + 2] = asm("delay %d\nsercfg r5" % n)[0]
        m.threads[0].regs[5] = MANCH | pair(k)
        run(m, c + 4, rec=Snap)
        if done_at(m, {"x": w + 1}, "x") == [c]:
            hit = m
            break
    assert hit is not None
    r = at(hit, c + 1)
    assert (r.rep_under, r.rep_active, r.rep_done, r.tx_state) == (1, 0, 1, IDLE)
