"""Judge of catalogue protocol 33, `rc_encode`: Keyer as a PT2262-style
remote-control encoder (TASK.md, facts K33.n in facts.md).

The firmware takes 3 bytes from thread 0's inbox (12 trits, 2 bits each,
A0 first, 0 = '0', 1 = '1', 2 = 'f') and sends one Code Frame on uo5:
four Code Words, each 12 AD bits and a Sync bit, with alpha = 100 us (an
oscillator of 10 kHz). sigrok's `rc_encode` (linecoding SC52x2/HX22x2) must
read every word with no 'U' bit; the timing the decoder does not check
(alpha itself, polarity, the sync length, four words a frame) is measured
on the edges.

Clocks: the decode runs at 60 and 50 MHz with one frame (about 20 s of
simulation each), and at JUDGE_CLK_HZ = 1 MHz with four frames (F-005: the
firmware derives alpha from CLK_HZ, so the wire timing stays real). The RTL
run uses RTL_CLK_HZ = 200 kHz (alpha = 20 cycles).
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

FW = "rc_encode.s"
DOUT = 21                      # uo5, the PT2262's DOUT (bench set, F-007)
ALPHA_NS = 100_000             # alpha = 1 / 10 kHz (K33.6, K33.7)
JUDGE_CLK_HZ = 1_000_000       # the four-frame run (2a: a frame is 205 ms)
RTL_CLK_HZ = 200_000           # nightly RTL run: one frame in about 42,000 cycles
WORDS_PER_FRAME = 4            # K33.4
TOL_FRAC = 0.03                # each pulse within 3 % of its length ...
TOL_NS = 2000                  # ... plus 2 us (bench sampling at 1 MS/s)
STACK = ["rc_encode:data=dout:linecoding=SC52x2/HX22x2:remote=none"]

# K33.1: (high, low, high, low) in alpha for each trit; K33.2: the sync bit
PATTERN = {"0": (4, 12, 4, 12), "1": (12, 4, 12, 4), "f": (4, 12, 12, 4)}
SYNC_HIGH, SYNC_LOW = 4, 124
WORD_ALPHA = 12 * 32 + 128     # 512 alpha a word
FRAME_ALPHA = WORDS_PER_FRAME * WORD_ALPHA
TAIL_ALPHA = 48                # recorded after the last frame (decoder: 32)
GAP_MAX_EXTRA = 32             # between frames the sync low may grow by one bit


def alpha(clk_hz):
    """alpha in core cycles (exact at 60 MHz, 50 MHz, 1 MHz and 200 kHz)."""
    return clk_hz * ALPHA_NS / 1e9


def ms(clk_hz, n=1.0):
    return int(round(clk_hz * n / 1000))


def messages(n=4, seed=33):
    """Random 12-trit codes; each has all three trit values."""
    rng = random.Random(seed)
    out = []
    while len(out) < n:
        w = "".join(rng.choice("01f") for _ in range(12))
        if set(w) == set("01f"):
            out.append(w)
    return out


def pack(word):
    """The 3 inbox bytes of a code: A0 in bits 7:6 of the first byte."""
    v = 0
    for ch in word:
        v = (v << 2) | "01f".index(ch)
    return bytes([(v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


def expected(msgs):
    return [w for w in msgs for _ in range(WORDS_PER_FRAME)]


def model_edges(msgs, clk_hz, lead=10, stretch=None, gap=0):
    """The judge's own waveform: one frame per code, idle low. `stretch`
    (i, n) -> multiplier changes the length of the pulse with index i and
    nominal length n alpha (a limit test); `gap` adds alpha to the sync low
    between frames."""
    a = alpha(clk_hz)
    lens = []
    for fi, w in enumerate(msgs):
        for wi in range(WORDS_PER_FRAME):
            for ch in w:
                lens += list(PATTERN[ch])
            last = fi == len(msgs) - 1 and wi == WORDS_PER_FRAME - 1
            lens += [SYNC_HIGH, SYNC_LOW + (gap if wi == WORDS_PER_FRAME - 1 and not last else 0)]
    t = lead * a
    edges = [(0, 0)]
    lv = 0
    for i, n in enumerate(lens):
        lv ^= 1
        edges.append((int(round(t)), lv))
        t += n * a * (stretch(i, n) if stretch else 1)
    return edges, int(round(t + TAIL_ALPHA * a))


def decoded(vcd):
    """(words, problems): the codes sigrok's rc_encode reads (one string of
    trits per Sync annotation; a word cut short is returned too) and every
    bit it could not read ('U')."""
    anns = pj.decode(vcd, STACK)
    words, cur, problems = [], "", []
    for a in anns:
        if a.row != "Bits":
            continue
        if a.text == "Sync":
            words.append(cur)
            cur = ""
        elif a.text in ("0", "1", "f"):
            cur += a.text
        else:
            problems.append(a)
            cur += "?"
    if cur:
        words.append(cur)
    return words, problems


def timing_problems(edges, clk_hz, msgs, start_by=None, t_end=None):
    """What the decoder does not check, on a recording of DOUT: the line
    is low before the first edge, every pulse has its nominal length
    (K33.1, K33.2) within TOL, the sync low is 124 alpha inside a frame and
    124 to 156 alpha between frames, four words a frame, nothing after the
    last frame. The time before the first edge is not measured (reset is
    not an edge); only `start_by` bounds it when given."""
    a = alpha(clk_hz)
    out = []
    if not edges or edges[0][1] != 0:
        return ["DOUT is not low at the start of the recording (K33.5: idle is low)"]
    if len(edges) < 2:
        return ["DOUT never changes"]
    if start_by is not None and edges[1][0] > start_by:
        out.append("the first edge comes at cycle %d, later than %d (1 ms after the code arrived)"
                   % (edges[1][0], start_by))
    p = pj.pulses(edges[1:], t_end)     # from the first edge on
    want = []
    for fi, w in enumerate(msgs):
        for wi in range(WORDS_PER_FRAME):
            for bi, ch in enumerate(w):
                for k, n in enumerate(PATTERN[ch]):
                    want.append((n, n, 1 - k % 2, "frame %d word %d bit A%d pulse %d" % (fi, wi, bi, k)))
            want.append((SYNC_HIGH, SYNC_HIGH, 1, "frame %d word %d sync high" % (fi, wi)))
            if fi == len(msgs) - 1 and wi == WORDS_PER_FRAME - 1:
                want.append((None, None, 0, "the low after the last frame"))
            elif wi == WORDS_PER_FRAME - 1:
                want.append((SYNC_LOW, SYNC_LOW + GAP_MAX_EXTRA, 0, "frame %d word %d sync low (between frames)" % (fi, wi)))
            else:
                want.append((SYNC_LOW, SYNC_LOW, 0, "frame %d word %d sync low" % (fi, wi)))
    for i, (lo, hi, lv, what) in enumerate(want):
        if i >= len(p):
            if lo is None:          # the final low runs past the recording
                break
            out.append("the recording ends at %s (%d of %d pulses)" % (what, len(p), len(want)))
            break
        c, n, v = p[i]
        if v != lv:
            out.append("%s at cycle %d is %s, should be %s" % (what, c, "high" if v else "low", "high" if lv else "low"))
            break
        if lo is None:
            continue
        tol_lo = TOL_FRAC * lo * a + TOL_NS * clk_hz / 1e9
        tol_hi = TOL_FRAC * hi * a + TOL_NS * clk_hz / 1e9
        if not (lo * a - tol_lo <= n <= hi * a + tol_hi):
            rng = "%d" % lo if lo == hi else "%d to %d" % (lo, hi)
            out.append("%s at cycle %d lasts %d cycles = %.2f alpha, should be %s alpha (+-%.0f cycles)"
                       % (what, c, n, n / a, rng, tol_lo))
        if len(out) >= 8:
            break
    if len(p) > len(want) and not out:
        out.append("%d edges after the last frame, from cycle %d" % (len(p) - len(want), p[len(want)][0]))
    return out


# ---------------------------------------------------------------- runs

def need_fw(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware is not written yet (KEYER_FW_DIR=%s)"
                    % (path, os.environ.get("KEYER_FW_DIR", "")), pytrace=False)
    return path


def run_cycles(clk_hz, n):
    a = alpha(clk_hz)
    return int(3 * n * pj.HOST_GAP + ms(clk_hz) + n * FRAME_ALPHA * a + TAIL_ALPHA * a)


_RUNS = {}


def run_fw(clk_hz, n, path=None):
    """The firmware on the golden model with the first n codes; one run
    per (path, clock, n) is shared by the tests."""
    path = need_fw(path)
    key = (path, clk_hz, n)
    if key not in _RUNS:
        msgs = messages()[:n]
        rig = pj.Rig(path, clk_hz)
        for w in msgs:
            rig.send(pack(w))
        rig.run(cycles=run_cycles(clk_hz, n))
        _RUNS[key] = (rig, msgs)
    return _RUNS[key]


RUNS = [(60_000_000, 1), (50_000_000, 1), (JUDGE_CLK_HZ, 4)]
NO_FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def check_timing_plain(path):
    """keyerasm --check-timing with no -D (the file's own CLK_HZ)."""
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS))
def test_rc_encode_fits(clk_hz):
    """At most 256 words; --check-timing with no -D and at 60 and 50 MHz
    passes and prints no LATE, UNBOUNDED or LIMIT line, waived or not."""
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256, "%d words" % words
    ok, report = check_timing_plain(path) if clk_hz is None else pj.check_timing(path, clk_hz)
    assert ok, report
    bad = NO_FAULT_LINE.findall(report)
    assert not bad, "the timing report has %s lines (waived or not):\n%s" % (sorted(set(bad)), report)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,n", RUNS)
