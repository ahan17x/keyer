"""Hidden judge for catalogue protocol T2-25, `modbus` (Modbus RTU), tier 2.

Keyer is a Modbus RTU server (a slave device) on a two-line serial link:
it receives the requests of a client that this judge models on ui3 and
answers on uo5. sigrok's `uart` decoder (19200 baud, 8 data bits, even
parity, one stop bit) reads both lines and the stacked `modbus` decoder
reads its output: the client's requests on the client->server row and
Keyer's responses on the server->client row. Facts: facts.md (SKT25,
KT25); the writer's sheet is TASK.md.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: the responses sigrok reads are exactly the ones a server with
  the host's slave address and data gives to the judge's requests (reads
  of holding registers, register writes, exception 01 for other function
  codes, silence for another address and for a bad CRC), with no warning
  or error annotation; the outbox holds what the client wrote;
- timing: what sigrok does not check (bit times within 1%, the 3.5
  character gap before a response, at most 1.5 characters of silence
  inside a response, the response deadline, TX idle high), on the edges;
- broken: two data bits flipped in a response make sigrok report a CRC
  error;
- self-checks: the judge's own waveform passes and a broken copy fails; a
  firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "modbus.s"
TX = 21                    # uo5: Keyer's transmit line, server -> client
RX = 11                    # ui3: Keyer's receive line, client -> server (the judge drives it)
PINS = {"sc": TX, "cs": RX}
BAUD = 19200               # KT25.6: 19200 bit/s, the required default
CHAR = 11                  # KT25.3: start, 8 data LSB first, even parity, stop
T15 = 1.5 * CHAR           # KT25.5: at most 1.5 characters of silence inside a frame
T35 = 3.5 * CHAR           # KT25.4: at least 3.5 characters between frames
RESP_MAX = 80              # bit times from a request's end to the response (the judge's time-out)
QUIET = 50                 # bit times of idle TX before the client's next request
FIRST = 60                 # bit times from the start of the run to the first request
RATE_TOL = 0.01            # KT25.7: transmit rate better than 1%
RTL_CLK_HZ = 4_800_000     # 250 cycles a bit for the RTL run; the wire timing stays real (F-005)

STACK = ["uart:rx=sc:tx=cs:baudrate=%d:parity=even" % BAUD,
         "modbus:scchannel=RX:cschannel=TX:framegap=28"]
SC_ROW, CS_ROW, ERR_ROW = "Server->client", "Client->server", "Errors in frame"
UART_BAD = ("Frame error", "Parity error", "Break condition")

FUNC_NAME = {3: "Read Holding Registers", 4: "Read Input Registers",
             6: "Write Single Register", 16: "Write Multiple Registers"}


# ---------------------------------------------------------------- the protocol

def crc16(data):
    """KT25.9: preset 0xFFFF, each byte XORed into the low end, shifted right
    eight times, XOR 0xA001 when a 1 is shifted out."""
    r = 0xFFFF
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ (0xA001 if r & 1 else 0)
    return r


def adu(body):
    """The RTU frame: the body, then the CRC low byte, then the high byte (KT25.10)."""
    c = crc16(body)
    return bytes(body) + bytes([c & 0xFF, c >> 8])


def char_bits(b):
    """KT25.3: start bit, 8 data bits LSB first, even parity, one stop bit."""
    d = [(b >> i) & 1 for i in range(8)]
    return [0] + d + [sum(d) & 1] + [1]


def bit_time(clk_hz):
    return clk_hz / BAUD


def wave(frame, start, clk_hz, gaps=None, rate=1.0):
    """Edges [(cycle, level)] of a frame whose first start bit begins at
    `start` on an idle-high line, with gaps[i] idle bit times after
    character i (a number: after every character); and the cycle at which
    the last stop bit ends. `rate` scales the bit rate (the self-checks)."""
    T = bit_time(clk_hz) / rate
    if gaps is not None and not isinstance(gaps, (list, tuple)):
        gaps = [gaps] * len(frame)
    pos, lvl, edges = 0.0, 1, []
    for i, b in enumerate(frame):
        for k, v in enumerate(char_bits(b)):
            if v != lvl:
                edges.append((start + int(round((pos + k) * T)), v))
                lvl = v
        pos += CHAR
        if gaps and i < len(frame) - 1:
            pos += gaps[i]
    return edges, start + int(round(pos * T))


# ---------------------------------------------------------------- the plan

def make_plan(seed=25):
    """(slave address, [request], host data stream). A request holds the
    frame the client sends, its inter-character gaps (bit times), whether
    its CRC is deliberately wrong, and the response a correct server gives
    (None for none)."""
    rng = random.Random(seed)
    slave = rng.randrange(1, 248)
    other = rng.choice([a for a in range(1, 248) if a != slave])
    reqs = []

    def add(body, gaps=None, bad=False):
        frame = bytearray(adu(body))
        if bad:
            frame[-1] ^= 0x5A
        reqs.append(dict(frame=bytes(frame), gaps=gaps, bad=bad))

    def addr():
        a = rng.randrange(0x10000)
        return [a >> 8, a & 0xFF]

    def gaps(n):
        return [rng.choice([0, 0, rng.randrange(1, 11)]) for _ in range(n)]

    def read(q, to=None, g=None, bad=False):
        add([to or slave, 3] + addr() + [0, q], g, bad)

    def write(g=None, bad=False):
        add([slave, 6] + addr() + [rng.randrange(256), rng.randrange(256)], g, bad)

    read(rng.randrange(1, 9))
    write()
    read(rng.randrange(1, 9), to=other)                            # another server's request
    n = rng.randrange(1, 4)
    add([slave, 16] + addr() + [0, n, 2 * n] + [rng.randrange(256) for _ in range(2 * n)])
    write(bad=True)                                                # bad CRC: no answer, no outbox
    read(rng.randrange(1, 9), bad=True)                            # bad CRC: no answer, no data used
    add([slave, 4] + addr() + [0, rng.randrange(1, 9)])            # function 4: not supported
    read(8, g=gaps(7))
    write(g=gaps(7))
    read(1)

    stream = []
    for r in reqs:
        f = r["frame"]
        if r["bad"] or f[0] != slave:
            r["resp"] = None                                       # KT25.15, KT25.16
        elif f[1] == 3:
            data = [rng.randrange(256) for _ in range(2 * f[5])]
            stream += data
            r["resp"] = adu([slave, 3, 2 * f[5]] + data)           # KT25.11
        elif f[1] == 6:
            r["resp"] = bytes(f)                                   # KT25.12: an echo
        else:
            r["resp"] = adu([slave, f[1] | 0x80, 1])               # KT25.13, KT25.14
    return slave, reqs, stream


def expected_outbox(reqs):
    """The four data bytes of every register write the server accepted."""
    return bytes(b for r in reqs if r["resp"] is not None and r["frame"][1] == 6 for b in r["frame"][2:6])


# ---------------------------------------------------------------- the client

class Client:
    """The judge's Modbus client on RX, a line model written against the Rig
    interface only (rig.cycle, rig.level, rig.set_ext). RX is idle high from
    the first cycle. A request starts once the run is FIRST bit times old,
    and then once the previous request ended RESP_MAX bit times ago and TX
    has been high, with no edge, for QUIET bit times. The same condition
    after the last request ends the run (`finished`)."""

    def __init__(self, reqs, clk_hz):
        self.reqs = [dict(r) for r in reqs]
        self.clk = clk_hz
        self.T = bit_time(clk_hz)
        self.poll = max(1, int(self.T / 16))
        self.i = 0
        self.next = 0
        self.wave = None
        self.wi = 0
        self.ready = int(FIRST * self.T)
        self.tx = None
        self.last_tx = 0
        self.started = False
        self.finished = None             # the cycle at which the run may end

    def __call__(self, rig):
        c = rig.cycle
        if not self.started:
            rig.set_ext(RX, 1)
            self.started = True
        if c < self.next or self.finished is not None:
            return
        if self.wave is not None:
            while self.wi < len(self.wave) and self.wave[self.wi][0] <= c:
                rig.set_ext(RX, self.wave[self.wi][1])
                self.wi += 1
            if self.wi < len(self.wave):
                self.next = self.wave[self.wi][0]
                return
            self.ready = self.reqs[self.i]["end"] + int(RESP_MAX * self.T)
            self.wave = None
            self.i += 1
            self.next = c + self.poll
            return
        lv = rig.level(TX)
        if lv != self.tx:
            self.tx, self.last_tx = lv, c
        if lv == 1 and c >= self.ready and c >= self.last_tx + QUIET * self.T:
            if self.i >= len(self.reqs):
                self.finished = c
                return
            r = self.reqs[self.i]
            r["start"] = c
            self.wave, r["end"] = wave(r["frame"], c, self.clk, r["gaps"])
            self.wi = 0
            self.next = self.wave[0][0]
            return
        self.next = c + self.poll


def run_limit(reqs, clk_hz):
    """The longest a run may take (cycles): FIRST, then for each request its
    own length, the response deadline, the longest response the server may
    send (every character followed by t1.5 of silence) and QUIET."""
    bits = FIRST
    for r in reqs:
        n = len(r["resp"]) if r["resp"] is not None else 0
        bits += CHAR * len(r["frame"]) + sum(r["gaps"] or []) + RESP_MAX + (CHAR + T15) * n + QUIET + 2
    return int(bits * bit_time(clk_hz))


# ---------------------------------------------------------------- the model server

def model_run(reqs, clk_hz, reply_bits=40, resp_gap=0, rate=1.0, first_high=1):
    """The judge's own waveform: the client's requests and a model server
    that answers reply_bits bit times after each request ends, under the
    client's rules, with resp_gap bit times of silence after each of its
    characters, its bit rate scaled by `rate`, and TX raised at cycle
    first_high. Returns (edges {name: [(cycle, level)]}, timed requests,
    t_end)."""
    T = bit_time(clk_hz)
    cs, sc = [(0, 0), (1, 1)], [(0, 0), (int(first_high), 1)]
    out = []
    ready, last_tx = int(FIRST * T), 1
    for r in reqs:
        r = dict(r)
        r["start"] = max(ready, int(last_tx + QUIET * T + 1))
        e, r["end"] = wave(r["frame"], r["start"], clk_hz, r["gaps"])
        cs += e
        if r["resp"] is not None:
            se, _ = wave(r["resp"], r["end"] + int(reply_bits * T), clk_hz, resp_gap, rate)
            sc += se
            last_tx = se[-1][0]
        ready = r["end"] + int(RESP_MAX * T)
        out.append(r)
    return {"sc": sc, "cs": cs}, out, max(ready, int(last_tx + QUIET * T + 1))


class FakeRig:
    """A stand-in for the Rig with a Python model server in place of the
    firmware, for the self-checks: the server answers each request
    reply_bits bit times after the client's request ends. It offers the
    part of the Rig interface the client and check() use."""

    def __init__(self, clk_hz, reqs_of_client, reply_bits=40):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {RX: 0, TX: 0}
        self.tr = {RX: [(0, 0)], TX: [(0, 0)]}
        self.client_reqs = reqs_of_client
        self.reply = int(reply_bits * bit_time(clk_hz))
        self.sched = [(1, 1)]
        self.answered = 0

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.lv[pin]

    def set_ext(self, pin, v):
        assert pin == RX
        self._put(RX, v)

    def _put(self, pin, v):
        if self.lv[pin] != v:
            self.lv[pin] = v
            self.tr[pin].append((self.cycle, v))

    def run(self, models, until, limit):
        while self.cycle < limit and not until():
            for m in models:
                m(self)
            reqs = self.client_reqs
            while self.answered < len(reqs) and "end" in reqs[self.answered]:
                r = reqs[self.answered]
                if r["resp"] is not None:
                    e, _ = wave(r["resp"], r["end"] + self.reply, self.clk_hz)
                    self.sched += e
                self.answered += 1
            while self.sched and self.sched[0][0] <= self.cycle:
                self._put(TX, self.sched.pop(0)[1])
            self.cycle += 1

    def edges(self, pin):
        return list(self.tr[pin])

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


# ---------------------------------------------------------------- checks

def expected_texts(slave, reqs):
    """(server->client texts, client->server texts) in order, in the modbus
    decoder's formats."""
    sc, cs = [], []
    for r in reqs:
        f = r["frame"]
        fc = f[1]
        a, q = f[2] << 8 | f[3], f[4] << 8 | f[5]
        cs += ["Slave ID: %d" % f[0], "Function %d: %s" % (fc, FUNC_NAME[fc])]
        if fc in (3, 4):
            cs += ["Start at address 0x%X / %d" % (a, 10000 * fc + 1 + a), "Read %d units of data" % q]
        elif fc == 6:
            cs += ["Address 0x%X / %d" % (a, a + 30000), "Register Value 0x%X / %d" % (q, q)]
        elif fc == 16:
            cs += ["Start at address 0x%X / %d" % (a, 30001 + a), "Write %d Registers" % q,
                   "Byte count: %d" % f[6]] + ["Value 0x%X" % b for b in f[7:-2]]
        c = crc16(f[:-2])
        cs.append("CRC correct" if not r["bad"] else "CRC should be %d %d" % (c & 0xFF, c >> 8))
        p = r["resp"]
        if p is None:
            continue
        sc.append("Slave ID: %d" % slave)
        if p[1] == 3:
            sc += ["Function 3: Read Holding Registers", "Byte count: %d" % p[2]]
            sc += ["0x%04X / %d" % (v, v) for v in (p[i] << 8 | p[i + 1] for i in range(3, 3 + p[2], 2))]
        elif p[1] == 6:
            a, v = p[2] << 8 | p[3], p[4] << 8 | p[5]
            sc += ["Function 6: Write Single Register", "Address 0x%X / %d" % (a, a + 30000),
                   "Register Value 0x%X / %d" % (v, v)]
        else:
            sc += ["Error for function %d: %s" % (p[1] - 0x80, FUNC_NAME[p[1] - 0x80]),
                   "Error 1: Illegal Function"]
        sc.append("CRC correct")
    return sc, cs


