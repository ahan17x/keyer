"""Judge for catalogue protocol 29, `sdcard_sd`: Keyer as the host of an SD
card in SD bus mode, on CLK and CMD (the DAT lines are not used).

The firmware (sdcard_sd.s, written from TASK.md) takes commands from thread
0's inbox, sends each as a 48-bit command token with its CRC7 on CMD while
it clocks CLK, reads the card's response token on CMD and puts its bytes in
the outbox. The judge plays the card with a Python model on the pins
(`Card`), records CLK and CMD, and hands the recording to sigrok's
`sdcard_sd` decoder at the pinned commit. The decoder does not check CRC7,
so the judge compares every bit sigrok read (its "Raw bits" row) with the
tokens it computed itself, CRC7 included.

Facts (facts.md, SK29.1 is ATP's microSD datasheet; the SD Association's
Physical Layer Simplified Specification was not downloaded, see report.md):
K29.1 command format, K29.2 response formats, K29.3 CRC7, K29.4 MSB first,
K29.5 clock rate, K29.6 clock phases, set-up and hold, K29.8 74 clocks with
CMD high, K29.9 CMD push-pull with a pull-up, K29.11 response types.
Unverified: K29.12 (the card's response starts 2 to 64 clocks after the
command, Ncr) and K29.13 (8 clocks between tokens, Nrc and Ncc).
"""

import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sdcard_sd.s"
CLK = 21                   # uo5: SD CLK, driven by Keyer
CMD = 4                    # uio4: SD CMD, push-pull by whoever sends, pull-up otherwise
PINS = {"clk": CLK, "cmd": CMD}
SD_HZ = 250_000            # the sheet's CLK: at most 400 kHz (K29.5), 4 samples a period at 1 MS/s
FOD_MAX_HZ = 400_000       # K29.5
T_PHASE_NS = 10            # K29.6: tWL, tWH
T_SETUP_NS = 5             # K29.6: tISU, tIH
INIT_CLOCKS = 74           # K29.8
GAP_CLOCKS = 8             # K29.13 (unverified): Nrc, Ncc
NCR_MIN, NCR_MAX = 2, 64   # K29.12 (unverified)
R2_CMDS = (2, 9, 10)       # K29.11: CMD2, CMD9, CMD10 answer with R2 (136 bits)
STACK = ["sdcard_sd:cmd=cmd:clk=clk"]


def half(clk_hz):
    """Core cycles in each CLK phase at SD_HZ: 120 at 60 MHz, 100 at 50 MHz."""
    return int(round(clk_hz / (2 * SD_HZ)))


# ---------------------------------------------------------------- tokens

def crc7(bits):
    """K29.3: G(x) = x^7 + x^3 + 1, first bit first, register starts at 0."""
    c = 0
    for b in bits:
        fb = b ^ ((c >> 6) & 1)
        c = (c << 1) & 0x7F
        if fb:
            c ^= 0x09
    return c


def to_bits(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def pack(bits):
    return bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))


def command_bits(index, arg):
    """K29.1: start 0, transmission 1, index, argument, CRC7, end 1."""
    head = [0, 1] + to_bits(index, 6) + to_bits(arg, 32)
    return head + to_bits(crc7(head), 7) + [1]


def response_bits(index, arg, acmd, rng):
    """The card's answer (K29.2, K29.11): None for CMD0, R2 for CMD2/9/10,
    R3 for ACMD41, otherwise a 48-bit token with the command index (R1, R1b,
    R6, R7; R7 echoes the argument's low 12 bits)."""
    if not acmd and index == 0:
        return None
    if not acmd and index in R2_CMDS:
        body = [rng.randrange(2) for _ in range(120)]
        return [0, 0] + [1] * 6 + body + to_bits(crc7(body), 7) + [1]
    if acmd and index == 41:
        return [0, 0] + [1] * 6 + to_bits(rng.getrandbits(32), 32) + [1] * 7 + [1]
    payload = arg & 0xFFF if (not acmd and index == 8) else rng.getrandbits(32)
    head = [0, 0] + to_bits(index, 6) + to_bits(payload, 32)
    return head + to_bits(crc7(head), 7) + [1]


