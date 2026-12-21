"""Judge for T2-20, `pca9571`: Keyer is an NXP PCA9571 8-bit I2C output
expander (TASK.md, facts.md KT20.*). The judge plays the I2C bus master
(and, in the timing test, a second slave at another address) with a Python
model on SCL (uio4) and SDA (uio5); the firmware answers at address 0x25:
it acknowledges, latches every byte written (and puts it in its outbox) and
returns the latch on a read (0xFF after reset).

Checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing with no
  fault and no LATE, UNBOUNDED or LIMIT line (waived or not), also with no -D;
- decodes: sigrok's i2c then pca9571 read exactly the register traffic the
  master sent and the firmware answered, with no warning; outbox compared;
- timing: the slave's SDA drive, per cycle, against the PCA9571 data sheet's
  Standard-mode limits (tVD;DAT, tVD;ACK, hold, set-up), SCL never driven,
  SDA never driven high, silent for other addresses;
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes, a broken
  copy fails; a firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "pca9571.s"
SCL = 4                     # uio4, pad 4 (bench set, F-007)
SDA = 5                     # uio5, pad 5
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x25                 # KT20.1: 7-bit address 0100101 (4Ah with W)
OTHER = (0x24, 0x27, 0x45, 0x65)   # the judge's other slave (timing test only)
STACK = ["i2c:scl=scl:sda=sda", "pca9571"]

# Standard-mode limits, PCA9571 data sheet Table 6 (KT20.6), in ns
T_LOW, T_HIGH, T_PERIOD = 4700, 4000, 10000       # fSCL <= 100 kHz
T_HD_STA, T_SU_STA, T_SU_STO, T_BUF = 4000, 4700, 4000, 4700
T_VD = 3450                 # tVD;DAT and tVD;ACK, maximum
T_SU_DAT = 250              # met by any change within tVD, since tLOW >= 4.7 us

# The judge's master (TASK.md "The bus")
T_FIRST = 50_000            # first START, ns after reset
T_MDAT = 500                # master changes SDA this long after SCL falls
T_TAIL = 50_000             # a run ends this long after the last STOP
T_SLAVE = 300               # the self-check's ideal slave: SDA this long after SCL falls


# ---------------------------------------------------------------- traffic

def W(data, addr=ADDR):
    return (addr, "w", list(data))


def R(n, addr=ADDR, data=None):
    return (addr, "r", list(data) if data is not None else [None] * n)


def messages(seed=20, other=False):
    """Bus messages (START ... STOP; segments after the first follow a
    repeated START). Reads of 0x25 carry None: the expected value is the
    latch. With other=True, messages for the judge's other slave are mixed in."""
    rng = random.Random(seed)

    def rb(n):
        return [rng.randrange(256) for _ in range(n)]

    msgs = [[R(1)],                                     # 0xFF after reset
            [W(rb(rng.randrange(1, 9)))],
            [R(2)],
            [W(rb(1)), R(1)],                           # write, Sr, read
            [W(rb(rng.randrange(1, 9)))],
            [W(rb(rng.randrange(1, 9))), W(rb(2))],     # write, Sr, write
            [R(3)],
            [W([0x00])], [R(1)], [W([0xFF])], [R(1)]]
    if other:
        o = [[W(rb(2), OTHER[0])], [R(2, OTHER[1], rb(2))], [W(rb(1), OTHER[2]), R(1, ADDR)],
             [R(1, OTHER[3], [0x00])], [W([0x00], 0x24)], [W(rb(3)), R(1, OTHER[0], rb(1))]]
        for i, m in enumerate(o):
            msgs.insert(1 + 2 * i, m)
    return msgs


def resolve(msgs):
    """(messages with the 0x25 reads filled in from the latch, the list of
    (kind, byte) pca9571 should show, the bytes written to 0x25)."""
    latch = 0xFF                                        # KT20.4: all ports high at power-on
    out, shown, written = [], [], []
    for m in msgs:
        mm = []
        for addr, rw, data in m:
            if addr == ADDR and rw == "w":
                for b in data:
                    latch = b
                    shown.append(("set", b))
                    written.append(b)
            elif addr == ADDR:
                data = [latch if b is None else b for b in data]   # a given byte: a wrong answer (self-check)
                shown += [("read", b) for b in data]
            mm.append((addr, rw, data))
        out.append(mm)
    return out, shown, bytes(written)


# ---------------------------------------------------------------- the bus