def decoded(vcd):
    """(server->client texts, client->server texts, error-indication
    annotations, uart problem annotations, all annotations)."""
    anns = pj.decode(vcd, STACK)
    rows = {}
    for a in anns:
        if a.pd.startswith("modbus"):
            rows.setdefault(a.row, []).append(a)
    uart_bad = [a for a in anns if a.pd.startswith("uart") and (a.text in UART_BAD or "arning" in a.row
                                                                 or "reak" in a.row)]
    return ([a.text for a in rows.get(SC_ROW, [])], [a.text for a in rows.get(CS_ROW, [])],
            rows.get(ERR_ROW, []), uart_bad, anns)


def decode_problems(vcd, slave, reqs, clk_hz):
    """[] when sigrok reads exactly the expected exchange with no warning
    or error, except the CRC errors of the client's deliberately bad
    requests (an error text in the client's row and the frame mark the
    decoder puts on such a frame); otherwise what is wrong."""
    sc, cs, err, uart_bad, anns = decoded(vcd)
    want_sc, want_cs = expected_texts(slave, reqs)
    out = []
    if uart_bad:
        out.append("uart: %s" % [(round(a.start / 1e3), a.row, a.text) for a in uart_bad[:5]])
    if sc != want_sc:
        out.append("server->client row (Keyer): %s" % _diff(want_sc, sc))
    if cs != want_cs:
        out.append("client->server row (the judge's requests): %s" % _diff(want_cs, cs))
    T_ns = 1e9 / BAUD
    bad = [(r["start"] * 1e9 / clk_hz - T_ns, r["end"] * 1e9 / clk_hz + T_ns) for r in reqs
           if r["bad"] and "end" in r]
    if any("end" not in r for r in reqs):
        out.append("the client sent %d of %d requests (TX was not idle high long enough)"
                   % (len([r for r in reqs if "end" in r]), len(reqs)))
    for a in err:
        if not any(s <= a.start and a.end <= e for s, e in bad):
            out.append("error mark at %.0f us: %s" % (a.start / 1e3, a.text))
    if out:
        out.append("rows seen: %s" % pj.rows(anns))
    return out


