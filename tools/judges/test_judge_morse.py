"""Judge for catalogue protocol 38, `morse` (International Morse code,
Recommendation ITU-R M.1677-1). Keyer is the keyer: the host gives text
and a speed in words per minute, the firmware keys one line (uo5, high =
key down) with the Recommendation's ratios: dash = 3 dots, 1 dot between
the elements of a character, 3 between characters, 7 between words.

Facts (facts.md): K38.1 to K38.5 the code and the ratios (ITU-R M.1677-1),
K38.6 the PARIS speed convention (unverified), K38.7 to K38.12 what sigrok's
decoder does (its source at the pinned commit).

Morse is slow (a word at 20 WPM is 3 s, 180 M cycles at 60 MHz), so the
messages are decoded at CLK_HZ 250 kHz and 100 kHz (F-005: the firmware
derives every delay from CLK_HZ, the wire timing stays real); one character
each is also run at 60 and 50 MHz. `_fits` checks 60 and 50 MHz.
"""

import functools
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "morse.s"
KEY = 21                   # uo5: high = key down (a mark)
DEFAULT_WPM = 20           # the speed from reset, before any speed byte
SLOW_CLK = 250_000         # the multi-word runs (F-005)
RTL_CLK_HZ = 50_000        # the RTL lockstep run (F-005)
FIRST_MARK_NS = 50e6       # the first mark starts within 50 ms of the run's start
TAIL_UNITS = 6             # recorded after the last mark: the decoder closes a word after 5
UNIT_TOL = 0.01            # each mark and space within 1 % of a unit of n units
RES_NS = 10_000            # VCD resolution: 10 us (0.05 % of the shortest unit)

# K38.1 to K38.3: Rec. ITU-R M.1677-1 Annex 1, 1.1.1 to 1.1.3 (the signs
# with an ASCII character; accented e, the procedure signals and x are not used)
CODE = {
    "a": ".-", "b": "-...", "c": "-.-.", "d": "-..", "e": ".", "f": "..-.",
    "g": "--.", "h": "....", "i": "..", "j": ".---", "k": "-.-", "l": ".-..",
    "m": "--", "n": "-.", "o": "---", "p": ".--.", "q": "--.-", "r": ".-.",
    "s": "...", "t": "-", "u": "..-", "v": "...-", "w": ".--", "x": "-..-",
    "y": "-.--", "z": "--..",
    "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....",
    "6": "-....", "7": "--...", "8": "---..", "9": "----.", "0": "-----",
    ".": ".-.-.-", ",": "--..--", ":": "---...", "?": "..--..", "'": ".----.",
    "-": "-....-", "/": "-..-.", "(": "-.--.", ")": "-.--.-", '"': ".-..-.",
    "=": "-...-", "+": ".-.-.", "@": ".--.-.",
}
# K38.10: how sigrok's decoder shows a character: letters in lower case,
# the apostrophe and the inverted commas as typographic signs
SHOWN = {"'": "’", '"': "“ ”"}
LETTERS = "abcdefghijklmnopqrstuvwxyz"
CHARSET = LETTERS + LETTERS.upper() + "0123456789" + ".,:?'-/()\"=+@"


def unit_ns(wpm):
    """K38.6 (PARIS, unverified): 50 units a word, so a unit is 1200/WPM ms."""
    return 1.2e9 / wpm


def shown(ch):
    return SHOWN.get(ch, ch.lower())


def plan(text):
    """[(level, units), ...] from the first mark to the end of the last:
    K38.4 (dash 3, dot 1) and K38.5 (gaps 1, 3, 7)."""
    out = []
    for w, word in enumerate(text.split(" ")):
        for c, ch in enumerate(word):
            if out:
                out.append((0, 7 if c == 0 else 3))
            for e, el in enumerate(CODE[ch.lower()]):
                if e:
                    out.append((0, 1))
                out.append((1, 3 if el == "-" else 1))
    return out


