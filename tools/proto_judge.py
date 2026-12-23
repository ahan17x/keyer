"""The shared harness of the protocol catalogue's judges (docs/FACTORY.md,
docs/catalogue.md, F-001).

A judge is a pytest file in tools/judges/ that the firmware's writer never
sees. It runs the firmware on the golden model (tools/keyersim.py), records
the pads, hands the recording to sigrok's own decoder at the pinned commit
(scripts/sigrok_decoders.sh), and compares what the decoder reads with what
was sent. It also checks the timing the decoder does not check against the
protocol's task sheet, and that a deliberately broken recording makes the
decoder read something else.

    rig = Rig(fw_path("dali.s"), clk_hz=60_000_000)
    rig.send([0xFF, 0x05])                  # host bytes into thread 0's inbox
    rig.run(cycles=2_000_000)
    edges = rig.edges(16 + 2)               # [(cycle, level), ...] of uo2
    vcd = rig.vcd(tmp_path / "d.vcd", {"dali": 18})
    anns = decode(vcd, ["dali:dali=dali"])  # [Ann(start_ns, end_ns, pd, row, text)]

The firmware file comes from KEYER_FW_DIR when it is set (a writer's hand-in
before it is committed), otherwise from fw/.
"""

import collections
import json
import re
import math
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyerasm  # noqa: E402
from keyersim import Machine  # noqa: E402

CLOCKS = (60_000_000, 50_000_000)
DECODERS = os.environ.get("KEYER_SIGROK_DECODERS",
                          os.path.expanduser("~/.cache/keyer-sigrok/71f4514"))
REQUIRE = bool(os.environ.get("KEYER_REQUIRE_SIGROK"))
HOST_GAP = 64            # cycles between host bytes: SPI at clk/8, 8 bits (isa.md 6)

Ann = collections.namedtuple("Ann", "start end pd row text")   # times in ns


def fw_path(name):
    return os.path.join(os.environ.get("KEYER_FW_DIR") or os.path.join(ROOT, "fw"), name)


def sigrok_ready():
    """sigrok-cli and the pinned decoders are both present. With
    KEYER_REQUIRE_SIGROK set and either missing, raises SigrokError instead
    of returning False: the judges' checks return early when this is False,
    so a run that requires sigrok would otherwise pass every check unseen
    (FB-032)."""
    ok = bool(shutil.which("sigrok-cli")) and os.path.isdir(os.path.join(DECODERS, "uart"))
    if not ok and REQUIRE:
        raise SigrokError("KEYER_REQUIRE_SIGROK is set but sigrok-cli or the pinned decoders (%s) "
                          "are missing" % DECODERS)
    return ok


def decoder_source(name, filename):
    """The text of one file of a pinned decoder (a judge reading the
    decoder's own name tables). Without the pinned decoders the calling
    test is skipped, as need_sigrok skips, unless KEYER_REQUIRE_SIGROK is
    set (FB-014: the check job has no decoders)."""
    path = os.path.join(DECODERS, name, filename)
    if not os.path.exists(path) and not REQUIRE:
        import pytest
        pytest.skip("pinned decoder file %s missing" % path)
    with open(path) as f:
        return f.read()


def need_sigrok():
    """A pytest skip marker; with KEYER_REQUIRE_SIGROK set the test runs (and
    fails) instead of skipping."""
    import pytest
    return pytest.mark.skipif(not sigrok_ready() and not REQUIRE,
                              reason="sigrok-cli or the pinned decoders (%s) missing" % DECODERS)


# ---------------------------------------------------------------- assembly

def assemble(path, clk_hz, symbols=None, max_words=256):
    """(image, symbols, words used). Refuses a program past max_words words:
    256, keyer-s0's tile, unless a judge for the hybrid's 512-word tile 0
    (keyer-s1, D-085) asks for 512."""
    with open(path) as f:
        src = f.read()
    syms = {"CLK_HZ": int(clk_hz)}
    syms.update(symbols or {})
    words, out, _ = keyerasm.assemble(src, symbols=syms)
    if words and max(words) > max_words - 1:
        raise ValueError("%s: program reaches word %d, past %d" % (path, max(words), max_words))
    return keyerasm.to_list(words), out, len(words)


