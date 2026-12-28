"""Firmware tests on the ISS with independent protocol models.
Run: python3 -m pytest tools/test_fw.py -q
"""

import os

import pytest
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa  # noqa: E402
import keyerasm  # noqa: E402
import protomodels as pm  # noqa: E402
from keyersim import Machine  # noqa: E402
import keyerhost as kh  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")


def load_fw(name, symbols=None):
    with open(os.path.join(FW, name)) as f:
        src = f.read()
    words, syms, _ = keyerasm.assemble(src, symbols=symbols)
    assert max(words) < 256, "program too large: %d words" % (max(words) + 1)
    return keyerasm.to_list(words), syms


def run(m, cycles, models):
    for _ in range(cycles):
        for mod in models:
            mod.on_cycle(m)
        m.step()


# ---------------------------------------------------------------- UART

def test_uart_tx_bytes_and_bit_timing():
    P = 52                                  # 60 MHz / 1.15 Mbaud, a fast case
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    m = Machine()
    m.load(words)
    data = [0x55, 0x00, 0xFF, 0xA3, 0x7E]
    for b in data:
        m.host_inbox_push(0, b)
    m.host_run(0, True)
    dec = pm.UartDecoder(pin=18, period=P)
    run(m, P * 14 * len(data) + 200, [dec])
    assert dec.bytes == data
    assert dec.errors == []
    # within each byte, every edge must sit on the bit grid of its start edge
    for s0 in dec.starts:
        for e in dec.edges:
            if s0 < e < s0 + 9 * P + P // 2:
                k = (e - s0) / P
                assert abs(k - round(k)) * P <= 2, (s0, e)


def test_uart_rx_sample_point_is_centred():
    """The RX firmware's first sample must land near 1.5 bit periods after the
    start edge, even though edge detection, SETT and the slot grid each add a
    few cycles. The firmware compensates with a calibrated constant."""
    P = 100
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    m = Machine(trace=True)
    m.load(words)
    m.host_set_pc(1, syms["rx_init"])
    m.host_run(1, True)
    stim = pm.UartStimulus(ui_bit=3, period=P, data=[0x00], start=21)
    run(m, stim.done_at, [stim])
    edge = 21                                # start bit begins at this cycle
    samples = [r.cycle for r in m.trace if r.done and r.tid == 1
               and keyer_isa.disasm(r.word) == "RDC 11"]
    # RDC reads the level, i.e. the pad two cycles earlier
    for k, c in enumerate(samples[:8]):
        assert abs((c - 2) - (edge + 1.5 * P + k * P)) <= 4, (k, c - 2 - edge)


def test_uart_rx_with_baud_error():
    P = 60
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    data = [0x00, 0xFF, 0x5A, 0xA5, 0x01, 0x80]
    for err in (-0.03, 0.0, 0.03):          # 3% baud error either way
        m = Machine()
        m.load(words)
        m.host_set_pc(1, syms["rx_init"])
        m.host_run(1, True)
        stim = pm.UartStimulus(ui_bit=3, period=int(round(P * (1 + err))), data=data)
        run(m, stim.done_at + 100, [stim])
        got = []
        while True:
            b = m.host_outbox_pop(1)
            if b is None:
                break
            got.append(b)
        assert kh.uart_unmark(got) == (data, []), (err, got)   # 0xFF arrives as 0xFF 0xFF


