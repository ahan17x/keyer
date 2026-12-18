"""Judge for T2-9, `ook_oregon` (Oregon Scientific weather sensors), tier 2.

Keyer is the sensor: it sends Oregon Scientific protocol version 2.1
messages as on-off-keyed Manchester baseband on uo5 (pin 21), high = RF on.
sigrok's `ook` decoder turns the line into Manchester bits and the stacked
`ook_oregon` decoder reads the version, sync, sensor ID, channel, rolling
code, flags, payload nibbles and checksum (TASK.md, facts.md).

The protocol is slow (1024 bit/s on air, a message pair takes about 0.4 s),
so the firmware runs at CLK_HZ = 1 MHz for the full decode and timing tests
and at 60 MHz for one message (F-005: every delay comes from CLK_HZ, the
wire timing stays real); the RTL run uses RTL_CLK_HZ = 250 kHz.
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

FW = "ook_oregon.s"
TX = 21                    # uo5: the baseband, high = RF on
CLK = 1_000_000            # the judge's clock for the full run (brief 2a)
RTL_CLK_HZ = 250_000       # the RTL run (about 80,000 cycles)
HALF_HZ = 2048             # half-bits per second: 1024 Hz Manchester (KT9.3)
PREAMBLE = 16              # data "1" bits before the sync (KT9.6)
SYNC = (0, 1, 0, 1)        # the sync nibble 0xA in order of transmission (KT9.7)
RATE_TOL = 0.005           # each pulse within 0.5 % of whole half-bits (judge's choice)
COPY_GAP_MS = (10.0, 12.5)  # off time between the two copies, edge to edge (KT9.5)
MSG_GAP_MS = 10.0          # off time before the next message's first copy, at least
STACK = ["ook:data=tx", "ook_oregon"]   # both with their default options (KT9.15)
# IDs the decoder knows and checks with the plain nibble sum (lists.py:
# `sensor` and `sensor_checksum`), with the payload length L in nibbles.
CHECKED = {"1D20": 15, "EC40": 12, "5D60": 19}
# Every ID in the decoder's lists.py; the "unknown sensor" messages avoid them.
DECODER_IDS = {"1984", "1994", "1A2D", "1A3D", "1D20", "1D30", "2914", "2A19", "2A1D",
               "2D10", "3A0D", "5A5D", "5A6D", "5D53", "5D60", "C844", "CC13", "CC23",
               "CD39", "D874", "EA4C", "EC40", "EC70", "F824", "F8B4"}


# ---------------------------------------------------------------- the messages

def checksum(nibs):
    """KT9.10: the 8-bit sum of the payload nibbles (sync not included)."""
    return sum(nibs) & 0xFF


def host_bytes(nibs, fill=0):
    """The inbox bytes of one message: L, then the nibbles two to a byte, the
    earlier nibble in bits 3:0. For an odd L the last byte's bits 7:4 are
    `fill`, which the firmware ignores."""
    nibs = list(nibs)
    out = [len(nibs)]
    for i in range(0, len(nibs), 2):
        hi = nibs[i + 1] if i + 1 < len(nibs) else fill
        out.append(nibs[i] | (hi << 4))
    return out


def messages():
    """(nibbles, fill) for each message: the three sensor types the decoder
    checks, then unknown sensors of 20, 13 and 8 nibbles (the 20-nibble one
    has a nibble sum above 255)."""
    rng = random.Random(29)

    def r(n, top=16):
        return [rng.randrange(top) for _ in range(n)]

    def head(sid):
        return [int(c, 16) for c in sid] + [rng.choice((1, 2, 4))] + r(2) + [rng.choice((0, 4, 8, 12))]

    def unknown_id(lo=0):
        while True:
            sid = "".join("%X" % rng.randrange(lo, 16) for _ in range(4))
            if sid not in DECODER_IDS:
                return sid

    out = [
        (head("1D20") + r(3, 10) + [rng.choice((0, 8))] + r(2, 10) + r(1), rng.randrange(1, 16)),
        (head("EC40") + r(3, 10) + [rng.choice((0, 8))], 0),                         # temp
        (head("5D60") + r(3, 10) + [rng.choice((0, 8))] + r(2, 10) + r(5), rng.randrange(1, 16)),
    ]
    n = head(unknown_id(8)) + r(12)
    while sum(n) <= 255:                   # raise nibbles until the sum passes 255
        n[rng.randrange(5, 20)] = 15
    out.append((n, 0))
    out.append((head(unknown_id()) + r(5), rng.randrange(1, 16)))
    out.append((head(unknown_id()), 0))
    for (n, fill), sid in zip(out, CHECKED):
        assert len(n) == CHECKED[sid] and sum(n) <= 255
    assert all(fill for n, fill in out if len(n) % 2)     # odd L: a nonzero filler the firmware ignores
    return out


RTL_MSG = ([0xE, 0xC, 0x4, 0x0, 0x2, 0x7, 0x3, 0x0, 0x5, 0x1, 0x2, 0x8], 0)   # EC40, ch 2, -21.5 C


def frame_bits(nibs, pre=PREAMBLE):
    """One copy's data bits: preamble, sync, the nibbles least significant
    bit first, the checksum low nibble then high nibble."""
    cs = checksum(nibs)
    bits = [1] * pre + list(SYNC)
    for n in list(nibs) + [cs & 0xF, cs >> 4]:
        bits += [(n >> i) & 1 for i in range(4)]
    return bits


def copy_halves(nibs, pre=PREAMBLE):
    """The line level of each half-bit of one copy (KT9.4, KT9.2): each data
    bit b is sent as the bits (not b, b), and a bit v is v for the first half
    of its cell and (not v) for the second."""
    out = []
    for b in frame_bits(nibs, pre):
        for v in (1 - b, b):
            out += [v, 1 - v]
    return out


def model_edges(msgs, clk, gap=22, lead=2, tail=30, pre=PREAMBLE):
    """The judge's own waveform: each message twice with `gap` half-bits of
    off between cells, the same gap before the next message."""
    lv = [0] * lead
    for nibs, _ in msgs:
        for _ in range(2):
            lv += copy_halves(nibs, pre) + [0] * gap
    lv += [0] * tail
    h = clk / HALF_HZ
    edges = []
    for i, v in enumerate(lv):
        if not edges or edges[-1][1] != v:
            edges.append((int(round(i * h)), v))
    return edges, int(round(len(lv) * h))


def model_pulses(nibs):
    """[(level, half-bits)] of one copy from its first edge to its last."""
    lv = copy_halves(nibs) + [0]
    runs = []
    for v in lv:
        if runs and runs[-1][0] == v:
            runs[-1][1] += 1
        else:
            runs.append([v, 1])
    assert runs[0][0] == 0 and runs[-1][0] == 0
    return [tuple(x) for x in runs[1:-1]]


# ---------------------------------------------------------------- the decoder

def decoded(vcd):
    """(frames, problems). frames: one dict per Oregon message sigrok found,
    {"ver", "sync", "nibs", "l2", "start"}; problems: any ook annotation that
    is not a 0/1 bit or a timeout mark (an E bit, a preamble-filter reset R,
    an Info error) and any ook_oregon error, blank field or BAD checksum."""
    anns = pj.decode(vcd, STACK)
    problems, frames = [], []
    for a in anns:
        if a.pd.startswith("ook-"):
            if a.row == "Framing" and a.text == "T":
                continue
            if a.row.startswith("Man") and a.text in ("0", "1"):
                continue
            problems.append(a)
            continue
        if not a.pd.startswith("ook_oregon"):
            continue
        if "BAD" in a.text or "Not Oregon" in a.text or "Too short" in a.text:
            problems.append(a)
        if a.row == "Fields":
            if a.text.endswith("Preamble"):
                frames.append({"ver": a.text, "sync": False, "nibs": [], "l2": [], "start": a.start})
            elif not frames:
                problems.append(a)
            elif a.text == "Sync":
                frames[-1]["sync"] = True
            else:
                m = re.match(r"^(?:(?:SensorID|Ch|RollingCode|Flags1): )?([0-9a-f]+)$", a.text)
                if m:
                    frames[-1]["nibs"] += [int(c, 16) for c in m.group(1)]
                else:
                    problems.append(a)
                    frames[-1]["nibs"].append(None)
        elif a.row == "Level 2" and frames:
            frames[-1]["l2"].append(a.text)
    return frames, problems


def compare(frames, msgs):
    """Each message must appear as two v2.1 frames carrying its nibbles and
    checksum; a sensor the decoder checks must show `Checksum OK`."""
    want = []
    for nibs, _ in msgs:
        cs = checksum(nibs)
        want += [list(nibs) + [cs & 0xF, cs >> 4]] * 2
    got = [f["nibs"] for f in frames]
    assert len(frames) == len(want), "%d Oregon frames decoded for %d messages sent twice: %s" % (
        len(frames), len(msgs), ["".join("%x" % v if v is not None else "?" for v in g) for g in got])
    for i, (f, w) in enumerate(zip(frames, want)):
        tag = "copy %d of message %d" % (i % 2 + 1, i // 2)
        assert f["ver"] == "Oregon v2.1 Preamble" and f["sync"], "%s: read as %r" % (tag, f["ver"])
        assert f["nibs"] == w, "%s: sent %s, sigrok read %s" % (
            tag, "".join("%x" % v for v in w), "".join("%x" % v if v is not None else "?" for v in f["nibs"]))
        sid = "".join("%X" % v for v in w[:4])
        if sid in CHECKED:
            assert any(t.startswith("Checksum OK") for t in f["l2"]), "%s: %s" % (tag, f["l2"])


def judge_recording(vcd, msgs):
    frames, problems = decoded(vcd)
    assert not problems, ["%s %s %.0f us: %s" % (a.pd, a.row, a.start / 1e3, a.text) for a in problems[:8]]
    compare(frames, msgs)


# ---------------------------------------------------------------- timing

def split_copies(edges, clk):
    """The edges after cycle 0 in groups: a group ends at an off time longer
    than 4 half-bits (inside a copy no pulse is longer than 2)."""
    h = clk / HALF_HZ
    e = [x for x in edges if x[0] > 0]
    groups = []
    for x in e:
        if groups and not (groups[-1][-1][1] == 0 and x[0] - groups[-1][-1][0] > 4 * h):
            groups[-1].append(x)
        else:
            groups.append([x])
    return groups


def check_timing(edges, msgs, clk, out=None, out_at=None):
    """What the decoder does not check (TASK.md): the line is low from reset,
    every copy has exactly the model's pulses (16-bit preamble, doubled bits,
    polarity) and each pulse is 1 or 2 half-bits of 1/2048 s within 0.5 %
    (plus 2 cycles), each message is sent twice with 10.0 to 12.5 ms of off
    between the copies and at least 10.0 ms before the next message, and the
    checksum reaches the outbox after the second copy's last edge."""
    h = clk / HALF_HZ
    ms = clk / 1000.0
    assert edges and edges[0] == (0, 0), "the line must be low (off) from reset: %s" % edges[:2]
    copies = split_copies(edges, clk)
    assert len(copies) == 2 * len(msgs), "%d bursts on uo5 for %d messages sent twice" % (len(copies), len(msgs))
    for i, cp in enumerate(copies):
        nibs = msgs[i // 2][0]
        tag = "copy %d of message %d" % (i % 2 + 1, i // 2)
        want = model_pulses(nibs)
        got = [(v, c1 - c0) for (c0, v), (c1, _) in zip(cp, cp[1:])]
        assert cp[-1][1] == 0, "%s: the line is left on after it" % tag
        assert len(got) == len(want), "%s: %d pulses, the frame has %d" % (tag, len(got), len(want))
        for k, ((v, n), (gv, gl)) in enumerate(zip(want, got)):
            assert gv == v, "%s: pulse %d is %s, should be %s" % (tag, k, "on" if gv else "off", "on" if v else "off")
            assert abs(gl - n * h) <= RATE_TOL * n * h + 2, (
                "%s: pulse %d lasts %d cycles, should be %d half-bit(s) of %.1f cycles (+-0.5%%)" % (tag, k, gl, n, h))
        if i:
            off = cp[0][0] - copies[i - 1][-1][0]
            if i % 2:
                assert COPY_GAP_MS[0] * ms <= off <= COPY_GAP_MS[1] * ms, (
                    "%s: %.2f ms off after the first copy, should be %s ms" % (tag, off / ms, COPY_GAP_MS))
            else:
                assert off >= MSG_GAP_MS * ms, "%s: only %.2f ms off before it" % (tag, off / ms)
    if out is not None:
        assert list(out) == [checksum(n) for n, _ in msgs], "outbox %s, checksums %s" % (
            list(out), [checksum(n) for n, _ in msgs])
        for k, c in enumerate(out_at):
            assert c >= copies[2 * k + 1][-1][0], "checksum of message %d pushed at cycle %d, before its second copy ended" % (k, c)


# ---------------------------------------------------------------- running

def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("the firmware %s does not exist yet (set KEYER_FW_DIR to a hand-in)" % p)
    return p


def frame_cycles(msgs, clk):
    halves = sum(2 * len(copy_halves(n)) + 2 * 26 for n, _ in msgs)
    return int(halves * clk / HALF_HZ)


def run(clk, msgs, path=None):
    rig = pj.Rig(fw_file(path), clk)
    for nibs, fill in msgs:
        rig.send(host_bytes(nibs, fill))
    rig.run(until=lambda r: len(r.out[0]) >= len(msgs),
            limit=int(frame_cycles(msgs, clk) * 1.25) + len(msgs) * 20 * pj.HOST_GAP)
    rig.run(cycles=int(0.012 * clk))    # 12 ms of quiet: the ook decoder closes a frame after 5 bit times
    return rig


@functools.lru_cache(maxsize=None)
def run_fw(clk):
    msgs = messages() if clk == CLK else [RTL_MSG]
    return run(clk, msgs), msgs


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ook_oregon_fits(clk_hz):
    path = fw_file()
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), ".equ CLK_HZ, 60000000 missing"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(pj.__file__)), "keyerasm.py"),
           path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for rep in (report, p.stdout + p.stderr):
        bad = [ln for ln in rep.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [CLK, pj.CLOCKS[0]])
