"""Judge for catalogue protocol 16, S/PDIF (IEC 60958 consumer, biphase-mark).

Keyer is the transmitter: after reset it sends a continuous S/PDIF stream on
uio4 at a nominal 48 kHz frame rate, idle frames (V = 1, zero audio) when it
has nothing to send, and the host's 16-bit stereo samples (4 inbox bytes a
frame) with V = 0. The decoder is sigrok's `spdif` at the pinned commit; the
judge's own parser checks what the decoder does not: the cell grid (no
jitter), parity, the preamble order and the 192-frame block, channel status,
the user bit, the lead-in and the latency. Facts: facts.md (K16.n).

The writer's sheet is TASK.md; the firmware is fw/spdif.s.
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "spdif.s"
OUT = 4                    # uio4, the S/PDIF data line (bench pin 4)
FS = 48_000                # nominal frame rate (K16.8)
LEAD = 8                   # idle frames at the start of the stream
START_FRAMES = 4           # the first preamble starts within this many frame times
LATENCY = 2                # frame times a whole stereo frame may wait (see TASK.md)
CS_ONES = (2, 25, 29)      # channel status bits that are 1 (K16.10 to K16.12)
# Preambles for a preceding state of 0 (K16.5); sigrok names X "M", Y "W", Z "B".
PRE = {"X": (1, 1, 1, 0, 0, 0, 1, 0), "Y": (1, 1, 1, 0, 0, 1, 0, 0), "Z": (1, 1, 1, 0, 1, 0, 0, 0)}
SIGROK_PRE = {"Preamble M": "X", "Preamble W": "Y", "Preamble B": "Z"}


def cell(clk_hz):
    """Cycles per biphase cell (half a time slot): CLK_HZ / (128 * 48 kHz), rounded."""
    return int(round(clk_hz / (128.0 * FS)))


def frame_cycles(clk_hz):
    return 128 * cell(clk_hz)


def messages():
    """Lists of stereo frames (A, B), 16-bit samples; at most 4 frames (16 bytes) each."""
    rng = random.Random(16)
    msgs = [[(rng.randrange(65536), rng.randrange(65536)) for _ in range(rng.randrange(1, 5))]
            for _ in range(4)]
    msgs.append([(0x0000, 0x0000), (0x7FFF, 0x8000), (0xFFFF, 0x0001)])
    return msgs


def to_bytes(frames):
    out = []
    for a, b in frames:
        out += [a & 0xFF, a >> 8, b & 0xFF, b >> 8]
    return out


def cs_bit(i):
    return 1 if (i % 192) in CS_ONES else 0


def subframe_bits(sample, valid, c):
    """Time slots 4..31: aux and audio LSBs 0, the sample in slots 12..27, V, U = 0, C, P."""
    bits = [0] * 8 + [(sample >> i) & 1 for i in range(16)] + [0 if valid else 1, 0, c]
    return bits + [sum(bits) & 1]


# ---------------------------------------------------------------- the judge's waveform

def model_edges(frames, clk_hz, t0=50, polarity=0, cell_cycles=None):
    """The judge's own transmitter. `frames` is a list of (A, B) or None (idle),
    from frame 0 of a block. Returns (edges, t_end)."""
    p = cell_cycles or cell(clk_hz)
    cells, prev = [], polarity
    for f, fr in enumerate(frames):
        for ch in (0, 1):
            pre = ("Z" if f % 192 == 0 else "X") if ch == 0 else "Y"
            sample = 0 if fr is None else fr[ch]
            bits = subframe_bits(sample, fr is not None, cs_bit(f))
            sc = [c ^ prev for c in PRE[pre]]
            for b in bits:
                a = 1 - sc[-1]
                sc += [a, a ^ b]
            cells += sc
            prev = sc[-1]
    edges = [(0, 1 - (cells[0] if cells else 0))]
    t = t0
    for c in cells:
        if c != edges[-1][1]:
            edges.append((t, c))
        t += p
    return edges, t + p


def model_schedule(msgs):
    frames = [None] * LEAD
    for m in msgs:
        frames += list(m) + [None] * 3
    return frames + [None] * 2


# ---------------------------------------------------------------- the judge's parser

def parse(edges, clk_hz, tol=0):
    """Cells of the recording from the first preamble on. Returns (subframes,
    problems, lock_cycle): subframes are dicts pre, start, bits (slots 4..31).
    With tol = 0 every pulse must be exactly 1, 2 or 3 cells."""
    p = cell(clk_hz)
    pl = pj.pulses(edges)          # the last pulse (to the end of the recording) is dropped
    runs = []
    for c0, n, v in pl:
        k = int(round(float(n) / p))
        runs.append((c0, n, v, k, abs(n - k * p) <= tol and 1 <= k <= 3))

    def cells_from(i):
        out = []
        for c0, n, v, k, ok in runs[i:]:
            if not ok:
                return out, (c0, n)
            out += [(c0 + j * p, v) for j in range(k)]
        return out, None

    def preamble(cs):
        lv = tuple(v for _, v in cs[:8])
        if len(lv) < 8:
            return None
        if lv[0] == 0:
            lv = tuple(1 - x for x in lv)
        for name, pat in PRE.items():
            if lv == pat:
                return name
        return None

    lock = None
    for i, r in enumerate(runs):            # lock: a preamble, 28 good bits, a preamble
        if r[3] != 3 or not r[4]:
            continue
        cs, _ = cells_from(i)
        if len(cs) >= 72 and preamble(cs) and preamble(cs[64:]) and \
                all(cs[8 + 2 * t][1] != cs[7 + 2 * t][1] for t in range(28)) and cs[64][1] != cs[63][1]:
            lock = i
            break
    if lock is None:
        return [], ["no S/PDIF preamble followed by a whole subframe on the line"], None
    cs, bad = cells_from(lock)
    problems = []
    if bad:
        problems.append("pulse of %d cycles at cycle %d (cells are %d cycles; 1, 2 or 3 cells allowed%s)"
                        % (bad[1], bad[0], p, ", exactly" if tol == 0 else ""))
    subs = []
    for n in range(len(cs) // 64):
        sc = cs[64 * n: 64 * n + 64]
        pre = preamble(sc)
        if pre is None:
            problems.append("no valid preamble at cycle %d" % sc[0][0])
            break
        if n and sc[0][1] == cs[64 * n - 1][1]:
            problems.append("no transition before the preamble at cycle %d" % sc[0][0])
        bits = []
        for t in range(28):
            a, b, prv = sc[8 + 2 * t][1], sc[9 + 2 * t][1], sc[7 + 2 * t][1]
            if a == prv:
                problems.append("no transition at the start of time slot %d at cycle %d"
                                % (t + 4, sc[8 + 2 * t][0]))
            bits.append(a ^ b)
        subs.append(dict(pre=pre, start=sc[0][0], bits=bits))
        if problems:
            break
    return subs, problems, runs[lock][0]


def check_stream(subs, sent, clk_hz, arrivals=None, start_by=None):
    """What the decoder does not check. Returns (data frames, problems)."""
    probs = []
    if not subs:
        return [], ["no subframes"]
    if start_by is not None and subs[0]["start"] > start_by:
        probs.append("the first preamble starts at cycle %d, later than %d" % (subs[0]["start"], start_by))
    if subs[0]["pre"] != "Z":
        probs.append("the stream starts with preamble %s, not Z (B)" % subs[0]["pre"])
    data, starts = [], []
    F = frame_cycles(clk_hz)
    nfr = len(subs) // 2
    for f in range(nfr):
        a, b = subs[2 * f], subs[2 * f + 1]
        want = "Z" if f % 192 == 0 else "X"
        if a["pre"] != want or b["pre"] != "Y":
            probs.append("frame %d: preambles %s %s, expected %s Y" % (f, a["pre"], b["pre"], want))
        for ch, s in (("A", a), ("B", b)):
            bits = s["bits"]
            if sum(bits) & 1:
                probs.append("frame %d %s: odd parity over slots 4..31" % (f, ch))
            if any(bits[0:8]):
                probs.append("frame %d %s: slots 4..11 not 0" % (f, ch))
            if bits[25]:
                probs.append("frame %d %s: user bit 1" % (f, ch))
            if bits[26] != cs_bit(f):
                probs.append("frame %d %s: channel status bit %d is %d, expected %d"
                             % (f, ch, f % 192, bits[26], cs_bit(f)))
        va, vb = a["bits"][24], b["bits"][24]
        sa = sum(bit << i for i, bit in enumerate(a["bits"][8:24]))
        sb = sum(bit << i for i, bit in enumerate(b["bits"][8:24]))
        if va != vb:
            probs.append("frame %d: validity %d in A, %d in B" % (f, va, vb))
        elif va == 1:
            if sa or sb:
                probs.append("frame %d: idle frame (V = 1) with audio %04x %04x" % (f, sa, sb))
        else:
            if f < LEAD:
                probs.append("frame %d: data during the %d-frame lead-in" % (f, LEAD))
            data.append((sa, sb))
            starts.append(a["start"])
    if data != list(sent):
        probs.append("sent %s, the line carries %s" % (fmt(sent), fmt(data)))
    if arrivals is not None:
        prev, lead_end = None, subs[0]["start"] + LEAD * F
        for k, (st, arr) in enumerate(zip(starts, arrivals)):
            due = max(arr, lead_end, prev + F if prev is not None else arr) + LATENCY * F
            if st > due:
                probs.append("data frame %d starts at cycle %d; its 4th byte was in at %d, due by %d"
                             % (k, st, arr, due))
            prev = st
    return data, probs


def fmt(frames):
    return " ".join("%04x/%04x" % f for f in frames)


# ---------------------------------------------------------------- sigrok

def decoded(vcd):
    """(data frames, idle frames, problems) as sigrok's spdif decoder reads them."""
    anns = pj.decode(vcd, ["spdif:data=spdif"])
    subs, probs, locked = [], [], False
    for a in anns:
        if a.text in SIGROK_PRE:
            locked = True
            subs.append(dict(pre=SIGROK_PRE[a.text], audio=None, v=None))
        elif not locked:
            continue
        elif "Unknown" in a.text or "Increase sample rate" in a.text:
            probs.append(a)
        elif a.text.startswith("Audio 0x") and subs:
            subs[-1]["audio"] = int(a.text[8:], 16)
        elif a.row == "Info" and a.text in ("V", "E") and subs:
            subs[-1]["v"] = a.text
    while subs and subs[0]["pre"] == "Y":
        subs.pop(0)
    data, idle = [], 0
    for f in range(len(subs) // 2):
        a, b = subs[2 * f], subs[2 * f + 1]
        if a["audio"] is None or b["audio"] is None or a["v"] is None or b["v"] is None:
            continue                         # the recording ended inside this frame
        if a["pre"] not in ("X", "Z") or b["pre"] != "Y":
            probs.append("decoded preambles %s %s" % (a["pre"], b["pre"]))
        if a["v"] == "V" and b["v"] == "V":
            data.append((a["audio"] >> 8, b["audio"] >> 8))
            if (a["audio"] | b["audio"]) & 0xFF:
                probs.append("audio slots 4..11 not 0: %06x %06x" % (a["audio"], b["audio"]))
        elif a["v"] == "E" and b["v"] == "E" and a["audio"] == 0 and b["audio"] == 0:
            idle += 1
        else:
            probs.append("frame %s/%s %06x/%06x neither data nor idle" % (a["v"], b["v"], a["audio"], b["audio"]))
    return data, idle, probs


def decoded_or_none(vcd):
    """The data frames of an edited recording, or None if the decoder raised (it
    does on a long pulse inside a subframe)."""
    try:
        return decoded(vcd)[0]
    except pj.SigrokError:
        return None


# ---------------------------------------------------------------- running the firmware

def need_fw(path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (the writer's spdif.s; set KEYER_FW_DIR)" % path
    return path


class Feeder:
    """Queues message i at its time and records when each frame's 4th byte entered the inbox."""

    def __init__(self, msgs, times):
        self.plan = list(zip(times, [to_bytes(m) for m in msgs]))
        self.queued = 0
        self.arrivals = []
        self.byte_cycles = []

    def __call__(self, rig):
        while self.plan and rig.cycle >= self.plan[0][0]:
            b = self.plan.pop(0)[1]
            rig.send(b)
            self.queued += len(b)
        while len(self.byte_cycles) < self.queued - rig.pending():
            self.byte_cycles.append(rig.cycle)
            if len(self.byte_cycles) % 4 == 0:
                self.arrivals.append(rig.cycle)


def run_fw(clk_hz, path=None, frames=None):
    """Run the firmware with the messages; `frames` sets the run length (at least
    what the messages need)."""
    path = need_fw(path)
    msgs = messages()
    F = frame_cycles(clk_hz)
    times = [(LEAD + 2 + 7 * i) * F for i in range(len(msgs))]
    need = (LEAD + 2 + 7 * len(msgs) + 4) + START_FRAMES
    rig = pj.Rig(path, clk_hz)
    feed = rig.add(Feeder(msgs, times))
    rig.run(cycles=max(need, frames or 0) * F)
    sent = [fr for m in msgs for fr in m]
    return rig, sent, feed


def structure(rig, sent, clk_hz, feed=None, tol=0):
    subs, probs, _ = parse(rig.edges(OUT), clk_hz, tol)
    data, more = check_stream(subs, sent, clk_hz, feed.arrivals if feed else None,
                              START_FRAMES * frame_cycles(clk_hz))
    return subs, probs + more


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spdif_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spdif_decodes(clk_hz, tmp_path):
    rig, sent, _ = run_fw(clk_hz)
    data, idle, probs = decoded(rig.vcd(tmp_path / "s.vcd", {"spdif": OUT}))
    assert not probs, probs[:5]
    assert data == sent, "sent %s, sigrok read %s" % (fmt(sent), fmt(data))
    assert idle >= 4, "only %d idle frames decoded" % idle


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spdif_timing(clk_hz):
    """Exact cell grid (no jitter), cell = round(CLK_HZ / 6.144 MHz), parity,
    preamble order, Z every 192 frames, channel status, U = 0, lead-in, latency.
    Runs past one whole block."""
    rig, sent, feed = run_fw(clk_hz, frames=200)
    subs, probs = structure(rig, sent, clk_hz, feed)
    assert not probs, probs[:8]
    assert len(subs) >= 2 * 194, "only %d subframes on the line" % len(subs)
    assert rig.out[0] == [], "the firmware wrote %d bytes to its outbox" % len(rig.out[0])


@pj.need_sigrok()
def test_spdif_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, sent, _ = run_fw(clk)
    e = rig.edges(OUT)
    subs, _, _ = parse(e, clk)
    first = next((s for s in subs if s["bits"][24] == 0), None)  # first data subframe
    assert first, "no data subframe (V = 0) on the line to edit"
    p = cell(clk)
    c0 = first["start"] + 25 * p          # from the 2nd cell of slot 12 (the sample's LSB) on
    broken = pj.invert(e, c0, rig.cycle)  # flips that bit; the rest only changes polarity
    data = decoded_or_none(rig.vcd(tmp_path / "b.vcd", {"spdif": OUT}, edges={"spdif": broken}))
    assert data != sent


@pj.need_sigrok()
def test_spdif_selfcheck_model(tmp_path):
    msgs = messages()
    sent = [fr for m in msgs for fr in m]
    for clk in pj.CLOCKS:
        for pol in (0, 1):
            edges, t_end = model_edges(model_schedule(msgs), clk, polarity=pol)
            data, idle, probs = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"spdif": edges}, t_end))
            assert not probs and data == sent and idle > 4, (clk, pol, probs[:3], fmt(data))
            subs, p1, _ = parse(edges, clk)
            _, p2 = check_stream(subs, sent, clk, start_by=START_FRAMES * frame_cycles(clk))
            assert not p1 + p2, (clk, pol, (p1 + p2)[:3])
    clk = pj.CLOCKS[0]
    p = cell(clk)
    edges, t_end = model_edges(model_schedule(msgs), clk)
    subs, _, _ = parse(edges, clk)
    first = next(s for s in subs if s["bits"][24] == 0)
    broken = pj.invert(edges, first["start"] + 25 * p, t_end)
    data = decoded_or_none(pj.write_vcd(tmp_path / "mb.vcd", clk, {"spdif": broken}, t_end))
    assert data != sent
    s2, p1, _ = parse(broken, clk)
    assert p1 + check_stream(s2, sent, clk)[1]
    # the judge's own checks catch what sigrok does not
    bad_rate, _ = model_edges(model_schedule(msgs), clk, cell_cycles=p + 1)
    assert parse(bad_rate, clk)[1] or check_stream(parse(bad_rate, clk)[0], sent, clk)[1]
    k = len(edges) // 2
    jitter = edges[:k] + [(edges[k][0] + 1, edges[k][1])] + edges[k + 1:]
    assert parse(jitter, clk)[1]
    e2, _ = model_edges(model_schedule(msgs) + [None] * 200, clk)      # past one block
    s3, p3, _ = parse(e2, clk)
    assert not p3 and not check_stream(s3, sent, clk)[1]
    F = frame_cycles(clk)
    starts = [s["start"] for s in s3[::2] if s["bits"][24] == 0]
    assert not check_stream(s3, sent, clk, arrivals=[st - F for st in starts])[1]
    assert any("due by" in x for x in check_stream(s3, sent, clk, arrivals=[0] * len(sent))[1])
    flip = [dict(s) for s in s3]
    flip[2 * 192] = dict(flip[2 * 192], pre="X")
    assert any("expected Z" in x for x in check_stream(flip, sent, clk)[1])
    nocs = [dict(s, bits=list(s["bits"])) for s in s3]
    nocs[2 * 25]["bits"][26] = 0
    nocs[2 * 25]["bits"][27] ^= 1
    assert any("channel status" in x for x in check_stream(nocs, sent, clk)[1])