def test_uart_rx_framing_error_is_marked():
    """A byte whose stop bit is low arrives as 0xFF 0x00 byte, a data byte
    0xFF as 0xFF 0xFF (termios PARMRK, docs/FACTS_PROTOCOLS.md OC10); the
    receiver goes on with the next byte (docs/outside_cores.md, B2)."""
    P = 60
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    data = [0x41, 0x55, 0xFF, 0x00, 0x7E]
    m = Machine()
    m.load(words)
    m.host_set_pc(1, syms["rx_init"])
    m.host_run(1, True)
    stim = pm.UartStimulus(ui_bit=3, period=P, data=data, start=20, gap=3)
    stop1 = 20 + 1 * 13 * P + 9 * P          # byte 1's stop bit: low
    stim.wave[stop1:stop1 + P] = [0] * P
    run(m, stim.done_at + 100, [stim])
    got = []
    while (b := m.host_outbox_pop(1)) is not None:
        got.append(b)
    assert got == [0x41, 0xFF, 0x00, 0x55, 0xFF, 0xFF, 0x00, 0x7E], [hex(b) for b in got]
    assert kh.uart_unmark(got) == (data, [1])


def test_uart_full_duplex_loopback():
    """T1 receives what T0 transmits (TX wired to RX externally)."""
    P = 40
    words, syms = load_fw("uart.s", {"BAUD_DIV": P})
    m = Machine()
    m.load(words)
    data = list(range(0, 256, 17))
    for b in data:
        m.host_inbox_push(0, b)
    m.host_set_pc(1, syms["rx_init"])
    m.host_run(1, True)
    m.host_run(0, True)

    class Wire:
        def on_cycle(self, mm):
            tx = (mm.pad() >> 18) & 1
            mm.ext_ui = (mm.ext_ui & ~0x08) | (tx << 3)

    run(m, P * 14 * len(data) + 500, [Wire()])
    got = []
    for _ in range(2):              # 0xFF arrives as 0xFF 0xFF: 17 bytes, one more than the outbox holds
        while m.threads[1].outbox:
            got.append(m.host_outbox_pop(1))
        run(m, 100, [Wire()])
    assert got == data + [0xFF]
    assert kh.uart_unmark(got) == (data, [])


# ---------------------------------------------------------------- SPI

class _CsAfterSck:
    """Cycles from the last SCK fall to each CS_n rise (pads 19 and 21)."""

    def __init__(self):
        self.prev, self.fall, self.delays = None, None, []

    def on_cycle(self, m):
        v = m.pad()
        if self.prev is not None:
            if (self.prev >> 19) & 1 and not (v >> 19) & 1:
                self.fall = m.cycle
            if not (self.prev >> 21) & 1 and (v >> 21) & 1 and self.fall is not None:
                self.delays.append(m.cycle - self.fall)
        self.prev = v


@pytest.mark.parametrize("H", [15, 12, 11, 10])
def test_spi_master_mode0(H):
    """At the default half period and down to the minimum the header names
    (10). At 10 and 11 the wait before CS_n rises is one slot late on every
    frame (keyerasm --check-timing reports it, BUGS 55): CS_n then rises
    off the tick grid but still a full half period after SCK fell, and
    every frame and every SCK period is as at 15."""
    words, syms = load_fw("spi_master.s", {"SPI_HALF": H})
    m = Machine()
    m.load(words)
    frames = [[0x9F], [0x03, 0x00, 0x10, 0x00, 0x00, 0x00], [0xAA, 0x55]]
    for fr in frames:
        m.host_inbox_push(0, len(fr))
        for b in fr:
            m.host_inbox_push(0, b)
    m.host_run(0, True)
    slave = pm.SpiSlaveModel(sck=19, mosi=20, csn=21, miso_ui_bit=4,
                             reply=[0xEF, 0x40, 0x18, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66])
    cs = _CsAfterSck()
    run(m, 2 * H * 8 * 12 + 2000, [slave, cs])
    assert slave.errors == []
    assert slave.frames == frames
    # on the grid CS_n rises one tick after SCK fell, give or take the slot the tick falls in
    assert len(cs.delays) == len(frames) and all(H - 1 <= d <= 2 * H + 2 for d in cs.delays), cs.delays
    if H in (10, 11):
        assert set(cs.delays) == {12}, cs.delays        # six slots: one slot past the tick
    got = []
    while m.threads[0].outbox:
        got.append(m.host_outbox_pop(0))
    total = sum(len(f) for f in frames)
    assert got == (slave.reply * 3)[:total]
    # SCK period within a byte is exactly 2 * H (edges ride the timer grid);
    # between bytes the loop overhead stretches one low phase. Never faster.
    gaps = [b - a for a, b in zip(slave.sck_edges, slave.sck_edges[1:]) if b - a < 10 * H]
    assert gaps and all(g >= 2 * H for g in gaps), gaps
    within = [g for i, g in enumerate(gaps) if i % 8 != 7]
    assert all(g <= 2 * H + 2 for g in within), within


