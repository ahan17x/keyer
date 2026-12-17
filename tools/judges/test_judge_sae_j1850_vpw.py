"""Judge for catalogue protocol 42, `sae_j1850_vpw`: SAE J1850 VPW at
10.4 kbit/s (1x), Keyer as a transmitting node (TASK.md, facts.md).

The firmware takes messages from thread 0's inbox (a length byte n, 4 to 11,
then n bytes), sends each as one J1850 VPW frame on uo5 (SOF, the n bytes,
the CRC-8 it computes, then the bus passive), and pushes the CRC byte to its
outbox. sigrok's `sae_j1850_vpw` decoder (no options) reads the frames back.

What the decoder does not check, and this judge does (facts K42.1 to K42.8):
symbol widths within the transmitter's +-2 us (the decoder accepts 24 to 96
and 97 to 169 us), the SOF within 198 to 202 us (decoder: 164 to 244), the
inter-frame separation of 300 us (decoder: 240), the first SOF at least an
IFS after reset (reset is not an edge: the line is passive from cycle 0, so
the judge counts the idle time from cycle 0), and the CRC-8 (the decoder
shows the last byte as `csum` and does not verify it).
"""

import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sae_j1850_vpw.s"
PIN = 21                   # uo5, bench DIO 6 (F-007)
PINS = {"data": PIN}
STACK = ["sae_j1850_vpw:data=data"]
RTL_CLK_HZ = 4_000_000     # F-005: the RTL run; the wire timing stays real

SHORT_US, LONG_US, SOF_US = 64, 128, 200      # K42.1, K42.2
EOF_US, IFS_US = 280, 300                     # K42.3, K42.4
TOL_US = 2                                    # K42.5 (transmitter, Table 4-1)
BENCH_TOL_US = 1                              # the AD3 samples at 1 MS/s
FRAME_END_US = LONG_US + TOL_US               # a longer passive ends the data
LEAD_MAX_US = 1000         # TASK.md: each SOF within 1 ms of the IFS's start
TAIL_US = 400              # the judge records this long after the last frame
MIN_LEN, MAX_LEN = 4, 11   # bytes before the CRC (K42.7 and the decoder)


def crc8(data):
    """SAE J1850 CRC-8 (K42.8): x^8+x^4+x^3+x^2+1, register all ones, the
    one's complement sent."""
    c = 0xFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c ^ 0xFF


def frame(msg):
    return list(msg) + [crc8(msg)]


def messages():
    """The SAE test pattern 00 FF 55 11 (K42.8), then random messages of 4 to
    11 bytes, one of 11. The fourth byte is never 0x01: the decoder raises a
    Python exception on mode 1 frames (K42.11)."""
    rng = random.Random(42)
    out = [bytes([0x00, 0xFF, 0x55, 0x11])]
    for n in [MAX_LEN] + [rng.randrange(MIN_LEN, MAX_LEN + 1) for _ in range(4)]:
        b = [rng.randrange(256) for _ in range(n)]
        while b[3] == 0x01:
            b[3] = rng.randrange(256)
        out.append(bytes(b))
    return out


def host_bytes(msgs):
    out = []
    for m in msgs:
        out += [len(m)] + list(m)
    return out


def frame_us(msg, tol=TOL_US):
    """The longest a frame may last, SOF to the last edge."""
    t = SOF_US + tol
    lvl = 0
    for b in frame(msg):
        for i in range(7, -1, -1):
            bit = (b >> i) & 1
            t += ((LONG_US if bit else SHORT_US) if lvl == 0 else (SHORT_US if bit else LONG_US)) + tol
            lvl ^= 1
    return t


def budget_cycles(msgs, clk_hz):
    us = sum(LEAD_MAX_US + frame_us(m) for m in msgs) + TAIL_US
    return int(us * clk_hz / 1e6) + len(host_bytes(msgs)) * pj.HOST_GAP


def model_edges(msgs, clk_hz, lead=IFS_US, gap=IFS_US, short=SHORT_US, long_=LONG_US,
                sof=SOF_US, tail=TAIL_US):
    """The judge's own waveform: passive low from reset, `lead` us to the first
    SOF, `gap` us of passive between frames. Returns (edges, t_end)."""
    cyc = lambda t: int(round(t * clk_hz / 1e6))
    t = lead
    edges = [(0, 0)]
    for m in msgs:
        edges.append((cyc(t), 1))
        t += sof
        lvl = 0
        for b in frame(m):
            for i in range(7, -1, -1):
                bit = (b >> i) & 1
                edges.append((cyc(t), lvl))
                t += (long_ if bit else short) if lvl == 0 else (short if bit else long_)
                lvl ^= 1
        edges.append((cyc(t), 0))
        t += gap
    return edges, cyc(t - gap + tail)


# ---------------------------------------------------------------- checks

