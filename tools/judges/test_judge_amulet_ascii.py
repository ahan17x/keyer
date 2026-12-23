"""Hidden judge, tier 2 T60 `amulet_ascii` (Amulet LCD ASCII protocol, over
`uart`). The firmware's writer sees TASK.md only.

Keyer is the external processor (the master) of an Amulet Easy GUI display:
it sends "Set byte / word / string variable" commands (0xD5, 0xD6, 0xD7, the
data in ASCII hex) at 115200 baud 8N1 on uo5 (the display's DIN) and reads
the display's answer on ui3 (the display's DOUT), which it copies to thread
0's outbox. The judge plays the display with a Python model on the pins
(`Display`): it reads DIN, answers each valid command with the echo (opcode
+ 0x10, the default) or with an ACK 0xF0 (SlaveAckRsp), 20 to 300 us after
the command's last stop bit, with 0 to 120 us between its bytes.

Checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing with no
  fault and no LATE, UNBOUNDED or LIMIT line (with -D at both clocks and
  with no -D);
- decodes: sigrok's `uart` then `amulet_ascii` read every command and every
  answer, byte for byte and field for field, with no warning on any layer;
  the outbox holds every answer;
- timing: what the decoder does not check (bit grid within T/50, stop bit,
  idle before the first frame, half duplex), on the DIN edges in cycles;
- broken: one inverted data bit on DIN does not decode to the same;
- self-checks without firmware: the judge's own waveform (its own master
  against the same display model) passes decode and timing, broken copies
  fail; a firmware that only halts fails.
"""

import collections
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "amulet_ascii.s"
DIN = 21                   # uo5: Keyer's TX, the display's input (master -> slave)
DOUT = 11                  # ui3: the display's output, Keyer's RX (slave -> master)
PINS = {"din": DIN, "dout": DOUT}
BAUD = 115200              # KT60.1: the Amulet's default rate
STACK = ["uart:rx=din:tx=dout:baudrate=%d" % BAUD, "amulet_ascii"]
HEX = b"0123456789ABCDEF"  # KT60.6: upper case only
TOL = 1.0 / 50             # of a bit time: the bit grid tolerance (judge's choice)
DELAY_NS = (20_000, 300_000)   # the display answers this long after the command's stop bit
GAP_NS = 120_000               # and leaves 0 to this between its bytes (KT60.11)
UP_BY = 64                 # cycles: DIN high by then
RTL_RUN_NS = 1_500_000     # the RTL / bench run: 90,000 cycles at 60 MHz

NAMES = {0xD5: "Set byte variable (SBV)", 0xD6: "Set word variable (SWV)",
         0xD7: "Set string variable (SSV)", 0xE5: "Set byte variable reply (SBVR)",
         0xE6: "Set word variable reply (SWVR)", 0xE7: "Set string variable reply (SSVR)",
         0xF0: "Acknowledgment (ACK)"}


# ---------------------------------------------------------------- messages

def command(host):
    """The wire bytes of one host message (TASK.md, host interface)."""
    op, a = host[0], host[1]
    if op == 0xD5:
        return bytes([op]) + b"%02X%02X" % (a, host[2])
    if op == 0xD6:
        return bytes([op]) + b"%02X%02X%02X" % (a, host[2], host[3])
    if op == 0xD7:
        return bytes([op]) + b"%02X" % a + bytes(host[3:3 + host[2]]) + b"\x00"
    raise ValueError(host)


def answer(cmd, mode):
    """The display's answer: the echo with the response opcode, or ACK."""
    return b"\xf0" if mode == "ack" else bytes([cmd[0] + 0x10]) + cmd[1:]


def entry(host, mode, delay_ns, gaps_ns):
    cmd = command(host)
    rep = answer(cmd, mode)
    return dict(host=bytes(host), cmd=cmd, mode=mode, reply=rep, delay_ns=delay_ns,
                gaps_ns=list(gaps_ns)[:len(rep) - 1])


