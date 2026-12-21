"""Judge for catalogue protocol T2-55, pan1321 (Panasonic PAN1321 Bluetooth
module, SPP AT command set over its UART). Tier 2: sigrok's `pan1321`
decoder stacks on `uart`.

Keyer plays the host microcontroller that drives a PAN1321: it sends
`AT+JSDA=<lll>,<data>\\r\\n` (Send Data Request) on TX for every message the
host puts in thread 0's inbox, and waits for the module's reply line before
the next command. The judge plays the module with a Python model on RX: the
start-up line `ROK\\r\\n`, then `OK\\r\\n` (or `ERR=-2\\r\\n`) after each
command. The firmware forwards every byte it receives on RX to its outbox.

Facts (KT55.n) are in the task sheet; the sources are in facts.md beside the
judge while it is being written.

What is checked:
- fits: 60 and 50 MHz (and the file's own CLK_HZ, no -D), at most 256 words,
  keyerasm --check-timing with no fault and no LATE, UNBOUNDED or LIMIT line;
- decodes: sigrok's uart+pan1321 at the pinned commit read every command
  and reply, the TX bytes are exactly the commands, no warning anywhere,
  and the outbox holds every byte the module sent;
- timing: 8N1 bit timing on TX, TX idle high from the start, and each
  command starts only after the module's previous reply line (ROK first);
- broken: one inverted TX bit changes what the decoder reads;
- self-checks without firmware: the judge's own host model against its own
  module model passes decode and timing, a broken copy and an impatient
  host fail; a firmware that only halts fails.
"""

import bisect
import collections
import functools
import math
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "pan1321.s"
TX = 21                    # uo5: host TX, the module's UARTRXD (decoder channel tx)
RX = 11                    # ui3: host RX, the module's UARTTXD (decoder channel rx)
PINS = {"tx": TX, "rx": RX}
BAUD = 115200              # KT55.1: the PAN1321's default rate
MODULE_BAUD = 115044       # KT55.2: the rate the module really runs at that setting
ROK_AT_US = 50             # the model starts ROK this long after the run starts
TX_RISE_US = 10            # TX must be high (idle) by then; it is 0 at reset
TAIL_US = 500              # a run ends this long after the module's last reply
TOL_FRAC = 0.01            # bit-edge tolerance on TX: 1 % of a bit or 2 cycles
RTL_CLK_HZ = 12_000_000    # the nightly RTL run: 104 cycles a bit, 46 ms short
STACK = ["uart:tx=tx:rx=rx:baudrate=%d" % BAUD, "pan1321"]
FORBIDDEN = (0x0A, 0x0D, 0x2C)   # the decoder ends a line at CR LF and splits at ','
ALLOWED = [b for b in range(256) if b not in FORBIDDEN]


# ---------------------------------------------------------------- the messages

def messages():
    """Five messages of random bytes (seeded): 1 byte, 16 bytes, then three
    of 1 to 16 bytes, none containing LF, CR or ','."""
    rng = random.Random(1321)
    lengths = [1, 16] + [rng.randrange(1, 17) for _ in range(3)]
    return [bytes(rng.choice(ALLOWED) for _ in range(n)) for n in lengths]


def replies(n):
    """The module's reply to each command: OK, except ERR=-2 to the third."""
    return ["ERR=-2" if i == 2 else "OK" for i in range(n)]


def delays_us(n):
    """Time from the end of a command's LF to the start of its reply."""
    rng = random.Random(55)
    return [rng.randrange(100, 301) for _ in range(n)]


def command(msg):
    """KT55.6, KT55.7: AT+JSDA=<length, 3 decimal digits>,<data><CR><LF>."""
    return b"AT+JSDA=%03d," % len(msg) + msg + b"\r\n"


def expected_texts(msgs, reps):
    """The pan1321 decoder's `text` row for the whole exchange."""
    out = ["Init"]
    for m, r in zip(msgs, reps):
        out.append("Send %d = %s" % (len(m), " ".join("%02x" % b for b in m)))
        out.append("ACK" if r == "OK" else "ERR = " + r[r.find("=") + 1:])
    return out


