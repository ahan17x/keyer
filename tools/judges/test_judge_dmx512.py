"""Judge T2-10 (tier 2): DMX512 (DMX512-A, ANSI E1.11) transmitter, judged by
sigrok's stacked decoder `dmx512` on top of `uart` at the pinned commit.

Keyer is the DMX controller: it sends one DMX packet per host message on
uo5 (pin 21), the logic side of an RS-485 driver (mark/idle high, BREAK
low). Facts: facts.md KT10.1 to KT10.13. E1.11 itself could not be fetched
(ESTA asks for an email sign-in), so the protocol figures rest on vendor
application notes and Wikipedia and are `unverified` against the standard.

Host message (thread 0's inbox): N low byte, N high byte (N = 1 to 512 data
slots), the start code, then the N slot values. The outbox is not used.

What the judge checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: sigrok's `dmx512` (over `uart` at 250000 baud, 8N2) reads every
  packet as sent (start code and slots), with no warning or error
  annotation (the uart layer's two `Frame error`s inside each BREAK are
  what a BREAK is to a UART, and are the only ones allowed);
- timing: what the decoder does not check (bit time 3.92 to 4.02 us, two
  whole stop bits, BREAK >= 92 us, MAB >= 12 us, BREAK to BREAK >= 1204
  us, the mark before the first BREAK, the judge's caps);
- broken: an edited recording decodes to something else;
- self-checks without firmware.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "dmx512.s"
TX = 16 + 5                 # uo5, pin 21: the DMX data line (logic side of the RS-485 driver)
BAUD = 250_000              # KT10.1
RTL_CLK_HZ = 12_000_000     # the nightly RTL run: 48 cycles a bit (the wire timing stays real)
STACK = ["uart:rx=dmx:baudrate=%d:data_bits=8:parity=none:stop_bits=2.0" % BAUD,
         "dmx512:format=hex"]

# limits in microseconds (KT10.6 to KT10.9; the caps are the judge's own)
BIT_MIN, BIT_MAX = 3.92, 4.02      # KT10.8
BREAK_MIN, BREAK_MAX = 92, 1000    # KT10.6; cap: judge
MAB_MIN, MAB_MAX = 12, 1000        # KT10.7; cap: judge
MTBS_MAX = 100                     # mark between slots of a packet; cap: judge
B2B_MIN = 1204                     # KT10.9, BREAK start to BREAK start
FIRST_RISE_MAX = 10                # line to mark within 10 us of reset
FIRST_MARK_MIN = 12                # mark before the first BREAK
IDLE_END = 2000                    # the run ends after this much mark with the inbox empty


def messages():
    """Five packets: four short ones of 1 to 24 random slots (one with the
    text start code 0x17, KT10.5), and one full 512-slot packet."""
    rng = random.Random(10)
    out = []
    for i in range(4):
        n = rng.randrange(1, 25)
        out.append((0x17 if i == 2 else 0x00, bytes(rng.randrange(256) for _ in range(n))))
    out.append((0x00, bytes(rng.randrange(256) for _ in range(512))))
    return out


def host_bytes(packets):
    out = []
    for sc, data in packets:
        out += [len(data) & 0xFF, len(data) >> 8, sc] + list(data)
    return out


def bit_cycles(clk_hz):
    return clk_hz / BAUD


def us_cycles(clk_hz, us):
    return int(round(us * clk_hz / 1e6))


def budget(packets, clk_hz):
    """The most cycles the packets may take at the judge's caps."""
    us = 100 + IDLE_END
    for _, data in packets:
        n = len(data)
        us += max(B2B_MIN, BREAK_MAX + MAB_MAX + 44 * (n + 1) + MTBS_MAX * n) + 50
    return us_cycles(clk_hz, us) + len(host_bytes(packets)) * pj.HOST_GAP


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(packets, clk_hz, brk=92, mab=12, mtbs=0, b2b=1204, first=12):
    """The judge's waveform at the limits by default: BREAK 92 us, MAB 12 us,
    no mark between slots, BREAK to BREAK 1204 us."""
    T = bit_cycles(clk_hz)
    e = [(0, 0), (4, 1)]
    t = 4 + us_cycles(clk_hz, first)
    for sc, data in packets:
        b0 = t
        e.append((t, 0))
        t += us_cycles(clk_hz, brk)
        e.append((t, 1))
        t += us_cycles(clk_hz, mab)
        for v in [sc] + list(data):
            bits = [0] + [(v >> i) & 1 for i in range(8)] + [1, 1]
            for i, b in enumerate(bits):
                if e[-1][1] != b:
                    e.append((t + int(round(i * T)), b))
            t += int(round(11 * T)) + us_cycles(clk_hz, mtbs)
        t = max(t, b0 + us_cycles(clk_hz, b2b))
    return e, t + us_cycles(clk_hz, 300)


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(packets, problems): [(start code, bytes)] as sigrok's dmx512 reads
    them, one per BREAK; problems are warning or error annotations of any
    layer, except the uart's frame errors inside a BREAK."""
    anns = pj.decode(vcd, STACK)
    breaks = [a for a in anns if a.pd.startswith("dmx512") and a.row == "Fields" and a.text == "BREAK"]
    problems = []
    for a in anns:
        if a.pd.startswith("dmx512") and a.row in ("Warnings", "Errors"):
            problems.append(a)
        elif a.pd.startswith("uart") and ("arning" in a.row or "rror" in a.text or "arity" in a.text):
            if not any(b.start <= a.start and a.end <= b.end + 1 for b in breaks):
                problems.append(a)
    packets = []
    for a in anns:
        if not a.pd.startswith("dmx512") or a.row != "Fields":
            continue
        if a.text == "BREAK":
            packets.append([None, []])
        elif a.text.startswith("STARTCODE "):
            if not packets or packets[-1][0] is not None:
                problems.append(a)
                continue
            packets[-1][0] = int(a.text.split()[1], 16)
        elif a.text.startswith("DATABYTE "):
            slot, val = a.text[len("DATABYTE "):].split(":")
            if not packets or packets[-1][0] is None or int(slot) != len(packets[-1][1]) + 1:
                problems.append(a)
                continue
            packets[-1][1].append(int(val, 16))
    return [(sc, bytes(d)) for sc, d in packets], problems


