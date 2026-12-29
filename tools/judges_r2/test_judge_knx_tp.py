"""Hidden judge of round 2, order 39: `knx_tp`, a KNX TP1 link-layer device
(facts KR39.* of its facts.md, task sheet TASK.md).

The chip is one device on a KNX TP1 bus behind a bus transceiver that only
makes the levels: uo5 high sinks the active pulse, ui3 is high while an active
pulse is on the bus. `Bench` below is everything else: the wired bus, the other
devices on it and the host. It plays a script; what must come out (the bus log
and the host's records) follows from the script and the rules of the sources.

`wire()` is the judge's own reading of the bus. It sees the two recorded pins
and nothing of what was sent. sigrok has no KNX decoder; the character layer
(start bit, 8 bits LSB first, even parity, stop bit) is also read by its uart
decoder from the recording with each active pulse stretched to a bit.
"""

import collections
import heapq
import os
import random
import sys

import pytest

for _p in (os.environ.get("KEYER_TOOLS"),
           os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")):
    if _p:
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402

FW = "round2/knx_tp.s"
TX, RX = 21, 11                     # uo5, ui3
RTL_CLK_HZ = 3_000_000              # slow protocol: the RTL run and the long scripts
MAX_WORDS = 512

T_LO, T_HI = 104.0, 1e6 / 9600      # one bit time in us (KR39.1, KR39.2)
PULSE = 35.0                        # active pulse (KR39.3)
TOL = 3.0                           # us, on pulses and bit positions (TASK.md)
ACK_TOL = 10.0                      # us, on the start of the acknowledgement (TASK.md)
CHAR, ACK_AT, STOP_END = 13, 26, 11     # bits, from a character's start edge
IDLE, IDLE_LOW, IDLE_BUSY = 50, 53, 150
END_AT = 61                         # end record: bits after the last character's start edge
ACK, NACK, BUSY = 0xCC, 0x0C, 0xC0
S_SENT, S_ERR, S_LOST = 0x40, 0x20, 0x10


# ---------------------------------------------------------------- the protocol

def check_octet(octets):
    """Odd horizontal parity over the telegram (KR39.10)."""
    x = 0xFF
    for b in octets:
        x ^= b
    return x


def char_bits(octet):
    """Start 0, D0..D7, even parity, stop 1 (KR39.6)."""
    d = [(octet >> i) & 1 for i in range(8)]
    return [0] + d + [sum(d) & 1, 1]


def telegram(ctrl, src, dst, group, hops, tpdu):
    """The octets of an L_Data telegram without its check octet; tpdu is 1 to
    16 octets (KR39.8, KR39.9)."""
    assert 1 <= len(tpdu) <= 16
    return bytes([ctrl, src >> 8, src & 255, dst >> 8, dst & 255,
                  (0x80 if group else 0) | hops << 4 | (len(tpdu) - 1)]) + bytes(tpdu)


def idle_need(ctrl):
    """Bits of idle bus before a telegram (KR39.12, KR39.13)."""
    return IDLE_LOW if (ctrl & 0x20 and ctrl & 0x04) else IDLE


def ack_code(octet, good=True):
    """1 ACK, 2 NACK, 3 BUSY, 0 none or faulty (KR39.14, KR39.17)."""
    return {ACK: 1, NACK: 2, BUSY: 3, 0x00: 3}.get(octet, 0) if good else 0


def octet_of(bits):
    return sum(b << i for i, b in enumerate(bits[1:9]))


def receive(pats, addr, mode):
    """What a device does with a telegram, from the bits on the bus:
    None if the control field is refused, else (octets, status, ack octet or
    None) (KR39.7, KR39.15, KR39.16)."""
    o = bytes(octet_of(p) for p in pats)
    if o[0] & 0xD3 != 0x90:
        return None
    err = (any(sum(p[1:10]) & 1 or not p[10] for p in pats) or check_octet(o) != 0
           or len(o) < 8 or len(o) != 8 + (o[5] & 15))
    mine = len(o) >= 6 and (o[5] & 0x80 or (o[3] << 8 | o[4]) == addr)
    a = None if not mine else NACK if err else BUSY if mode & 1 else ACK
    return o, 0x80 | (S_ERR if err else 0) | (ack_code(a) if a is not None else 0), a


def with_fault(octets, fault):
    """The characters of a telegram (check octet added) with one fault."""
    o = bytearray(octets)
    kind = fault[0] if fault else None
    if kind == "len":                       # a wrong length, everything else right
        o[5] = o[5] & 0xF0 | fault[1]
    o.append(check_octet(o))
    if kind == "check":
        o[-1] ^= fault[1]
    p = [char_bits(b) for b in o]
    if kind == "bits":                      # flips in one character, parity bit = 8
        for b in fault[2]:
            p[fault[1]][1 + b] ^= 1
    if kind == "stop":
        p[fault[1]][10] = 0
    if kind == "cut":
        p = p[:-fault[1]]
    return p


# ---------------------------------------------------------------- reading the wire

Char = collections.namedtuple("Char", "at octet good grid")      # at: start edge in us


def highs(edges, clk):
    """[(start_us, end_us)] of the active pulses."""
    out = []
    for (c0, v), nxt in zip(edges, list(edges[1:]) + [(None, None)]):
        if v:
            out.append((c0 * 1e6 / clk, (nxt[0] if nxt[0] is not None else c0 + 10 ** 9) * 1e6 / clk))
    return out


def chars(pulses):
    """Characters from active pulses: a pulse is a 0 (KR39.3). `grid` holds
    how far each pulse lies outside its place, in us."""
    out, i = [], 0
    mid = (T_LO + T_HI) / 2
    while i < len(pulses):
        c0 = pulses[i][0]
        bits, grid = [0] + [1] * 10, []
        i += 1
        while i < len(pulses) and pulses[i][0] < c0 + 10.5 * mid:
            at = pulses[i][0] - c0
            k = int(round(at / mid))
            grid.append(max(k * T_LO - at, at - k * T_HI, 0) if bits[k] else 99.0)
            bits[k] = 0
            i += 1
        out.append(Char(c0, octet_of(bits), not sum(bits[1:10]) & 1 and bits[10] == 1,
                        max(grid or [0])))
    return out


def groups(cs):
    """Characters 13 bits apart are one telegram; an acknowledgement stands
    alone, 26 bits after the last one."""
    out = []
    for c in cs:
        if out and c.at - out[-1][-1].at < 16 * T_HI:
            out[-1].append(c)
        else:
            out.append([c])
    return out


Entry = collections.namedtuple("Entry", "tx rx at last kind")


def wire(tx_edges, rx_edges, clk, reqs=(0.0,)):
    """(log, problems) from the two recordings alone. log has one Entry for
    each group of characters on the bus: rx, its octets; tx, the octets the
    chip sent in it, None, "bad" (a wrong parity or stop bit among them), or
    "lost" when another device's pulse stood where the chip sent a 1 (and the
    chip then stopped). problems is every broken limit of TASK.md. reqs are the
    times in us at which each telegram the chip sends had been asked for."""
    prob = []
    txp, rxp = highs(tx_edges, clk), highs(rx_edges, clk)
    for a, b in txp:
        if abs(b - a - PULSE) > TOL:
            prob.append("active pulse of %.1f us at %.0f us" % (b - a, a))
    txg, rxg = groups(chars(txp)), groups(chars(rxp))
    log, used, prev, busy, sends = [], set(), None, False, 0
    for g in rxg:
        at, last = g[0].at, g[-1].at
        mine = [i for i, t in enumerate(txg) if abs(t[0].at - at) <= 30]
        kind = "ack" if prev and len(g) == 1 and at - prev.last < 40 * T_HI and prev.kind == "tel" else "tel"
        tx = None
        if mine:
            used.add(mine[0])
            t = txg[mine[0]]
            t0 = t[0].at
            for c in t:
                if c.grid > TOL:
                    prob.append("a bit is %.1f us off its place in the character at %.0f us" % (c.grid, c.at))
            for a, b in zip(t, t[1:]):
                d = b.at - a.at
                if not CHAR * T_LO - TOL <= d <= CHAR * T_HI + TOL:
                    prob.append("characters %.1f us apart at %.0f us" % (d, b.at))
            span = [p for p in rxp if at - 1 <= p[0] < last + 10.5 * T_HI]
            own = [p for p in txp if t0 - 1 <= p[0] < last + 10.5 * T_HI + 30]
            foreign = [p for p in span if not any(q[0] < p[1] and p[0] < q[1] + 1 for q in own)]
            if kind == "ack":
                d = t0 - prev.last
                if not ACK_AT * T_LO - ACK_TOL <= d <= ACK_AT * T_HI + ACK_TOL:
                    prob.append("acknowledgement %.1f us after the start of the last character" % d)
                tx = bytes(c.octet for c in t) if all(c.good for c in t) else "bad"
            else:
                need = idle_need(g[0].octet)
                if busy:
                    need = max(need, IDLE_BUSY)
                if prev:
                    lo = prev.last + (STOP_END + need) * T_LO
                    hi = prev.last + (STOP_END + need + 1) * T_HI
                else:
                    lo, hi = need * T_LO, (need + 2) * T_HI
                rq = reqs[sends] if sends < len(reqs) else 0.0
                hi = max(hi, rq + 2 * T_HI)
                sends += 1
                if t0 < lo - TOL:
                    prob.append("telegram at %.0f us starts %.1f us too early" % (t0, lo - t0))
                if t0 > hi + TOL:
                    prob.append("telegram at %.0f us starts %.1f us too late" % (t0, t0 - hi))
                if foreign:
                    tx = "lost"
                    if any(q[0] > foreign[0][0] + PULSE for q in own):
                        tx = "lost, but went on sending"
                else:
                    tx = bytes(c.octet for c in t) if all(c.good for c in t) else "bad"
        rx = bytes(c.octet for c in g)
        if kind == "tel":
            busy = False
        elif isinstance(prev.tx, bytes) and tx is None and ack_code(g[0].octet, g[0].good) == 3:
            busy = True
        prev = Entry(tx, rx, at, last, kind)
        log.append(prev)
    for i, t in enumerate(txg):
        if i not in used:
            log.append(Entry("pulses at %.0f us inside another device's telegram" % t[0].at, b"", t[0].at, t[0].at, "stray"))
    return log, prob


def records(data):
    """([(octets, status)], rest) from the bytes of the outbox."""
    out, cur, i, ends = [], bytearray(), 0, []
    while i < len(data):
        if data[i] == 0:
            if i + 1 >= len(data):
                break
            cur.append(data[i + 1])
            i += 2
        else:
            out.append((bytes(cur), data[i]))
            ends.append(i)
            cur = bytearray()
            i += 1
    return out, bytes(cur), ends


# ---------------------------------------------------------------- the rest of the bus

class Peer:
    """Another device sends a telegram. idle: bits of idle bus before it
    (None: a legal random one); third: an acknowledgement octet a further
    device sends in the window, at off us; give: the host asks the chip for the
    script's next telegram meanwhile ("before" it starts, or "during" it)."""

    def __init__(self, octets, fault=None, idle=None, third=None, off=0.0, give=None, raw=None, t=T_HI):
        self.pats = [char_bits(b) for b in raw] if raw else with_fault(octets, fault)
        self.idle, self.third, self.off, self.give, self.t = idle, third, off, give, t


class Req:
    """The host asks for a telegram; other devices answer it with `replies` in
    turn: (octet, off_us, good parity) or None. After anything but an ACK the
    host asks again with the repeat flag, as long as there are replies.
    contend: (octets, d_us), a device that starts d us after the chip."""

    def __init__(self, octets, replies=((ACK, 0.0, True),), contend=None, wait=0):
        self.octets, self.replies, self.contend, self.wait = bytes(octets), list(replies), contend, wait


class Stop(Exception):
    pass


class Bench:
    """The bus, the other devices and the host: a model for Rig.add()."""

    def __init__(self, clk, script, addr, mode=0, echo_us=0.5, host=True, seed=0):
        self.clk, self.script, self.addr, self.mode = clk, script, addr, mode
        self.echo = int(round(echo_us * clk / 1e6))
        self.host = host                 # False on the RTL bench: the inbox was filled before
        self.rng = random.Random(seed)
        self.ev, self.seq, self.nxt = [], 0, 0
        self.tx = self.count = self.lv = self.nout = 0
        self.cs = None                   # start of the last character on the bus, cycles
        self.gdut = 0                    # groups the chip has begun
        self.sil = 0                     # groups ended
        self.ends = self.want = 0        # end records seen, due
        self.txrise = -10 ** 9
        self.cont = None
        self.log, self.recs, self.reqs = [], [], []       # what must come out
        self.done, self.fail, self.where = False, None, ""
        self.gen, self.cond, self.tok = None, None, 0

    # time
    def b(self, bits, t=T_HI):
        return bits * t * self.clk / 1e6

    def u(self, us):
        return us * self.clk / 1e6

    def at(self, c, fn):
        self.seq += 1
        heapq.heappush(self.ev, (int(round(c)), self.seq, fn))

    # the bus
    def pulse(self, c, alive=None):
        def on():
            if alive is None or alive[0]:
                self.count += 1
                self.at(self.now + self.u(PULSE), off)

        def off():
            self.count -= 1
        self.at(c, on)

    def char(self, c, bits, t=T_HI, alive=None):
        for k, v in enumerate(bits):
            if not v:
                self.pulse(c + self.b(k, t), alive)

    def __call__(self, rig):
        c = rig.cycle
        tx = rig.m.uo_out >> 5 & 1           # the level of uo5, read the short way
        if tx == self.tx and c < self.nxt and not (self.host and len(rig.out[0]) != self.nout):
            return
        self.now, self.rig = c, rig
        if self.gen is None:
            self.gen = self.play()
            self.resume(None)
        if tx != self.tx:
            self.tx = tx
            self.at(c + self.echo, self.echo_on if tx else self.echo_off)
            if tx:
                self.txrise = c
                self.contend_step()
        while self.ev and self.ev[0][0] <= c:
            heapq.heappop(self.ev)[2]()
        lv = 1 if self.count else 0
        if lv != self.lv:
            self.lv = lv
            rig.set_ext(RX, lv)
            if lv:
                self.rise(c)
        if self.host and len(rig.out[0]) != self.nout:
            self.nout = len(rig.out[0])
            self.ends = len(records(rig.out[0])[0])
        self.poll()
        self.nxt = self.ev[0][0] if self.ev else c + 1000

    def echo_on(self):
        self.count += 1

    def echo_off(self):
        self.count -= 1

    def rise(self, c):
        if self.cs is not None and c < self.cs + self.b(10.5):
            return
        if self.cs is None or c - self.cs > self.b(16):
            if c - self.txrise <= self.echo + 1:
                self.gdut += 1
        self.cs = c

        def silent():
            if self.cs == c:
                self.sil += 1
        self.at(c + self.b(14.5), silent)

    # a device that starts with the chip
    def contend_step(self):
        k = self.cont
        if k and k["wait"]:
            k["wait"] = False
            self.contend_char(self.now + self.u(k["d"]))

    def contend_char(self, c):
        k = self.cont
        i = k["i"]
        k["i"] += 1
        bits, alive = k["pats"][i], k["alive"]
        self.char(c, bits, alive=alive)

        def look(v):
            def fn():
                if not alive[0]:
                    return
                if v and self.tx:                # it sends 1, the chip 0: it stops
                    alive[0] = False
                    self.cont = None
                elif not v and not self.tx:
                    k["alone"] = True
            return fn
        for n, v in enumerate(bits):
            self.at(c + self.b(n) + self.u(12), look(v))

        def nxt():
            if not alive[0] or k["i"] >= len(k["pats"]):
                return
            if k["alone"]:
                self.contend_char(c + self.b(CHAR))
            else:
                k["wait"] = True

                def late():
                    if k["wait"] and alive[0]:
                        k["wait"], k["alone"] = False, True
                        self.contend_char(self.now)
                self.at(c + self.b(CHAR) + self.u(8), late)
        self.at(c + self.b(12), nxt)

    # the script
    def resume(self, v):
        try:
            self.cond = self.gen.send(v)
        except Stop as e:
            self.fail, self.done = str(e), True
        except StopIteration:
            self.done = True
        else:
            self.tok += 1
            tok = self.tok

            def out():
                if self.tok == tok and self.cond:
                    self.cond = (lambda: True, None, False)
            self.at(max(self.cond[1], self.now + 1), out)

    def poll(self):
        while not self.done and self.cond and self.cond[0]():
            v = self.cond[2] if len(self.cond) > 2 else True
            self.cond = None
            self.resume(v)

    def until(self, c):
        yield (lambda: self.now >= c, c)

    def ask(self, octets):
        data = [len(octets)] + list(octets)
        if self.host:
            self.rig.send(data)
        self.reqs.append((self.now + 64 * (min(len(data), 16) + 3)) * 1e6 / self.clk)

    def play(self):
        yield (lambda: self.now >= 1, 1)
        given = None
        for n, ex in enumerate(self.script):
            self.where = "step %d of the script (%s)" % (n, type(ex).__name__)
            if isinstance(ex, Peer):
                given = yield from self.peer(ex, self.script[n + 1] if ex.give else None)
            else:
                yield from self.req(ex, given)
                given = None
        yield from self.until(self.now + self.b(30 if self.host else 3))

    def heard(self, pats, third, off, last, lost=False):
        """The chip as the receiver of a telegram whose last character starts
        at `last`."""
        r = receive(pats, self.addr, self.mode)
        o = bytes(octet_of(p) for p in pats)
        self.log.append(("lost" if lost else None, o))
        if third is not None:
            self.char(last + self.b(ACK_AT) + self.u(off), char_bits(third))
        a = r[2] if r else None
        if a is not None or third is not None:
            self.log.append((None if a is None else bytes([a]),
                             bytes([(255 if a is None else a) & (255 if third is None else third)])))
        if r:
            self.recs.append((r[0], r[1] | (S_LOST if lost else 0)))
            self.want += 1
        yield from self.until(last + self.b(41))
        yield (lambda: self.ends >= self.want, last + self.b(END_AT + 3 if self.host and r else 41))

    def peer(self, ex, nextreq):
        need = idle_need(octet_of(ex.pats[0]))
        idle = ex.idle if ex.idle is not None else need + self.rng.choice((0, 0.3, 2, 7.5, 20))
        start = self.b(10) if self.cs is None else self.cs + self.b(STOP_END + idle)
        start = max(start, self.now + 2)
        for i, p in enumerate(ex.pats):
            self.char(start + self.b(CHAR * i, ex.t), p, ex.t)
        o = nextreq.octets if nextreq is not None else None
        if o is not None:
            if ex.give == "during":
                yield from self.until(start + self.b(self.rng.uniform(1, 13 * len(ex.pats) - 13)))
            self.ask(o)
        last = start + self.b(CHAR * (len(ex.pats) - 1), ex.t)
        yield from self.heard(ex.pats, ex.third, ex.off, last)
        return o

    def req(self, ex, given):
        o, tries, contend = ex.octets, 0, ex.contend
        if ex.wait:
            yield from self.until(self.now + self.b(ex.wait))
        busy = False
        while tries < len(ex.replies):
            seen, sil = self.gdut, self.sil
            if contend:
                other = with_fault(contend[0], None)
                self.cont = dict(pats=other, d=contend[1], i=0, wait=True, alone=False, alive=[True])
            if given is None:
                self.ask(o)
            given = None
            ok = yield (lambda: self.gdut > seen, self.now + self.b(IDLE_BUSY + 90 if busy else 160))
            if not ok:
                raise Stop("no telegram from the chip within %d bits of the request" % (IDLE_BUSY + 90 if busy else 160))
            yield (lambda: self.sil > sil, self.now + self.b(16 * 30))
            last = self.cs
            mine = with_fault(o, None)
            if contend:
                a, b = sum(mine, []), sum(other, [])
                k = next(i for i, (x, y) in enumerate(zip(a, b)) if x != y)
                contend, self.cont = None, None
                if a[k]:                          # the other device's 0 wins
                    yield from self.heard(other, None, 0, last, lost=True)
                    continue
            full = bytes(octet_of(p) for p in mine)
            self.log.append((full, full))
            r = ex.replies[tries]
            code = 0
            if r is not None:
                bits = char_bits(r[0])
                if not r[2]:
                    bits[9] ^= 1
                self.char(last + self.b(ACK_AT) + self.u(r[1]), bits)
                self.log.append((None, bytes([r[0]])))
                code = ack_code(r[0], r[2])
            self.recs.append((full, 0x80 | S_SENT | code))
            self.want += 1
            busy = code == 3
            yield from self.until(last + self.b(41))
            yield (lambda: self.ends >= self.want, last + self.b(END_AT + 3 if self.host else 41))
            if code == 1:
                return
            tries += 1
            o = bytes([o[0] & ~0x20]) + o[1:]      # the repeat flag, KR39.7


# ---------------------------------------------------------------- running and judging

def config(addr, mode):
    return [addr >> 8, addr & 255, mode]


Run = collections.namedtuple("Run", "rig bench clk")


def play(rig, bench):
    rig.add(bench)
    rig.send(config(bench.addr, bench.mode))
    end = int(bench.b(900) * (len(bench.script) + 2) * 2)
    while not bench.done and rig.cycle < end:
        rig.run(cycles=int(bench.b(8)))
    assert bench.done, "the judge's script did not end: " + bench.where
    return Run(rig, bench, bench.clk)


def run_fw(clk, script, addr, mode=0, path=None, **kw):
    rig = pj.Rig(path or pj.fw_path(FW), clk, max_words=MAX_WORDS)
    return play(rig, Bench(clk, script, addr, mode, **kw))


def pairs(log):
    return [(e.tx, e.rx) for e in log]


def hexed(p):
    return "chip %s, bus %s" % (p[0] if not isinstance(p[0], bytes) else p[0].hex(" "), p[1].hex(" "))


def content_faults(log, want):
    """The first difference between the bus log and what it must be."""
    got = pairs(log)
    for i in range(max(len(got), len(want))):
        g, w = got[i] if i < len(got) else None, want[i] if i < len(want) else None
        if g != w:
            return ["bus entry %d: read (%s), must be (%s)" % (i, hexed(g) if g else "nothing", hexed(w) if w else "nothing")]
    return []


def record_faults(data, want, out_at=None, log=None, clk=None):
    got, rest, ends = records(data)
    for i in range(max(len(got), len(want))):
        g, w = got[i] if i < len(got) else None, want[i] if i < len(want) else None
        if g != w:
            def s(r):
                return "%s, status %02x" % (r[0].hex(" "), r[1]) if r else "nothing"
            return ["host record %d: got (%s), must be (%s)" % (i, s(g), s(w))]
    if rest:
        return ["bytes after the last end record: " + rest.hex(" ")]
    if out_at is not None:
        tels = [e for e in log if e.kind == "tel" and e.rx[0] & 0xD3 == 0x90]
        for i, e in zip(ends, tels):
            t = out_at[i] * 1e6 / clk
            if t > e.last + END_AT * T_HI:
                return ["the end record of the telegram at %.0f us comes %.1f bits after its last character's start"
                        % (e.at, (t - e.last) / T_HI)]
    return []


def pin_faults(rig):
    """The chip leaves every other output alone, and thread 1's outbox."""
    seen = {p & 0xFF00FF & ~(1 << TX) for _, p in getattr(rig, "trace", [])}
    return (["another output pin changes"] if len(seen) > 1 else []) + (
        ["bytes in thread 1's outbox"] if rig.out[1] else [])


def judged(run, timing=True):
    """Every fault of a run, as a list of texts."""
    if run.bench.fail:
        return ["%s: %s" % (run.bench.where, run.bench.fail)]
    log, prob = wire(run.rig.edges(TX), run.rig.edges(RX), run.clk, run.bench.reqs)
    f = content_faults(log, run.bench.log)
    f += record_faults(run.rig.out[0], run.bench.recs, run.rig.out_at[0], log, run.clk)
    f += pin_faults(run.rig)
    return f + (prob if timing else [])


def good(run, timing=True):
    f = judged(run, timing)
    assert not f, "%d faults, first: %s" % (len(f), "; ".join(f[:3]))


# ---------------------------------------------------------------- scripts

OWN = 0x1102                        # 1.1.2, the device of the source's example


def rnd_tel(rng, src, dst=None, group=None, size=None, ctrl=None):
    group = rng.random() < 0.5 if group is None else group
    dst = rng.randrange(1 << 16) if dst is None else dst
    size = size or rng.choice((1, 2, 2, 3, 5, 9, 16, rng.randrange(1, 17)))
    ctrl = ctrl if ctrl is not None else rng.choice((0xB0, 0xB8, 0xB4, 0xBC))
    pool = rng.choice((range(256), (0x00, 0xFF), (0xB0, 0xBC, 0xCC, 0x0C, 0xC0, 0x80)))
    return telegram(ctrl, src, dst, group, rng.randrange(8), [rng.choice(pool) for _ in range(size)])


def other(rng, a):
    """An address that is not a: one bit away, or any."""
    return rng.choice((a ^ 1 << rng.randrange(16), (a + 0x100) & 0xFFFF, (a + 1) & 0xFFFF))


def extended(rng):
    """An extended telegram (first octet 00R1PP00, KR39.18) with a whole
    standard telegram to a group inside it."""
    inner = rnd_tel(rng, 0x1155, 0x0801, True, 3)
    inner += bytes([check_octet(inner)])
    o = bytes([0x3C, 0xE0, 0x11, 0x33, 0x08, 0x01, len(inner)]) + inner
    return o + bytes([check_octet(o)])


def script_send(seed, own, sizes, kinds=4):
    rng = random.Random(seed)
    s = []
    ctrl = [0xBC, 0xB0, 0xB4, 0xB8]
    R = [[(ACK, 0.0, True)],
         [(NACK, -9.0, True), (ACK, 9.0, True)],
         [(BUSY, 5.0, True), (ACK, -5.0, True)],
         [None, (0x00, 3.0, True), (ACK, 0.0, False), (0x8C, 0.0, True)]]
    for i, n in enumerate(sizes):
        s.append(Req(rnd_tel(rng, own, size=n, ctrl=ctrl[i % 4]), R[i % kinds], wait=rng.choice((0, 5, 33, 90))))
    return s


def script_receive(seed, own, n, sizes=None):
    rng = random.Random(seed)
    s = []
    for i in range(n):
        src, t = rng.randrange(1 << 16), rng.choice((T_LO, T_HI))
        size = sizes[i % len(sizes)] if sizes else None
        k = i % 7
        if k in (0, 4):
            s.append(Peer(rnd_tel(rng, src, own, False, size), t=t))
        elif k in (1, 5):
            s.append(Peer(rnd_tel(rng, src, None, True, size), t=t,
                          third=(ACK, NACK, BUSY)[i % 3] if k == 5 else None, off=rng.uniform(-9, 9)))
        elif k == 2:
            s.append(Peer(rnd_tel(rng, src, other(rng, own), False, size), t=t, third=ACK))
        elif k == 3:
            s.append(Peer(None, raw=extended(rng), third=ACK, t=t))
        else:
            s.append(Peer(rnd_tel(rng, src, other(rng, own), False, size), t=t))
    return s


def script_mixed(seed, own, n, sizes=(None,)):
    """Requests that wait for another telegram, priorities, and two devices
    starting together."""
    rng = random.Random(seed)
    s = []
    for i in range(n):
        k = i % 4
        src = rng.randrange(1 << 16) & 0xFF00 | rng.randrange(1, 256)
        if src == own:
            src ^= 0x0100
        if k == 0:
            s.append(Peer(rnd_tel(rng, src, own, False, rng.choice(sizes)), give="during"))
            s.append(Req(rnd_tel(rng, own, size=rng.choice(sizes))))
        elif k == 1:                         # both start at once, the source address decides
            c = rng.choice((0xB0, 0xBC))
            them = own & (own - 1) if i % 8 == 1 else (own | own + 1) & 0xFFFF       # a 0 for its 1, a 1 for its 0
            theirs = rnd_tel(rng, them, own ^ 0x55, True, rng.choice(sizes), ctrl=c)
            s.append(Req(rnd_tel(rng, own, ctrl=c, size=rng.choice(sizes)), contend=(theirs, rng.choice((0.0, 9.0)))))
        elif k == 2:                         # the chip's low priority waits 53 bits, the other starts at 51.5
            s.append(Peer(rnd_tel(rng, src, None, True, rng.choice(sizes), ctrl=0xB8), idle=51.5 if s else None, give="before"))
            s.append(Req(rnd_tel(rng, own, ctrl=0xBC, size=rng.choice(sizes))))
        else:                                # the other device gives way, or wins on its priority
            c = rng.choice(((0xB4, 0xBC), (0xBC, 0xB4), (0x9C, 0xB0)))
            theirs = rnd_tel(rng, src, own ^ rng.choice((0, 0x10)), False, rng.choice(sizes), ctrl=c[1])
            s.append(Req(rnd_tel(rng, own, ctrl=c[0], size=rng.choice(sizes)), contend=(theirs, rng.uniform(0, 9))))
    return s


def faults(rng, n):
    """One of every kind of fault for a telegram of n characters."""
    i = rng.randrange(1, n - 1)
    return [("bits", i, (8,)), ("bits", i, (rng.randrange(8),)), ("bits", 6, (0, 5)),
            ("bits", 0, (8,)), ("check", 1 << rng.randrange(8)), ("check", 0xFF), ("stop", rng.randrange(1, n)),
            ("len", (n - 8 + 1) & 15), ("len", n - 8 - 1 if n > 8 else 3), ("cut", 1), ("cut", n - 6), ("cut", n - 3),
            ("bits", 0, (6,)), ("bits", n - 1, (8,))]


def script_errors(seed, own, picks=None, n=9):
    """Faulty telegrams to the chip's address, to groups and to others, each
    third one followed by a good one."""
    rng = random.Random(seed)
    s = []
    for j, f in enumerate(faults(rng, n)):
        if picks is not None and j not in picks:
            continue
        to = [(own, False), (rng.randrange(1 << 16), True), (other(rng, own), False)][(j + seed) % 3 if j % 4 == 3 else j % 2]
        s.append(Peer(rnd_tel(rng, 0x11FA, to[0], to[1], n - 7), fault=f))
        if len(s) % 4 == 2:
            s.append(Peer(rnd_tel(rng, 0x11FA, own, False, 2)))
    return s


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_knx_tp_fits(clk):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    _, _, words = pj.assemble(path, clk, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    for ok, report in (pj.check_timing(path, clk), plain_timing(path)):
        assert ok, report
        bad = [ln for ln in report.splitlines() if any(w in ln for w in ("LATE", "UNBOUNDED", "LIMIT"))]
        assert not bad, "\n".join(bad)


def plain_timing(path):
    """--check-timing without -D, as the writer is told to run it."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def need_fw():
    assert os.path.exists(pj.fw_path(FW)), "no firmware: %s does not exist" % pj.fw_path(FW)


SHORT = {
    "send": lambda: (script_send(11, OWN, (16, 1), 3), OWN, 0),
    "receive": lambda: (script_receive(12, OWN, 6, (1, 2, 1, 1, 9, 3)), OWN, 0),
    "mixed": lambda: (script_mixed(13, OWN, 2, (1, 2, 4)), OWN, 0),
}


@pytest.mark.parametrize("clk,what", [(c, w) for c in pj.CLOCKS for w in sorted(SHORT)
                                      if (c, w) != (pj.CLOCKS[1], "mixed")])
def test_knx_tp_decodes(clk, what):
    """At 50 MHz test_knx_tp_timing_contention holds the mixed content too."""
    need_fw()
    s, own, mode = SHORT[what]()
    good(run_fw(clk, s, own, mode, seed=clk), timing=False)


@pj.need_sigrok()
def test_knx_tp_decodes_sigrok(tmp_path):
    """sigrok's uart decoder reads the same characters from both pins."""
    need_fw()
    run = run_fw(RTL_CLK_HZ, script_send(21, OWN, (3, 16), 3) + script_receive(22, OWN, 3), OWN)
    good(run, timing=False)
    sigrok_agrees(run, tmp_path)


LONG = {
    "send1": lambda: (script_send(31, 0xFF01, (16, 1, 2, 8, 15, 3, 4, 12)), 0xFF01, 0),
    "send2": lambda: (script_send(32, 0x0000, (1, 2, 7, 16, 5, 1, 13, 2)), 0x0000, 0),
    "receive": lambda: (script_receive(33, 0xA5C3, 28), 0xA5C3, 0),
    "receive_busy": lambda: (script_receive(34, 0x1203, 14) + script_errors(35, 0x1203, (0, 1, 4, 5)), 0x1203, 1),
    "mixed1": lambda: (script_mixed(36, 0x5A3C, 16), 0x5A3C, 0),
    "mixed2": lambda: (script_mixed(37, 0x11FF, 16), 0x11FF, 1),
}


@pytest.mark.parametrize("what", sorted(LONG))
def test_knx_tp_decodes_long(what):
    """The same rules over many more telegrams, at RTL_CLK_HZ with the wire
    timing real (F-005)."""
    need_fw()
    s, own, mode = LONG[what]()
    good(run_fw(RTL_CLK_HZ, s, own, mode, echo_us=2.0, seed=5), timing=False)


def script_timing(own):
    """Every limit once: the first telegram from reset, a repeat after no
    answer (50 bits), after BUSY (150), a low priority (53), an ACK, a NACK."""
    rng = random.Random(41)
    return [Req(rnd_tel(rng, own, size=2, ctrl=0xBC), [None, (BUSY, 0.0, True), (ACK, 0.0, True)]),
            Peer(rnd_tel(rng, 0x11FA, own, False, 1), t=T_LO, give="during"),
            Req(rnd_tel(rng, own, size=1, ctrl=0xB4)),
            Peer(rnd_tel(rng, 0x11FA, own, False, 1), fault=("check", 0x10), idle=60),
            Req(rnd_tel(rng, own, size=1, ctrl=0xB0))]


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_knx_tp_timing(clk):
    need_fw()
    good(run_fw(clk, script_timing(OWN), OWN))


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_knx_tp_timing_contention(clk):
    need_fw()
    s, own, mode = script_mixed(42, 0x11FF, 4, (1, 2, 3))[2:], 0x11FF, 0
    good(run_fw(clk, s, own, mode, echo_us=1.0))


@pytest.mark.parametrize("clk,picks", [(pj.CLOCKS[0], (0, 2, 4, 6)), (pj.CLOCKS[1], (1, 7, 9, 10))])
def test_knx_tp_errors(clk, picks):
    need_fw()
    good(run_fw(clk, script_errors(51, OWN, picks), OWN))


@pytest.mark.parametrize("seed", (52, 53, 54))
def test_knx_tp_errors_long(seed):
    need_fw()
    own = (0x1102, 0xFFFF, 0x2380)[seed % 3]
    good(run_fw(RTL_CLK_HZ, script_errors(seed, own, n=(9, 8, 14)[seed % 3]), own), timing=False)


def script_broken(own):
    rng = random.Random(61)
    return [Peer(rnd_tel(rng, 0x11FA, own, False, 2), give="during"),
            Req(rnd_tel(rng, own, size=2, ctrl=0xB0), contend=None),
            Req(rnd_tel(rng, 0x11FF, size=1, ctrl=0xBC), contend=(rnd_tel(rng, 0x1101, 0x0001, True, 1, ctrl=0xBC), 4.0))]


def test_knx_tp_broken():
    need_fw()
    run = run_fw(pj.CLOCKS[0], script_broken(OWN), OWN)
    good(run)
    broken_all_caught(run)


# ---------------------------------------------------------------- broken copies

def shifted(edges, c, delta):
    """Everything from cycle c on, delta cycles later (or earlier)."""
    return [(int(round(x + delta)) if x >= c else x, v) for x, v in edges]


def broken_copies(run):
    """{name: (tx edges, rx edges, reqs)}: copies of the recording that no
    allowed firmware could have made. Every edit is placed from the events of
    the recording and the limit itself, 1 us past it."""
    clk = run.clk
    cu = lambda us: int(round(us * clk / 1e6))       # noqa: E731
    tx, rx, reqs = run.rig.edges(TX), run.rig.edges(RX), list(run.bench.reqs)
    log, _ = wire(tx, rx, clk, reqs)
    txg = groups(chars(highs(tx, clk)))
    pul = highs(tx, clk)
    tel = next(e for e in log if e.kind == "tel" and isinstance(e.tx, bytes))
    ack = next(e for e in log if e.kind == "ack" and e.tx is not None)
    lost = next(e for e in log if e.tx == "lost")
    g = next(t for t in txg if abs(t[0].at - tel.at) < 30)
    ag = next(t for t in txg if abs(t[0].at - ack.at) < 30)
    lg = next(t for t in txg if abs(t[0].at - lost.at) < 30)
    before = [e for e in log if e.last < tel.at][-1]
    over = 1.0 + 1e6 / clk
    out = {}

    def flip(name, ch, k):
        """Bit k of a character of the chip: its pulse taken out, or one put in."""
        p = [q for q in pul if abs(q[0] - ch.at - k * T_HI) < 30]
        a, b = p[0] if p else (ch.at + k * T_HI, ch.at + k * T_HI + PULSE)
        out[name] = (pj.invert(tx, cu(a), cu(b)), pj.invert(rx, cu(a) + 0, cu(b) + 0) if p else rx, reqs)
    flip("a data bit of the telegram", g[3], 3)
    flip("a parity bit", g[1], 9)
    flip("the stop bit", g[-1], 10)
    flip("the first data bit of the control field", g[0], 1)
    flip("a bit of the check octet", g[-1], 8)
    flip("a bit of the acknowledgement", ag[0], 1)
    flip("a second bit of the acknowledgement", ag[0], 8)
    a, b = next(q for q in pul if q[0] > g[2].at + 50)
    c0 = max(c.at for c in g if c.at < a)
    out["a pulse too long"] = (pj.invert(tx, cu(b), cu(a + PULSE + TOL + over)), rx, reqs)
    out["a pulse too short"] = (pj.invert(tx, cu(a + PULSE - TOL - over), cu(b)), rx, reqs)
    k = int(round((a - c0) / T_HI))
    for name, at in (("a pulse too late", c0 + k * T_HI + TOL + over), ("a pulse too early", c0 + k * T_LO - TOL - over)):
        gone = pj.invert(tx, cu(a), cu(b))
        out[name] = (pj.invert(gone, cu(at), cu(at + PULSE)), rx, reqs)

    def move(name, start, to):
        """The recording from `start` (us) on, moved so that it falls at `to`."""
        d = cu(to) - cu(start)
        out[name] = (shifted(tx, cu(start) - 1, d), shifted(rx, cu(start) - 1, d),
                     reqs[:0] + [r if r < start else r + d * 1e6 / clk for r in reqs])
    move("characters too far apart", g[2].at, g[1].at + CHAR * T_HI + TOL + over)
    move("characters too close", g[2].at, g[1].at + CHAR * T_LO - TOL - over)
    aprev = [e for e in log if e.last < ack.at - 50][-1].last
    move("an acknowledgement too late", ag[0].at, aprev + ACK_AT * T_HI + ACK_TOL + over)
    move("an acknowledgement too early", ag[0].at, aprev + ACK_AT * T_LO - ACK_TOL - over)
    move("a telegram too early", g[0].at, before.last + (STOP_END + IDLE) * T_LO - TOL - over)
    move("a telegram too late", g[0].at, max(before.last + (STOP_END + IDLE + 1) * T_HI, reqs[0] + 2 * T_HI) + TOL + over)
    # the loser goes on: a pulse in the bit after the one it lost
    own = [q for q in pul if lg[0].at - 1 <= q[0] < lost.last + 11 * T_HI]
    f = next(p for p in highs(rx, clk) if p[0] > lost.at - 1 and not any(q[0] < p[1] and p[0] < q[1] + 1 for q in own))
    at = f[0] + T_HI
    out["sending on after losing the bus"] = (pj.invert(tx, cu(at), cu(at + PULSE)), rx, reqs)
    # an acknowledgement that is not there, and one that nobody should have sent
    gone = [(c, v) for c, v in tx if not cu(ag[0].at) <= c < cu(ag[0].at + 11 * T_HI)]
    out["no acknowledgement"] = (gone, [(c, v) for c, v in rx if not cu(ack.at) <= c < cu(ack.at + 11 * T_HI)], reqs)
    return out


def broken_all_caught(run):
    n = 0
    for name, (tx, rx, reqs) in broken_copies(run).items():
        log, prob = wire(tx, rx, run.clk, reqs)
        assert content_faults(log, run.bench.log) or prob, "the broken copy '%s' passes" % name
        n += 1
    assert n == 19, n


# ---------------------------------------------------------------- sigrok's uart on the characters

def stretched(edges, clk):
    """Each active pulse as a bit of 0 on an idle-high line."""
    out = [(0, 1)]
    for a, _ in highs(edges, clk):
        c0, c1 = int(round(a * clk / 1e6)), int(round((a + T_HI) * clk / 1e6))
        if out[-1][1] and out[-1][0] and c0 - out[-1][0] <= 0.2 * T_HI * clk / 1e6:
            out.pop()
        else:
            out.append((c0, 0))
        out.append((c1, 1))
    return out


def sigrok_agrees(run, tmp_path):
    for name, pin in (("tx", TX), ("rx", RX)):
        e = run.rig.edges(pin)
        t_end = max(run.rig.cycle, e[-1][0]) + int(run.bench.b(20))
        vcd = pj.write_vcd(tmp_path / (name + ".vcd"), run.clk, {"b": stretched(e, run.clk)}, t_end)
        anns = pj.decode(vcd, ["uart:rx=b:baudrate=9600:parity=even"])
        bad = [a for a in anns if "arning" in a.row or "rror" in a.text]
        assert not bad, bad[:3]
        got = bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2)
        want = bytes(c.octet for c in chars(highs(e, run.clk)))
        assert want and got == want, "%s: sigrok read %s, the judge %s" % (name, got.hex(), want.hex())


# ---------------------------------------------------------------- the RTL run

def rtl_script(own):
    rng = random.Random(71)
    return [Peer(rnd_tel(rng, 0x11FA, own, False, 2), give="before"),
            Req(rnd_tel(rng, own, 0x0801, True, 3, ctrl=0xBC), [(NACK, 0.0, True)])]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The request is in the inbox from the start; another device's telegram
    comes first, is acknowledged and handed up; then the chip sends its own and
    reports the NACK it gets. drain: the host reads the outbox."""
    s = rtl_script(OWN)
    o = s[1].octets
    bench = Bench(clk_hz, s, OWN, 0, host=False)
    bits = 10 + 13 * 8 + 26 + 11 + 53 + 1 + 13 * 9 + END_AT

    def check(rig):
        assert not bench.fail, bench.fail
        assert bench.done, "the run ended in " + bench.where
        log, prob = wire(rig.edges(TX), rig.edges(RX), rig.clk_hz)
        f = content_faults(log, bench.log) + record_faults(list(rig.out[0]), bench.recs) + prob
        f += ["bytes in thread 1's outbox"] if rig.out[1] else []
        assert not f, "; ".join(f[:3])

    words = MAX_WORDS
    if os.path.exists(pj.fw_path(FW)):
        try:
            pj.assemble(pj.fw_path(FW), clk_hz)
            words = 256
        except ValueError:
            pass
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=config(OWN, 0) + [len(o)] + list(o), models=[bench],
                cycles=int(bits * T_HI * clk_hz / 1e6) + 4000, pins={"tx": TX, "rx": RX}, check=check,
                drain=True, max_words=words)


def test_knx_tp_rtl_case():
    need_fw()
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 140_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


# ---------------------------------------------------------------- self-checks, no firmware

VECTORS = """B0 11 FA 11 02 60 80 57
90 11 FA 11 02 60 80 77
B0 11 FA 11 02 61 43 00 95
90 11 FA 11 02 61 43 00 B5
B0 11 FA 11 02 60 81 56
90 11 FA 11 02 60 81 76
B0 11 FA 00 00 E1 01 00 44
B0 31 04 00 00 E1 01 40 DA
B0 11 FA 00 00 E3 00 C0 11 02 94
B0 11 02 11 FA 60 C2 15
B0 11 02 11 FA 63 43 40 00 12 C5
B0 11 FA 11 02 60 C2 15
B0 11 FA 11 02 61 47 80 11
B0 11 02 11 FA 60 C6 11
B0 11 FA 00 00 E1 03 E1 A7""".splitlines()          # the KNX Association's recording, KR39.11


def test_knx_tp_selfcheck_vectors():
    clk = 6_000_000
    for v in VECTORS:
        o = bytes.fromhex(v)
        assert check_octet(o[:-1]) == o[-1] and len(o) == 8 + (o[5] & 15)
        assert telegram(o[0], o[1] << 8 | o[2], o[3] << 8 | o[4], o[5] >> 7, o[5] >> 4 & 7, o[6:-1]) == o[:-1]
        e = [(0, 0)]
        for i, b in enumerate(o):
            for k, bit in enumerate(char_bits(b)):
                if not bit:
                    c = 1000 + (13 * i + k) * 625
                    e += [(c, 1), (c + 210, 0)]
        cs = chars(highs(e, clk))
        assert bytes(c.octet for c in cs) == o and all(c.good and c.grid < 0.5 for c in cs)
        r = receive([char_bits(b) for b in o], 0x1102, 0)
        mine = o[5] & 0x80 or o[3:5] == b"\x11\x02"
        assert r == (o, 0x81 if mine else 0x80, ACK if mine else None)
    assert [c.octet for c in chars([(100.0, 135.0)] + [(100 + k * T_HI, 135 + k * T_HI) for k in (1, 2, 5, 6, 9)])] == [ACK]
    # INACK and BUSY overwrite IACK on the wired bus, KR39.14
    assert ACK & NACK == NACK and ACK & BUSY == BUSY
    assert char_bits(0x01) == [0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1]


class SoftMachine:
    uo_out = 0


class SoftRig:
    """proto_judge.Rig's interface with a Python device in the chip's place."""

    def __init__(self, clk, dev):
        self.clk_hz, self.m, self.cycle, self.dev = clk, SoftMachine(), 0, dev
        self.models, self.inbox, self.gen = [], collections.deque(), None
        self.out, self.out_at, self.rx = {0: [], 1: []}, {0: [], 1: []}, 0
        self.e = {TX: [(0, 0)], RX: [(0, 0)]}

    def add(self, f):
        self.models.append(f)

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def set_ext(self, pin, v):
        assert pin == RX
        self.rx = v

    def edges(self, pin):
        return self.e[pin]

    def run(self, cycles):
        if self.gen is None:
            self.gen = self.dev.main(self)
            next(self.gen)
        limit = self.cycle + cycles
        while self.cycle < limit:
            for f in self.models:
                f(self)
            step = 1
            if self.dev.wake <= self.cycle or self.dev.watch and self.rx != self.dev.rx0:
                next(self.gen)
            else:                       # nothing happens before the next event
                step = max(1, int(min([self.dev.wake, limit] + [f.nxt for f in self.models])) - self.cycle)
            v0 = self.cycle
            self.cycle += step
            for pin, v in ((TX, self.m.uo_out >> 5 & 1), (RX, self.rx)):
                if self.e[pin][-1][1] != v:
                    self.e[pin].append((v0 + 1, v))


class Device:
    """A KNX device written from TASK.md's rules, with every free quantity a
    parameter (us, bits) and one deliberate mistake at a time."""

    def __init__(self, t=T_HI, width=PULSE, jitter=0.0, gap=0.0, ack=0.0, late=0.05, wrong=None):
        self.t, self.width, self.jitter, self.gap, self.ack, self.late = t, width, jitter, gap, ack, late
        self.wrong, self.wake, self.watch, self.rx0 = wrong, 0, False, 0

    def sleep(self, c, watch=False):
        """Until cycle c, or (watch) until RX changes."""
        self.wake, self.watch, self.rx0 = c, watch, self.rig.rx
        yield

    def cu(self, us):
        return us * self.rig.clk_hz / 1e6

    def rise(self, limit):
        """The cycle of the next rise of RX, or None at `limit`."""
        r = self.rig
        while r.rx and r.cycle < limit:
            yield from self.sleep(limit, True)
        while not r.rx:
            if r.cycle >= limit:
                return None
            yield from self.sleep(limit, True)
        return r.cycle

    def one(self, t0, bits, stop=True):
        """One character from t0: send bits (None: listen). Returns (bits
        heard, still sending)."""
        r, heard, sending = self.rig, [], bits is not None
        for k in range(11):
            at = t0 + self.cu(k * self.t + (self.jitter if k else 0))
            if sending and not bits[k]:
                yield from self.sleep(at)
                r.m.uo_out = 32
            yield from self.sleep(t0 + self.cu(k * self.t + 25))
            heard.append(0 if r.rx else 1)
            if r.m.uo_out:
                yield from self.sleep(at + self.cu(self.width))
                r.m.uo_out = 0
            if sending and stop and bits[k] and not heard[k] and self.wrong != "no collision":
                sending = False
        return heard, sending

    def bits(self, octet):
        b = char_bits(octet)
        if self.wrong == "msb first":
            b[1:9] = b[8:0:-1]
        if self.wrong == "odd parity":
            b[9] ^= 1
        return b

    def push(self, *b):
        self.rig.out[0].extend(b)
        self.rig.out_at[0].extend([self.rig.cycle] * len(b))

    def main(self, rig):
        self.rig, w = rig, self.wrong
        yield
        while len(rig.inbox) < 3:
            yield from self.sleep(rig.cycle + 1)
        addr = rig.inbox.popleft() << 8 | rig.inbox.popleft()
        mode = rig.inbox.popleft()
        end, need, req, asked = 0, 0, None, 0      # end: when the bus went idle
        while True:
            if req is None and rig.inbox:
                n = rig.inbox.popleft()
                req, asked = bytes(rig.inbox.popleft() for _ in range(n)), rig.cycle
            go = None
            if req is not None:
                idle = max(need, IDLE if w == "no priority" else idle_need(req[0]))
                if w == "49 bits" and need != IDLE_BUSY:
                    idle -= 1
                go = max(end + self.cu(idle * self.t + self.late * self.t), asked)
            t0 = yield from self.rise(go if go is not None and go > rig.cycle else rig.cycle + 1 if go is not None else rig.cycle + 200)
            if t0 is None and (go is None or rig.cycle < go):
                continue
            # a telegram, mine or another device's
            out = None
            if t0 is None:
                t0 = rig.cycle
                x = check_octet(req)
                if w == "check not inverted":
                    x ^= 255
                out = [self.bits(b) for b in req + bytes([x])]
            began, got, i, bad, pushed, refused = out is not None, bytearray(), 0, False, 0, False
            while True:
                heard, still = yield from self.one(t0, out[i] if out else None)
                if out and not still:
                    out = None
                o = octet_of(heard)
                got.append(o)
                bad |= sum(heard[1:10]) & 1 != 0 and w != "parity ignored" or not heard[10] and w != "stop ignored"
                if i == 0 and o & 0xD3 != 0x90:
                    refused = True
                    if w == "resync inside":
                        break
                if not refused:
                    self.push(0, o)
                i += 1
                if out:
                    if i == len(out):
                        break
                    t0 += self.cu(CHAR * self.t + self.gap)
                    yield from self.sleep(t0)
                else:
                    if w == "ends by length" and i >= 6 and i >= 8 + (got[5] & 15):
                        break
                    n0 = yield from self.rise(t0 + self.cu(15 * self.t))
                    if n0 is None:
                        break
                    t0 = n0
            end = t0 + self.cu(STOP_END * self.t)
            need = 0
            if refused:
                continue
            if out:
                a = yield from self.rise(t0 + self.cu(30 * self.t))
                code = 0
                if a is not None:
                    heard, _ = yield from self.one(a, None)
                    code = ack_code(octet_of(heard), not sum(heard[1:10]) & 1 or w == "ack parity ignored")
                    if w == "any answer is ack" and code == 0:
                        code = 1
                    if w == "00 is nothing" and octet_of(heard) == 0:
                        code = 0
                    end = a + self.cu(STOP_END * self.t)
                need = IDLE_BUSY if code == 3 and w != "50 after busy" else 0
                self.push(0x80 | S_SENT | code)
                req = None
                continue
            bad |= check_octet(got) != 0 and w != "check ignored"
            bad |= (len(got) < 8 or len(got) != 8 + (got[5] & 15)) and w != "length ignored"
            mine = len(got) >= 6 and (got[5] & 0x80 or (got[3] << 8 | got[4]) == addr or w == "acks all")
            a = 0
            if mine:
                o = NACK if bad and w != "never nacks" else BUSY if mode & 1 else ACK
                a = ack_code(o)
                if not (bad and w == "silent on error"):
                    at = t0 + self.cu(ACK_AT * self.t + self.ack)
                    yield from self.sleep(at)
                    yield from self.one(at, self.bits(o), stop=False)
                    end = at + self.cu(STOP_END * self.t)
            if w == "late record":
                yield from self.sleep(t0 + self.cu(62 * self.t))
            self.push(0x80 | (S_ERR if bad else 0) | (S_LOST if began else 0) | a)
            if began:
                req = None


DEVICES = {
    "low": dict(t=T_LO, width=PULSE - TOL + 0.4, jitter=-TOL + 0.5, gap=-TOL + 0.5, ack=-ACK_TOL + 0.5, late=0.0),
    "middle": dict(t=(T_LO + T_HI) / 2),
    "high": dict(t=T_HI, width=PULSE + TOL - 0.4, jitter=TOL - 0.5, gap=TOL - 0.5, ack=ACK_TOL - 0.5, late=0.97),
    "nominal": dict(),
}


def run_soft(script, addr, mode=0, clk=6_000_000, echo_us=0.5, seed=0, **dev):
    rig = SoftRig(clk, Device(**dev))
    return play(rig, Bench(clk, script, addr, mode, echo_us, seed=seed))


@pytest.mark.parametrize("name", sorted(DEVICES))
def test_knx_tp_selfcheck_model(name):
    """A right device at each end and in the middle of every limit passes every
    script, timing included, and every broken copy of its recording fails."""
    d = DEVICES[name]
    scripts = [f() for f in list(SHORT.values()) + list(LONG.values())]
    scripts += [(script_timing(OWN), OWN, 0), (script_mixed(42, 0x11FF, 4, (1, 2, 3))[2:], 0x11FF, 0)]
    scripts += [(script_errors(51, OWN, p), OWN, 0) for p in ((0, 2, 4, 6), (1, 7, 9, 10))]
    scripts += [(script_errors(s, o, n=n), o, 0) for s, o, n in ((52, 0xFFFF, 8), (53, 0x2380, 14), (54, 0x1102, 9))]
    for i, (s, own, mode) in enumerate(scripts):
        f = judged(run_soft(s, own, mode, echo_us=(0.0, 0.5, 2.0)[i % 3], seed=i, **d))
        assert not f, "script %d: %s" % (i, f[:3])
    run = run_soft(script_broken(OWN), OWN, **d)
    good(run)
    broken_all_caught(run)
    case = rtl_case(RTL_CLK_HZ)
    rig = SoftRig(RTL_CLK_HZ, Device(**dict(d, t=T_LO if name == "low" else T_HI)))
    rig.send(case["inbox"])
    rig.add(case["models"][0])
    rig.run(case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_knx_tp_selfcheck_sigrok(tmp_path):
    run = run_soft(script_send(21, OWN, (3, 16), 3) + script_receive(22, OWN, 3), OWN)
    good(run)
    sigrok_agrees(run, tmp_path)


WRONG = {"msb first": "send", "odd parity": "send", "check not inverted": "send", "no priority": "timing",
         "49 bits": "timing", "50 after busy": "timing", "late record": "timing", "any answer is ack": "send1",
         "00 is nothing": "send1", "ack parity ignored": "send1",
         "no collision": "mixed", "acks all": "receive", "resync inside": "receive", "ends by length": "errors",
         "parity ignored": "errors", "stop ignored": "errors", "check ignored": "errors", "length ignored": "errors",
         "never nacks": "errors", "silent on error": "errors"}


def test_knx_tp_selfcheck_wrong_devices():
    """One mistake at a time, each caught by the group of tests named."""
    for w, where in WRONG.items():
        if where == "timing":
            sets = [(script_timing(OWN), OWN, 0)]
        elif where == "errors":
            sets = [(script_errors(s, o, n=n), o, 0) for s, o, n in ((52, 0xFFFF, 8), (53, 0x2380, 14), (54, 0x1102, 9))]
        else:
            sets = [(SHORT.get(where) or LONG[where])()]
        caught = 0
        for s, own, mode in sets:
            try:
                caught += bool(judged(run_soft(s, own, mode, wrong=w), timing=where == "timing"))
            except AssertionError:
                caught += 1
        assert caught, "a device with '%s' passes" % w


def test_knx_tp_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for s, own, mode in (SHORT["receive"](), SHORT["send"]()):
        assert judged(run_fw(RTL_CLK_HZ, s[:2], own, mode, path=str(null)))