@pj.need_sigrok()
def test_spdif_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent, _ = run_fw(pj.CLOCKS[0], str(null))
    data = decoded_or_none(rig.vcd(tmp_path / "n.vcd", {"spdif": OUT}))
    assert data != sent
    assert structure(rig, sent, pj.CLOCKS[0])[1]


RTL_MSG = [(0x4B65, 0x7965), (0x7200, 0xFFFF), (0x0001, 0x8000)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: three stereo frames (12 bytes) in
    the inbox before the run, then the lead-in, the frames and a few idle ones.
    At the bench's 1 MS/s a 48 kHz S/PDIF cell (about 160 ns) cannot be
    resolved; see report.md."""
    clk = clk_hz
    F = 128 * int(round(clk / (128.0 * FS)))

    def check(rig):
        p = cell(rig.clk_hz)
        subs, probs, _ = parse(rig.edges(OUT), rig.clk_hz, tol=max(1, p // 4))
        _, more = check_stream(subs, RTL_MSG, rig.clk_hz)
        probs = probs + more
        assert not probs, probs[:5]
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            data, _, sp = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"spdif": OUT}))
        assert not sp, sp[:5]
        assert data == RTL_MSG, "sent %s, sigrok read %s" % (fmt(RTL_MSG), fmt(data))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=to_bytes(RTL_MSG), models=[],
                cycles=(START_FRAMES + LEAD + len(RTL_MSG) + LATENCY + 2) * F,
                pins={"spdif": OUT}, check=check)


@pj.need_sigrok()
def test_spdif_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