def schedule(msgs, clk_hz, seed=7):
    """The judge's master on the wire, in cycles.

    Returns dict: actions [(cycle, pin, level)] of the judge's own drive
    (master on SCL and SDA, other slave "osda" on SDA; 1 = released), slots
    [(fall, rise, fall_next, owner, value)] for every clocked bit (owner M
    master, O other slave, K Keyer), conds [(cycle, level)] the master's SDA
    edges of START, Sr and STOP, keyer [(cycle, drive)] of an ideal slave
    (1 = pulling SDA low), and end (the run length)."""
    rng = random.Random(seed)
    msgs, _, _ = resolve(msgs)

    def c(ns):
        return int(round(ns * clk_hz / 1e9))

    acts, slots, keyer, conds = [], [], [], []
    t = c(T_FIRST)
    kdrive = [0]

    def kset(cyc, v):
        if v != kdrive[0]:
            keyer.append((cyc, v))
            kdrive[0] = v

    def bit(fall, owner, value):
        """One clocked bit after SCL fell at `fall`: returns the next fall."""
        th = c(rng.uniform(T_HIGH, T_HIGH + 1000))
        tl = max(c(T_LOW), c(T_PERIOD) - th) + c(rng.uniform(0, 500))
        rise = fall + tl
        acts.append((fall + c(T_MDAT), SDA, value if owner == "M" else 1))
        acts.append((fall + c(T_SLAVE), "osda", value if owner == "O" else 1))
        kset(fall + c(T_SLAVE), 1 if (owner == "K" and value == 0) else 0)
        acts.append((rise, SCL, 1))
        acts.append((rise + th, SCL, 0))
        slots.append((fall, rise, rise + th, owner, value))
        return rise + th

    for m in msgs:
        acts.append((t, SDA, 0))                               # START
        conds.append((t, 0))
        fall = t + c(rng.uniform(T_HD_STA + 500, T_HD_STA + 1500))
        acts.append((fall, SCL, 0))
        for si, (addr, rw, data) in enumerate(m):
            if si:                                             # repeated START
                acts.append((fall + c(T_MDAT), SDA, 1))
                kset(fall + c(T_SLAVE), 0)
                acts.append((fall + c(T_SLAVE), "osda", 1))
                rise = fall + c(T_LOW + 500)
                acts.append((rise, SCL, 1))
                sr = rise + c(rng.uniform(T_SU_STA + 300, T_SU_STA + 1300))
                acts.append((sr, SDA, 0))
                conds.append((sr, 0))
                nfall = sr + c(rng.uniform(T_HD_STA + 500, T_HD_STA + 1500))
                acts.append((nfall, SCL, 0))
                fall = nfall
            mine = addr == ADDR
            ab = (addr << 1) | (rw == "r")
            for i in range(7, -1, -1):
                fall = bit(fall, "M", (ab >> i) & 1)
            fall = bit(fall, "K" if mine else "O", 0)          # address ACK
            for k, b in enumerate(data):
                if rw == "w":
                    for i in range(7, -1, -1):
                        fall = bit(fall, "M", (b >> i) & 1)
                    fall = bit(fall, "K" if mine else "O", 0)
                else:
                    for i in range(7, -1, -1):
                        fall = bit(fall, "K" if mine else "O", (b >> i) & 1)
                    fall = bit(fall, "M", 1 if k == len(data) - 1 else 0)   # NACK the last
        acts.append((fall + c(T_MDAT), SDA, 0))                # STOP
        kset(fall + c(T_SLAVE), 0)
        acts.append((fall + c(T_SLAVE), "osda", 1))
        rise = fall + c(T_LOW + 500)
        acts.append((rise, SCL, 1))
        stop = rise + c(rng.uniform(T_SU_STO + 500, T_SU_STO + 1500))
        acts.append((stop, SDA, 1))
        conds.append((stop, 1))
        t = stop + c(rng.uniform(T_BUF + 300, T_BUF + 15000))
    end = (stop if msgs else 0) + c(T_TAIL)
    acts.sort(key=lambda a: a[0])
    return dict(actions=acts, slots=slots, keyer=keyer, conds=conds, end=end)


class Master:
    """The judge's line model (Rig interface only: rig.cycle, rig.set_ext,
    rig.level, rig.cycles): plays the actions of schedule()."""

    def __init__(self, msgs, seed=7):
        self.msgs, self.seed = msgs, seed
        self.sched = None
        self.i = 0
        self.mine = {SCL: 1, SDA: 1}
        self.other = 1

    def __call__(self, rig):
        if self.sched is None:
            self.sched = schedule(self.msgs, rig.cycles(1e9), self.seed)   # cycles per second
        acts = self.sched["actions"]
        while self.i < len(acts) and acts[self.i][0] <= rig.cycle:
            _, pin, v = acts[self.i]
            if pin == "osda":
                self.other = v
            else:
                self.mine[pin] = v
            rig.set_ext(SCL, self.mine[SCL])
            rig.set_ext(SDA, self.mine[SDA] & self.other)
            self.i += 1