def test_rc_encode_decodes(clk_hz, n, tmp_path):
    rig, msgs = run_fw(clk_hz, n)
    got, problems = decoded(rig.vcd(tmp_path / "dout.vcd", {"dout": DOUT}))
    assert not problems, "sigrok read %d bits it could not decode ('U'): %s" % (len(problems), problems[:5])
    assert got == expected(msgs), "sent %s, sigrok read %s" % (expected(msgs), got)


@pytest.mark.parametrize("clk_hz,n", [RUNS[0], RUNS[2]])
def test_rc_encode_timing(clk_hz, n):
    rig, msgs = run_fw(clk_hz, n)
    bad = timing_problems(rig.edges(DOUT), clk_hz, msgs, start_by=2 * pj.HOST_GAP + ms(clk_hz),
                          t_end=rig.cycle)
    assert not bad, "\n".join(bad)


def broken_copy(edges, clk_hz):
    """DOUT inverted over the first 16 alpha of the first word (A0's first
    pulse cycle)."""
    c0 = next(c for c, v in edges if v == 1)
    return pj.invert(edges, c0, c0 + int(round(16 * alpha(clk_hz))))


@pj.need_sigrok()
def test_rc_encode_broken(tmp_path):
    rig, msgs = run_fw(JUDGE_CLK_HZ, 4)
    b = broken_copy(rig.edges(DOUT), JUDGE_CLK_HZ)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"dout": DOUT}, edges={"dout": b}))
    assert got != expected(msgs)


