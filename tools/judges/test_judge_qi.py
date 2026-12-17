"""Judge for catalogue protocol 35, `qi`: the Qi (Wireless Power Consortium)
power receiver's packets to the power transmitter, 2 kbit/s differential
bi-phase, judged by sigrok's `qi` decoder at the pinned commit.

Keyer plays the power receiver: uo5 (pin 21) is its communications
modulator, high = modulator on. The host puts each packet's header and
message bytes in thread 0's inbox; the firmware sends the preamble, the
bytes in the 11-bit format and the XOR checksum, switches the modulator off,
and pushes the checksum to its outbox. Facts: K35.n in the task sheet.

What is judged:
- fits: 60 and 50 MHz (and 1 MHz, the RTL clock), at most 256 words,
  keyerasm --check-timing 0 faults and no LATE, UNBOUNDED or LIMIT line;
- decodes: sigrok's `qi` reads every byte that was sent, a "Checksum OK"
  per packet, no start, parity, stop or checksum error, and the outbox holds
  the checksums;
- timing (the decoder does not check it): every edge on the bit clock's
  half-period grid, the clock within 2 kHz +-4%, a preamble of 11 to 25
  ONEs, the line low (modulator off) between packets, at least 6 ms (tsilent)
  from a packet's end to the next preamble;
- broken: a recording with one half-bit inverted does not decode the same;
- self-checks without firmware: the judge's own waveform passes both checks,
  broken copies fail them, and a firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "qi.s"
QI = 21                     # uo5: the modulator (high = on)
SLOW_HZ = 1_000_000         # the long-packet run and the RTL run (F-005)
RTL_CLK_HZ = SLOW_HZ
HALF_S = 250e-6             # half of tCLK, fCLK = 2 kHz (K35.1)
F_TOL = 0.04                # fCLK tolerance (K35.1)
JITTER_S = 5e-6             # the judge's allowance for an edge off the grid
GAP_MIN_S = 6e-3            # tsilent minimum (K35.9)
SPLIT_S = 1e-3              # a quiet time this long separates packets
PRE_MIN, PRE_MAX = 11, 25   # preamble ONEs (K35.4)
START_S = 1e-3              # a packet starts this soon after its header is in
ERRORS = ("Start error", "Parity error", "Stop error", "Checksum error")

# Message sizes the judge uses and their headers (K35.6, Table 9). Only odd
# packet lengths (header + message + checksum): after an even-length packet
# the modulator is already off and no edge ends the final stop bit, so the
# decoder never reads it (K35.8, K35.14). 0x06 is left out: the decoder's
# Power Control Hold-off branch raises an exception (K35.16).
HEADERS = {
    1: [h for h in range(0x00, 0x20) if h != 0x06],
    3: list(range(0x30, 0x40)),
    5: list(range(0x50, 0x60)),
    7: list(range(0x70, 0x80)),
    19: list(range(0xD8, 0xE0)),
    21: list(range(0xE4, 0xE8)),
    27: list(range(0xFC, 0x100)),
}


def msg_size(h):
    """Table 9 (K35.6), truncated to an integer."""
    if h < 0x20:
        return 1
    if h < 0x80:
        return 2 + (h - 32) // 16
    if h < 0xE0:
        return 8 + (h - 128) // 8
    return 20 + (h - 224) // 4


def checksum(bs):
    c = 0
    for b in bs:
        c ^= b
    return c


def make_packets(sizes, seed):
    rng = random.Random(seed)
    out = []
    for n in sizes:
        h = rng.choice(HEADERS[n])
        assert msg_size(h) == n
        body = bytes([h] + [rng.randrange(256) for _ in range(n)])
        out.append(body + bytes([checksum(body)]))
    return out


FAST = make_packets([5, 1, 7, 3], 35)              # 60 and 50 MHz
LONG = make_packets([27, 1, 19, 3, 21, 5], 3535)    # 1 MHz: longer than the inbox


def host_bytes(pks):
    """What the host writes: each packet's header and message, no checksum."""
    return [b for p in pks for b in p[:-1]]