def show(packets):
    return [(sc, len(d), d[:8].hex()) for sc, d in packets]


# ---------------------------------------------------------------- timing

def timing(edges, clk_hz, t_end):
    """(problems, slots per packet) of the DMX line's edges, against the
    limits above. Reset is not an edge: the line is low from cycle 0 and its
    first rise is the firmware's."""
    us = lambda c: c * 1e6 / clk_hz   # noqa: E731
    tol = 1.0                          # cycles
    T = bit_cycles(clk_hz)
    probs = []
    e = list(edges)
    if not e or e[-1][1] != 1:
        probs.append("the line is not at mark (high) at the end of the run")
    rises = [c for c, v in e if v == 1]
    if not rises:
        return ["the line never rises to mark"], []
    if us(rises[0]) > FIRST_RISE_MAX:
        probs.append("the line rises to mark %.1f us after reset (at most %d)" % (us(rises[0]), FIRST_RISE_MAX))
    falls = [i for i, (c, v) in enumerate(e) if v == 0 and c > 0]
    counts = []
    last_break = None
    slot_end = None          # cycle where the previous slot's second stop bit ends
    first = True
    i = 0
    while i < len(falls):
        k = falls[i]
        s = e[k][0]
        nxt = e[k + 1][0] if k + 1 < len(e) else t_end
        low = nxt - s
        if low >= 11 * T - tol:                      # a BREAK
            if us(low) < BREAK_MIN or us(low) > BREAK_MAX:
                probs.append("BREAK at %.1f us lasts %.2f us (%d to %d)" % (us(s), us(low), BREAK_MIN, BREAK_MAX))
            if first:
                if us(s - rises[0]) < FIRST_MARK_MIN:
                    probs.append("mark before the first BREAK %.2f us (at least %d)" % (us(s - rises[0]), FIRST_MARK_MIN))
            elif last_break is None:
                probs.append("data before the first BREAK")
            if last_break is not None and us(s - last_break) < B2B_MIN:
                probs.append("BREAK to BREAK %.2f us at %.1f us (at least %d)" % (us(s - last_break), us(s), B2B_MIN))
            first = False
            last_break = s
            counts.append(0)
            if i + 1 < len(falls):
                mab = e[falls[i + 1]][0] - nxt
                if us(mab) < MAB_MIN or us(mab) > MAB_MAX:
                    probs.append("MAB at %.1f us lasts %.2f us (%d to %d)" % (us(nxt), us(mab), MAB_MIN, MAB_MAX))
            slot_end = None
            i += 1
            continue
        if low > 9 * T + tol:
            probs.append("a low of %.2f us at %.1f us is neither a slot nor a BREAK" % (us(low), us(s)))
        if last_break is None:
            probs.append("a slot at %.1f us before any BREAK" % us(s))
            first = False
        if slot_end is not None and us(s - slot_end) > MTBS_MAX:
            probs.append("mark between slots %.2f us at %.1f us (at most %d)" % (us(s - slot_end), us(s), MTBS_MAX))
        # every edge inside the slot is k bit times after its start edge
        j = k + 1
        while j < len(e) and e[j][0] < s + 9.5 * T:
            off = e[j][0] - s
            n = max(1, int(round(off / T)))
            if not (n * BIT_MIN * clk_hz / 1e6 - tol <= off <= n * BIT_MAX * clk_hz / 1e6 + tol):
                probs.append("edge %.3f us into the slot at %.1f us is not a whole bit time (%.2f to %.2f us a bit)"
                             % (us(off), us(s), BIT_MIN, BIT_MAX))
            j += 1
        if j - 1 > k and e[j - 1][1] != 1:
            probs.append("the slot at %.1f us does not end at mark" % us(s))
        # two whole stop bits before the next falling edge after the slot's data bits
        i2 = i + 1
        while i2 < len(falls) and e[falls[i2]][0] < s + 9.5 * T:
            i2 += 1
        nf = e[falls[i2]][0] if i2 < len(falls) else t_end
        if nf - s < 11 * BIT_MIN * clk_hz / 1e6 - tol:
            probs.append("the slot at %.1f us is followed by a falling edge %.2f us after its start: "
                         "fewer than two stop bits" % (us(s), us(nf - s)))
        slot_end = s + 11 * T
        if counts:
            counts[-1] += 1
        i = i2
    return probs, counts