def parse(edges, clk_hz, t_end=None, tol_us=TOL_US, strict=True):
    """The judge's own reading of the line, with the source's tolerances.
    Returns (frames, problems). strict: the line was recorded from reset
    (cycle 0 is the start of the idle time, K42.4) and each SOF comes within
    LEAD_MAX_US of the start of the IFS; t_end must then be given so the
    passive time after the last frame is measured too."""
    us = lambda c: c * 1e6 / clk_hz
    frames, probs = [], []
    pul = pj.pulses(edges, t_end)
    idle_since = 0 if strict else None
    state, bits, start = "idle", [], None

    def close(c, why):
        if len(bits) % 8 or not bits:
            probs.append("frame at %.1f us: %d bits, not whole bytes (%s)" % (us(start), len(bits), why))
        frames.append([int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) // 8 * 8, 8)])

    for c0, n, lv in pul:
        w = us(n)
        if state == "skip":
            if lv == 0 and w >= EOF_US - tol_us:
                state, idle_since = "idle", c0
            continue
        if state == "idle":
            if lv == 0:
                if idle_since is None:
                    idle_since = c0
                continue
            if idle_since is not None:
                g = us(c0 - idle_since)
                if g < IFS_US - tol_us:
                    probs.append("SOF at %.1f us: only %.1f us passive before it (IFS %d us, K42.4)"
                                 % (us(c0), g, IFS_US))
                if strict and g > LEAD_MAX_US:
                    probs.append("SOF at %.1f us: %.1f us after the start of the IFS (at most %d)"
                                 % (us(c0), g, LEAD_MAX_US))
            if abs(w - SOF_US) > tol_us:
                probs.append("SOF at %.1f us is %.1f us (%d +- %d, K42.5)" % (us(c0), w, SOF_US, tol_us))
                state = "skip"
                continue
            state, bits, start = "frame", [], c0
            continue
        # in a frame
        if lv == 0 and w > FRAME_END_US:
            close(c0, "end of data")
            if w < EOF_US - tol_us and (t_end is None or c0 + n < t_end):
                probs.append("frame at %.1f us: passive %.1f us before the next SOF" % (us(start), w))
            state, idle_since = "idle", c0
            continue
        if abs(w - SHORT_US) <= tol_us:
            bits.append(0 if lv == 0 else 1)
        elif abs(w - LONG_US) <= tol_us:
            bits.append(1 if lv == 0 else 0)
        else:
            probs.append("%s symbol at %.1f us is %.1f us (%d or %d +- %d, K42.1)"
                         % ("active" if lv else "passive", us(c0), w, SHORT_US, LONG_US, tol_us))
            state = "skip"
    if state == "frame":
        if edges and edges[-1][1] == 0 and t_end is None:
            close(edges[-1][0], "end of recording")
        else:
            probs.append("frame at %.1f us not ended (the line is %s at the end)"
                         % (us(start), "active" if edges[-1][1] else "passive too briefly"))
    if strict and t_end is not None and edges and edges[-1][1] == 0 and len(edges) > 1:
        if us(t_end - edges[-1][0]) < EOF_US - tol_us:
            probs.append("the recording ends %.1f us after the last edge" % us(t_end - edges[-1][0]))
    if edges and edges[-1][1] == 1 and t_end is not None:
        probs.append("the line is left active at the end")
    return frames, probs


def decoded(vcd):
    """(frames, problems) as sigrok reads them: the bytes of each frame
    between a SOF and an EOF annotation, the CRC included, and every warning
    annotation or unterminated frame."""
    anns = pj.decode(vcd, STACK)
    frames, cur, probs = [], None, []
    for a in anns:
        if a.row == "Warnings":
            probs.append(a)
        elif a.row == "Bits" and "SOF" in a.text:
            if cur is not None:
                probs.append(("SOF before EOF", a))
            cur = []
        elif a.row == "Bits" and a.text in ("EOF", "IFS"):
            if cur is None:
                probs.append(("EOF without SOF", a))
            else:
                frames.append(cur)
            cur = None
        elif a.row == "Bytes" and len(a.text) == 2:
            if cur is None:
                probs.append(("byte outside a frame", a))
            else:
                cur.append(int(a.text, 16))
    if cur is not None:
        probs.append(("frame without EOF", cur))
    return frames, probs


def report_timing(path, clk_hz=None):
    """keyerasm --check-timing at a clock (None: no -D, the file's own
    CLK_HZ): (passed, text)."""
    if clk_hz is not None:
        return pj.check_timing(path, clk_hz)
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


BAD_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


# ---------------------------------------------------------------- running

def fw_file():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware for protocol 42 has not been written" % path)
    return path


_RUNS = {}


def run_fw(clk_hz, path=None):
    key = (clk_hz, path)
    if key in _RUNS:
        return _RUNS[key]
    msgs = messages()
    rig = pj.Rig(path or fw_file(), clk_hz)
    rig.send(host_bytes(msgs))
    rig.run(cycles=budget_cycles(msgs, clk_hz))
    _RUNS[key] = (rig, msgs)
    return rig, msgs


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS) + [RTL_CLK_HZ])
def test_sae_j1850_vpw_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256, "%d words" % words
    ok, report = report_timing(path, clk_hz)
    assert ok, report
    assert not BAD_LINE.search(report), "LATE, UNBOUNDED or LIMIT (waived or not):\n" + report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sae_j1850_vpw_decodes(clk_hz, tmp_path):
    rig, msgs = run_fw(clk_hz)
    want = [frame(m) for m in msgs]
    got, probs = decoded(rig.vcd(tmp_path / "vpw.vcd", PINS))
    assert not probs, probs[:5]
    assert got == want, "sent %s, sigrok read %s" % ([bytes(f).hex() for f in want], [bytes(f).hex() for f in got])
    crcs = [crc8(m) for m in msgs]
    assert rig.out[0] == crcs, "outbox %s, the CRCs sent were %s" % (bytes(rig.out[0]).hex(), bytes(crcs).hex())


