"""Judge for catalogue protocol 32, avr_pdi: the Atmel AVR XMEGA Program and
Debug Interface (PDI) on its own two-pin physical layer (TASK.md, facts
K32.n in facts.md).

Keyer is the programmer: it drives PDI_CLK on uo5 and PDI_DATA on uio4,
enables the PDI (DATA high, then 16 clocks), sends the PDI instruction
bytes the host gives as 8E2 frames (start, 8 data bits LSB first, even
parity, two stop bits; data changed on the falling clock edge, sampled on
the rising one), and for an instruction that reads, releases DATA, keeps
clocking through the target's guard time and reads the target's answer
into the outbox. The judge plays the XMEGA target (`LineTarget`, a PDI
controller with a small memory, the control/status registers, KEY, REPEAT
and the guard time) on the pins.

Host packet in thread 0's inbox: NTX, NRX, then NTX bytes to send; the
firmware sends them, then receives NRX bytes (NRX = 0: none) and pushes
each to the outbox.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `avr_pdi` reads every frame (both directions) and every
  PDI command the judge expects, with no parity, stop-bit or BREAK
  annotation; the outbox holds the target's bytes;
- timing (what the decoder does not check): the enable sequence, DATA
  changing only in the clock's low phase, clock phase limits, two stop
  bits, the idle bit before the programmer's next start bit, and the
  target model's own complaints (collisions, frame errors);
- broken: an inverted data bit makes the decoder read something else;
- self-checks without firmware: the judge's own waveform passes and a
  broken copy fails; a firmware that only halts fails.
"""

import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "avr_pdi.s"
CLK = 21                   # uo5: PDI_CLK (the target's RESET pin)
DATA = 4                   # uio4: PDI_DATA
PINS = {"clk": CLK, "data": DATA}
PDI_HZ = 1_000_000         # nominal PDI_CLK in the golden-model tests
BENCH_PDI_HZ = 250_000     # rtl_case: the AD3 records at 1 MS/s
BENCH_CLK_HZ = 50_000_000  # the FPGA board's clock (tools/bench_catalogue.py)

DEV_DELAY_NS = 100         # the target model changes DATA this long after a falling edge
ENABLE_MIN_NS = 2_000      # first PDI_CLK rise: DATA high longer than tEXT (K32.4) ...
ENABLE_MAX_NS = 100_000    # ... and the first clock no later than 100 us (K32.5)
IDLE_ENABLE = 16           # rises with DATA high before the first start bit (K32.5)
PHASE_MAX_NS = 50_000      # a clock slower than ~10 kHz disables the PDI (K32.6)
SETUP_NS = 100             # a DATA edge at least this long before the next rise

NVM_KEY = bytes.fromhex("ff88d8cd45ab8912")      # 0x1289AB45CDD888FF, least significant byte first (K32.13)
GUARD = (128, 64, 32, 16, 8, 4, 2, 2)            # CTRL.GUARDTIME -> IDLE bits (K32.11)
LDS, LD, STS, ST, LDCS, REPEAT, STCS, KEY = range(8)
PTR_NICE = ("*(ptr)", "*(ptr++)", "ptr", "ptr++ (rsv)")
CS_NAME = {0: "status", 1: "reset", 2: "ctrl"}


def ns_cycles(ns, clk_hz):
    return int(round(ns * clk_hz / 1e9))


# ---------------------------------------------------------------- the target

