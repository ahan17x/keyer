"""Judge for catalogue protocol T2-28, `lin` (LIN, Local Interconnect
Network), tier 2: sigrok's `lin` decoder stacked on `uart`.

Keyer is a LIN master node (KT28.19): its master task sends each frame's
header (break, sync 0x55, protected identifier with its two parity bits) and
its own slave task sends the response (1 to 8 data bytes and the checksum,
enhanced for identifiers 0 to 59 and classic for 60 and 61). One line, uo5
(pin 21), logic level: high is recessive, low dominant. 19200 bit/s.

Host interface (thread 0): per frame the inbox holds the identifier (0 to
61), the data length N (1 to 8) and N data bytes; after a frame's checksum
the firmware pushes that checksum byte to its outbox.

The facts the sheet cites (KT28.n) are in facts.md next to this file.
"""

import functools
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "lin.s"
LIN = 21                   # uo5, the LIN line (logic level, idle high)
BAUD = 19200               # KT28.1: 1 to 20 kbit/s
TOL = 0.005                # KT28.2: master bit rate within 0.5 %
BREAK_BITS = 13            # KT28.5
SPACE_MAX = 9              # bit times; sigrok's uart calls 10 an idle character (KT28.27)
GAP_MAX = 10               # bit times between frames and before the first (run length)
TAIL_BITS = 30             # idle after the last frame's maximum length (KT28.27)
RTL_CLK_HZ = 2_000_000     # nightly RTL run: 104 cycles a bit, wire timing unchanged
STACK = ["uart:rx=lin:baudrate=%d" % BAUD, "lin:version=2"]


# ---------------------------------------------------------------- the protocol

def pid(ident):
    """Protected identifier: ID in bits 5:0, P0 bit 6, P1 bit 7 (KT28.8, KT28.9)."""
    b = [(ident >> k) & 1 for k in range(6)]
    p0 = b[0] ^ b[1] ^ b[2] ^ b[4]
    p1 = 1 - (b[1] ^ b[3] ^ b[4] ^ b[5])
    return (ident & 0x3F) | (p0 << 6) | (p1 << 7)


def checksum(ident, data):
    """Inverted eight-bit sum with carry (KT28.12, KT28.13); over the PID too
    (enhanced) except for identifiers 60 and 61 (classic, KT28.14)."""
    s = 0 if ident in (60, 61) else pid(ident)
    for d in data:
        s += d
        if s >= 256:
            s -= 255
    return ~s & 0xFF


def messages():
    """Eight frames, fixed seed: random identifiers 0 to 59 and lengths 1 to
    8, a zero identifier with a zero byte, and the two diagnostic frames
    (eight bytes, classic checksum; one whose checksum is 0x00)."""
    rng = random.Random(28)
    frames = []
    for _ in range(5):
        n = rng.randrange(1, 9)
        frames.append((rng.randrange(60), bytes(rng.randrange(256) for _ in range(n))))
    frames.insert(1, (0, b"\x00"))
    frames.insert(3, (60, b"\xff" * 8))
    frames.append((61, bytes(rng.randrange(256) for _ in range(8))))
    return frames


def host_bytes(frames):
    out = []
    for ident, data in frames:
        out += [ident, len(data)] + list(data)
    return out


def tbit(clk_hz):
    """The nominal bit time in cycles (a float)."""
    return clk_hz / BAUD


def frame_max_bits(n):
    """TFrame_Maximum in bit times: 1.4 x (34 + 10 (N + 1)) (KT28.16)."""
    return 1.4 * (34 + 10 * (n + 1))


def run_cycles(frames, clk_hz):
    """The run length TASK.md states: GAP_MAX bit times before each frame,
    each frame's maximum length, and TAIL_BITS bit times after the last."""
    bits = sum(GAP_MAX + frame_max_bits(len(d)) for _, d in frames) + TAIL_BITS
    return int(bits * tbit(clk_hz)) + 1