# ---------------------------------------------------------------- I2C

def _i2c_run(cmds, stretch=0, Q=40, cycles=200000):
    words, syms = load_fw("i2c_master.s", {"I2C_Q": Q})
    m = Machine()
    m.load(words)
    host = pm.HostFeeder(0, cmds)
    m.host_run(0, True)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=0x50, stretch=stretch,
                             min_high=Q, min_low=Q)
    run(m, cycles, [host, slave])
    assert not host.pending
    out = []
    while m.threads[0].outbox:
        out.append(m.host_outbox_pop(0))
    return m, slave, out


def test_i2c_write_then_read_with_repeated_start():
    cmds = ([0x01, 0x03, 4, 0xA0, 0x10, 0x11, 0x22, 0x02]        # START, write addr+ptr(0x10)+2 data, STOP
            + [0x01, 0x03, 2, 0xA0, 0x10]                       # START, write addr+ptr
            + [0x01, 0x03, 1, 0xA1, 0x04, 2, 0x02])             # repeated START, addr|R, read 2, STOP
    m, slave, out = _i2c_run(cmds)
    assert slave.errors == []
    assert [e[0] for e in slave.events] == ["start", "stop", "start", "start", "nack", "stop"]
    assert slave.mem[0x10:0x12] == [0x11, 0x22]
    assert out == [0, 0, 0, 0x11, 0x22]        # three write statuses, then the read data


def test_i2c_nack_on_wrong_address():
    cmds = [0x01, 0x03, 2, 0x42 << 1, 0x99, 0x02]
    m, slave, out = _i2c_run(cmds)
    assert out == [1]                          # first byte (the address) NACKed
    assert [e[0] for e in slave.events] == ["start", "stop"]


def test_i2c_clock_stretching():
    cmds = ([0x01, 0x03, 3, 0xA0, 0x10, 0x5C, 0x02]               # write 0x5C at 0x10
            + [0x01, 0x03, 2, 0xA0, 0x10]                       # set pointer 0x10
            + [0x01, 0x03, 1, 0xA1, 0x04, 1, 0x02])             # repeated start, read 1
    m, slave, out = _i2c_run(cmds, stretch=600)
    assert slave.errors == []
    assert out == [0, 0, 0, 0x5C]
    assert slave.mem[0x10] == 0x5C


def test_i2c_stuck_scl_times_out():
    """A slave that never releases SCL must not hang the thread: the WRITE is
    abandoned with status 0xFF, its queued bytes drained, the lines released,
    and the following STOP (SCL still held) also reports 0xFF. The thread is
    back at the command loop afterwards (DECISIONS D-018)."""
    Q = 40
    words, syms = load_fw("i2c_master.s", {"I2C_Q": Q, "I2C_TMO_PERIOD": 40, "I2C_TMO_TICKS": 10})
    cmds = [0x01, 0x03, 3, 0xA0, 0x10, 0x5C, 0x02]
    m = Machine()
    m.load(words)
    host = pm.HostFeeder(0, cmds)
    m.host_run(0, True)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=0x50, stretch=10 ** 9, min_high=Q, min_low=Q)
    run(m, 30000, [host, slave])
    assert not host.pending
    out = []
    while m.threads[0].outbox:
        out.append(m.host_outbox_pop(0))
    assert out == [0xFF, 0xFF], out
    t = m.threads[0]
    assert t.running and t.blocked and t.pc == syms["i2c_cmd"] + 1     # waiting for the next command
    assert m.uio_oe & 0x0C == 0                                       # both lines released
    assert slave.mem[0x10] == 0xFF                                    # the write never landed