class Target:
    """The PDI controller of an XMEGA at the byte level (K32.9 to K32.14):
    rx(byte) takes one byte from the programmer and returns the bytes the
    target answers with once an instruction and its operands are complete
    (empty for a store)."""

    def __init__(self):
        self.status = 0
        self.reset_reg = 0
        self.ctrl = 0
        self.ptr = 0
        self.rep = 0
        self.mem = {}
        self.op = None
        self.want = []
        self.got = []
        self.items = []

    @property
    def guard(self):
        return GUARD[self.ctrl & 7]

    def peek(self, a):
        a &= 0xFFFFFFFF
        return self.mem.get(a, (a * 0x9D + (a >> 8) * 0x3B + 0x5B) & 0xFF)

    def rx(self, b):
        if self.op is None:
            self.op, self.items, self.got = b, [], []
            cmd, a, d = b >> 5, (b >> 2) & 3, b & 3
            self.want = {LDS: [a + 1], LD: [], STS: [a + 1, d + 1], ST: [d + 1] * (self.rep + 1),
                         LDCS: [], REPEAT: [d + 1], STCS: [1], KEY: [8]}[cmd]
        else:
            self.got.append(b)
            if len(self.got) == self.want[0]:
                self.items.append(bytes(self.got))
                self.got = []
                self.want.pop(0)
        if self.want:
            return b""
        return self._execute()

    def _set_ptr(self, raw):
        mask = (1 << (8 * len(raw))) - 1
        self.ptr = ((self.ptr & ~mask) | int.from_bytes(raw, "little")) & 0xFFFFFFFF

    def _execute(self):
        op, self.op = self.op, None
        cmd, a, d = op >> 5, (op >> 2) & 3, op & 3
        w = d + 1
        out = b""
        if cmd == LDS:
            addr = int.from_bytes(self.items[0], "little")
            self._set_ptr(self.items[0])
            out = bytes(self.peek(addr + i) for i in range(w))
        elif cmd == STS:
            addr = int.from_bytes(self.items[0], "little")
            self._set_ptr(self.items[0])
            for i, v in enumerate(self.items[1]):
                self.mem[(addr + i) & 0xFFFFFFFF] = v
        elif cmd == LD:
            for _ in range(self.rep + 1):
                if a == 2:
                    out += (self.ptr & ((1 << (8 * w)) - 1)).to_bytes(w, "little")
                else:
                    out += bytes(self.peek(self.ptr + i) for i in range(w))
                    if a == 1:
                        self.ptr = (self.ptr + w) & 0xFFFFFFFF
            self.rep = 0
        elif cmd == ST:
            for item in self.items:
                if a == 2:
                    self._set_ptr(item)
                else:
                    for i, v in enumerate(item):
                        self.mem[(self.ptr + i) & 0xFFFFFFFF] = v
                    if a == 1:
                        self.ptr = (self.ptr + w) & 0xFFFFFFFF
            self.rep = 0
        elif cmd == LDCS:
            r = op & 15
            out = bytes([{0: self.status, 1: 1 if self.reset_reg == 0x59 else 0, 2: self.ctrl}.get(r, 0)])
        elif cmd == STCS:
            r, v = op & 15, self.items[0][0]
            if r == 0 and v & 2:
                self.status &= ~2
            elif r == 1:
                self.reset_reg = v
            elif r == 2:
                self.ctrl = v & 7
        elif cmd == REPEAT:
            self.rep = int.from_bytes(self.items[0], "little")
        elif cmd == KEY:
            if self.items[0] == NVM_KEY:
                self.status |= 2
            self.rep = 0
        return out


def exchange(packets):
    """[(tx, rx, guard)] for a list of instruction byte strings: what the
    target answers to each, and the guard time it inserts before it."""
    t = Target()
    out = []
    for tx in packets:
        rx = b""
        for i, b in enumerate(tx):
            r = t.rx(b)
            assert not r or i == len(tx) - 1, "packet %s: an answer before its last byte" % tx.hex()
            rx += r
        assert t.op is None, "packet %s leaves an instruction open" % tx.hex()
        out.append((bytes(tx), rx, t.guard))
    return out


def host_bytes(packets):
    """The inbox bytes: per packet NTX, NRX, then the NTX bytes."""
    out = []
    for tx, rx, _ in exchange(packets):
        out += [len(tx), len(rx)] + list(tx)
    return out


