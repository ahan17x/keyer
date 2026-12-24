"""Judge of `nrf24l01_m3` (the second version of tier 2 order T4,
`nrf24l01`; TASK.md): Keyer is the microcontroller of a Nordic nRF24L01+
radio, as in the first version, but every SCK and MOSI edge comes from the
serializer's SPI master (serializer mode 3, pin set k = 2, docs/SPI_MODE3.md)
in tile 0's 512 words. CSN and CE are firmware pins; MISO and IRQ come from
the radio.

The judge plays the radio: `RadioPins` is the first version's pin-level
nRF24L01+ SPI slave (STATUS on MISO during every command byte, register
bytes LSByte first, a CE pulse starts a transmission, IRQ active low) with
its register file at the reset values (facts KT4.*), now with the radio's
real MISO delays at Keyer's pad: each new bit Tcd (55 ns) plus the pad round
trip (about 10 ns, KT4m3.1) after SCK falls, the first one Tcsd (38 ns) plus
10 ns after CSN falls. The recording is decoded by sigrok's `spi` decoder and
the stacked `nrf24l01` decoder at the pinned commit; what the stacked decoder
reads must equal the expected command sequence, with no warning.

Besides the first version's checks it checks, from the golden model's state
during the run (`SerTap`, through the rig), that the serializer made every
SCK and MOSI edge inside a frame in mode 3, k = 2, SPI mode 0, MSB first,
with its transmitter busy; it measures the SCK reached at 60 and 50 MHz
(written to sck.json beside this file, or to KEYER_SCK_JSON), and it checks
the SPI timing at the radio's limits (KT4.1, KT4.6).

MISO in the decode runs is recorded from the radio model itself
(`RadioPins.miso_edges`), not from the rig's pad trace: proto_judge.Rig
writes a model's input change into its trace one cycle after the chip sees
it, so at the tightest legal SCK (the bit valid exactly at SCK's rise)
sigrok would read the previous bit from the trace. rtl_case keeps the rig's
own recording (its SCK is 250 kHz).

Pins (the catalogue's bench set, F-007): SCK uio4 (pin 4), MOSI uio5 (5),
MISO ui5 (13): the serializer's pin set 2; CSN uo5 (21), CE uo7 (23), IRQ
ui4 (12).
"""

import collections
import json
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "nrf24l01_m3.s"
MAX_WORDS = 512                 # tile 0 (SPI_MODE3.md 1)
CSN, SCK, MOSI, CE, MISO, IRQ = 21, 4, 5, 23, 13, 12
PINS = {"csn": CSN, "sck": SCK, "mosi": MOSI, "ce": CE, "miso": MISO, "irq": IRQ}
STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=csn:cpol=0:cpha=0:bitorder=msb-first"
         ":wordsize=8:cs_polarity=active-low", "nrf24l01:chip=nrf24l01"]

# The serializer configuration TASK.md asks for: mode 3, cpol 0, cpha 0, MSB
# first, pin set k = 2 (SPI_MODE3.md 2); rxen (bit 4) is free.
SER_CFG_MASK, SER_CFG_WANT = 0xEF, 2 << 6 | 1 << 5 | 3

# The sheet's wire rules (TASK.md), in ns.
SCK_MAX_HZ = 10_000_000         # KT4.1: Fsck 0 to 10 MHz
TCH_NS = TCL_NS = 40            # KT4.6: SCK high and low time
TDC_NS = TDH_NS = 2             # KT4.6: MOSI setup and hold around SCK's rise
TCCH_NS = 2                     # KT4.6: SCK to CSN hold
TCWH_NS = 50                    # KT4.6: CSN inactive time
TCSD_NS, TCD_NS, TCDZ_NS = 38, 55, 38   # KT4.6: the radio's MISO delays (max)
PAD_NS = 10                     # KT4m3.1: Keyer's pad round trip, an estimate
MISO_NS = TCD_NS + PAD_NS       # SCK fall to the new MISO bit at Keyer's pad: 65 ns
LEAD_NS = TCSD_NS + PAD_NS      # CSN fall to the first MISO bit at Keyer's pad: 48 ns
THCE_NS = 10_000                # KT4.8: minimum CE high
TPECE2CSN_NS = 4_000            # KT4.8: CE rise to CSN low
# The judge's radio: IRQ falls this long after CE rises (KT4.21, a model
# choice; KT4.8 gives Tstby2a 130 us before the air time).
TX_DS_NS, MAX_RT_NS = 250_000, 1_000_000
SCK_SLOW = 250_000              # -D SCK_HZ for rtl_case and the bench (AD3 at 1 MS/s)

OP_TX, OP_WR, OP_RD = 0x01, 0x02, 0x03

# The decoder's register table (nrf24l01/pd.py at 71f4514): name, size.
REGS = {
    0x00: ('CONFIG', 1), 0x01: ('EN_AA', 1), 0x02: ('EN_RXADDR', 1), 0x03: ('SETUP_AW', 1),
    0x04: ('SETUP_RETR', 1), 0x05: ('RF_CH', 1), 0x06: ('RF_SETUP', 1), 0x07: ('STATUS', 1),
    0x08: ('OBSERVE_TX', 1), 0x09: ('RPD', 1), 0x0a: ('RX_ADDR_P0', 5), 0x0b: ('RX_ADDR_P1', 5),
    0x0c: ('RX_ADDR_P2', 1), 0x0d: ('RX_ADDR_P3', 1), 0x0e: ('RX_ADDR_P4', 1),
    0x0f: ('RX_ADDR_P5', 1), 0x10: ('TX_ADDR', 5), 0x11: ('RX_PW_P0', 1), 0x12: ('RX_PW_P1', 1),
    0x13: ('RX_PW_P2', 1), 0x14: ('RX_PW_P3', 1), 0x15: ('RX_PW_P4', 1), 0x16: ('RX_PW_P5', 1),
    0x17: ('FIFO_STATUS', 1), 0x1c: ('DYNPD', 1), 0x1d: ('FEATURE', 1),
}
# Reset values, LSByte first (KT4.13, Table 28).
RESET = {
    0x00: [0x08], 0x01: [0x3F], 0x02: [0x03], 0x03: [0x03], 0x04: [0x03], 0x05: [0x02],
    0x06: [0x0E], 0x08: [0x00], 0x09: [0x00], 0x0a: [0xE7] * 5, 0x0b: [0xC2] * 5,
    0x0c: [0xC3], 0x0d: [0xC4], 0x0e: [0xC5], 0x0f: [0xC6], 0x10: [0xE7] * 5,
    0x11: [0], 0x12: [0], 0x13: [0], 0x14: [0], 0x15: [0], 0x16: [0], 0x1c: [0], 0x1d: [0],
}