def _diff(want, got):
    for i, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return "item %d: want %r, read %r (want %d items, read %d)" % (i, w, g, len(want), len(got))
    return "want %d items, read %d; first extra or missing: %r" % (
        len(want), len(got), (got[len(want):] or want[len(got):])[:3])


def tx_characters(edges, T):
    """(cycle TX first goes high, [(start cycle, [(offset, level)])],
    problems) of a TX edge list. A recording made from reset starts low
    (uo pins are 0 at reset) and its first rise is the firmware setting
    the idle level; a recording that starts high has its first rise at 0."""
    probs = []
    if not edges:
        return None, [], ["no TX recording"]
    if edges[0][1] == 1:
        first_high, rest = edges[0][0], edges[1:]
    elif len(edges) > 1:
        first_high, rest = edges[1][0], edges[2:]
    else:
        return None, [], ["TX never goes high"]
    chars = []
    i = 0
    while i < len(rest):
        c0, v = rest[i]
        if v != 0:
            probs.append("TX rises at cycle %d outside a character" % c0)
            i += 1
            continue
        inner, j = [], i + 1
        while j < len(rest) and rest[j][0] < c0 + (CHAR - 0.5) * T:
            inner.append((rest[j][0] - c0, rest[j][1]))
            j += 1
        if not inner or inner[-1][1] != 1:
            probs.append("character at cycle %d does not end high (no stop bit)" % c0)
        chars.append((c0, inner))
        i = j
    return first_high, chars, probs


