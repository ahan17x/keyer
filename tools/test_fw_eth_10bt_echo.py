"""fw/eth_10bt_echo.s (stage 3b, SEMANTICS 0.12 section 15.9) on the golden
model: a 10BASE-T frame driven onto the receive input (ui3, pin 11) comes
back on the transmit pair (uio0, uio1), byte for byte behind a new
preamble, as an IEEE 802.3 receiver model sees it
(tools/protomodels_eth_10bt.py).
Run: python3 -m pytest tools/test_fw_eth_10bt_echo.py -q

The stimulus is the comparator output a 10BASE-T receive pair would give:
1 while the differential is positive, 0 otherwise, one level per cycle at
60 MHz (T = 3 cycles a half-bit). Edges are moved late by 0 or 1 cycle at
random, so that consecutive edges are 1 cycle closer or farther than
nominal: a bit-boundary edge up to one cycle late after a mid-bit edge, a
mid-bit edge up to one cycle early, which is what 15.9 b's window must
take. The link pulse interval is shortened (LP_N = 8: 8 x 250 half-bits =
100 us instead of 16 ms) except where a test says otherwise.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyerasm  # noqa: E402
from keyersim import Machine  # noqa: E402
import protomodels_eth_10bt as eth  # noqa: E402
from protomodels_eth_10bt import Eth10BTReceiver  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw", "eth_10bt_echo.s")
CLK_NS = 1e3 / 60.0
T = 3
RX_BIT = 3                      # ui3: pin 11 = 11 + k, k = 0
BUF = 64                        # the buffer's base: after the 58-word image
LEN = 448                       # words 64 .. 511
IFG_CYCLES = 192 * T            # the firmware's gap before an echo
DST = [0x02, 0x4B, 0x45, 0x59, 0x45, 0x52]
SRC = [0x02, 0x00, 0x00, 0x00, 0x00, 0x01]
ETYPE = 0x88B5


def assemble(**symbols):
    words, syms, _ = keyerasm.assemble(open(FW).read(), symbols=symbols or None)
    return keyerasm.to_list(words), syms


def rx_levels(frame, jitter=0, rng=None, pre=eth.PREAMBLE, soi=6, lead=30, trail=60):
    """Comparator levels, one per cycle: `lead` cycles idle (0), preamble,
    SFD and `frame` in Manchester at T cycles a half-bit, the start of idle
    held positive for `soi` half-bits, then idle. Every edge after the
    first is moved late by a random 0..jitter cycles."""
    halves = []
    for byte in list(pre) + list(frame):
        for i in range(8):
            b = (byte >> i) & 1
            halves += [0, 1] if b else [1, 0]      # a 1 is low then high (FACTS E2)
    halves += [1] * soi
    # start of half-bit k: k T, plus the lateness of the edge there, if any
    starts = [k * T + (rng.randint(0, jitter) if k and jitter and h != halves[k - 1] else 0)
              for k, h in enumerate(halves)]
    starts.append(len(halves) * T)
    body = []
    for k, h in enumerate(halves):
        body += [h] * (starts[k + 1] - starts[k])
    return [0] * lead + body + [0] * trail


class Bench:
    def __init__(self, lp_n=8, cap_len=LEN):
        self.words, self.syms = assemble(LP_N=lp_n)
        self.m = m = Machine()
        m.load(self.words)
        m.host_cap_cfg(0x0007)                                  # group 7
        m.host_cap_buf(BUF | ((cap_len & 0xFF) << 8) | (((cap_len >> 8) & 1) << 17))
        m.host_rep_cfg(0x07)
        m.host_rep_buf(BUF)                                     # length 0: the capture's count
        m.host_run(0, True)
        self.interval_ns = lp_n * self.syms["LP_STEP"] * T * CLK_NS
        self.rx = Eth10BTReceiver(clk_ns=CLK_NS, lp_scale=self.interval_ns / 16e6)
        self.out = []
        self.stim = []

    def send(self, levels):
        self.stim.extend(levels)

    def run(self, cycles, until=None):
        m = self.m
        for _ in range(cycles):
            v = self.stim.pop(0) if self.stim else 0
            m.ext_ui = (m.ext_ui & ~(1 << RX_BIT)) | (v << RX_BIT)
            self.rx.on_cycle(m)
            m.step()
            b = m.host_outbox_pop(0)
            if b is not None:
                self.out.append(b)
            if until and until(self):
                return

    def finish(self):
        self.rx.finish()


def a_frame(payload_len=46, seed=1, bad_fcs=False):
    rng = random.Random(seed)
    payload = [rng.randrange(256) for _ in range(payload_len)]
    f = eth.frame_bytes(DST, SRC, ETYPE, payload)
    if bad_fcs:
        f[-1] ^= 0x01
    return f


def echo(frames, jitter=1, seed=7, cycles=400000, **kw):
    b = Bench(**kw)
    rng = random.Random(seed)
    for f in frames:
        # half duplex (15.4): the next frame comes after this one's echo
        # (gap, preamble, the frame at 48 cycles a byte, tail) and a margin
        b.send(rx_levels(f, jitter=jitter, rng=rng, trail=IFG_CYCLES + (8 + len(f)) * 48 + 2000))
    b.run(cycles, until=lambda bb: len(bb.out) >= len(frames) and not bb.stim and bb.m.ser.tx_state == 0)
    b.run(2000)
    b.finish()
    return b


def test_image_size():
    words, _, _ = keyerasm.assemble(open(FW).read())
    n = (max(words) + 1) if isinstance(words, dict) else len(words)
    assert n == 58 and n <= BUF


def test_one_frame_echoed_byte_for_byte_with_jitter():
    f = a_frame()
    b = echo([f])
    assert b.out == [1]
    frames = [x for x in b.rx.frames]
    assert len(frames) == 1
    g = frames[0]
    assert g.ok, g.errors
    assert g.bytes == f and g.fcs_ok
    assert b.m.cr.rep_k == len(f)            # the capture re-armed already; the replay sent them all
    assert b.m.cr.rep_under == 0


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_frames_back_to_back(seed):
    fs = [a_frame(46 + 50 * i, seed=seed * 10 + i) for i in range(3)]
    b = echo(fs, seed=seed)
    assert b.out == [1, 1, 1]
    assert [g.bytes for g in b.rx.frames] == fs
    assert all(g.fcs_ok and g.ok for g in b.rx.frames)


def test_longest_frame_that_fits():
    f = a_frame(LEN - 18)                  # 14 header + payload + 4 FCS = LEN
    b = echo([f])
    assert b.out == [1]
    assert b.rx.frames[0].bytes == f


def test_bad_fcs_is_not_echoed():
    b = echo([a_frame(bad_fcs=True), a_frame(seed=5)])
    assert b.out == [2, 1]
    assert [g.bytes for g in b.rx.frames] == [a_frame(seed=5)]


def test_frame_longer_than_the_buffer_is_dropped():
    b = echo([a_frame(100), a_frame(seed=9)], cap_len=64)
    assert b.out == [3, 1]
    assert [g.bytes for g in b.rx.frames] == [a_frame(seed=9)]


def test_link_pulses_while_idle():
    b = Bench()
    b.run(int(b.interval_ns / CLK_NS * 4.5))
    b.finish()
    assert 4 <= len(b.rx.pulses) <= 5
    assert not b.rx.errors, b.rx.errors[:3]


def test_jitter_of_two_cycles_is_outside_the_window():
    """Two cycles of relative jitter is beyond 15.9 b: some frame among
    several fails its FCS or is not seen at all (the test shows the window
    is what makes the one-cycle case work, not slack elsewhere)."""
    fs = [a_frame(46, seed=20 + i) for i in range(4)]
    b = echo(fs, jitter=2, seed=3, cycles=200000)
    assert b.out.count(1) < len(fs)
