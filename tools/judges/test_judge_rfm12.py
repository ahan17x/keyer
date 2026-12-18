"""Judge for catalogue protocol T2-12, `rfm12` (HopeRF RFM12 / RFM12B FSK
transceiver control, stacked on `spi`). Tier 2.

Keyer is the microcontroller: the SPI master that configures an RFM12B and
sends packets through its TX register (RFM12B datasheet, "TX register
buffered data transmission"). The judge plays the module: a Python model on
the pins answers every command on SDO with the status word and keeps the
module's two-byte TX latch, which the RF side empties at the programmed bit
rate. The firmware therefore also receives: it reads RGIT (status bit 15)
before every TX register write.

Facts (KT12.n) are in facts.md beside this file; TASK.md states each one.

Pins (bench set, F-007): nSEL uio4 (pin 4, pulled up, so it reads high from
reset), SCK uo5 (21), SDI uo6 (22), SDO ui3 (11, driven by the model).

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: sigrok's spi + rfm12 at the pinned commit show the expected
  command sequence (runs of status reads collapsed) with the frame's bytes
  in the Transmitter register commands, the status read before each write
  shows RGIT, and no warning or unknown-command annotation; the outbox
  carries one acknowledgement byte (the length) per message;
- timing: the SPI limits of the datasheet on the edges (KT12.2), 16 clocks
  per nSEL low period, SCK low at both nSEL edges, and the module model's
  verdict: no TX register overwrite, no underrun before the checksum byte,
  every frame on air before the transmitter is switched off;
- broken: an edited recording does not decode to the same content.
"""

import bisect
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "rfm12.s"
NSEL, SCK, SDI, SDO = 4, 21, 22, 11
PINS = {"nsel": NSEL, "sck": SCK, "sdi": SDI, "sdo": SDO}
STACK = ["spi:clk=sck:mosi=sdi:miso=sdo:cs=nsel:cs_polarity=active-low:cpol=0:cpha=0:"
         "bitorder=msb-first:wordsize=8", "rfm12"]
ANN = "spi=warning,rfm12=cmd:param:return:interpretation"   # 'disabled' bits hidden

RTL_CLK_HZ = 250_000      # the RTL run and the bench clock (at most 250 kHz)

# The command words (KT12.4 to KT12.9); TASK.md lists the same.
STATUS = 0x0000
CFG_IDLE = 0x8017         # el=0 ef=0, 433 MHz band, 12.0 pF
CFG_TX = 0x8097           # el=1 (TX register on), the rest as above
PWR_IDLE = 0x8209         # ex=1 (crystal), dc=1 (no clock output)
PWR_TX = 0x8239           # et=1 es=1 ex=1 dc=1
TXCONF = 0x9850           # deviation M=5 (90 kHz), 0 dB
RATE_FAST = 0x06          # data rate parameter at 60 and 50 MHz: 49.26 kbps
RATE_SLOW = 0xA3          # in rtl_case (250 kHz core clock): cs=1, R=35, 1.197 kbps
PREAMBLE = (0xAA, 0xAA, 0xAA)
SYNC = (0x2D, 0xD4)       # KT12.12
DUMMY = 0xAA
T_TX_ON_NS = 250_000      # KT12.11, transmitter turn-on time (typical)
POLL_TAIL_NS = 50_000     # the run ends this long after the last outbox byte


# ---------------------------------------------------------------- the frame

def checksum(data):
    """The frame's checksum: the low 8 bits of the sum of LEN and the
    payload bytes (the judge's framing, after HopeRF's RF12B example)."""
    return (len(data) + sum(data)) & 0xFF


def frame(data):
    """The bytes the firmware writes to the TX register for one message."""
    return list(PREAMBLE) + list(SYNC) + [len(data)] + list(data) + [checksum(data), DUMMY]


def on_air(data):
    """What must be on air before et is cleared: the two preloaded 0xAA
    (KT12.10) and the frame up to its checksum (the dummy may be cut)."""
    return [0xAA, 0xAA] + frame(data)[:-1]