def entry(index, arg, acmd, rng, ncr, silent=False):
    resp = response_bits(index, arg, acmd, rng)
    kind = 0 if resp is None else (2 if len(resp) == 136 else 1)
    return dict(index=index, arg=arg, acmd=acmd, cmd=command_bits(index, arg), kind=kind,
                resp=None if silent else resp, ncr=ncr, silent=silent)


def script(seed=29, extra=4):
    """An initialisation-like sequence with random arguments and random card
    answers, then `extra` random commands. Ncr runs from 2 to 64."""
    rng = random.Random(seed)
    order = [(0, False), (8, False), (55, False), (41, True), (2, False), (3, False),
             (9, False), (7, False), (55, False), (6, True), (13, False)]
    pool = [(0, False), (10, False), (13, False), (16, False), (32, False), (33, False),
            (41, True), (42, True), (23, True)]
    for _ in range(extra):
        i, a = rng.choice(pool)
        order += [(55, False), (i, True)] if a else [(i, False)]
    out = []
    fixed = [NCR_MIN, NCR_MAX]            # the first two answers: the shortest and longest Ncr
    for i, a in order:
        ncr = fixed.pop(0) if (fixed and (a or i != 0)) else rng.randrange(NCR_MIN, NCR_MAX + 1)
        out.append(entry(i, rng.getrandbits(32), a, rng, ncr))
    return out


def inbox(scr):
    """Five bytes a command: kind << 6 | index, then the argument, MSB first."""
    out = []
    for e in scr:
        out += [(e["kind"] << 6) | e["index"]] + list(e["arg"].to_bytes(4, "big"))
    return out


def outbox(scr):
    """The response token's bytes, MSB first; 0xFF for no response."""
    out = b""
    for e in scr:
        if e["kind"]:
            out += pack(e["resp"]) if e["resp"] else b"\xff"
    return out


def tokens(scr):
    """The bit strings on CMD in order."""
    out = []
    for e in scr:
        out.append(e["cmd"])
        if e["resp"]:
            out.append(e["resp"])
    return out


# ---------------------------------------------------------------- the card

class Card:
    """The judge's SD card on CMD, written against the Rig interface. It
    samples CMD at each CLK rising edge; after the n-th command it answers
    with script entry n's response, starting `ncr` clocks after the end bit
    (start bit at rising edge E + 1 + ncr), each bit driven one core cycle
    after a CLK falling edge (tODLY <= 50 ns, K29.7), and releases CMD (the
    pull-up) at the falling edge after its end bit. It records the commands it
    received and every cycle at which Keyer drove CMD while the card did."""

    def __init__(self, scr):
        self.scr = scr
        self.prev = 0
        self.edge = 0
        self.rx = None
        self.got = []
        self.resp = None            # (bits, first edge)
        self.driving = False
        self.contention = []

    def __call__(self, rig):
        clk = rig.level(CLK)
        if self.driving and rig.driven(CMD):
            self.contention.append(rig.cycle)
        if clk and not self.prev:
            self.edge += 1
            self._rise(rig.level(CMD))
        elif self.prev and not clk:
            self._fall(rig)
        self.prev = clk

    def _rise(self, v):
        if self.resp is not None:
            return
        if self.rx is None:
            if v == 0:
                self.rx = [0]
            return
        self.rx.append(v)
        if len(self.rx) == 48:
            self.got.append(self.rx)
            self.rx = None
            n = len(self.got) - 1
            e = self.scr[n] if n < len(self.scr) else None
            if e is not None and e["resp"]:
                self.resp = (e["resp"], self.edge + 1 + e["ncr"])

    def _fall(self, rig):
        if self.resp is None:
            return
        bits, first = self.resp
        i = self.edge + 1 - first
        if 0 <= i < len(bits):
            rig.set_ext(CMD, bits[i])
            self.driving = True
        elif i == len(bits):
            rig.set_ext(CMD, 1)
            self.driving = False
            self.resp = None