def script(seed=60):
    """Nine messages, three of each kind, random content with a fixed seed;
    strings of 1 and 18 characters among them, the second and the seventh
    answered with ACK."""
    rng = random.Random(seed)
    kinds = [0xD5, 0xD6, 0xD7] * 3
    rng.shuffle(kinds)
    lengths = [1, 18, rng.randrange(2, 18)]
    acks = {1, 6}
    out = []
    first_byte = True
    for i, k in enumerate(kinds):
        if k == 0xD5:
            host = [k, rng.randrange(256), rng.randrange(256)]
            if first_byte:                  # the FAQ's example, KT60.12
                host, first_byte = [k, 0x00, 0xFF], False
        elif k == 0xD6:
            host = [k, rng.randrange(256), rng.randrange(256), rng.randrange(256)]
        else:
            n = lengths.pop(0)
            chars = [rng.randrange(0x20, 0x7F) for _ in range(n)]
            if 2 < n < 18:                  # a quote and a backslash, for the JSON trace (FB-010)
                chars[:2] = [ord('"'), ord("\\")]
            host = [k, rng.randrange(199), n] + chars
        mode = "ack" if i in acks else "echo"
        delay = rng.randrange(*DELAY_NS)
        gaps = [rng.choice((0, rng.randrange(GAP_NS + 1))) for _ in range(40)]
        out.append(entry(host, mode, delay, gaps))
    return out


SCRIPT = script()


def rtl_script():
    return [entry([0xD7, 0x12, 2, ord("H"), ord("i")], "echo", 30_000, [0] * 8)]


def wire_cycles(scr, clk_hz):
    """The line time of a script at full rate: every frame, the display's
    delays and gaps."""
    t = clk_hz / BAUD
    frames = sum(len(e["cmd"]) + len(e["reply"]) for e in scr)
    ns = sum(e["delay_ns"] + sum(e["gaps_ns"]) for e in scr)
    return frames * 10 * t + ns * clk_hz / 1e9


def run_limit(scr, clk_hz):
    """TASK.md: a run is cut at 1 ms plus twice the wire time."""
    return int(clk_hz / 1000 + 2 * wire_cycles(scr, clk_hz))


# ---------------------------------------------------------------- the display

