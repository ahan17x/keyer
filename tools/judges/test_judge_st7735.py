"""Judge for catalogue protocol 20, `st7735`: the Sitronix ST7735 TFT
controller's 4-line serial interface (CSX, SCL, SDA, D/CX), written by
Keyer as the microcontroller and read by sigrok's `st7735` decoder.

Keyer is the host side: it writes command bytes (D/CX low) and parameter
bytes (D/CX high) to the display, SPI mode 0, MSB first. The firmware's
writer gets TASK.md; the facts it cites (K20.n) are in facts.md.

Host interface: thread 0's inbox holds transactions `N, CMD, P1 .. PN`
(N = 0..255 parameter bytes). Per transaction the firmware drops CS, sends
CMD with DC low and the N parameters with DC high, raises CS, and then
pushes CMD to its outbox.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "st7735.s"
CS, SCK, MOSI, DC = 4, 21, 22, 23          # uio4 (push-pull), uo5, uo6, uo7
PINS = {"cs": CS, "clk": SCK, "mosi": MOSI, "dc": DC}
SCK_HZ = 1_000_000                          # the firmware's default (TASK.md)
BENCH_SCK_HZ = 125_000                      # rtl_case: 8 AD3 samples per SCK period at 1 MS/s
STACK = ["st7735:cs=cs:clk=clk:mosi=mosi:dc=dc"]
TOL = 2                                     # cycles, on every SCK half period inside a byte

# datasheet minima (K20.8 to K20.11), in ns; the rules on H imply them all
T_SCYCW, T_SHW, T_SLW = 66, 30, 30
T_CSS, T_CSH, T_CHW = 15, 15, 40
T_SDS, T_SDH, T_DCH = 10, 10, 10


def half(clk_hz, sck_hz=SCK_HZ):
    """H, the SCK half period in cycles, as the firmware computes it."""
    return clk_hz // (2 * sck_hz)


def transactions(seed=20, n=6):
    """[(cmd, params)]: frames of 1 to 8 random bytes, a command and 0 to 7
    parameters; one frame of each extreme length is always among them."""
    rng = random.Random(seed)
    lens = [1, 8] + [rng.randrange(1, 9) for _ in range(n - 2)]
    rng.shuffle(lens)
    out = []
    for k in lens:
        out.append((rng.randrange(256), bytes(rng.randrange(256) for _ in range(k - 1))))
    return out


def inbox(trs):
    out = []
    for cmd, params in trs:
        out += [len(params), cmd] + list(params)
    return out


def expected(trs):
    """The decoder's view: [('C' or 'D', byte), ...]."""
    out = []
    for cmd, params in trs:
        out.append(("C", cmd))
        out += [("D", b) for b in params]
    return out


# ---------------------------------------------------------------- model

def model_edges(trs, clk_hz, sck_hz=SCK_HZ, tight=False):
    """The judge's own waveform: {name: [(cycle, level)]} and t_end.

    Nominal: every change sits on a grid of H; MOSI changes with the falling
    edge, DC and CS one H away from the nearest SCK edge. `tight` puts
    every change at the limit TASK.md allows: SCK high H + TOL and low
    H - TOL inside a byte, MOSI changing H/2 before the rising edge, DC and
    CS H/2 from the byte's first rising and last falling edges, CS high
    for H between transactions."""
    h = half(clk_hz, sck_hz)
    q = h // 2
    ev = {n: [] for n in PINS}
    lv = {"cs": 1, "clk": 0, "mosi": 0, "dc": 0}

    def put(name, t, v):
        ev[name].append((t, v))

    t = 2 * h
    for cmd, params in trs:
        bytes_ = [(0, cmd)] + [(1, p) for p in params]
        # CS falls; the first byte's DC and MOSI with it (nominal) or later
        put("cs", t, 0)
        first = True
        for dc, b in bytes_:
            if tight:
                tdc = t if first else t + q          # H/2 after the last falling edge
                put("dc", tdc, dc)
                trise = tdc + q                      # H/2 before the first rising edge
            else:
                tdc = t if first else t + h
                put("dc", tdc, dc)
                trise = tdc + h
            first = False
            for i in range(8):
                bit = (b >> (7 - i)) & 1
                put("mosi", trise - (q if tight else h), bit)
                hi = h + TOL if tight else h
                lo = h - TOL if tight else h
                put("clk", trise, 1)
                put("clk", trise + hi, 0)
                t = trise + hi
                trise = t + lo
        # t is the last falling edge
        tcs = t + (q if tight else h)
        put("cs", tcs, 1)
        t = tcs + h if tight else tcs + 2 * h
    t_end = t + 2 * h
    out = {}
    for name in PINS:
        e = [(0, lv[name])]
        for c, v in sorted(ev[name], key=lambda x: x[0]):
            if e[-1][0] == c:
                e[-1] = (c, v)
            elif e[-1][1] != v:
                e.append((c, v))
        # merge repeats created by the overwrite above
        m = [e[0]]
        for c, v in e[1:]:
            if v != m[-1][1]:
                m.append((c, v))
        out[name] = m
    return out, t_end