def test_sae_j1850_vpw_timing():
    """At 60 MHz, on the edges in cycles: every symbol within +-2 us of 64,
    128 or 200 us, 300 us passive before each SOF (counted from reset for the
    first), the frames' bits equal to the messages with their CRC."""
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    frames, probs = parse(rig.edges(PIN), clk, rig.cycle)
    assert not probs, probs[:5]
    assert frames == [frame(m) for m in msgs], [bytes(f).hex() for f in frames]


@pj.need_sigrok()
def test_sae_j1850_vpw_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    e = rig.edges(PIN)
    want = [frame(m) for m in msgs]
    k = next(i for i, (c, v) in enumerate(e) if v == 1 and c > 0) + 10   # a bit of the second byte
    assert k + 1 < len(e), "too few edges on uo5"
    broken = pj.invert(e, e[k][0], e[k + 1][0])
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"data": broken}))
    assert got != want


@pj.need_sigrok()
@pytest.mark.parametrize("var", [dict(), dict(short=62, long_=126, sof=198, gap=298, lead=298),
                                 dict(short=66, long_=130, sof=202, gap=LEAD_MAX_US, lead=LEAD_MAX_US)],
                         ids=["nominal", "fast", "slow"])
def test_sae_j1850_vpw_selfcheck_model(var, tmp_path):
    """The judge's own waveform at nominal timing and at the tolerances given
    to the writer passes sigrok and the timing check; broken copies fail."""
    clk = pj.CLOCKS[0]
    msgs = messages()
    want = [frame(m) for m in msgs]
    edges, t_end = model_edges(msgs, clk, **var)
    got, probs = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end))
    assert got == want and not probs, (got, probs[:5])
    frames, probs = parse(edges, clk, t_end)
    assert frames == want and not probs, probs[:5]
    k = 10
    broken = pj.invert(edges, edges[k][0], edges[k + 1][0])
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end))
    assert got != want
    late = list(edges)
    late[k] = (late[k][0] + int(3.5e-6 * clk), late[k][1])
    frames, probs = parse(late, clk, t_end)
    assert probs, "an edge 3.5 us late passed the timing check"
    early, t2 = model_edges(msgs, clk, lead=250)
    _, probs = parse(early, clk, t2)
    assert probs, "a first SOF 250 us after reset passed the timing check"


@pj.need_sigrok()
def test_sae_j1850_vpw_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    msgs = messages()
    rig = pj.Rig(str(null), clk)
    rig.send(host_bytes(msgs))
    rig.run(cycles=budget_cycles(msgs[:1], clk))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != [frame(m) for m in msgs]
    frames, _ = parse(rig.edges(PIN), clk, rig.cycle)
    assert frames != [frame(m) for m in msgs]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one frame.
    No line model: the decoder reads one line, which Keyer drives."""
    clk = clk_hz
    msg = bytes([0x68, 0x6A, 0xF1, 0x09, 0x02])
    want = [frame(msg)]

    def check(rig):
        # reads rig.edges, rig.vcd, rig.clk_hz only: also runs on an AD3 recording
        frames, probs = parse(rig.edges(PIN), rig.clk_hz, None, TOL_US + BENCH_TOL_US, strict=False)
        assert not probs, probs[:5]
        assert frames == want, "sent %s, the line carries %s" % (bytes(want[0]).hex(), [bytes(f).hex() for f in frames])
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, probs = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not probs, probs[:5]
        assert got == want, "sent %s, sigrok read %s" % (bytes(want[0]).hex(), [bytes(f).hex() for f in got])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg), models=[],
                cycles=int((LEAD_MAX_US + frame_us(msg) + TAIL_US) * clk / 1e6), pins=dict(PINS),
                check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_sae_j1850_vpw_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (RTL_CLK_HZ) and the bench's clock."""
    case = rtl_case(clk_hz)
    fw_file()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