class Display:
    """The Amulet display on the pins (KT60.2 to KT60.9), written against the
    Rig interface only. It reads DIN at mid-bit, hunts for a command byte,
    takes a command only when every byte is valid (upper-case hex, string
    characters 0x20 to 0x7E, 0x00 at the end) and answers it on DOUT as the
    script's next entry says. An invalid command gets no answer (KT60.4)."""

    def __init__(self, scr, din=DIN, dout=DOUT):
        self.scr = list(scr)
        self.din, self.dout = din, dout
        self.t = None
        self.prev = 0                   # DIN is low at reset
        self.start = None
        self.bits = []
        self.buf = None
        self.k = 0                      # commands answered
        self.got = []                   # (start cycle, byte) of every DIN frame
        self.commands = []              # valid commands, in order
        self.windows = []               # (end of the command's stop bit, end of the answer)
        self.answers = []
        self.events = collections.deque()
        self.errors = []

    def busy_until(self):
        return self.windows[-1][1] if self.windows else 0

    def done(self, cycle):
        return self.k >= len(self.scr) and not self.events and cycle >= self.busy_until()

    def __call__(self, rig):
        c = rig.cycle
        if self.t is None:
            self.t = rig.cycles(1e9) / BAUD
            rig.set_ext(self.dout, 1)
        ev = self.events
        while ev and ev[0][0] <= c:
            rig.set_ext(self.dout, ev.popleft()[1])
        v = rig.level(self.din)
        if self.start is None:
            if v == 0 and self.prev == 1:
                self.start, self.bits = c, []
        else:
            i = len(self.bits)
            if c >= self.start + (i + 0.5) * self.t:
                self.bits.append(v)
                if i == 0 and v:
                    self.start = None           # a glitch, not a start bit
                elif i == 9:
                    s, self.start = self.start, None
                    b = sum(bit << n for n, bit in enumerate(self.bits[1:9]))
                    self.got.append((s, b))
                    if not v:
                        self.errors.append("cycle %d: DIN frame 0x%02X has a low stop bit" % (s, b))
                        self.buf = None
                    else:
                        self.byte(b, s)
        self.prev = v

    def byte(self, b, s):
        if s < self.busy_until():
            self.errors.append("cycle %d: DIN frame 0x%02X sent before the display's answer ended "
                               "(cycle %d)" % (s, b, self.busy_until()))
        if 0xD0 <= b <= 0xDF or 0xE0 <= b <= 0xF7:
            if b not in (0xD5, 0xD6, 0xD7):
                self.errors.append("cycle %d: command byte 0x%02X is not one the judge sent" % (s, b))
                self.buf = None
                return
            if self.buf is not None:
                self.errors.append("cycle %d: command %s cut short by 0x%02X" % (s, bytes(self.buf).hex(), b))
            self.buf = bytearray([b])
            return
        if self.buf is None:
            self.errors.append("cycle %d: DIN byte 0x%02X outside a command" % (s, b))
            return
        op, n = self.buf[0], len(self.buf)
        if op == 0xD7 and n >= 3:
            if b == 0:
                self.buf.append(b)
                return self.complete(s)
            if 0x20 <= b <= 0x7E:
                self.buf.append(b)
                return
        elif b in HEX:
            self.buf.append(b)
            if len(self.buf) == {0xD5: 5, 0xD6: 7}.get(op, 0):
                self.complete(s)
            return
        self.errors.append("cycle %d: invalid byte 0x%02X in command %s; no answer"
                           % (s, b, bytes(self.buf).hex()))
        self.buf = None

    def complete(self, s):
        cmd, self.buf = bytes(self.buf), None
        self.commands.append(cmd)
        if self.k >= len(self.scr):
            self.errors.append("cycle %d: command %s after the last message; no answer" % (s, cmd.hex()))
            return
        e = self.scr[self.k]
        self.k += 1
        if cmd != e["cmd"]:
            self.errors.append("command %d: expected %s, read %s" % (self.k, e["cmd"].hex(), cmd.hex()))
        rep = answer(cmd, e["mode"])
        self.answers.append(rep)
        t, ns = self.t, self.t * BAUD / 1e9          # cycles per bit, cycles per ns
        end = s + 10 * t
        at = end + e["delay_ns"] * ns
        gaps = e["gaps_ns"] + [0] * len(rep)
        for j, b in enumerate(rep):
            for i, bit in enumerate([0] + [(b >> n) & 1 for n in range(8)] + [1]):
                self.events.append((int(round(at + i * t)), bit))
            last = at
            at += 10 * t + gaps[j] * ns
        self.windows.append((int(end), int(round(last + 10 * t))))


# ---------------------------------------------------------------- the judge's own master

class Line:
    """The Rig interface on two bare lines, for the judge's own waveform: a
    model's set_ext shows on the pad one cycle later, as on the chip."""

    def __init__(self, clk_hz):
        self.clk_hz = int(clk_hz)
        self.cycle = 0
        self.lv = {DIN: 0, DOUT: 0}
        self.rec = {DIN: [(0, 0)], DOUT: [(0, 0)]}
        self.pend = {}
        self.models = []

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.lv[pin]

    def set_ext(self, pin, v):
        self.pend[pin] = 1 if v else 0

    def step(self):
        for m in self.models:
            m(self)
        self.cycle += 1
        for p, v in self.pend.items():
            if self.lv[p] != v:
                self.lv[p] = v
                self.rec[p].append((self.cycle, v))
        self.pend = {}

    def edges(self, pin):
        return self.rec[pin]