class Watch:
    """Records the firmware's drive of SCL and SDA on every change:
    [(cycle, scl driven, sda pulled low, sda driven high)]."""

    def __init__(self):
        self.log = []

    def __call__(self, rig):
        m = rig.m
        oe, out = m.uio_oe, m.uio_out
        st = ((oe >> SCL) & 1, ((oe >> SDA) & 1) & (1 - ((out >> SDA) & 1)),
              ((oe >> SDA) & 1) & ((out >> SDA) & 1))
        if not self.log or self.log[-1][1:] != st:
            # called before the step of cycle c, it sees the drive the step
            # of c - 1 set: the schedule's time of that change is c - 1
            self.log.append((max(rig.cycle - 1, 0),) + st)


def model_edges(msgs, clk_hz, seed=7):
    """The judge's own waveform: the master's schedule with an ideal
    PCA9571. ({scl, sda} edges, keyer drive edges, schedule)."""
    s = schedule(msgs, clk_hz, seed)
    lv = {SCL: 1, SDA: 1, "osda": 1, "k": 0}
    ev = [(c, p, v) for c, p, v in s["actions"]] + [(c, "k", v) for c, v in s["keyer"]]
    ev.sort(key=lambda e: e[0])
    scl, sda = [(0, 1)], [(0, 1)]
    for c, p, v in ev:
        lv[p] = v
        a = lv[SCL]
        b = lv[SDA] & lv["osda"] & (1 - lv["k"])
        if scl[-1][1] != a:
            scl.append((c, a))
        if sda[-1][1] != b:
            if sda[-1][0] == c:
                sda[-1] = (c, b)
                if len(sda) > 1 and sda[-2][1] == b:
                    sda.pop()
            else:
                sda.append((c, b))
    return {"scl": scl, "sda": sda}, [(0, 0)] + s["keyer"], s


# ---------------------------------------------------------------- checks

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def sigrok_decode(vcd):
    """pj.decode; it runs pca9571 with the OUTPUT_LOGIC shim (FB-015)."""
    return pj.decode(vcd, STACK)


def decoded(vcd):
    """([(kind, byte)] as pca9571 shows them, problems): problems are
    warning annotations of either layer and pca9571 texts not understood."""
    anns = sigrok_decode(vcd)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text or "rror" in a.text]
    got = []
    for a in anns:
        if not a.pd.startswith("pca9571") or "arning" in a.row:
            continue
        m = re.match(r"^Outputs (set|read): ([0-9A-F]{2})$", a.text)
        if m:
            got.append((m.group(1), int(m.group(2), 16)))
        elif not re.match(r"^[WR]: [0-9A-F]{2}$", a.text):
            problems.append(a)
    return got, problems


