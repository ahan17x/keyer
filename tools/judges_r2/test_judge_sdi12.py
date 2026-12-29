"""Hidden judge of round 2, R2-38: `sdi12`, an SDI-12 (Version 1.4) sensor.

The firmware is the sensor's side of the bus: it hears breaks and commands on
RXD and answers on TXD while DE is 1. This file plays the data recorder (and,
over the FIFOs, the sensor's application), records the three pads and reads
the recording with its own decoder, written from the SDI-12 specification
(facts.md, KR38.*). RXD carries what the bus carries, the sensor's own
characters included. On all three pads 1 is marking (the line's low voltage).

- fits: 60 and 50 MHz, at most 512 words, keyerasm --check-timing clean;
- decodes: the conversation read from the edges is the one that was meant,
  both ways, and the outbox holds the commands; sigrok's uart decoder reads
  the same characters on TXD;
- timing: the limits of the specification's section 7, on the edges;
- errors: bad parity, bad stop bit, cut commands, other addresses, short
  breaks, short marking, the 100 ms timeout, an aborted measurement;
- broken: edited copies of the recording are refused, each for its reason;
- self-checks: the specification's worked examples, a Python sensor at both
  ends and in the middle of every limit, a firmware that only halts.
"""

import bisect
import collections
import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/sdi12.s"
RXD, TXD, DE = 11, 21, 22           # ui3, uo5, uo6
BAUD = 1200                         # KR38.1
RTL_CLK_HZ = 960_000                # 800 cycles a bit: the long runs and the RTL run
LOW = RTL_CLK_HZ

# Limits, in ms (TASK.md section 5)
START_MAX = 15.40                   # end of '!' to the first start bit
MARK_MIN = 7.93                     # marking before the first start bit
GAP_MAX = 1.66                      # between characters, no tolerance
RELEASE_MAX = 7.90                  # DE = 0 after the last stop bit
EDGE_TOL = 0.04                     # every edge of a character
READY_MAX = 20.0                    # ready byte to the service request's start bit
DE_EARLIEST = 9.25                  # bits after the start edge of '!'
LENGTH_MAX = (380.4, 780.4, 810.4)  # whole response

CR, LF, NAK, CAN = 0x0D, 0x0A, 0x15, 0x18
END, END_CRC, END_MEAS, NO_ANSWER, READY = b"\x0d", b"\x03", b"\x05", b"\x15", b"\x06"
ADDRS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


# ------------------------------------------------------ the check, KR38.20-21

