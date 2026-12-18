"""Judge of catalogue protocol T2-4, `nrf24l01` (tier 2; TASK.md): Keyer is
the microcontroller of a Nordic nRF24L01+ radio. It drives the radio's SPI
(CSN, SCK, MOSI) and CE, reads MISO and IRQ, and turns host requests into
the radio's SPI commands: register writes, register reads, and a whole
transmit (W_TX_PAYLOAD, a CE pulse, wait for IRQ, read STATUS with NOP,
clear the flag, FLUSH_TX after MAX_RT).

The judge plays the radio: `RadioPins` is a pin-level model of the
nRF24L01+ SPI slave (STATUS on MISO during every command byte, register
bytes LSByte first, CE pulse starts a transmission, IRQ active low) with a
register file at its reset values (facts.md KT4.*). The recording is decoded
by sigrok's `spi` decoder and the stacked `nrf24l01` decoder at the pinned
commit; what the stacked decoder reads must equal the expected command
sequence, and no layer may show a warning.

Pins (the catalogue's bench set, F-007): CSN uio4 (pin 4, push-pull output,
pulled up until driven), SCK uo5 (21), MOSI uo6 (22), CE uo7 (23), MISO ui3
(11) and IRQ ui4 (12) from the radio.
"""

import collections
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "nrf24l01.s"
CSN, SCK, MOSI, CE, MISO, IRQ = 4, 21, 22, 23, 11, 12
PINS = {"csn": CSN, "sck": SCK, "mosi": MOSI, "ce": CE, "miso": MISO, "irq": IRQ}
STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=csn:cpol=0:cpha=0:bitorder=msb-first"
         ":wordsize=8:cs_polarity=active-low", "nrf24l01:chip=nrf24l01"]