def test_ook_oregon_decodes(clk_hz, tmp_path):
    """All six messages at 1 MHz; one message at 60 MHz (about 19M cycles)."""
    rig, msgs = run_fw(clk_hz)
    judge_recording(rig.vcd(tmp_path / "tx.vcd", {"tx": TX}), msgs)


@pytest.mark.parametrize("clk_hz", [CLK, pj.CLOCKS[0]])
def test_ook_oregon_timing(clk_hz):
    rig, msgs = run_fw(clk_hz)
    check_timing(rig.edges(TX), msgs, clk_hz, rig.out[0], rig.out_at[0])
    assert rig.level(TX) == 0


def broken_edges(edges, msgs, clk):
    """Invert the four half-bits of one data bit (nibble 9, bit 1) of the
    first copy: a valid Manchester stream with one bit flipped."""
    cp = split_copies(edges, clk)[0]
    pulses = model_pulses(msgs[0][0])
    h = (cp[-1][0] - cp[0][0]) / float(sum(n for _, n in pulses))
    start = cp[0][0] - h                       # the first cell starts one half-bit before the first edge
    k = 4 * (PREAMBLE + 4 + 9 * 4 + 1)
    return pj.invert(edges, int(round(start + k * h)), int(round(start + (k + 4) * h)))


