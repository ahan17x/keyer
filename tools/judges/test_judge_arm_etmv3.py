"""Judge for catalogue protocol T2-57, arm_etmv3 (ARM Embedded Trace
Macrocell v3 instruction trace on a Serial Wire Output in UART/NRZ mode).

Keyer plays the trace source: an ETMv3 behind a TPIU whose SWO pin runs
the UART encoding with the formatter in bypass, so the raw ETMv3 byte
stream is on the wire (FACTS_PROTOCOLS KT57.1 to KT57.4). The host gives
thread 0 trace events (A-sync, I-sync, branch with optional exception,
instruction atoms, trigger, exception entry and exit); the firmware encodes
them as ETMv3 packets, branch addresses compressed in the alternative
encoding (KT57.5 to KT57.14), and sends them at 115200 baud 8N1 on uo5.

The recording is decoded by sigrok's `uart` and `arm_etmv3` stacked; the
bytes `uart` reads must equal the judge's own encoding of the events, and
the `arm_etmv3` annotations must equal what the events mean. No warning
or error annotation on either layer. The task sheet is TASK.md.
"""

import ast
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "arm_etmv3.s"
TX = 21                    # uo5: TRACESWO
BAUD = 115200
START_LIMIT = 200          # cycles: TX must be high by then
FIRST_START_BITS = 5       # bit times: first start bit at most this late
IN_CMD_IDLE = 2            # bit times of idle allowed between bytes of a command
BETWEEN_CMD_IDLE = 5       # bit times of idle allowed between commands
TAIL_BITS = 10             # bit times of the run after the budget of the bytes

REASONS = ("Periodic", "Tracing enabled", "After overflow", "Exit from debug")
CODES = {"async": 0x01, "isync": 0x02, "branch": 0x03, "atoms": 0x04,
         "trigger": 0x05, "exc_entry": 0x06, "exc_exit": 0x07}


def period(clk_hz):
    return round(clk_hz / BAUD)


# ---------------------------------------------------------------- the events

def host_bytes(cmd):
    """The bytes the host puts in thread 0's inbox for one command."""
    k = cmd[0]
    if k == "isync":
        _, reason, addr = cmd
        return [0x02, reason] + list(addr.to_bytes(4, "little"))
    if k == "branch":
        _, addr, exc = cmd
        return [0x03] + list(addr.to_bytes(4, "little")) + [exc]
    if k == "atoms":
        return [0x04, cmd[1], cmd[2]]
    return [CODES[k]]


def branch_len(addr, ref, exc):
    """Address bytes of a Thumb branch packet in the alternative encoding
    (KT57.11, KT57.12), with the decoder's one-byte exception (KT57.14)."""
    d = (addr ^ ref) & 0xFFFFFFFF
    if d >> 7 == 0 and not exc and not (ref & 0x40 and not addr & 0x40):
        return 1
    if d >> 13 == 0:
        return 2
    if d >> 20 == 0:
        return 3
    if d >> 27 == 0:
        return 4
    return 5


def branch_bytes(addr, ref, exc):
    n = branch_len(addr, ref, exc)
    out = [(0x80 if n > 1 else 0) | (addr & 0x7E) | 1]
    if n == 5:
        out += [0x80 | ((addr >> s) & 0x7F) for s in (7, 14, 21)]
        out.append((0x40 if exc else 0) | 0x10 | ((addr >> 28) & 0x0F))
    elif n > 1:
        out += [0x80 | ((addr >> (7 * i)) & 0x7F) for i in range(1, n - 1)]
        out.append((0x40 if exc else 0) | ((addr >> (7 * (n - 1))) & 0x3F))
    if exc:
        assert 0 < exc < 16, exc        # one information byte (KT57.12, KT57.16)
        out.append((exc & 0x0F) << 1)
    return out


def pheaders(e, n):
    out = []
    while e > 15:
        out.append(0x80 | (15 << 2))
        e -= 15
    out.append(0x80 | (n << 6) | (e << 2))
    return out