def timing_problems(sc_edges, reqs, clk_hz, t_end):
    """What sigrok does not check, measured on Keyer's TX edges."""
    T = bit_time(clk_hz)
    first_high, chars, out = tx_characters(sc_edges, T)
    if first_high is None:
        return out
    if first_high > T:
        out.append("TX goes high at cycle %d, more than one bit time (%.0f cycles) into the run" % (first_high, T))
    for c0, inner in chars:
        for off, _ in inner:
            k = round(off / T)
            if abs(off - k * T) > RATE_TOL * k * T + 2:
                out.append("edge %d cycles into the character at %d: %.3f bit times" % (off, c0, off / T))
        if c0 + CHAR * T * (1 - RATE_TOL) - 2 > t_end:
            out.append("character at %d not finished when the run ends" % c0)
    starts = [c for c, _ in chars]
    for a, b in zip(starts, starts[1:]):
        if b - a < CHAR * T * (1 - RATE_TOL) - 2:
            out.append("character at %d starts %.3f bit times after the one before (stop bit cut short)"
                       % (b, (b - a) / T))
    timed = [r for r in reqs if "end" in r]
    if len(timed) < len(reqs):
        out.append("the client sent %d of %d requests" % (len(timed), len(reqs)))
    for c in starts:
        if not timed or c < timed[0]["end"]:
            out.append("TX sends at cycle %d before the first request has ended" % c)
        elif any(r["start"] <= c < r["end"] for r in timed):
            out.append("TX sends at cycle %d during a request" % c)
    nxt = [r["start"] for r in timed[1:]] + [t_end + 1]
    for r, n in zip(timed, nxt):
        mine = [c for c in starts if r["end"] <= c < n]
        if not mine:
            continue
        g = (mine[0] - r["end"]) / T
        if g < T35:
            out.append("response at %d starts %.2f bit times after the request (t3.5 is %.1f)" % (mine[0], g, T35))
        if g > RESP_MAX:
            out.append("response at %d starts %.2f bit times after the request (at most %d)" % (mine[0], g, RESP_MAX))
        for a, b in zip(mine, mine[1:]):
            gap = (b - a) / T - CHAR
            if gap > T15:
                out.append("%.2f bit times of silence inside the response at %d (t1.5 is %.1f)" % (gap, a, T15))
    return out