def commands(packets):
    """The texts sigrok's `avr_pdi` should put in its "PDI commands" row:
    the mnemonic, the pointer or register name, then each operand and data
    item in hex, most significant byte first (K32.10)."""
    stream = [b for tx, rx, _ in exchange(packets) for b in list(tx) + list(rx)]
    out = []
    i = 0
    rep = 0
    while i < len(stream):
        op = stream[i]
        i += 1
        cmd, a, d = op >> 5, (op >> 2) & 3, op & 3
        cs = CS_NAME.get(op & 15, "r%d" % (op & 15))
        if cmd in (LDS, STS):
            parts, sizes = [("LDS", "STS")[cmd == STS]], [a + 1, d + 1]
        elif cmd in (LD, ST):
            parts, sizes = [("LD", "ST")[cmd == ST], PTR_NICE[a]], [d + 1] * (rep + 1)
            rep = 0
        elif cmd in (LDCS, STCS):
            parts, sizes = [("LDCS", "STCS")[cmd == STCS], cs], [1]
        elif cmd == REPEAT:
            parts, sizes = ["REPEAT"], [d + 1]
        else:
            parts, sizes = ["KEY"], [8]
        for n in sizes:
            parts.append("0x" + "".join("%02x" % v for v in reversed(stream[i:i + n])))
            i += n
        if cmd == REPEAT:
            rep = int(parts[-1], 16)
        out.append(" ".join(parts))
    return out


def frames(packets):
    """[(owner, byte)]: every frame on DATA in order, 'P' programmer, 'D' target."""
    out = []
    for tx, rx, _ in exchange(packets):
        out += [("P", b) for b in tx] + [("D", b) for b in rx]
    return out


def messages(seed=32, extra=3):
    """The decode test's packets: a read at the default guard time (128
    bits), the NVM key and the status that shows it took, a shorter guard
    time, then every kind of instruction once and `extra` more, in random
    order with random operands (fixed seed)."""
    rng = random.Random(seed)
    out = [bytes([0x80]),                                  # LDCS status
           bytes([0xE0]) + NVM_KEY,                        # KEY
           bytes([0x80]),                                  # LDCS status: NVMEN
           bytes([0xC2, rng.choice([3, 4, 5, 6, 7])]),     # STCS ctrl: guard 16 to 2
           bytes([0x82])]                                  # LDCS ctrl
    kinds = ["lds", "sts", "st_ptr", "ld", "st", "ldcs", "stcs", "rep_ld", "rep_st"]
    rng.shuffle(kinds)
    kinds += [rng.choice(kinds) for _ in range(extra)]
    for kind in kinds:
        a, d = rng.randrange(4), rng.randrange(4)
        rnd = lambda k: bytes(rng.randrange(256) for _ in range(k))  # noqa: E731
        if kind == "lds":
            p = bytes([(LDS << 5) | (a << 2) | d]) + rnd(a + 1)
        elif kind == "sts":
            p = bytes([(STS << 5) | (a << 2) | d]) + rnd(a + 1) + rnd(d + 1)
        elif kind == "st_ptr":
            p = bytes([(ST << 5) | (2 << 2) | d]) + rnd(d + 1)
        elif kind == "ld":
            p = bytes([(LD << 5) | (rng.randrange(3) << 2) | d])
        elif kind == "st":
            p = bytes([(ST << 5) | (rng.randrange(2) << 2) | d]) + rnd(d + 1)
        elif kind == "ldcs":
            p = bytes([(LDCS << 5) | rng.randrange(3)])
        elif kind == "stcs":
            p = bytes([(STCS << 5) | 1, rng.choice([0x00, 0x12])])
        elif kind == "rep_ld":
            cnt = rng.randrange(1, 4)
            d = rng.randrange(2)
            p = bytes([0xA0, cnt, (LD << 5) | (1 << 2) | d])
        else:
            cnt = rng.randrange(1, 3)
            d = rng.randrange(2)
            p = bytes([0xA0, cnt, (ST << 5) | (1 << 2) | d]) + rnd((cnt + 1) * (d + 1))
        out.append(p)
    return out


# ---------------------------------------------------------------- the target on the pins