def cyc(ns, clk_hz):
    """The fewest whole cycles that last at least `ns`."""
    return max(1, -(-int(ns) * int(clk_hz) // 1_000_000_000))


def min_t(clk_hz):
    """The smallest serializer period T (cycles per SCK half period) that
    meets the sheet's rules at clk_hz: SCK low >= 65 ns (MISO), high and low
    >= 40 ns, SCK <= 10 MHz."""
    t = max(cyc(MISO_NS, clk_hz), cyc(TCH_NS, clk_hz))
    while clk_hz / (2 * t) > SCK_MAX_HZ:
        t += 1
    return t


# ---------------------------------------------------------------- the radio

class Radio:
    """The nRF24L01+ register file, TX FIFO and interrupt flags, at the level
    of SPI commands (KT4.2 to KT4.13). The pin model and the expected
    sequence both use it."""

    def __init__(self):
        self.reg = {a: list(v) for a, v in RESET.items()}
        self.fifo = []
        self.flags = 0                      # STATUS bits 6:4
        self.plos = 0

    def status(self):
        return self.flags | 0x0E | (1 if len(self.fifo) >= 3 else 0)   # RX_P_NO 111: RX FIFO empty

    def irq(self):
        """IRQ is active (low) while an unmasked flag is set (KT4.10)."""
        return bool(self.flags & ~self.reg[0][0] & 0x70)

    def read(self, a):
        if a == 0x07:
            return [self.status()]
        if a == 0x17:
            return [0x01 | (0x10 if not self.fifo else 0) | (0x20 if len(self.fifo) >= 3 else 0)]
        return list(self.reg.get(a, [0]))

    def data_out(self, cmd):
        """MISO bytes after the STATUS byte for command `cmd`."""
        if cmd & 0xE0 == 0x00:
            return self.read(cmd & 0x1F)
        return []

    def end(self, cmd, data):
        """The effect of a command when CSN rises."""
        if cmd & 0xE0 == 0x20 and data:
            a = cmd & 0x1F
            if a == 0x07:
                self.flags &= ~(data[0] & 0x70)
            elif a in (0x08, 0x09, 0x17):
                pass                        # read only
            elif a in self.reg:
                r = self.reg[a]
                for i, b in enumerate(data[:len(r)]):
                    r[i] = b                # unwritten MSBytes stay (KT4.4)
                if a == 0x05:
                    self.plos = 0
                    self.reg[0x08][0] &= 0x0F
        elif cmd == 0xA0 and data:
            if len(self.fifo) < 3:
                self.fifo.append(list(data))
        elif cmd == 0xE1:
            self.fifo = []

    def can_tx(self):
        cfg = self.reg[0][0]
        return bool(self.fifo) and (cfg & 0x03) == 0x02 and not (self.flags & 0x10)

    def finish_tx(self, ack):
        if ack:
            self.fifo.pop(0)
            self.flags |= 0x20
            self.reg[0x08][0] = self.plos << 4
        else:
            self.flags |= 0x10              # the payload stays (KT4.11)
            self.plos = min(15, self.plos + 1)
            self.reg[0x08][0] = (self.plos << 4) | (self.reg[0x04][0] & 0x0F)


class RadioPins:
    """The judge's nRF24L01+ on the pins, a Rig model: SPI mode 0 slave with
    STATUS shifted out during the command byte; the first MISO bit on
    Keyer's pad Tcsd + 10 ns after CSN falls, each next one Tcd + 10 ns after
    SCK falls (whole cycles, rounded up); MISO 0 Tcdz + 10 ns after CSN
    rises. A CE pulse of 10 us starts one transmission; IRQ falls on TX_DS
    or MAX_RT. `outcomes` says per transmission whether the ACK comes. The
    radio ignores the bus until CSN first falls (KT4.2; CSN is 0 at reset).
    It logs every transaction in `log`, every fault in `faults`, and every
    MISO change in `miso_edges` at the cycle the chip sees it."""

    def __init__(self, clk_hz, outcomes=()):
        c = lambda ns: cyc(ns, clk_hz)     # noqa: E731
        self.d_csd, self.d_cd, self.d_cdz = c(LEAD_NS), c(MISO_NS), c(TCDZ_NS + PAD_NS)
        self.d_hce = c(THCE_NS)
        self.d_ok, self.d_rt = c(TX_DS_NS), c(MAX_RT_NS)
        self.radio = Radio()
        self.outcomes = collections.deque(outcomes)
        self.log, self.faults = [], []
        self.started = False
        self.pending = []                   # (cycle, pin, level)
        self.sel = False
        self.seen_fall = False
        self.tx_at = None
        self.ce_rise = None
        self.miso_edges = [(0, 0)]

    def _sched(self, at, pin, v):
        self.pending.append((at, pin, v))

    def _set(self, rig, pin, v):
        rig.set_ext(pin, v)
        if pin == MISO and v != self.miso_edges[-1][1]:
            self.miso_edges.append((rig.cycle, v))

    def __call__(self, rig):
        c = rig.cycle
        if not self.started:
            self.started = True
            rig.set_ext(IRQ, 1)
            rig.set_ext(MISO, 0)
            self.prev = (rig.level(CSN), rig.level(SCK), rig.level(CE))
            self.irq_level = 1
        if self.pending:
            keep = []
            for at, pin, v in self.pending:
                if at <= c:
                    self._set(rig, pin, v)
                else:
                    keep.append((at, pin, v))
            self.pending = keep
        csn, sck, ce = rig.level(CSN), rig.level(SCK), rig.level(CE)
        pcsn, psck, pce = self.prev
        self.prev = (csn, sck, ce)
        r = self.radio
        if csn != pcsn:
            if csn == 0:
                self.sel = self.seen_fall = True
                if sck:
                    self.faults.append("cycle %d: SCK high when CSN fell" % c)
                self.bits, self.cur, self.cmd, self.mosi = 0, 0, None, []
                self.out = [r.status()]
                self._sched(c + self.d_csd, MISO, self.out[0] >> 7)
            else:
                if self.sel:
                    if self.bits % 8:
                        self.faults.append("cycle %d: CSN rose after %d bits, not whole bytes" % (c, self.bits))
                    if self.cmd is not None:
                        r.end(self.cmd, self.mosi)
                        self.log.append((self.cmd, list(self.mosi), list(self.out[:1 + len(self.mosi)])))
                self.sel = False
                self._sched(c + self.d_cdz, MISO, 0)
        elif self.sel and sck != psck:
            if sck:
                self.cur = (self.cur << 1) | rig.level(MOSI)
                self.bits += 1
                if self.bits % 8 == 0:
                    if self.cmd is None:
                        self.cmd = self.cur
                        self.out += r.data_out(self.cmd)
                    else:
                        self.mosi.append(self.cur)
                    self.cur = 0
            else:
                i = self.bits                 # the next bit to shift out
                byte = self.out[i // 8] if i // 8 < len(self.out) else 0
                self._sched(c + self.d_cd, MISO, (byte >> (7 - i % 8)) & 1)
        elif self.seen_fall and not self.sel and sck != psck:
            self.faults.append("cycle %d: SCK moved while CSN was high" % c)
        # CE high for d_hce cycles (seen before this cycle's change) starts one
        # transmission
        if (self.ce_rise is not None and self.tx_at is None and c - self.ce_rise >= self.d_hce
                and r.can_tx()):
            ack = self.outcomes.popleft() if self.outcomes else True
            self.tx_at = (self.ce_rise + (self.d_ok if ack else self.d_rt), ack)
        if ce != pce:
            self.ce_rise = c if ce else None
        if self.tx_at is not None and c >= self.tx_at[0]:
            r.finish_tx(self.tx_at[1])
            self.tx_at = None
        lv = 0 if r.irq() else 1
        if lv != self.irq_level:
            self.irq_level = lv
            rig.set_ext(IRQ, lv)


class SerTap:
    """A Rig model that reads the golden model's serializer during the run
    (rig.m.ser): `state` [(cycle, cfg, busy)] on change, the configuration
    and SERST bit 1 (transmitter busy) after cycle - 1, that is with the pads
    of `cycle`; `writes` {cycle: {(pin, level)}}, the serializer's own
    writes to SCK and MOSI, by the cycle from which the pads show them (it
    wraps the machine's serializer pin write, which it does not change)."""

    def __init__(self):
        self.m = None
        self.state = []
        self.writes = collections.defaultdict(set)

    def __call__(self, rig):
        m = rig.m
        if self.m is not m:
            self.m = m
            orig = m._ser_write          # keyersim.Machine: the engine's pin write (15.1)

            def tap(p, v, e, _orig=orig, _m=m, _w=self.writes):
                if p in (SCK, MOSI):
                    _w[_m.cycle + 1].add((p, 1 if v else 0))
                _orig(p, v, e)
            m._ser_write = tap
        s = m.ser
        st = (s.cfg, (s.status() >> 1) & 1)
        if not self.state or self.state[-1][1:] != st:
            self.state.append((rig.cycle,) + st)


# ---------------------------------------------------------------- host side

def inbox_bytes(ops):
    out = []
    for op in ops:
        if op[0] == OP_TX:
            out += [OP_TX, len(op[1])] + list(op[1])
        elif op[0] == OP_WR:
            out += [OP_WR, op[1], len(op[2])] + list(op[2])
        else:
            out += [OP_RD, op[1], op[2]]
    return out


def _esc(b):
    ch = chr(b)
    return ch if ch.isprintable() else '\\x{:02X}'.format(b)


def _xfer(r, mosi, anns):
    """One transaction on the radio model `r`: appends what the stacked
    decoder shows to `anns`; returns the MISO bytes."""
    cmd = mosi[0]
    miso = [r.status()] + r.data_out(cmd)
    miso = (miso + [0] * len(mosi))[:len(mosi)]
    st = 'Reg STATUS = "%02X"' % miso[0]
    if cmd & 0xE0 == 0x20:
        name = REGS[cmd & 0x1F][0]
        anns.append(("Commands", 'Cmd W_REGISTER: %s = "%s"'
                     % (name, "".join("%02X" % b for b in reversed(mosi[1:])))))
        anns.append(("Responses", st))
    elif cmd & 0xE0 == 0x00:
        name = REGS[cmd & 0x1F][0]
        anns.append(("Commands", 'Cmd R_REGISTER "%s"' % name))
        anns.append(("Responses", st))
        anns.append(("Responses", 'Reg %s = "%s"'
                     % (name, "".join("%02X" % b for b in reversed(miso[1:])))))
    else:
        anns.append(("Commands", "Cmd " + {0xA0: "W_TX_PAYLOAD", 0xFF: "NOP", 0xE1: "FLUSH_TX"}[cmd]))
        anns.append(("Responses", st))
        if cmd == 0xA0:
            anns.append(("Commands", 'TX payload = "%s"' % "".join(_esc(b) for b in mosi[1:])))
    r.end(cmd, mosi[1:])
    return miso


def expect(ops, outcomes):
    """What a correct firmware puts on the wire, as the stacked decoder reads
    it: (annotations [(row, text)], outbox bytes, transactions [mosi bytes]),
    from the radio model at the level of commands."""
    r = Radio()
    oc = collections.deque(outcomes)
    anns, outbox, trans = [], [], []

    def xfer(mosi):
        trans.append(list(mosi))
        return _xfer(r, mosi, anns)

    for op in ops:
        if op[0] == OP_WR:
            xfer([0x20 | op[1]] + list(op[2]))
        elif op[0] == OP_RD:
            outbox += xfer([op[1]] + [0xFF] * op[2])[1:]
        else:
            xfer([0xA0] + list(op[1]))
            assert r.can_tx()
            r.finish_tx(oc.popleft() if oc else True)
            s = xfer([0xFF])[0]
            xfer([0x27, s & 0x70])
            if s & 0x10:
                xfer([0xE1])
            outbox.append(s)
    return anns, outbox, trans


def expect_trans(trans):
    """The stacked decoder's annotations for a fixed list of transactions."""
    r, anns = Radio(), []
    for t in trans:
        _xfer(r, t, anns)
    return anns


def budget(ops, clk_hz):
    """Cycles the judge allows: 50 us per SPI byte, 10 us per transaction,
    the radio's delay plus 100 us per transmission, plus 1 ms."""
    _, _, trans = expect(ops, [])
    ns = 1_000_000 + sum(50_000 * len(t) + 10_000 for t in trans)
    ns += sum(MAX_RT_NS + 100_000 for op in ops if op[0] == OP_TX)
    return int(ns * clk_hz // 1_000_000_000)


def messages():
    """The decode test's host requests (fixed seed) and the radio's answers
    (ACK or not) to its transmissions: the first version's."""
    rng = random.Random(24)
    addr = [rng.randrange(256) for _ in range(5)]
    ops = [(OP_WR, 0x00, [0x0E]),                                  # PWR_UP, CRC 2 bytes, PTX
           (OP_WR, 0x04, [rng.randrange(256)]),                    # SETUP_RETR
           (OP_WR, 0x05, [rng.randrange(126)]),                    # RF_CH
           (OP_WR, 0x10, addr), (OP_WR, 0x0a, addr),
           (OP_RD, 0x00, 1), (OP_RD, 0x10, 5), (OP_RD, 0x0b, 5)]
    for n in (1, 32, rng.randrange(2, 9), rng.randrange(9, 32)):
        ops.append((OP_TX, [rng.randrange(256) for _ in range(n)]))
    ops += [(OP_RD, 0x08, 1), (OP_RD, 0x17, 1),
            (OP_TX, list(b"Keyer \"nRF\"\\")), (OP_RD, 0x07, 1), (OP_RD, 0x05, 1)]
    outcomes = [True, False, True, False, True]
    return ops, outcomes


# ---------------------------------------------------------------- runs

def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware %s is not written yet" % (p, FW))
    return p


def run_fw(clk_hz, path=None, ops=None, outcomes=None, symbols=None):
    """(rig, radio model, serializer tap) of one firmware run: the host
    requests queued at once, run until the outbox holds every expected byte
    and the inbox is drained (at most budget()), then 100 us more."""
    if ops is None:
        ops, outcomes = messages()
    rig = pj.Rig(fw_file(path), clk_hz, symbols, max_words=MAX_WORDS)
    tap = rig.add(SerTap())
    model = rig.add(RadioPins(clk_hz, outcomes or ()))
    _, outbox, _ = expect(ops, outcomes or ())
    rig.send(inbox_bytes(ops))
    n = len(outbox)
    rig.run(until=lambda r: len(r.out[0]) >= n and not r.pending(), limit=budget(ops, clk_hz))
    rig.run(cycles=rig.cycles(100_000))
    return rig, model, tap


_RUNS = {}


def default_run(clk_hz):
    """run_fw(clk_hz) on the decode test's messages, once per clock."""
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run_fw(clk_hz)
    return _RUNS[clk_hz]


class FakeRig:
    """The judge's own master (`ideal_master`) against the radio model, with
    the Rig interface the checks read."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.drv = {CSN: 1, SCK: 0, MOSI: 0, CE: 0}
        self.ext = {MISO: 0, IRQ: 0}
        self.out = {0: [], 1: []}
        self.models = []
        self.trace = [(0, self._pad())]
        self.m = self

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles
    edges = pj.Rig.edges
    vcd = pj.Rig.vcd

    def _pad(self):
        p = 0
        for d in (self.drv, self.ext):
            for k, v in d.items():
                p |= v << k
        return p

    def level(self, pin):
        return self.drv[pin] if pin in self.drv else self.ext.get(pin, 0)

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0

    def run_master(self, gen, limit):
        wait, cond = 0, None
        while self.cycle < limit:
            for mod in self.models:
                mod(self)
            if cond is not None:
                if cond():
                    cond = None
            elif wait > 0:
                wait -= 1
            if cond is None and wait == 0:
                try:
                    w = next(gen)
                except StopIteration:
                    return True
                if callable(w):
                    cond = w
                else:
                    wait = max(1, int(w))
            self.cycle += 1
            p = self._pad()
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle, p))
        return False


def limits(clk_hz):
    """The sheet's limits in cycles at clk_hz: SCK low (MISO rule) and high,
    CSN lead (Tcsd + 10 ns), lag (Tcch), CSN high (Tcwh), MOSI setup (Tdc),
    the shortest CE pulse."""
    low = cyc(MISO_NS, clk_hz)
    high = cyc(TCH_NS, clk_hz)
    while clk_hz / (low + high) > SCK_MAX_HZ:
        high += 1
    return dict(low=low, high=high, lead=cyc(LEAD_NS, clk_hz), lag=cyc(TCCH_NS, clk_hz),
                csn_high=cyc(TCWH_NS, clk_hz), setup=cyc(TDC_NS, clk_hz), gap=0,
                ce=cyc(THCE_NS, clk_hz))


def ideal_master(rig, ops, low, high, lead, lag, csn_high, setup=0, gap=0, ce=None):
    """A correct master, in Python: the sheet's sequence, every time in
    cycles. SCK low `low` and high `high`; CSN fall to the first rise
    `lead`, last fall to CSN rise `lag`, CSN high `csn_high`; MOSI set at
    SCK's fall, or `setup` cycles before its rise; `gap` more SCK low time
    between bytes; a CE pulse of `ce`. MISO is read when SCK's rise is on
    the pad."""
    assert high >= 2
    ce = ce or rig.cycles(15_000)
    d = rig.drv

    def xfer(bs, rx):
        d[CSN] = 0
        first = True
        for k, b in enumerate(bs):
            v = 0
            for i in range(7, -1, -1):
                lo = lead if first else low + (gap if k and i == 7 else 0)
                first = False
                if setup:
                    yield lo - setup
                    d[MOSI] = (b >> i) & 1
                    yield setup
                else:
                    d[MOSI] = (b >> i) & 1
                    yield lo
                d[SCK] = 1
                yield 1
                v = (v << 1) | rig.level(MISO)
                yield high - 1
                d[SCK] = 0
            rx.append(v)
        yield lag
        d[CSN] = 1
        yield csn_high

    for op in ops:
        rx = []
        if op[0] == OP_WR:
            yield from xfer([0x20 | op[1]] + list(op[2]), rx)
        elif op[0] == OP_RD:
            yield from xfer([op[1]] + [0xFF] * op[2], rx)
            rig.out[0].extend(rx[1:])
        else:
            yield from xfer([0xA0] + list(op[1]), rx)
            d[CE] = 1
            yield ce
            d[CE] = 0
            yield (lambda: rig.level(IRQ) == 0)
            yield lead
            rx = []
            yield from xfer([0xFF], rx)
            s = rx[0]
            yield from xfer([0x27, s & 0x70], [])
            if s & 0x10:
                yield from xfer([0xE1], [])
            rig.out[0].append(s)
    yield lead


def run_model(clk_hz, ops=None, outcomes=None, **lim):
    if ops is None:
        ops, outcomes = messages()
    rig = FakeRig(clk_hz)
    model = RadioPins(clk_hz, outcomes or ())
    rig.models.append(model)
    assert rig.run_master(ideal_master(rig, ops, **dict(limits(clk_hz), **lim)),
                          3 * budget(ops, clk_hz)), "the judge's master did not finish"
    return rig, model


# ---------------------------------------------------------------- checks

_LINE = re.compile(r'^\{"ph": "([BE])", "ts": ([-0-9.]+), "pid": "([^"]*)", "tid": "([^"]*)", '
                   r'"name": "(.*)"\},?$')


def sigrok(vcd, stack=STACK, timeout=600):
    """pj.decode, with sigrok-cli's JSON trace read line by line: sigrok-cli
    0.7.2 does not escape the double quotes that nrf24l01's annotations
    carry (Reg STATUS = "0E"), FB-010. Same result type: [pj.Ann]."""
    env = dict(os.environ, SIGROKDECODE_DIR=pj.DECODERS)
    cmd = ["sigrok-cli", "-i", str(vcd), "-P", ",".join(stack), "--protocol-decoder-jsontrace"]
    p = subprocess.run(cmd, capture_output=True, env=env, timeout=timeout)
    err = p.stderr.decode("utf-8", "replace").strip()
    if p.returncode != 0 or err:
        raise pj.SigrokError("%s\nexit %d\n%s" % (" ".join(cmd), p.returncode, err[-3000:]))
    open_, out = {}, []
    for line in p.stdout.decode("utf-8", "surrogateescape").splitlines():
        m = _LINE.match(line.strip())
        if not m:
            continue
        ph, ts, pid, tid, name = m.groups()
        k = (pid, tid)
        if ph == "B":
            open_.setdefault(k, []).append((float(ts), name))
        elif open_.get(k):
            t0, n0 = open_[k].pop(0)
            out.append(pj.Ann(t0 * 1000.0, float(ts) * 1000.0, pid, tid, n0))
    out.sort(key=lambda a: (a.start, a.pd, a.row))
    return out


def decoded(vcd):
    """(annotations [(row, text)] of nrf24l01's Commands and Responses rows,
    problems): every annotation in a warning row of either layer (spi's
    Other, nrf24l01's Warnings) is a problem."""
    anns = sigrok(vcd)
    problems = [a for a in anns if "arning" in a.row or a.row == "Other"]
    got = [(a.row, a.text) for a in anns if a.pd.startswith("nrf24l01")
           and a.row in ("Commands", "Responses")]
    return got, problems


def first_diff(got, want, what="annotation", who="sigrok read"):
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            return "%s %d: %s %r, expected %r (before it: %r)" % (
                what, i, who, g, w, want[max(0, i - 3):i])
    return "%s %d %ss, expected %d; the first missing or extra: %r" % (
        who, len(got), what, len(want), (got[len(want):] or want[len(got):])[:3])


def miso_shift_problems(rig, model):
    """The radio model's own MISO record (what the chip saw, KT4m3.2) is the
    rig's pad trace of MISO one cycle earlier, change for change."""
    got = rig.edges(MISO)[1:]
    want = [(c + 1, v) for c, v in model.miso_edges[1:]]
    if got == want:
        return None
    i = next((k for k, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
    return "MISO: the rig's trace has %r, the radio model %r (shifted one cycle), change %d" % (
        got[i:i + 2], want[i:i + 2], i)


def check_decode(rig, vcd_path, want, edges=None):
    got, problems = decoded(rig.vcd(vcd_path, PINS, edges=edges))
    assert not problems, "warning annotations: %s" % [(p.pd, p.row, p.text) for p in problems[:5]]
    assert got == want, first_diff(got, want)


def spi_parse(sig):
    """The transactions on the wire, as the radio sees them in mode 0:
    [dict(fall, rise, rises, falls, mosi, miso)], from the edge lists."""
    times = sorted({c for e in sig.values() for c, _ in e})
    ptr = {k: 0 for k in sig}
    lv = {k: sig[k][0][1] for k in sig}
    out, cur = [], None
    prev = dict(lv)
    for t in times:
        for k, e in sig.items():
            while ptr[k] < len(e) and e[ptr[k]][0] <= t:
                lv[k] = e[ptr[k]][1]
                ptr[k] += 1
        if lv["csn"] != prev["csn"]:
            if lv["csn"] == 0:
                cur = dict(fall=t, rise=None, rises=[], falls=[], bits=[], mbits=[])
            elif cur is not None:
                cur["rise"] = t
                out.append(cur)
                cur = None
        if cur is not None and lv["sck"] != prev["sck"]:
            if lv["sck"]:
                cur["rises"].append(t)
                cur["bits"].append(lv["mosi"])
                cur["mbits"].append(lv["miso"])
            else:
                cur["falls"].append(t)
        prev = dict(lv)
    for x in out:
        x["mosi"] = [int("".join(map(str, x["bits"][i:i + 8])), 2) for i in range(0, len(x["bits"]) - 7, 8)]
        x["miso"] = [int("".join(map(str, x["mbits"][i:i + 8])), 2) for i in range(0, len(x["mbits"]) - 7, 8)]
    return out


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def first_csn_fall(sig):
    return next((c for c, v in sig["csn"][1:] if v == 0), None)


def timing_problems(sig, clk_hz):
    """The sheet's wire rules that the decoder does not check (TASK.md
    "Timing"), measured on the edges in cycles, from the first CSN fall on.
    `sig` is {name: edges}."""
    ns = lambda c: c * 1e9 / clk_hz      # noqa: E731
    bad = []
    start = first_csn_fall(sig)
    if start is None:
        return ["CSN never fell"]
    tr = spi_parse(sig)
    csn, sck, mosi, ce = sig["csn"], sig["sck"], sig["mosi"], sig["ce"]
    # SCK moves only inside a transaction, and is low at every CSN edge
    inside = set()
    for x in tr:
        inside.update(x["rises"])
        inside.update(x["falls"])
    for c, v in sck[1:]:
        if c >= start and c not in inside:
            bad.append("SCK edge at cycle %d outside a CSN-low transaction" % c)
    for c, _ in csn[1:]:
        if c >= start and level_at(sck, c):
            bad.append("SCK high when CSN changed at cycle %d" % c)
    for x in tr:
        n = len(x["rises"])
        if n == 0 or n % 8:
            bad.append("transaction at cycle %d has %d SCK rises, not a whole number (>= 1) of bytes"
                       % (x["fall"], n))
        ed = sorted([(c, 1) for c in x["rises"]] + [(c, 0) for c in x["falls"]])
        if ed and ns(ed[0][0] - x["fall"]) < LEAD_NS:
            bad.append("CSN fall to first SCK rise %.1f ns at cycle %d (Tcsd 38 ns + 10 ns pad = 48 ns)"
                       % (ns(ed[0][0] - x["fall"]), x["fall"]))
        if ed and ns(x["rise"] - ed[-1][0]) < TCCH_NS:
            bad.append("last SCK edge to CSN rise %.1f ns at cycle %d (Tcch 2 ns)"
                       % (ns(x["rise"] - ed[-1][0]), x["rise"]))
        for (a, va), (b, vb) in zip(ed, ed[1:]):
            if va == 1 and ns(b - a) < TCH_NS:
                bad.append("SCK high for %.1f ns at cycle %d (Tch 40 ns)" % (ns(b - a), a))
            if va == 0 and ns(b - a) < MISO_NS:
                bad.append("SCK low for %.1f ns before the rise at cycle %d (MISO rule: Tcd 55 ns + "
                           "10 ns pad = 65 ns)" % (ns(b - a), b))
        rs = x["rises"]
        for a, b in zip(rs, rs[1:]):
            if (b - a) * SCK_MAX_HZ < clk_hz:
                bad.append("SCK period %.1f ns at cycle %d: above 10 MHz" % (ns(b - a), a))
        for c, _ in mosi[1:]:
            if not (x["fall"] <= c < x["rise"]):
                continue
            if level_at(sck, c):
                bad.append("MOSI changed while SCK was high (or at its rise) at cycle %d" % c)
            nxt = [r for r in x["rises"] if r >= c]
            if nxt and ns(nxt[0] - c) < TDC_NS:
                bad.append("MOSI changed %.1f ns before an SCK rise at cycle %d" % (ns(nxt[0] - c), c))
    for a, b in zip(tr, tr[1:]):
        if ns(b["fall"] - a["rise"]) < TCWH_NS:
            bad.append("CSN high for %.1f ns at cycle %d (Tcwh 50 ns)" % (ns(b["fall"] - a["rise"]), a["rise"]))
    # CE: one pulse of >= 10 us after each W_TX_PAYLOAD, while CSN is high
    pulses = [(c0, n) for c0, n, v in pj.pulses(ce, t_end=None) if v == 1]
    if ce[-1][1] == 1:
        bad.append("CE still high at the end, from cycle %d" % ce[-1][0])
    for c0, n in pulses:
        if ns(n) < THCE_NS:
            bad.append("CE high for %.0f ns at cycle %d (Thce 10 us)" % (ns(n), c0))
        if level_at(csn, c0) == 0:
            bad.append("CE rose while CSN was low at cycle %d" % c0)
        before = [x for x in tr if x["rise"] <= c0]
        if not before or before[-1]["mosi"][:1] != [0xA0]:
            bad.append("CE pulse at cycle %d does not follow a W_TX_PAYLOAD" % c0)
        after = [x for x in tr if x["fall"] > c0]
        if after:
            if ns(after[0]["fall"] - c0) < TPECE2CSN_NS:
                bad.append("CE rise to CSN fall %.0f ns at cycle %d (Tpece2csn 4 us)"
                           % (ns(after[0]["fall"] - c0), c0))
            if after[0]["fall"] < c0 + n:
                bad.append("CE still high when CSN fell at cycle %d" % after[0]["fall"])
    ntx = sum(1 for x in tr if x["mosi"][:1] == [0xA0])
    if len(pulses) != ntx:
        bad.append("%d CE pulses for %d W_TX_PAYLOAD transactions" % (len(pulses), ntx))
    return bad


def frames(sig):
    """[(fall, rise)] of every CSN-low stretch after a CSN fall; one still
    open at the end runs to infinity."""
    out, fall = [], None
    for c, v in sig["csn"][1:]:
        if v == 0:
            fall = c
        elif fall is not None:
            out.append((fall, c))
            fall = None
    if fall is not None:
        out.append((fall, float("inf")))
    return out


def ser_problems(sig, tap):
    """(problems, edges checked): every SCK and MOSI edge inside a CSN-low
    frame must be the serializer's own write, made while it was configured
    mode 3, pin set 2, cpol 0, cpha 0, MSB first (rxen free) and its
    transmitter was busy (SERST bit 1)."""
    fr = frames(sig)
    st = tap.state
    bad, n = [], 0
    for name, pin in (("SCK", SCK), ("MOSI", MOSI)):
        j = 0
        for c, v in sig[name.lower()][1:]:
            if not any(a <= c <= b for a, b in fr):
                continue
            n += 1
            while j + 1 < len(st) and st[j + 1][0] <= c:
                j += 1
            cfg, busy = (st[j][1], st[j][2]) if st and st[j][0] <= c else (0, 0)
            if cfg & SER_CFG_MASK != SER_CFG_WANT:
                bad.append("%s edge at cycle %d with the serializer configured 0x%02X (mode 3, k = 2, "
                           "cpol 0, cpha 0, MSB first is 0x%02X, rxen free)" % (name, c, cfg, SER_CFG_WANT))
            elif not busy:
                bad.append("%s edge at cycle %d while the serializer's transmitter was idle" % (name, c))
            if (pin, v) not in tap.writes.get(c, ()):
                bad.append("%s edge at cycle %d not written by the serializer" % (name, c))
    return bad, n


def sck_stats(sig, clk_hz):
    """The SCK reached: the shortest rise-to-rise period, high and low
    phases inside transactions, and the most common period."""
    per, hi, lo = [], [], []
    for x in spi_parse(sig):
        rs, fs = x["rises"], x["falls"]
        per += [b - a for a, b in zip(rs, rs[1:])]
        ed = sorted([(c, 1) for c in rs] + [(c, 0) for c in fs])
        for (a, va), (b, _) in zip(ed, ed[1:]):
            (hi if va else lo).append(b - a)
    if not per:
        return None
    common = collections.Counter(per).most_common(1)[0][0]
    return dict(clk_hz=clk_hz, sck_hz=round(clk_hz / min(per)), sck_hz_common=round(clk_hz / common),
                period_cycles=min(per), high_cycles=min(hi), low_cycles=min(lo),
                high_ns=round(min(hi) * 1e9 / clk_hz, 1), low_ns=round(min(lo) * 1e9 / clk_hz, 1))


def masked(mosi):
    """A transaction's MOSI bytes with the free ones (after an R_REGISTER
    command) replaced by None."""
    if mosi and mosi[0] & 0xE0 == 0x00:
        return mosi[:1] + [None] * (len(mosi) - 1)
    return list(mosi)


def sigs_of(rig, edges=None):
    return {n: (edges or {}).get(n) or rig.edges(p) for n, p in PINS.items()}


def fits_problems(path, clk_hz=None):
    """keyerasm --check-timing at a clock (None: the source's own CLK_HZ):
    LATE, UNBOUNDED and LIMIT lines are refused even when waived."""
    cmd = [sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path,
           "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    rep = (p.stdout + p.stderr).strip()
    bad = re.findall(r"^\s*(LATE|UNBOUNDED|LIMIT)\b.*$", rep, re.M)
    return p.returncode == 0 and not bad, rep


def source_sck_hz(path):
    with open(path) as f:
        m = re.search(r"^\s*\.equ\s+SCK_HZ\s*,\s*([0-9_]+)\b", f.read(), re.M)
    return int(m.group(1).replace("_", "")) if m else None


def sck_json_path():
    return os.environ.get("KEYER_SCK_JSON") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "sck.json")


# ---------------------------------------------------------------- tests

def test_nrf24l01_m3_fits():
    path = fw_file()
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M), \
        "%s must say .equ CLK_HZ, 60000000" % FW
    assert source_sck_hz(path), "%s must say .equ SCK_HZ, <the fastest SCK it runs>" % FW
    ok, rep = fits_problems(path)
    assert ok, rep
    for clk in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk, max_words=MAX_WORDS)
        assert words <= MAX_WORDS, "%d words" % words
        ok, rep = fits_problems(path, clk)
        assert ok, rep
        _, _, words = pj.assemble(path, clk, {"SCK_HZ": SCK_SLOW}, max_words=MAX_WORDS)
        assert words <= MAX_WORDS, "%d words with -D SCK_HZ=%d" % (words, SCK_SLOW)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_m3_decodes(clk_hz, tmp_path):
    ops, outcomes = messages()
    want, outbox, _ = expect(ops, outcomes)
    rig, model, _ = default_run(clk_hz)
    assert not model.faults, model.faults[:5]
    assert not miso_shift_problems(rig, model), miso_shift_problems(rig, model)
    check_decode(rig, tmp_path / "d.vcd", want, edges={"miso": model.miso_edges})
    assert rig.out[0] == outbox, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_m3_serializer(clk_hz):
    """Every SCK and MOSI edge inside a frame is the serializer's (mode 3,
    k = 2, SPI mode 0, MSB first, transmitter busy), read from the golden
    model during the run."""
    rig, _, tap = default_run(clk_hz)
    bad, n = ser_problems(sigs_of(rig), tap)
    assert n, "no SCK or MOSI edge inside a CSN-low frame"
    assert not bad, bad[:8]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_m3_timing(clk_hz):
    ops, outcomes = messages()
    _, outbox, trans = expect(ops, outcomes)
    rig, model, _ = default_run(clk_hz)
    assert not model.faults, model.faults[:5]
    sig = sigs_of(rig, {"miso": model.miso_edges})
    bad = timing_problems(sig, clk_hz)
    assert not bad, bad[:8]
    got = [masked(x["mosi"]) for x in spi_parse(sig)]
    want = [masked(t) for t in trans]
    assert got == want, "transactions on MOSI differ from the sheet's sequence: %s" % first_diff(
        got, want, "transaction", "the wire has")
    assert rig.out[0] == outbox, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


def test_nrf24l01_m3_sck():
    """The SCK reached at 60 and 50 MHz: printed, written to sck.json, and
    checked against 10 MHz (KT4.1), Tch and Tcl 40 ns, the MISO rule (low
    >= 65 ns) and the source's own SCK_HZ."""
    path = fw_file()
    limit = source_sck_hz(path)
    res, bad = {}, []
    for clk in pj.CLOCKS:
        rig, _, _ = default_run(clk)
        st = sck_stats(sigs_of(rig), clk)
        assert st, "no SCK clock at %d Hz" % clk
        st["T_min_legal"] = min_t(clk)
        res[str(clk)] = st
        print("SCK at %d MHz: %.3f MHz (period %d cycles, high %.1f ns, low %.1f ns; most common %.3f MHz)"
              % (clk // 10**6, st["sck_hz"] / 1e6, st["period_cycles"], st["high_ns"], st["low_ns"],
                 st["sck_hz_common"] / 1e6))
        if st["period_cycles"] * SCK_MAX_HZ < clk:
            bad.append("%d MHz: SCK %.3f MHz above 10 MHz" % (clk // 10**6, st["sck_hz"] / 1e6))
        if st["high_ns"] < TCH_NS or st["low_ns"] < TCL_NS:
            bad.append("%d MHz: SCK high %.1f ns, low %.1f ns (Tch, Tcl 40 ns)"
                       % (clk // 10**6, st["high_ns"], st["low_ns"]))
        if st["low_ns"] < MISO_NS:
            bad.append("%d MHz: SCK low %.1f ns, under the MISO rule's 65 ns" % (clk // 10**6, st["low_ns"]))
        if limit and st["period_cycles"] * limit < clk:
            bad.append("%d MHz: SCK %.3f MHz above the source's SCK_HZ %d" % (clk // 10**6, st["sck_hz"] / 1e6, limit))
    res["source_SCK_HZ"] = limit
    with open(sck_json_path(), "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    assert not bad, bad


def broken_mosi(sig):
    """MOSI inverted around the 3rd SCK rise of the first payload byte."""
    tx = next(x for x in spi_parse(sig) if x["mosi"][:1] == [0xA0])
    r = tx["rises"][8 + 2]
    return pj.invert(sig["mosi"], r - 1, r + 1)


@pj.need_sigrok()
def test_nrf24l01_m3_broken(tmp_path):
    ops, outcomes = messages()
    want, _, _ = expect(ops, outcomes)
    rig, model, _ = default_run(pj.CLOCKS[0])
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={
        "mosi": broken_mosi(sigs_of(rig)), "miso": model.miso_edges}))
    assert got != want


# ---------------------------------------------------------------- self-checks

@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_m3_selfcheck_model(clk_hz, tmp_path):
    """The judge's master at the sheet's limits (shortest phases, latest
    MOSI change, CSN lead, lag and high time, shortest CE pulse) passes the
    model, the timing check and sigrok; a broken copy, a MOSI change on an
    SCK rise and a short CE pulse fail; one cycle less SCK low time breaks
    the MISO rule, and sigrok then reads another STATUS."""
    ops, outcomes = messages()
    want, outbox, trans = expect(ops, outcomes)
    rig, model = run_model(clk_hz)
    assert not model.faults, model.faults
    assert rig.out[0] == outbox
    sig = sigs_of(rig, {"miso": model.miso_edges})
    assert [x["mosi"] for x in spi_parse(sig)] == trans
    assert not timing_problems(sig, clk_hz), timing_problems(sig, clk_hz)[:5]
    check_decode(rig, tmp_path / "m.vcd", want, edges={"miso": model.miso_edges})
    st = sck_stats(sig, clk_hz)
    assert st["low_ns"] >= MISO_NS and st["period_cycles"] * SCK_MAX_HZ >= clk_hz
    # broken content: the decoder reads something else
    got, _ = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={
        "mosi": broken_mosi(sig), "miso": model.miso_edges}))
    assert got != want
    # broken timing: a MOSI change moved onto an SCK rise, a short CE pulse
    tx = next(x for x in spi_parse(sig) if x["mosi"][:1] == [0xA0])
    r = tx["rises"][8]
    late = pj.invert(sig["mosi"], r, rig.cycle)
    late = pj.invert(late, r + 1, rig.cycle)
    assert any("MOSI" in b for b in timing_problems(dict(sig, mosi=late), clk_hz))
    c0 = next(c for c, v in sig["ce"] if v == 1)
    short = pj.invert(sig["ce"], c0 + rig.cycles(9_000), c0 + rig.cycles(15_000))
    assert any("Thce" in b for b in timing_problems(dict(sig, ce=short), clk_hz))
    # one cycle less SCK low time: MISO comes after the rise
    lim = limits(clk_hz)
    rig, model = run_model(clk_hz, low=lim["low"] - 1, high=lim["high"] + 1)
    sig = sigs_of(rig, {"miso": model.miso_edges})
    assert any("MISO rule" in b for b in timing_problems(sig, clk_hz))
    got, _ = decoded(rig.vcd(tmp_path / "ml.vcd", PINS, edges={"miso": model.miso_edges}))
    assert got != want
    assert rig.out[0] != outbox          # the judge's own master read it at the rise, too


def test_nrf24l01_m3_selfcheck_ce():
    """A CE pulse one cycle short of 10 us makes the radio send nothing."""
    for clk in pj.CLOCKS:
        rig = FakeRig(clk)
        rig.models.append(RadioPins(clk, [True]))
        lim = dict(limits(clk), ce=cyc(THCE_NS, clk) - 1)
        done = rig.run_master(ideal_master(rig, RTL_OPS, **lim), budget(RTL_OPS, clk))
        assert not done and rig.level(IRQ) == 1


# The judge's own mode-3 program (not the task's firmware): T from -D T.
SELF_PROG = """
        ldi   r0, T
        sett  r0
        set   uo5              ; CSN high
        clr   uo7              ; CE low
        clr   uio4             ; SCK low (cpol 0)
        oen   uio4
        oen   uio5
        ldi   r0, 0xB3         ; mode 3, rxen, MSB first, cpol 0, cpha 0, k = 2
        sercfg r0
        clr   uo5              ; W_REGISTER CONFIG = 0x0E
        seri  0x20
        seri  0x0E
        serrx r1
        serrx r1
        serwt
        set   uo5
        delay 1
        clr   uo5              ; W_REGISTER RF_CH = 0x4D
        seri  0x25
        seri  0x4D
        serrx r1
        serrx r1
        serwt
        set   uo5
        delay 1
        clr   uo5              ; R_REGISTER TX_ADDR, 5 bytes to the outbox
        seri  0x10
        seri  0xFF
        serrx r1
        ldi   r2, 4
rd:     seri  0xFF
        serrx r1
        push  r1
        djnz  r2, rd
        serrx r1
        push  r1
        serwt
        set   uo5
        delay 1
        clr   uo5              ; R_REGISTER RF_CH
        seri  0x05
        seri  0xFF
        serrx r1
        serrx r1
        push  r1
        serwt
        set   uo5
        delay 1
%s
        halt
"""
NOP_M3 = """
        clr   uo5              ; NOP, by the serializer
        seri  0xFF
        serrx r1
        serwt
        set   uo5
"""
NOP_BITBANG = """
        clr   uo5              ; NOP, bit-banged (the serializer check must refuse it)
        set   uio5
        ldi   r2, 8
bb:     delay 3
        set   uio4
        delay 3
        clr   uio4
        djnz  r2, bb
        delay 3
        set   uo5
"""
SELF_TRANS = [[0x20, 0x0E], [0x25, 0x4D], [0x10] + [0xFF] * 5, [0x05, 0xFF], [0xFF]]
SELF_OUTBOX = [0xE7] * 5 + [0x4D]


def run_self(tmp_path, clk_hz, t, nop=NOP_M3):
    src = tmp_path / ("self_%d_%d.s" % (clk_hz, t))
    src.write_text(SELF_PROG % nop)
    rig = pj.Rig(str(src), clk_hz, {"T": t}, max_words=MAX_WORDS)
    tap = rig.add(SerTap())
    model = rig.add(RadioPins(clk_hz))
    rig.run(until=lambda r: r.halted(0), limit=200_000)
    rig.run(cycles=200)
    return rig, model, tap


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_m3_selfcheck_program(clk_hz, tmp_path):
    """The judge's own mode-3 program passes every check at the smallest
    legal T, and fails one step past the MISO rule (T - 1: SCK low under
    65 ns), although the chip itself (which samples at the end of SCK's high
    phase) still reads the right bytes; a bit-banged NOP fails only the
    serializer check."""
    want = expect_trans(SELF_TRANS)
    t = min_t(clk_hz)
    rig, model, tap = run_self(tmp_path, clk_hz, t)
    assert rig.halted(0)
    assert not model.faults, model.faults
    assert not miso_shift_problems(rig, model), miso_shift_problems(rig, model)
    sig = sigs_of(rig, {"miso": model.miso_edges})
    assert [x["mosi"] for x in spi_parse(sig)] == SELF_TRANS
    assert not timing_problems(sig, clk_hz), timing_problems(sig, clk_hz)[:5]
    bad, n = ser_problems(sig, tap)
    assert n and not bad, bad[:5]
    assert rig.out[0] == SELF_OUTBOX
    check_decode(rig, tmp_path / "s.vcd", want, edges={"miso": model.miso_edges})
    st = sck_stats(sig, clk_hz)
    assert st["period_cycles"] == 2 * t and st["low_ns"] >= MISO_NS
    # one step past the MISO rule
    rig, model, tap = run_self(tmp_path, clk_hz, t - 1)
    sig = sigs_of(rig, {"miso": model.miso_edges})
    assert any("MISO rule" in b for b in timing_problems(sig, clk_hz))
    got, _ = decoded(rig.vcd(tmp_path / "s1.vcd", PINS, edges={"miso": model.miso_edges}))
    assert got != want, "sigrok read the radio's MISO right with SCK low under 65 ns"
    assert not ser_problems(sig, tap)[0]
    assert rig.out[0] == SELF_OUTBOX
    # a bit-banged byte: the decode passes, the serializer check does not
    rig, model, tap = run_self(tmp_path, clk_hz, t, NOP_BITBANG)
    sig = sigs_of(rig, {"miso": model.miso_edges})
    assert not model.faults and not timing_problems(sig, clk_hz)
    check_decode(rig, tmp_path / "s2.vcd", want, edges={"miso": model.miso_edges})
    bad, _ = ser_problems(sig, tap)
    assert any("not written by the serializer" in b for b in bad), bad[:3]


@pj.need_sigrok()
def test_nrf24l01_m3_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    ops, outcomes = messages()
    want, _, _ = expect(ops, outcomes)
    rig = pj.Rig(str(null), pj.CLOCKS[0], max_words=MAX_WORDS)
    model = rig.add(RadioPins(pj.CLOCKS[0], outcomes))
    tap = rig.add(SerTap())
    rig.send(inbox_bytes(ops))
    rig.run(cycles=rig.cycles(2_000_000))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS, edges={"miso": model.miso_edges}))
    assert got != want
    assert not ser_problems(sigs_of(rig), tap)[1]


RTL_OPS = [(OP_WR, 0x00, [0x0E]), (OP_TX, list(b"Key!")), (OP_RD, 0x05, 1)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py), with -D SCK_HZ=250000 (the AD3 records at
    1 MS/s): power up, one 4-byte payload (ACKed), one register read; 13
    inbox bytes, 1.2 ms. The check decodes the rig's own recording, MISO
    included."""
    clk = clk_hz
    want, _, _ = expect(RTL_OPS, [True])
    model = RadioPins(clk, [True])

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig, os.path.join(d, "rtl.vcd"), want)

    return dict(fw=FW, clk_hz=clk, symbols={"SCK_HZ": SCK_SLOW}, max_words=MAX_WORDS,
                inbox=inbox_bytes(RTL_OPS), models=[model],
                cycles=clk * 12 // 10_000, pins=dict(PINS), check=check)   # 1.2 ms


@pj.need_sigrok()
def test_nrf24l01_m3_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs
    it; here also: SCK at most 250 kHz, every edge the serializer's."""
    case = rtl_case()
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    tap = rig.add(SerTap())
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    st = sck_stats(sigs_of(rig), case["clk_hz"])
    assert st and st["period_cycles"] * SCK_SLOW >= case["clk_hz"], \
        "SCK %s Hz with -D SCK_HZ=%d" % (st and st["sck_hz"], SCK_SLOW)
    bad, _ = ser_problems(sigs_of(rig), tap)
    assert not bad, bad[:5]