def stream(text, wpm=None):
    """The host bytes: a speed byte (0x80 + WPM) unless the default is used,
    then the text in ASCII."""
    return ([0x80 | wpm] if wpm else []) + list(text.encode("ascii"))


def words_of(seed, n, lo=1, hi=8):
    rng = random.Random(seed)
    return " ".join("".join(rng.choice(CHARSET) for _ in range(rng.randint(lo, hi))) for _ in range(n))


# the judged streams: (name, clk_hz, wpm or None for the default, text)
CASES = [
    ("default_20wpm", SLOW_CLK, None, words_of(38, 3)),
    ("5wpm", SLOW_CLK, 5, words_of(381, 1, 2, 3)),
    ("35wpm", SLOW_CLK, 35, words_of(382, 4)),
    ("60wpm_100k", 100_000, 60, words_of(383, 4)),
    ("all_signs", SLOW_CLK, 50, " ".join(CHARSET[i:i + 8] for i in range(26, len(CHARSET), 8))),
    ("60MHz", 60_000_000, 60, "e"),
    ("50MHz", 50_000_000, 60, "T"),
]


# ---------------------------------------------------------------- the model

def model_edges(text, wpm, clk_hz, lead_ns=1e6):
    """The judge's own waveform: low from 0, the plan from lead_ns, then
    TAIL_UNITS low. (edges, t_end) in cycles."""
    u = unit_ns(wpm)
    t = lead_ns
    edges = [(0, 0)]
    for level, n in plan(text):
        if level != edges[-1][1]:
            edges.append((int(round(t * clk_hz / 1e9)), level))
        t += n * u
    edges.append((int(round(t * clk_hz / 1e9)), 0))
    return edges, int(round((t + TAIL_UNITS * u) * clk_hz / 1e9))


# ---------------------------------------------------------------- checks

def decoded(vcd, wpm):
    """(letters, words, problems) as sigrok's `morse` reads the VCD, with
    timeunit set to the nominal unit. A problem is a Units annotation
    marked '!!' (K38.9: a mark or space that is not 1, 3 or 7 units)."""
    anns = pj.decode(vcd, ["morse:data=key:timeunit=%r" % (unit_ns(wpm) / 1e9)])
    problems = [a for a in anns if "!!" in a.text]
    return pj.texts(anns, "Letters"), pj.texts(anns, "Words"), problems


def expect(text):
    return [shown(ch) for ch in text if ch != " "], ["".join(shown(c) for c in w) for w in text.split(" ")]


def check_decode(vcd, wpm, text):
    letters, words, problems = decoded(vcd, wpm)
    want_l, want_w = expect(text)
    assert not problems, "sigrok's morse marked %d marks or spaces as no whole unit count: %s" % (
        len(problems), [(round(a.start / 1e6, 3), a.text) for a in problems[:5]])
    assert letters == want_l, "sent %r, sigrok read the characters %r" % (text, letters)
    assert words == want_w, "sent %r, sigrok read the words %r" % (text, words)