# ---------------------------------------------------------------- runs

def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist yet: the firmware for TASK.md (sdcard_sd) is missing" % p)
    return p


def clocks_needed(scr):
    n = INIT_CLOCKS
    for e in scr:
        n += 48 + GAP_CLOCKS + 1
        if e["kind"]:
            n += 1 + (e["ncr"] + len(e["resp"]) if e["resp"] else NCR_MAX + 1)
    return n


def run_fw(clk_hz, scr, path=None):
    rig = pj.Rig(fw_file(path), clk_hz)
    card = rig.add(Card(scr))
    rig.send(inbox(scr))
    period = 2 * half(clk_hz)
    limit = 3 * clocks_needed(scr) * period + len(scr) * 5 * pj.HOST_GAP
    rig.run(until=lambda r: len(card.got) >= len(scr) and card.resp is None, limit=limit)
    rig.run(cycles=2 * (GAP_CLOCKS + 4) * period)
    return rig, card


def model_edges(scr, clk_hz, lead=10):
    """The judge's own waveform of host and card: 74 clocks, then each
    command, Ncr idle clocks and the response, then 8 idle clocks. CMD
    changes one cycle after CLK falls."""
    h = half(clk_hz)
    slots = [1] * INIT_CLOCKS
    for e in scr:
        slots += e["cmd"]
        if e["resp"]:
            slots += [1] * e["ncr"] + e["resp"]
        elif e["kind"]:
            slots += [1] * (NCR_MAX + 1)
        slots += [1] * GAP_CLOCKS
    clk, cmd = [(0, 0)], [(0, 1)]
    t = lead
    for b in slots:
        if cmd[-1][1] != b:
            cmd.append((t + 1, b))
        clk += [(t + h, 1), (t + 2 * h, 0)]
        t += 2 * h
    return {"clk": clk, "cmd": cmd}, t + lead


class PyHost:
    """A Python SD host on a stand-in rig, for the self-check of `Card`
    without firmware: it does what TASK.md asks of the firmware (74 clocks,
    command, release, wait up to 65 edges for a start bit, read, 8 clocks)
    and offers the card the Rig calls it uses (cycle, level, set_ext,
    driven)."""

    def __init__(self, scr, clk_hz):
        self.scr, self.h = scr, half(clk_hz)
        self.cycle, self.clk, self.drive, self.ext = 0, 0, None, 1
        self.out = b""
        self.trace = {"clk": [(0, 0)], "cmd": [(0, 1)]}

    def level(self, pin):
        if pin == CLK:
            return self.clk
        return self.ext if self.drive is None else self.drive

    def set_ext(self, pin, v):
        self.ext = v

    def driven(self, pin):
        return self.drive is not None

    def run(self, card):
        for _ in self._host():
            card(self)
            self.cycle += 1
            for n, v in (("clk", self.clk), ("cmd", self.level(CMD))):
                if self.trace[n][-1][1] != v:
                    self.trace[n].append((self.cycle, v))

    def _clock(self, bit=None):
        """One CLK period; CMD set (or released, bit None) a cycle after the
        fall. Yields cycles; returns the CMD level at the rising edge."""
        self.clk = 0
        yield
        self.drive = bit
        for _ in range(self.h - 1):
            yield
        self.clk = 1
        v = self.level(CMD)
        for _ in range(self.h):
            yield
        return v

    def _host(self):
        for _ in range(10):
            yield
        for _ in range(INIT_CLOCKS):
            yield from self._clock(1)
        for e in self.scr:
            for b in e["cmd"]:
                yield from self._clock(b)
            if e["kind"]:
                bits = []
                for _ in range(NCR_MAX + 1):
                    if (yield from self._clock(None)) == 0:
                        bits = [0]
                        break
                if bits:
                    for _ in range(47 if e["kind"] == 1 else 135):
                        bits.append((yield from self._clock(None)))
                    self.out += pack(bits)
                else:
                    self.out += b"\xff"
            for _ in range(GAP_CLOCKS):
                yield from self._clock(None)
        self.clk = 0
        for _ in range(self.h):
            yield