def bit_ns(rate):
    """KT12.7: BR = 10000 / 29 / (R + 1) / (1 + 7 cs) kbps."""
    r, cs = rate & 0x7F, rate >> 7
    kbps = 10000.0 / 29.0 / (r + 1) / (1 + 7 * cs)
    return 1e6 / kbps


def byte_ns(rate):
    return 8 * bit_ns(rate)


def commands(msgs, rate):
    """The expected command words, with STATUS standing for a run of one or
    more status reads."""
    out = [STATUS, CFG_IDLE, PWR_IDLE, 0xC600 | rate, TXCONF]
    for data in msgs:
        out += [CFG_TX, PWR_TX]
        for b in frame(data):
            out += [STATUS, 0xB800 | b]
        out += [STATUS, PWR_IDLE, CFG_IDLE]
    return out


def budget_ns(msgs, rate):
    """The longest a run lasts (TASK.md): 5 ms, and per message of n bytes
    2 ms plus n + 12 byte times."""
    return 5e6 + sum(2e6 + (len(d) + 12) * byte_ns(rate) for d in msgs)


def inbox(msgs, rate):
    out = [rate]
    for d in msgs:
        out += [len(d)] + list(d)
    return out


def messages():
    rng = random.Random(12)
    return [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))) for _ in range(4)]


# ---------------------------------------------------------------- the module

class Module:
    """The RFM12B as the judge models it, driven by the levels of nSEL, SCK
    and SDI at times in ns. It answers on SDO, executes the commands it is
    sent and keeps the TX latch, and records what went wrong.

    SDO: at nSEL's fall the status word is latched and its bit 15 (RGIT)
    put on SDO; each SCK fall moves to the next bit (KT12.3). The status
    word has RGIT (bit 15), POR (bit 14, until the first status read) and
    RGUR (bit 13); the other bits read 0. SDI is taken on SCK's rise
    (KT12.1). A command executes when nSEL rises after exactly 16 clocks.

    TX latch (KT12.10): setting et with el set fills it with 0xAA 0xAA;
    after T_TX_ON_NS the first byte starts to shift out, a byte every
    8 bit times. RGIT = el and et and fewer than two bytes held (the
    shifting byte counts). A write with RGIT = 0 is an overwrite; a byte
    ending with nothing behind it is an underrun (KT12.14).
    """

    def __init__(self):
        self.nsel, self.sck, self.sdo = 1, 0, 0
        self.bits = self.word = self.out = 0
        self.por = True
        self.el = self.et = False
        self.rate = 0x23            # POR default C623h (KT12.13)
        self.held = []
        self.t_done = None          # when the shifting byte ends
        self.sent = []              # bytes completed since et was set
        self.underruns = []         # len(self.sent) at each underrun
        self.frames = []            # per et period: (sent, underruns)
        self.cmds = []              # (t_ns, word, reply, rises): every command executed
        self.rises = []
        self.errors = []
        self.t = 0.0

    def rgit(self):
        return self.el and self.et and len(self.held) < 2

    def status(self):
        return (int(self.rgit()) << 15) | (int(self.por) << 14) | (int(bool(self.underruns)) << 13)

    def advance(self, t):
        while self.t_done is not None and self.t_done <= t:
            tc = self.t_done
            self.sent.append(self.held.pop(0))
            if self.held:
                self.t_done = tc + byte_ns(self.rate)
            else:
                self.underruns.append(len(self.sent))
                self.t_done = None
        self.t = t

    def tx_off(self, t):
        if self.et or self.held or self.sent:
            self.frames.append((list(self.sent), list(self.underruns), t))
        self.held, self.sent, self.underruns, self.t_done = [], [], [], None

    def execute(self, t, w, reply):
        self.cmds.append((t, w, reply, self.rises))
        hi = w >> 8
        if w == STATUS:
            self.por = False
        elif hi == 0x80:
            el = bool(w & 0x80)
            if self.el and not el:
                self.tx_off(t)
            self.el = el
        elif hi == 0x82:
            et = bool(w & 0x20)
            if et and not self.et:
                if self.el:
                    self.held, self.sent, self.underruns = [0xAA, 0xAA], [], []
                    self.t_done = t + T_TX_ON_NS + byte_ns(self.rate)
                else:
                    self.errors.append("%.0f ns: et set while el is 0" % t)
            if self.et and not et:
                self.tx_off(t)
            self.et = et
        elif hi == 0xC6:
            if self.et:
                self.errors.append("%.0f ns: data rate changed while transmitting" % t)
            self.rate = w & 0xFF
        elif hi == 0xB8:
            if not (self.el and self.et):
                self.errors.append("%.0f ns: TX register write 0x%04X with el or et off" % (t, w))
            elif len(self.held) >= 2:
                self.errors.append("%.0f ns: TX register overwrite 0x%04X (RGIT was 0)" % (t, w))
                self.held[-1] = w & 0xFF
            else:
                self.held.append(w & 0xFF)
                if self.t_done is None:          # after an underrun
                    self.t_done = t + byte_ns(self.rate)

    def update(self, t, nsel, sck, sdi, cycle=None):
        """New pin levels at time t (ns); returns the SDO level."""
        self.advance(t)
        if nsel != self.nsel:
            if sck:
                self.errors.append("%.0f ns: SCK high when nSEL changed" % t)
            if nsel == 0:
                self.bits, self.word, self.rises = 0, 0, []
                self.out = self.status()
                self.sdo = (self.out >> 15) & 1
            else:
                if self.bits != 16:
                    self.errors.append("%.0f ns: %d clocks in one nSEL low period, not 16" % (t, self.bits))
                else:
                    self.execute(t, self.word, self.out)
            self.nsel = nsel
        if sck != self.sck:
            if nsel == 0:
                if sck:
                    self.word = ((self.word << 1) | sdi) & 0xFFFF
                    self.bits += 1
                    self.rises.append(cycle if cycle is not None else t)
                else:
                    self.sdo = (self.out >> (15 - self.bits)) & 1 if self.bits < 16 else 0
            self.sck = sck
        return self.sdo