def check_timing(path, clk_hz, symbols=None):
    """keyerasm --check-timing at a clock: (passed, report text)."""
    cmd = [sys.executable, os.path.join(HERE, "keyerasm.py"), path, "-D", "CLK_HZ=%d" % clk_hz,
           "--check-timing"]
    for k, v in (symbols or {}).items():
        cmd += ["-D", "%s=%d" % (k, v)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- running

class Rig:
    """One core of the golden model with a host and external devices.

    Pins are indices of isa.md's pin space: uio k is k, ui k is 8 + k, uo k is
    16 + k. `ext` is the level an external device or pull-up puts on a pad the
    core does not drive (uio) and the level of the ui inputs; a model changes
    it with set_ext(). Models are callables model(rig) run before each cycle.
    """

    def __init__(self, path, clk_hz=CLOCKS[0], symbols=None, threads=(0,), pullups=0xFF,
                 host_gap=HOST_GAP, max_words=256):
        self.clk_hz = int(clk_hz)
        self.image, self.syms, self.words = assemble(path, clk_hz, symbols, max_words)
        m = self.m = Machine()
        m.load(self.image)
        m.ext_uio = pullups & 0xFF
        m.ext_ui = 0
        for t in threads:
            m.host_run(t, True)
        self.host_gap = host_gap
        self.models = []
        self.feed = {0: collections.deque(), 1: collections.deque()}
        self._next_push = {0: 0, 1: 0}
        self.out = {0: [], 1: []}
        self.out_at = {0: [], 1: []}        # cycle of each outbox byte
        self.trace = [(0, m.pad())]          # (cycle, 24-bit pad vector), on change

    # time
    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    @property
    def cycle(self):
        return self.m.cycle

    # host
    def send(self, data, tid=0):
        """Queue bytes for a thread's inbox; they go in one every host_gap
        cycles while there is room."""
        self.feed[tid].extend(int(b) & 0xFF for b in data)

    def pending(self, tid=0):
        return len(self.feed[tid])

    # pins
    def level(self, pin):
        return (self.m.pad() >> pin) & 1

    def set_ext(self, pin, v):
        if pin < 8:
            self.m.ext_uio = (self.m.ext_uio & ~(1 << pin)) | ((1 if v else 0) << pin)
        elif pin < 16:
            b = pin - 8
            self.m.ext_ui = (self.m.ext_ui & ~(1 << b)) | ((1 if v else 0) << b)
        else:
            raise ValueError("pin %d is an output (uo)" % pin)

    def driven(self, pin):
        """Whether the core drives a uio pad (uio_oe), or always for uo."""
        return pin >= 16 or bool((self.m.uio_oe >> pin) & 1)

    def add(self, model):
        self.models.append(model)
        return model

    def step(self):
        m = self.m
        for tid, q in self.feed.items():
            if q and m.cycle >= self._next_push[tid] and m.host_inbox_push(tid, q[0]):
                q.popleft()
                self._next_push[tid] = m.cycle + self.host_gap
        for mod in self.models:
            mod(self)
        m.step()
        for tid in (0, 1):
            b = m.host_outbox_pop(tid)
            if b is not None:
                self.out[tid].append(b)
                self.out_at[tid].append(m.cycle)
        p = m.pad()
        if p != self.trace[-1][1]:
            self.trace.append((m.cycle, p))

    def run(self, cycles=None, until=None, limit=None):
        """Run `cycles` cycles, or until until(rig) is true (at most `limit`
        cycles; returns False if the limit was reached first)."""
        if until is None:
            for _ in range(int(cycles)):
                self.step()
            return True
        end = self.m.cycle + int(limit if limit is not None else cycles)
        while self.m.cycle < end:
            if until(self):
                return True
            self.step()
        return bool(until(self))

    def halted(self, tid=0):
        return self.m.threads[tid].halted

    # recordings
    def edges(self, pin, trace=None):
        """[(cycle, level), ...]: the level from cycle 0 and every change."""
        out = []
        for c, p in (trace or self.trace):
            v = (p >> pin) & 1
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        """Write the pads `pins` ({name: pin}) as a VCD; `edges` ({name:
        [(cycle, level)]}) replaces a pin's recording (a broken copy).
        Returns the path."""
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.m.cycle, res_ns)


# ---------------------------------------------------------------- edges