# The sheet's wire rules (TASK.md), in ns.
SCK_HALF_NS = 2000          # the rate: SCK 250 kHz (KT4.1 allows 0 to 10 MHz)
MIN_PHASE_NS = 1900         # every SCK phase, CSN lead/lag/high time
MOSI_SETUP_NS = 900         # MOSI stable before an SCK rise (KT4.6: Tdc 2 ns)
THCE_NS = 10000             # KT4.8: minimum CE high
TPECE2CSN_NS = 4000         # KT4.8: CE rise to CSN low
# The radio's answer times (KT4.6: Tcsd 38 ns, Tcd 55 ns, Tcdz 38 ns).
TCSD_NS, TCD_NS, TCDZ_NS = 38, 55, 38
# The judge's radio: IRQ falls this long after CE rises (not datasheet
# figures; KT4.8 gives Tstby2a 130 us before the air time).
TX_DS_NS, MAX_RT_NS = 250_000, 1_000_000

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
# Reset values, LSByte first (KT4.12, Table 28).
RESET = {
    0x00: [0x08], 0x01: [0x3F], 0x02: [0x03], 0x03: [0x03], 0x04: [0x03], 0x05: [0x02],
    0x06: [0x0E], 0x08: [0x00], 0x09: [0x00], 0x0a: [0xE7] * 5, 0x0b: [0xC2] * 5,
    0x0c: [0xC3], 0x0d: [0xC4], 0x0e: [0xC5], 0x0f: [0xC6], 0x10: [0xE7] * 5,
    0x11: [0], 0x12: [0], 0x13: [0], 0x14: [0], 0x15: [0], 0x16: [0], 0x1c: [0], 0x1d: [0],
}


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
    STATUS shifted out during the command byte, MISO changing Tcd after
    SCK falls, CE pulse of 10 us starting one transmission, IRQ low on
    TX_DS or MAX_RT. `outcomes` says per transmission whether the ACK comes
    (TX_DS) or not (MAX_RT). It logs every transaction and every fault it
    sees in `log` and `faults`."""

    def __init__(self, clk_hz, outcomes=()):
        c = lambda ns: max(1, -(-int(ns * clk_hz) // 1_000_000_000))   # noqa: E731
        self.d_csd, self.d_cd, self.d_cdz = c(TCSD_NS), c(TCD_NS), c(TCDZ_NS)
        self.d_hce = c(THCE_NS)
        self.d_ok, self.d_rt = c(TX_DS_NS), c(MAX_RT_NS)
        self.radio = Radio()
        self.outcomes = collections.deque(outcomes)
        self.log, self.faults = [], []
        self.started = False
        self.pending = []                   # (cycle, pin, level)
        self.sel = False
        self.tx_at = None
        self.ce_rise = None

    def _sched(self, at, pin, v):
        self.pending.append((at, pin, v))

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
                    rig.set_ext(pin, v)
                else:
                    keep.append((at, pin, v))
            self.pending = keep
        csn, sck, ce = rig.level(CSN), rig.level(SCK), rig.level(CE)
        pcsn, psck, pce = self.prev
        self.prev = (csn, sck, ce)
        r = self.radio
        if csn != pcsn:
            if csn == 0:
                self.sel = True
                self.bits, self.cur, self.cmd, self.mosi = 0, 0, None, []
                self.out = [r.status()]
                self.sent = 1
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
        elif not self.sel and sck != psck:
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


def expect(ops, outcomes):
    """What a correct firmware puts on the wire, as the stacked decoder reads
    it: (annotations [(row, text)], outbox bytes, transactions [mosi bytes]),
    from the radio model at the level of commands."""
    r = Radio()
    oc = collections.deque(outcomes)
    anns, outbox, trans = [], [], []

    def xfer(mosi):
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
        trans.append(list(mosi))
        return miso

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


def budget(ops, clk_hz):
    """Cycles the judge allows: 50 us per SPI byte, 10 us per transaction,
    the radio's delay plus 100 us per transmission, plus 1 ms."""
    _, _, trans = expect(ops, [])
    ns = 1_000_000 + sum(50_000 * len(t) + 10_000 for t in trans)
    ns += sum(MAX_RT_NS + 100_000 for op in ops if op[0] == OP_TX)
    return int(ns * clk_hz // 1_000_000_000)


def messages():
    """The decode test's host requests (fixed seed) and the radio's answers
    (ACK or not) to its transmissions."""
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


def run_fw(clk_hz, path=None, ops=None, outcomes=None):
    if ops is None:
        ops, outcomes = messages()
    rig = pj.Rig(fw_file(path), clk_hz)
    model = rig.add(RadioPins(clk_hz, outcomes or ()))
    _, outbox, _ = expect(ops, outcomes or ())
    rig.send(inbox_bytes(ops))
    n = len(outbox)
    rig.run(until=lambda r: len(r.out[0]) >= n and not r.pending(), limit=budget(ops, clk_hz))
    rig.run(cycles=rig.cycles(100_000))
    return rig, model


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


def ideal_master(rig, ops, half_ns=SCK_HALF_NS, lead_ns=None, gap_ns=0, ce_ns=15_000):
    """A correct master, in Python: the sheet's sequence. Every SCK phase,
    CSN lead, lag and high time lasts half_ns; MOSI is set when SCK falls,
    or lead_ns before SCK rises; gap_ns more SCK low time between the bytes
    of a transaction; a CE pulse of ce_ns. MISO is read when SCK rises."""
    half = rig.cycles(half_ns)
    lead = rig.cycles(lead_ns) if lead_ns else 0
    gap = rig.cycles(gap_ns)
    d = rig.drv

    def xfer(bs, rx):
        d[CSN] = 0
        for k, b in enumerate(bs):
            v = 0
            for i in range(7, -1, -1):
                low = half + (gap if k and i == 7 else 0)
                if lead:
                    yield low - lead
                    d[MOSI] = (b >> i) & 1
                    yield lead
                else:
                    d[MOSI] = (b >> i) & 1
                    yield low
                d[SCK] = 1
                v = (v << 1) | rig.level(MISO)
                yield half
                d[SCK] = 0
            rx.append(v)
        yield half
        d[CSN] = 1
        yield half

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
            yield rig.cycles(ce_ns)
            d[CE] = 0
            yield (lambda: rig.level(IRQ) == 0)
            yield half
            rx = []
            yield from xfer([0xFF], rx)
            s = rx[0]
            yield from xfer([0x27, s & 0x70], [])
            if s & 0x10:
                yield from xfer([0xE1], [])
            rig.out[0].append(s)
    yield half


def run_model(clk_hz, ops=None, outcomes=None, **limits):
    if ops is None:
        ops, outcomes = messages()
    rig = FakeRig(clk_hz)
    model = RadioPins(clk_hz, outcomes or ())
    rig.models.append(model)
    assert rig.run_master(ideal_master(rig, ops, **limits), 3 * budget(ops, clk_hz)), \
        "the judge's master did not finish"
    return rig, model


# The sheet's limits: shortest phases, latest MOSI change, long gaps between
# bytes, the shortest CE pulse.
LIMITS = dict(half_ns=MIN_PHASE_NS, lead_ns=MOSI_SETUP_NS, gap_ns=40_000, ce_ns=THCE_NS)


# ---------------------------------------------------------------- checks

_LINE = re.compile(r'^\{"ph": "([BE])", "ts": ([-0-9.]+), "pid": "([^"]*)", "tid": "([^"]*)", '
                   r'"name": "(.*)"\},?$')


def sigrok(vcd, stack=STACK, timeout=600):
    """pj.decode, with sigrok-cli's JSON trace read line by line: sigrok-cli
    0.7.2 does not escape the double quotes that nrf24l01's annotations
    carry (Reg STATUS = "0E"), so the trace is not valid JSON and
    pj.decode cannot read it. Same result type: [pj.Ann]."""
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


def check_decode(rig, vcd_path, want, edges=None):
    got, problems = decoded(rig.vcd(vcd_path, PINS, edges=edges))
    assert not problems, "warning annotations: %s" % [(p.pd, p.row, p.text) for p in problems[:5]]
    assert got == want, first_diff(got, want)


def spi_parse(sig):
    """The transactions on the wire, as the radio sees them in mode 0:
    [dict(fall, rise, rises, mosi, miso, bits)], from the edge lists."""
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


def timing_problems(sig, clk_hz):
    """The sheet's wire rules that the decoder does not check (TASK.md
    "Timing"), measured on the edges in cycles. `sig` is {name: edges}."""
    ns = lambda c: c * 1e9 / clk_hz      # noqa: E731
    bad = []
    tr = spi_parse(sig)
    csn, sck, mosi, ce = sig["csn"], sig["sck"], sig["mosi"], sig["ce"]
    # SCK moves only inside a transaction, and is low at every CSN edge
    inside = set()
    for x in tr:
        inside.update(x["rises"])
        inside.update(x["falls"])
    for c, v in sck[1:]:
        if c not in inside:
            bad.append("SCK edge at cycle %d outside a CSN-low transaction" % c)
    for c, _ in csn[1:]:
        if level_at(sck, c):
            bad.append("SCK high when CSN changed at cycle %d" % c)
    for x in tr:
        n = len(x["rises"])
        if n == 0 or n % 8:
            bad.append("transaction at cycle %d has %d SCK rises, not a whole number (>= 1) of bytes"
                       % (x["fall"], n))
        ed = sorted([(c, 1) for c in x["rises"]] + [(c, 0) for c in x["falls"]])
        if ed and ns(ed[0][0] - x["fall"]) < MIN_PHASE_NS:
            bad.append("CSN fall to first SCK rise %.0f ns at cycle %d" % (ns(ed[0][0] - x["fall"]), x["fall"]))
        if ed and ns(x["rise"] - ed[-1][0]) < MIN_PHASE_NS:
            bad.append("last SCK fall to CSN rise %.0f ns at cycle %d" % (ns(x["rise"] - ed[-1][0]), x["rise"]))
        for (a, _), (b, _) in zip(ed, ed[1:]):
            if ns(b - a) < MIN_PHASE_NS:
                bad.append("SCK phase of %.0f ns at cycle %d" % (ns(b - a), a))
        for c, _ in mosi[1:]:
            if not (x["fall"] <= c < x["rise"]):
                continue
            if level_at(sck, c):
                bad.append("MOSI changed while SCK was high at cycle %d" % c)
            nxt = [r for r in x["rises"] if r >= c]
            if nxt and ns(nxt[0] - c) < MOSI_SETUP_NS:
                bad.append("MOSI changed %.0f ns before an SCK rise at cycle %d" % (ns(nxt[0] - c), c))
    for a, b in zip(tr, tr[1:]):
        if ns(b["fall"] - a["rise"]) < MIN_PHASE_NS:
            bad.append("CSN high for %.0f ns at cycle %d" % (ns(b["fall"] - a["rise"]), a["rise"]))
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


# ---------------------------------------------------------------- tests

def test_nrf24l01_fits():
    path = fw_file()
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), \
            "%s must say .equ CLK_HZ, 60000000" % FW
    ok, rep = fits_problems(path)
    assert ok, rep
    for clk in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk)
        assert words <= 256, "%d words" % words
        ok, rep = fits_problems(path, clk)
        assert ok, rep


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_decodes(clk_hz, tmp_path):
    ops, outcomes = messages()
    want, outbox, _ = expect(ops, outcomes)
    rig, model = run_fw(clk_hz)
    assert not model.faults, model.faults[:5]
    check_decode(rig, tmp_path / "d.vcd", want)
    assert rig.out[0] == outbox, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