def line_model(mod=None):
    """The module on the Rig's pins: model(rig), run before every cycle."""
    mod = mod or Module()
    state = {"sdo": 0}

    def model(rig):
        p = rig.m.pad()
        c = rig.cycle
        sdo = mod.update(rig.ns(c), (p >> NSEL) & 1, (p >> SCK) & 1, (p >> SDI) & 1, cycle=c)
        if sdo != state["sdo"]:
            rig.set_ext(SDO, sdo)
            state["sdo"] = sdo
    model.module = mod
    return model


def replay(rig):
    """A fresh Module run over the recorded nSEL, SCK and SDI edges: what the
    module did, from the recording alone (also a bench recording)."""
    e = {n: rig.edges(PINS[n]) for n in ("nsel", "sck", "sdi")}
    cycles = sorted({c for n in e for c, _ in e[n]})
    idx = {n: 0 for n in e}
    lv = {n: e[n][0][1] for n in e}
    mod = Module()
    for c in cycles:
        for n in e:
            while idx[n] < len(e[n]) and e[n][idx[n]][0] <= c:
                lv[n] = e[n][idx[n]][1]
                idx[n] += 1
        mod.update(rig.ns(c), lv["nsel"], lv["sck"], lv["sdi"], cycle=c)
    return mod


def module_problems(mod, msgs):
    """The module's verdict on a run: errors, overwrites, underruns inside a
    frame, frames not on air."""
    out = list(mod.errors)
    if len(mod.frames) != len(msgs):
        out.append("%d transmissions (et periods) for %d messages" % (len(mod.frames), len(msgs)))
    for i, ((sent, under, t), data) in enumerate(zip(mod.frames, msgs)):
        want = on_air(data)
        if sent[:len(want)] != want:
            out.append("message %d: on air %s, wanted %s before et was cleared"
                       % (i, bytes(sent).hex(), bytes(want).hex()))
        bad = [u for u in under if u < len(want)]
        if bad:
            out.append("message %d: TX register underrun after %d of %d bytes" % (i, bad[0], len(want)))
    return out


# ---------------------------------------------------------------- the judge's own master