# ---------------------------------------------------------------- checks

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def rising(edges):
    return [c for (c, v) in edges[1:] if v == 1]


def samples(clk_e, cmd_e):
    """[(cycle, CMD level)] at every CLK rising edge: what a card and the
    decoder read."""
    return [(c, level_at(cmd_e, c)) for c in rising(clk_e)]


def decoded(vcd):
    """[(kind text, bits)]: each token sigrok's Commands row shows, with the
    bits of its Raw bits row."""
    anns = pj.decode(vcd, STACK)
    raw = [a for a in anns if a.row == "Raw bits"]
    out = []
    for a in (a for a in anns if a.row == "Commands"):
        bits = [int(b.text) for b in raw if a.start <= b.start < a.end]
        out.append((a.text, bits))
    return out


def decode_problems(got, scr):
    """Differences between what sigrok read and the tokens of `scr`."""
    want = []
    for e in scr:
        want.append(("%sCMD%d " % ("A" if e["acmd"] else "", e["index"]), e["cmd"]))
        if e["resp"]:
            want.append(("Response: R2" if len(e["resp"]) == 136 else "Response: R", e["resp"]))
    probs = []
    if len(got) != len(want):
        probs.append("sigrok read %d tokens, %d were sent: %s" % (len(got), len(want), [g[0] for g in got][:8]))
    for k, ((wt, wb), (gt, gb)) in enumerate(zip(want, got)):
        if not gt.startswith(wt):
            probs.append("token %d: sigrok says %r, expected %r" % (k, gt, wt))
        if gb != wb:
            probs.append("token %d bits: sigrok read %s, sent %s" % (k, pack_hex(gb), pack_hex(wb)))
    return probs


def pack_hex(bits):
    return "".join(map(str, bits))


def timing_problems(clk_e, cmd_e, scr, clk_hz):
    """The limits the decoder does not check, in core cycles (TASK.md)."""
    probs = []
    h = half(clk_hz)
    cyc = lambda ns: max(1, int(math.ceil(ns * clk_hz / 1e9)))   # noqa: E731
    # CLK phases. The level from reset to the first edge is not a phase.
    for c0, n, v in pj.pulses(clk_e):
        if c0 == 0:
            continue
        if n < max(h - 1, cyc(T_PHASE_NS)):
            probs.append("CLK %s for %d cycles at %d (at least %d)" % ("high" if v else "low", n, c0, h - 1))
    r = rising(clk_e)
    for a, b in zip(r, r[1:]):
        if b - a < int(math.ceil(clk_hz / FOD_MAX_HZ)):
            probs.append("CLK period %d cycles at %d: faster than 400 kHz" % (b - a, a))
    # CMD edges: only while CLK is low, at least tISU before the next rising
    # edge, and only for a bit of a token (the next rising edge samples one).
    s = samples(clk_e, cmd_e)
    toks = parse(s, scr, probs)
    in_tok = set()
    for k0, k1 in toks:
        in_tok.update(s[k][0] for k in range(k0, k1))
    for c, v in cmd_e[1:]:
        if level_at(clk_e, c) != 0:
            probs.append("CMD changed at %d while CLK was high" % c)
        nxt = [x for x in r if x >= c]
        if not nxt:
            probs.append("CMD changed at %d after the last CLK edge" % c)
            continue
        if nxt[0] - c < cyc(T_SETUP_NS):
            probs.append("CMD changed at %d, %d cycles before CLK rose" % (c, nxt[0] - c))
        if nxt[0] not in in_tok:
            probs.append("CMD changed at %d outside a token (no start bit follows)" % c)
    return probs


