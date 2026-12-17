"""Judge for catalogue protocol 41, `lfast`: Keyer as the transmitter of an
LFAST link (TXP) in the low-speed mode, 5 Mbit/s, judged by sigrok's `lfast`
decoder at the pinned commit (docs/FACTORY.md, TASK.md of this protocol).

What it checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing with no
  fault and no LATE, UNBOUNDED or LIMIT line even if waived;
- decodes: every frame the host gave reads back from sigrok as sync, header
  fields, payload and a 0 sleep bit, with no warning annotation;
- timing: what the decoder does not check (the exact bit grid, the bits
  themselves, the low line between frames, the echo after each frame);
- broken: a recording with one payload bit inverted reads differently;
- self-checks without firmware: the judge's own waveform passes the decode
  and timing checks, broken copies fail them, and a firmware that only
  halts fails the decode check.

Sources (facts.md of this protocol): RM0421 Rev 5 (ST, SPC58xNx) chapter 51
for the frame, the bit order, the sleep bit and the low data rate; AN5134
(NXP) for the start-up speed. The 16-bit gap and the exact grid are what the
decoder needs (measured, see TASK.md), not rules of the standard.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "lfast.s"
TX = 21                     # uo5: TXP
RATE = 5_000_000            # K41.2: the low data rate, 5 Mbit/s
SYNC = 0xA84B               # K41.4
GAP_BITS = 16               # low bit times after the sleep bit before the next frame
SLEEP_TEXT = "No LVDS sleep mode request"

# Payload bytes per header bits 7:5 (K41.5); the firmware must handle 0 to 3.
SIZES = {0: 1, 1: 4, 2: 8, 3: 12}

# The decoder's own names (lfast/pd.py, tables from the TC27x manual).
SIZE_NAMES = {0: "8 bit", 1: "32 bit / 4 byte", 2: "64 bit / 8 byte", 3: "96 bit / 12 byte"}
CHANNEL_NAMES = {0: "Interface Control / PING", 1: "Unsolicited Status (32 bit)",
                 2: "Slave Interface Control / Read", 3: "CTS Transfer",
                 4: "Data Channel A", 5: "Data Channel B", 6: "Data Channel C",
                 7: "Data Channel D", 8: "Data Channel E", 9: "Data Channel F",
                 10: "Data Channel G", 11: "Data Channel H"}
CONTROL_NAMES = {0x08: "Use 5 MBaud for M->S"}

BENCH_MSG = (0x49, b"Keyer.LF")     # data channel A, 8 bytes, CTS 1; no run over 4 bits


def bit_cycles(clk_hz):
    assert clk_hz % RATE == 0, "%d Hz is not a whole number of cycles per 5 Mbit/s bit" % clk_hz
    return clk_hz // RATE


def fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been written yet "
                    "(a hand-in is found through KEYER_FW_DIR)" % path)
    return path


def messages():
    """The frames the judge sends: (header, payload). One 8-bit interface
    control frame, then data frames on channels A to H with 4, 8 or 12
    bytes. The CTS bit is the opposite of the header's bit 1 and the first
    payload byte is neither 00 nor FF: the decoder loses a frame whose header
    and payload start make a run of ten equal bits (TASK.md)."""
    rng = random.Random(41)
    out = [(0x01, bytes([0x08]))]
    for _ in range(6):
        ps = rng.choice((1, 2, 3))
        ch = rng.randrange(4, 12)
        hdr = (ps << 5) | (ch << 1) | (1 - (ch & 1))
        p = [rng.randrange(256) for _ in range(SIZES[ps])]
        while p[0] in (0x00, 0xFF):
            p[0] = rng.randrange(256)
        out.append((hdr, bytes(p)))
    return out


def host_bytes(frames):
    return [b for h, p in frames for b in [h] + list(p)]


def frame_bits(hdr, payload):
    """Sync, header, payload (each most significant bit first), then the
    sleep bit 0 (K41.4 to K41.7)."""
    bits = [(SYNC >> (15 - i)) & 1 for i in range(16)]
    bits += [(hdr >> (7 - i)) & 1 for i in range(8)]
    for b in payload:
        bits += [(b >> (7 - i)) & 1 for i in range(8)]
    return bits + [0]


def model_edges(frames, clk_hz, lead_bits=5, gap_bits=GAP_BITS + 4):
    """The judge's own waveform: low from reset, the frames on the bit grid,
    `gap_bits` low bit times after each frame's sleep bit."""
    P = bit_cycles(clk_hz)
    levels = [0] * lead_bits
    for h, p in frames:
        levels += frame_bits(h, p) + [0] * gap_bits
    edges = []
    for i, v in enumerate(levels):
        if not edges or edges[-1][1] != v:
            edges.append((i * P, v))
    return edges, len(levels) * P