def model_edges(msgs, rate, clk_hz, half=15, gap=40):
    """The judge's own waveform: a Python master doing what TASK.md asks,
    against the module model. Returns ({name: edges}, t_end)."""
    mod = Module()
    e = {n: [(0, v)] for n, v in (("nsel", 1), ("sck", 0), ("sdi", 0), ("sdo", 0))}
    lv = {"nsel": 1, "sck": 0, "sdi": 0}
    t = [gap]

    def put(n, v):
        if lv[n] != v:
            lv[n] = v
            e[n].append((t[0], v))
        sdo = mod.update(t[0] * 1e9 / clk_hz, lv["nsel"], lv["sck"], lv["sdi"], cycle=t[0])
        if e["sdo"][-1][1] != sdo:
            e["sdo"].append((t[0], sdo))
        return sdo

    def xfer(w):
        put("nsel", 0)
        t[0] += half
        reply = 0
        for i in range(16):
            put("sdi", (w >> (15 - i)) & 1)
            t[0] += half // 2
            reply = (reply << 1) | mod.sdo
            put("sck", 1)
            t[0] += half
            put("sck", 0)
            t[0] += half - half // 2
        put("sdi", 0)
        put("nsel", 1)
        t[0] += gap
        return reply

    def poll():
        while not xfer(STATUS) & 0x8000:
            pass

    xfer(STATUS)
    for w in (CFG_IDLE, PWR_IDLE, 0xC600 | rate, TXCONF):
        xfer(w)
    for data in msgs:
        xfer(CFG_TX)
        xfer(PWR_TX)
        for b in frame(data):
            poll()
            xfer(0xB800 | b)
        poll()
        xfer(PWR_IDLE)
        xfer(CFG_IDLE)
    return e, t[0] + 100, mod


# ---------------------------------------------------------------- decoding

HEADS = ("Status read command", "Configuration command", "Power management",
         "Frequency setting", "Data rate command", "Receiver control command",
         "Data filter command", "FIFO and reset command", "Synchron pattern command",
         "FIFO read command", "AFC command", "Transceiver control command",
         "PLL setting command", "Transmitter register command", "Software reset command",
         "Wake-up timer command", "Low duty cycle command", "Low battery detector command")
PWR_NAMES = ("Receiver chain", "Baseband circuit", "Transmission", "Synthesizer",
             "Crystal oscillator", "Low battery detector", "Wake-up timer",
             "Clock output off switch")


def expect_token(w):
    """What sigrok's rfm12 shows for a command word (rows Commands, with the
    'disabled' class filtered out), for the words TASK.md uses."""
    hi, lo = w >> 8, w & 0xFF
    if w == STATUS:
        return ("Status read command",)
    if hi == 0x80:
        band = ("315", "433", "868", "915")[(lo >> 4) & 3]
        bits = [n for n, m in (("Internal data register", 0x80), ("FIFO mode", 0x40)) if lo & m]
        return tuple(["Configuration command"] + bits +
                     ["Frequency: %sMHz" % band, "Capacitance: %.1fpF" % (8.5 + (lo & 0xF) * 0.5)])
    if hi == 0x82:
        return tuple(["Power management"] + [n for i, n in enumerate(PWR_NAMES) if lo & (0x80 >> i)])
    if hi == 0xC6:
        return ("Data rate command", "%3.1fkbps" % (1e6 / bit_ns(lo)))
    if hi == 0x98:
        return ("Transceiver control command", "FSK frequency delta: %dkHz" % (15 * (lo >> 4)),
                "Relative power: %dB" % (lo & 7))
    if hi == 0xB8:
        return ("Transmitter register command", "Data: %d" % lo)
    raise ValueError("no expected text for 0x%04X" % w)