class LineTarget:
    """The XMEGA's PDI physical layer on the pins, a Rig model (K32.7 to
    K32.12): it samples DATA on each rising PDI_CLK edge, enables itself
    after 16 rises with DATA high, receives 8E2 frames, and answers a read
    after the guard time, changing DATA DEV_DELAY_NS after each falling
    edge and releasing it after its last stop bit. It notes in `errors`
    a start bit before the enable, a parity or stop-bit error, a frame
    sent with no IDLE bit after its answer, and the firmware driving DATA
    while it sends (a collision)."""

    def __init__(self):
        self.t = Target()
        self.prev = None
        self.enabled = False
        self.highs = 0
        self.bits = []
        self.tx = None           # bits still to send (IDLE bits first), or None in RX mode
        self.drive_from = None   # cycle from which the target drives DATA
        self.need_idle = False
        self.pend = []           # [(cycle, level)] DATA changes to make
        self.sent = []           # every byte the target sent
        self.got = []            # every byte the target received
        self.errors = []
        self._collided = False

    def _err(self, rig, text):
        if len(self.errors) < 20:
            self.errors.append("cycle %d: %s" % (rig.cycle, text))

    def __call__(self, rig):
        c = rig.cycle
        while self.pend and c >= self.pend[0][0]:
            rig.set_ext(DATA, self.pend.pop(0)[1])
        clk = rig.level(CLK)
        if self.prev is None:
            self.prev = clk
        if clk != self.prev:
            self.prev = clk
            if clk:
                self._rise(rig)
            else:
                self._fall(rig, c)
        if self.drive_from is not None and c >= self.drive_from and rig.driven(DATA):
            if not self._collided:
                self._err(rig, "the firmware drives DATA while the target sends (collision)")
            self._collided = True

    def _rise(self, rig):
        if self.tx is not None:
            return
        v = rig.level(DATA)
        if self.need_idle:
            self.need_idle = False
            if v == 0:
                self._err(rig, "start bit with no IDLE bit after the target's stop bits")
        if not self.enabled:
            if v:
                self.highs += 1
                self.enabled = self.highs >= IDLE_ENABLE
            else:
                self._err(rig, "DATA low after %d of 16 enable clocks" % self.highs)
                self.highs = 0
            return
        if not self.bits and v:
            return
        self.bits.append(v)
        if len(self.bits) < 12:
            return
        b = self.bits
        self.bits = []
        byte = sum(b[1 + i] << i for i in range(8))
        if (sum(b[1:10]) & 1) or not b[10] or not b[11]:
            self._err(rig, "frame %s: parity or stop bit error" % "".join(map(str, b)))
            return
        self.got.append(byte)
        out = self.t.rx(byte)
        if out:
            self.sent += list(out)
            bits = [1] * self.t.guard
            for v in out:
                bits += [0] + [(v >> i) & 1 for i in range(8)] + [bin(v).count("1") & 1, 1, 1]
            self.tx = bits

    def _fall(self, rig, c):
        if self.tx is None:
            return
        delay = max(1, rig.cycles(DEV_DELAY_NS))
        if self.tx:
            v = self.tx.pop(0)
            if v == 0 and self.drive_from is None:
                self.drive_from = c + delay
            if self.drive_from is not None:
                self.pend.append((c + delay, v))
        else:
            self.tx = None
            self.drive_from = None
            self._collided = False
            self.pend.append((c + delay, 1))       # released: the pull-up holds DATA high
            self.need_idle = True


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(packets, clk_hz, pdi_hz=PDI_HZ, enable_ns=5_000):
    """A programmer and target exchanging the packets, ideal timing: clock
    low from reset, first rise after enable_ns, 16 IDLE clocks, the frames,
    the guard time, the answers, one IDLE bit after each answer and one
    between packets. ({"clk": edges, "data": edges}, t_end)."""
    bit = clk_hz // pdi_hz
    half = bit // 2
    dev = max(1, ns_cycles(DEV_DELAY_NS, clk_hz))
    slots = [(1, 2)] * IDLE_ENABLE                        # (level, change delay after the fall)

    def frame(v, dl):
        return [(x, dl) for x in [0] + [(v >> i) & 1 for i in range(8)] + [bin(v).count("1") & 1, 1, 1]]

    for tx, rx, guard in exchange(packets):
        for v in tx:
            slots += frame(v, 2)
        if rx:
            slots += [(1, dev)] * guard
            for v in rx:
                slots += frame(v, dev)
            slots += [(1, 2)]
        slots += [(1, 2)]
    slots += [(1, 2)] * 2
    e0 = ns_cycles(enable_ns, clk_hz)
    clk = [(0, 0), (e0, 1)]
    data = [(0, 1)]
    for k, (v, dl) in enumerate(slots):
        f = e0 + half + k * bit
        clk += [(f, 0), (f + bit - half, 1)]
        if v != data[-1][1]:
            data.append((f + dl, v))
    t_end = e0 + half + len(slots) * bit + half
    return {"clk": clk, "data": data}, t_end