def pulses(edges, t_end=None):
    """[(start_cycle, length, level), ...] of a pin's edge list; the last
    pulse runs to t_end when given and is dropped otherwise."""
    out = []
    for (c0, v), (c1, _) in zip(edges, edges[1:]):
        out.append((c0, c1 - c0, v))
    if t_end is not None and edges:
        out.append((edges[-1][0], t_end - edges[-1][0], edges[-1][1]))
    return out


def invert(edges, c0, c1):
    """A copy of an edge list with the level inverted for cycles [c0, c1)."""
    def lv(c):
        v = edges[0][1]
        for cc, vv in edges:
            if cc > c:
                break
            v = vv
        return v
    pts = sorted({0, c0, c1} | {c for c, _ in edges})
    out = []
    for c in pts:
        v = lv(c) ^ (1 if c0 <= c < c1 else 0)
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


def write_vcd(path, clk_hz, signals, t_end, res_ns=None):
    """signals: {name: [(cycle, level), ...]}. The timescale is res_ns (1, 10,
    100, 1000, ... ns); by default the finest that keeps the file under about
    2e7 samples, which is what sigrok's VCD input expands it into."""
    span_ns = t_end * 1e9 / clk_hz
    if res_ns is None:
        res_ns = 1
        while span_ns / res_ns > 2e7:
            res_ns *= 10
    unit = {1: "1 ns", 10: "10 ns", 100: "100 ns", 1000: "1 us", 10000: "10 us",
            100000: "100 us", 1000000: "1 ms"}[res_ns]
    names = sorted(signals)
    ids = {n: chr(33 + i) for i, n in enumerate(names)}
    ev = []
    for n in names:
        for c, v in signals[n]:
            ev.append((int(round(c * 1e9 / clk_hz / res_ns)), n, v))
    # Stable on (time, signal): two changes of one signal that round to the
    # same step keep their order, so the later (the level the line is left
    # at) is written last. Sorting on the level as well put a 1 after a 0
    # and lost a fall in the first step of a long recording (FB-012).
    ev.sort(key=lambda e: (e[0], e[1]))
    path = str(path)
    with open(path, "w") as f:
        f.write("$timescale %s $end\n$scope module keyer $end\n" % unit)
        for n in names:
            f.write("$var wire 1 %s %s $end\n" % (ids[n], n))
        f.write("$upscope $end\n$enddefinitions $end\n")
        cur = None
        for t, n, v in ev:
            if t != cur:
                f.write("#%d\n" % t)
                cur = t
            f.write("%d%s\n" % (v, ids[n]))
        f.write("#%d\n" % max(int(math.ceil(span_ns / res_ns)), (ev[-1][0] + 1) if ev else 1))
    return path


# ---------------------------------------------------------------- sigrok

class SigrokError(Exception):
    pass


# Pinned decoders that register srd.OUTPUT_LOGIC (their logic output of the
# pins they drive), which libsigrokdecode 0.5.3, the library sigrok-cli 0.7.2
# runs, does not have: the decoder cannot start (FB-015, found by the
# pca9571 judge writer). decode() runs them from a directory where each is a
# package whose pd.py is the pinned file itself (a symlink, unchanged) and
# whose __init__.py supplies only that constant, as OUTPUT_PYTHON. Nothing
# stacks above them, so their annotations are unchanged.
OUTPUT_LOGIC_SHIM = ("pca9571", "tca6408a")

_SHIM_INIT = '''# Written by tools/proto_judge.py (FB-015): libsigrokdecode 0.5.3 has no
# OUTPUT_LOGIC; supply it as OUTPUT_PYTHON. pd.py is the pinned file.
import sigrokdecode
if not hasattr(sigrokdecode, "OUTPUT_LOGIC"):
    sigrokdecode.OUTPUT_LOGIC = sigrokdecode.OUTPUT_PYTHON
from .pd import Decoder  # noqa: E402,F401
'''

_SHIM_DIRS = {}