def timing_problems(edges, clk_hz, wpm, text):
    """What the decoder does not check (K38.4, K38.5, K38.6), on the edges
    of the key line: [(cycle, level), ...] from the start of the recording.
    Before the first rising edge the line is low; the first interval
    measured starts at that edge. Returns a list of problems (empty = pass)."""
    want = plan(text)
    out = []
    if not edges or edges[0][1] != 0:
        return ["the key line is high at the start of the recording (it must be low until the first mark)"]
    ch = edges[1:]
    if len(ch) != len(want) + 1:
        return ["%d edges on the key line after the start; the text needs %d (%d marks)" % (
            len(ch), len(want) + 1, (len(want) + 2) // 2)]
    if ch[-1][1] != 0:
        out.append("the key line ends high")
    total = ch[-1][0] - ch[0][0]
    u = total / sum(n for _, n in want)                      # cycles per unit
    u_ns = u * 1e9 / clk_hz
    nom = unit_ns(wpm)
    tol = max(0.5e6, 0.01 * nom)
    if abs(u_ns - nom) > tol:
        out.append("the unit is %.3f ms; %d WPM needs %.3f ms +- %.3f ms" % (u_ns / 1e6, wpm, nom / 1e6, tol / 1e6))
    for i, ((level, n), (c0, v0), (c1, _)) in enumerate(zip(want, ch, ch[1:])):
        if v0 != level:
            out.append("interval %d at %.3f ms: level %d, the text needs %d" % (i, c0 * 1e3 / clk_hz, v0, level))
            break
        if abs((c1 - c0) - n * u) > UNIT_TOL * u:
            out.append("%s %d at %.3f ms lasts %.3f units (%.3f ms); the text needs %d" % (
                "mark" if level else "space", i, c0 * 1e3 / clk_hz, (c1 - c0) / u,
                (c1 - c0) * 1e3 / clk_hz, n))
    return out


# ---------------------------------------------------------------- runs

def fw_file():
    """The firmware under judgement; a clear failure when it is missing."""
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: no firmware to judge (a hand-in is found through KEYER_FW_DIR)" % path,
                    pytrace=False)
    return path


@functools.lru_cache(maxsize=None)
def run_fw(name):
    """One case of CASES on the golden model (cached: the decode, timing and
    broken tests share the runs)."""
    _, clk, wpm, text = case(name)
    return _run(fw_file(), clk, wpm, text)


def _run(path, clk, wpm, text):
    """Run until the first mark (at most FIRST_MARK_NS), then for the
    plan's length plus TAIL_UNITS."""
    rig = pj.Rig(path, clk)
    rig.send(stream(text, wpm))
    rig.run(until=lambda r: r.level(KEY) == 1, limit=rig.cycles(FIRST_MARK_NS))
    u = unit_ns(wpm or DEFAULT_WPM)
    rig.run(cycles=rig.cycles((sum(n for _, n in plan(text)) + TAIL_UNITS) * u))
    return rig


def case(name):
    return next(c for c in CASES if c[0] == name)


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_morse_fits(clk_hz):
    path = fw_file()
    with open(path) as f:
        src = f.read()
    assert re.search(r"(?im)^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src), \
        "morse.s must say .equ CLK_HZ, 60000000 (the check with no -D runs at that clock)"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, "the repository's CI refuses these lines, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("name", [c[0] for c in CASES])
def test_morse_decodes(name, tmp_path):
    _, clk, wpm, text = case(name)
    rig = run_fw(name)
    vcd = rig.vcd(tmp_path / "key.vcd", {"key": KEY}, res_ns=RES_NS)
    check_decode(vcd, wpm or DEFAULT_WPM, text)


@pytest.mark.parametrize("name", [c[0] for c in CASES])
def test_morse_timing(name):
    """Every mark and space is 1, 3 or 7 units as the text needs, within 1 %
    of a unit; the unit is 1200/WPM ms within 0.5 ms or 1 %; the line is
    low from reset until the first mark, which starts within 50 ms of the
    run's start, and low after the last."""
    _, clk, wpm, text = case(name)
    rig = run_fw(name)
    e = rig.edges(KEY)
    probs = timing_problems(e, clk, wpm or DEFAULT_WPM, text)
    if len(e) > 1:
        first = rig.ns(e[1][0])
        if first > FIRST_MARK_NS:
            probs.append("the first mark starts %.1f ms after the run's start (at most 50 ms)" % (first / 1e6))
    assert not probs, "%s (%r at %s WPM):\n  %s" % (name, text, wpm or DEFAULT_WPM, "\n  ".join(probs[:8]))


@pj.need_sigrok()
def test_morse_broken(tmp_path):
    """The first mark inverted (taken off the line) must not read the same."""
    _, clk, wpm, text = case("default_20wpm")
    rig = run_fw("default_20wpm")
    e = rig.edges(KEY)
    assert len(e) > 2, "no mark on the key line"
    broken = pj.invert(e, e[1][0], e[2][0])
    vcd = rig.vcd(tmp_path / "b.vcd", {"key": KEY}, edges={"key": broken}, res_ns=RES_NS)
    letters, words, _ = decoded(vcd, wpm or DEFAULT_WPM)
    assert words != expect(text)[1]


@pj.need_sigrok()
@pytest.mark.parametrize("name", [c[0] for c in CASES if c[1] < 1e6])
def test_morse_selfcheck_model(name, tmp_path):
    """The judge's own waveform passes the decode and timing checks; the
    same with its first mark inverted, or with its dashes 2 units long,
    fails."""
    _, clk, wpm, text = case(name)
    wpm = wpm or DEFAULT_WPM
    edges, t_end = model_edges(text, wpm, clk)
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"key": edges}, t_end, RES_NS), wpm, text)
    assert not timing_problems(edges, clk, wpm, text)
    broken = pj.invert(edges, edges[1][0], edges[2][0])
    letters, words, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"key": broken}, t_end, RES_NS), wpm)
    assert words != expect(text)[1]
    assert timing_problems(broken, clk, wpm, text)