# ---------------------------------------------------------------- runs

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (the writer's hand-in; KEYER_FW_DIR picks another folder)" % path
    return path


_RUNS = {}


def run_fw(clk_hz, path=None, seed=25):
    """The firmware against the client: (rig, client, slave, timed
    requests, t_end). Cached per clock for the real firmware."""
    key = (clk_hz, seed)
    if path is None and key in _RUNS:
        return _RUNS[key]
    slave, reqs, stream = make_plan(seed)
    rig = pj.Rig(path or fw_file(), clk_hz)
    cl = rig.add(Client(reqs, clk_hz))
    rig.send([slave] + stream)
    rig.run(until=lambda r: cl.finished is not None, limit=run_limit(reqs, clk_hz))
    out = (rig, cl, slave, cl.reqs, rig.cycle)
    if path is None:
        _RUNS[key] = out
    return out


def flip_two_bits(edges, start, T):
    """A copy of TX with data bits 2 and 3 of the character starting at
    `start` inverted: the parity still holds, so only the CRC can tell."""
    return pj.invert(edges, int(start + 3 * T), int(start + 5 * T))


def first_read_response_char(chars, reqs):
    """The start cycle of the first register-value character of the first
    read response (its fourth character)."""
    for r, n in zip(reqs, [x.get("start") for x in reqs[1:]] + [None]):
        if r["resp"] is not None and r["resp"][1] == 3:
            mine = [c for c, _ in chars if c >= r["end"] and (n is None or c < n)]
            return mine[3] if len(mine) > 3 else None
    return None


# ---------------------------------------------------------------- tests

def timing_faults(report):
    """The LATE, UNBOUNDED and LIMIT lines of a --check-timing report, waived
    or not (the repository's CI refuses them; waived WAITS lines pass)."""
    return [l for l in report.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", l)]


@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS))
def test_modbus_fits(clk_hz):
    """60 and 50 MHz: at most 256 words; --check-timing at both clocks and
    with no -D (the source's own CLK_HZ) passes with no LATE, UNBOUNDED or
    LIMIT line."""
    if clk_hz is None:
        cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(pj.__file__)), "keyerasm.py"),
               fw_file(), "--check-timing"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        _, _, words = pj.assemble(fw_file(), clk_hz)
        assert words <= 256
        ok, report = pj.check_timing(fw_file(), clk_hz)
    assert ok, report
    assert not timing_faults(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_modbus_decodes(clk_hz, tmp_path):
    rig, cl, slave, reqs, t_end = run_fw(clk_hz)
    assert cl.finished is not None, "the run did not finish: TX was never idle long enough for the next request"
    probs = decode_problems(rig.vcd(tmp_path / "m.vcd", PINS), slave, reqs, clk_hz)
    assert not probs, "\n".join(probs)
    want = expected_outbox(reqs)
    got = bytes(rig.out[0])
    assert got == want, "outbox: want %s, got %s" % (want.hex(), got.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_modbus_timing(clk_hz):
    rig, cl, slave, reqs, t_end = run_fw(clk_hz)
    probs = timing_problems(rig.edges(TX), reqs, clk_hz, t_end)
    assert not probs, "\n".join(probs[:20])
    assert cl.finished is not None, "the run did not finish"


@pj.need_sigrok()
def test_modbus_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, cl, slave, reqs, t_end = run_fw(clk)
    e = rig.edges(TX)
    _, chars, _ = tx_characters(e, bit_time(clk))
    c = first_read_response_char(chars, reqs)
    assert c is not None, "no read response on TX"
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"sc": flip_two_bits(e, c, bit_time(clk))})
    sc, _, _, _, _ = decoded(vcd)
    want_sc, _ = expected_texts(slave, reqs)
    assert sc != want_sc
    assert any(t.startswith("CRC should be") for t in sc), sc