def decoded(vcd):
    """(tokens, status_ok, problems). tokens: the rfm12 commands as tuples of
    their Commands-row texts, with every run of status reads collapsed into
    one; status_ok: for each such run, whether its last read showed RGIT;
    problems: spi warnings and rfm12 unknown commands."""
    anns = pj.decode(vcd, STACK, ann=ANN)
    problems = [a for a in anns if a.pd.startswith("spi")]
    cmds = []
    for a in anns:
        if not a.pd.startswith("rfm12"):
            continue
        if a.row == "Commands" and (a.text in HEADS or a.text.startswith("Unknown command")):
            cmds.append([a.text, [], []])
            if a.text.startswith("Unknown"):
                problems.append(a)
        elif cmds and a.row == "Commands":
            cmds[-1][1].append(a.text)
        elif cmds and a.row == "Returns":
            cmds[-1][2].append(a.text)
    tokens, rgit = [], []
    for head, params, rets in cmds:
        if head == "Status read command":
            if tokens and tokens[-1] == ("Status read command",):
                rgit[-1] = "RGIT/FFIT" in rets
                continue
            rgit.append("RGIT/FFIT" in rets)
        tokens.append(tuple([head] + params))
    return tokens, rgit, problems


def expected_rgit(msgs):
    """For each status-read run in commands(): must its last read show RGIT?
    (All but the first, which only clears POR.)"""
    n = 1 + sum(len(frame(d)) + 1 for d in msgs)
    return [None] + [True] * (n - 1)


def judge_decode(vcd, msgs, rate):
    """Assert that the recording decodes to the messages; returns tokens."""
    tokens, rgit, problems = decoded(vcd)
    assert not problems, "sigrok warnings or unknown commands: %s" % [(a.row, a.text) for a in problems[:5]]
    want = [expect_token(w) for w in commands(msgs, rate)]
    sent = [bytes(int(t[1][6:]) for t in tokens if t[0] == "Transmitter register command")]
    wsent = [bytes(b for d in msgs for b in frame(d))]
    assert sent == wsent, "TX register bytes: sent %s, wanted %s" % (sent[0].hex(), wsent[0].hex())
    for i, (g, w) in enumerate(zip(tokens, want)):
        assert g == w, "command %d (status-read runs counted as one): sigrok read %s, wanted %s" % (i, g, w)
    assert len(tokens) == len(want), "%d commands decoded, %d wanted; the end: %s" % (
        len(tokens), len(want), tokens[len(want):][:3] or want[len(tokens):][:3])
    for i, (g, w) in enumerate(zip(rgit, expected_rgit(msgs))):
        assert w is None or g == w, "status-read run %d: the last read did not show RGIT" % i
    return tokens


# ---------------------------------------------------------------- timing (KT12.2)

def spi_timing(edges, ns, t_end):
    """Problems with the SPI timing of KT12.2 on recorded edges ({name:
    edges in cycles}); `ns` converts cycles to ns."""
    out = []
    sck_c = [c for c, _ in edges["sck"]]
    sdi_c = [c for c, _ in edges["sdi"][1:]]

    def sck_level(c):
        i = bisect.bisect_right(sck_c, c) - 1
        return edges["sck"][max(i, 0)][1]

    nsel = edges["nsel"]
    lows = [(c, nsel[i + 1][0] if i + 1 < len(nsel) else None)
            for i, (c, v) in enumerate(nsel) if v == 0]
    if lows and lows[0][0] == 0:
        out.append("nSEL low from the start of the recording")
    for (c0, c1), nxt in zip(lows, lows[1:] + [(None, None)]):
        if c1 is None:
            out.append("nSEL still low at the end (fell at cycle %d)" % c0)
            continue
        if nxt[0] is not None and ns(nxt[0] - c1) < 25:
            out.append("cycle %d: nSEL high %.1f ns, under tSHI 25 ns" % (c1, ns(nxt[0] - c1)))
        if sck_level(c0) or sck_level(c1):
            out.append("cycle %d: SCK high at an nSEL edge (mode 0 idles low)" % c0)
        sck = edges["sck"][bisect.bisect_right(sck_c, c0):bisect.bisect_left(sck_c, c1)]
        rises = [c for c, v in sck if v == 1]
        falls = [c for c, v in sck if v == 0]
        if len(rises) != 16 or len(falls) != 16:
            out.append("cycle %d: %d SCK rises in one nSEL low period, not 16" % (c0, len(rises)))
            continue
        if ns(rises[0] - c0) < 10:
            out.append("cycle %d: tSS %.1f ns < 10 ns" % (c0, ns(rises[0] - c0)))
        if ns(c1 - falls[-1]) < 10:
            out.append("cycle %d: tSH %.1f ns < 10 ns" % (c0, ns(c1 - falls[-1])))
        for r, f in zip(rises, falls):
            if ns(f - r) < 25:
                out.append("cycle %d: SCK high %.1f ns < tCH 25 ns" % (r, ns(f - r)))
        for f, r in zip(falls, rises[1:]):
            if ns(r - f) < 25:
                out.append("cycle %d: SCK low %.1f ns < tCL 25 ns" % (f, ns(r - f)))
        for r in rises:
            i = bisect.bisect_right(sdi_c, r)
            if i and ns(r - sdi_c[i - 1]) < 5:
                out.append("cycle %d: SDI changed %.1f ns before SCK rose (tDS 5 ns)" % (r, ns(r - sdi_c[i - 1])))
            elif i < len(sdi_c) and ns(sdi_c[i] - r) < 5:
                out.append("cycle %d: SDI changed %.1f ns after SCK rose (tDH 5 ns)" % (r, ns(sdi_c[i] - r)))
    return out


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, path=None, msgs=None, rate=RATE_FAST):
    msgs = messages() if msgs is None else msgs
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    model = rig.add(line_model())
    rig.send(inbox(msgs, rate))
    limit = rig.cycles(budget_ns(msgs, rate))
    rig.run(until=lambda r: len(r.out[0]) >= len(msgs), limit=limit)
    rig.run(cycles=min(rig.cycles(POLL_TAIL_NS), max(0, limit - rig.cycle)))
    return rig, msgs, model.module


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (KEYER_FW_DIR=%s)" % (pj.fw_path(FW), os.environ.get("KEYER_FW_DIR")))