def expected_fields(hdr, payload):
    """What the decoder's Fields row says for one frame after 'Sync OK'."""
    ch = (hdr >> 1) & 0xF
    out = [SIZE_NAMES[hdr >> 5], CHANNEL_NAMES[ch], str(hdr & 1)]
    for i, b in enumerate(payload):
        if 4 <= ch <= 11 or i > 0:
            out.append("%02X" % b)
        else:
            out.append(CONTROL_NAMES.get(b, "%02X" % b))
    return out + [SLEEP_TEXT]


def decoded(vcd):
    """(frames, problems): the Fields-row texts of each frame sigrok's lfast
    decoder found after a 'Sync OK', and every Warnings-row annotation."""
    anns = pj.decode(vcd, ["lfast:data=data"])
    frames, problems, cur = [], [], None
    for a in anns:
        if a.row == "Warnings":
            problems.append(a)
        elif a.row == "Fields":
            if a.text == "Sync OK":
                cur = []
                frames.append(cur)
            elif cur is not None:
                cur.append(a.text)
                if "sleep" in a.text.lower():
                    cur = None
    return frames, problems


def check_decode(vcd, frames):
    got, problems = decoded(vcd)
    want = [expected_fields(h, p) for h, p in frames]
    assert not problems, "decoder warnings: %s" % [(round(a.start), a.text) for a in problems[:5]]
    assert got == want, "sent %s\nsigrok read %s" % (want, got)


def timing_problems(edges, frames, clk_hz, t_end):
    """([problem], [frame start cycle], [frame end cycle]) for the edges of TX against the frames
    sent. Before the first frame the line is low from reset (reset is not an
    edge, so there is no minimum before the first frame). Each frame starts
    with a rising edge c0; every edge up to the end of its sleep bit lies
    exactly on c0 + k * P; the levels at the bit centres are the frame's
    bits; after the sleep bit the line stays low for GAP_BITS bit times
    before the next frame, and to the end of the recording after the last."""
    P = bit_cycles(clk_hz)
    probs, starts, ends = [], [], []
    if not edges or edges[0][1] != 0:
        return ["TX is not low at reset"], starts, ends
    rest = [e for e in edges[1:]]
    i = 0
    for n, (h, p) in enumerate(frames):
        if i >= len(rest):
            probs.append("frame %d never starts" % n)
            break
        c0, v = rest[i]
        if v != 1:
            probs.append("frame %d starts with a falling edge at cycle %d" % (n, c0))
            break
        if ends and c0 < ends[-1] + GAP_BITS * P:
            probs.append("frame %d starts %d cycles after the previous sleep bit, under %d bit times"
                         % (n, c0 - ends[-1], GAP_BITS))
        starts.append(c0)
        bits = frame_bits(h, p)
        ce = c0 + len(bits) * P
        j = i
        level = 0
        got = []
        for k in range(len(bits)):
            centre = c0 + k * P + P // 2
            while j < len(rest) and rest[j][0] <= centre:
                c, level = rest[j]
                if (c - c0) % P:
                    probs.append("frame %d: edge at cycle %d is %d cycles off the bit grid of %d"
                                 % (n, c, (c - c0) % P, P))
                j += 1
            got.append(level)
        if got != bits:
            k = next(k for k in range(len(bits)) if got[k] != bits[k])
            probs.append("frame %d: bit %d is %d, should be %d" % (n, k, got[k], bits[k]))
        while j < len(rest) and rest[j][0] < ce:
            probs.append("frame %d: edge at cycle %d inside the sleep bit" % (n, rest[j][0]))
            j += 1
        ends.append(ce)
        i = j
    if i < len(rest) and not probs:
        probs.append("%d edges after the last frame, from cycle %d" % (len(rest) - i, rest[i][0]))
    if ends and len(ends) == len(frames) and t_end < ends[-1] + GAP_BITS * P:
        probs.append("the recording ends %d cycles after the last sleep bit" % (t_end - ends[-1]))
    return probs, starts, ends


def run_fw(clk_hz, path=None, frames=None):
    """Run the firmware with the frames in thread 0's inbox until it has
    echoed every header, then for GAP_BITS + 24 more bit times."""
    frames = frames or messages()
    rig = pj.Rig(path or fw(), clk_hz)
    rig.send(host_bytes(frames))
    P = bit_cycles(clk_hz)
    bits = sum(len(frame_bits(h, p)) + GAP_BITS + 8 for h, p in frames)
    limit = 2 * bits * P + pj.HOST_GAP * len(host_bytes(frames)) + 4000
    rig.run(until=lambda r: len(r.out[0]) >= len(frames), limit=limit)
    rig.run(cycles=(GAP_BITS + 24) * P)
    return rig, frames