def parse(s, scr, probs):
    """Cut the samples into the tokens of `scr`: [(first, end) index ranges].
    Appends to `probs` what breaks the 74-clock, Ncc and Nrc rules."""
    out = []
    k = 0
    prev_end = None
    for n, e in enumerate(scr):
        while k < len(s) and s[k][1] == 1:
            k += 1
        if k + 48 > len(s):
            probs.append("command %d (CMD%d) not found on CMD" % (n, e["index"]))
            return out
        if prev_end is None and k < INIT_CLOCKS:
            probs.append("first start bit after %d clocks with CMD high (at least %d)" % (k, INIT_CLOCKS))
        if prev_end is not None and k - prev_end < GAP_CLOCKS:
            probs.append("command %d starts %d clocks after the token before (at least %d idle)" %
                         (n, k - prev_end, GAP_CLOCKS))
        out.append((k, k + 48))
        k += 48
        end = k
        if e["kind"] and e["resp"]:
            j = k
            while j < len(s) and s[j][1] == 1:
                j += 1
            n_bits = len(e["resp"])
            if j + n_bits > len(s):
                probs.append("response %d not found on CMD" % n)
                return out
            out.append((j, j + n_bits))
            end = k = j + n_bits
        elif e["kind"]:
            end = k + NCR_MAX + 1          # the host waits out Ncr before giving up
        prev_end = end
        k = max(k, end)
    tail = len(s) - prev_end if prev_end is not None else 0
    if any(v == 0 for _, v in s[k:]):
        probs.append("CMD low at a CLK edge after the last token")
    if tail < GAP_CLOCKS:
        probs.append("only %d clocks after the last token (at least %d)" % (tail, GAP_CLOCKS))
    return out


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_sd_fits(clk_hz):
    p = fw_file()
    _, _, words = pj.assemble(p, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_sd_decodes(clk_hz, tmp_path):
    scr = script()
    rig, card = run_fw(clk_hz, scr)
    got = decoded(rig.vcd(tmp_path / "sd.vcd", PINS))
    probs = decode_problems(got, scr)
    assert not probs, probs[:6]
    out = bytes(rig.out[0])
    assert out == outbox(scr), "outbox %s, the card sent %s" % (out.hex(), outbox(scr).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sdcard_sd_timing(clk_hz):
    scr = script()
    rig, card = run_fw(clk_hz, scr)
    assert not card.contention, "Keyer drove CMD while the card answered, cycles %s" % card.contention[:5]
    bad = [n for n, (g, e) in enumerate(zip(card.got, scr)) if g != e["cmd"]]
    assert len(card.got) == len(scr) and not bad, "the card received %d of %d commands, wrong: %s" % (
        len(card.got), len(scr), bad[:5])
    probs = timing_problems(rig.edges(CLK), rig.edges(CMD), scr, clk_hz)
    assert not probs, probs[:6]


def test_sdcard_sd_no_response():
    """A command the card does not answer: 0xFF in the outbox, and the next
    command goes out after the 65 clocks of Ncr and 8 more."""
    rng = random.Random(7)
    scr = [entry(13, rng.getrandbits(32), False, rng, 2, silent=True),
           entry(13, rng.getrandbits(32), False, rng, 5)]
    rig, card = run_fw(pj.CLOCKS[0], scr)
    assert bytes(rig.out[0]) == outbox(scr), "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), outbox(scr).hex())
    probs = timing_problems(rig.edges(CLK), rig.edges(CMD), scr, pj.CLOCKS[0])
    assert not probs, probs[:6]


@pj.need_sigrok()
def test_sdcard_sd_broken(tmp_path):
    scr = script()
    clk = pj.CLOCKS[0]
    rig, _ = run_fw(clk, scr)
    e, s = rig.edges(CMD), samples(rig.edges(CLK), rig.edges(CMD))
    k = next(i for i, (_, v) in enumerate(s) if v == 0) + 20       # an argument bit of the first command
    h = half(clk)
    broken = pj.invert(e, s[k][0] - h // 2, s[k][0] + h // 2)
    got = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"cmd": broken}))
    assert decode_problems(got, scr)