# ---------------------------------------------------------------- decoding and timing

def decoded(vcd):
    """(frame bytes, commands, problems) as sigrok's avr_pdi reads them."""
    anns = pj.decode(vcd, ["avr_pdi:reset=clk:data=data"])
    fields = [a.text for a in anns if a.row == "UART fields"]
    problems = [t for t in fields if t in ("Parity error", "Stop bit error", "Break condition")]
    problems += [a.text for a in anns if "BREAK" in a.text]
    data = [int(t[6:], 16) for t in fields if t.startswith("Data: ")]
    cmds = [a.text for a in anns if a.row == "PDI commands"]
    return data, cmds, problems


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def bit_slots(clk, data):
    """[(fall, next_fall, rise, sample)]: the bit slots between falling
    PDI_CLK edges and the DATA level at the rise inside each (K32.8). Also
    returns the rises before the first fall."""
    ev = clk[1:]
    falls = [c for c, v in ev if v == 0]
    rises = [c for c, v in ev if v == 1]
    out = []
    for f0, f1 in zip(falls, falls[1:]):
        rs = [r for r in rises if f0 < r < f1]
        if len(rs) != 1:
            continue
        out.append((f0, f1, rs[0], level_at(data, rs[0])))
    return out, [r for r in rises if not falls or r < falls[0]]


def parse_frames(slots):
    """[(slot index, byte, parity ok, stop1, stop2)] of the 8E2 frames."""
    out = []
    i = 0
    while i < len(slots):
        if slots[i][3] == 1:
            i += 1
            continue
        b = [s[3] for s in slots[i:i + 12]]
        if len(b) < 12:
            break
        byte = sum(b[1 + k] << k for k in range(8))
        out.append((i, byte, (sum(b[1:10]) & 1) == 0, b[10], b[11]))
        i += 12
    return out


