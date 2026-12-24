"""Firmware on crossbar v2 (SEMANTICS 18; DECISIONS D-071 stage 2 (d)), on
the Keyer-N golden model, set up by the host code through ModelTransport.
Run: python3 -m pytest tools/test_fw_xbar_v2.py -q

1. A UART passed through with one bit flipped. Tile 0 runs fw/uart.s with
   TX on uio0 (open-drain, pull-up). PASS passes pin 0 to uo3 with XOR;
   tile 1 owns uo3 and runs fw/bitflip.s, which drives uo3 high for exactly
   one data bit. LOOP feeds uo3 back to ui3, which is tile 0's RX: the chip
   receives its own altered stream with nothing wired outside. Both lines
   are decoded (protomodels.UartDecoder and, if installed, sigrok's uart).
2. I2C between two cores and a third that breaks it. Tile 0 runs
   fw/i2c_master.s, tile 1 fw/i2c_slave.s, tile 2 fw/i2c_meddle.s, the
   three sharing uio2 (SCL) and uio3 (SDA) as a wired-AND bus (16.3). Tile
   2 injects a NACK (it holds SDA low through the first address bit) or
   stretches SCL, and its capture engine records the bus.
"""

import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ad3_capture as ad3  # noqa: E402
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import keyer_isa as isa  # noqa: E402
import protomodels as pm  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")
SRC, FLIP = 0, 19                  # uio0 (firmware pin 0), uo3 (firmware pin 19)
SCL, SDA = 2, 3
run = kh.run_sync
HAVE_SIGROK = shutil.which("sigrok-cli") or os.environ.get("KEYER_REQUIRE_SIGROK")


def load(name, symbols=None):
    with open(os.path.join(FW, name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=symbols)
    return keyerasm.to_list(words), syms


@pytest.mark.parametrize("name", ["bitflip.s", "i2c_meddle.s"])
def test_new_firmware_is_small(name):
    with open(os.path.join(FW, name)) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols={"BAUD_DIV": 64})
    assert max(words) + 1 <= 32              # words 48 on are free for the capture buffer


# ---------------------------------------------------------------- 1. UART, one bit flipped

class UartBench:
    def __init__(self, period, data, frames, bit, loop=True):
        self.P, self.data = period, list(data)
        m = self.m = KeyerN(2)
        t = ModelTransport(m)
        h0, h1, h = kh.KeyerHost(t, core=0), kh.KeyerHost(t, core=1), kh.KeyerHost(t)
        uw, us = load("uart.s", {"BAUD_DIV": period, "TX": SRC})
        fw, _ = load("bitflip.s", {"BAUD_DIV": period})
        run(h0.load_program(uw))
        run(h0.pinmode(1 << SRC))                    # TX open-drain: high is the pull-up
        run(h0.set_pc(1, us["rx_init"]))             # thread 1: RX on ui3
        run(h1.load_program(fw))
        run(h.own([0x01] * 9 + [0x02]))              # OWN byte 9 = pin 19 = uo3: tile 1 alone
        assert run(h.passthru([0] * 9 + [kh.pass_byte(SRC, xor=True)]))[9] == 0xC0
        if loop:
            assert run(h.loop([kh.loop_byte(3)])) == [0x83, 0, 0, 0, 0]   # ui3 <- uo3
        run(h1.push(0, [frames, bit]))
        run(h0.push(0, self.data))
        run(h1.run(0b01))
        run(h0.run(0b11))
        self.dec_src = pm.UartDecoder(SRC, period)
        self.dec_out = pm.UartDecoder(FLIP, period)
        self.base = m.cycle
        self.src, self.out, self.b = [], [], []      # per cycle from base: pads and tile 1's uo3
        for _ in range(period * 11 * (len(self.data) + 1)):
            self.dec_src.on_cycle(m)
            self.dec_out.on_cycle(m)
            p = m.pad()
            self.src.append(p >> SRC & 1)
            self.out.append(p >> FLIP & 1)
            self.b.append(m.tiles[1].uo_out >> 3 & 1)
            m.step()


@pytest.mark.parametrize("period,frames,bit", [(64, 2, 5), (64, 0, 0), (40, 3, 7), (32, 1, 3), (66, 2, 6)])
def test_uart_passed_through_with_one_bit_flipped(period, frames, bit):
    data = [0x55, 0xA3, 0x0F, 0xC4]
    b = UartBench(period, data, frames, bit)
    want = list(data)
    want[frames] ^= 1 << bit
    # the original line and the passed-through one, decoded
    assert b.dec_src.bytes == data and not b.dec_src.errors
    assert b.dec_out.bytes == want and not b.dec_out.errors
    diff = [x ^ y for x, y in zip(b.dec_src.bytes, b.dec_out.bytes)]
    assert [bin(d).count("1") for d in diff] == [int(i == frames) for i in range(len(data))]
    # 18.2 cycle by cycle: uo3 = xs[0] XOR tile 1's bit, xs = the pad two cycles back
    for c in range(2, len(b.src)):
        assert b.out[c] == b.src[c - 2] ^ b.b[c], c
    # the flip covers exactly the bit's cycles on the passed-through line
    e = b.dec_out.starts[frames] - b.base
    lo, hi = e + (1 + bit) * period, e + (2 + bit) * period
    assert [c for c, v in enumerate(b.b) if v] == list(range(lo, hi))
    # LOOP: tile 0's own receiver (thread 1, ui3 <- uo3) got the altered stream
    assert list(b.m.tiles[0].threads[1].outbox) == want