def decoder_dir(stack):
    """The decoder directory sigrok-cli is given for `stack`: DECODERS
    itself, or (when the stack holds a decoder of OUTPUT_LOGIC_SHIM) a
    directory of links to every pinned decoder with those few made into
    shim packages. Made once per process and DECODERS value."""
    names = [item.split(":")[0] for item in stack]
    if not any(n in OUTPUT_LOGIC_SHIM for n in names):
        return DECODERS
    if DECODERS in _SHIM_DIRS:
        return _SHIM_DIRS[DECODERS]
    import atexit
    import shutil
    import tempfile
    d = tempfile.mkdtemp(prefix="keyer_decoders_")
    atexit.register(shutil.rmtree, d, True)      # removes the links, not their targets
    for name in os.listdir(DECODERS):
        src = os.path.join(DECODERS, name)
        if name in OUTPUT_LOGIC_SHIM:
            os.mkdir(os.path.join(d, name))
            os.symlink(os.path.join(src, "pd.py"), os.path.join(d, name, "pd.py"))
            with open(os.path.join(d, name, "__init__.py"), "w") as f:
                f.write(_SHIM_INIT)
        else:
            os.symlink(src, os.path.join(d, name))
    _SHIM_DIRS[DECODERS] = d
    return d


def decode(vcd, stack, ann=None, timeout=600):
    """Run sigrok-cli with the pinned decoders on a VCD. `stack` is a list of
    -P items (stacked in order, e.g. ["uart:rx=rx:baudrate=9600", "midi"]);
    `ann` an optional -A filter. Returns [Ann(start_ns, end_ns, pd, row,
    text)] sorted by start. Raises SigrokError if sigrok-cli fails or a
    decoder writes to stderr (a Python exception inside a decoder)."""
    env = dict(os.environ, SIGROKDECODE_DIR=decoder_dir(stack))
    cmd = ["sigrok-cli", "-i", str(vcd), "-P", ",".join(stack), "--protocol-decoder-jsontrace"]
    if ann:
        cmd += ["-A", ann]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    if p.returncode != 0 or p.stderr.strip():
        raise SigrokError("%s\nexit %d\n%s" % (" ".join(cmd), p.returncode, p.stderr.strip()[-3000:]))
    if not p.stdout.strip():
        return []
    try:
        # strict=False: sigrok-cli 0.7.2 writes newlines inside annotation
        # texts unescaped (mxc6225xu's STATUS and DETECTION), FB-016.
        events = json.loads(p.stdout, strict=False)["traceEvents"]
    except ValueError:
        try:
            events = json.loads(p.stdout.rstrip().rstrip(",") + "]}", strict=False)["traceEvents"]
        except ValueError:
            events = trace_lines(p.stdout)
    open_ = {}
    out = []
    for e in events:
        k = (e["pid"], e["tid"])
        if e["ph"] == "B":
            open_.setdefault(k, []).append(e)
        elif e["ph"] == "E" and open_.get(k):
            b = open_[k].pop(0)
            out.append(Ann(b["ts"] * 1000.0, e["ts"] * 1000.0, e["pid"], e["tid"], b["name"]))
    out.sort(key=lambda a: (a.start, a.pd, a.row))
    return out


_TRACE_LINE = re.compile(r'^\{"ph": "([BE])", "ts": ([-0-9.e+]+), "pid": "([^"]*)", "tid": "([^"]*)", '
                         r'"name": "(.*)"\},?$', re.S)


def trace_lines(text):
    """sigrok-cli's JSON trace read line by line, for when it is not valid
    JSON: sigrok-cli 0.7.2 writes annotation texts without escaping their
    double quotes (nrf24l01's `Reg STATUS = "0E"`), FB-010. One event per
    line; the name is everything between `"name": "` and the line's closing
    `"}`, taken as written. A line that does not start an event continues
    the one before it when that one is not yet a whole event (a newline
    inside a text, FB-016)."""
    joined = []
    for line in text.splitlines():
        if (line.lstrip().startswith('{"ph"') or not joined
                or not joined[-1].lstrip().startswith('{"ph"')
                or _TRACE_LINE.match(joined[-1].strip())):
            joined.append(line)
        else:
            joined[-1] += "\n" + line
    out = []
    for line in joined:
        m = _TRACE_LINE.match(line.strip())
        if m:
            ph, ts, pid, tid, name = m.groups()
            out.append({"ph": ph, "ts": float(ts), "pid": pid, "tid": tid, "name": name})
    return out


def texts(anns, row=None, pd=None):
    """The texts of the annotations of one row (and decoder instance)."""
    return [a.text for a in anns if (row is None or a.row == row) and (pd is None or a.pd.startswith(pd))]


def rows(anns):
    """{(pd, row): count}: what a decoder put out, for a failure message."""
    c = collections.Counter((a.pd, a.row) for a in anns)
    return dict(c)