def sample(edges, t_end, step, phase):
    """An edge list as a logic analyser sampling every `step` cycles from
    `phase` would record it (the bench's 1 MS/s, a sample-and-hold)."""
    out = []
    i = 0
    v = edges[0][1]
    t = phase
    while t < t_end:
        while i < len(edges) and edges[i][0] <= t:
            v = edges[i][1]
            i += 1
        if not out or out[-1][1] != v:
            out.append((0 if not out else t, v))
        t += step
    return out


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(seq, problems): [('C' or 'D', byte)] as sigrok's st7735 decoder reads
    them (its command and data annotation classes share one row, so each
    class is fetched with its own -A filter), and a list of problems: any
    annotation outside the decoder's three rows or naming a warning or
    error, and Bits annotations that do not make whole bytes."""
    seq = []
    for cls, tag in (("command", "C"), ("data", "D")):
        for a in pj.decode(vcd, STACK, ann="st7735=" + cls):
            seq.append((a.start, tag, int(a.text, 16)))
    seq.sort()
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row not in ("Bits", "Fields", "Descriptions")
                or "arning" in a.text or "rror" in a.text]
    bits = len(pj.texts(anns, "Bits"))
    if bits != 8 * len(seq):
        problems.append("%d Bits annotations for %d bytes" % (bits, len(seq)))
    return [(t, b) for _, t, b in seq], problems


def show(seq):
    return " ".join("%s%02X" % (t, b) for t, b in seq)


# ---------------------------------------------------------------- timing

def timing_problems(sig, clk_hz, sck_hz=SCK_HZ, sizes=None):
    """The rules of TASK.md and the datasheet minima on {name: edges} in
    cycles; `sizes` is the number of bytes each transaction should have
    (one CS-low window each). Returns a list of problems (empty: pass)."""
    h = half(clk_hz, sck_hz)
    q = h // 2
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    probs = []
    ch = lambda name, v: [c for c, x in sig[name][1:] if x == v]  # noqa: E731
    rises, falls = ch("clk", 1), ch("clk", 0)
    if sig["clk"][0][1] != 0:
        probs.append("SCK does not idle low")
    pulses = list(zip(rises, falls))
    if len(rises) != len(falls) or any(f <= r for r, f in pulses):
        probs.append("SCK ends high")
        return probs
    # CS-low windows
    cs = sig["cs"]
    wins = []
    start = 0 if cs[0][1] == 0 else None
    for c, v in cs[1:]:
        if v == 0:
            start = c
        elif start is not None:
            wins.append((start, c))
            start = None
    if start is not None:
        wins.append((start, None))
    groups = []
    for a, b in wins:
        g = [(r, f) for r, f in pulses if r > a and (b is None or f < b)]
        if not g:
            continue
        if b is None:
            probs.append("CS is still low at the end of the recording")
            b = g[-1][1] + h
        groups.append((a, b, g))
    inside = sum(len(g) for _, _, g in groups)
    if inside != len(pulses):
        probs.append("%d SCK pulses outside a CS-low window" % (len(pulses) - inside))
    edges_in = lambda name, lo, hi: [c for c, _ in sig[name][1:] if lo < c < hi]  # noqa: E731
    got_sizes = []
    for k, (a, b, g) in enumerate(groups):
        if len(g) % 8:
            probs.append("CS window at cycle %d has %d SCK pulses, not whole bytes" % (a, len(g)))
            continue
        got_sizes.append(len(g) // 8)
        if g[0][0] - a < q or ns(g[0][0] - a) < T_CSS:
            probs.append("CS falls %d cycles before the first rising edge (H/2 = %d)" % (g[0][0] - a, q))
        if b - g[-1][1] < q or ns(b - g[-1][1]) < T_CSH:
            probs.append("CS rises %d cycles after the last falling edge (H/2 = %d)" % (b - g[-1][1], q))
        if k and (a - groups[k - 1][1] < h or ns(a - groups[k - 1][1]) < T_CHW):
            probs.append("CS high for %d cycles before cycle %d (H = %d)" % (a - groups[k - 1][1], a, h))
        for j in range(0, len(g), 8):
            byte = g[j:j + 8]
            for i, (r, f) in enumerate(byte):
                # MOSI and DC are held to the falling edge, so the high time
                # is also their hold after the rising edge (TSDH, TDCH)
                if abs((f - r) - h) > TOL or ns(f - r) < max(T_SHW, T_SDH, T_DCH):
                    probs.append("SCK high %d cycles at %d (H = %d)" % (f - r, r, h))
                if i < 7:
                    lo = byte[i + 1][0] - f
                    if abs(lo - h) > TOL or ns(lo) < T_SLW or ns(byte[i + 1][0] - r) < T_SCYCW:
                        probs.append("SCK low %d cycles inside a byte at %d (H = %d)" % (lo, f, h))
                bad = edges_in("mosi", r - q, f)
                if bad or ns(r - max([c for c, _ in sig["mosi"] if c <= r])) < T_SDS:
                    probs.append("MOSI changes at %s, inside (%d, %d): rising edge %d minus H/2, to "
                                 "its falling edge" % (bad, r - q, f, r))
            if j and byte[0][0] - g[j - 1][1] < h - TOL:
                probs.append("SCK low %d cycles between bytes at %d" % (byte[0][0] - g[j - 1][1], g[j - 1][1]))
            bad = edges_in("dc", byte[0][0] - q, byte[-1][1] + q)
            if bad:
                probs.append("DC changes at %s, inside (%d, %d): H/2 around the byte" %
                             (bad, byte[0][0] - q, byte[-1][1] + q))
    if sizes is not None and got_sizes != list(sizes):
        probs.append("bytes per CS window %s, sent %s" % (got_sizes, list(sizes)))
    return probs


def sizes(trs):
    return [1 + len(p) for _, p in trs]


# ---------------------------------------------------------------- running

def budget(trs, clk_hz, sck_hz=SCK_HZ):
    """Cycles the judge runs: 1000, then 11 SCK periods a byte and 4 a
    transaction (TASK.md)."""
    h = half(clk_hz, sck_hz)
    return 1000 + sum(22 * h * (1 + len(p)) + 8 * h for _, p in trs)


def run_fw(clk_hz, trs, path=None, sck_hz=SCK_HZ):
    sym = {} if sck_hz == SCK_HZ else {"SCK_HZ": sck_hz}
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, sym)
    rig.send(inbox(trs))
    rig.run(cycles=budget(trs, clk_hz, sck_hz))
    return rig


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware is the writer's hand-in; set KEYER_FW_DIR)"
                    % pj.fw_path(FW))


def sig_of(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz,sck_hz", [(60_000_000, SCK_HZ), (50_000_000, SCK_HZ),
                                           (60_000_000, BENCH_SCK_HZ), (50_000_000, BENCH_SCK_HZ)])
def test_st7735_fits(clk_hz, sck_hz):
    need_fw()
    sym = {} if sck_hz == SCK_HZ else {"SCK_HZ": sck_hz}
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, sym)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz, sym)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_st7735_decodes(clk_hz, tmp_path):
    need_fw()
    trs = transactions()
    rig = run_fw(clk_hz, trs)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert not problems, problems[:5]
    assert got == expected(trs), "sent %s\nsigrok read %s" % (show(expected(trs)), show(got))
    assert rig.out[0] == [c for c, _ in trs], "outbox %s, commands %s" % (rig.out[0], [c for c, _ in trs])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_st7735_timing(clk_hz):
    need_fw()
    trs = transactions()
    rig = run_fw(clk_hz, trs)
    probs = timing_problems(sig_of(rig), clk_hz, sizes=sizes(trs))
    assert not probs, probs[:8]


@pj.need_sigrok()
def test_st7735_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    trs = transactions()
    rig = run_fw(clk, trs)
    sig = sig_of(rig)
    r = [c for c, v in sig["clk"][1:] if v == 1]
    f = [c for c, v in sig["clk"][1:] if v == 0]
    assert len(r) >= 8, "no byte on SCK"
    # bit 2 of the first byte on MOSI; then DC over the whole first byte
    broken = pj.invert(sig["mosi"], f[1], f[2])
    got, _ = decoded(rig.vcd(tmp_path / "b1.vcd", PINS, edges={"mosi": broken}))
    assert got != expected(trs)
    broken = pj.invert(sig["dc"], r[0] - 1, f[7] + 1)
    got, _ = decoded(rig.vcd(tmp_path / "b2.vcd", PINS, edges={"dc": broken}))
    assert got != expected(trs)


@pj.need_sigrok()
@pytest.mark.parametrize("tight", [False, True])
def test_st7735_selfcheck_model(tight, tmp_path):
    clk = pj.CLOCKS[0]
    trs = transactions()
    sig, t_end = model_edges(trs, clk, tight=tight)
    assert timing_problems(sig, clk, sizes=sizes(trs)) == []
    assert t_end <= budget(trs, clk), "the model needs more than the run gives the firmware"
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end))
    assert not problems and got == expected(trs), (problems, show(got))
    # broken copies: one MOSI bit, and DC over the first byte
    r = [c for c, v in sig["clk"][1:] if v == 1]
    f = [c for c, v in sig["clk"][1:] if v == 0]
    b = dict(sig, mosi=pj.invert(sig["mosi"], r[2] - 1, f[2]))
    got, _ = decoded(pj.write_vcd(tmp_path / "b1.vcd", clk, b, t_end))
    assert got != expected(trs)
    b = dict(sig, dc=pj.invert(sig["dc"], r[0] - 1, f[7] + 1))
    got, _ = decoded(pj.write_vcd(tmp_path / "b2.vcd", clk, b, t_end))
    assert got != expected(trs)


@pj.need_sigrok()
def test_st7735_selfcheck_limits(tmp_path):
    """Why the DC and CS rules exist: the decoder reads DC and CS at the
    eighth falling edge, so a DC change or a CS rise on that edge (in the
    same nanosecond) misreads the byte, and the timing check rejects both.
    And the bench: the rtl_case message at its SCK rate, sampled at 1 MS/s
    at several phases, still decodes."""
    clk = pj.CLOCKS[0]
    trs = [(0x2A, b"\x00\x02"), (0x2C, b"\xF8")]
    sig, t_end = model_edges(trs, clk)
    f = [c for c, v in sig["clk"][1:] if v == 0]
    # DC rises on the command's eighth falling edge instead of H later
    dc = [(c if c != f[7] + half(clk) else f[7], v) for c, v in sig["dc"]]
    got, _ = decoded(pj.write_vcd(tmp_path / "l1.vcd", clk, dict(sig, dc=dc), t_end))
    assert got != expected(trs), "the decoder took DC on the falling edge after all"
    assert timing_problems(dict(sig, dc=dc), clk, sizes=sizes(trs))
    # CS rises on the last falling edge of the first transaction
    cs = [(c if c != f[23] + half(clk) else f[23], v) for c, v in sig["cs"]]
    got, _ = decoded(pj.write_vcd(tmp_path / "l2.vcd", clk, dict(sig, cs=cs), t_end))
    assert got != expected(trs), "the decoder kept a byte whose CS rose on its last edge"
    assert timing_problems(dict(sig, cs=cs), clk, sizes=sizes(trs))
    # the bench: 50 MHz, the bench SCK rate, the tight model, 1 MS/s
    case = rtl_case(50_000_000)
    clk = case["clk_hz"]
    sig, t_end = model_edges(case["trs"], clk, BENCH_SCK_HZ, tight=True)
    step = clk // 1_000_000
    for phase in (0, step // 3, step // 2, step - 1):
        s = {n: sample(e, t_end, step, phase) for n, e in sig.items()}
        got, problems = decoded(pj.write_vcd(tmp_path / ("s%d.vcd" % phase), clk, s, t_end))
        assert not problems and got == expected(case["trs"]), (phase, problems, show(got))


@pj.need_sigrok()
def test_st7735_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    trs = transactions()
    rig = run_fw(pj.CLOCKS[0], trs, str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(trs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, 50 MHz, AD3 at 1 MS/s): two transactions,
    10 inbox bytes, at SCK = 125 kHz (8 samples per SCK period on the
    bench)."""
    trs = [(0x2A, b"\x00\x02\x00\x81"), (0x2C, b"\xF8\x00")]
    msg = expected(trs)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == msg, "sent %s, sigrok read %s" % (show(msg), show(got))

    return dict(fw=FW, clk_hz=clk_hz, symbols={"SCK_HZ": BENCH_SCK_HZ}, inbox=inbox(trs), models=[],
                cycles=budget(trs, clk_hz, BENCH_SCK_HZ), pins=dict(PINS), check=check, trs=trs)


@pj.need_sigrok()
def test_st7735_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