def timing_problems(sched, watch, clk_hz):
    """The firmware's drive against the data sheet (KT20.6 to KT20.9):
    `watch` is [(cycle, scl driven, sda pulled low, sda driven high)] from
    cycle 0. Rules: SCL never driven; SDA never driven high; the SDA drive
    changes only while SCL is low, after the fall and at most tVD after it;
    in each SCL high phase it is pulled low exactly when the bit is
    Keyer's and 0 (ACK, or a 0 of a read byte), else released (idle bus,
    START, repeated START, STOP, every bit of the master or another slave)."""
    import bisect
    probs = []
    vd = int(T_VD * clk_hz / 1e9)                   # 207 cycles at 60 MHz, 172 at 50
    for c, scl, _, hi in watch:
        if scl:
            probs.append("cycle %d: the firmware drives SCL (KT20.8)" % c)
        if hi:
            probs.append("cycle %d: the firmware drives SDA high (KT20.9)" % c)
    chg = []
    for c, _, d, _ in watch:
        if not chg or chg[-1][1] != d:
            chg.append((c, d))
    # SCL high phases [rise, fall) from the schedule, the idle bus from cycle 0 included
    highs, up = [], 0
    for c, pin, v in sched["actions"]:
        if pin != SCL:
            continue
        if v == 0 and up is not None:
            highs.append((up, c))
            up = None
        elif v == 1 and up is None:
            up = c
    if up is not None:
        highs.append((up, float("inf")))
    rises = [h[0] for h in highs]
    for c, d in chg[1:]:
        what = "pulled low" if d else "released"
        j = bisect.bisect_right(rises, c) - 1
        if j >= 0 and c < highs[j][1]:
            probs.append("cycle %d: SDA %s while SCL is high (bus idle, START, STOP or a bit)" % (c, what))
            continue
        f = highs[j][1]                              # the SCL fall before c
        if c <= f:
            probs.append("cycle %d: SDA %s at the SCL fall (hold time, KT20.6)" % (c, what))
        elif c - f > vd:
            probs.append("cycle %d: SDA %s %d cycles after SCL fell at %d; tVD is %d cycles (KT20.6)"
                         % (c, what, c - f, f, vd))
    if chg[0][1]:
        probs.append("cycle %d: SDA pulled low on the idle bus" % chg[0][0])
    want = {rise: (1 if (owner == "K" and value == 0) else 0)
            for _, rise, _, owner, value in sched["slots"]}
    for rise in rises:
        w = want.get(rise, 0)
        d0 = level_at(chg, rise)
        if d0 != w:
            kind = "a bit" if rise in want else "START, STOP or the idle bus"
            probs.append("cycle %d (%s): SDA %s while SCL is high, wanted %s" %
                         (rise, kind, "pulled low" if d0 else "released", "pulled low" if w else "released"))
    return probs


def content_problems(sched, edges):
    """SDA on the pads: every START, repeated START and STOP of the master
    happens, and at every clocked bit SDA has the value the slot wants,
    unchanged while SCL is high."""
    probs = []
    sda = edges["sda"]
    for c, v in sched["conds"]:
        if level_at(sda, c - 1) != 1 - v or level_at(sda, c) != v:
            probs.append("cycle %d: the master's %s did not reach SDA" % (c, "STOP" if v else "START"))
    for fall, rise, nfall, owner, value in sched["slots"]:
        if level_at(sda, rise) != value:
            probs.append("bit at cycle %d (%s): SDA %d, wanted %d" % (rise, owner, 1 - value, value))
        if any(rise < c < nfall for c, _ in sda):
            probs.append("SDA changes while SCL is high in the bit at cycle %d" % rise)
    return probs