# ---------------------------------------------------------------- running the firmware

def run_fw(clk_hz, path=None, packets=None):
    packets = packets if packets is not None else messages()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(host_bytes(packets))
    idle = us_cycles(clk_hz, IDLE_END)
    inbox = rig.m.threads[0].inbox

    def done(r):
        if r.pending() or inbox:
            return False
        if r.halted(0):
            return True
        return r.level(TX) == 1 and r.m.cycle - r.trace[-1][0] >= idle

    rig.run(until=done, limit=budget(packets, clk_hz))
    return rig, packets


_RUNS = {}


def fw_run(clk_hz):
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware under judgement)" % pj.fw_path(FW))
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run_fw(clk_hz)
    return _RUNS[clk_hz]


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware under judgement)" % pj.fw_path(FW))


# ---------------------------------------------------------------- tests

def check_timing_plain(path):
    """keyerasm --check-timing with no -D (the file's own CLK_HZ)."""
    import subprocess
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_dmx512_fits(clk_hz):
    """At most 256 words; --check-timing clean with no -D and at 60 and 50
    MHz, with no LATE, UNBOUNDED or LIMIT line even waived (CI refuses them;
    waived WAITS lines are allowed)."""
    need_fw()
    if clk_hz is None:
        ok, report = check_timing_plain(pj.fw_path(FW))
    else:
        _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
        assert words <= 256
        ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(w in ln for w in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_dmx512_decodes(clk_hz, tmp_path):
    rig, sent = fw_run(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "dmx.vcd", {"dmx": TX}))
    assert not problems, problems[:5]
    assert got == sent, "sent %s\nsigrok read %s" % (show(sent), show(got))


def test_dmx512_timing():
    for clk in pj.CLOCKS:
        rig, sent = fw_run(clk)
        probs, counts = timing(rig.edges(TX), clk, rig.m.cycle)
        assert not probs, "%d MHz: %s" % (clk // 10**6, probs[:5])
        assert counts == [len(d) + 1 for _, d in sent], \
            "%d MHz: slots per packet %s, sent %s" % (clk // 10**6, counts, [len(d) + 1 for _, d in sent])
        other = [p for p in range(24) if p not in (TX, 16, 17) and len(rig.edges(p)) > 1]
        assert not other, "%d MHz: pins other than uo5 change: %s" % (clk // 10**6, other)


@pj.need_sigrok()
def test_dmx512_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, sent = fw_run(clk)
    e = rig.edges(TX)
    broken = pj.invert(e, *data_bit_window(e, clk))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"dmx": TX}, edges={"dmx": broken}))
    assert got != sent


def data_bit_window(e, clk):
    """[c0, c1) of data bit 0 of the first data slot of the first packet."""
    T = bit_cycles(clk)
    brk = next(i for i, (c, v) in enumerate(e) if v == 0 and c > 0 and i + 1 < len(e) and e[i + 1][0] - c >= 11 * T)
    s0 = next(c for c, v in e[brk + 2:] if v == 0)                   # the start code's start bit
    s1 = next(c for c, v in e if v == 0 and c >= s0 + 10.5 * T)       # slot 1's start bit
    return int(s1 + T), int(s1 + 2 * T)