def timing_faults(report):
    """Lines of a --check-timing report that the repository's CI refuses,
    waived or not (FB-007): LATE, UNBOUNDED and LIMIT."""
    return [ln for ln in report.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", ln)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (None,))
def test_rfm12_fits(clk_hz):
    """60 and 50 MHz: at most 256 words and --check-timing with 0 faults; at
    both and with no -D (the source's own CLK_HZ): no LATE, UNBOUNDED or
    LIMIT line, even a waived one."""
    need_fw()
    if clk_hz is None:
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                            pj.fw_path(FW), "--check-timing"], capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not timing_faults(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rfm12_decodes(clk_hz, tmp_path):
    need_fw()
    rig, msgs, _ = run_fw(clk_hz)
    judge_decode(rig.vcd(tmp_path / "rfm12.vcd", PINS), msgs, RATE_FAST)
    assert rig.out[0] == [len(d) for d in msgs], "outbox %s, wanted the lengths %s" % (
        rig.out[0], [len(d) for d in msgs])
    # each LEN goes out after that message's closing 8017h has ended (nSEL high)
    ends = [t for t, w, _, _ in replay(rig).cmds if w == CFG_IDLE][1:]
    for i, (c, t) in enumerate(zip(rig.out_at[0], ends)):
        assert rig.ns(c) >= t, "message %d: LEN pushed at %.0f ns, before its closing 8017h ended at %.0f ns" % (
            i, rig.ns(c), t)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_rfm12_timing(clk_hz):
    need_fw()
    rig, msgs, mod = run_fw(clk_hz)
    edges = {n: rig.edges(p) for n, p in PINS.items()}
    probs = spi_timing(edges, rig.ns, rig.cycle)
    assert not probs, probs[:5]
    probs = module_problems(mod, msgs)
    assert not probs, probs[:5]
    probs = module_problems(replay(rig), msgs)
    assert not probs, probs[:5]


def first_write(mod):
    """(rises in cycles) of the first TX register write."""
    for t, w, _, r in mod.cmds:
        if w >> 8 == 0xB8:
            return r
    pytest.fail("no TX register write (0xB8xx) in the recording")


@pj.need_sigrok()
def test_rfm12_broken(tmp_path):
    need_fw()
    rig, msgs, mod = run_fw(pj.CLOCKS[0])
    rises = first_write(replay(rig))
    e = rig.edges(SDI)
    broken = pj.invert(e, rises[8] - 1, rises[15] + 1)        # the data byte of the first write
    with pytest.raises(AssertionError):
        judge_decode(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdi": broken}), msgs, RATE_FAST)


@pj.need_sigrok()
def test_rfm12_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    edges, t_end, mod = model_edges(msgs, RATE_FAST, clk)
    assert t_end * 1e9 / clk <= budget_ns(msgs, RATE_FAST)
    judge_decode(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end), msgs, RATE_FAST)
    ns = lambda c: c * 1e9 / clk  # noqa: E731
    assert not spi_timing(edges, ns, t_end)
    assert not module_problems(mod, msgs), module_problems(mod, msgs)
    # a broken copy: the data byte of the first TX register write inverted
    rises = first_write(mod)
    broken = pj.invert(edges["sdi"], rises[8] - 1, rises[15] + 1)
    with pytest.raises(AssertionError):
        judge_decode(pj.write_vcd(tmp_path / "mb.vcd", clk, dict(edges, sdi=broken), t_end), msgs, RATE_FAST)
    # the timing check sees a clock pulse too short and an SDI edge on SCK's rise
    sck = list(edges["sck"])
    i = next(k for k, (c, v) in enumerate(sck) if v == 1)
    sck[i + 1] = (sck[i][0] + 1, 0)
    assert spi_timing(dict(edges, sck=sck), ns, t_end)
    sdi = pj.invert(edges["sdi"], rises[3], rises[3] + 5)
    assert spi_timing(dict(edges, sdi=sdi), ns, t_end)
    # the replay of the recorded edges reaches the same verdict as the live model
    rep = replay(FakeRig(edges, clk, t_end))
    assert [f[:2] for f in rep.frames] == [f[:2] for f in mod.frames]
    assert not module_problems(rep, msgs)


class FakeRig:
    """Recorded edges offered as the part of the Rig a check reads."""

    def __init__(self, edges, clk_hz, t_end=None):
        self._e, self.clk_hz = edges, clk_hz
        self.cycle = t_end or max(c for e in edges.values() for c, _ in e) + 1

    def edges(self, pin):
        return self._e[[n for n, p in PINS.items() if p == pin][0]]

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end or self.cycle, res_ns)