# ------------------------------------------------------------- firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lfast_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
    assert not bad, "the CI refuses these lines even when waived:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lfast_decodes(clk_hz, tmp_path):
    rig, frames = run_fw(clk_hz)
    check_decode(rig.vcd(tmp_path / "tx.vcd", {"data": TX}), frames)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lfast_timing(clk_hz):
    """The bit grid, the bits, the gaps, and the echo: one outbox byte per
    frame, the frame's header, pushed no earlier than the end of its sleep
    bit."""
    rig, frames = run_fw(clk_hz)
    probs, _, ends = timing_problems(rig.edges(TX), frames, clk_hz, rig.cycle)
    assert not probs, "\n".join(probs[:10])
    assert rig.out[0] == [h for h, _ in frames], "outbox %s, headers sent %s" % (
        [hex(b) for b in rig.out[0]], [hex(h) for h, _ in frames])
    for n, (at, end) in enumerate(zip(rig.out_at[0], ends)):
        assert at >= end, "echo of frame %d at cycle %d, before its sleep bit ends at %d" % (n, at, end)


@pj.need_sigrok()
def test_lfast_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, frames = run_fw(clk)
    e = rig.edges(TX)
    P = bit_cycles(clk)
    starts = timing_problems(e, frames, clk, rig.cycle)[1]
    assert len(starts) > 1, "no second frame on TX"
    sof = starts[1]                                    # frame 1: the first data frame
    broken = pj.invert(e, sof + 27 * P, sof + 28 * P)  # its payload bit 3
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"data": TX}, edges={"data": broken}))
    assert got != [expected_fields(h, p) for h, p in frames]


# ------------------------------------------------------------- self-checks

@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lfast_selfcheck_model(clk_hz, tmp_path):
    frames = messages()
    edges, t_end = model_edges(frames, clk_hz)
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk_hz, {"data": edges}, t_end), frames)
    probs, starts, _ = timing_problems(edges, frames, clk_hz, t_end)
    assert not probs, probs
    P = bit_cycles(clk_hz)
    sof = starts[1]
    broken = pj.invert(edges, sof + 27 * P, sof + 28 * P)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, {"data": broken}, t_end))
    assert got != [expected_fields(h, p) for h, p in frames]
    assert timing_problems(broken, frames, clk_hz, t_end)[0]
    # the first sync bit one cycle long: the decoder misreads, the grid check objects
    late = [(c + 1, v) if c == sof else (c, v) for c, v in edges]
    assert timing_problems(late, frames, clk_hz, t_end)[0]
    # frames 7 bit times apart instead of 16: the gap check objects
    short, t2 = model_edges(frames, clk_hz, gap_bits=7)
    assert timing_problems(short, frames, clk_hz, t2)[0]


@pj.need_sigrok()
def test_lfast_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, frames = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n.vcd", {"data": TX}), frames)


# ------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at 60 MHz) and the bench
    run (tools/bench_catalogue.py, at the board's 50 MHz): one data frame of
    8 bytes. The bit rate is 5 Mbit/s at every clock, so a bench recording
    needs a sample rate of 50 MS/s or more (`--rate 50e6`); the frame has no
    run longer than 4 equal bits so that a recording quantised to 10 % of a
    bit still decodes. check() reads only rig.edges, rig.vcd and rig.clk_hz."""
    clk = int(clk_hz)
    P = bit_cycles(clk)
    hdr, payload = BENCH_MSG
    frames = [(hdr, payload)]
    nbits = len(frame_bits(hdr, payload))

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": TX}), frames)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[hdr] + list(payload), models=[],
                cycles=(nbits + GAP_BITS + 24) * P + 600, pins={"data": TX}, check=check)


@pj.need_sigrok()
def test_lfast_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw() if case["fw"] == FW else case["fw"], case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_lfast_selfcheck_bench(tmp_path):
    """The bench frame still decodes when a recording quantised to one
    sample at 50 MS/s makes the first sync bit 9 or 11 cycles of 50 MHz
    long, as an analyser clock that drifts against the board's can."""
    clk = 50_000_000
    frames = [BENCH_MSG]
    edges, t_end = model_edges(frames, clk)
    sof = edges[1][0]
    for d in (-1, 1):
        e = [(c - d, v) if c == sof else (c, v) for c, v in edges]
        check_decode(pj.write_vcd(tmp_path / ("q%d.vcd" % d), clk, {"data": e}, t_end), frames)