def timing_problems(clk, data, clk_hz, pdi_hz, owners):
    """The checks the decoder does not make, on the edge lists of PDI_CLK
    and PDI_DATA ([(cycle, level)], the first entry the level at cycle 0).
    `owners` is the expected 'P'/'D' sequence of frames."""
    p = []
    cyc = lambda ns: ns_cycles(ns, clk_hz)  # noqa: E731
    ev = clk[1:]
    if clk[0][1] != 0 or not ev:
        return ["PDI_CLK must be low from reset and then toggle"]
    slots, early_rises = bit_slots(clk, data)
    fr = parse_frames(slots)
    # enable (K32.4, K32.5): DATA high from cycle 0 until the first start bit,
    # the first rise 2 to 100 us after the start, 16 rises with DATA high
    first_rise = ev[0][0] if ev[0][1] == 1 else None
    if first_rise is None:
        p.append("the first PDI_CLK edge is not a rise")
    elif not cyc(ENABLE_MIN_NS) <= first_rise <= cyc(ENABLE_MAX_NS):
        p.append("first PDI_CLK rise at %.2f us, not 2 to 100 us after the start" % (first_rise * 1e6 / clk_hz))
    if data[0][1] != 1:
        p.append("DATA is not high at the start")
    if fr:
        s0 = slots[fr[0][0]]
        before = [e for e in data[1:] if e[0] < s0[0]]
        if before:
            p.append("DATA changes at cycle %d, before the first start bit" % before[0][0])
        highs = len(early_rises) + fr[0][0]
        if highs < IDLE_ENABLE:
            p.append("%d rises with DATA high before the first start bit, not 16" % highs)
    # DATA changes only in the low phase, after the fall and SETUP_NS before the rise (K32.8)
    for c, v in data[1:]:
        prev = [e for e in ev if e[0] <= c]
        nxt = [e for e in ev if e[0] > c]
        if not prev:
            continue                                   # before the first clock: the enable check above
        if prev[-1][1] != 0 or prev[-1][0] == c:
            p.append("DATA edge at cycle %d while PDI_CLK is high or on its edge" % c)
        elif nxt and nxt[0][0] - c < cyc(SETUP_NS):
            p.append("DATA edge at cycle %d only %d cycles before the rise" % (c, nxt[0][0] - c))
    # clock phases (K32.6, and the judge's lower limit: half the nominal phase)
    lo, hi = cyc(1e9 / (4 * pdi_hz)), cyc(PHASE_MAX_NS)
    for (c0, v0), (c1, _) in zip(ev, ev[1:]):
        if not lo <= c1 - c0 <= hi:
            p.append("PDI_CLK %s phase of %d cycles at cycle %d (limits %d to %d)"
                     % ("high" if v0 else "low", c1 - c0, c0, lo, hi))
            if len(p) > 20:
                break
    # frames: count, two stop bits (K32.7), direction changes (K32.11, K32.12)
    if len(fr) != len(owners):
        p.append("%d frames on DATA, expected %d" % (len(fr), len(owners)))
    for k, (i, byte, par, s1, s2) in enumerate(fr):
        if not (s1 and s2):
            p.append("frame %d (%02x) at cycle %d: stop bits %d%d, not 11" % (k, byte, slots[i][0], s1, s2))
        if 0 < k < len(owners) and k < len(fr):
            gap = i - fr[k - 1][0]
            if owners[k - 1] == "D" and owners[k] == "P" and gap < 13:
                p.append("frame %d starts %d bits after the target's frame, without an IDLE bit" % (k, gap))
            if owners[k - 1] == "P" and owners[k] == "D" and gap < 14:
                p.append("the target's frame %d starts %d bits after the request (guard under 2)" % (k, gap))
    return p


# ---------------------------------------------------------------- running the firmware

def budget(packets, clk_hz, pdi_hz):
    """Cycles for a run (TASK.md): the enable's 100 us, then the bits the
    exchange needs at least (16 IDLE bits, the frames, the guard times, one
    IDLE bit after each answer) plus 4 bits per frame and 8 per packet."""
    bits = IDLE_ENABLE
    for tx, rx, guard in exchange(packets):
        n = len(tx) + len(rx)
        bits += 12 * n + (guard + 1 if rx else 0) + 4 * n + 8
    return int(bits * clk_hz / pdi_hz) + ns_cycles(ENABLE_MAX_NS, clk_hz)


_RUNS = {}


def run_fw(clk_hz, packets, pdi_hz=PDI_HZ, path=None):
    """The firmware with the target model on the pins and the packets in
    the inbox; runs of avr_pdi.s are kept for the other tests."""
    key = (clk_hz, tuple(packets), pdi_hz)
    if path is None and key in _RUNS:
        return _RUNS[key]
    sym = {} if pdi_hz == PDI_HZ else {"PDI_HZ": pdi_hz}
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, sym)
    target = rig.add(LineTarget())
    rig.send(host_bytes(packets))
    rig.run(cycles=budget(packets, clk_hz, pdi_hz))
    if path is None:
        _RUNS[key] = (rig, target)
    return rig, target


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (KEYER_FW_DIR or fw/)" % pj.fw_path(FW))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avr_pdi_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = re.findall(r"^\s*(?:LATE|UNBOUNDED|LIMIT).*$", report, re.M)
    assert not bad, "no LATE, UNBOUNDED or LIMIT line, waived or not: %s" % bad


def _judge(rig, target, packets, tmp_path, name):
    data, cmds, problems = decoded(rig.vcd(tmp_path / name, PINS))
    want = [b for _, b in frames(packets)]
    assert not problems, problems[:5]
    assert data == want, "sent and answered %s, sigrok read %s" % (bytes(want).hex(), bytes(data).hex())
    assert cmds == commands(packets), "commands %s, sigrok read %s" % (commands(packets), cmds)
    assert target.errors == [], target.errors[:5]
    answers = [b for o, b in frames(packets) if o == "D"]
    assert rig.out[0] == answers, "outbox %s, the target sent %s" % (bytes(rig.out[0]).hex(), bytes(answers).hex())


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avr_pdi_decodes(clk_hz, tmp_path):
    need_fw()
    packets = messages()
    rig, target = run_fw(clk_hz, packets)
    _judge(rig, target, packets, tmp_path, "d.vcd")