def bits_of(pk, pre=PRE_MIN):
    bits = [1] * pre
    for b in pk:
        d = [(b >> i) & 1 for i in range(8)]
        bits += [0] + d + [1 ^ (sum(d) & 1), 1]
    return bits


def model_edges(pks, clk_hz, pre=PRE_MIN, lead_s=0.5e-3, gap_s=7e-3, tail_s=1e-3):
    """The judge's own waveform: idle low, a ONE has a transition at its
    start and centre, a ZERO at its start, the modulator off (low) at the end
    of the final stop bit, the next preamble gap_s after the previous
    packet's end reference (the centre edge of its final stop bit)."""
    h = clk_hz * HALF_S
    t = lead_s * clk_hz
    lvl = 0
    e = [(0, 0)]

    def tog(c):
        nonlocal lvl
        lvl ^= 1
        e.append((int(round(c)), lvl))

    for pk in pks:
        for b in bits_of(pk, pre):
            tog(t)
            if b:
                tog(t + h)
            t += 2 * h
        end_ref = t - h
        if lvl:
            tog(t)
        t = end_ref + gap_s * clk_hz
    return e, int(round(t - gap_s * clk_hz + tail_s * clk_hz))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(data bytes, packets with "Checksum OK", problem annotations)."""
    anns = pj.decode(vcd, ["qi:qi=qi"])
    data = bytes(int(a.text, 16) for a in anns if a.row == "Bytes" and re.fullmatch(r"[0-9a-f]{2}", a.text))
    ok = sum(1 for a in anns if a.row == "Packets" and a.text == "Checksum OK")
    problems = [a for a in anns if a.text in ERRORS]
    return data, ok, problems


def decode_problems(vcd, pks):
    data, ok, problems = decoded(vcd)
    sent = b"".join(pks)
    out = []
    if problems:
        out.append("error annotations: %s" % [(round(a.start / 1e6, 3), a.text) for a in problems[:5]])
    if data != sent:
        out.append("sent %s, sigrok read %s" % (sent.hex(), data.hex()))
    if ok != len(pks):
        out.append("%d packets sent, %d with Checksum OK" % (len(pks), ok))
    return out


def analyse(edges, clk_hz):
    """(packets, problems) from an edge list [(cycle, level)], level first at
    cycle 0. A packet is a run of edges with no quiet time of SPLIT_S."""
    h = clk_hz * HALF_S
    probs = []
    if edges[0][1] != 0:
        probs.append("the line is high at the start of the recording (idle is low, modulator off)")
    groups = []
    for c, v in edges[1:]:
        if groups and c - groups[-1][-1][0] < SPLIT_S * clk_hz:
            groups[-1].append((c, v))
        else:
            groups.append([(c, v)])
    pks = []
    for g in groups:
        t0 = g[0][0]
        at = "packet at %.3f ms" % (t0 * 1e3 / clk_hz)
        if g[0][1] != 1:
            probs.append("%s: starts with a falling edge; the line must idle low" % at)
        if g[-1][1] != 0:
            probs.append("%s: the line stays high after it (modulator left on)" % at)
        ks = [0]
        for (c0, _), (c1, _) in zip(g, g[1:]):
            d = int(round((c1 - c0) / h))
            if d < 1:
                probs.append("%s: edges %.1f us apart at %.3f ms" % (at, (c1 - c0) * 1e6 / clk_hz, c1 * 1e3 / clk_hz))
                d = 1
            ks.append(ks[-1] + d)
        pos = set(ks)
        bits, b = [], 0
        while True:
            if b + 1 in pos:
                bits.append(1)
                b += 2
            elif b + 2 in pos:
                bits.append(0)
                b += 2
            else:
                break
        if not bits or bits[-1] != 1 or (b - 1) not in pos:
            probs.append("%s: %d edges that are not a packet (bits %s)" % (at, len(g), bits[:12]))
            continue
        extra = [k for k in ks if k > b]
        if extra:
            probs.append("%s: %d edges after the final stop bit's end" % (at, len(extra)))
        k_end = b - 1                                   # centre of the final stop bit
        t_end = g[ks.index(k_end)][0]
        hf = (t_end - t0) / k_end
        if abs(hf / h - 1) > F_TOL:
            probs.append("%s: bit clock %.1f Hz, outside 2000 Hz +-4%%" % (at, clk_hz / (2 * hf)))
        worst = max(abs(c - (t0 + k * hf)) for (c, _), k in zip(g, ks))
        if worst > JITTER_S * clk_hz:
            probs.append("%s: an edge %.1f us off the half-bit grid" % (at, worst * 1e6 / clk_hz))
        pre = 0
        while pre < len(bits) and bits[pre] == 1:
            pre += 1
        if not PRE_MIN <= pre <= PRE_MAX:
            probs.append("%s: preamble of %d ONEs, not %d to %d" % (at, pre, PRE_MIN, PRE_MAX))
        rest = bits[pre:]
        if len(rest) % 11 or len(rest) < 33:
            probs.append("%s: %d bits after the preamble, not 11 per byte and 3 or more bytes" % (at, len(rest)))
        pks.append(dict(t0=t0, t_end=t_end, half=hf, pre=pre, nbits=len(bits), at=at))
    for p, q in zip(pks, pks[1:]):
        gap = (q["t0"] - p["t_end"]) / clk_hz
        if gap < GAP_MIN_S:
            probs.append("%s: %.3f ms after the previous packet's end, less than tsilent 6 ms" % (q["at"], gap * 1e3))
    return pks, probs


def timing_problems(edges, clk_hz, n_packets):
    pks, probs = analyse(edges, clk_hz)
    if len(pks) != n_packets:
        probs.append("%d packets on the line, %d sent" % (len(pks), n_packets))
    return probs


# ---------------------------------------------------------------- runs

_RUNS = {}


def bound_cycles(pks, clk_hz):
    s = sum(START_S + (PRE_MAX + 11 * len(p)) * 2 * HALF_S + HALF_S for p in pks)
    return int((s + 10e-3 * len(pks) + 5e-3) * clk_hz)


def run_fw(clk_hz, pks, path=None):
    """Run the firmware with the packets' bytes in the inbox until the
    outbox holds a byte per packet and the line is low, then 1 ms more."""
    key = (clk_hz, tuple(pks), path)
    if key in _RUNS:
        return _RUNS[key]
    fw = path or pj.fw_path(FW)
    if not os.path.exists(fw):
        pytest.fail("%s does not exist yet: the firmware for protocol 35 (qi) is not written" % fw)
    rig = pj.Rig(fw, clk_hz)
    rig.send(host_bytes(pks))
    rig.run(until=lambda r: (len(r.out[0]) >= len(pks) and r.level(QI) == 0) or r.halted(0),
            limit=bound_cycles(pks, clk_hz))
    rig.run(cycles=int(1e-3 * clk_hz))
    _RUNS[key] = rig
    return rig


CASES = [pytest.param(60_000_000, FAST, id="60MHz"),
         pytest.param(50_000_000, FAST, id="50MHz"),
         pytest.param(SLOW_HZ, LONG, id="1MHz-long")]


@pytest.mark.parametrize("clk_hz", [None, 60_000_000, 50_000_000, SLOW_HZ])
def test_qi_fits(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet" % path)
    _, _, words = pj.assemble(path, clk_hz or 60_000_000)
    assert words <= 256
    cmd = [sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    report = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "CI refuses these lines, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,pks", CASES)
def test_qi_decodes(clk_hz, pks, tmp_path):
    rig = run_fw(clk_hz, pks)
    probs = decode_problems(rig.vcd(tmp_path / "qi.vcd", {"qi": QI}), pks)
    assert not probs, "\n".join(probs)
    want = [p[-1] for p in pks]
    assert rig.out[0] == want, "outbox %s, checksums %s" % (bytes(rig.out[0]).hex(), bytes(want).hex())


@pytest.mark.parametrize("clk_hz,pks", CASES)
def test_qi_timing(clk_hz, pks):
    """K35.1, K35.2, K35.4, K35.8, K35.9: measured on the edges; see analyse()."""
    rig = run_fw(clk_hz, pks)
    probs = timing_problems(rig.edges(QI), clk_hz, len(pks))
    assert not probs, "\n".join(probs[:10])


def broken_copy(edges, clk_hz):
    """The first packet's first data bit (b0 of the header) with its second
    half inverted."""
    pks, _ = analyse(edges, clk_hz)
    p = pks[0]
    k = 2 * p["pre"] + 3
    c0 = int(round(p["t0"] + k * p["half"]))
    return pj.invert(edges, c0, int(round(c0 + p["half"])))


@pj.need_sigrok()
def test_qi_broken(tmp_path):
    clk = 60_000_000
    rig = run_fw(clk, FAST)
    e = rig.edges(QI)
    vcd = rig.vcd(tmp_path / "b.vcd", {"qi": QI}, edges={"qi": broken_copy(e, clk)})
    assert decode_problems(vcd, FAST), "an inverted half-bit decoded the same"


@pj.need_sigrok()
def test_qi_selfcheck_model(tmp_path):
    clk = 60_000_000
    e, t_end = model_edges(FAST, clk)
    probs = decode_problems(pj.write_vcd(tmp_path / "m.vcd", clk, {"qi": e}, t_end), FAST)
    assert not probs, probs
    assert not timing_problems(e, clk, len(FAST))
    bad = broken_copy(e, clk)
    assert decode_problems(pj.write_vcd(tmp_path / "mb.vcd", clk, {"qi": bad}, t_end), FAST)
    # copies the decoder accepts and the timing check refuses
    for name, (e2, t2) in {
        "gap 3 ms": model_edges(FAST, clk, gap_s=3e-3),
        "preamble 10": model_edges(FAST, clk, pre=10),
        "clock 5% slow": model_edges(FAST, int(clk * 1.05)),   # its cycles read at clk
    }.items():
        assert not decode_problems(pj.write_vcd(tmp_path / "m2.vcd", clk, {"qi": e2}, t2), FAST), name
        assert timing_problems(e2, clk, len(FAST)), name
    moved = list(e)
    i = len(moved) // 2
    moved[i] = (moved[i][0] + int(20e-6 * clk), moved[i][1])
    assert timing_problems(moved, clk, len(FAST)), "an edge 20 us off the grid"
    # the slow clock and the long packets
    e, t_end = model_edges(LONG, SLOW_HZ)
    assert not decode_problems(pj.write_vcd(tmp_path / "l.vcd", SLOW_HZ, {"qi": e}, t_end), LONG)
    assert not timing_problems(e, SLOW_HZ, len(LONG))


@pj.need_sigrok()
def test_qi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = run_fw(60_000_000, FAST, str(null))
    assert decode_problems(rig.vcd(tmp_path / "n.vcd", {"qi": QI}), FAST)
    assert timing_problems(rig.edges(QI), 60_000_000, len(FAST))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one Control
    Error packet. The bit timing is real at any clock (the firmware derives
    it from CLK_HZ), so the AD3's 1 MS/s resolves it."""
    clk = clk_hz
    pk = bytes([0x03, 0xF6, 0x03 ^ 0xF6])          # sigrok: "Control Error: -10"

    def check(rig):
        edges = rig.edges(QI)
        probs = timing_problems(edges, rig.clk_hz, 1)
        if pj.sigrok_ready():
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                probs += decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"qi": QI}), [pk])
        assert not probs, "\n".join(probs)

    cycles = int((START_S + (PRE_MAX + 11 * len(pk)) * 2 * HALF_S + HALF_S + 1e-3) * clk)
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(pk[:-1]), models=[],
                cycles=cycles, pins={"qi": QI}, check=check)


@pj.need_sigrok()
def test_qi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert case["cycles"] < 200_000
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet" % path)
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