def exc_names():
    """The decoder's own exception name table (pd.py's exc_names), read
    from the pinned file: its names differ from IHI0014Q table 7-11 from
    0x12 up (report.md), and the judge compares with what it prints."""
    src = pj.decoder_source("arm_etmv3", "pd.py")
    m = re.search(r"exc_names = (\[.*?\])", src, re.S)
    names = ast.literal_eval(m.group(1))
    r = re.search(r"for i in range\((\d+), (\d+)\):\s*\n\s*exc_names\.append\('IRQ%d' % i\)", src)
    names += ["IRQ%d" % i for i in range(int(r.group(1)), int(r.group(2)))]
    return names


def encode(msgs, names=None):
    """The judge's own model of the trace source and of what sigrok shows.
    Returns (wire, per_cmd, flow, pcs): the bytes on the wire, the wire
    bytes of each command, the expected (row, text) of rows Trace info and
    Code flow, and the expected Program counters texts."""
    ref = pc = 0
    wire, per_cmd, flow, pcs = [], [], [], []
    for msg in msgs:
        for cmd in msg:
            k = cmd[0]
            if k == "async":
                b = [0, 0, 0, 0, 0, 0x80]
                flow.append(("Trace info", "Synchronization"))
            elif k == "isync":
                _, reason, addr = cmd
                b = [0x08, (reason << 5) | 1] + list((addr | 1).to_bytes(4, "little"))
                flow.append(("Trace info", "I-Sync: %s, PC 0x%08x, thumb state" % (REASONS[reason], addr)))
                ref = pc = addr
            elif k == "branch":
                _, addr, exc = cmd
                b = branch_bytes(addr, ref, exc)
                if exc:
                    nm = names[exc] if names is not None and exc < len(names) else "0x%02x" % exc
                    flow.append(("Code flow", "Branch to 0x%08x, exception %s" % (addr, nm)))
                else:
                    flow.append(("Code flow", "Branch to 0x%08x" % addr))
                ref = pc = addr
            elif k == "atoms":
                _, e, n = cmd
                b = pheaders(e, n)
                for h in b:
                    ee, nn = (h >> 2) & 15, (h >> 6) & 1
                    if nn:
                        flow.append(("Code flow", "%d instructions executed, %d skipped due to condition codes"
                                     % (ee, nn)))
                    else:
                        flow.append(("Code flow", "%d instructions executed" % ee))
                for _ in range(e + n):
                    pcs.append("PC 0x%08x" % pc)
                    pc = (pc + 2) & 0xFFFFFFFF
            elif k == "trigger":
                b = [0x0C]
                flow.append(("Trace info", "Trigger event"))
            elif k == "exc_entry":
                b = [0x7E]
                flow.append(("Code flow", "Exception entry"))
            elif k == "exc_exit":
                b = [0x76]
                flow.append(("Code flow", "Exception exit"))
            else:
                raise ValueError(k)
            per_cmd.append(b)
            wire += b
    return bytes(wire), per_cmd, flow, pcs


def commands(msgs):
    return [c for m in msgs for c in m]


def inbox(msgs):
    return [b for c in commands(msgs) for b in host_bytes(c)]


def acks(msgs):
    return [CODES[c[0]] for c in commands(msgs)]


# ---------------------------------------------------------------- messages

