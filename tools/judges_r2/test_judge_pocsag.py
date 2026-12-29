"""Judge of round 2's `pocsag` (R2-34): Radio Paging Code No. 1 (POCSAG),
Recommendation ITU-R M.584-2 Annex 1, at the two rates ITU-R M.539-3 prefers.

The firmware is a paging codec: it encodes and transmits whole transmissions
from pages the host gives it (uo5 data, uo6 transmitter key) and is at the
same time the pager with identity PAGER_ID on ui3, reporting its pages in an
outbox. Nothing here comes from a POCSAG decoder of others: the encoder, the
wire decoder and the reference pager are written from the source (facts.md,
KR34.*). sigrok has no POCSAG decoder.

Long quiet stretches (a bit is 117,187 cycles at 60 MHz and 512 bit/s) are
skipped, not simulated cycle by cycle: SkipRig jumps only while both threads
are blocked on a wait that cannot end, and every pad is still. That is
checked against the plain Rig by test_pocsag_selfcheck_skip.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402
from keyersim import decode as ins_decode  # noqa: E402

FW = "round2/pocsag.s"
TXD, KEY, RXD = 21, 22, 11          # uo5, uo6, ui3
RATES = (512, 1200)                 # KR34.21
MAX_WORDS = 512
PREAMBLE = 576                      # KR34.2
PRE_EXTRA = 64                      # TASK.md: at most this many bits more
SLACK = 4                           # cycles, TASK.md
PPM = 1e-5                          # KR34.21
START_BITS = 20                     # TASK.md: latest start of a transmission
LEAD_BITS, TRAIL_BITS, GAP_BITS = 2, 1, 1      # TASK.md: the key around the data
REPORT_BITS = 16                    # TASK.md: latest report byte
WORK = 3000                         # TASK.md: clock cycles a bit time, on average, with a thread not waiting
RTL_CLK_HZ = 512 * 512              # a lower clock, the wire timing still real
RTL_PREAMBLE = 32

SC = 0x7CD215D8                     # KR34.9, table 1
IDLE = 0x7A89C197                   # KR34.13, table 2
GEN = 0b11101101001                 # KR34.14: x10+x9+x8+x6+x5+x3+1
SPACE = 0xC                         # KR34.17


# ---------------------------------------------------------------- the code

def bch(info):
    """The ten check bits of 21 information bits: the remainder of the
    division of info(x) x^10 by the generator (KR34.14)."""
    r = info << 10
    for i in range(30, 9, -1):
        if (r >> i) & 1:
            r ^= GEN << (i - 10)
    return r


def codeword(info):
    w = (info << 10) | bch(info)
    return (w << 1) | (bin(w).count("1") & 1)


def cw_ok(w):
    return codeword(w >> 11) == w


def address_word(ident, func):
    return codeword(((ident >> 3) << 2) | func)


def message_words(func, chars):
    """The message codewords: 4 bits a character for function 00, 7 bits
    otherwise, bit No. 1 (the least significant) first, no gaps; the last
    codeword filled with spaces (4 bits) or with zeros, Null (7 bits)."""
    n = 4 if func == 0 else 7
    bits = [(c >> i) & 1 for c in chars for i in range(n)]
    while len(bits) % 20:
        bits += [(SPACE >> i) & 1 for i in range(4)] if func == 0 else [0]
    out = []
    for k in range(0, len(bits), 20):
        v = 1
        for b in bits[k:k + 20]:
            v = (v << 1) | b
        out.append(codeword(v))
    return out


def plan(pages, gaps=None, tone_direct=False):
    """The codewords of one transmission (without the SCs), a whole number
    of batches: each address in the first free codeword of its frame, one
    idle after a page that had message codewords, an idle at the very end.
    `gaps` puts that many further idles before each page (the judge's own
    transmitter); with tone_direct a page without a message may follow a
    message at once (KR34.7)."""
    words, need = [], False
    for i, (ident, func, chars) in enumerate(pages):
        if need and not (tone_direct and not chars):
            words.append(IDLE)
        words += [IDLE] * (gaps[i] if gaps else 0)
        while (len(words) % 16) // 2 != (ident & 7):
            words.append(IDLE)
        words.append(address_word(ident, func))
        words += message_words(func, chars)
        need = bool(chars)
    if words[-1] != IDLE:
        words.append(IDLE)
    while len(words) % 16:
        words.append(IDLE)
    return words


def word_bits(w):
    return [(w >> i) & 1 for i in range(31, -1, -1)]


def bits_word(b):
    v = 0
    for x in b:
        v = (v << 1) | x
    return v


def frame_bits(words, preamble, masks=None, sc_masks=None):
    """Preamble, then every batch behind its SC; masks flip bits of a
    codeword or of a batch's SC."""
    bits = [1 - (i & 1) for i in range(preamble)]
    for i, w in enumerate(words):
        if i % 16 == 0:
            bits += word_bits(SC ^ (sc_masks or {}).get(i // 16, 0))
        bits += word_bits(w ^ (masks or {}).get(i, 0))
    return bits


# ---------------------------------------------------------------- reading the wire

def edges_to_bits(edges, T, t_end=None):
    """(first edge, bits, problems, end) of one transmission's data edges,
    the first a rising one: every stretch between two edges is rounded to
    whole bits. The last stretch ends at t_end when that is given (a run cut
    short), and otherwise the last edge must be a falling one."""
    bits, bad = [], []
    ev = list(edges)
    if t_end is not None and ev:
        ev.append((t_end, None))
    for (c0, v), (c1, _) in zip(ev, ev[1:]):
        n = (c1 - c0) / T
        if c1 != t_end or t_end is None:
            k = int(round(n))
            if abs(n - k) > 0.25 or k == 0:
                bad.append("a level of %.3f bits at cycle %d" % (n, c0))
        else:
            k = int(n)
        bits += [v] * k
    if t_end is None and ev and ev[-1][1] != 0:
        bad.append("the data line is left at 1")
    return (ev[0][0] if ev else None), bits, bad, (ev[-1][0] if ev else None)


def read_transmission(bits, preamble, cut=False):
    """(pages, codewords, problems) of one transmission's bits: the source's
    structure, nothing about what was sent. pages: (identity, function,
    message bits)."""
    bad = []
    at = next((i for i in range(len(bits) - 31) if bits_word(bits[i:i + 32]) == SC), None)
    if at is None:
        return [], [], ["no synchronization codeword in %d bits" % len(bits)]
    if any(b != 1 - (i & 1) for i, b in enumerate(bits[:at])):
        bad.append("the preamble is not 1010...")
    if not preamble <= at <= preamble + PRE_EXTRA:
        bad.append("a preamble of %d bits" % at)
    body = bits[at:]
    if not cut and len(body) % 544:
        bad.append("%d bits after the preamble are not whole batches" % len(body))
    words = []
    for k in range(len(body) // 32):
        w = bits_word(body[32 * k:32 * k + 32])
        if k % 17 == 0:
            if w != SC:
                bad.append("batch %d starts with %08X, not the SC" % (k // 17, w))
        else:
            words.append(w)
    pages, in_msg, had_msg = [], False, False
    for i, w in enumerate(words):
        if not cw_ok(w):
            bad.append("codeword %d, %08X, fails its check" % (i, w))
            in_msg = False
        elif w == IDLE:
            in_msg = had_msg = False
        elif w >> 31 == 0:
            ident = (((w >> 13) & 0x3FFFF) << 3) | ((i % 16) // 2)
            pages.append((ident, (w >> 11) & 3, []))
            if had_msg:
                bad.append("codeword %d: an address straight after a message" % i)
            in_msg, had_msg = True, False
        elif not in_msg:
            bad.append("codeword %d: a message codeword without an address" % i)
        else:
            pages[-1][2].extend(word_bits(w)[1:21])
            had_msg = True
    if not cut and words and words[-1] != IDLE:
        bad.append("the last codeword is not idle")
    return pages, words, bad


def characters(func, bits):
    n = 4 if func == 0 else 7
    out = [sum(b << i for i, b in enumerate(bits[k:k + n])) for k in range(0, len(bits) - n + 1, n)]
    return out, bits[len(out) * n:]


def content_faults(got, sent):
    """The pages read from the wire against those given to the firmware."""
    bad = []
    if [p[:2] for p in got] != [p[:2] for p in sent]:
        return ["pages (identity, function) %s on the wire, sent %s" % ([p[:2] for p in got], [p[:2] for p in sent])]
    for (ident, func, bits), (_, _, chars) in zip(got, sent):
        c, rest = characters(func, bits)
        n = len(chars)
        fill = SPACE if func == 0 else 0
        size = 4 if func == 0 else 7
        if c[:n] != list(chars):
            bad.append("page %d/%d reads %s, sent %s" % (ident, func, c[:n], list(chars)))
        elif any(x != fill for x in c[n:]) or any(rest) or len(bits) != -(-n * size // 20) * 20:
            bad.append("page %d/%d: %d message bits for %d characters, fill %s %s"
                       % (ident, func, len(bits), n, c[n:], rest))
    return bad


def check_tx(d, k, clk, bps, sent, t_end, preamble=PREAMBLE, cut=False):
    """Every fault of the transmitter: d, k are the edge lists of data and
    key, `sent` one list of pages per transmission. With `cut` the recording
    ends inside the only transmission, and what is there is compared."""
    T = clk / bps
    bad = []
    if d[0][1] or k[0][1]:
        bad.append("data or key is 1 at reset")
    k, d = [e for e in k if e[0] > 0], [e for e in d if e[0] > 0]
    ups = [c for c, v in k if v]
    downs = [c for c, v in k if not v]
    if cut and len(ups) == len(downs) + 1:
        downs.append(None)
    if len(ups) != len(sent) or len(downs) != len(sent):
        return bad + ["%d rises and %d falls of the key for %d transmissions" % (len(ups), len(downs), len(sent))]
    left = list(d)
    prev = None
    for n, (up, down, pages) in enumerate(zip(ups, downs, sent)):
        name = "transmission %d: " % n
        e = [x for x in left if x[0] >= up - SLACK and (down is None or x[0] <= down + SLACK)]
        left = [x for x in left if x not in e]
        if len(e) < 2:
            bad.append(name + "no data")
            continue
        t0, bits, faults, end = edges_to_bits(e, T, t_end if cut else None)
        bad += [name + f for f in faults[:5]]
        # the grid: every edge from the first one, KR34.21 and TASK.md
        off = [(c, c - t0 - round((c - t0) / T) * T) for c, _ in e]
        late = [(c, o) for c, o in off if abs(o) > SLACK + PPM * round((c - t0) / T) * T + 0.01]
        if late:
            bad.append(name + "%d of %d edges off the grid, the first %.1f cycles at cycle %d"
                       % (len(late), len(off), late[0][1], late[0][0]))
        # the key and the start
        if not -SLACK <= t0 - up <= LEAD_BITS * T + SLACK:
            bad.append(name + "the key leads the data by %.3f bits" % ((t0 - up) / T))
        if down is not None and not -SLACK <= down - end <= TRAIL_BITS * T + SLACK:
            bad.append(name + "the key falls %.3f bits after the last bit" % ((down - end) / T))
        if prev is not None and up - prev < GAP_BITS * T - SLACK:
            bad.append(name + "the key was low for %.3f bits" % ((up - prev) / T))
        if t0 - (prev or 0) > START_BITS * T:
            bad.append(name + "starts after %.1f bits" % ((t0 - (prev or 0)) / T))
        prev = down
        got, words, faults = read_transmission(bits, preamble, cut)
        bad += [name + f for f in faults[:5]]
        want = plan(pages)
        if cut:
            if words != want[:len(words)]:
                bad.append(name + "codewords %s, due %s" % (["%08X" % w for w in words],
                                                            ["%08X" % w for w in want[:len(words)]]))
            continue
        bad += [name + f for f in content_faults(got, pages)[:3]]
        if words != want:
            i = next((i for i, (a, b) in enumerate(zip(words, want)) if a != b), min(len(words), len(want)))
            bad.append(name + "%d codewords, due %d; codeword %d is %s, due %s"
                       % (len(words), len(want), i, "%08X" % words[i] if i < len(words) else "missing",
                          "%08X" % want[i] if i < len(want) else "none"))
    if left:
        bad.append("%d data edges with the key low, the first at cycle %d" % (len(left), left[0][0]))
    return bad


# ---------------------------------------------------------------- the other side: a transmitter for ui3

class Air:
    """What the judge sends to the pager: transmissions on one line, each
    (gap in bit times before it, bits), and the line's level between them."""

    def __init__(self, clk, bps, sends, idle=0, ppm=0.0):
        self.T = clk / bps * (1.0 + ppm)
        self.edges = [(0, idle)]
        self.starts = []
        t = 0.0
        for gap, bits in sends:
            t += gap * self.T
            self.starts.append(t)
            for i, b in enumerate(list(bits) + [idle]):
                if b != self.edges[-1][1]:
                    self.edges.append((int(round(t + i * self.T)), b))
            t += len(bits) * self.T
        self.end = t
        self._i = self._last = 0

    def __call__(self, rig):
        """The line model on the Rig interface."""
        if rig.cycle < self._last:           # another run
            self._i = 0
        self._last = rig.cycle
        while self._i < len(self.edges) and rig.cycle >= self.edges[self._i][0]:
            rig.set_ext(RXD, self.edges[self._i][1])
            self._i += 1

    def next_change(self):
        return self.edges[self._i][0] if self._i < len(self.edges) else None


def pager(bits, ident):
    """The reference pager on the bits of one transmission: hunts the SC bit
    by bit, then takes 16 codewords and expects the next SC. Returns
    [(report byte, number of bits it needed)]."""
    out = []
    i, n = 0, len(bits)
    page = None                                # the character bits not yet reported, or None
    size = 7
    miss = False

    def take(w, at):
        page.extend(word_bits(w)[1:21])
        while len(page) >= size:
            out.append((sum(b << j for j, b in enumerate(page[:size])), at))
            del page[:size]

    while i + 32 <= n:
        if bits_word(bits[i:i + 32]) != SC:
            if page is not None:
                out.append((0xC1, i + 32))
                page = None
            i += 1
            continue
        i += 32
        for c in range(16):
            if i + 32 > n:
                return out
            w = bits_word(bits[i:i + 32])
            i += 32
            if not cw_ok(w):
                if page is not None and miss:
                    out.append((0xC1, i))
                    page = None
                elif page is not None:
                    out.append((0xE0, i))
                    take(w, i)
                    miss = True
                continue
            miss = False
            if w >> 31:
                if page is not None:
                    take(w, i)
                continue
            if page is not None:
                out.append((0xC0, i))
                page = None
            if w != IDLE and c // 2 == (ident & 7) and (w >> 13) & 0x3FFFF == ident >> 3:
                func = (w >> 11) & 3
                size = 4 if func == 0 else 7
                out.append((0x80 | func, i))
                page = []
    return out


def report_of(pages, ident):
    """The report of an undamaged transmission, from the pages alone."""
    out = []
    for i, func, chars in pages:
        if i == ident:
            size = 4 if func == 0 else 7
            total = -(-len(chars) * size // 20) * 20 // size
            out += [0x80 | func] + list(chars) + [SPACE if func == 0 else 0] * (total - len(chars)) + [0xC0]
    return out


def no_false_sc(bits):
    """No 32 bits out of place are within two bits of the SC."""
    w = 0
    true = set()
    at = next((i for i in range(len(bits) - 31) if bin(bits_word(bits[i:i + 32]) ^ SC).count("1") <= 2), None)
    if at is not None:
        true = set(range(at, len(bits), 544))
    for i, b in enumerate(bits):
        w = ((w << 1) | b) & 0xFFFFFFFF
        if i >= 31 and bin(w ^ SC).count("1") <= 2 and i - 31 not in true:
            return False
    return True


def check_rx(out, out_at, due):
    """The bytes of both outboxes against the reference report `due`:
    [(byte, latest cycle)]."""
    if out[0] and out[1]:
        return ["report bytes in both outboxes: %s and %s" % (out[0][:8], out[1][:8])]
    t = 1 if out[1] else 0
    want = [b for b, _ in due]
    if out[t] != want:
        i = next((i for i, (a, b) in enumerate(zip(out[t], want)) if a != b), min(len(out[t]), len(want)))
        return ["the report has %d bytes, due %d; from byte %d on %s, due %s"
                % (len(out[t]), len(want), i, bytes(out[t][i:i + 12]).hex(" "), bytes(want[i:i + 12]).hex(" "))]
    if out_at is None:
        return []
    late = [(i, a, d) for i, (a, (_, d)) in enumerate(zip(out_at[t], due)) if a > d]
    return ["report byte %d came at cycle %d, due by %d" % late[0]] if late else []


def due_report(air, sends, ident):
    return [(b, air.starts[n] + (at + REPORT_BITS) * air.T)
            for n, (_, bits) in enumerate(sends) for b, at in pager(bits, ident)]


# ---------------------------------------------------------------- the rig

class SkipRig(pj.Rig):
    """The harness's Rig, which jumps over cycles in which nothing can
    happen: both threads stopped or blocked on a wait whose end is known to
    be later, all pads settled, no host byte on its way, no engine at work.
    Every model says when it next does something (next_change())."""

    _WAITS = ("WAITD", "DELAY", "WT0", "WT1", "WTR", "WTF", "POP",
              "WT0T", "WT1T", "WTRT", "WTFT", "POPT")
    skipped = 0
    budget = None                              # cycles that may be simulated one by one

    def run(self, cycles=None, until=None, limit=None):
        assert until is None
        end = self.m.cycle + int(cycles)
        th = self.m.threads
        while self.m.cycle < end:
            self.step()
            if self.budget is not None and self.m.cycle - self.skipped > self.budget:
                raise AssertionError("the threads are busy for more than %d cycles a bit time on average (cycle %d of "
                                     "%d): wait in a blocking instruction, not in a loop" % (WORK, self.m.cycle, end))
            if (th[0].blocked or not th[0].running) and (th[1].blocked or not th[1].running):
                self._skip(end)
        return True

    @staticmethod
    def _when(t, target, c):
        """The last cycle before which t.now cannot have reached target."""
        n = (target - t.now) & 0xFFFF
        if n == 0 or n >= 0x8000:
            return c
        if not t.period:
            return None
        return c + t.prescale + (n - 1) * t.period

    def _skip(self, end):
        m = self.m
        c = m.cycle
        cr, ser = m.cr, m.ser
        if (cr.cap_armed or cr.queue or cr.rep_active or cr.pf_inflight or m._port_used_prev
                or ser.cfg & 3 in (1, 2) or ser.rx_pipe):
            return
        pad = m.pad()
        level = (pad & 0xFFFF) | ((m.uo_out & 0xFC) << 16)
        if m._pad1 != pad or m._pad2 != pad or m._lvl1 != level or m._lvl2 != level:
            return
        stop = [end]
        stop += [n for n in (mod.next_change() for mod in self.models) if n is not None]
        if ser.cfg & 3 == 3:                             # the SPI engine moves on its owner's ticks
            o = m.threads[ser.owner]
            if o.period:
                stop.append(c + o.prescale)
        for t in m.threads:
            if t.outbox:
                return
            if self.feed[t.tid] and len(t.inbox) < 16:
                stop.append(self._next_push[t.tid])
            if not t.running:
                continue
            ins, ops = ins_decode(m.imem[t.pc & 0x1FF])
            name = ins.name if ins is not None else None
            if name not in self._WAITS:
                return
            if name == "WAITD":
                w = self._when(t, (t.deadline + ops["k"]) & 0xFFFF, c)
            elif name == "DELAY":
                if t.delay_left < 3:
                    return
                w = c + 2 * (t.delay_left - 2)
            else:
                if name.startswith("POP"):
                    if t.inbox:
                        return
                elif name.startswith("WT0") or name.startswith("WT1"):
                    if (level >> ops["pin"]) & 1 == int(name[2]):
                        return
                w = self._when(t, t.deadline, c) if name.endswith("T") else None
            if w is not None:
                stop.append(w)
        d = (min(int(s) for s in stop) - c) & ~1
        if d < 4:
            return
        for t in m.threads:
            if t.running and t.delay_left:
                t.delay_left -= d // 2
            if t.period:
                if d <= t.prescale:
                    t.prescale -= d
                else:
                    rest = d - t.prescale - 1
                    t.now = (t.now + 1 + rest // t.period) & 0xFFFF
                    t.prescale = t.period - 1 - rest % t.period
        m.cycle += d
        self.skipped += d


def host_bytes(pages):
    out = []
    for ident, func, chars in pages:
        out += [len(chars), ident >> 16, (ident >> 8) & 0xFF, ident & 0xFF, func] + list(chars)
    return out + [0xFF]


class Run:
    """One run of the firmware: `sent` a list of transmissions (lists of
    pages) for the encoder, `sends` what the judge's transmitter puts on the
    pager's line."""

    def __init__(self, clk, bps, ident, sent, sends, idle=0, ppm=0.0, path=None, preamble=PREAMBLE,
                 model=None):
        self.clk, self.bps, self.sent, self.preamble = clk, bps, sent, preamble
        T = clk / bps
        self.air = Air(clk, bps, sends, idle, ppm)
        self.due = due_report(self.air, sends, ident)
        self.rig = SkipRig(path or pj.fw_path(FW), clk, max_words=MAX_WORDS,
                           symbols={"BPS": bps, "PAGER_ID": ident, "PREAMBLE": preamble})
        self.rig.add(self.air)
        if model is not None:
            self.rig.add(model)
        for pages in sent:
            self.rig.send(host_bytes(pages))
        tx = sum(START_BITS + preamble + PRE_EXTRA + 34 * len(plan(p)) + TRAIL_BITS for p in sent)
        cycles = int(max(tx * T, self.air.end + REPORT_BITS * T) + 20 * T)
        self.rig.budget = WORK * cycles / T
        self.rig.run(cycles=cycles)
        self.end = self.rig.cycle

    def tx_faults(self, d=None, k=None):
        return check_tx(d or self.rig.edges(TXD), k or self.rig.edges(KEY), self.clk, self.bps, self.sent,
                        self.end, self.preamble)

    def rx_faults(self):
        return check_rx(self.rig.out, self.rig.out_at, self.due)


# ---------------------------------------------------------------- content

def random_ident(rng, frame=None):
    while True:
        i = rng.randrange(1 << 21)
        if frame is not None:
            i = (i & ~7) | frame
        if i >> 3 != (IDLE >> 13) & 0x3FFFF:
            return i


def random_page(rng, n, func=None, ident=None):
    func = rng.randrange(4) if func is None else func
    return (random_ident(rng) if ident is None else ident, func,
            [rng.randrange(16 if func == 0 else 128) for _ in range(n)])


def others(ident, rng):
    """Identities that are not ours but close: another frame, one address
    bit away."""
    return [ident ^ rng.randrange(1, 8), ident ^ (8 << rng.randrange(18))]


def air_pages(rng, ident, lengths):
    """Pages for the pager's line: ours of the given lengths, with other
    pagers' pages between them."""
    pages = []
    for n in lengths:
        if rng.random() < 0.6:
            pages.append(random_page(rng, rng.randrange(0, 12), ident=rng.choice(others(ident, rng))))
        pages.append(random_page(rng, n, ident=ident))
    if rng.random() < 0.7:
        pages.append(random_page(rng, rng.randrange(1, 9), ident=others(ident, rng)[0]))
    return [p for p in pages if p[0] >> 3 != (IDLE >> 13) & 0x3FFFF]


def air_send(rng, pages, gap=None):
    """One of the judge's own legal transmissions of `pages`."""
    while True:
        words = plan(pages, [rng.choice((0, 0, 0, 1, 2, 5)) for _ in pages], tone_direct=True)
        bits = frame_bits(words, rng.randrange(PREAMBLE, PREAMBLE + 120))
        if no_false_sc(bits):
            return (gap if gap is not None else rng.uniform(8, 90), bits)


def abc(s):
    return [ord(c) for c in s]


def groups(name):
    """(pager identity, pages to send per transmission, the judge's
    transmissions, line level between them, ppm of the judge's rate)."""
    rng = random.Random("pocsag " + name)
    ident = random_ident(rng)
    if name == "short":                      # no message, one character, one full codeword; every frame
        sent = [[random_page(rng, n, f, random_ident(rng, fr))
                 for n, f, fr in ((0, 0, 0), (1, 0, 0), (0, 3, 3), (1, 3, 3), (5, 0, 7), (0, 1, 7), (0, 2, 7))]]
        sends = [air_send(rng, air_pages(rng, ident, (0, 1, 5, 0)))]
        return ident, sent, sends, 0, 0.0
    if name == "numeric":
        sent = [[(1234567, 0, [1, 2, 0xD, 3, 4, 5, 6, 0xC, 7, 8, 9]), random_page(rng, 20, 0), random_page(rng, 16, 0)]]
        pages = [random_page(rng, n, 0, ident) for n in (20, 7, 10)]
        return ident, sent, [air_send(rng, pages)], 1, PPM
    if name == "alpha":
        sent = [[(1234567, 3, abc("Keyer")), random_page(rng, 40, 3), random_page(rng, 20, 3), random_page(rng, 9, 1)]]
        pages = [random_page(rng, n, f, ident) for n, f in ((40, 3), (3, 1), (20, 3), (6, 2))]
        return ident, sent, [air_send(rng, pages)], 0, -PPM
    if name == "edges":
        # The first and the last identity; a message whose last codeword is the
        # batch's last (then an idle batch must follow) and an address alone
        # there; messages over one and two SCs.
        a = [(0, 3, abc("ends in the last codeword of the batch 14")[:40]),
             (0x1FFFFF, 2, [])]
        b = [((random_ident(rng) & ~7) | 5, 0, [rng.randrange(16) for _ in range(25)])]     # words 10..15
        c = [(random_ident(rng, 7), 0, []), (random_ident(rng, 7), 3, [])]                 # words 14 and 15
        assert len(plan(b)) == 32 and plan(b)[15] != IDLE and len(plan(c)) == 32
        ident = (ident & ~7) | 7
        pages = [random_page(rng, 30, 3, ident), random_page(rng, 0, 1, ident), random_page(rng, 90, 0, ident)]
        return ident, [a, b, c], [air_send(rng, pages), air_send(rng, [random_page(rng, 4, 0, ident)], 8.37)], 0, PPM
    if name == "long":
        sent = [[random_page(rng, 250, 3), random_page(rng, 249, 0)]]
        pages = [random_page(rng, 300, 3, ident), random_page(rng, 200, 0, ident)]
        return ident, sent, [air_send(rng, pages)], 1, -PPM
    assert name.startswith("random")
    sent = [[random_page(rng, rng.choice((0, rng.randrange(1, 8), rng.randrange(8, 60))))
             for _ in range(rng.randrange(1, 6))] for _ in range(2)]
    sends = [air_send(rng, air_pages(rng, ident, [rng.choice((0, rng.randrange(1, 30))) for _ in range(2)]))
             for _ in range(2)]
    return ident, sent, sends, rng.randrange(2), rng.choice((-PPM, 0.0, PPM))


GROUPS = ("short", "numeric", "alpha", "edges", "long", "random1", "random2", "random3")


def flips(rng, n):
    """A mask of n different wrong bits."""
    return sum(1 << b for b in rng.sample(range(32), n))


def error_cases():
    """{name: (identity, the judge's transmission)}: damaged codewords of the
    pager's own pages, 1 to 5 wrong bits or a burst of up to 11 (KR34.23)."""
    rng = random.Random("pocsag errors")
    out = {}
    ident = random_ident(rng, 2)              # address in codeword 4
    msg = random_page(rng, 34, 3, ident)      # 12 message codewords, 5..16
    after = random_page(rng, 6, 0, ident)
    words = plan([msg, after])
    burst = lambda: ((1 << 10) | (rng.randrange(1 << 9) << 1) | 1) << rng.randrange(22)     # noqa: E731
    cases = {
        # one codeword, then good ones: the message goes on
        "parity_bit": ({6: 1}, {}),
        "check_bit": ({7: 1 << 5}, {}),
        "flag_bit": ({8: 1 << 31}, {}),
        "one_message_bit": ({5: 1 << 20}, {}),
        "two_bits": ({9: flips(rng, 2)}, {}),
        "three_bits": ({10: flips(rng, 3)}, {}),
        "four_bits": ({11: flips(rng, 4)}, {}),
        "five_bits": ({12: flips(rng, 5)}, {}),
        "burst": ({13: burst()}, {}),
        "bad_good_bad": ({6: flips(rng, 1), 8: flips(rng, 2), 10: burst()}, {}),
        # two in a row: the message is given up, the next page is received
        "two_in_a_row": ({8: flips(rng, 1), 9: flips(rng, 2)}, {}),
        "two_at_once": ({5: flips(rng, 3), 6: flips(rng, 4)}, {}),
        "two_over_the_sc": ({15: flips(rng, 1), 16: flips(rng, 1)}, {}),
        "three_in_a_row": ({9: flips(rng, 2), 10: flips(rng, 1), 11: burst()}, {}),
        # the idle that should have ended the message; the page's own address
        "bad_end": ({17: flips(rng, 2)}, {}),
        "bad_address": ({4: flips(rng, 1)}, {}),
        "bad_address_parity": ({4: 1}, {}),
    }
    for name, (masks, scm) in cases.items():
        out[name] = (ident, words, masks, scm, 0)
    # the SC of the second batch lost inside a message; a later batch brings
    # the pager back
    far = [random_page(rng, 60, 3, ident), random_page(rng, 6, 3, ident), random_page(rng, 12, 0, ident)]
    out["lost_sc"] = (ident, plan(far, [0, 12, 0]), {}, {1: flips(rng, 3)}, 0)
    out["lost_sc_far"] = (ident, plan(far, [0, 12, 0]), {}, {1: flips(rng, 9)}, 0)
    # the pager comes in after the first SC
    late = [random_page(rng, 10, 0, ident), random_page(rng, 10, 3, ident)]
    out["late_start"] = (ident, plan(late, [0, 9]), {}, {}, PREAMBLE + 32 + 77)
    res = {}
    for name, (i, w, masks, scm, skip) in out.items():
        assert all(not cw_ok(w[k] ^ v) for k, v in masks.items()), name
        bits = frame_bits(w, PREAMBLE, masks, scm)[skip:]
        assert no_false_sc(bits), name
        res[name] = (i, bits)
    return res


ERRORS = error_cases()


# ---------------------------------------------------------------- the firmware

def hexs(out):
    return bytes(out).hex(" ")


SYMS = ({}, {"BPS": 1200}, {"BPS": 512}, {"BPS": 1200, "PAGER_ID": 0x1FFFFF}, {"PREAMBLE": RTL_PREAMBLE})


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pocsag_fits(clk_hz):
    for syms in SYMS:
        _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, syms, MAX_WORDS)
        assert words <= MAX_WORDS
    pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, {"PREAMBLE": RTL_PREAMBLE}, MAX_WORDS)
    for syms in SYMS[:2]:
        ok, report = pj.check_timing(pj.fw_path(FW), clk_hz, syms)
        assert ok, report
        bad = [s for s in report.splitlines() if s.split() and s.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
        assert not bad, "\n".join(bad)


def test_pocsag_default_clock():
    """No -D at all: the file's own CLK_HZ is 60 MHz and its rate 512."""
    with open(pj.fw_path(FW)) as f:
        src = f.read()
    words, syms, _ = pj.keyerasm.assemble(src)
    assert syms.get("CLK_HZ") == 60_000_000 and syms.get("BPS") == 512 and syms.get("PREAMBLE") == PREAMBLE
    assert syms.get("PAGER_ID") == 1234567
    same, _, _ = pj.assemble(pj.fw_path(FW), 60_000_000, {"BPS": 512}, MAX_WORDS)
    assert pj.keyerasm.to_list(words) == same


# every group at both clocks and rates; the last two random ones at one rate a clock
DECODES = [(g, b, c) for g in GROUPS for b in RATES for c in pj.CLOCKS
           if g not in ("random2", "random3") or (b == 512) == (c == pj.CLOCKS[0])]


@pytest.mark.parametrize("group,bps,clk_hz", DECODES)
def test_pocsag_decodes(group, bps, clk_hz):
    ident, sent, sends, idle, ppm = groups(group)
    r = Run(clk_hz, bps, ident, sent, sends, idle, ppm)
    assert not r.tx_faults(), "\n".join(r.tx_faults())
    assert not r.rx_faults(), "\n".join(r.rx_faults())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("bps", RATES)
def test_pocsag_timing(clk_hz, bps):
    """The limits of check_tx, reported in numbers: the mean rate over the
    whole transmission within 1 part in 10^5 (KR34.21), every edge on the
    grid, the key around the data."""
    ident, sent, sends, idle, ppm = groups("numeric")
    r = Run(clk_hz, bps, ident, sent, sends, idle, ppm)
    e = [x for x in r.rig.edges(TXD) if x[0] > 0]
    assert len(e) > PREAMBLE, "%d edges on the data line" % len(e)
    T = clk_hz / bps
    n = round((e[-1][0] - e[0][0]) / T)
    rate = n * T / (e[-1][0] - e[0][0]) - 1
    assert abs(rate) <= PPM + 2 * SLACK / (n * T), "the bit rate is off by %.2e" % rate
    assert not r.tx_faults(), "\n".join(r.tx_faults())


@pytest.mark.parametrize("name", sorted(ERRORS))
def test_pocsag_errors(name):
    ident, bits = ERRORS[name]
    sent = [[(77, 3, abc("ok"))]]
    r = Run(pj.CLOCKS[0], 1200, ident, sent, [(9.5, bits)])
    assert not r.rx_faults(), "\n".join(r.rx_faults())
    assert not r.tx_faults(), "\n".join(r.tx_faults())


# ---------------------------------------------------------------- broken copies

def broken_copies(d, k, clk, bps, preamble=PREAMBLE):
    """{name: (data edges, key edges)}: edits of the recording of one
    transmission, each wrong for any firmware TASK.md allows. They are placed
    from the recording's first edge, its own bit edges and the limits."""
    T = clk / bps
    up = next(c for c, v in k if v and c > 0)
    down = next(c for c, v in k if not v and c > up)
    e = [x for x in d if x[0] > 0]
    t0, end = e[0][0], e[-1][0]
    at = {round((c - t0) / T): c for c, _ in e}          # bit number -> the recorded edge there
    _, bits, _, _ = edges_to_bits(e, T)
    pre = next(i for i in range(len(bits)) if bits_word(bits[i:i + 32]) == SC)

    def edge(n):
        return at.get(n, int(round(t0 + n * T)))

    def flip(*ns):
        out = d
        for n in ns:
            out = pj.invert(out, edge(n), edge(n + 1))
        return out

    def move(n, to):
        return [(to if c == at[n] else c, v) for c, v in d]

    body = pre + 32
    first = next(i for i in range(16) if bits_word(bits[body + 32 * i:body + 32 * i + 32]) != IDLE)
    a = body + 32 * first                                # the first address codeword
    far = max(n for n in at if n <= pre)                 # an edge at the preamble's end
    lim = SLACK + PPM * far * T
    last = max(at)
    dkey = [(0, 0), (up, 1), (down, 0)]
    drop = pre - preamble + 1                            # leaves preamble - 1 bits or preamble - 2
    drop += drop & 1
    cut = {
        "a wrong function bit": (flip(a + 20), k),
        "a wrong address bit": (flip(a + 3), k),
        "a wrong message bit": (flip(a + 32 + 9), k),
        "a wrong check bit": (flip(a + 25), k),
        "a wrong parity bit": (flip(a + 31), k),
        "a wrong SC bit": (flip(pre + 11), k),
        "a wrong preamble bit": (flip(200 if preamble > 200 else 10), k),
        "an edge too late": (move(far, int(t0 + far * T + lim) + 2), k),
        "an edge too early": (move(far, int(t0 + far * T - lim) - 2), k),
        "a key that falls late": (d, [(0, 0), (up, 1), (int(end + TRAIL_BITS * T) + SLACK + 2, 0)]),
        "a key that falls early": (d, [(0, 0), (up, 1), (end - SLACK - 2, 0)]),
        "a key that rises late": (d, [(0, 0), (t0 + SLACK + 2, 1), (down, 0)]),
        "a short preamble": ([(0, 0)] + [x for x in e if x[0] >= edge(drop)],
                             [(0, 0), (edge(drop), 1), (down, 0)]),
        "a missing last bit": ([x for x in d if x[0] != end] + [(edge(last - 1), 0)], dkey),
    }
    # the whole recording slower or faster than 1 in 10^5 by more than the slack
    rel = PPM + (2 * SLACK + 8) / (last * T)
    for name, s in (("a slow rate", 1 + rel), ("a fast rate", 1 - rel)):
        cut[name] = ([(0, 0)] + [(int(round(t0 + round((c - t0) / T) * T * s)), v) for c, v in e],
                     [(0, 0), (min(up, t0), 1), (int(round(t0 + last * T * s)) + 1, 0)])
    return cut


BROKEN_SENT = [[(1234567, 3, abc("Keyer")), (765432, 0, [1, 2, 3])]]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pocsag_broken(clk_hz):
    r = Run(clk_hz, 1200, 5, BROKEN_SENT, [])
    assert not r.tx_faults(), "\n".join(r.tx_faults())
    for name, (d, k) in broken_copies(r.rig.edges(TXD), r.rig.edges(KEY), clk_hz, 1200).items():
        assert r.tx_faults(d, k), "%s: no fault seen" % name


# ---------------------------------------------------------------- self-checks, no firmware

def device(sent, clk, bps, ppm=0.0, jitter=0, lead=0.0, trail=0.0, extra=0, wait=3.0, preamble=PREAMBLE,
           words=None):
    """The judge's own transmitter as edge lists (data, key, end): `jitter`
    cycles on every edge but the first ("alt": in turn early and late),
    lead and trail in bits (or "min": the slack before the data's edge)."""
    T = clk / bps
    d, k = [(0, 0)], [(0, 0)]
    t = 0
    for pages in sent:
        t0 = int(t + wait * T)
        bits = frame_bits(words or plan(pages), preamble + extra)
        step = T * (1 + ppm)
        n = 0
        for i, b in enumerate(bits + [0]):
            if b != d[-1][1]:
                j = 0 if n == 0 else (jitter if jitter != "alt" else (SLACK if n & 1 else -SLACK))
                x = t0 + i * step
                # rounded towards the grid, so the edge stays inside the limit
                y = x + j
                d.append((int(y) if y > t0 + i * T else -int(-y // 1), b))
                n += 1
        end = d[-1][0]
        k += [(t0 - int(lead * T) if lead != "min" else t0 + SLACK, 1),
              (end + int(trail * T) if trail != "min" else end - SLACK, 0)]
        t = k[-1][0]
    return d, k, int(t + 5 * T)


# right devices at both ends and in the middle of every limit
DEVICES = [
    dict(),
    dict(ppm=PPM, jitter=SLACK, lead=LEAD_BITS, trail=TRAIL_BITS, extra=PRE_EXTRA, wait=START_BITS),
    dict(ppm=-PPM, jitter=-SLACK, lead="min", trail="min", extra=0, wait=1.0),
    dict(ppm=PPM, jitter=-SLACK, lead=1.0, trail=0.5, extra=1, wait=10.0),
    dict(ppm=-PPM, jitter=SLACK, lead=0.0, trail=0.0, extra=33, wait=2.5),
    dict(ppm=0.0, jitter="alt", lead=0.3, trail=0.9, extra=32, wait=5.0),
]


def test_pocsag_selfcheck_vectors():
    """The source prints two codewords, tables 1 and 2, bit by bit; both are
    codewords of the code of its 1.4, which the source says of the idle one."""
    t1 = "0111110011010010" "0001010111011000"
    t2 = "0111101010001001" "1100000110010111"
    assert SC == int(t1, 2) and IDLE == int(t2, 2)
    assert codeword(IDLE >> 11) == IDLE and codeword(SC >> 11) == SC
    assert GEN == sum(1 << e for e in (10, 9, 8, 6, 5, 3, 0))
    # the whole 31-bit block divides by the generator (1.4)
    for w in (IDLE, SC, codeword(0x155555), codeword(1)):
        r = w >> 1
        for i in range(30, 9, -1):
            if (r >> i) & 1:
                r ^= GEN << (i - 10)
        assert r == 0 and bin(w).count("1") % 2 == 0
    # table 3: "1" is bits 4321 = 0001, sent bit 1 first
    assert word_bits(message_words(0, [1, 2, 4, 8, 0xB])[0])[1:21] == [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
                                                                       1, 1, 0, 1]
    # Hamming distance 6 (KR34.22): no wrong pattern of 1 to 5 bits is a
    # codeword. An odd number breaks the parity; 2 and 4 bits are two single
    # bits, or two pairs, with the same syndrome, and there are none.
    syn = []
    for b in range(32):
        w = 1 << b
        syn.append(((bch(w >> 11) << 1) ^ (w & 0x7FE)) | (bin(w).count("1") & 1))
    assert all(s & 1 for s in syn) and len(set(syn)) == 32
    assert len({syn[i] ^ syn[j] for i in range(32) for j in range(i)}) == 32 * 31 // 2
    # the examples printed in TASK.md
    assert ["%08X" % w for w in [address_word(1234567, 3)] + message_words(3, abc("Keyer"))] == TASK_ALPHA
    assert ["%08X" % w for w in [address_word(1234567, 0)] + message_words(0, [1, 2, 0xD, 3, 4, 5, 6])] == TASK_NUM


TASK_ALPHA = ["4B5A1A25", "E9A7384C", "E9A70305"]
TASK_NUM = ["4B5A0780", "C25E14C5", "D3199BCD"]


@pytest.mark.parametrize("clk_hz,bps", [(c, b) for c in pj.CLOCKS for b in RATES] + [(RTL_CLK_HZ, 512)])
def test_pocsag_selfcheck_model(clk_hz, bps):
    """Right transmitters at the ends and in the middle of every limit pass;
    each broken copy of each of them is caught."""
    for dev in DEVICES:
        for sent in (BROKEN_SENT, BROKEN_SENT + [[(9, 2, [])]]):
            d, k, end = device(sent, clk_hz, bps, **dev)
            assert not check_tx(d, k, clk_hz, bps, sent, end), (dev, check_tx(d, k, clk_hz, bps, sent, end))
        d, k, end = device(BROKEN_SENT, clk_hz, bps, **dev)
        for name, (bd, bk) in broken_copies(d, k, clk_hz, bps).items():
            assert check_tx(bd, bk, clk_hz, bps, BROKEN_SENT, end + 2 * clk_hz // bps), (name, dev)


@pytest.mark.parametrize("group", GROUPS)
def test_pocsag_selfcheck_content(group):
    """Every group's transmissions pass on a right transmitter; the reference
    pager, given the edges of the judge's line, reports the pages."""
    clk = pj.CLOCKS[0]
    ident, sent, sends, idle, ppm = groups(group)
    d, k, end = device(sent, clk, 1200, ppm=PPM)
    assert not check_tx(d, k, clk, 1200, sent, end)
    air = Air(clk, 1200, sends, idle, ppm)
    due = due_report(air, sends, ident)
    assert due, "nothing for the pager in this group"
    # back from the wire: the sent bits are the levels between the edges
    lv, i = [], 0
    for n, (_, bits) in enumerate(sends):
        for j in range(len(bits)):
            t = air.starts[n] + (j + 0.5) * clk / 1200
            while i + 1 < len(air.edges) and air.edges[i + 1][0] <= t:
                i += 1
            lv.append(air.edges[i][1])
    assert lv == [b for _, bits in sends for b in bits]
    want = []
    for _, bits in sends:                     # the pages of an undamaged line, read by the other decoder
        at = next(i for i in range(len(bits)) if bits_word(bits[i:i + 32]) == SC)
        _, words, _ = read_transmission(bits, at)
        pages, _, faults = read_transmission(bits, at)
        assert not [f for f in faults if "straight after" not in f], faults
        want += report_of([(a, f, characters(f, b)[0]) for a, f, b in pages], ident)
    assert [b for b, _ in due] == want
    out = {0: [], 1: want}
    at = {0: [], 1: [int(c) for _, c in due]}
    assert not check_rx(out, at, due)
    assert check_rx({0: [], 1: want[:-1]}, at, due) and check_rx({0: want[:1], 1: want}, at, due)
    assert check_rx(out, {0: [], 1: at[1][:-1] + [at[1][-1] + 2]}, due)


def test_pocsag_selfcheck_wrong_encoders():
    """Encoders with one misreading of the source each are refused."""
    clk, bps = pj.CLOCKS[0], 512
    pages = [(1234567, 3, abc("Keyer")), (1234567, 0, [1, 2, 3, 4, 5, 6]), (6, 1, [])]
    right = plan(pages)
    d, k, end = device([pages], clk, bps)
    assert not check_tx(d, k, clk, bps, [pages], end)

    def swap(words, f):
        return [w if w == IDLE else f(w) for w in words]

    def rebuild(f):
        """The same places, the message codewords made by f(func, chars)."""
        out, queue = [], []
        for w in right:
            if w != IDLE and w >> 31 == 0:
                p = pages[sum(1 for x in out if x != IDLE and x >> 31 == 0)]
                queue = f(p[1], p[2])
            out.append(queue.pop(0) if w >> 31 else w)
        return out

    def msb_first(func, chars):
        n = 4 if func == 0 else 7
        return message_words(func, [int(format(c, "0%db" % n)[::-1], 2) for c in chars])

    def null_fill(func, chars):
        return message_words(func, chars + [0] * (-len(chars) % 5) if func == 0 else chars)

    a = next(i for i, w in enumerate(right) if w != IDLE)
    wrong = {
        "parity odd": swap(right, lambda w: w ^ 1),
        "check bits inverted": swap(right, lambda w: w ^ 0x7FE),
        "no parity": swap(right, lambda w: w & ~1),
        "characters most significant bit first": rebuild(msb_first),
        "numeric filled with 0": rebuild(null_fill),
        "the wrong frame": right[2:] + [IDLE, IDLE],
        "the second half of the frame": [IDLE] + right[:-1],
        "no idle after a message": [w for i, w in enumerate(right) if i != a + 3] + [IDLE],
        "a batch short": right[:-16],
        "a batch too many": right + [IDLE] * 16,
        "one codeword short": right[:-1],
    }
    for name, words in wrong.items():
        assert words != right, name
        d, k, end = device([pages], clk, bps, words=words)
        assert check_tx(d, k, clk, bps, [pages], end), name


def test_pocsag_selfcheck_errors():
    """The reference pager on the damaged transmissions, against what TASK.md
    says in words."""
    rep = {n: [b for b, _ in pager(bits, i)] for n, (i, bits) in ERRORS.items()}
    whole = rep["bad_address"]                            # only the second page is left
    assert whole[0] == 0x80 and whole[-1] == 0xC0 and len(whole) == 12 and rep["bad_address_parity"] == whole
    for n in ("parity_bit", "check_bit", "flag_bit", "one_message_bit", "two_bits", "three_bits", "four_bits",
              "five_bits", "burst"):
        r = rep[n]
        assert r.count(0xE0) == 1 and 0xC1 not in r and r.count(0xC0) == 2 and r[-12:] == whole, n
        assert len(r) == 1 + 34 + 1 + 1 + 12, n           # 34 characters: 238 of 240 bits
    assert rep["bad_good_bad"].count(0xE0) == 3
    clean = [b for b in rep["parity_bit"] if b != 0xE0]
    # codeword 8 spoiled, 9 too: 0xE0 after the three good ones, 0xC1 for the second
    r = rep["two_in_a_row"]
    assert r[:1 + 60 // 7] == clean[:1 + 60 // 7] and r[9] == 0xE0 and r[9 + 1 + 80 // 7 - 60 // 7] == 0xC1
    assert r[-12:] == whole and r.count(0xC1) == 1 and len(r) == 1 + 80 // 7 + 1 + 1 + 12
    assert rep["two_at_once"][:2] == [0x83, 0xE0] and rep["two_at_once"][4] == 0xC1 and len(rep["two_at_once"]) == 17
    assert rep["two_over_the_sc"].count(0xC1) == 1 and rep["two_over_the_sc"][-12:] == whole
    assert rep["three_in_a_row"].count(0xC1) == 1 and rep["three_in_a_row"].count(0xE0) == 1
    assert rep["bad_end"].count(0xE0) == 1 and rep["bad_end"].count(0xC0) == 2
    for n in ("lost_sc", "lost_sc_far"):
        r = rep[n]
        assert r.count(0xC1) == 1 and r[0] == 0x83 and r[r.index(0xC1) + 1] in (0x80, 0x83) and r[-1] == 0xC0, n
    assert rep["late_start"][0] == 0x83 and rep["late_start"].count(0xC0) == 1
    assert len({tuple(r) for r in rep.values()}) >= 14


GENERIC = """; exercises every wait SkipRig jumps over; no protocol
        .equ CLK_HZ, 1000000
        rds  r0
        andi r0, 0x40
        bne  other
        start
        ldi  r1, 201
        sett r1
        ldi  r3, 9
loop:   waitd 3
        set  uo2
        delay 40
        clr  uo2
        setd 5
        wtrt ui3
        bcs  none
        set  uo3
        waitd 2
        clr  uo3
none:   popnb r2
        push r2
        djnz r3, loop
        pop  r4
        push r4
        setd 200
        popt r4
        wt0  ui3
        wt1  ui3
        set  uo4
        halt
other:  ldw  r1, 1777
        sett r1
o1:     wtf  ui3
        set  uo5
        setd 0
        waitd 1
        clr  uo5
        delay 255
        bra  o1
"""


def test_pocsag_selfcheck_skip(tmp_path):
    """SkipRig and the plain Rig give the same recording, outputs, output
    times and end state for a program that uses the waits."""
    p = tmp_path / "generic.s"
    p.write_text(GENERIC)
    for seed in range(4):
        rng = random.Random(seed)
        bits = [rng.randrange(2) for _ in range(60)]
        res = []
        for cls in (pj.Rig, SkipRig):
            rig = cls(str(p), 1_000_000, host_gap=700)
            air = Air(1_000_000, 1200, [(3.3, bits)], idle=seed & 1)
            rig.add(air)
            rig.send([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11])
            rig.run(cycles=90_001 + seed)
            th = [(t.pc, t.regs, t.now, t.prescale, t.deadline, t.delay_left, t.blocked, t.running)
                  for t in rig.m.threads]
            res.append((rig.trace, rig.out, rig.out_at, th, rig.cycle))
        assert res[0] == res[1]
        assert rig.skipped > 45_000 and len(rig.trace) > 40


class Puppet:
    """A right device in place of a firmware: drives data and key from edge
    lists and puts report bytes in outbox 1 (20 cycles before they are due: the
    harness takes one a cycle), on a machine that is halted."""

    def __init__(self, d, k, due):
        ev = [(c, 0, (TXD, v)) for c, v in d if c] + [(c, 0, (KEY, v)) for c, v in k if c]
        self.ev = sorted(ev + [(int(c) - 20, 1, b) for b, c in due], key=lambda e: e[0])
        self.i = 0

    def next_change(self):
        return self.ev[self.i][0] - 1 if self.i < len(self.ev) else None

    def __call__(self, rig):
        while self.i < len(self.ev) and rig.cycle >= self.ev[self.i][0] - 1:
            _, what, v = self.ev[self.i]
            self.i += 1
            if what:
                rig.m.threads[1].outbox.append(v)
            else:
                rig.m._pinwrite(*v)


@pytest.mark.parametrize("dev", range(len(DEVICES)))
def test_pocsag_selfcheck_run(dev, tmp_path):
    """The whole of a run, and rtl_case with its check, pass with a right
    device on the pins, and fail when one bit or one report byte is wrong."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk, bps = pj.CLOCKS[dev % 2], RATES[dev // 2 % 2]
    ident, sent, sends, idle, ppm = groups("random3")
    due = due_report(Air(clk, bps, sends, idle, ppm), sends, ident)
    d, k, _ = device(sent, clk, bps, **DEVICES[dev])
    r = Run(clk, bps, ident, sent, sends, idle, ppm, str(null), model=Puppet(d, k, due))
    assert not r.tx_faults() and not r.rx_faults(), (r.tx_faults(), r.rx_faults())
    r = Run(clk, bps, ident, sent, sends, idle, ppm, str(null), model=Puppet(d, k, due[1:]))
    assert r.rx_faults()

    case = rtl_case(RTL_CLK_HZ)
    d, k, _ = device([RTL_SENT], RTL_CLK_HZ, 512, preamble=RTL_PREAMBLE, **DEVICES[dev])
    a = next(c for c, v in d if v)
    T = RTL_CLK_HZ / 512
    x = int(a + (RTL_PREAMBLE + DEVICES[dev].get("extra", 0) + 32 + 32 + 9.5) * T)
    air = case["models"][0]
    rep = [(b, air.end - 2000 + 5 * i) for i, b in enumerate(RTL_REPORT)]
    for wrong in (False, True):
        for nr, bad in ((rep, wrong), (rep[:-1], True)):
            rig = pj.Rig(str(null), case["clk_hz"], host_gap=0)
            for f in rtl_case(RTL_CLK_HZ)["models"]:
                rig.add(f)
            rig.add(Puppet(pj.invert(d, x, x + int(T)) if wrong else d, k, nr))
            rig.run(cycles=case["cycles"])
            if bad:
                with pytest.raises(AssertionError):
                    case["check"](rig)
            else:
                case["check"](rig)


def test_pocsag_selfcheck_budget(tmp_path, monkeypatch):
    """A firmware that polls in a loop is stopped with a message."""
    monkeypatch.setitem(globals(), "WORK", 300)
    p = tmp_path / "poll.s"
    p.write_text("a:      bp0  ui3, a\n        bra  a\n")
    with pytest.raises(AssertionError, match="busy for more than"):
        Run(pj.CLOCKS[0], 1200, 5, [[(9, 2, [])]], [], path=str(p))


def test_pocsag_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    ident, sent, sends, idle, ppm = groups("short")
    r = Run(pj.CLOCKS[0], 1200, ident, sent, sends, idle, ppm, path=str(null))
    assert r.tx_faults() and r.rx_faults()
    case = rtl_case()
    rig = pj.Rig(str(null), case["clk_hz"], host_gap=0)
    rig.run(cycles=2000)
    with pytest.raises(AssertionError):
        case["check"](rig)


# ---------------------------------------------------------------- the RTL run

RTL_ID = 1234560                    # frame 0
RTL_SENT = [(1111112, 3, abc("Keyer")), (2000002, 1, [])]        # frames 0 and 2


RTL_REPORT = [0x83] + abc("Hi! 73") + [0, 0, 0xC0]        # six characters and 40 bits: two Nulls


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """Both directions at once with a 32-bit preamble (the symbol PREAMBLE),
    ended once the first six codewords are out. At RTL_CLK_HZ a bit at 512
    bit/s is 512 cycles."""
    T = clk_hz / 512
    ident = RTL_ID
    words = plan([(ident, 3, abc("Hi! 73"))])[:6]
    bits = frame_bits(words, RTL_PREAMBLE)
    air = Air(clk_hz, 512, [(4.3, bits)], idle=1)
    want = RTL_REPORT
    assert want == [b for b, _ in pager(bits, ident)]
    codewords = 5
    n_bits = START_BITS + RTL_PREAMBLE + PRE_EXTRA + 32 * (1 + codewords) + 2
    cycles = int(max(n_bits * T, air.end + REPORT_BITS * T + 6000)) + 3000

    def check(rig):
        d, k = rig.edges(TXD), rig.edges(KEY)
        assert any(v for _, v in d), "nothing on the data line"
        faults = check_tx(d, k, rig.clk_hz, 512, [RTL_SENT], cycles, RTL_PREAMBLE, cut=True)
        assert not faults, "\n".join(faults)
        _, got, _, _ = edges_to_bits([x for x in d if x[0] > 0], rig.clk_hz / 512, cycles)
        pages, seen, _ = read_transmission(got, RTL_PREAMBLE, cut=True)
        assert len(seen) >= codewords and [p[:2] for p in pages] == [p[:2] for p in RTL_SENT], (len(seen), pages)
        assert characters(3, pages[0][2])[0] == RTL_SENT[0][2], pages[0]
        faults = check_rx(rig.out, None, [(b, 0) for b in want])
        assert not faults, "\n".join(faults)

    try:
        _, _, used = pj.assemble(pj.fw_path(FW), clk_hz, {"PREAMBLE": RTL_PREAMBLE}, MAX_WORDS)
    except (OSError, ValueError, pj.keyerasm.AsmError):
        used = MAX_WORDS
    return dict(fw=FW, clk_hz=clk_hz, symbols={"BPS": 512, "PREAMBLE": RTL_PREAMBLE, "PAGER_ID": ident},
                inbox=host_bytes(RTL_SENT), models=[air], cycles=cycles,
                pins={"data": TXD, "key": KEY, "rx": RXD}, max_words=256 if used <= 256 else 512,
                drain=True, check=check)


def test_pocsag_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 190_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