def expected(frames):
    """The lin decoder's texts for the frames, one list per frame."""
    out = []
    for ident, data in frames:
        out.append(["Break condition", "Sync", "ID: %02X Parity: %d (ok)" % (ident, pid(ident) >> 6)]
                   + ["Data: 0x%02X" % b for b in data]
                   + ["Checksum: 0x%02X" % checksum(ident, data)])
    return out


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(frames, problems): the lin decoder's texts split at each break, and
    every error or warning annotation of either layer. A LIN break is a
    UART character with a low stop bit, so sigrok's uart reports one frame
    error inside each break it finds (KT28.26); those, and only those, are
    not problems."""
    anns = pj.decode(vcd, STACK)
    breaks = [a for a in anns if a.pd.startswith("uart") and a.row == "RX breaks"]
    problems = []
    used = set()
    for a in anns:
        if a.pd.startswith("lin"):
            if a.row == "Errors" or a.text == "Error" or "(bad)" in a.text:
                problems.append(a)
        elif "arning" in a.row or "rror" in a.text:
            inside = [k for k, b in enumerate(breaks) if b.start <= a.start and a.end <= b.end and k not in used]
            if a.text == "Frame error" and inside:
                used.add(inside[0])
            else:
                problems.append(a)
    frames = []
    for a in anns:
        if a.pd.startswith("lin") and a.row == "Data":
            if a.text == "Break condition" or not frames:
                frames.append([])
            frames[-1].append(a.text)
    return frames, problems


def judge_decode(vcd, frames):
    got, problems = decoded(vcd)
    assert not problems, "error or warning annotations: %s" % problems[:6]
    want = expected(frames)
    assert got == want, "sigrok's lin read\n%s\nexpected\n%s" % (got, want)


# ---------------------------------------------------------------- the edges

def fields(edges, clk_hz):
    """The line cut into fields: ("break", fall, rise) for a low of at least
    10 bit times, ("byte", start, [edge offsets inside 9.5 bit times])."""
    t = tbit(clk_hz)
    out = []
    i = 1
    while i < len(edges):
        c, v = edges[i]
        if v != 0:
            i += 1
            continue
        rise = edges[i + 1][0] if i + 1 < len(edges) else None
        if rise is None or rise - c >= 10 * t:
            out.append(("break", c, rise))
            i += 2
            continue
        j = i + 1
        inner = []
        while j < len(edges) and edges[j][0] < c + 9.5 * t:
            inner.append(edges[j][0] - c)
            j += 1
        out.append(("byte", c, inner))
        i = j
    return out


def timing_problems(edges, clk_hz, frames):
    """Every rule of TASK.md's timing section that the decoder does not
    check, measured on the edges in cycles; [] when all hold."""
    t = tbit(clk_hz)
    lo = 1 - TOL
    bad = []
    groups = []
    for f in fields(edges, clk_hz):
        if f[0] == "break":
            groups.append([f])
        elif groups:
            groups[-1].append(f)
        else:
            bad.append("a byte at cycle %d before the first break" % f[1])
    if len(groups) != len(frames):
        return bad + ["%d breaks for %d frames" % (len(groups), len(frames))]
    first = groups[0][0][1]
    if first > GAP_MAX * t:
        bad.append("first break at cycle %d, more than %d bit times after the start" % (first, GAP_MAX))
    rises = [c for c, v in edges if v == 1 and 0 < c < first] + [c for c, v in edges[:1] if v == 1]
    if not rises or first - max(rises) < lo * t:
        bad.append("the line is not high for a bit time before the first break (cycle %d)" % first)
    ends = [None] * len(groups)
    for n, (g, (ident, data)) in enumerate(zip(groups, frames)):
        _, fall, rise = g[0]
        at = "frame at cycle %d" % fall
        if rise is None:
            bad.append("%s: the break never ends" % at)
            continue
        if rise - fall < BREAK_BITS * t * lo:
            bad.append("%s: break of %.2f bit times" % (at, (rise - fall) / t))
        b = g[1:]
        if len(b) != len(data) + 3:
            bad.append("%s: %d byte fields for %d data bytes" % (at, len(b), len(data)))
            continue
        delim = b[0][1] - rise
        if not lo * t <= delim <= SPACE_MAX * t:
            bad.append("%s: break delimiter of %.2f bit times" % (at, delim / t))
        for _, start, inner in b:
            for off in inner:
                k = round(off / t)
                if abs(off - k * t) > TOL * off + 2 or not 1 <= k <= 9:
                    bad.append("%s: edge %d cycles into the byte at %d is off the bit grid" % (at, off, start))
            if len(inner) % 2 == 0:
                bad.append("%s: the byte at %d has a low stop bit" % (at, start))
        for x, y in zip(b, b[1:]):
            space = y[1] - (x[1] + 10 * t)
            if space < -(10 * t * TOL + 2) or space > SPACE_MAX * t:
                bad.append("%s: space of %.2f bit times before the byte at %d" % (at, space / t, y[1]))
        header_end = b[1][1] + 10 * t
        end = b[-1][1] + 10 * t
        if header_end - fall > 1.4 * 34 * t:
            bad.append("%s: header of %.1f bit times" % (at, (header_end - fall) / t))
        if end - header_end > 1.4 * 10 * (len(data) + 1) * t:
            bad.append("%s: response of %.1f bit times" % (at, (end - header_end) / t))
        ends[n] = end
    for end, h in zip(ends, groups[1:]):
        if end is not None and h[0][1] - end > GAP_MAX * t:
            bad.append("%.1f bit times between frames before cycle %d" % ((h[0][1] - end) / t, h[0][1]))
    return bad


# ---------------------------------------------------------------- runs

def fw():
    """The firmware's path; a clear failure while lin.s does not exist."""
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist (the writer's hand-in goes in KEYER_FW_DIR)" % path)
    return path


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    frames = messages()
    rig = pj.Rig(path or fw(), clk_hz)
    rig.send(host_bytes(frames))
    rig.run(cycles=run_cycles(frames, clk_hz))
    return rig


def model_edges(frames, clk_hz, break_bits=BREAK_BITS, delim=1, space=0, gap=2):
    """The judge's own waveform, as a firmware with a whole-cycle bit period
    makes it: low from reset, high at cycle 2, `gap` bit times, then each
    frame (break, delimiter, sync, PID, data, checksum) with `space` bit
    times after each byte and `gap` after the frame."""
    p = round(tbit(clk_hz))
    seq = []
    for ident, data in frames:
        seq += [(0, break_bits), (1, delim)]
        for byte in [0x55, pid(ident)] + list(data) + [checksum(ident, data)]:
            seq += [(0, 1)] + [((byte >> k) & 1, 1) for k in range(8)] + [(1, 1 + space)]
        seq += [(1, gap)]
    edges = [(0, 0), (2, 1)]
    c = 2 + gap * p
    for v, n in seq:
        if edges[-1][1] != v:
            edges.append((c, v))
        c += n * p
    return edges, max(c, run_cycles(frames, clk_hz))


def byte_starts(edges, clk_hz):
    return [f[1] for f in fields(edges, clk_hz) if f[0] == "byte"]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lin_fits(clk_hz):
    path = fw()
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), \
        "lin.s must define .equ CLK_HZ, 60000000"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    plain = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
    assert plain.returncode == 0, plain.stdout + plain.stderr
    for rep in (report, plain.stdout):
        bad = [ln for ln in rep.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
        assert not bad, "the timing report has LATE, UNBOUNDED or LIMIT lines (waived or not):\n%s" % "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lin_decodes(clk_hz, tmp_path):
    frames = messages()
    rig = run_fw(clk_hz)
    judge_decode(rig.vcd(tmp_path / "lin.vcd", {"lin": LIN}), frames)
    want = [checksum(i, d) for i, d in frames]
    assert rig.out[0] == want, "outbox %s, expected the checksums %s" % (rig.out[0], want)


def test_lin_timing():
    frames = messages()
    rig = run_fw(pj.CLOCKS[0])
    bad = timing_problems(rig.edges(LIN), pj.CLOCKS[0], frames)
    assert not bad, "\n".join(bad[:12])


@pj.need_sigrok()
def test_lin_broken(tmp_path):
    """A data bit and an identifier bit inverted in the firmware's own
    recording: the decoder must report a checksum error and a parity error."""
    clk = pj.CLOCKS[0]
    frames = messages()
    rig = run_fw(clk)
    e = rig.edges(LIN)
    t = tbit(clk)
    starts = byte_starts(e, clk)
    assert len(starts) >= 3, "no frame on the line"
    d0 = starts[2]                                     # data 1 of the first frame
    got, problems = decoded(rig.vcd(tmp_path / "bd.vcd", {"lin": LIN},
                                    edges={"lin": pj.invert(e, int(d0 + 1 * t), int(d0 + 2 * t))}))
    assert got != expected(frames)
    assert any(a.text == "Checksum invalid" for a in problems), problems[:6]
    p0 = starts[1]                                     # ID0 of the first frame's PID
    got, problems = decoded(rig.vcd(tmp_path / "bp.vcd", {"lin": LIN},
                                    edges={"lin": pj.invert(e, int(p0 + 1 * t), int(p0 + 2 * t))}))
    assert got != expected(frames)
    assert any(a.text.startswith("P != ") or "(bad)" in a.text for a in problems), problems[:6]


def test_lin_selfcheck_protocol():
    """The checksum against the specification's worked example (KT28.15)
    and the parity against two hand-checked identifiers."""
    s = 0
    for d in (0x4A, 0x55, 0x93, 0xE5):
        s += d
        if s >= 256:
            s -= 255
    assert ~s & 0xFF == 0xE6 == checksum(60, bytes([0x4A, 0x55, 0x93, 0xE5]))
    assert pid(0x00) == 0x80 and pid(0x3C) == 0x3C and pid(0x23) == 0xA3


@pj.need_sigrok()
def test_lin_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    frames = messages()
    edges, t_end = model_edges(frames, clk)
    judge_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"lin": edges}, t_end), frames)
    assert timing_problems(edges, clk, frames) == []
    t = tbit(clk)
    d0 = byte_starts(edges, clk)[2]
    broken = pj.invert(edges, int(d0 + 1 * t), int(d0 + 2 * t))
    got, problems = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"lin": broken}, t_end))
    assert got != expected(frames) and any(a.text == "Checksum invalid" for a in problems)
    short, _ = model_edges(frames, clk, break_bits=12)
    assert any("break of" in b for b in timing_problems(short, clk, frames))
    wide, _ = model_edges(frames, clk, space=SPACE_MAX + 1)
    assert any("space of" in b for b in timing_problems(wide, clk, frames))