def test_rfm12_selfcheck_overwrite():
    """The module model refuses a master that writes without polling."""
    clk = pj.CLOCKS[0]
    msgs = messages()[:1]
    mod = Module()
    t = [100]

    def xfer(w):
        mod.update(t[0] * 1e9 / clk, 0, 0, 0)
        t[0] += 10
        for i in range(16):
            mod.update(t[0] * 1e9 / clk, 0, 1, (w >> (15 - i)) & 1)
            t[0] += 10
            mod.update(t[0] * 1e9 / clk, 0, 0, (w >> (15 - i)) & 1)
            t[0] += 10
        mod.update(t[0] * 1e9 / clk, 1, 0, 0)
        t[0] += 10

    for w in commands(msgs, RATE_FAST):
        if w != STATUS:
            xfer(w)
    assert any("overwrite" in p for p in module_problems(mod, msgs))


@pj.need_sigrok()
def test_rfm12_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs, _ = run_fw(pj.CLOCKS[0], str(null), msgs=messages()[:1])
    with pytest.raises(AssertionError):
        judge_decode(rig.vcd(tmp_path / "n.vcd", PINS), msgs, RATE_FAST)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, which passes the board's clock):
    one short message at a core clock of at most 250 kHz, with the slow
    data rate. The module model is on the pins, so the bench (no model)
    cannot run this case."""
    clk = min(int(clk_hz), RTL_CLK_HZ)
    msgs = [b"Keyer"]
    rate = RATE_SLOW

    def check(rig):
        mod = replay(rig)
        probs = module_problems(mod, msgs)
        assert not probs, probs[:5]
        edges = {n: rig.edges(p) for n, p in PINS.items() if n != "sdo"}
        probs = spi_timing(edges, rig.ns, None)
        assert not probs, probs[:5]
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), msgs, rate)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(msgs, rate),
                cycles=int(budget_ns(msgs, rate) * clk / 1e9), models=[line_model()],
                pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_rfm12_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