@pj.need_sigrok()
def test_ook_oregon_broken(tmp_path):
    rig, msgs = run_fw(CLK)
    e = rig.edges(TX)
    vcd = rig.vcd(tmp_path / "b.vcd", {"tx": TX}, edges={"tx": broken_edges(e, msgs, CLK)})
    with pytest.raises(AssertionError):
        judge_recording(vcd, msgs)


@pj.need_sigrok()
def test_ook_oregon_selfcheck_model(tmp_path):
    msgs = messages()
    edges, t_end = model_edges(msgs, CLK)
    judge_recording(pj.write_vcd(tmp_path / "m.vcd", CLK, {"tx": edges}, t_end), msgs)
    ends = [cp[-1][0] for cp in split_copies(edges, CLK)][1::2]
    check_timing(edges, msgs, CLK, [checksum(n) for n, _ in msgs], ends)
    with pytest.raises(AssertionError):             # a checksum pushed before its second copy ended
        check_timing(edges, msgs, CLK, [checksum(n) for n, _ in msgs], [c - 1 for c in ends])
    broken = broken_edges(edges, msgs, CLK)
    with pytest.raises(AssertionError):
        judge_recording(pj.write_vcd(tmp_path / "mb.vcd", CLK, {"tx": broken}, t_end), msgs)
    with pytest.raises(AssertionError):
        check_timing(broken, msgs, CLK)
    # what only the timing check sees: sigrok accepts a 12-bit preamble and a 5 ms gap
    short, t_short = model_edges(msgs[:2], CLK, pre=12)
    judge_recording(pj.write_vcd(tmp_path / "ms.vcd", CLK, {"tx": short}, t_short), msgs[:2])
    with pytest.raises(AssertionError):
        check_timing(short, msgs[:2], CLK)
    close, t_close = model_edges(msgs[:2], CLK, gap=10)
    judge_recording(pj.write_vcd(tmp_path / "mc.vcd", CLK, {"tx": close}, t_close), msgs[:2])
    with pytest.raises(AssertionError):
        check_timing(close, msgs[:2], CLK)
    # at the RTL clock and at 60 MHz the model decodes too
    for clk in (RTL_CLK_HZ, pj.CLOCKS[0]):
        e, t = model_edges([RTL_MSG], clk)
        judge_recording(pj.write_vcd(tmp_path / ("m%d.vcd" % clk), clk, {"tx": e}, t), [RTL_MSG])
        check_timing(e, [RTL_MSG], clk)


@pj.need_sigrok()
def test_ook_oregon_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()[:2]
    rig = run(CLK, msgs, str(null))
    with pytest.raises(AssertionError):
        judge_recording(rig.vcd(tmp_path / "n.vcd", {"tx": TX}), msgs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one THN132N
    message (EC40, 7 inbox bytes), sent twice."""
    clk = int(clk_hz)
    nibs, fill = RTL_MSG
    msgs = [RTL_MSG]
    # Two copies, the gap between them, 8 ms of quiet after, and 12,000
    # cycles for the firmware to take the message from the inbox before the
    # first copy: TASK.md sets no start deadline, so the run must not impose
    # one (FB-011; the first budget, + 400 cycles, ended one hand-in's second
    # copy 339 cycles early at 250 kHz).
    cycles = int((2 * len(copy_halves(nibs)) + 26) * clk / HALF_HZ + 0.008 * clk) + 12_000

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            judge_recording(rig.vcd(os.path.join(d, "rtl.vcd"), {"tx": TX}), msgs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(nibs, fill), models=[],
                cycles=cycles, pins={"tx": TX}, check=check)


@pj.need_sigrok()
def test_ook_oregon_rtl_case():
    """rtl_case(RTL_CLK_HZ) on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 100_000
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