class Master:
    """The judge's own Keyer: DIN high at once, each command at full rate
    after one bit time of idle, the next only after the display's answer."""

    def __init__(self, scr, display):
        self.cmds = [e["cmd"] for e in scr]
        self.d = display
        self.events = collections.deque()
        self.sent = 0
        self.free_at = None

    def __call__(self, rig):
        c = rig.cycle
        t = rig.cycles(1e9) / BAUD
        if self.free_at is None:
            rig.set_ext(DIN, 1)
            self.free_at = c + 2 * t
        while self.events and self.events[0][0] <= c:
            rig.set_ext(DIN, self.events.popleft()[1])
        if self.events or self.sent >= len(self.cmds) or c < self.free_at:
            return
        if self.d.k < self.sent or c < self.d.busy_until() or self.d.events:
            return
        at = c + t
        for b in self.cmds[self.sent]:
            for i, bit in enumerate([0] + [(b >> n) & 1 for n in range(8)] + [1]):
                self.events.append((int(round(at + i * t)), bit))
            at += 10 * t
        self.sent += 1
        self.free_at = at


def model_run(clk_hz, scr=None):
    """(line, display, end cycle): the judge's own master against the display."""
    scr = scr or SCRIPT
    line = Line(clk_hz)
    d = Display(scr)
    m = Master(scr, d)
    line.models = [m, d]
    limit = run_limit(scr, clk_hz)
    while line.cycle < limit and not (m.sent == len(scr) and not m.events and d.done(line.cycle)):
        line.step()
    for _ in range(int(20 * clk_hz / BAUD)):
        line.step()
    return line, d, line.cycle


# ---------------------------------------------------------------- checks

def expected_rows(scr):
    """amulet_ascii's Commands and Fields rows for a script; None where the
    decoder's text is not compared (its SWVR value reads A to F as digits)."""
    cmds, fields = [], []
    for e in scr:
        for m in (e["cmd"], e["reply"]):
            name = "Command: " + NAMES[m[0]]
            cmds.append(name)
            fields.append(name)
            if m[0] == 0xF0:
                continue
            fields.append("Address: 0x%02X" % int(m[1:3], 16))
            if m[0] in (0xD5, 0xE5):
                fields.append("Value: 0x" + m[3:5].decode())
            elif m[0] == 0xD6:
                fields.append("Value: 0x%04x" % int(m[3:7], 16))
            elif m[0] == 0xE6:
                fields.append(None)
            else:
                fields.append("Value: " + m[3:-1].decode())
    return cmds, fields


def first_diff(want, got):
    for i, (a, b) in enumerate(zip(want, got)):
        if a is not None and a != b:
            return "item %d: expected %r, read %r" % (i, a, b)
    return "expected %d items, read %d" % (len(want), len(got))


def decoded(vcd):
    """(DIN bytes, DOUT bytes, annotations) as sigrok reads them."""
    anns = pj.decode(vcd, STACK)
    din = bytes(int(t, 16) for t in pj.texts(anns, "RX data", "uart") if len(t) == 2)
    dout = bytes(int(t, 16) for t in pj.texts(anns, "TX data", "uart") if len(t) == 2)
    return din, dout, anns


def decode_problems(vcd, scr):
    """Every way the recording's decode differs from the script; [] passes."""
    din, dout, anns = decoded(vcd)
    probs = []
    bad = [a for a in anns if "arning" in a.row or "reak" in a.row or "rror" in a.text]
    if bad:
        probs.append("warning or error annotations: %s" % [(a.pd, a.row, a.text) for a in bad[:6]])
    want_din = b"".join(e["cmd"] for e in scr)
    want_dout = b"".join(e["reply"] for e in scr)
    if din != want_din:
        probs.append("uart DIN: sent %s, sigrok read %s" % (want_din.hex(), din.hex()))
    if dout != want_dout:
        probs.append("uart DOUT: the display sent %s, sigrok read %s" % (want_dout.hex(), dout.hex()))
    cmds, fields = expected_rows(scr)
    got_c = pj.texts(anns, "Commands", "amulet_ascii")
    got_f = pj.texts(anns, "Fields", "amulet_ascii")
    if len(got_c) != len(cmds) or any(a != b for a, b in zip(cmds, got_c)):
        probs.append("amulet_ascii Commands: " + first_diff(cmds, got_c))
    if len(got_f) != len(fields) or any(a is not None and a != b for a, b in zip(fields, got_f)):
        probs.append("amulet_ascii Fields: " + first_diff(fields, got_f))
    return probs