def test_avr_pdi_timing():
    need_fw()
    packets = messages()
    for clk_hz in pj.CLOCKS:
        rig, target = run_fw(clk_hz, packets)
        owners = [o for o, _ in frames(packets)]
        p = timing_problems(rig.edges(CLK), rig.edges(DATA), clk_hz, PDI_HZ, owners)
        assert not p, "at %d Hz: %s" % (clk_hz, p[:8])
        assert target.errors == [], target.errors[:5]


@pj.need_sigrok()
def test_avr_pdi_broken(tmp_path):
    need_fw()
    packets = messages()
    clk = pj.CLOCKS[0]
    rig, _ = run_fw(clk, packets)
    e = rig.edges(DATA)
    slots, _ = bit_slots(rig.edges(CLK), e)
    fr = parse_frames(slots)
    assert fr, "no frame on DATA"
    s = slots[fr[0][0] + 3]                        # data bit 2 of the first frame
    broken = pj.invert(e, s[0], s[1])
    data, cmds, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"data": broken}))
    assert data != [b for _, b in frames(packets)] or cmds != commands(packets)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avr_pdi_selfcheck_model(clk_hz, tmp_path):
    packets = messages()
    sig, t_end = model_edges(packets, clk_hz)
    want = [b for _, b in frames(packets)]
    data, cmds, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end))
    assert not problems, problems[:5]
    assert data == want
    assert cmds == commands(packets)
    assert timing_problems(sig["clk"], sig["data"], clk_hz, PDI_HZ, [o for o, _ in frames(packets)]) == []
    slots, _ = bit_slots(sig["clk"], sig["data"])
    s = slots[parse_frames(slots)[0][0] + 3]
    broken = pj.invert(sig["data"], s[0], s[1])
    data, cmds, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, {"clk": sig["clk"], "data": broken}, t_end))
    assert data != want or cmds != commands(packets)


def test_avr_pdi_selfcheck_timing():
    """The timing checks refuse what they should, on edited model waveforms."""
    clk_hz = pj.CLOCKS[0]
    packets = messages()
    owners = [o for o, _ in frames(packets)]
    sig, _ = model_edges(packets, clk_hz)
    ok = timing_problems(sig["clk"], sig["data"], clk_hz, PDI_HZ, owners)
    assert ok == []
    early, _ = model_edges(packets, clk_hz, enable_ns=500)
    assert any("first PDI_CLK rise" in x for x in
               timing_problems(early["clk"], early["data"], clk_hz, PDI_HZ, owners))
    # a DATA edge moved onto the rising edge
    d = list(sig["data"])
    c, v = d[3]
    r = next(cc for cc, vv in sig["clk"][1:] if vv == 1 and cc > c)
    d[3] = (r, v)
    assert any("PDI_CLK is high" in x for x in timing_problems(sig["clk"], d, clk_hz, PDI_HZ, owners))
    # the first frame's second stop bit pulled low
    slots, _ = bit_slots(sig["clk"], sig["data"])
    s = slots[parse_frames(slots)[0][0] + 11]
    bad = pj.invert(sig["data"], s[0] + 2, s[1] + 2)
    assert any("stop bits" in x for x in timing_problems(sig["clk"], bad, clk_hz, PDI_HZ, owners))