def test_modbus_selfcheck_crc():
    """The judge's CRC against the specification's worked example (KT25.18),
    and the zero residue over a whole frame that TASK.md mentions."""
    assert crc16([0x02, 0x07]) == 0x1241
    assert adu([0x02, 0x07])[-2:] == bytes([0x41, 0x12])
    assert adu([0x11, 0x03, 0x00, 0x6B, 0x00, 0x03])[-2:] == bytes([0x76, 0x87])
    slave, reqs, _ = make_plan()
    for r in reqs:
        assert (crc16(r["frame"]) == 0) == (not r["bad"])
        if r["resp"] is not None:
            assert crc16(r["resp"]) == 0


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [pj.CLOCKS[0], RTL_CLK_HZ])
def test_modbus_selfcheck_model(clk_hz, tmp_path):
    slave, reqs, _ = make_plan()
    edges, timed, t_end = model_run(reqs, clk_hz)
    vcd = pj.write_vcd(tmp_path / "m.vcd", clk_hz, edges, t_end)
    probs = decode_problems(vcd, slave, timed, clk_hz)
    assert not probs, "\n".join(probs)
    assert not timing_problems(edges["sc"], timed, clk_hz, t_end)
    # broken copies: two data bits, and a reply that comes too soon
    T = bit_time(clk_hz)
    _, chars, _ = tx_characters(edges["sc"], T)
    c = first_read_response_char(chars, timed)
    b = dict(edges, sc=flip_two_bits(edges["sc"], c, T))
    sc, _, _, _, _ = decoded(pj.write_vcd(tmp_path / "b.vcd", clk_hz, b, t_end))
    assert any(t.startswith("CRC should be") for t in sc)
    assert decode_problems(pj.write_vcd(tmp_path / "b2.vcd", clk_hz, b, t_end), slave, timed, clk_hz)
    # the limits TASK.md gives: the decoder still reads them, the timing check passes
    for kw in (dict(reply_bits=T35 + 0.1), dict(reply_bits=RESP_MAX - 0.1), dict(resp_gap=T15 - 0.1),
               dict(rate=1 - 0.9 * RATE_TOL), dict(rate=1 + 0.9 * RATE_TOL), dict(first_high=T)):
        e, t, te = model_run(reqs, clk_hz, **kw)
        assert not timing_problems(e["sc"], t, clk_hz, te), (kw, timing_problems(e["sc"], t, clk_hz, te)[:3])
        assert not decode_problems(pj.write_vcd(tmp_path / "l.vcd", clk_hz, e, te), slave, t, clk_hz), kw
    # and just past them the timing check fails
    for kw, word in ((dict(reply_bits=T35 - 1), "t3.5"), (dict(reply_bits=RESP_MAX + 1), "at most"),
                     (dict(resp_gap=T15 + 1), "t1.5"), (dict(rate=1 - 2 * RATE_TOL), "bit times"),
                     (dict(rate=1 + 2 * RATE_TOL), "bit times"), (dict(first_high=2 * T), "goes high")):
        e, t, te = model_run(reqs, clk_hz, **kw)
        assert any(word in p for p in timing_problems(e["sc"], t, clk_hz, te)), (kw, word)