# ---------------------------------------------------------------- the clock (D-063)
# The tests above set the cycle constants directly. These load each firmware
# with only CLK_HZ set, as a board would, and measure the rate in real time.

CLKS = [50_000_000, 60_000_000]


class _Edges:
    """Cycles at which pad bit `bit` rises, and falls."""

    def __init__(self, bit):
        self.bit, self.prev, self.rises, self.falls = bit, None, [], []

    def on_cycle(self, m):
        v = (m.pad() >> self.bit) & 1
        if self.prev == 0 and v == 1:
            self.rises.append(m.cycle)
        if self.prev == 1 and v == 0:
            self.falls.append(m.cycle)
        self.prev = v


@pytest.mark.parametrize("clk", CLKS)
def test_uart_115200_at_clk_hz(clk):
    """BAUD_DIV from CLK_HZ is FACTS P2's divider; TX looped back to RX
    carries every byte, and the bit time on the wire is 1/115200 within the
    divider's rounding (0.006% at 50 MHz, 0.03% at 60 MHz)."""
    words, syms = load_fw("uart.s", {"CLK_HZ": clk})
    P = syms["BAUD_DIV"]
    assert P == {50_000_000: 434, 60_000_000: 521}[clk]
    assert abs(clk / P / 115200 - 1) < 0.0004
    m = Machine()
    m.load(words)
    data = [0x55, 0x00, 0xA3]
    for b in data:
        m.host_inbox_push(0, b)
    m.host_set_pc(1, syms["rx_init"])
    m.host_run(1, True)
    m.host_run(0, True)

    class Wire:
        def on_cycle(self, mm):
            tx = (mm.pad() >> 18) & 1
            mm.ext_ui = (mm.ext_ui & ~0x08) | (tx << 3)

    dec = pm.UartDecoder(pin=18, period=P)
    run(m, P * 11 * len(data) + 500, [Wire(), dec])
    assert dec.bytes == data and dec.errors == []
    got = []
    while m.threads[1].outbox:
        got.append(m.host_outbox_pop(1))
    assert got == data
    # 0x55: the rising edges of one byte are two bits apart, in seconds
    r = [e for e in dec.edges if dec.starts[0] < e < dec.starts[0] + 9 * P]
    bit_s = (r[-1] - r[0]) / (len(r) - 1) / clk
    assert abs(bit_s * 115200 - 1) < 0.001, bit_s


@pytest.mark.parametrize("clk", CLKS)
def test_spi_master_at_clk_hz(clk):
    """SPI_HALF from CLK_HZ and SPI_HZ (2 MHz): 13 at 50 MHz, 15 at 60; SCK
    within a byte is never faster than 2 MHz and within 4% of it."""
    words, syms = load_fw("spi_master.s", {"CLK_HZ": clk})
    H = syms["SPI_HALF"]
    assert H == {50_000_000: 13, 60_000_000: 15}[clk]
    m = Machine()
    m.load(words)
    frame = [0x03, 0x00, 0x10]
    m.host_inbox_push(0, len(frame))
    for b in frame:
        m.host_inbox_push(0, b)
    m.host_run(0, True)
    slave = pm.SpiSlaveModel(sck=19, mosi=20, csn=21, miso_ui_bit=4, reply=[0xEF, 0x40, 0x18])
    run(m, 2 * H * 8 * 4 + 500, [slave])
    assert slave.errors == [] and slave.frames == [frame]
    gaps = [b - a for a, b in zip(slave.sck_edges, slave.sck_edges[1:]) if b - a < 10 * H]
    within = [g for i, g in enumerate(gaps) if i % 8 != 7]
    f = clk / max(within)
    assert clk / min(gaps) <= 2_000_000 and f >= 0.96 * 2_000_000, (min(gaps), max(within))