@pytest.mark.parametrize("period,bit", [(65, 4), (33, 0), (521, 7)])
def test_uart_odd_period_flips_the_bit_within_two_cycles(period, bit):
    # fw/bitflip.s: with an odd BAUD_DIV (521 is the default at 60 MHz)
    # the window is BAUD_DIV - 1 to BAUD_DIV + 1 cycles, each end within 2
    # cycles of the bit's edge
    data = [0x96, 0x00, 0xFF]
    b = UartBench(period, data, 1, bit)
    want = list(data)
    want[1] ^= 1 << bit
    assert b.dec_src.bytes == data and b.dec_out.bytes == want
    assert not b.dec_src.errors and not b.dec_out.errors
    assert kh.uart_unmark(b.m.tiles[0].threads[1].outbox) == (want, [])   # 0xFF arrives as 0xFF 0xFF
    for c in range(2, len(b.src)):
        assert b.out[c] == b.src[c - 2] ^ b.b[c], c
    e = b.dec_out.starts[1] - b.base
    lo, hi = e + (1 + bit) * period, e + (2 + bit) * period
    on = [c for c, v in enumerate(b.b) if v]
    assert on == list(range(on[0], on[-1] + 1)) and abs(len(on) - period) <= 1
    assert abs(on[0] - lo) <= 2 and abs(on[-1] + 1 - hi) <= 2


def test_uart_without_loop_tile_0_receives_its_pad():
    # LOOP 0: ui3 is the pad again (held high here), tile 0 receives nothing
    b = UartBench(64, [0x3C, 0x81], 1, 2, loop=False)
    assert b.dec_out.bytes == [0x3C, 0x85]
    assert list(b.m.tiles[0].threads[1].outbox) == []


