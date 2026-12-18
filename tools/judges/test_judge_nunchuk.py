"""Judge for catalogue protocol T2-15, `nunchuk` (Nintendo Wii Nunchuk),
tier 2: sigrok's `nunchuk` decoder stacked on `i2c`.

Keyer plays the Nunchuk: an I2C target (slave) at 7-bit address 0x52 on
SDA = uio4 (pin 4, open drain) and SCL = uio5 (pin 5, input only). The
judge plays the controller (the Wii Remote's side) with a Python model that
drives SCL and its own SDA bits through the pads' pull-ups (wired AND):
one write of 0x40 0x00 (the init the decoder expects), then reads of six
bytes, each answered with the next six bytes of thread 0's inbox. Every
byte the controller writes to 0x52 goes to thread 0's outbox.

The decoder's register counter is not reset between reads (pd.py:
handle_reg_0x05 sets `reg = 0`, then decode() increments it to 1), so only
the first read after the decoder starts is labelled SX..BZ. The judge
therefore cuts the recording at the bus-free time after every STOP and
decodes each transaction on its own, through both layers.

TASK.md is the writer's sheet; facts.md has the sources.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "nunchuk.s"
SDA = 4                    # uio4, pin 4
SCL = 5                    # uio5, pin 5
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x52                # KT15.1
INIT = [0x40, 0x00]        # KT15.5: the only write the decoder accepts without a warning
STACK = ["i2c:scl=scl:sda=sda", "nunchuk"]

# The controller's bus timing in ns. FAST: 400 kHz Fast-mode (KT15.3, KT15.10),
# every figure at or above UM10204 Table 11's Fast-mode minimum. STD: 100 kHz
# Standard-mode, used by rtl_case (the RTL run and the 1 MS/s bench).
FAST = dict(tlow=1400, thigh=1100, thd_sta=700, tsu_sto=700, tdat=700, tbuf=20000, t0=50000,
            tvd=900, tail=20000)
STD = dict(tlow=5000, thigh=5000, thd_sta=5000, tsu_sto=5000, tdat=2500, tbuf=50000, t0=50000,
           tvd=3450, tail=50000)
SLAVE_NS = 200             # the ideal target of the self-check answers 200 ns after SCL falls


def reports(n=6, seed=15):
    rng = random.Random(seed)
    return [bytes(rng.randrange(256) for _ in range(6)) for _ in range(n)]


def decode_traffic(reps):
    """The decode runs: the init write, then one six-byte read per report."""
    return [("w", ADDR, INIT)] + [("r", ADDR, r) for r in reps]


def timing_traffic(reps):
    """The timing run: also the newer init writes, a conversion request, and
    two transactions to other addresses that the target must ignore."""
    return ([("w", ADDR, INIT), ("w", 0x53, []), ("r", ADDR, reps[0]),
             ("w", ADDR, [0xF0, 0x55]), ("w", ADDR, [0xFB, 0x00]), ("r", 0x29, b""),
             ("w", ADDR, [0x00])] + [("r", ADDR, r) for r in reps[1:]])


# ---------------------------------------------------------------- the bus

def build(traffic, clk_hz, tm):
    """The controller's schedule and the ideal target's answers, in cycles.

    Returns dict(m_scl, m_sda, s_sda: [(cycle, level)] edge lists from cycle
    0; cells: [(fall, rise, next_fall, owner, value)] per SCL pulse, owner
    'm' (controller drives SDA) or 's' (target); trans: [(start, stop)]
    cycles of each START and STOP; end: the run length; written: the bytes
    a correct target puts in its outbox)."""
    cy = lambda ns: int(round(ns * clk_hz / 1e9))  # noqa: E731
    m_scl, m_sda, s_sda = [(0, 1)], [(0, 1)], [(0, 1)]
    cells, trans, written = [], [], []
    t = cy(tm["t0"])

    def put(lst, c, v):
        if lst[-1][1] != v:
            lst.append((c, v))

    for kind, addr, data in traffic:
        ours = addr == ADDR
        bits = []                                   # (owner, value) per SCL pulse
        a = (addr << 1) | (1 if kind == "r" else 0)
        bits += [("m", (a >> (7 - i)) & 1) for i in range(8)]
        bits.append(("s", 0 if ours else 1))
        if ours and kind == "w":
            for b in data:
                bits += [("m", (b >> (7 - i)) & 1) for i in range(8)] + [("s", 0)]
                written.append(b)
        elif ours:
            for k, b in enumerate(data):
                bits += [("s", (b >> (7 - i)) & 1) for i in range(8)]
                bits.append(("m", 0 if k < len(data) - 1 else 1))     # ACK, NACK on the last
        start = t
        put(m_sda, t, 0)                            # START: SDA falls, SCL high
        fall = t + cy(tm["thd_sta"])
        for owner, v in bits:
            put(m_scl, fall, 0)
            put(s_sda, fall + cy(SLAVE_NS), v if owner == "s" else 1)
            put(m_sda, fall + cy(tm["tdat"]), v if owner == "m" else 1)
            rise = fall + cy(tm["tlow"])
            put(m_scl, rise, 1)
            nxt = rise + cy(tm["thigh"])
            cells.append((fall, rise, nxt, owner, v))
            fall = nxt
        put(m_scl, fall, 0)                         # STOP: SDA low, SCL up, SDA up
        put(s_sda, fall + cy(SLAVE_NS), 1)
        put(m_sda, fall + cy(tm["tdat"]), 0)
        rise = fall + cy(tm["tlow"])
        put(m_scl, rise, 1)
        stop = rise + cy(tm["tsu_sto"])
        put(m_sda, stop, 1)
        trans.append((start, stop))
        t = stop + cy(tm["tbuf"])
    end = trans[-1][1] + cy(tm["tail"])
    return dict(m_scl=m_scl, m_sda=m_sda, s_sda=s_sda, cells=cells, trans=trans, end=end,
                written=written)


def wired_and(*lists):
    """The level of a line several open-drain drivers share."""
    pts = sorted({c for lst in lists for c, _ in lst})
    out, idx, cur = [], [0] * len(lists), [lst[0][1] for lst in lists]
    for c in pts:
        for k, lst in enumerate(lists):
            while idx[k] < len(lst) and lst[idx[k]][0] <= c:
                cur[k] = lst[idx[k]][1]
                idx[k] += 1
        v = min(cur)
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


def controller(sched):
    """The controller as a Rig model: drives SCL and its SDA bits through
    set_ext (the pad pull-ups make a released line high)."""
    ev = sorted([(c, SCL, v) for c, v in sched["m_scl"]] + [(c, SDA, v) for c, v in sched["m_sda"]])
    state = {"i": 0}

    def model(rig):
        i = state["i"]
        while i < len(ev) and ev[i][0] <= rig.cycle:
            rig.set_ext(ev[i][1], ev[i][2])
            i += 1
        state["i"] = i
    return model


class Watch:
    """A Rig model that records the core's drive of SDA and SCL (uio_oe,
    uio_out) at every cycle the drive changes."""

    def __init__(self):
        self.sda = [(0, 0)]          # (cycle, 1 if the core pulls SDA low)
        self.faults = []

    def __call__(self, rig):
        m = rig.m
        oe, out = m.uio_oe, m.uio_out
        d = (oe >> SDA) & 1
        if d != self.sda[-1][1]:
            self.sda.append((rig.cycle, d))
        if d and (out >> SDA) & 1 and len(self.faults) < 5:
            self.faults.append("cycle %d: the core drives SDA high" % rig.cycle)
        if (oe >> SCL) & 1 and len(self.faults) < 5:
            self.faults.append("cycle %d: the core drives SCL" % rig.cycle)


# ---------------------------------------------------------------- decoding

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def split(scl, sda):
    """Cut points of a recording: the middle of each bus-free gap between a
    STOP (SDA rises while SCL is high) and the next SDA fall. Works on the
    recording alone, so check() can use it on a bench capture."""
    stops = []
    for c, v in sda:
        if c > 0 and v == 1 and level_at(scl, c) == 1:
            stops.append(c)
    cuts = []
    for s in stops:
        nxt = next((c for c, v in sda if c > s and v == 0), None)
        if nxt is not None:
            cuts.append((s + nxt) // 2)
    return cuts


def window(edges, c0, c1):
    """The edges of [c0, c1) shifted to start at 0."""
    out = [(0, level_at(edges, c0))]
    for c, v in edges:
        if c0 < c < c1 and v != out[-1][1]:
            out.append((c - c0, v))
    return out


def decode_all(scl, sda, clk_hz, t_end, tmpdir):
    """[annotations] per transaction: each window between cut points decoded
    on its own through i2c and nunchuk."""
    bounds = [0] + split(scl, sda) + [t_end]
    out = []
    for k, (c0, c1) in enumerate(zip(bounds, bounds[1:])):
        sig = {"scl": window(scl, c0, c1), "sda": window(sda, c0, c1)}
        vcd = pj.write_vcd(os.path.join(str(tmpdir), "w%d.vcd" % k), clk_hz, sig, c1 - c0)
        out.append(pj.decode(vcd, STACK))
    return out


def expect_read(r):
    """What nunchuk/pd.py puts out for a six-byte read (the register row is
    compared as a set of texts: the init annotation starts at the START)."""
    sx, sy = r[0], r[1]
    ax, ay, az = (r[2] << 2) | ((r[5] >> 2) & 3), (r[3] << 2) | ((r[5] >> 4) & 3), \
        (r[4] << 2) | ((r[5] >> 6) & 3)
    bz, bc = r[5] & 1, (r[5] >> 1) & 1
    p = lambda b: "pressed" if b == 0 else "not pressed"  # noqa: E731
    return {
        "regs": ["Analog stick X position: 0x%02X" % sx, "Analog stick Y position: 0x%02X" % sy,
                 "Accelerometer X value bits[9:2]: 0x%03X" % (r[2] << 2),
                 "Accelerometer Y value bits[9:2]: 0x%03X" % (r[3] << 2),
                 "Accelerometer Z value bits[9:2]: 0x%03X" % (r[4] << 2),
                 "Z: %s" % ("" if bz == 0 else "not ") + "pressed",
                 "C: %s" % ("" if bc == 0 else "not ") + "pressed",
                 "Accelerometer X value bits[1:0]: 0x%X" % ((r[5] >> 2) & 3),
                 "Accelerometer Y value bits[1:0]: 0x%X" % ((r[5] >> 4) & 3),
                 "Accelerometer Z value bits[1:0]: 0x%X" % ((r[5] >> 6) & 3)],
        "summary": ["Analog stick: %d/%d, accelerometer: %d/%d/%d, Z: %s, C: %s"
                    % (sx, sy, ax, ay, az, p(bz), p(bc))],
        "i2c": ["Start", "Address read: 52", "ACK"]
        + sum([["Data read: %02X" % b, "ACK" if k < 5 else "NACK"] for k, b in enumerate(r)], [])
        + ["Stop"],
    }


def expect_init():
    return {"regs": ["Nunchuk write: 0x40", "Nunchuk write: 0x00", "Initialize Nunchuk"],
            "summary": [],
            "i2c": ["Start", "Address write: 52", "ACK", "Data write: 40", "ACK", "Data write: 00",
                    "ACK", "Stop"]}


def got(anns):
    """The rows that are compared, and the warnings of both layers."""
    nun = [a for a in anns if a.pd.startswith("nunchuk")]
    i2c = [a for a in anns if a.pd.startswith("i2c")]
    return {
        "regs": sorted(a.text for a in nun if a.row == "Registers"),
        "summary": [a.text for a in nun if a.row == "Summaries"],
        "i2c": [a.text for a in i2c if a.row == "Address/data" and a.text not in ("Read", "Write")],
        "warn": [(a.pd, a.text) for a in anns if a.row == "Warnings"],
    }


def verdict(scl, sda, clk_hz, t_end, reps, tmpdir):
    """None if the recording decodes to the init and the reports, else what
    differs."""
    per = decode_all(scl, sda, clk_hz, t_end, tmpdir)
    want = [expect_init()] + [expect_read(r) for r in reps]
    if len(per) != len(want):
        return "%d transactions (STOP, then a bus-free gap), %d expected" % (len(per), len(want))
    for k, (anns, w) in enumerate(zip(per, want)):
        g = got(anns)
        if g["warn"]:
            return "transaction %d: warnings %s" % (k, g["warn"][:5])
        w = dict(w, regs=sorted(w["regs"]))
        for key in ("i2c", "regs", "summary"):
            if g[key] != w[key]:
                return "transaction %d, %s: sigrok read %s, expected %s" % (k, key, g[key], w[key])
    return None


# ---------------------------------------------------------------- firmware runs

def have_fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist yet: the firmware writer's nunchuk.s is judged here" % p)
    return p


def run_fw(clk_hz, traffic, reps, tm=FAST, path=None):
    sched = build(traffic, clk_hz, tm)
    rig = pj.Rig(path or have_fw(), clk_hz)
    rig.send(b"".join(reps))
    rig.add(controller(sched))
    watch = rig.add(Watch())
    rig.run(cycles=sched["end"])
    return rig, sched, watch


def _fits(clk_hz):
    path = have_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    for text in (report, p.stdout + p.stderr):
        bad = [ln for ln in text.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, "check-timing lines CI refuses (waived or not): %s" % bad
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nunchuk_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nunchuk_decodes(clk_hz, tmp_path):
    reps = reports()
    rig, sched, watch = run_fw(clk_hz, decode_traffic(reps), reps)
    v = verdict(rig.edges(SCL), rig.edges(SDA), clk_hz, sched["end"], reps, tmp_path)
    assert v is None, v
    assert rig.out[0] == INIT, "outbox %s, the controller wrote %s" % (rig.out[0], INIT)


def timing_faults(rig, sched, watch, tm):
    """The limits sigrok does not check (TASK.md, timing), on the recording."""
    faults = list(watch.faults)
    vd = rig.cycles(tm["tvd"])
    cells = sched["cells"]
    scl = rig.edges(SCL)
    falls = [c for c, v in scl if v == 0 and c > 0]
    # 1. every change of the core's SDA drive comes after an SCL fall, while
    #    SCL is low, at most tVD later
    for c, d in watch.sda[1:]:
        f = max((x for x in falls if x < c), default=None)
        if f is None or level_at(scl, c) != 0 or c - f > vd:
            faults.append("SDA drive %s at cycle %d: %s" % (
                "on" if d else "off", c, "no SCL fall before it" if f is None else
                "%.0f ns after SCL fell (SCL %s)" % (rig.ns(c - f), "low" if level_at(scl, c) == 0 else "high")))
    # 2. the core drives SDA only in its own cells, and there to the value
    #    a correct target sends; never around START and STOP
    drv = watch.sda

    def driven(c):
        return level_at(drv, c)
    for fall, rise, nxt, owner, v in cells:
        want = (1 - v) if owner == "s" else 0
        if driven(rise) != want:
            faults.append("SCL pulse at cycle %d (%s cell, value %d): the core %s SDA" % (
                rise, "target" if owner == "s" else "controller", v, "pulls" if driven(rise) else "releases"))
    for s, p in sched["trans"]:
        if driven(s) or driven(p):
            faults.append("the core pulls SDA at the START or STOP of cycle %d" % s)
    # 3. the outbox carries exactly the bytes written to 0x52
    if rig.out[0] != sched["written"]:
        faults.append("outbox %s, written to 0x52: %s" % (rig.out[0], sched["written"]))
    return faults


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nunchuk_timing(clk_hz):
    reps = reports(4, seed=150)
    rig, sched, watch = run_fw(clk_hz, timing_traffic(reps), reps)
    faults = timing_faults(rig, sched, watch, FAST)
    assert not faults, faults[:8]


@pj.need_sigrok()
def test_nunchuk_broken(tmp_path):
    clk = pj.CLOCKS[0]
    reps = reports()
    rig, sched, _ = run_fw(clk, decode_traffic(reps), reps)
    sda = rig.edges(SDA)
    os.makedirs(tmp_path / "ok")              # FB-013: the folder was never made
    assert verdict(rig.edges(SCL), sda, clk, sched["end"], reps, tmp_path / "ok") is None
    broken = broken_sda(sda, sched, clk)
    os.makedirs(tmp_path / "b")
    assert verdict(rig.edges(SCL), broken, clk, sched["end"], reps, tmp_path / "b") is not None


def broken_sda(sda, sched, clk):
    """SDA inverted through one SCL pulse: the first data bit of the first
    report (from just after the SCL fall before it to just after the next)."""
    first_read = [c for c in sched["cells"] if c[3] == "s" and c[0] > sched["trans"][1][0]]
    cell = first_read[1]                      # [0] is the address ACK
    eps = int(clk * 50e-9)
    return pj.invert(sda, cell[0] + eps, cell[2] + eps)


# ---------------------------------------------------------------- self-checks

@pj.need_sigrok()
@pytest.mark.parametrize("tm", [FAST, STD], ids=["fast", "standard"])
def test_nunchuk_selfcheck_model(tm, tmp_path):
    """The judge's own waveform (controller and an ideal target, wired AND)
    passes the decode check; a broken copy fails."""
    clk = pj.CLOCKS[0]
    reps = reports()
    sched = build(decode_traffic(reps), clk, tm)
    scl, sda = sched["m_scl"], wired_and(sched["m_sda"], sched["s_sda"])
    os.makedirs(tmp_path / "ok")
    v = verdict(scl, sda, clk, sched["end"], reps, tmp_path / "ok")
    assert v is None, v
    os.makedirs(tmp_path / "b")
    assert verdict(scl, broken_sda(sda, sched, clk), clk, sched["end"], reps, tmp_path / "b") is not None


class _Fake:
    """Enough of a Rig for timing_faults on the judge's own waveform."""

    def __init__(self, clk, scl, sda, out):
        self.clk_hz, self._e, self.out = clk, {SCL: scl, SDA: sda}, {0: out}

    def edges(self, pin):
        return self._e[pin]

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