class _Stand:
    """A stand-in for the Rig's pin interface: PDI_CLK and the programmer's
    DATA from a model waveform, the target's DATA from its set_ext."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ext = 1
        self.clk = 0
        self.prog = 1
        self.drive = True

    def level(self, pin):
        return self.clk if pin == CLK else (self.prog if self.drive else self.ext)

    def set_ext(self, pin, v):
        self.ext = v

    def driven(self, pin):
        return self.drive

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


def _stand_run(packets, clk_hz, release=True):
    """LineTarget against the model waveform's programmer, which releases
    DATA from the last IDLE bit before each answer to the end of its last
    stop bit (or never, release=False)."""
    sig, t_end = model_edges(packets, clk_hz)
    slots, _ = bit_slots(sig["clk"], sig["data"])
    fr = parse_frames(slots)
    own = [o for o, _ in frames(packets)]
    off = set()
    for k, (i, _, _, _, _) in enumerate(fr):
        if own[k] == "D" and release:
            off.update(range(slots[i - 1][0], slots[i + 11][1]))
    rig = _Stand(clk_hz)
    tgt = LineTarget()
    ce, de = dict(sig["clk"][1:]), dict(sig["data"][1:])
    for c in range(t_end):
        rig.cycle = c
        rig.clk = ce.get(c, rig.clk)
        rig.prog = de.get(c, rig.prog)
        rig.drive = c not in off
        tgt(rig)
    return tgt


def test_avr_pdi_selfcheck_target():
    """The target model answers the judge's own programmer with what
    exchange() predicts and no complaint; a programmer that never releases
    DATA is reported as a collision."""
    packets = messages()
    tgt = _stand_run(packets, pj.CLOCKS[0])
    assert tgt.errors == []
    assert tgt.sent == [b for o, b in frames(packets) if o == "D"]
    assert tgt.got == [b for o, b in frames(packets) if o == "P"]
    tgt = _stand_run(packets[:1], pj.CLOCKS[0], release=False)
    assert any("collision" in e for e in tgt.errors), tgt.errors


@pj.need_sigrok()
def test_avr_pdi_selfcheck_bench_grid(tmp_path):
    """The bench case's waveform at 250 kHz, sampled at the AD3's 1 MS/s,
    still decodes (the bench check reads such a recording)."""
    clk_hz = BENCH_CLK_HZ
    packets = [bytes([0xC2, 0x06]), bytes([0x40, 0x5A, 0xC3]), bytes([0x00, 0x5A])]
    sig, t_end = model_edges(packets, clk_hz, BENCH_PDI_HZ)
    grid = clk_hz // 1_000_000

    def q(edges):
        out = []
        for c, v in edges:
            c = -(-c // grid) * grid
            if out and out[-1][0] == c:
                out.pop()
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out

    data, cmds, problems = decoded(pj.write_vcd(tmp_path / "g.vcd", clk_hz,
                                                {n: q(e) for n, e in sig.items()}, t_end))
    assert not problems and data == [b for _, b in frames(packets)] and cmds == commands(packets)


@pj.need_sigrok()
def test_avr_pdi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    packets = messages()
    rig, _ = run_fw(pj.CLOCKS[0], packets, path=str(null))
    data, cmds, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert data != [b for _, b in frames(packets)]


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py at the board's 50 MHz), PDI_CLK at 250 kHz.

    At the board's clock the case is write-only (STCS ctrl: guard time 2
    bits; STS: one byte to address 0x5A) and has no line model, since the
    bench cannot run one. At any other clock (the RTL run) it also reads
    the byte back (LDS: the target answers 0xC3) with the target model on
    the pins."""
    clk = clk_hz
    packets = [bytes([0xC2, 0x06]), bytes([0x40, 0x5A, 0xC3])]
    models = []
    if clk != BENCH_CLK_HZ:
        packets.append(bytes([0x00, 0x5A]))
        models = [LineTarget()]
    inbox = host_bytes(packets)
    assert len(inbox) <= 16
    want = [b for _, b in frames(packets)]
    want_cmds = commands(packets)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            data, cmds, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert data == want, "sent and answered %s, sigrok read %s" % (bytes(want).hex(), bytes(data).hex())
        assert cmds == want_cmds, "commands %s, sigrok read %s" % (want_cmds, cmds)

    return dict(fw=FW, clk_hz=clk, symbols={"PDI_HZ": BENCH_PDI_HZ}, inbox=inbox, models=models,
                cycles=budget(packets, clk, BENCH_PDI_HZ), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [pj.CLOCKS[0], BENCH_CLK_HZ])
def test_avr_pdi_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