@pj.need_sigrok()
def test_sdcard_sd_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    scr = script()
    sig, t_end = model_edges(scr, clk)
    got = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end))
    assert not decode_problems(got, scr), decode_problems(got, scr)[:6]
    assert not timing_problems(sig["clk"], sig["cmd"], scr, clk)
    s = samples(sig["clk"], sig["cmd"])
    k = INIT_CLOCKS + 20
    h = half(clk)
    broken = pj.invert(sig["cmd"], s[k][0] - h // 2, s[k][0] + h // 2)
    got = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, dict(sig, cmd=broken), t_end))
    assert decode_problems(got, scr)
    # the timing check fails a reset glitch on CMD and a short init
    glitch = [(0, 1), (5, 0), (8, 1)] + sig["cmd"][1:]
    assert timing_problems(sig["clk"], glitch, scr, clk)
    short = script(extra=0)
    sig2, _ = model_edges(short, clk)
    cut = rising(sig2["clk"])[10]
    clk2 = [(0, 0)] + [(c, v) for c, v in sig2["clk"][1:] if c > cut]
    assert timing_problems(clk2, sig2["cmd"], short, clk)


@pj.need_sigrok()
def test_sdcard_sd_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    scr = script()
    rig, _ = run_fw(pj.CLOCKS[0], scr, str(null))
    got = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert decode_problems(got, scr)


@pj.need_sigrok()
def test_sdcard_sd_selfcheck_card(tmp_path):
    """The card model against a Python host: the host reads every answer,
    sigrok reads the whole exchange, the timing check passes, and a command
    the card leaves unanswered gives 0xFF."""
    clk = pj.CLOCKS[0]
    scr = script()
    rng = random.Random(3)
    scr.insert(3, entry(13, rng.getrandbits(32), False, rng, 2, silent=True))
    host = PyHost(scr, clk)
    card = Card(scr)
    host.run(card)
    assert host.out == outbox(scr)
    assert not card.contention and [e["cmd"] for e in scr] == card.got
    sig = host.trace
    assert not timing_problems(sig["clk"], sig["cmd"], scr, clk), timing_problems(sig["clk"], sig["cmd"], scr, clk)[:6]
    # sigrok cannot follow an unanswered command (it takes the next command
    # for the answer), so it reads the exchange without one
    scr2 = [e for e in scr if not e["silent"]]
    host2 = PyHost(scr2, clk)
    host2.run(Card(scr2))
    got = decoded(pj.write_vcd(tmp_path / "h.vcd", clk, host2.trace, host2.cycle))
    assert not decode_problems(got, scr2), decode_problems(got, scr2)[:6]


def test_sdcard_sd_selfcheck_crc7():
    """CRC7 against the values every SD host sends: CMD0 with argument 0
    ends in the byte 0x95, CMD8 with 0x1AA in 0x87 (K29.3)."""
    assert pack(command_bits(0, 0))[-1] == 0x95
    assert pack(command_bits(8, 0x1AA))[-1] == 0x87


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run (tools/bench_catalogue.py, at the
    board's 50 MHz): three CMD0 (no response, so no card model is needed and
    the bench can record it), whose arguments carry the message. CLK stays at
    250 kHz, 4 samples a period at the analyser's 1 MS/s."""
    clk = clk_hz
    rng = random.Random(0)
    args = (0x4B657965, 0x7200FF5A, 0x00000000)          # "Keye", "r", 0x00, 0xFF, 0x5A, then CMD0's usual 0
    scr = [entry(0, a, False, rng, NCR_MIN) for a in args]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        probs = decode_problems(got, scr)
        assert not probs, probs[:6]

    cycles = (clocks_needed(scr) + 2 * GAP_CLOCKS) * 2 * half(clk) + 64
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(scr), models=[], cycles=cycles,
                pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_sdcard_sd_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