@pj.need_sigrok()
@pytest.mark.parametrize("src", ["        halt\n", "        set 21\n        halt\n"], ids=["halt", "idle-halt"])
def test_modbus_selfcheck_null(src, tmp_path):
    """A firmware that only halts (TX stays low, so the client never sends)
    and one that sets TX idle and halts (the client sends, nobody answers)
    both fail the decode check. Run at RTL_CLK_HZ to keep it short."""
    null = tmp_path / "null.s"
    null.write_text(src)
    clk = RTL_CLK_HZ
    rig, cl, slave, reqs, t_end = run_fw(clk, str(null))
    probs = decode_problems(rig.vcd(tmp_path / "n.vcd", PINS), slave, reqs, clk)
    assert probs
    assert expected_outbox(reqs) != bytes(rig.out[0])


@pj.need_sigrok()
def test_modbus_selfcheck_client(tmp_path):
    """The judge's client, driven cycle by cycle against a model server (no
    firmware), at RTL_CLK_HZ: every request is sent, the run ends inside
    run_limit, and the recording passes the decode and timing checks. The
    same for rtl_case() and its check()."""
    clk = RTL_CLK_HZ
    slave, reqs, _ = make_plan()
    cl = Client(reqs, clk)
    rig = FakeRig(clk, cl.reqs)
    rig.run([cl], lambda: cl.finished is not None, run_limit(reqs, clk))
    assert cl.finished is not None and all("end" in r for r in cl.reqs)
    assert not decode_problems(rig.vcd(tmp_path / "c.vcd", PINS), slave, cl.reqs, clk)
    assert not timing_problems(rig.edges(TX), cl.reqs, clk, rig.cycle)
    case = rtl_case(clk)
    rig = FakeRig(clk, case["client"].reqs)
    rig.run(case["models"], lambda: False, case["cycles"])
    case["check"](rig)
    assert not timing_problems(rig.edges(TX), case["client"].reqs, clk, rig.cycle)
    late = rtl_case(clk)
    rig = FakeRig(clk, late["client"].reqs, reply_bits=RESP_MAX - 1)
    rig.run(late["models"], lambda: False, late["cycles"])
    late["check"](rig)                       # the slowest answer allowed still fits the run


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench (tools/bench_catalogue.py, which cannot run it: the case needs the
    judge's client on ui3). One read of two holding registers."""
    clk = clk_hz
    slave = 0x11
    data = [0x02, 0x2B, 0x00, 0x64]
    req = dict(frame=adu([slave, 3, 0x00, 0x6B, 0x00, 0x02]), gaps=None, bad=False,
               resp=adu([slave, 3, 4] + data))
    client = Client([req], clk)
    cycles = run_limit([req], clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            sc, cs, err, uart_bad, anns = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        want_sc, want_cs = expected_texts(slave, [req])
        assert not uart_bad and not err, (uart_bad[:3], err[:3])
        assert cs == want_cs, "client->server: %s" % _diff(want_cs, cs)
        assert sc == want_sc, "server->client: %s" % _diff(want_sc, sc)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[slave] + data, models=[client],
                cycles=cycles, pins=PINS, check=check, client=client)


@pj.need_sigrok()
def test_modbus_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert not timing_problems(rig.edges(TX), case["client"].reqs, case["clk_hz"], rig.cycle)