def test_morse_selfcheck_timing():
    """The timing check refuses what the decoder would let through: a dash
    of 2.6 units, a letter space of 2.6, a unit 2 % slow, a glitch before
    the first mark, the line ending high."""
    clk, wpm, text = SLOW_CLK, 20, "ta et"
    u = unit_ns(wpm) * clk / 1e9
    edges, _ = model_edges(text, wpm, clk)
    assert not timing_problems(edges, clk, wpm, text)
    short_dash = [edges[0], edges[1]] + [(c - int(0.4 * u), v) for c, v in edges[2:]]
    assert timing_problems(short_dash, clk, wpm, text)
    short_gap = edges[:3] + [(c - int(0.4 * u), v) for c, v in edges[3:]]
    assert timing_problems(short_gap, clk, wpm, text)
    slow = [(int(c * 1.02), v) for c, v in edges]
    assert timing_problems(slow, clk, wpm, text)
    glitch = [edges[0], (10, 1), (11, 0)] + edges[1:]
    assert timing_problems(glitch, clk, wpm, text)
    assert timing_problems(edges[:-1], clk, wpm, text)


@pj.need_sigrok()
def test_morse_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    _, clk, wpm, text = case("default_20wpm")
    rig = _run(str(null), clk, wpm, text)
    letters, words, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"key": KEY}, res_ns=RES_NS), DEFAULT_WPM)
    assert words != expect(text)[1]
    assert timing_problems(rig.edges(KEY), clk, DEFAULT_WPM, text)


# ---------------------------------------------------------------- RTL and bench

RTL_WPM = 60
RTL_TEXT = "KEYER 73"


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one short
    message, 9 bytes in the inbox before the run, no line model. check()
    reads only the key line's edges, its VCD and the clock, so it also
    judges a bench recording (which starts seconds before the run)."""
    clk = clk_hz
    inbox = stream(RTL_TEXT, RTL_WPM)
    units = sum(n for _, n in plan(RTL_TEXT)) + TAIL_UNITS + 2
    cycles = int(round((FIRST_MARK_NS + units * unit_ns(RTL_WPM)) * clk / 1e9))

    def check(rig):
        probs = timing_problems(rig.edges(KEY), rig.clk_hz, RTL_WPM, RTL_TEXT)
        assert not probs, "\n".join(probs[:8])
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vcd = rig.vcd(os.path.join(d, "rtl.vcd"), {"key": KEY}, res_ns=RES_NS)
            check_decode(vcd, RTL_WPM, RTL_TEXT)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox, models=[], cycles=cycles,
                pins={"key": KEY}, check=check)


@pj.need_sigrok()
def test_morse_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    c = rtl_case(RTL_CLK_HZ)
    fw_file()
    assert len(c["inbox"]) <= 16 and c["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(c["fw"]), c["clk_hz"], c["symbols"], host_gap=0)
    rig.send(c["inbox"])
    for f in c["models"]:
        rig.add(f)
    rig.run(cycles=c["cycles"])
    c["check"](rig)