class _Gen:
    """Random trace commands that keep track of the trace's reference
    address and PC, as the decoder does."""

    def __init__(self, rng):
        self.rng, self.ref, self.pc = rng, 0, 0

    def branch(self, cls, exc=0):
        """A Thumb branch whose packet has `cls` address bytes."""
        rng, ref = self.rng, self.ref
        if cls == 1:
            a = (ref & ~0x7F) | (ref & 0x40) | (rng.randrange(32) << 1)
        else:
            top = rng.randrange(*{2: (7, 13), 3: (13, 20), 4: (20, 27), 5: (27, 32)}[cls])
            mask = (1 << top) - 1
            a = (ref & ~((mask << 1) | 1)) | ((~ref) & (1 << top)) | (rng.getrandbits(top) & mask)
        a &= 0xFFFFFFFE
        assert branch_len(a, ref, exc) == max(cls, 2 if exc else 1), (hex(a), hex(ref), cls)
        self.ref = self.pc = a
        return ("branch", a, exc)

    def quirk(self):
        """Bits 31:7 unchanged and bit 6 going from 1 to 0: two bytes
        (KT57.14). Sets bit 6 first with a one-byte branch if needed."""
        out = []
        if not self.ref & 0x40:
            a = (self.ref | 0x40) & 0xFFFFFFFE
            self.ref = self.pc = a
            out.append(("branch", a, 0))
        a = (self.ref & ~0x7F) | (self.rng.randrange(32) << 1)
        assert branch_len(a, self.ref, 0) == 2
        self.ref = self.pc = a
        return out + [("branch", a, 0)]

    def atoms(self, e=None, n=None):
        e = self.rng.randrange(1, 40) if e is None else e
        n = self.rng.randrange(2) if n is None else n
        self.pc = (self.pc + 2 * (e + n)) & 0xFFFFFFFF
        return ("atoms", e, n)

    def isync(self, reason, addr=None):
        if addr is None:
            addr = self.pc if reason == 0 else (self.rng.choice(BASES) + 2 * self.rng.randrange(1 << 12))
        self.ref = self.pc = addr
        return ("isync", reason, addr)


BASES = (0x08000000, 0x00000400, 0x20001000, 0x1FFF0000, 0xE0001000)


def messages(seed=57):
    """Five trace messages of 1 to 8 commands with random content and a
    fixed seed. The first starts the trace (A-sync, I-sync "Tracing
    enabled"); together they hold every branch length with and without
    exception information, the decoder's
    one-byte case, atom runs past 15, a periodic I-sync at the traced PC, a
    second A-sync with an I-sync "After overflow" or "Exit from debug", and
    the trigger and exception entry and exit packets."""
    rng = random.Random(seed)
    g = _Gen(rng)
    def lo():
        return rng.randrange(1, 16)
    return [
        [("async",), g.isync(1), g.atoms()],
        [g.branch(1), g.atoms()] + g.quirk() + [g.branch(2), ("trigger",), g.atoms(0, 1)],
        [g.atoms(rng.randrange(16, 64), 1), ("exc_entry",), g.branch(3, lo()), ("exc_exit",), g.branch(4)],
        [g.branch(5), g.atoms(), g.isync(0), g.branch(2, lo()), g.atoms(15, 0), g.branch(4, lo())],
        [("async",), g.isync(rng.choice((2, 3))), g.branch(5, lo()), g.atoms(30, 1), g.branch(1),
         g.branch(3, lo()), g.branch(2, lo())],
    ]


def budget(msgs, clk_hz):
    """The run length TASK.md states, in cycles."""
    wire, per_cmd, _, _ = encode(msgs)
    return period(clk_hz) * (12 * len(wire) + BETWEEN_CMD_IDLE * len(per_cmd) + TAIL_BITS)


# ---------------------------------------------------------------- waveforms

def model_edges(msgs, clk_hz, per_cmd=None, rise=2, lead=2.0, in_idle=1, between=3, jitter=0):
    """The judge's own waveform: TX low at reset, high at cycle `rise`,
    `lead` bit times of idle before the first start bit, `in_idle` bit times
    of idle between the bytes of a command and `between` between commands,
    8N1 least significant bit first; with `jitter`, every other edge inside
    a frame is that many cycles late. Returns (edges, end cycle)."""
    p = period(clk_hz)
    if per_cmd is None:
        _, per_cmd, _, _ = encode(msgs)
    edges = [(0, 0), (rise, 1)]
    t = rise + int(lead * p)
    lv = 1

    def put(c, v):
        nonlocal lv
        if v != lv:
            edges.append((c, v))
            lv = v
    for b in per_cmd:
        for i, byte in enumerate(b):
            if i:
                t += in_idle * p
            bits = [0] + [(byte >> k) & 1 for k in range(8)] + [1]
            for k, v in enumerate(bits):
                put(t + k * p + (jitter if k % 2 else 0), v)
            t += 10 * p
        t += between * p
    return edges, t + 5 * p