def test_nrf24l01_timing():
    clk = pj.CLOCKS[0]
    ops, outcomes = messages()
    _, outbox, trans = expect(ops, outcomes)
    rig, model = run_fw(clk)
    assert not model.faults, model.faults[:5]
    bad = timing_problems(sigs_of(rig), clk)
    assert not bad, bad[:8]
    got = [masked(x["mosi"]) for x in spi_parse(sigs_of(rig))]
    want = [masked(t) for t in trans]
    assert got == want, "transactions on MOSI differ from the sheet's sequence: %s" % first_diff(
        got, want, "transaction", "the wire has")
    assert rig.out[0] == outbox, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


def broken_mosi(sig):
    """MOSI inverted around the 3rd SCK rise of the first payload byte."""
    tx = next(x for x in spi_parse(sig) if x["mosi"][:1] == [0xA0])
    r = tx["rises"][8 + 2]
    return pj.invert(sig["mosi"], r - 2, r + 2)


@pj.need_sigrok()
def test_nrf24l01_broken(tmp_path):
    ops, outcomes = messages()
    want, _, _ = expect(ops, outcomes)
    rig, _ = run_fw(pj.CLOCKS[0])
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": broken_mosi(sigs_of(rig))}))
    assert got != want


@pj.need_sigrok()
def test_nrf24l01_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    ops, outcomes = messages()
    want, outbox, trans = expect(ops, outcomes)
    rig, model = run_model(clk)
    assert not model.faults, model.faults
    assert rig.out[0] == outbox
    assert [x["mosi"] for x in spi_parse(sigs_of(rig))] == trans
    assert not timing_problems(sigs_of(rig), clk)
    check_decode(rig, tmp_path / "m.vcd", want)
    # broken content: the decoder reads something else
    got, _ = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"mosi": broken_mosi(sigs_of(rig))}))
    assert got != want
    # broken timing: a MOSI change moved onto an SCK rise, a short CE pulse
    sig = sigs_of(rig)
    tx = next(x for x in spi_parse(sig) if x["mosi"][:1] == [0xA0])
    r = tx["rises"][8]
    late = pj.invert(sig["mosi"], r, rig.cycle)
    late = pj.invert(late, r + 1, rig.cycle)
    assert any("MOSI" in b for b in timing_problems(dict(sig, mosi=late), clk))
    c0 = next(c for c, v in sig["ce"] if v == 1)
    short = pj.invert(sig["ce"], c0 + rig.cycles(9_000), c0 + rig.cycles(15_000))
    assert any("Thce" in b for b in timing_problems(dict(sig, ce=short), clk))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nrf24l01_selfcheck_limits(clk_hz, tmp_path):
    """The judge's master at the sheet's limits (LIMITS) passes the model,
    the timing check and sigrok; a CE pulse one cycle short of 10 us makes
    the radio send nothing."""
    ops, outcomes = messages()
    want, outbox, _ = expect(ops, outcomes)
    rig, model = run_model(clk_hz, **LIMITS)
    assert not model.faults, model.faults
    assert rig.out[0] == outbox
    assert not timing_problems(sigs_of(rig), clk_hz), timing_problems(sigs_of(rig), clk_hz)[:5]
    check_decode(rig, tmp_path / "l.vcd", want)
    rig = FakeRig(clk_hz)
    rig.models.append(RadioPins(clk_hz, [True]))
    lim = dict(LIMITS, ce_ns=THCE_NS - 1e9 / clk_hz)
    done = rig.run_master(ideal_master(rig, RTL_OPS, **lim), budget(RTL_OPS, clk_hz))
    assert not done and rig.level(IRQ) == 1


@pj.need_sigrok()
def test_nrf24l01_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    ops, outcomes = messages()
    want, _, _ = expect(ops, outcomes)
    rig = pj.Rig(str(null), pj.CLOCKS[0])
    rig.add(RadioPins(pj.CLOCKS[0], outcomes))
    rig.send(inbox_bytes(ops))
    rig.run(cycles=rig.cycles(2_000_000))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != want


RTL_OPS = [(OP_WR, 0x00, [0x0E]), (OP_TX, list(b"Key!")), (OP_RD, 0x05, 1)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): power up, one 4-byte payload (ACKed), one
    register read; 13 inbox bytes, 1.2 ms (the judge's own master needs
    0.67 ms). The case needs the radio model on MISO and IRQ, so the bench
    refuses it until it can play a model (bench_catalogue.run_board)."""
    clk = clk_hz
    want, _, _ = expect(RTL_OPS, [True])
    model = RadioPins(clk, [True])

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig, os.path.join(d, "rtl.vcd"), want)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox_bytes(RTL_OPS), models=[model],
                cycles=clk * 12 // 10_000, pins=dict(PINS), check=check)   # 1.2 ms


@pj.need_sigrok()
def test_nrf24l01_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