def test_nunchuk_selfcheck_timing():
    """The ideal target meets the timing check; one that answers late, one
    that acknowledges another address and one that drops a written byte do
    not."""
    clk = pj.CLOCKS[0]
    reps = reports(4, seed=150)
    sched = build(timing_traffic(reps), clk, FAST)
    w = Watch()
    w.sda = [(c, 1 - v) for c, v in sched["s_sda"]]
    sda = wired_and(sched["m_sda"], sched["s_sda"])
    rig = _Fake(clk, sched["m_scl"], sda, sched["written"])
    assert timing_faults(rig, sched, w, FAST) == []
    late = Watch()
    late.sda = [(c + (rig.cycles(1000) if c else 0), d) for c, d in w.sda]
    assert timing_faults(rig, sched, late, FAST)
    greedy = Watch()                          # also acknowledges 0x53
    cells = [c for c in sched["cells"] if c[3] == "s"]
    s1 = sched["trans"][1]
    ack = next(c for c in cells if c[0] > s1[0])
    extra = sorted(w.sda + [(ack[0] + rig.cycles(200), 1), (ack[2] + rig.cycles(200), 0)])
    greedy.sda = [x for k, x in enumerate(extra) if k == 0 or x[1] != extra[k - 1][1]]
    assert timing_faults(rig, sched, greedy, FAST)
    short = _Fake(clk, sched["m_scl"], sda, sched["written"][:-1])
    assert timing_faults(short, sched, w, FAST)


@pj.need_sigrok()
def test_nunchuk_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    reps = reports()
    rig, sched, watch = run_fw(clk, decode_traffic(reps), reps, path=str(null))
    assert verdict(rig.edges(SCL), rig.edges(SDA), clk, sched["end"], reps, tmp_path) is not None
    assert timing_faults(rig, sched, watch, FAST)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: the init write and one read,
    at 100 kHz Standard-mode timing (slow enough for the bench analyser's
    1 MS/s). About 1 ms of bus: 61,000 cycles at 60 MHz."""
    clk = int(clk_hz)
    rep = bytes([0x7F, 0x83, 0xA5, 0x5A, 0xC3, 0x96])
    tm = dict(STD, tbuf=20000, tail=20000)
    sched = build(decode_traffic([rep]), clk, tm)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            scl, sda = rig.edges(SCL), rig.edges(SDA)
            t_end = max(sched["end"], scl[-1][0] + 1, sda[-1][0] + 1)
            v = verdict(scl, sda, rig.clk_hz, t_end, [rep], d)
        assert v is None, v

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(rep), models=[controller(sched)],
                cycles=sched["end"], pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_nunchuk_rtl_case():
    case = rtl_case()
    rig = pj.Rig(have_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