@pytest.mark.parametrize("clk", CLKS)
def test_i2c_master_standard_mode_at_clk_hz(clk):
    """I2C_Q from CLK_HZ and I2C_HZ (100 kHz, FACTS P5): the SCL period is
    below 100 kHz and above 90 kHz; the stretch timeout is 25 ms."""
    words, syms = load_fw("i2c_master.s", {"CLK_HZ": clk})
    Q = syms["I2C_Q"]
    assert Q == {50_000_000: 167, 60_000_000: 200}[clk]
    assert syms["I2C_TMO_PERIOD"] * syms["I2C_TMO_TICKS"] == clk // 40      # 25 ms
    m = Machine()
    m.load(words)
    host = pm.HostFeeder(0, [0x01, 0x03, 2, 0xA0, 0x10, 0x02])
    m.host_run(0, True)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=0x50, min_high=Q, min_low=Q)
    scl = _Edges(2)
    run(m, 3 * Q * 30, [host, slave, scl])
    assert slave.errors == [] and not host.pending
    assert m.host_outbox_pop(0) == 0
    periods = [b - a for a, b in zip(scl.rises, scl.rises[1:])]
    assert len(periods) >= 17
    f = clk / min(periods)
    assert 90_000 < f <= 100_000, (f, periods)


@pytest.mark.parametrize("clk,hz,period,low_ns,high_ns", [
    (60_000_000, 400_000, 150, 1300, 600), (50_000_000, 400_000, 126, 1300, 600),
    (60_000_000, 100_000, 600, 4700, 4000), (50_000_000, 100_000, 500, 4700, 4000)])
def test_i2c_master_exact_rate_at_clk_hz(clk, hz, period, low_ns, high_ns):
    """With I2C_HZ and no I2C_Q every SCL period of a transfer, also the one
    across a byte boundary, is the smallest even number of cycles that is
    not below CLK_HZ / I2C_HZ: 400.0 kHz at 60 MHz and 396.8 kHz at 50 MHz
    in Fast-mode, 100.0 kHz at both in Standard-mode, never above I2C_HZ.
    SCL low and high are not under the mode's minimums (FACTS_PROTOCOLS
    KT27.20 to KT27.27; tools/judges/test_fwjudge_i2c_master.py judges every
    time of that table, this test only the clock)."""
    words, syms = load_fw("i2c_master.s", {"CLK_HZ": clk, "I2C_HZ": hz})
    assert syms["I2C_P"] == period and period == 2 * -(-clk // (2 * hz))
    m = Machine()
    m.load(words)
    host = pm.HostFeeder(0, [0x01, 0x03, 4, 0xA0, 0x10, 0x5A, 0xC3, 0x02])
    m.host_run(0, True)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=0x50, min_high=1, min_low=1)
    scl = _Edges(2)
    run(m, period * 60, [host, slave, scl])
    assert slave.errors == [] and not host.pending
    assert m.host_outbox_pop(0) == 0 and slave.mem[0x10:0x12] == [0x5A, 0xC3]
    rises, falls = scl.rises, scl.falls
    assert len(rises) == 36 + 1                                   # 4 bytes of 9 clocks, and the STOP's rise
    periods = [b - a for a, b in zip(rises[:36], rises[1:36])]
    assert set(periods) == {period}, periods
    assert clk / period <= hz < clk / (period - 2)
    ns = 1e9 / clk
    highs = [f - r for r, f in zip(rises[:36], falls[1:])]         # falls[0] is the START's
    lows = [r - f for f, r in zip(falls[1:], rises[1:36])]
    assert min(highs) * ns >= high_ns and min(lows) * ns >= low_ns, (min(highs), min(lows))