def frames(edges, p):
    """Start cycles of the UART frames on an edge list: each falling edge
    from idle, then skip to past the frame's stop bit."""
    out = []
    i = 1
    while i < len(edges):
        c, v = edges[i]
        if v == 0:
            out.append(c)
            j = i + 1
            while j < len(edges) and edges[j][0] < c + 9.5 * p:
                j += 1
            i = j
        else:
            i += 1
    return out


# ---------------------------------------------------------------- checks

def decoded(vcd, clk_hz, names):
    """(bytes from uart, (row, text) of Trace info and Code flow, PC texts,
    problems) as sigrok reads the recording."""
    baud = round(clk_hz / period(clk_hz))
    anns = pj.decode(vcd, ["uart:rx=swo:baudrate=%d" % baud, "arm_etmv3"])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text or "reak" in a.row
                or a.text.startswith("WARN") or a.text.startswith("Unhandled")]
    data = bytes(int(a.text, 16) for a in anns if a.pd.startswith("uart") and a.row == "RX data"
                 and len(a.text) == 2)
    etm = [a for a in anns if a.pd.startswith("arm_etmv3")]
    flow = [(a.row, a.text) for a in etm if a.row in ("Trace info", "Code flow")]
    pcs = [a.text for a in etm if a.row == "Program counters"]
    return data, flow, pcs, problems


def check_decode(vcd, clk_hz, msgs):
    names = exc_names()
    wire, _, flow, pcs = encode(msgs, names)
    got, gflow, gpcs, problems = decoded(vcd, clk_hz, names)
    assert not problems, "warning or error annotations: %s" % (problems[:5],)
    assert got == wire, "uart read %s\nexpected  %s" % (got.hex(" "), wire.hex(" "))
    for i, (g, e) in enumerate(zip(gflow, flow)):
        assert g == e, "arm_etmv3 annotation %d: %r, expected %r" % (i, g, e)
    assert len(gflow) == len(flow), "arm_etmv3 gave %d annotations, expected %d: %r" % (
        len(gflow), len(flow), gflow[len(flow):] or flow[len(gflow):])
    assert gpcs == pcs, "Program counters %r, expected %r" % (gpcs[:20], pcs[:20])


def check_timing(edges, clk_hz, msgs, out_at=None):
    """TASK.md's wire rules, measured in cycles on TX."""
    p = period(clk_hz)
    _, per_cmd, _, _ = encode(msgs)
    rises = [c for c, v in edges if v == 1]
    assert rises and rises[0] <= START_LIMIT, "TX first goes high at cycle %s, limit %d" % (
        rises[:1], START_LIMIT)
    fs = frames(edges, p)
    n = sum(len(b) for b in per_cmd)
    assert len(fs) == n, "%d UART frames on TX, expected %d" % (len(fs), n)
    assert fs[0] >= rises[0] + p - 1, "first start bit %d cycles after TX went high" % (fs[0] - rises[0])
    assert fs[0] <= FIRST_START_BITS * p, "first start bit at cycle %d, limit %d" % (fs[0], FIRST_START_BITS * p)
    for k, c0 in enumerate(fs):
        for c, v in edges:
            if c0 < c < c0 + 9.5 * p:
                off = c - c0
                assert abs(off - round(off / p) * p) <= 1, "frame %d: edge %d cycles after its start" % (k, off)
        if k + 1 < len(fs):
            assert fs[k + 1] >= c0 + 10 * p - 1, "frame %d: stop bit %d cycles long" % (k, fs[k + 1] - c0 - 9 * p)
    i = 0
    for ci, b in enumerate(per_cmd):
        for j in range(1, len(b)):
            gap = fs[i + j] - fs[i + j - 1] - 10 * p
            assert gap <= IN_CMD_IDLE * p + 1, "command %d byte %d: %d cycles of idle before it (limit %d)" % (
                ci, j, gap, IN_CMD_IDLE * p)
        last = fs[i + len(b) - 1]
        if i + len(b) < len(fs):
            gap = fs[i + len(b)] - last - 10 * p
            assert gap <= BETWEEN_CMD_IDLE * p + 1, "between commands %d and %d: %d cycles of idle (limit %d)" % (
                ci, ci + 1, gap, BETWEEN_CMD_IDLE * p)
        if out_at is not None:
            assert ci < len(out_at), "no outbox byte for command %d" % ci
            assert out_at[ci] >= last + 10 * p - 2, "command %d acknowledged %d cycles after its last start bit" % (
                ci, out_at[ci] - last)
        i += len(b)