@pytest.mark.skipif(not HAVE_SIGROK, reason="sigrok-cli not installed")
def test_sigrok_decodes_both_uart_lines(tmp_path):
    """sigrok's own UART decoder (independent of ours) on both lines."""
    P, clk = 64, 60_000_000
    data = [0x55, 0xA3, 0x0F, 0xC4]
    b = UartBench(P, data, 2, 5)
    ns = 1e9 / clk
    edges = {}
    for ch, wave in ((0, b.src), (1, b.out)):
        ev, prev = [], None
        for c, v in enumerate(wave):
            if v != prev:
                ev.append((int(c * ns), v))
                prev = v
        edges[ch] = ev
    vcd = tmp_path / "uart.vcd"
    ad3.write_vcd(str(vcd), int(len(b.src) * ns), edges, {0: "tx", 1: "passed"})
    got = {}
    for name in ("tx", "passed"):
        res = subprocess.run(["sigrok-cli", "-i", str(vcd), "-P",
                              "uart:rx=%s:baudrate=%d" % (name, clk // P), "-A", "uart=rx-data"],
                             capture_output=True, text=True, check=True, timeout=60).stdout
        got[name] = [int(ln.split(": ", 1)[1], 16) for ln in res.splitlines() if ": " in ln]
    assert got["tx"] == data
    assert got["passed"] == [0x55, 0xA3, 0x2F, 0xC4]


# ---------------------------------------------------------------- 2. I2C, a third core breaks it

class I2cBench:
    """N = 3: master on tile 0 (I2C_Q = 40), slave on tile 1, meddler on
    tile 2 with its capture engine on group 0 (SCL bit 2, SDA bit 3),
    triggered by SDA low, words 48 to 247. mode None: tile 2's thread does
    not run (its capture engine does, 14: it needs no thread)."""

    def __init__(self, mode, after=9, cmds=(1, 3, 3, 0xA0, 0x10, 0x5C, 2), cycles=40000):
        m = self.m = KeyerN(3)
        t = ModelTransport(m)
        self.hs = hs = [kh.KeyerHost(t, core=k) for k in range(3)]
        h = kh.KeyerHost(t)
        mw, self.msyms = load("i2c_master.s", {"I2C_Q": 40})
        sw, _ = load("i2c_slave.s")
        dw, dsyms = load("i2c_meddle.s")
        self.stretch = dsyms["STRETCH"]
        run(hs[0].load_program(mw))
        run(hs[1].load_program(sw))
        run(hs[2].load_program(dw))
        assert run(h.own([1, 1, 7, 7]))[:4] == [1, 1, 7, 7]     # uio2, uio3 shared by all three
        run(hs[2].capture_config(0, 0b1100, trigger_pattern=0, trigger_mask=0b1000, base=48, length=200))
        run(hs[2].capture_arm())
        if mode is not None:                         # None: tile 2's thread stays stopped
            run(hs[2].push(0, [mode, after]))
            run(hs[2].run(0b01))
        run(hs[1].run(0b01))
        run(hs[0].push(0, list(cmds)))
        run(hs[0].run(0b01))
        self.scl, self.master_oe, self.master_pc = [], [], []
        for _ in range(cycles):
            lv = m.uio_level()
            self.scl.append(lv >> SCL & 1)
            self.master_oe.append(m.tiles[0].uio_oe >> SCL & 1)
            th = m.tiles[0].threads[0]
            self.master_pc.append(th.pc if th.blocked else None)
            m.step()
        run(hs[2].stop())                            # the capture buffer is read through the port
        run(hs[2].capture_disarm())
        self.entries = run(hs[2].capture_read())
        self.decoded, self.text = kh.decode_capture(self.entries, 0, "i2c", scl=SCL, sda=SDA)

    def master_status(self):
        return list(self.m.tiles[0].threads[0].outbox)

    def slave_pairs(self):
        return list(self.m.tiles[1].threads[0].outbox)


def _low_runs(wave):
    runs, start = [], None
    for c in range(1, len(wave)):
        if wave[c - 1] and not wave[c]:
            start = c
        elif not wave[c - 1] and wave[c] and start is not None:
            runs.append((start, c - start))
    return runs


def test_i2c_third_core_injects_a_nack():
    b = I2cBench(mode=1)
    # the master sees the NACK of its first byte (fw/i2c_master.s status k = 1)
    assert b.master_status() == [1]
    assert b.slave_pairs() == []                     # the slave never took the transfer
    # the capture: the address the bus carried (0xA0 with bit 7 held low:
    # 0x20, address 0x10, W), not acknowledged, then STOP
    tr = b.decoded["transfers"]
    assert not b.decoded["errors"]
    assert [(x[0], x[1], x[2], x[3], x[5]) for x in tr] == [("start", 0x10, 0, 1, "stop")]
    assert "0x10 W NACK" in b.text


def test_i2c_without_the_third_core_the_transfer_succeeds():
    # tile 2 only records (its thread stopped): the same transfer is ACKed
    b = I2cBench(mode=None)
    assert b.master_status() == [0] and b.slave_pairs() == [0x10, 0x5C]
    tr = b.decoded["transfers"]
    assert [(x[1], x[2], x[3], x[4]) for x in tr] == [(0x50, 0, 0, [(0x10, 0), (0x5C, 0)])]
    assert max(n for _, n in _low_runs(b.scl)) < 200


def test_i2c_third_core_stretches_scl_and_the_master_waits():
    b = I2cBench(mode=2, after=9)
    # the transfer still succeeds (no timeout, status 0) and the slave got the data
    assert b.master_status() == [0]
    assert b.slave_pairs() == [0x10, 0x5C]
    tr = b.decoded["transfers"]
    assert not b.decoded["errors"]
    assert [(x[1], x[2], x[3], x[4], x[5]) for x in tr] == [(0x50, 0, 0, [(0x10, 0), (0x5C, 0)], "stop")]
    # on the bus: one SCL low phase of at least STRETCH cycles, the others short
    runs = _low_runs(b.scl)
    long = [(s, n) for s, n in runs if n >= b.stretch]
    assert len(long) == 1 and all(n < 200 for s, n in runs if (s, n) not in long)
    s, n = long[0]
    # the master let SCL go during the stretch and waited in WT1T SCL
    released = [c for c in range(s, s + n) if b.master_oe[c] == 0]
    assert len(released) > b.stretch - 200
    wt1t = isa.encode("WT1T", pin=SCL)
    waits = {b.master_pc[c] for c in released[10:-10]}
    assert len(waits) == 1 and b.m.tiles[0].imem[waits.pop()] == wt1t
    # the capture shows the same stretch: the SCL low phase in the record
    wave = kh.expand_capture(b.entries, 0)
    cap_runs = _low_runs([(v >> SCL) & 1 for v in wave])
    assert [x for _, x in cap_runs if x >= b.stretch] == [n]
    # it follows the ninth falling edge after the START: the address byte and its ACK
    first = b.decoded["events"][0]
    assert first[0] == "start"
    falls = [c for c in range(1, len(wave)) if wave[c - 1] >> SCL & 1 and not wave[c] >> SCL & 1]
    k = [c for c in falls if c > first[1]]
    assert len(k) > 10 and k.index(next(c for c, x in cap_runs if x >= b.stretch)) == 9