@pj.need_sigrok()
def test_lin_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    frames = messages()
    rig = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"lin": LIN}))
    assert got != expected(frames)


# ---------------------------------------------------------------- RTL and bench

RTL_FRAME = (0x23, b"Key")


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one frame,
    identifier 0x23 with the data "Key", enhanced checksum 0x32. check()
    decodes the recording only (no cycle-exact timing: the bench samples
    at 1 MS/s), so it runs on a bench capture too."""
    clk = int(clk_hz)
    frames = [RTL_FRAME]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"lin": LIN}), frames)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(frames), models=[],
                cycles=run_cycles(frames, clk), pins={"lin": LIN}, check=check)


class _ModelRig:
    """A recording offered as a bench capture is (edges, vcd, ns, cycles,
    clk_hz), here the judge's own waveform sampled every `sample_ns`."""

    def __init__(self, edges, t_end, clk_hz, sample_ns):
        self.clk_hz, self.cycle = clk_hz, t_end
        q = sample_ns * clk_hz / 1e9
        self._e = []
        for c, v in edges:
            c = int(round(c / q) * q)
            if self._e and self._e[-1][0] == c:
                self._e.pop()
            if not self._e or self._e[-1][1] != v:
                self._e.append((c, v))

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin, trace=None):
        return list(self._e)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, {n: self._e for n in pins}, self.cycle, res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,sample_ns", [(RTL_CLK_HZ, 0), (50_000_000, 1000)])
def test_lin_selfcheck_rtl_check(clk_hz, sample_ns):
    """rtl_case's check passes the judge's own waveform at the RTL clock and
    at the bench clock sampled at 1 MS/s, and fails it with a data bit
    inverted; the waveform at 2 MHz (104 cycles a bit) meets the timing."""
    case = rtl_case(clk_hz)
    edges, t_end = model_edges([RTL_FRAME], clk_hz)
    assert t_end <= case["cycles"]
    assert timing_problems(edges, clk_hz, [RTL_FRAME]) == []
    case["check"](_ModelRig(edges, case["cycles"], clk_hz, sample_ns or 1e9 / clk_hz))
    d0 = byte_starts(edges, clk_hz)[2]
    t = tbit(clk_hz)
    broken = pj.invert(edges, int(d0 + 3 * t), int(d0 + 4 * t))
    with pytest.raises(AssertionError):
        case["check"](_ModelRig(broken, case["cycles"], clk_hz, sample_ns or 1e9 / clk_hz))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_lin_rtl_case(clk_hz):
    """rtl_case() on the golden model, as test/test_catalogue.py runs it (at
    RTL_CLK_HZ) and as the bench runs it (at 50 MHz)."""
    case = rtl_case(clk_hz)
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