def frame_starts(edges):
    return [c for c, v in edges[1:] if v == 0]


def timing_problems(edges, clk_hz, windows, n_frames):
    """TASK.md rules T1 to T4 on the DIN edges ([(cycle, level)], level 0 at
    cycle 0); `windows` are the display's (end of command, end of answer)."""
    t = clk_hz / BAUD
    tol = t * TOL
    probs = []
    if len(edges) < 2 or edges[1][1] != 1 or edges[1][0] > UP_BY:
        probs.append("T1: DIN is not driven high by cycle %d (edges %s)" % (UP_BY, edges[:3]))
        return probs
    rise = edges[1][0]
    starts = []
    i = 2
    while i < len(edges):
        c0, v = edges[i]
        if v != 0:
            probs.append("cycle %d: a rise outside a frame" % c0)
            i += 1
            continue
        if not starts and c0 - rise < t - tol:
            probs.append("T1: the first start bit (cycle %d) comes %d cycles after DIN went high, "
                         "less than a bit time" % (c0, c0 - rise))
        starts.append(c0)
        j = i + 1
        while j < len(edges) and edges[j][0] < c0 + 9.5 * t:
            off = edges[j][0] - c0
            k = round(off / t)
            if k == 0 or abs(off - k * t) > tol:
                probs.append("T2: frame at %d: an edge %d cycles in, %.1f cycles off the bit grid"
                             % (c0, off, abs(off - k * t)))
            j += 1
        if edges[j - 1][1] != 1:
            probs.append("T3: frame at %d: the stop bit is low" % c0)
        elif j < len(edges) and edges[j][0] < c0 + 10 * t - tol:
            probs.append("T3: frame at %d: the next start bit %d cycles after it, less than 10 bit times"
                         % (c0, edges[j][0] - c0))
        i = j
    if len(starts) != n_frames:
        probs.append("%d frames on DIN, %d expected" % (len(starts), n_frames))
    for s in starts:
        for w0, w1 in windows:
            if w0 <= s < w1:
                probs.append("T4: a start bit at cycle %d while the display answers (%d to %d)" % (s, w0, w1))
    return probs[:12]


# ---------------------------------------------------------------- running the firmware

def fw_file():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s not found (set KEYER_FW_DIR to the folder holding it)" % path)
    return path


_RUNS = {}


def run_fw(clk_hz, path=None, scr=None):
    """(rig, display): the firmware against the display model, all of the
    script's host messages queued in thread 0's inbox at the start."""
    scr = scr or SCRIPT
    path = path or fw_file()
    key = (path, clk_hz, id(scr))
    if key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(path, clk_hz)
    d = rig.add(Display(scr))
    rig.send(b"".join(e["host"] for e in scr))
    want = sum(len(e["reply"]) for e in scr)
    rig.run(until=lambda r: len(r.out[0]) >= want and d.done(r.cycle), limit=run_limit(scr, clk_hz))
    rig.run(cycles=int(20 * clk_hz / BAUD))
    _RUNS[key] = (rig, d)
    return rig, d