# ---------------------------------------------------------------- running

def run_fw(clk_hz, path=None, msgs=None):
    msgs = msgs or messages()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(inbox(msgs))
    want = len(commands(msgs))
    rig.run(until=lambda r: len(r.out[0]) >= want, limit=budget(msgs, clk_hz) - TAIL_BITS * period(clk_hz))
    rig.run(cycles=TAIL_BITS * period(clk_hz))
    return rig, msgs


def _need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("firmware %s does not exist yet" % path)
    return path


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_etmv3_fits(clk_hz):
    path = _need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "check-timing at %d Hz: %s" % (clk_hz, bad)
    if clk_hz == pj.CLOCKS[0]:
        import subprocess
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        assert p.returncode == 0, out
        bad = [ln for ln in out.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, "check-timing without -D: %s" % bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_etmv3_decodes(clk_hz, tmp_path):
    _need_fw()
    rig, msgs = run_fw(clk_hz)
    assert rig.out[0] == acks(msgs), "outbox %s, expected %s" % (bytes(rig.out[0]).hex(" "), bytes(acks(msgs)).hex(" "))
    check_decode(rig.vcd(tmp_path / "etm.vcd", {"swo": TX}), clk_hz, msgs)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_etmv3_timing(clk_hz):
    _need_fw()
    rig, msgs = run_fw(clk_hz)
    check_timing(rig.edges(TX), clk_hz, msgs, rig.out_at[0])


def _broken(edges, clk_hz, msgs):
    """Invert data bit 2 of the first byte of the first branch command."""
    p = period(clk_hz)
    _, per_cmd, _, _ = encode(msgs)
    k = 0
    for c, b in zip(commands(msgs), per_cmd):
        if c[0] == "branch":
            break
        k += len(b)
    start = frames(edges, p)[k]
    return pj.invert(edges, start + 3 * p, start + 4 * p)


def _decodes_same(vcd, clk_hz, msgs):
    try:
        check_decode(vcd, clk_hz, msgs)
        return True
    except AssertionError:
        return False


@pj.need_sigrok()
def test_arm_etmv3_broken(tmp_path):
    _need_fw()
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    broken = _broken(rig.edges(TX), clk, msgs)
    assert not _decodes_same(rig.vcd(tmp_path / "b.vcd", {"swo": TX}, edges={"swo": broken}), clk, msgs)


@pj.need_sigrok()
def test_arm_etmv3_selfcheck_model(tmp_path):
    msgs = messages()
    for clk in pj.CLOCKS:
        edges, t_end = model_edges(msgs, clk)
        check_timing(edges, clk, msgs)
        check_decode(pj.write_vcd(tmp_path / ("m%d.vcd" % clk), clk, {"swo": edges}, t_end), clk, msgs)
        assert t_end <= budget(msgs, clk), "the model's waveform is longer than the run TASK.md states"
    for clk in pj.CLOCKS:
        # the limits TASK.md gives: rise at cycle 200, first start bit at
        # 5 bit times, 2 bit times of idle inside a command and 5 between
        # commands, edges a cycle off the bit grid
        edges, t_end = model_edges(msgs, clk, rise=START_LIMIT, lead=FIRST_START_BITS - START_LIMIT / period(clk),
                                   in_idle=IN_CMD_IDLE, between=BETWEEN_CMD_IDLE, jitter=1)
        check_timing(edges, clk, msgs)
        check_decode(pj.write_vcd(tmp_path / ("l%d.vcd" % clk), clk, {"swo": edges}, t_end), clk, msgs)
        assert t_end <= budget(msgs, clk) + 5 * period(clk)
    clk = pj.CLOCKS[0]
    edges, t_end = model_edges(msgs, clk)
    # the bench: 50 MHz recorded at 1 MS/s
    b_edges, b_end = model_edges(msgs, 50_000_000)
    check_decode(pj.write_vcd(tmp_path / "bench.vcd", 50_000_000, {"swo": b_edges}, b_end, res_ns=1000),
                 50_000_000, msgs)
    broken = _broken(edges, clk, msgs)
    assert not _decodes_same(pj.write_vcd(tmp_path / "mb.vcd", clk, {"swo": broken}, t_end), clk, msgs)
    # an uncompressed branch (all five address bytes where fewer are due)
    # shows the same address in arm_etmv3 but is not the encoding: it fails
    _, per_cmd, _, _ = encode(msgs)
    cmds = commands(msgs)
    k = next(i for i, c in enumerate(cmds) if c[0] == "branch" and c[2] == 0 and len(per_cmd[i]) < 5)
    a = cmds[k][1]
    per_cmd[k] = [0x80 | (a & 0x7E) | 1, 0x80 | ((a >> 7) & 0x7F), 0x80 | ((a >> 14) & 0x7F),
                  0x80 | ((a >> 21) & 0x7F), 0x10 | (a >> 28)]
    edges5, t5 = model_edges(msgs, clk, per_cmd)
    assert not _decodes_same(pj.write_vcd(tmp_path / "m5.vcd", clk, {"swo": edges5}, t5), clk, msgs)
    # a timing error fails: data bits 1 to 7 of the fourth frame two cycles late
    p = period(clk)
    f = frames(edges, p)[3]
    late = [(c + 2 if f + p // 2 < c < f + 9.5 * p else c, v) for c, v in edges]
    with pytest.raises(AssertionError):
        check_timing(late, clk, msgs)


@pj.need_sigrok()
def test_arm_etmv3_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk, str(null))
    assert not _decodes_same(rig.vcd(tmp_path / "n.vcd", {"swo": TX}), clk, msgs)
    with pytest.raises(AssertionError):
        check_timing(rig.edges(TX), clk, msgs, rig.out_at[0])


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = [[("async",), ("isync", 1, 0x08001234), ("branch", 0x08003F00, 11), ("atoms", 17, 1)]]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, 60 MHz) and the bench
    run (tools/bench_catalogue.py, the board's 50 MHz, recorded at 1 MS/s:
    8.7 samples a bit, which sigrok's uart reads): one short message of 16
    inbox bytes and 18 wire bytes."""
    clk = clk_hz
    msgs = RTL_MSG

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"swo": TX}), rig.clk_hz, msgs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(msgs), models=[],
                cycles=budget(msgs, clk), pins={"swo": TX}, check=check)


def test_arm_etmv3_rtl_case_shape():
    case = rtl_case()
    assert len(case["inbox"]) <= 16
    assert case["cycles"] < 200_000
    assert set(case["pins"].values()) <= {21, 22, 23, 4, 5, 6, 7, 11, 12, 13}


@pj.need_sigrok()
def test_arm_etmv3_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    _need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
