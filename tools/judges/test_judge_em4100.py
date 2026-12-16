"""Hidden judge, catalogue protocol 15: em4100 (EM4100 read-only RFID tag,
Manchester-coded 64-bit stream). Keyer plays the tag: for each 5-byte tag
number in thread 0's inbox it sends one 0 bit (the stop bit of the tag's
endless loop) and the tag's 64-bit frame on uo5, as the datasheet's
"Modulator control" signal (fetched EM4100 datasheet, facts K15.1 to K15.9).

What it checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's em4100 decoder (polarity active-low, datarate 64,
  coilfreq 125000) reads every tag that was sent, in order, once each, with
  no row or column parity error;
- timing: what the decoder does not check (it accepts pulses within 25 % of
  the nominal): every pulse inside a transmission is 256 us or 512 us within
  1 %, a transmission's length is within 0.1 %, every bit has its mid-bit
  edge, the line rests high outside transmissions, the bits rebuilt from
  the edges are the lead-in 0 and the frame of each tag;
- broken: a copy with one data bit inverted does not decode to the same;
- self-checks without firmware: the judge's own waveform passes and broken
  copies fail; a firmware that only halts fails.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "em4100.s"
DATA = 21                  # uo5 (bench set, F-007)
COIL_HZ = 125_000          # K15.3: the decoder's default carrier; EM4100 runs 100-150 kHz
RF_PER_BIT = 64            # K15.4: 64 carrier periods per bit (option A6, Manchester)
HALF_NS = 1e9 * RF_PER_BIT / COIL_HZ / 2       # 256 us
BIT_NS = 2 * HALF_NS                            # 512 us
TOL = 0.01                 # judge's choice: a pulse within 1 % of 256 or 512 us
SPAN_TOL = 0.001           # judge's choice: a transmission within 0.1 % of its length
UNIT = 65                  # bits per tag on the wire: the lead-in 0 and 64 frame bits
RTL_CLK_HZ = 1_000_000     # the RTL run (F-005): a half bit is 256 cycles
STACK = ["em4100:data=data:polarity=active-low:datarate=%d:coilfreq=%d" % (RF_PER_BIT, COIL_HZ)]


def messages():
    rng = random.Random(15)
    tags = [bytes(rng.randrange(256) for _ in range(5)) for _ in range(4)]
    return tags + [b"\xff" * 5]


def half(clk_hz):
    """Cycles in a half bit (exact at 60 MHz, 50 MHz and 1 MHz)."""
    return clk_hz * RF_PER_BIT // (2 * COIL_HZ)


def budget(clk_hz, ntags):
    """The run length the sheet promises: (67 x tags + 8) bit times."""
    return (67 * ntags + 8) * 2 * half(clk_hz)


def frame_bits(tag):
    """K15.5 to K15.8: 9 ones, 10 rows of 4 data bits (most significant
    first) with even row parity, 4 even column parity bits, stop bit 0."""
    v = int.from_bytes(bytes(tag), "big")
    bits = [1] * 9
    cols = [0] * 4
    for r in range(10):
        row = [(v >> (39 - 4 * r - i)) & 1 for i in range(4)]
        bits += row + [sum(row) & 1]
        cols = [c ^ b for c, b in zip(cols, row)]
    return bits + cols + [0]


def unit_bits(tag):
    return [0] + frame_bits(tag)


def model_edges(tags, clk_hz, rest_bits=2, gaps=None, tail_bits=2, reset_low=8):
    """The judge's own waveform: low for `reset_low` cycles (the pad after
    reset), high rest, then per tag the lead-in 0 and the frame, Manchester
    as the datasheet's modulator control (a 1 is low then high), with
    `gaps[i]` bit times of high rest before tag i > 0."""
    h = half(clk_hz)
    gaps = gaps or [0] * len(tags)
    pts = [(0, 0), (reset_low, 1)]
    t = reset_low + int(rest_bits * 2 * h)
    for i, tag in enumerate(tags):
        if i and gaps[i]:
            pts.append((t, 1))
            t += int(gaps[i] * 2 * h)
        for b in unit_bits(tag):
            first = 0 if b else 1
            pts += [(t, first), (t + h, 1 - first)]
            t += 2 * h
    pts.append((t, 1))
    out = []
    for c, v in pts:
        if out and out[-1][0] == c:
            out.pop()
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out, t + int(tail_bits * 2 * h)


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(tags, problems): the tags sigrok's em4100 decoder reads, as 5-byte
    values, and any parity error annotation."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "ERROR" in a.text]
    tags = [bytes.fromhex(a.text[5:]) for a in anns if a.text.startswith("Tag: ")]
    return tags, problems


def line_check(edges, ns, t_end=None):
    """Rebuild the bits from the edges and check the timing the decoder does
    not. `edges` is [(cycle, level)], `ns` turns cycles into ns, `t_end` is
    the end of the recording in cycles (None: unknown). Returns (tags,
    problems): the tags rebuilt from the bits, and what is wrong."""
    probs = []
    e = [(ns(c), v) for c, v in edges]
    if len(e) > 1 and e[0][1] == 0:
        e = e[1:]                       # the low pad from reset until the firmware sets rest
    if e[0][1] == 0:
        probs.append("the line starts low and does not rest high")
    end = ns(t_end) if t_end is not None else None
    lo, hi = 1 - TOL, 1 + TOL
    bursts = []
    i = 0
    while i < len(e):
        c, v = e[i]
        if v == 1:
            i += 1
            continue
        # a falling edge after rest: the mid-bit edge of a lead-in 0
        rest = c - e[i - 1][0] if i else c
        if i and rest < 1.5 * BIT_NS * lo:
            probs.append("transmission at %.0f us after a rest of %.0f us (at least 1 bit "
                         "time of rest, then the lead-in 0)" % (c / 1e3, (rest - HALF_NS) / 1e3))
        t0 = c
        pos = 0
        bits = [0]
        j = i + 1
        while j < len(e):
            p = e[j][0] - e[j - 1][0]
            if e[j - 1][1] == 1 and p > 2 * HALF_NS * hi:
                break                   # rest high: the burst ended at e[j-1]
            if lo * HALF_NS <= p <= hi * HALF_NS:
                pos += 1
            elif lo * 2 * HALF_NS <= p <= hi * 2 * HALF_NS:
                if pos % 2:
                    probs.append("no mid-bit edge in the bit at %.0f us" % ((e[j - 1][0] + HALF_NS) / 1e3))
                pos += 2
            else:
                probs.append("a %s pulse of %.1f us at %.0f us (256 or 512 us within 1 %%)"
                             % ("high" if e[j - 1][1] else "low", p / 1e3, e[j - 1][0] / 1e3))
                pos += max(1, int(round(p / HALF_NS)))
            if pos % 2 == 0:
                bits.append(e[j][1])    # rising mid-bit edge = 1, falling = 0
            j += 1
        last = e[j - 1]
        if last[1] != 1 or pos % 2 != 1:
            probs.append("the transmission from %.0f us does not end with the line going "
                         "high at the end of a bit" % (t0 / 1e3))
        span = last[0] - t0
        if abs(span - pos * HALF_NS) > SPAN_TOL * pos * HALF_NS + TOL * HALF_NS:
            probs.append("the transmission from %.0f us lasts %.1f us for %d half bits (%.1f us)"
                         % (t0 / 1e3, span / 1e3, pos, pos * HALF_NS / 1e3))
        if j == len(e) and end is not None and end - last[0] < BIT_NS:
            probs.append("the recording ends inside a transmission")
        bursts.append((t0, bits))
        i = j
    tags = []
    for t0, bits in bursts:
        if len(bits) % UNIT:
            probs.append("the transmission from %.0f us has %d bits, not a multiple of 65"
                         % (t0 / 1e3, len(bits)))
        for k in range(0, len(bits) - UNIT + 1, UNIT):
            u = bits[k:k + UNIT]
            v = 0
            data = [b for r in range(10) for b in u[10 + 5 * r:14 + 5 * r]]
            for b in data:
                v = (v << 1) | b
            tag = v.to_bytes(5, "big")
            if u != unit_bits(tag):
                probs.append("the bits at %.0f us are not a lead-in 0 and an EM4100 frame "
                             "(header, parity or stop bit): %s"
                             % ((t0 + 2 * k * HALF_NS) / 1e3, "".join(map(str, u))))
            tags.append(tag)
    if e and e[-1][1] != 1:
        probs.append("the line does not rest high at the end")
    return tags, probs


# ---------------------------------------------------------------- runs

def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware %s has not been handed in" % (path, FW))
    return path


_runs = {}


def run_fw(clk_hz, path=None):
    """Run the firmware on the golden model with every tag in the inbox."""
    key = (clk_hz, path)
    if key not in _runs:
        rig = pj.Rig(path or need_fw(), clk_hz)
        sent = messages()
        rig.send(b"".join(sent))
        rig.run(cycles=budget(clk_hz, len(sent)))
        _runs[key] = (rig, sent)
    return _runs[key]


def first_mid(edges, clk_hz):
    """The cycle of the first lead-in's mid-bit edge: the first falling
    edge after at least a bit time high."""
    h = half(clk_hz)
    return next((c1 for (c0, v), (c1, _) in zip(edges, edges[1:]) if v == 1 and c1 - c0 >= 2.9 * h), None)


def _fmt(tags):
    return [t.hex() for t in tags]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_em4100_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_em4100_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", {"data": DATA}))
    assert not problems, problems[:5]
    assert got == sent, "sent %s, sigrok read %s" % (_fmt(sent), _fmt(got))


def test_em4100_timing():
    rig, sent = run_fw(pj.CLOCKS[0])
    tags, probs = line_check(rig.edges(DATA), rig.ns, rig.cycle)
    assert not probs, probs[:5]
    assert tags == sent, "sent %s, the edges carry %s" % (_fmt(sent), _fmt(tags))


@pj.need_sigrok()
def test_em4100_broken(tmp_path):
    rig, sent = run_fw(pj.CLOCKS[0])
    e = rig.edges(DATA)
    h = half(pj.CLOCKS[0])
    t0 = first_mid(e, pj.CLOCKS[0])
    assert t0 is not None, "no transmission on uo5 to break"
    k = 21                                                   # lead-in, 9 header bits, row 0, row 1 bit 1
    broken = pj.invert(e, t0 + (2 * k - 1) * h, t0 + (2 * k + 1) * h)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"data": DATA}, edges={"data": broken}))
    assert got != sent


@pj.need_sigrok()
def test_em4100_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    ns = lambda c: c * 1e9 / clk  # noqa: E731
    sent = messages()
    for gaps in (None, [0, 1, 0, 2.37, 1]):
        edges, t_end = model_edges(sent, clk, gaps=gaps)
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end))
        assert got == sent and not problems, (_fmt(got), problems[:3])
        tags, probs = line_check(edges, ns, t_end)
        assert tags == sent and not probs, (_fmt(tags), probs[:3])
    edges, t_end = model_edges(sent, clk)
    h = half(clk)
    t0 = first_mid(edges, clk)
    broken = pj.invert(edges, t0 + 41 * h, t0 + 43 * h)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end))
    assert got != sent
    assert line_check(broken, ns, t_end)[1]
    # one edge 3 % late: sigrok still reads it, the timing check does not pass
    late = [(c + (h * 3 // 100 if i == 40 else 0), v) for i, (c, v) in enumerate(edges)]
    got, _ = decoded(pj.write_vcd(tmp_path / "ml.vcd", clk, {"data": late}, t_end))
    assert got == sent
    assert line_check(late, ns, t_end)[1]
    # no lead-in 0 (the line falls at the header instead): the decoder misses the first tag
    nolead = [(c + h if c == t0 else c, v) for c, v in edges]
    got, _ = decoded(pj.write_vcd(tmp_path / "mn.vcd", clk, {"data": nolead}, t_end))
    assert got != sent


@pj.need_sigrok()
def test_em4100_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent = run_fw(RTL_CLK_HZ, str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"data": DATA}))
    assert got != sent
    assert line_check(rig.edges(DATA), rig.ns, rig.cycle)[0] != sent


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one tag.
    The wire timing is the same at every clock (512 us bits)."""
    clk = clk_hz
    msg = b"Keyer"

    def check(rig):
        tags, probs = line_check(rig.edges(DATA), rig.ns)
        assert not probs, probs[:5]
        assert tags == [msg], "sent %s, the edges carry %s" % (msg.hex(), _fmt(tags))
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": DATA}))
        assert not problems, problems[:5]
        assert got == [msg], "sent %s, sigrok read %s" % (msg.hex(), _fmt(got))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=budget(clk, 1), pins={"data": DATA}, check=check)


@pj.need_sigrok()
def test_em4100_rtl_case():
    """rtl_case() on the golden model at the RTL clock, the way
    test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(need_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