@pj.need_sigrok()
def test_rc_encode_selfcheck_model(tmp_path):
    clk = JUDGE_CLK_HZ
    msgs = messages()
    a = alpha(clk)

    def judge(name, **kw):
        edges, t_end = model_edges(msgs, clk, **kw)
        got, problems = decoded(pj.write_vcd(tmp_path / (name + ".vcd"), clk, {"dout": edges}, t_end))
        return edges, got, problems, timing_problems(edges, clk, msgs, t_end=t_end)

    edges, got, problems, bad = judge("m")
    assert got == expected(msgs) and not problems and not bad, (got, problems, bad)

    # at the limits given to the writer: every pulse off by the whole
    # tolerance, the short ones long and the long ones short (the worst
    # case for the decoder's ratios), and the most a frame gap may grow
    def worst(i, n):
        f = TOL_FRAC + TOL_NS / ALPHA_NS / n
        return 1 + f * 0.98 if n <= 4 else 1 - f * 0.98
    _, got, problems, bad = judge("lim", stretch=worst, gap=GAP_MAX_EXTRA - 1)
    assert got == expected(msgs) and not problems and not bad, (got, problems, bad)

    # just past the tolerance: still decoded, but the timing check fails
    _, got, problems, bad = judge("past", stretch=lambda i, n: 1.05 if n <= 4 else 1)
    assert got == expected(msgs) and bad
    # inverted polarity: the decoder only measures intervals and still reads
    # it; the timing check does not
    inv = [(c, 1 - v) for c, v in edges]
    got, _ = decoded(pj.write_vcd(tmp_path / "inv.vcd", clk, {"dout": inv}, edges[-1][0] + int(64 * a)))
    assert got == expected(msgs)
    assert timing_problems(inv, clk, msgs)
    # a broken copy does not decode to the codes
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"dout": broken_copy(edges, clk)},
                                  edges[-1][0] + int(64 * a)))
    assert got != expected(msgs)
    # a sync low of 32 alpha or less hides the next word from the decoder
    _, got, _, bad = judge("short", stretch=lambda i, n: 30 / 124 if n == SYNC_LOW else 1)
    assert got != expected(msgs) and bad


@pj.need_sigrok()
def test_rc_encode_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(JUDGE_CLK_HZ, 1, str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"dout": DOUT}))
    assert got != expected(msgs)
    assert timing_problems(rig.edges(DOUT), JUDGE_CLK_HZ, msgs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one code,
    one frame of four words."""
    clk = clk_hz
    msg = messages()[0]
    a = alpha(clk)

    def check(rig):
        edges = rig.edges(DOUT)
        bad = timing_problems(edges, rig.clk_hz, [msg])
        assert not bad, "\n".join(bad)
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dout": DOUT}))
        assert not problems, problems[:5]
        assert got == expected([msg]), "sent %s, sigrok read %s" % (expected([msg]), got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(pack(msg)), models=[],
                cycles=int(ms(clk) + (FRAME_ALPHA + TAIL_ALPHA) * a), pins={"dout": DOUT}, check=check)


@pj.need_sigrok()
def test_rc_encode_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