def module_bytes(reps):
    return b"ROK\r\n" + b"".join(r.encode() + b"\r\n" for r in reps)


def run_us(msgs):
    """The longest a run lasts, in microseconds: 2 ms, plus for each message
    twice its command's nominal time on the wire and 1.5 ms."""
    return 2000 + sum(2 * (14 + len(m)) * 10 * 1e6 / BAUD + 1500 for m in msgs)


# ---------------------------------------------------------------- UART helpers

def frame_edges(data, t0, period):
    """[(cycle, level)] of 8N1 frames sent back to back from t0 on a line
    that is high before; and the cycle the last stop bit ends."""
    bits = []
    for b in data:
        bits += [0] + [(b >> i) & 1 for i in range(8)] + [1]
    out, lv = [], 1
    for i, v in enumerate(bits):
        if v != lv:
            out.append((int(round(t0 + i * period)), v))
            lv = v
    return out, int(round(t0 + len(bits) * period))


class UartRx:
    """A UART receiver on one pin, polled through the Rig interface
    (rig.level). Detects a fall after the line was high, samples the data
    bits at their middles and the stop bit at 9.5 bit times. `wake` is the
    next cycle it needs to look at the line."""

    def __init__(self, pin, period):
        self.pin, self.T = pin, period
        self.step = max(1, int(period // 16))
        self.prev, self.start, self.k, self.val, self.wake = None, None, 0, 0, 0

    def poll(self, rig, c):
        if c < self.wake:
            return None
        lv = rig.level(self.pin)
        if self.start is None:
            if self.prev == 1 and lv == 0:
                self.start, self.k, self.val = c, 0, 0
                self.wake = int(math.ceil(c + 1.5 * self.T))
            else:
                self.wake = c + self.step
            self.prev = lv
            return None
        if self.k < 8:
            self.val |= lv << self.k
            self.k += 1
            self.wake = int(math.ceil(self.start + (1.5 + self.k) * self.T))
            return None
        ev = (self.start, self.val, lv == 1)
        self.start, self.prev, self.wake = None, lv, c + 1
        return ev


class Module:
    """The judge's PAN1321 on the wire (a model(rig) for Rig, the RTL
    Recorder and nothing else of them): RX idle high from the first call,
    `ROK\\r\\n` at ROK_AT_US, and for every command line (ending CR LF) it
    receives on TX the next reply, `delay` after the end of the line's LF.
    Replies are 8N1 at MODULE_BAUD, bytes back to back."""

    def __init__(self, clk_hz, reps, delays):
        self.clk_hz = clk_hz
        self.T, self.Tm = clk_hz / BAUD, clk_hz / MODULE_BAUD
        self.reps, self.delays = list(reps), list(delays)
        self.rx = UartRx(TX, self.T)
        self.queue = collections.deque()
        self.line, self.lines, self.sent = bytearray(), [], bytearray()
        self.free_at, self.last_end, self.started = 0, None, False

    def _cyc(self, us):
        return int(round(us * self.clk_hz / 1e6))

    def _send(self, data, t0):
        t0 = max(t0, self.free_at)
        e, end = frame_edges(data, t0, self.Tm)
        self.queue.extend(e)
        self.free_at = self.last_end = end
        self.sent += data

    @property
    def wake(self):
        return min(self.queue[0][0] if self.queue else 1 << 62, self.rx.wake)

    def done_at(self):
        """The cycle a run may end at, once every reply is scheduled."""
        if len(self.lines) < len(self.reps):
            return None
        return self.last_end + self._cyc(TAIL_US)

    def __call__(self, rig):
        c = rig.cycle
        if not self.started:
            self.started = True
            rig.set_ext(RX, 1)
            self._send(b"ROK\r\n", c + self._cyc(ROK_AT_US))
        while self.queue and self.queue[0][0] <= c:
            rig.set_ext(RX, self.queue.popleft()[1])
        ev = self.rx.poll(rig, c)
        if ev:
            start, b, _ = ev
            self.line.append(b)
            if self.line.endswith(b"\r\n"):
                i = len(self.lines)
                self.lines.append(bytes(self.line))
                self.line.clear()
                r = self.reps[i] if i < len(self.reps) else "OK"
                d = self.delays[i] if i < len(self.delays) else 100
                self._send(r.encode() + b"\r\n", int(round(start + 10 * self.T)) + self._cyc(d))


class HostModel:
    """The judge's own host (a stand-in for the firmware, for the
    self-check): TX high at cycle 1, and after each reply line it has
    received (its LF's stop bit sampled) the next command, `gap_us` later.
    With wait_lf=False it starts after the reply's first byte instead (an
    impatient host)."""

    def __init__(self, clk_hz, msgs, gap_us=20, wait_lf=True):
        self.clk_hz, self.T = clk_hz, clk_hz / BAUD
        self.cmds = [command(m) for m in msgs]
        self.gap = int(round(gap_us * clk_hz / 1e6))
        self.wait_lf = wait_lf
        self.rx = UartRx(RX, self.T)
        self.tx = [(0, 0), (1, 1)]
        self.free_at = 1
        self.line = bytearray()

    @property
    def wake(self):
        return self.rx.wake

    def level(self, c):
        i = bisect.bisect_right(self.tx, (c, 2)) - 1
        return self.tx[i][1]

    def __call__(self, rig):
        c = rig.cycle
        ev = self.rx.poll(rig, c)
        if not ev:
            return
        self.line.append(ev[1])
        if self.wait_lf and not self.line.endswith(b"\r\n"):
            return
        if not self.wait_lf and len(self.line) != 1:
            if self.line.endswith(b"\r\n"):
                self.line.clear()
            return
        if self.wait_lf:
            self.line.clear()
        if self.cmds:
            e, end = frame_edges(self.cmds.pop(0), max(c + self.gap, self.free_at), self.T)
            self.tx += e
            self.free_at = end


class _ModelRig:
    """The Rig interface for two Python models on the wire, event driven."""

    def __init__(self, clk_hz, host):
        self.clk_hz, self.host, self.cycle = clk_hz, host, 0
        self.rx = [(0, 0)]

    def level(self, pin):
        return self.host.level(self.cycle) if pin == TX else self.rx[-1][1]

    def set_ext(self, pin, v):
        if pin != RX or self.rx[-1][1] == v:
            return
        if self.rx[-1][0] == self.cycle:
            self.rx.pop()
            if self.rx and self.rx[-1][1] == v:
                return
        self.rx.append((self.cycle, v))

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


def model_run(clk_hz, msgs, wait_lf=True):
    """(tx edges, rx edges, end cycle) of the judge's host against its module."""
    host = HostModel(clk_hz, msgs, wait_lf=wait_lf)
    mod = Module(clk_hz, replies(len(msgs)), delays_us(len(msgs)))
    rig = _ModelRig(clk_hz, host)
    limit = int(run_us(msgs) * clk_hz / 1e6)
    while rig.cycle < limit:
        host(rig)
        mod(rig)
        d = mod.done_at()
        if d is not None and rig.cycle >= d:
            break
        rig.cycle = max(rig.cycle + 1, min(host.wake, mod.wake, d if d is not None else limit))
    tx = []
    for c, v in host.tx:
        if c <= rig.cycle and (not tx or tx[-1][1] != v):
            tx.append((c, v))
    return tx, rig.rx, rig.cycle


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """What sigrok's uart+pan1321 read: the pan1321 `text` row in order, the
    bytes of the uart TX and RX rows, and every warning or break."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "reak" in a.row]
    hexes = lambda row: bytes(int(t, 16) for t in pj.texts(anns, row, "uart") if len(t) == 2)
    return dict(texts=pj.texts(anns, "text", "pan1321"), tx=hexes("TX data"), rx=hexes("RX data"),
                problems=problems, rows=pj.rows(anns))


def assert_decodes(vcd, msgs, reps):
    d = decoded(vcd)
    assert not d["problems"], "warnings: %s" % (d["problems"][:5],)
    want_tx = b"".join(command(m) for m in msgs)
    assert d["tx"] == want_tx, "TX: sent should be %r, sigrok read %r" % (want_tx, d["tx"])
    assert d["rx"] == module_bytes(reps), "RX: sigrok read %r" % d["rx"]
    want = expected_texts(msgs, reps)
    assert d["texts"] == want, "pan1321 read %s, expected %s" % (d["texts"], want)


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def frames(edges, period, t_end, tol=None):
    """[(start cycle, byte, faults)] of the 8N1 frames on a line, from the
    first time it is high. With tol, the faults list every edge inside a
    frame that is not a whole number of bit periods (1 to 9) after the start
    edge to within tol, and a low stop bit."""
    out, i, high = [], 0, False
    while i < len(edges):
        c, v = edges[i]
        if v == 1:
            high = True
            i += 1
            continue
        if not high or c == 0:
            i += 1
            continue
        start, faults = c, []
        if start + 10 * period > t_end + 1:
            faults.append("frame at %d runs past the end of the recording" % start)
        b = 0
        for k in range(8):
            b |= level_at(edges, start + (1.5 + k) * period) << k
        if level_at(edges, start + 9.5 * period) != 1:
            faults.append("stop bit low in the frame at %d" % start)
        j = i + 1
        lim = start + (10 * period - tol if tol is not None else 9.5 * period)
        while j < len(edges) and edges[j][0] < lim:
            off = edges[j][0] - start
            k = round(off / period)
            if tol is not None and (abs(off - k * period) > tol or not 1 <= k <= 9):
                faults.append("edge %d cycles into the frame at %d (bit %.2f)" % (off, start, off / period))
            j += 1
        out.append((start, b, faults))
        i = j
        high = level_at(edges, start + 9.5 * period) == 1
    return out


def lines(frs):
    """Start cycles of each line (bytes up to LF) and of each LF frame."""
    starts, lfs, cur = [], [], None
    for s, b, _ in frs:
        if cur is None:
            cur = s
        if b == 0x0A:
            starts.append(cur)
            lfs.append(s)
            cur = None
    return starts, lfs


def timing_problems(tx, rx, t_end, clk_hz, n_msgs):
    """The rules of TASK.md that the decoder does not check."""
    T, Tm = clk_hz / BAUD, clk_hz / MODULE_BAUD
    tol = max(2.0, TOL_FRAC * T)
    p = []
    if tx[0][1] == 0:
        first = next(((c, v) for c, v in tx if c > 0), None)
        lim = int(TX_RISE_US * clk_hz / 1e6)
        if first is None or first[1] != 1 or first[0] > lim:
            p.append("TX is not high by %d us (first change %s; %d cycles allowed)" % (TX_RISE_US, first, lim))
    tfr = frames(tx, T, t_end, tol)
    for s, b, f in tfr:
        p += f
    if tx[-1][1] != 1:
        p.append("TX ends low")
    tx_lines, _ = lines(tfr)
    _, rx_lfs = lines(frames(rx, Tm, t_end))
    if len(tx_lines) != n_msgs:
        p.append("%d command lines on TX for %d messages" % (len(tx_lines), n_msgs))
    for i, s in enumerate(tx_lines):
        if i >= len(rx_lfs):
            p.append("command %d at %d sent with no reply line before it" % (i, s))
            continue
        earliest = rx_lfs[i] + 9 * Tm - tol
        if s < earliest:
            p.append("command %d starts at %d, before the LF of the reply line before it is in (%d)"
                     % (i, s, int(earliest)))
    return p


# ---------------------------------------------------------------- firmware runs

def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet: the firmware for pan1321 is not written" % path
    return path


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    """(rig, module, messages): the firmware with every message queued in
    its inbox at the start, until 500 us after the module's last reply or
    run_us(), whichever comes first."""
    msgs = messages()
    rig = pj.Rig(path or fw(), clk_hz)
    mod = rig.add(Module(clk_hz, replies(len(msgs)), delays_us(len(msgs))))
    for m in msgs:
        rig.send(bytes([len(m)]) + m)
    rig.run(until=lambda r: mod.done_at() is not None and r.cycle >= mod.done_at(),
            limit=int(run_us(msgs) * clk_hz / 1e6))
    return rig, mod, msgs


def _no_bad_lines(report):
    bad = [ln for ln in report.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "check-timing lines the CI refuses:\n" + "\n".join(bad)


def _fits(clk_hz):
    path = fw()
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), \
            "%s must define .equ CLK_HZ, 60000000" % FW
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    _no_bad_lines(report)
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path,
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    _no_bad_lines(p.stdout + p.stderr)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pan1321_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pan1321_decodes(clk_hz, tmp_path):
    rig, mod, msgs = run_fw(clk_hz)
    reps = replies(len(msgs))
    assert_decodes(rig.vcd(tmp_path / "p.vcd", PINS), msgs, reps)
    assert mod.lines == [command(m) for m in msgs], "the module model received %r" % mod.lines
    assert bytes(rig.out[0]) == module_bytes(reps), \
        "outbox %r, the module sent %r" % (bytes(rig.out[0]), module_bytes(reps))


def test_pan1321_timing():
    rig, mod, msgs = run_fw(pj.CLOCKS[0])
    p = timing_problems(rig.edges(TX), rig.edges(RX), rig.cycle, rig.clk_hz, len(msgs))
    assert not p, "\n".join(p[:10])


def _break(tx, clk_hz, t_end):
    """TX with data bit 1 of the first command's first byte inverted ('A'
    becomes 'C')."""
    T = clk_hz / BAUD
    start = frames(tx, T, t_end)[0][0]
    return pj.invert(tx, int(round(start + 2 * T)), int(round(start + 3 * T)))


@pj.need_sigrok()
def test_pan1321_broken(tmp_path):
    rig, mod, msgs = run_fw(pj.CLOCKS[0])
    broken = _break(rig.edges(TX), rig.clk_hz, rig.cycle)
    d = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"tx": broken}))
    assert d["texts"] != expected_texts(msgs, replies(len(msgs)))


@pj.need_sigrok()
def test_pan1321_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    reps = replies(len(msgs))
    tx, rx, t_end = model_run(clk, msgs)
    vcd = pj.write_vcd(tmp_path / "m.vcd", clk, {"tx": tx, "rx": rx}, t_end)
    assert_decodes(vcd, msgs, reps)
    assert not timing_problems(tx, rx, t_end, clk, len(msgs))
    assert t_end < run_us(msgs) * clk / 1e6
    broken = _break(tx, clk, t_end)
    d = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"tx": broken, "rx": rx}, t_end))
    assert d["texts"] != expected_texts(msgs, reps)
    tx2, rx2, t2 = model_run(clk, msgs, wait_lf=False)
    p = timing_problems(tx2, rx2, t2, clk, len(msgs))
    assert any("before the LF" in x for x in p), p


@pj.need_sigrok()
def test_pan1321_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, mod, msgs = run_fw(pj.CLOCKS[0], str(null))
    d = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert d["texts"] == ["Init"], d["texts"]          # the module model's ROK, on the Rig
    assert d["texts"] != expected_texts(msgs, replies(len(msgs)))
    assert bytes(rig.out[0]) != module_bytes(replies(len(msgs)))
    assert timing_problems(rig.edges(TX), rig.edges(RX), rig.cycle, rig.clk_hz, len(msgs))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py): one Send Data Request of the AT
    manual's own example data, `AT+JSDA=010,1234567890`, against the
    module model. The bench has no stimulus for a model and refuses the
    case (models is not empty)."""
    clk = int(clk_hz)
    msg = b"1234567890"
    msgs, reps = [msg], ["OK"]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), msgs, reps)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg),
                models=[Module(clk, reps, [100])], cycles=int(run_us(msgs) * clk / 1e6),
                pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_pan1321_rtl_case():
    """rtl_case(RTL_CLK_HZ) on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