def crc16(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def crc_text(text):
    c = crc16(text.encode("ascii"))
    return "".join(chr(0x40 | v) for v in (c >> 12, (c >> 6) & 0x3F, c & 0x3F))


def char_bits(byte, perr=False, ferr=False):
    """Start, 7 data bits least significant first, even parity, stop."""
    d = [(byte >> i) & 1 for i in range(7)]
    return [0] + d + [(sum(d) & 1) ^ int(perr)] + [0 if ferr else 1]


# ------------------------------------------------------ a scripted conversation

class Session:
    """The recorder's script, and what has to come of it."""

    def __init__(self, addr, seed):
        self.rng = random.Random(seed)
        self.addr0 = self.addr = addr
        self.steps = []             # what Bench does
        self.expect = []            # what the decoder has to read
        self.outbox = []            # what thread 0's outbox has to hold
        self.records = []           # the application's records, in order

    def _gaps(self, n):
        r = self.rng
        return [0.0 if r.random() < 0.3 else r.uniform(0, 1.6) for _ in range(n)]

    def _gap(self):
        return self.rng.uniform(17, 60)

    def brk(self, ms=None, mark=None, gap=None):
        """A break and the marking after it (the gap of the next step)."""
        r = self.rng
        self.steps.append(("low", self._gap() if gap is None else gap, r.uniform(12.1, 18) if ms is None else ms))
        self.expect.append(("break",))
        self.mark = r.uniform(8.4, 30) if mark is None else mark
        return self

    def noise(self, ms, gap=None):
        self.steps.append(("low", self._gap() if gap is None else gap, ms))
        self.expect.append(("noise",))
        return self

    mark = None

    def raw(self, chars, gap=None):
        """Characters from the recorder's side of the bus: (byte, perr, ferr)."""
        if gap is None:
            gap = self.mark if self.mark is not None else self._gap()
        self.mark = None
        self.steps.append(("chars", gap, list(chars), self._gaps(len(chars)), self.rng.uniform(0.99, 1.01)))
        self.expect.append(("cmd", tuple(chars)))
        return self

    def _answer(self, text, crc=False, kind="cmd"):
        full = text + (crc_text(text) if crc else "") + "\r\n"
        self.steps.append(("rsp", kind))
        body = len(text) - 1
        cap = LENGTH_MAX[0] if body <= 35 else LENGTH_MAX[2 if crc else 1]
        self.expect.append(("rsp", full, kind, cap, crc))

    def cmd(self, text, body=None, end=END, gap=None):
        """A command to this sensor. body: the application's record; None for
        the three commands the firmware answers alone."""
        self.raw([(ord(c), False, False) for c in text], gap)
        self.outbox += text.encode("ascii")
        if body is None:
            if text[1] == "A":
                self.addr = text[2]
            self._answer(self.addr)
        elif end == NO_ANSWER:
            self.records.append(NO_ANSWER)
        else:
            self.records.append(body.encode("ascii") + end)
            self._answer(self.addr + body, end == END_CRC)
        return self

    def ignored(self, text, gap=None):
        """Characters the sensor must neither answer nor report."""
        return self.raw([(ord(c), False, False) for c in text], gap)

    def bad(self, text, at, stop=False, gap=None):
        """A command whose character `at` has a wrong parity (or stop) bit."""
        self.raw([(ord(c), i == at and not stop, i == at and stop) for i, c in enumerate(text)], gap)
        if at:
            self.outbox += text[:at].encode("ascii") + bytes([NAK])
        return self

    def cut(self, text, gap=None):
        """A command that stops before its '!'."""
        self.raw([(ord(c), False, False) for c in text], gap)
        self.outbox += text.encode("ascii") + bytes([NAK])
        return self

    def ready(self, ms):
        """The measurement is done `ms` after the last response: the service
        request, KR38.24."""
        self.steps.append(("ready", ms))
        self._answer(self.addr, kind="srq")
        return self

    def abort(self, ms=None, mark=None, gap=None):
        """A break while a measurement runs, KR38.25."""
        self.brk(ms, mark, gap)
        self.outbox.append(CAN)
        return self

    def inbox(self):
        return self.addr0.encode("ascii") + b"".join(self.records)


class Bench:
    """The recorder and the application, as a model on the Rig interface.
    live: the application answers a command when it reads its '!' in the
    outbox (0 to 3 ms later). Otherwise its records are in the inbox from the
    start, and nothing here touches the FIFOs."""

    def __init__(self, sess, clk_hz, live, lead_ms=3.0):
        self.s, self.live = sess, live
        self.ms = clk_hz / 1000.0
        self.T = clk_hz / BAUD
        self.poll = max(1, int(clk_hz // 240_000))
        self.next = 0
        self.offset = 0
        self.lines = collections.deque()        # (cycle, level) still to come
        self.level = 1
        self.shown = None
        self.ref = lead_ms * self.ms            # end of the last thing on the bus
        self.i = 0
        self.stage = None
        self.busy = 0.0
        self.resp_end = None
        self.last_tx = 1
        self.seen_de = False
        self.records = collections.deque(sess.records)
        self.rng = random.Random(len(sess.steps))
        self.scanned = 0
        self.cmd = b""
        self.host = collections.deque()          # (cycle, bytes)
        self.ready_at = []
        self.problem = None
        self.done = False

    def _load(self):
        """The line changes of the step now starting."""
        st = self.s.steps[self.i]
        t = max(self.ref, 0) + st[1] * self.ms
        if st[0] == "low":
            self.lines.append((t, 0))
            t += st[2] * self.ms
            self.lines.append((t, 1))
        else:
            T = self.T * st[4]
            for (b, pe, fe), g in zip(st[2], st[3]):
                for k, v in enumerate(char_bits(b, pe, fe)):
                    self.lines.append((t + k * T, v))
                end = t + 10 * self.T            # as TASK.md counts it
                t += 10 * T + g * self.ms
                if fe:
                    self.lines.append((t, 1))
                    t += 2 * T
                    end = t
            t = end
        self.ref = t

    def _application(self, rig, now):
        out = rig.out[0]
        while self.scanned < len(out):
            b = out[self.scanned]
            self.scanned += 1
            if b in (NAK, CAN):
                self.cmd = b""
                continue
            self.cmd += bytes([b])
            if b == 0x21:
                c, self.cmd = self.cmd, b""
                if len(c) > 2 and c[1:2] != b"A" and self.records:
                    self.host.append((now + self.rng.uniform(0, 3) * self.ms, self.records.popleft()))
        while self.host and self.host[0][0] <= now:
            rig.send(self.host.popleft()[1])

    def __call__(self, rig):
        if rig.m.cycle < self.offset + self.next:       # rig.cycle, without its cost, most of the time
            return
        now = rig.cycle
        self.offset = rig.m.cycle - now
        if now < self.next:
            return
        self.next = now + self.poll
        while self.lines and self.lines[0][0] <= now:
            self.level = self.lines.popleft()[1]
        de, tx = rig.level(DE), rig.level(TXD)
        sensor = tx if de else 1
        v = self.level & sensor
        if v != self.shown:
            rig.set_ext(RXD, v)
            self.shown = v
        if de:
            self.seen_de = True
        if self.last_tx and not sensor and now >= self.busy:
            self.busy = now + 9.5 * self.T
            self.resp_end = now + 10 * self.T
        self.last_tx = sensor
        if self.live:
            self._application(rig, now)
        if not self.done:
            self._script(rig, now, de)
        if self.lines and self.lines[0][0] < self.next:
            self.next = max(now + 1, int(self.lines[0][0]) + 1)

    def _script(self, rig, now, de):
        if self.i >= len(self.s.steps):
            if now > self.ref + (3 if self.s.steps[-1][0] == "rsp" else 20) * self.ms:
                self.done = True
            return
        st = self.s.steps[self.i]
        if st[0] in ("low", "chars"):
            if self.stage is None:
                self._load()
                self.stage = 1
                self.seen_de, self.resp_end = False, None
            if not self.lines and now >= self.ref - 0.7 * self.T:
                self.i, self.stage = self.i + 1, None
        elif st[0] == "ready":
            if now >= self.ref + st[1] * self.ms:
                self.seen_de, self.resp_end = False, None
                self.ready_at.append(now)
                self.ref = now
                rig.send(READY)
                self.i += 1
        else:
            if self.seen_de and not de and self.resp_end is not None and now >= self.resp_end - 0.2 * self.T:
                self.ref = self.resp_end
                self.i += 1
            elif self.resp_end is None and now > self.ref + 40 * self.ms:
                self.problem = "no response within 40 ms (step %d of the script)" % self.i
                self.done = True
            elif now > self.ref + 1000 * self.ms:
                self.problem = "a response that does not end, or DE that stays 1 (step %d)" % self.i
                self.done = True


# ------------------------------------------------------ the decoder

class Wave:
    """The level of an edge list at any time."""

    def __init__(self, edges):
        e = list(edges)
        if len(e) > 1 and e[0][1] == 0 and e[1][0] <= 16:      # the pad before the model's first call
            e = [(0, 1)] + e[2:]
        self.e = e
        self.t = [c for c, _ in e]

    def at(self, t):
        return self.e[max(0, bisect.bisect_right(self.t, t) - 1)][1]


def merge(edges, gate, on):
    """The line `edges` where the pad `gate` is `on`, marking elsewhere."""
    a, g = Wave(edges), Wave(gate)
    out = []
    for t in sorted(set(a.t) | set(g.t)):
        v = a.at(t) if g.at(t) == on else 1
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


Char = collections.namedtuple("Char", "start byte perr ferr dev")
Low = collections.namedtuple("Low", "start end")            # a break, or a pulse that is no character


def read_line(edges, clk_hz, t_end):
    """[Char or Low, ...] of one line, by the frame of KR38.2."""
    T = clk_hz / BAUD
    w = Wave(edges)
    out = []
    t = -1
    while True:
        i = bisect.bisect_right(w.t, t)
        while i < len(w.e) and w.e[i][1] == 1:
            i += 1
        if i >= len(w.e):
            return out
        t0 = w.t[i]
        rise = w.t[i + 1] if i + 1 < len(w.e) else t_end
        if rise - t0 >= 10.5 * T:
            out.append(Low(t0, rise))
            t = rise
            continue
        inside = [c - t0 for c in w.t[i + 1:i + 12] if c - t0 < 9.8 * T]
        dev = max([abs(x - round(x / T) * T) for x in inside] or [0])
        if w.at(t0 + 0.5 * T) or dev > 0.13 * T:
            out.append(Low(t0, rise))
            t = max([t0 + x for x in inside] or [rise])
            continue
        b = [w.at(t0 + (k + 0.5) * T) for k in range(10)]
        byte = sum(v << k for k, v in enumerate(b[1:8]))
        out.append(Char(t0, byte, bool((sum(b[1:8]) + b[8]) & 1), not b[9], dev))
        t = t0 + 9.5 * T
        if not b[9]:                                        # wait for marking
            while w.at(t) == 0:
                j = bisect.bisect_right(w.t, t)
                if j >= len(w.t):
                    return out
                t = w.t[j]


def show(ev):
    if ev[0] in ("break", "noise"):
        return ev[0]
    if ev[0] == "cmd":
        return "recorder " + repr("".join(chr(b) + ("<parity>" if p else "") + ("<stop>" if f else "")
                                          for b, p, f in ev[1]))
    return "sensor " + repr(ev[1])


class Reading:
    """The conversation, read from the three pads' edges."""

    def __init__(self, rx, tx, de, clk_hz, t_end):
        self.clk_hz, self.T, self.ms = clk_hz, clk_hz / BAUD, clk_hz / 1000.0
        self.t_end = t_end
        self.edges = {"rx": rx, "tx": tx, "de": de}
        self.sensor_line = merge(tx, de, 1)
        ev = []
        group = []

        def flush():
            if group:
                ev.append((group[0].start, ("cmd", tuple((c.byte, c.perr, c.ferr) for c in group)), list(group)))
                group.clear()
        for x in read_line(merge(rx, de, 0), clk_hz, t_end):
            if isinstance(x, Low):
                flush()
                ev.append((x.start, ("break",) if x.end - x.start >= 11.9 * self.ms else ("noise",), x))
                continue
            if group and x.start - group[-1].start > 10 * self.T + 4 * self.ms:
                flush()
            group.append(x)
        flush()
        chars = read_line(self.sensor_line, clk_hz, t_end)
        d = Wave(de).e
        for (on, v), (off, _) in zip(d, d[1:] + [(t_end, 0)]):
            if v != 1:
                continue
            mine = [c for c in chars if on <= c.start < off]
            text = "".join("<spacing>" if isinstance(c, Low) else
                           chr(c.byte) + ("<parity>" if c.perr else "") + ("<stop>" if c.ferr else "")
                           for c in mine)
            ev.append((on, ("rsp", text), (on, off, mine)))
        ev.sort(key=lambda e: e[0])
        self.events = ev


def check_content(rd, sess):
    """The conversation is the one the script meant, and nothing else."""
    got = [e[1] for e in rd.events]
    for i, want in enumerate(sess.expect):
        have = got[i] if i < len(got) else None
        if have is None:
            raise AssertionError("event %d: expected %s, the recording ends" % (i, show(want)))
        same = have[:2] == want[:2]
        if same:
            continue
        why = ""
        if want[0] == "rsp" and have[0] == "rsp" and want[4] and len(have[1]) == len(want[1]):
            body = have[1][:-5]
            if have[1][-5:-2] != crc_text(body):
                why = " (the CRC of %r is %r)" % (body, crc_text(body))
        before = "; ".join(show(e) for e in got[max(0, i - 2):i])
        raise AssertionError("content: event %d: expected %s, read %s%s; before it: %s"
                             % (i, show(want), show(have), why, before))
    if len(got) > len(sess.expect):
        raise AssertionError("content: something after the last expected event: %s" % show(got[len(sess.expect)]))


def check_timing(rd, sess, ready_at=None):
    """Section 7 of the specification on the edges. The content has passed."""
    T, ms = rd.T, rd.ms
    ready = list(ready_at or [])
    responses = 0
    for i, (want, (_, _, detail)) in enumerate(zip(sess.expect, rd.events)):
        if want[0] != "rsp":
            continue
        responses += 1
        on, off, chars = detail
        name = "response %r" % want[1]
        first, last_end = chars[0].start, chars[-1].start + 10 * T
        if want[2] == "cmd":
            bang = rd.events[i - 1][2][-1].start
            end = bang + 10 * T
            assert on >= bang + DE_EARLIEST * T, \
                "%s: DE rises %.3f bits after the start of the command's last character" % (name, (on - bang) / T)
            assert (first - end) / ms <= START_MAX, \
                "%s: starts %.3f ms after the command, latest %.2f" % (name, (first - end) / ms, START_MAX)
            assert (first - end) / ms >= MARK_MIN, \
                "%s: starts only %.3f ms after the command" % (name, (first - end) / ms)
        elif ready_at is not None:
            t = ready.pop(0)
            assert on >= t, "%s: DE rises before the ready byte" % name
            assert (first - t) / ms <= READY_MAX, "%s: service request %.3f ms after the ready byte" % (
                name, (first - t) / ms)
        assert (first - on) / ms >= MARK_MIN, \
            "%s: only %.3f ms of marking before it" % (name, (first - on) / ms)
        for a, b in zip(chars, chars[1:]):
            gap = (b.start - a.start - 10 * T) / ms
            assert gap <= GAP_MAX, "%s: gap of %.3f ms between characters" % (name, gap)
            assert gap >= -EDGE_TOL, "%s: a stop bit %.3f ms short" % (name, -gap)
        worst = max(c.dev for c in chars) / ms
        assert worst <= EDGE_TOL, "%s: an edge %.3f ms off the 1200 baud grid" % (name, worst)
        length = (last_end - first) / ms
        assert length <= want[3], "%s: lasts %.1f ms, at most %.1f" % (name, length, want[3])
        rel = (off - last_end) / ms
        assert rel >= -EDGE_TOL, "%s: DE falls before the last stop bit ends (%.3f ms)" % (name, rel)
        assert rel <= RELEASE_MAX, "%s: line released %.3f ms after the last stop bit" % (name, rel)
    assert responses, "no response to measure"


def read_rig(rig, t_end=None):
    return Reading(rig.edges(RXD), rig.edges(TXD), rig.edges(DE), rig.clk_hz,
                   rig.cycle if t_end is None else t_end)


def check_outbox(got, want):
    got, want = bytes(got), bytes(want)
    assert got == want, "outbox: expected %r, read %r" % (want, got)


# ------------------------------------------------------ the sessions

def number(rng, longest=9):
    """A data value, pd.d: a sign, 1 to 7 digits, an optional point (KR38.17)."""
    digits = rng.randrange(1, min(7, longest - 1) + 1)
    s = "".join(rng.choice("0123456789") for _ in range(digits))
    if digits > 1 and digits + 2 <= longest and rng.random() < 0.7:
        k = rng.randrange(1, digits)
        s = s[:k] + "." + s[k:]
    return rng.choice("+-") + s


def values(rng, size):
    """Data values of `size` characters together."""
    out = ""
    while len(out) < size:
        left = size - len(out)
        v = number(rng, min(9, left))
        if left - len(v) == 1:
            continue
        out += v
    return out


def printable(rng, n):
    return "".join(rng.choice([chr(c) for c in range(0x20, 0x7F) if c != 0x21]) for _ in range(n))


def s_examples():
    """The specification's own exchanges (KR38.22, KR38.23, KR38.26)."""
    s = Session("0", 1)
    s.brk(12.1, 8.4, gap=0).cmd("0!")
    s.cmd("0M!", "0053", END_MEAS).ready(110)
    s.cmd("0D0!", "+3.14+2.718+1.414", gap=8.4)
    s.cmd("0MC!", "0001", gap=86).cmd("0D0!", "+3.14", END_CRC)
    s.brk().cmd("0RC0!", "", END_CRC)
    return s


def s_random(seed):
    rng = random.Random(1000 + seed)
    a = rng.choice(ADDRS)
    s = Session(a, 2000 + seed)
    s.brk(gap=0)
    if seed == 0:
        s.cmd(a + "CC%d!" % rng.randrange(1, 10), "%03d%02d" % (0, rng.randrange(1, 100)))
        s.cmd(a + "D0!", values(rng, 75), END_CRC)
        s.cmd("?!")
        s.brk(30.0).cmd(a + "HB!", "000000")
    elif seed == 1:
        s.cmd(a + "MC%d!" % rng.randrange(1, 10), "0009")
        s.cmd(a + "D%d!" % rng.randrange(10), values(rng, 35), END_CRC)
        s.cmd(a + "I!", "14" + printable(rng, 8 + 6 + 3 + 13))
        s.cmd(a + "V!", "%03d%d" % (rng.randrange(1, 1000), rng.randrange(1, 10)), END_MEAS)
        s.ready(rng.uniform(20, 60)).brk().cmd(a + "D0!", values(rng, 2))
    elif seed == 2:
        b = rng.choice([c for c in ADDRS if c != a])
        s.cmd(a + "A" + b + "!").cmd(b + "!").cmd("?!")
        s.cmd(b + "R%d!" % rng.randrange(10), values(rng, 75))
        s.cmd(b + "X" + printable(rng, 18) + "!", printable(rng, rng.randrange(1, 12)))
        s.brk().ignored(a + "!")
    else:
        s.cmd(a + "ICC%d_0%02d!" % (rng.randrange(1, 10), rng.randrange(1, 100)),
              "," + printable(rng, 72) + ";", END_CRC)
        s.cmd(a + "C!", "%03d%02d" % (rng.randrange(1, 1000), rng.randrange(1, 100)))
        s.brk().cmd(a + "RC%d!" % rng.randrange(10), values(rng, rng.randrange(3, 20)), END_CRC)
        s.cmd(a + "M!", "0000")
    return s


def e_corrupt():
    """Characters with a wrong parity or stop bit, commands cut short."""
    s = Session("4", 11)
    s.brk(gap=0).bad("4M!", 1).cmd("4M!", "0001", gap=17)       # a retry without a break
    s.bad("4D0!", 3).cmd("4D0!", "+7")
    s.bad("4R3!", 2, stop=True).cmd("4!")
    s.cut("4M").cmd("4!", gap=30)
    s.bad("4!", 0).brk().cmd("4!")
    s.bad("4!", 1, stop=True).cmd("?!")
    return s


def e_standby():
    """Other addresses, the 100 ms timeout, commands the sensor has not."""
    s = Session("a", 12)
    s.ignored("a!", gap=5)                                    # never woken
    s.brk().ignored("A!").ignored("Aa+a\r\n", gap=10).ignored("a!")
    s.brk(mark=86.8).cmd("a!").cmd("a!", gap=86.8).ignored("a!", gap=101)
    s.brk(mark=101).ignored("a!")
    s.brk().cmd("aXq!", "", NO_ANSWER).cmd("aM!", "0002", gap=20)
    return s


def e_break():
    """What is a break, the marking after it, an aborted measurement."""
    s = Session("Z", 13)
    s.noise(6.0, gap=5).ignored("Z!", gap=9)
    s.brk(12.1, mark=7.6).ignored("Z!").cmd("Z!", gap=20)
    s.cut("ZM").brk(gap=0.5).cmd("Z!")
    s.cmd("ZMC!", "0301", END_MEAS).noise(5.3).ready(60)
    s.cmd("ZMC!", "0301", END_MEAS).abort(gap=120).cmd("ZD0!", "", END_CRC)
    s.cmd("Z!")
    return s


def s_fast(clk_hz):
    """The short conversation of the 60 and 50 MHz runs."""
    rng = random.Random(clk_hz)
    a = rng.choice(ADDRS)
    s = Session(a, clk_hz)
    s.brk(12.2, 8.5, gap=0).cmd(a + "R%d!" % rng.randrange(10), number(rng, 2), END_CRC)
    return s


SESSIONS = {"examples": s_examples, "random0": lambda: s_random(0), "random1": lambda: s_random(1),
            "random2": lambda: s_random(2), "random3": lambda: s_random(3),
            "corrupt": e_corrupt, "standby": e_standby, "break": e_break}


# ------------------------------------------------------ running the firmware

def max_words():
    """512 if the firmware needs tile 0, else 256."""
    words = pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=512)[0]
    return 512 if any(words[256:]) else 256


def need_fw():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "the firmware %s does not exist" % p
    return p


@functools.lru_cache(maxsize=None)
def run_fw(name, clk_hz, path=None, live=True):
    sess = s_fast(clk_hz) if name == "fast" else SESSIONS[name]()
    rig = pj.Rig(path or need_fw(), clk_hz, max_words=512)
    rig.send(sess.inbox() if not live else sess.addr0.encode("ascii"))
    b = rig.add(Bench(sess, clk_hz, live, lead_ms=3.0 if live else 2.0))
    while not b.done and rig.cycle < 6 * clk_hz:
        rig.run(cycles=clk_hz // 2000)
    return rig, sess, b


def judge(rig, sess, b):
    rd = read_rig(rig)
    try:
        check_content(rd, sess)
    except AssertionError as e:
        raise AssertionError("%s%s" % (e, "; the bench: " + b.problem if b.problem else "")) from None
    assert b.problem is None, b.problem
    assert b.done, "the conversation did not end"
    check_outbox(rig.out[0], sess.outbox)
    check_timing(rd, sess, b.ready_at)
    return rd


def sigrok_text(rig_or_edges, clk_hz, t_end, path):
    """The sensor's characters as sigrok's uart decoder reads them, 7E1."""
    pj.write_vcd(path, clk_hz, {"line": rig_or_edges}, t_end)
    anns = pj.decode(path, ["uart:rx=line:baudrate=1200:data_bits=7:parity=even"])
    bad = [a for a in anns if "arning" in a.row or "rror" in a.text or "reak" in a.row]
    assert not bad, bad[:3]
    return "".join(chr(int(t, 16)) for t in pj.texts(anns, "RX data") if len(t) == 2)


def said(sess):
    return "".join(e[1] for e in sess.expect if e[0] == "rsp")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdi12_fits(clk_hz):
    p = need_fw()
    _, _, words = pj.assemble(p, clk_hz, max_words=512)
    assert words <= 512
    pj.assemble(p, RTL_CLK_HZ, max_words=512)
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    for word in ("LATE", "UNBOUNDED", "LIMIT"):
        lines = [x for x in report.splitlines() if x.strip().startswith(word)]
        assert not lines, "\n".join(lines)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdi12_decodes(clk_hz, tmp_path):
    """At the chip's clocks, the records in the inbox from the start."""
    rig, sess, b = run_fw("fast", clk_hz, live=False)
    rd = judge(rig, sess, b)
    assert sigrok_text(rd.sensor_line, clk_hz, rig.cycle, tmp_path / "s.vcd") == said(sess)


@pj.need_sigrok()
@pytest.mark.parametrize("name", ["examples", "random0", "random1", "random2", "random3"])
def test_sdi12_decodes_long(name, tmp_path):
    rig, sess, b = run_fw(name, LOW)
    rd = judge(rig, sess, b)
    assert sigrok_text(rd.sensor_line, LOW, rig.cycle, tmp_path / "s.vcd") == said(sess)


@pytest.mark.parametrize("name", ["examples", "random1"])
def test_sdi12_timing(name):
    rig, sess, b = run_fw(name, LOW)
    rd = read_rig(rig)
    check_content(rd, sess)
    check_timing(rd, sess, b.ready_at)


@pytest.mark.parametrize("name", ["corrupt", "standby", "break"])
def test_sdi12_errors(name):
    judge(*run_fw(name, LOW))


# ------------------------------------------------------ broken copies

def shift(edges, t, d):
    """Every change from cycle t on, d cycles later."""
    return [(c if c < t else int(round(c + d)), v) for c, v in edges]


def set_edge(edges, old, new):
    out = [(int(round(new)) if c == old else c, v) for c, v in edges]
    assert out != edges and out == sorted(out), "the edge at %s cannot move to %s" % (old, new)
    return out


def marking(edges, t0, t1):
    """The line high for cycles [t0, t1): TXD is free while DE is 0, so a
    copy that drives longer says itself what is driven."""
    w = Wave(edges)
    pts = sorted({int(t0), int(t1)} | {c for c in w.t if not t0 <= c < t1})
    out = []
    for c in pts:
        v = 1 if t0 <= c < t1 else w.at(c)
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


def broken_copies(rd, sess):
    """(name, words its refusal must hold, rx, tx, de) of copies that are
    wrong whatever the firmware's place inside its limits: each is put where
    the limit is, 0.05 ms past it."""
    T, ms = rd.T, rd.ms
    rx, tx, de = (Wave(rd.edges[k]).e if k != "tx" else list(rd.edges[k]) for k in ("rx", "tx", "de"))
    past = 0.05
    k = next(i for i, e in enumerate(sess.expect) if e[0] == "rsp" and e[4] and len(e[1]) > 6)
    on, off, ch = rd.events[k][2]
    bang = rd.events[k - 1][2][-1].start
    end = bang + 10 * T
    first, last = ch[0].start, ch[-1].start + 10 * T

    def flip(c, *bits):
        e = tx
        for b in bits:
            e = pj.invert(e, int(c.start + b * T), int(c.start + (b + 1) * T))
        return e

    def later(t, d):
        return shift(rx, t, d), shift(tx, t, d), shift(de, t, d)
    yield "one data bit", "content", rx, flip(ch[1], 2), de
    yield "two data bits", "CRC", rx, flip(ch[2], 1, 2), de
    yield "two bits of the CRC", "CRC", rx, flip(ch[-3], 1, 3), de
    yield "a stop bit", "content", rx, flip(ch[1], 9), de
    yield ("late start", "latest",) + later(first, end + (START_MAX + past) * ms - first)
    yield "short marking", "marking before", rx, tx, set_edge(de, on, first - (MARK_MIN - past) * ms)
    yield "early DE", "DE rises", rx, marking(tx, bang + 9 * T, first), set_edge(de, on, bang + 9.1 * T)
    d = end + (MARK_MIN - past) * ms - first                    # the start pulled in, DE well before it
    # RXD does not change between the command and the first start bit
    tx2, de2 = marking(tx, end - 0.6 * T, first), set_edge(de, on, end - 0.5 * T)
    yield "early start", "starts only", shift(rx, first, d), shift(tx2, first, d), shift(de2, first, d)
    gap = ch[2].start - ch[1].start - 10 * T
    yield ("long gap", "gap of",) + later(ch[2].start, (GAP_MAX + past) * ms - gap)
    c, x = next((c, x) for c in ch for x, _ in rd.sensor_line
                if c.start + 0.5 * T < x < c.start + 9.5 * T)
    grid = c.start + round((x - c.start) / T) * T
    yield "an edge off the grid", "grid", rx, set_edge(tx, x, grid + (EDGE_TOL + past) * ms), de
    yield "late release", "released", rx, marking(tx, last - 0.3 * T, last + 8 * ms), \
        set_edge(de, off, last + (RELEASE_MAX + past) * ms)
    yield "early release", "DE falls", rx, tx, set_edge(de, off, last - (EDGE_TOL + past) * ms)
    q = off + 0.1 * ms                                          # before the recorder's next edge
    yield "driving again", "content", rx, tx, sorted(de + [(int(q), 1), (int(q + 0.2 * ms), 0)])
    if len(ch) >= 40:
        r, t, e, sent = rx, tx, de, 0.0
        for a, b in zip(ch, ch[1:]):
            d = 1.6 * ms - (b.start - a.start - 10 * T)
            r, t, e = (shift(z, b.start + sent, d) for z in (r, t, e))
            sent += d
        yield "long response", "lasts", r, t, e


def refuse_all(rd, sess, ready_at):
    n = 0
    for name, words, rx, tx, de in broken_copies(rd, sess):
        copy = Reading(rx, tx, de, rd.clk_hz, rd.t_end + 200 * rd.ms)
        with pytest.raises(AssertionError) as err:
            check_content(copy, sess)
            check_timing(copy, sess)
            pytest.fail("the copy with %s passes" % name)
        assert words in str(err.value), "%s: refused for another reason: %s" % (name, err.value)
        n += 1
    return n


def test_sdi12_broken():
    """random1 holds a 35-character answer with a CRC, the longest that has
    380 ms."""
    rig, sess, b = run_fw("random1", LOW)
    rd = judge(rig, sess, b)
    assert refuse_all(rd, sess, b.ready_at) >= 14


# ------------------------------------------------------ self-checks

class ModelRig:
    """The Rig interface with a Python sensor in place of the chip."""

    STEP = 4

    def __init__(self, clk_hz, p):
        self.clk_hz, self.p = clk_hz, p
        self.cycle = 0
        self.pads = {RXD: 0, TXD: 0, DE: 0}
        self.rec = {k: [(0, 0)] for k in self.pads}
        self.fifo = collections.deque()
        self.out = {0: [], 1: []}
        self.models = []
        self.prog = self._sensor()
        self.m = self                            # rig.m.cycle

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.pads[pin]

    def set_ext(self, pin, v):
        self._set(pin, v)

    def driven(self, pin):
        return pin >= 16

    def send(self, data, tid=0):
        self.fifo.extend(data)

    def add(self, m):
        self.models.append(m)
        return m

    def edges(self, pin, trace=None):
        return list(self.rec[pin])

    def _set(self, pin, v):
        if self.pads[pin] != v:
            self.pads[pin] = v
            self.rec[pin].append((self.cycle, v))

    def run(self, cycles=None, until=None, limit=None):
        end = self.cycle + int(limit if until else cycles)
        while self.cycle < end and not (until and until(self)):
            for m in self.models:
                m(self)
            next(self.prog)
            self.cycle += self.STEP

    # the sensor
    def _wait(self, t):
        while self.cycle < t:
            yield

    def _low(self, t0):
        """The line is low since t0: True once it is a break."""
        while self.pads[RXD] == 0:
            if self.cycle - t0 >= self.p["brk"] * self.clk_hz / 1000:
                while self.pads[RXD] == 0:
                    yield
                return True
            yield
        return False

    def _char(self):
        """(byte, good, end) from the falling edge now, or None at a break."""
        T = self.clk_hz / BAUD
        t0, v = self.cycle, []
        for k in range(10):
            yield from self._wait(t0 + (k + (0.5 if k < 9 else 0.2)) * T)
            v.append(self.pads[RXD])
        if not v[9] and (yield from self._low(t0)):
            return None
        return (sum(b << i for i, b in enumerate(v[1:8])), v[9] == 1 and not sum(v[1:9]) & 1,
                t0 + 10 * T)

    def _say(self, text, start, crc=False):
        """Marking, the characters, release. Returns the last stop bit's end."""
        p, ms, T = self.p, self.clk_hz / 1000.0, self.clk_hz / BAUD
        full = text + (crc_text(text) if crc else "") + "\r\n"
        n = len(full)
        cap = 379.0 if len(text) <= 36 else 809.0 if crc else 779.0
        gap = min(p["gap"], (cap - n * 10 * T / ms) / (n - 1))
        self._set(TXD, 1)
        self._set(DE, 1)
        t = start
        for ch in full:
            for k, v in enumerate(char_bits(ord(ch))):
                yield from self._wait(t + k * T + (p["dev"] * ms if k else 0))
                self._set(TXD, v)
            end = t + 10 * T
            t = end + gap * ms
        yield from self._wait(end + p["rel"] * ms)
        self._set(DE, 0)
        self._set(TXD, 0)
        return end

    def _sensor(self):
        p, ms = self.p, self.clk_hz / 1000.0
        while not self.fifo:
            yield
        addr = self.fifo.popleft()
        state, since = "standby", 0
        while True:
            if state == "standby":
                while self.pads[RXD]:
                    yield
                if (yield from self._low(self.cycle)):
                    state, since = "marking", self.cycle
            elif state == "marking":                  # 8.33 ms of it, KR38.6
                since = self.cycle
                state = "awake"
                while self.cycle - since < p["mark"] * ms:
                    if self.pads[RXD] == 0:
                        yield from self._low(self.cycle)
                        state = "marking"
                        break
                    yield
            elif state == "measuring":
                if self.fifo:
                    assert self.fifo.popleft() == READY[0]
                    t = self.cycle + p["ready"] * ms
                    yield from self._wait(t - 7.95 * ms)
                    since = yield from self._say(chr(addr), t)
                    state = "awake"
                elif self.pads[RXD] == 0 and (yield from self._low(self.cycle)):
                    self.out[0].append(CAN)
                    state = "marking"
                yield
            else:
                state, since, addr = yield from self._command(since, addr)
            yield

    def _command(self, since, addr):
        p, ms = self.p, self.clk_hz / 1000.0
        while self.pads[RXD]:
            if self.cycle - since >= p["sleep"] * ms:
                return "standby", 0, addr
            yield
        c = yield from self._char()
        if c is None:
            return "marking", 0, addr
        if not c[1] or c[0] not in (addr, 0x3F):
            return "standby", 0, addr
        text = bytes([c[0]])
        self.out[0].append(c[0])
        while True:
            while self.pads[RXD]:
                if self.cycle - c[2] > p["cut"] * ms:
                    self.out[0].append(NAK)
                    return "awake", c[2], addr
                yield
            c = yield from self._char()
            if c is None or not c[1]:
                self.out[0].append(NAK)
                return "marking", 0, addr
            text += bytes([c[0]])
            self.out[0].append(c[0])
            if c[0] == 0x21:
                break
        end, crc, meas, body = c[2], False, False, b""
        if text[1:2] == b"A":
            addr = text[2]
        elif len(text) > 2:
            while True:
                while not self.fifo:
                    yield
                b = self.fifo.popleft()
                if b == NO_ANSWER[0]:
                    return "marking", 0, addr
                if b < 0x20:
                    crc, meas = b == END_CRC[0], b == END_MEAS[0]
                    break
                body += bytes([b])
        start = end + p["start"] * ms
        yield from self._wait(min(start - 7.95 * ms, end + p["de"] * ms))
        end = yield from self._say((bytes([addr]) + body).decode("ascii"), max(start, self.cycle + 7.95 * ms), crc)
        return ("measuring" if meas else "awake"), end, addr


# Right devices at both ends and in the middle of every limit of TASK.md (ms)
DEVICES = {
    "low": dict(brk=6.15, mark=7.92, sleep=87.1, cut=1.7, start=7.95, de=-0.6, gap=0.0, rel=-0.03, dev=-0.03, ready=8.0),
    "middle": dict(brk=9.0, mark=8.1, sleep=94.0, cut=5.0, start=11.5, de=2.0, gap=0.8, rel=3.0, dev=0.0, ready=14.0),
    "high": dict(brk=11.95, mark=8.3, sleep=100.35, cut=8.3, start=15.36, de=7.4, gap=1.64, rel=7.86, dev=0.03, ready=19.9),
}


@functools.lru_cache(maxsize=None)
def run_model(name, device, clk_hz=LOW, **change):
    sess = s_fast(clk_hz) if name == "fast" else SESSIONS[name]()
    rig = ModelRig(clk_hz, dict(DEVICES[device], **change))
    rig.send(sess.addr0.encode("ascii"))
    b = rig.add(Bench(sess, clk_hz, True))
    rig.run(until=lambda r: b.done, limit=8 * clk_hz)
    return rig, sess, b


def test_sdi12_selfcheck_vectors():
    """The specification's worked examples, encoded and read back."""
    for text, crc in (("0+3.14", "OqZ"), ("0+3.14+2.718+1.414", "Ipz"),
                      ("0+1.11+2.22+3.33+4.44+5.55+6.66", "I]q"), ("0+7.77+8.88+9.99", "IvW"),
                      ("0+3.14+2.718", "IWO"), ("0+2.718", "Gbc"), ("0+1.414", "GtW"),
                      ("1+1.23+2.34+345+4.4678", "KoO"), ("0", "AP@"),
                      ("0,CU,degrees C,average air temperature,calibration data,40,1235;", "@|e"),
                      ("0+1.234-4.56+12354-0.00045+2.223+145.5+7.7003+4328.8+9+10+11.433+12", "Ba]")):
        assert crc_text(text) == crc, (text, crc_text(text))
    for packet in ("310400 03 FFFF0100 C2AC", "310800 09 C3F54840 0000803F 3B6E", "310000 00 0EFC"):
        p = bytes.fromhex(packet.replace(" ", ""))
        assert crc16(p[:-2]) == p[-2] | p[-1] << 8
    # '0' is 0x30: start, 0000110, even parity 0, stop
    assert char_bits(0x30) == [0, 0, 0, 0, 0, 1, 1, 0, 0, 1]
    T, edges, t = LOW / BAUD, [(0, 1)], 5000
    for ch in "0D0!0+3.14OqZ\r\n":
        for v in char_bits(ord(ch)):
            if edges[-1][1] != v:
                edges.append((int(t), v))
            t += T
    got = read_line(edges, LOW, t + 5000)
    assert "".join(chr(c.byte) for c in got) == "0D0!0+3.14OqZ\r\n"
    assert not any(c.perr or c.ferr for c in got)


@pytest.mark.parametrize("device", sorted(DEVICES))
@pytest.mark.parametrize("name", sorted(SESSIONS))
def test_sdi12_selfcheck_model(name, device):
    """A right sensor passes every session."""
    judge(*run_model(name, device))


@pytest.mark.parametrize("device", sorted(DEVICES))
def test_sdi12_selfcheck_copies(device):
    rig, sess, b = run_model("random1", device)
    rd = judge(rig, sess, b)
    assert refuse_all(rd, sess, b.ready_at) >= 14


@pj.need_sigrok()
def test_sdi12_selfcheck_sigrok(tmp_path):
    rig, sess, b = run_model("examples", "high")
    rd = judge(rig, sess, b)
    assert sigrok_text(rd.sensor_line, LOW, rig.cycle, tmp_path / "s.vcd") == said(sess)


@pytest.mark.parametrize("name,change", [
    ("break", dict(brk=5.9)), ("standby", dict(sleep=85.0)), ("standby", dict(sleep=101.3)),
    ("break", dict(mark=7.3)), ("examples", dict(mark=8.6)), ("examples", dict(brk=12.4)),
    ("examples", dict(start=15.5)), ("examples", dict(start=7.8)), ("examples", dict(gap=1.75)),
    ("examples", dict(rel=8.0)), ("examples", dict(rel=-0.2)), ("examples", dict(dev=0.06)),
    ("examples", dict(ready=20.2)), ("corrupt", dict(cut=60.0)),
])
def test_sdi12_selfcheck_wrong(name, change):
    """A sensor just past one limit is refused."""
    with pytest.raises(AssertionError):
        judge(*run_model(name, "middle", **change))


def null_firmware(tmp_path):
    p = tmp_path / "null.s"
    p.write_text("        halt\n")
    return str(p)


def test_sdi12_selfcheck_null(tmp_path):
    for name in ("examples", "corrupt", "standby", "break"):
        rig, sess, b = run_fw(name, LOW, null_firmware(tmp_path))
        with pytest.raises(AssertionError):
            judge(rig, sess, b)


# ------------------------------------------------------ the RTL run

def rtl_case(clk_hz=RTL_CLK_HZ):
    """One exchange at 960 kHz: break, `kD0!`, a value with its CRC. The
    records are in the inbox before the run."""
    s = Session("k", 38)
    s.brk(12.1, 8.4, gap=0).cmd("kD0!", "-7", END_CRC)
    bench = Bench(s, clk_hz, live=False)
    # 3 + 12.1 + 8.4 ms, 4 characters with gaps, the latest start, 8 characters with the longest gaps, release
    ms = 3 + 12.1 + 8.4 + 4 * (10.1 / 1.2) + 3 * 1.6 + START_MAX + 8 * (10 / 1.2) + 7 * GAP_MAX + RELEASE_MAX
    cycles = int(ms * clk_hz / 1000) + 3000

    def check(rig):
        rd = Reading(rig.edges(RXD), rig.edges(TXD), rig.edges(DE), rig.clk_hz, cycles)
        check_content(rd, s)
        check_timing(rd, s)
        check_outbox(rig.out[0], s.outbox)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(s.inbox()), models=[bench], cycles=cycles,
                pins={"rxd": RXD, "txd": TXD, "de": DE}, max_words=max_words() if os.path.exists(pj.fw_path(FW)) else 512,
                drain=True, check=check)


def run_case(case, path):
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_sdi12_rtl_case():
    """rtl_case() on the golden model."""
    run_case(rtl_case(), need_fw())


@pytest.mark.parametrize("device", sorted(DEVICES))
def test_sdi12_selfcheck_rtl_case(device, tmp_path):
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 180_000
    rig = ModelRig(case["clk_hz"], DEVICES[device])
    rig.send(case["inbox"])
    rig.add(case["models"][0])
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    with pytest.raises(AssertionError):
        run_case(rtl_case(), null_firmware(tmp_path))