def bad_timing_lines(report):
    return [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_amulet_ascii_fits(clk_hz):
    path = fw_file()
    with open(path) as f:
        assert re.search(r"(?m)^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read()), \
            "the file must hold `.equ CLK_HZ, 60000000`"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not bad_timing_lines(report), report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    out = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, "with no -D: " + out
    assert not bad_timing_lines(out), "with no -D: " + out


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_amulet_ascii_decodes(clk_hz, tmp_path):
    rig, d = run_fw(clk_hz)
    probs = decode_problems(rig.vcd(tmp_path / "a.vcd", PINS), SCRIPT)
    assert not probs, "\n".join(probs + d.errors[:5])
    assert not d.errors, d.errors[:5]
    want = b"".join(e["reply"] for e in SCRIPT)
    got = bytes(rig.out[0])
    assert got == want, "outbox %s, the display answered %s" % (got.hex(), want.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_amulet_ascii_timing(clk_hz):
    rig, d = run_fw(clk_hz)
    n = sum(len(e["cmd"]) for e in SCRIPT)
    probs = timing_problems(rig.edges(DIN), clk_hz, d.windows, n)
    assert not probs, "\n".join(probs)


def broken_din(edges, clk_hz):
    """DIN with data bit 1 of the second frame (an address digit) inverted."""
    t = clk_hz / BAUD
    s = frame_starts(edges)[1]
    return pj.invert(edges, int(round(s + 2 * t)), int(round(s + 3 * t)))


@pj.need_sigrok()
def test_amulet_ascii_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, _ = run_fw(clk)
    want = b"".join(e["cmd"] for e in SCRIPT)
    din, _, _ = decoded(rig.vcd(tmp_path / "ok.vcd", PINS))
    assert din == want, "the unbroken recording does not decode either"
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"din": broken_din(rig.edges(DIN), clk)})
    din, _, _ = decoded(vcd)
    assert din != want
    assert decode_problems(vcd, SCRIPT)


@pj.need_sigrok()
def test_amulet_ascii_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    line, d, end = model_run(clk)
    assert not d.errors, d.errors
    assert d.answers == [e["reply"] for e in SCRIPT]
    sig = {"din": line.edges(DIN), "dout": line.edges(DOUT)}
    vcd = pj.write_vcd(tmp_path / "m.vcd", clk, sig, end)
    assert decode_problems(vcd, SCRIPT) == []
    n = sum(len(e["cmd"]) for e in SCRIPT)
    assert timing_problems(line.edges(DIN), clk, d.windows, n) == []
    # broken copies: one data bit inverted; one edge a tenth of a bit late
    bad = dict(sig, din=broken_din(line.edges(DIN), clk))
    vcd = pj.write_vcd(tmp_path / "mb.vcd", clk, bad, end)
    din, _, _ = decoded(vcd)
    assert din != b"".join(e["cmd"] for e in SCRIPT)
    assert decode_problems(vcd, SCRIPT)
    e = list(line.edges(DIN))
    k = next(i for i, (c, v) in enumerate(e) if i > 2 and v == 1)
    e[k] = (e[k][0] + int(clk / BAUD / 10), 1)
    assert any(p.startswith("T2") for p in timing_problems(e, clk, d.windows, n))
    # half duplex: the second command moved into the first answer
    late = d.windows[0][0] + 10
    e = [(c, v) for c, v in line.edges(DIN) if c < late]
    assert any(p.startswith("T4") for p in timing_problems(e + [(late + 1, 0), (late + 600, 1)],
                                                           clk, d.windows, n))


@pj.need_sigrok()
def test_amulet_ascii_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    scr = SCRIPT[:2]
    rig, d = run_fw(pj.CLOCKS[0], str(null), scr)
    assert decode_problems(rig.vcd(tmp_path / "n.vcd", PINS), scr)
    assert not rig.out[0]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one Set string
    variable command (string 0x12 = "Hi") and the display's echo, 1.5 ms."""
    clk = clk_hz
    scr = rtl_script()
    host = scr[0]["host"]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            probs = decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), scr)
        assert not probs, "\n".join(probs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(host), models=[Display(scr)],
                cycles=int(round(RTL_RUN_NS * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_amulet_ascii_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