@pj.need_sigrok()
@pytest.mark.parametrize("variant", [dict(), dict(brk=176, mab=20, mtbs=6, first=200)])
def test_dmx512_selfcheck_model(variant, tmp_path):
    clk = pj.CLOCKS[0]
    sent = messages()
    edges, t_end = model_edges(sent, clk, **variant)
    probs, counts = timing(edges, clk, t_end)
    assert not probs, probs[:5]
    assert counts == [len(d) + 1 for _, d in sent]
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"dmx": edges}, t_end))
    assert not problems, problems[:5]
    assert got == sent
    broken = pj.invert(edges, *data_bit_window(edges, clk))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"dmx": broken}, t_end))
    assert got != sent


def test_dmx512_selfcheck_timing_limits():
    """The timing check refuses a waveform just outside each limit."""
    clk = pj.CLOCKS[0]
    sent = messages()[:3]
    for bad, what in ((dict(brk=90), "BREAK"), (dict(mab=10), "MAB"), (dict(b2b=1190), "BREAK to BREAK"),
                      (dict(mtbs=120), "between slots"), (dict(first=8), "first BREAK")):
        edges, t_end = model_edges(sent, clk, **bad)
        probs, _ = timing(edges, clk, t_end)
        assert any(what in p for p in probs), (bad, probs[:3])
    # one and a half stop bits after the first start code
    edges, t_end = model_edges(sent, clk)
    probs, _ = timing(_squeeze_stop(edges, clk), clk, t_end)
    assert any("two stop bits" in p for p in probs), probs[:3]


def _squeeze_stop(edges, clk):
    """A copy with everything after the first start code moved half a bit
    earlier (the start code keeps 1.5 stop bits)."""
    T = bit_cycles(clk)
    brk = next(i for i, (c, v) in enumerate(edges) if v == 0 and c > 0)
    s0 = next(c for c, v in edges[brk + 2:] if v == 0)
    cut = s0 + 10.5 * T
    shift = int(round(0.5 * T))
    return [(c if c < cut else c - shift, v) for c, v in edges]


@pj.need_sigrok()
def test_dmx512_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"dmx": TX}))
    assert got != sent


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = (0x00, bytes([0x4B, 0x65, 0x79, 0x00, 0xFF, 0x80, 0x01, 0x7F, 0x55, 0xAA, 0x10, 0xEF]))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one packet
    of 12 slots. DMX512's rate is fixed (250 kbaud), so the bench cannot use
    a slower line; at 1 MS/s the analyser takes 4 samples a bit."""
    clk = clk_hz
    sc, data = RTL_MSG

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dmx": TX}))
        assert not problems, problems[:5]
        assert got == [RTL_MSG], "sent %s, sigrok read %s" % (show([RTL_MSG]), show(got))

    cycles = us_cycles(clk, 100 + BREAK_MAX + MAB_MAX + 44 * (len(data) + 1) + MTBS_MAX * len(data) + 200)
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes([RTL_MSG]), models=[],
                cycles=cycles, pins={"dmx": TX}, check=check)


class _Recording:
    """A recording offered the way tools/bench_catalogue.py's CaptureRig
    offers one: edges in cycles, vcd(), ns, cycles, clk_hz."""

    def __init__(self, edges, clk_hz, t_end):
        self.clk_hz, self._e, self.cycle = clk_hz, edges, t_end

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        return list(self._e)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, {n: self._e for n in pins}, self.cycle, res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("where", ["rtl", "bench"])
def test_dmx512_selfcheck_rtl_check(where):
    """rtl_case()'s check on the judge's own waveform of the RTL message: at
    RTL_CLK_HZ, and as the bench records it (50 MHz board, 1 MS/s analyser,
    so every edge moved to the next whole microsecond, after a lead of
    reset-low line); a broken copy fails."""
    clk = RTL_CLK_HZ if where == "rtl" else 50_000_000
    case = rtl_case(clk)
    edges, t_end = model_edges([RTL_MSG], clk)
    if where == "bench":
        lead = us_cycles(clk, 5000)
        q = us_cycles(clk, 1)
        edges = [(0, 0)] + [(lead + -(-c // q) * q, v) for c, v in edges[1:]]
        t_end += lead
    case["check"](_Recording(edges, clk, t_end))
    broken = pj.invert(edges, *data_bit_window(edges, clk))
    with pytest.raises(AssertionError):
        case["check"](_Recording(broken, clk, t_end))


@pj.need_sigrok()
def test_dmx512_rtl_case():
    """rtl_case() on the golden model at RTL_CLK_HZ, the way
    test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