def fits_problems(path):
    """keyerasm --check-timing with no -D and at both clocks: passes and
    prints no LATE, UNBOUNDED or LIMIT line, waived or not (FB-007)."""
    probs = []
    runs = [None] + list(pj.CLOCKS)
    for clk in runs:
        if clk is None:
            cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            ok, rep = p.returncode == 0, (p.stdout + p.stderr).strip()
        else:
            ok, rep = pj.check_timing(path, clk)
        tag = "no -D" if clk is None else "%d Hz" % clk
        if not ok:
            probs.append("%s: --check-timing fails:\n%s" % (tag, rep))
        bad = [ln for ln in rep.splitlines() if re.match(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
        if bad:
            probs.append("%s: %s" % (tag, "; ".join(x.strip() for x in bad)))
    return probs


def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware writer hands in pca9571.s" % path)
    return path


def run_fw(clk_hz, msgs, path=None, watch=False):
    rig = pj.Rig(path or need_fw(), clk_hz)
    master = rig.add(Master(msgs))
    w = rig.add(Watch()) if watch else None
    master(rig)                                   # build the schedule
    rig.run(cycles=master.sched["end"])
    return rig, master.sched, w


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pca9571_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    probs = fits_problems(path)
    assert not probs, "\n".join(probs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pca9571_decodes(clk_hz, tmp_path):
    msgs = messages()
    _, shown, written = resolve(msgs)
    rig, sched, _ = run_fw(clk_hz, msgs)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert not problems, problems[:5]
    assert got == shown, "pca9571 showed %s\nwanted %s" % (got, shown)
    assert bytes(rig.out[0]) == written, "outbox %s, written %s" % (bytes(rig.out[0]).hex(), written.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pca9571_timing(clk_hz):
    """No sigrok: traffic for other slaves mixed in, the firmware's drive
    of SDA per cycle against tVD, hold and the bit it owns, SCL never
    driven, SDA never driven high, outbox only for 0x25."""
    msgs = messages(seed=21, other=True)
    _, _, written = resolve(msgs)
    rig, sched, w = run_fw(clk_hz, msgs, watch=True)
    probs = timing_problems(sched, w.log, clk_hz)
    probs += content_problems(sched, {"sda": [(max(c - 1, 0), v) for c, v in rig.edges(SDA)]})
    assert not probs, "\n".join(probs[:10])
    assert bytes(rig.out[0]) == written, "outbox %s, written %s" % (bytes(rig.out[0]).hex(), written.hex())


def first_master_bit(sched, nth_byte_bit=3):
    """(c0, c1): a window around one master-driven data bit of the first
    write to 0x25, from just after the SCL fall before it to just after the
    fall that ends it."""
    slots = sched["slots"]
    # the first slot run M*8 that follows a K ACK of an address byte with W
    for i in range(len(slots) - 9):
        if slots[i][3] == "K" and all(s[3] == "M" for s in slots[i + 1:i + 9]) and slots[i + 9][3] == "K":
            s = slots[i + 1 + nth_byte_bit]
            return s[0], s[2]
    raise AssertionError("no write to 0x25 in the schedule")


def broken_edges(sda, sched, clk_hz):
    f0, f1 = first_master_bit(sched)
    d = int(250 * clk_hz / 1e9)                  # SCL is low; the master's own change is at 500 ns
    return pj.invert(sda, f0 + d, f1 + d)


@pj.need_sigrok()
def test_pca9571_broken(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    _, shown, _ = resolve(msgs)
    rig, sched, _ = run_fw(clk, msgs)
    sda = broken_edges(rig.edges(SDA), sched, clk)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": sda}))
    assert got != shown


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pca9571_selfcheck_model(clk_hz, tmp_path):
    msgs = messages()
    _, shown, _ = resolve(msgs)
    edges, keyer, sched = model_edges(msgs, clk_hz)
    t_end = sched["end"]
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, edges, t_end))
    assert not problems, problems[:5]
    assert got == shown
    assert not content_problems(sched, edges)
    bad = dict(edges, sda=broken_edges(edges["sda"], sched, clk_hz))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, bad, t_end))
    assert got != shown
    # a slave that reads back the wrong value: pca9571's own warning
    wrong = [[W([0x5A])], [R(1, ADDR, [0x5B])]]
    we, _, ws = model_edges(wrong, clk_hz)
    _, problems = decoded(pj.write_vcd(tmp_path / "mw.vcd", clk_hz, we, ws["end"]))
    assert problems, "a wrong read-back passed"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pca9571_selfcheck_timing(clk_hz):
    """No sigrok: the timing and content checks pass the ideal slave on both
    traffic mixes and refuse a late ACK, a pull while SCL is high, a driven
    SCL and a slave that answers another address."""
    for msgs in (messages(), messages(seed=21, other=True)):
        edges, keyer, sched = model_edges(msgs, clk_hz)
        watch = [(c, 0, d, 0) for c, d in keyer]
        assert not timing_problems(sched, watch, clk_hz)
        assert not content_problems(sched, edges)
    late = [(c + (int(T_VD * clk_hz / 1e9) + 5 if i == 3 else 0), 0, d, 0) for i, (c, d) in enumerate(keyer)]
    assert timing_problems(sched, late, clk_hz), "a late ACK passed"
    high = [(0, 0, 0, 0), (sched["slots"][0][1] + 3, 0, 1, 0)]
    assert timing_problems(sched, high, clk_hz), "a pull while SCL is high passed"
    assert timing_problems(sched, [(0, 1, 0, 0)] + watch[1:], clk_hz), "a driven SCL passed"
    i = next(k for k, s in enumerate(sched["slots"]) if s[3] == "O")       # another slave's ACK
    f, _, nf, _, _ = sched["slots"][i]
    greedy = sorted(watch + [(f + 10, 0, 1, 0), (nf + 10, 0, 0, 0)])
    assert timing_problems(sched, greedy, clk_hz), "an ACK for another address passed"


@pj.need_sigrok()
def test_pca9571_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()
    _, shown, _ = resolve(msgs)
    rig, _, _ = run_fw(pj.CLOCKS[0], msgs, path=str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != shown


RTL_MSGS = [[R(1)], [W([0xA5, 0x3C])], [W([0x5A]), R(2)]]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: the judge's master reads the
    register after reset, writes two bytes, then writes one and reads it
    back twice after a repeated START. `models` is the master."""
    _, shown, _ = resolve(RTL_MSGS)
    end = schedule(RTL_MSGS, clk_hz)["end"]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == shown, "pca9571 showed %s, wanted %s" % (got, shown)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[], models=[Master(RTL_MSGS)],
                cycles=end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_pca9571_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
