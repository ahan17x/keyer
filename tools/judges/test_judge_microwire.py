"""Judge for catalogue protocol 44, `microwire` (National Semiconductor's
Microwire three-wire bus, as used by the 93C46 EEPROM family). Task sheet:
TASK.md; facts K44.n.

Keyer is the bus master (the controller). The judge's Python model of a
93LC46A EEPROM (128 x 8, no ORG pin) is the slave on the pins: it answers
READ on DO and shows Ready/Busy after a WRITE. Per host message
[N, A, D0 .. DN-1] the firmware sends EWEN, then for each byte a WRITE
followed by one status check, then EWDS, then one sequential READ of the N
bytes, and puts the N bytes it read in its outbox.

sigrok's `microwire` decoder shows, per chip-select packet, the start bit
and every SI and SO bit, or Busy/Ready for a packet with no clock. The judge
compares that list of packets with the expected one.
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "microwire.s"
CS, SK, DI, DO = 21, 22, 23, 4          # uo5, uo6, uo7 (Keyer drives), uio4 (EEPROM's DO)
PINS = {"cs": CS, "sk": SK, "si": DI, "so": DO}
STACK = ["microwire:cs=cs:sk=sk:si=si:so=so"]

HALF_NS = 2000          # every SK phase: 250 kHz (TASK: rate)
TOL = 0.02              # on a 2 us phase
GAP_MAX_NS = 10000      # the "2 to 10 us" gaps
DI_SETUP_NS = 1000      # DI settles at least 1 us before SK rises
T_PD_NS = 250           # K44.6: DO valid after SK rises, 2.5 V to 4.5 V row
T_SV_NS = 300           # K44.7: status valid after CS rises
T_CZ_NS = 200           # K44.8: DO released after CS falls
BUSY_NS = (30000, 60000)  # the model's write cycle (K44.9 allows up to 6 ms)


def fw():
    """The hand-in's path, or a clear failure when there is none."""
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist (no hand-in yet; KEYER_FW_DIR names a hand-in's directory)" % p)
    return p


def messages(seed=44, count=4):
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        n = rng.randint(1, 8)
        a = rng.randrange(0, 129 - n)
        out.append((a, bytes(rng.randrange(256) for _ in range(n))))
    return out


def inbox(msgs):
    b = []
    for a, data in msgs:
        b += [len(data), a] + list(data)
    return b


def bits(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


# ------------------------------------------------------------ expectation

EWEN = [0, 0, 1, 1] + [0] * 5          # K44.3, x8: 1 00 11XXXXX, X sent as 0
EWDS = [0, 0, 0, 0] + [0] * 5          # 1 00 00XXXXX


def expected(msgs):
    """The packets sigrok must show: ("bits", SI bits, SO bits) after the
    start bit, or ("status", [texts])."""
    out = []
    for a, data in msgs:
        out.append(("bits", EWEN, [1] * 9))
        for i, d in enumerate(data):
            out.append(("bits", [0, 1] + bits(a + i, 7) + bits(d, 8), [1] * 17))
            out.append(("status", ["Busy", "Ready"]))
        out.append(("bits", EWDS, [1] * 9))
        so = [1] * 8 + [0]
        for d in data:
            so += bits(d, 8)
        out.append(("bits", [1, 0] + bits(a, 7) + [0] * (8 * len(data)), so))
    return out


def describe(p):
    if p is None:
        return "nothing"
    if p[0] == "status":
        return "status check %s" % "/".join(p[1])
    si = "".join(map(str, p[1]))
    so = "".join(map(str, p[2]))
    return "packet SI 1|%s SO %s (%d bits after the start bit)" % (si, so, len(p[1]))


def compare(got, want):
    """None if equal, else a message naming the first difference."""
    for i in range(max(len(got), len(want))):
        g = got[i] if i < len(got) else None
        w = want[i] if i < len(want) else None
        if g != w:
            return ("packet %d of %d expected: sigrok read %s, expected %s"
                    % (i, len(want), describe(g), describe(w)))
    return None


# ------------------------------------------------------------ decoding

def decoded(vcd):
    """(packets, problems): what sigrok's microwire decoder shows, grouped in
    packets, and its warnings."""
    anns = [a for a in pj.decode(vcd, STACK) if a.pd.startswith("microwire")]
    problems = [a for a in anns if a.row == "Warnings" or a.text in
                ("Clock should be low on start", "Start bit not high")]
    packets = []
    last = None
    for a in anns:
        t = a.text
        if t == "Start bit":
            packets.append(("bits", [], []))
        elif t.startswith("SI bit: ") or t.startswith("SO bit: "):
            if not packets or packets[-1][0] != "bits":
                problems.append(a)
                continue
            packets[-1][1 if t.startswith("SI") else 2].append(int(t[-1]))
        elif t in ("Busy", "Ready"):
            if packets and packets[-1][0] == "status" and last is not None and abs(last.end - a.start) < 1:
                packets[-1][1].append(t)
            else:
                packets.append(("status", [t]))
        last = a
    return packets, problems


# ------------------------------------------------------------ the EEPROM

class Eeprom:
    """A 93LC46A (128 x 8) at a 3.3 V supply (the 2.5 V to 4.5 V rows of
    K44.5 to K44.8) on CS, SK, DI and DO; a line model, model(rig), that uses
    only rig.cycle, rig.level, rig.set_ext, rig.driven and rig.cycles."""

    def __init__(self, seed=7, busy_ns=BUSY_NS):
        r = random.Random(seed)
        self.mem = [r.randrange(256) for _ in range(128)]
        self.rng = random.Random(seed + 1)
        self.busy_ns = busy_ns
        self.ewen = False                 # K44.10: powers up write-disabled
        self.errors = []
        self.log = []
        self.prev = None
        self.state = "idle"
        self.busy_until = None
        self.job = None
        self.sched = []
        self.status = False

    def _err(self, rig, text):
        if len(self.errors) < 20:
            self.errors.append("cycle %d (%.2f us): %s" % (rig.cycle, rig.cycle * 1e6 / rig.clk_hz, text))

    def _do(self, rig, delay_ns, v):
        self.sched.append((rig.cycle + max(1, rig.cycles(delay_ns)), v))
        self.sched.sort(key=lambda e: e[0])

    def __call__(self, rig):
        c = rig.cycle
        while self.sched and self.sched[0][0] <= c:
            rig.set_ext(DO, self.sched.pop(0)[1])
        if rig.driven(DO) and not any("drives DO" in e for e in self.errors):
            self._err(rig, "the core drives DO (uio4), the EEPROM's output")
        cs, sk, di = rig.level(CS), rig.level(SK), rig.level(DI)
        if self.prev is None:
            self.prev = (cs, sk)
            return
        pcs, psk = self.prev
        self.prev = (cs, sk)
        if self.busy_until is not None and c >= self.busy_until:
            a, d = self.job
            self.mem[a] = d
            self.log.append(("written", a, d))
            self.busy_until = self.job = None
            if cs and self.status:
                self.sched = []
                self._do(rig, 0, 1)       # Ready
        if cs and not pcs:
            self.state = "start"
            self.status = self.busy_until is not None
            if self.status:
                self._do(rig, T_SV_NS, 0)  # Busy, K44.7
        elif pcs and not cs:
            if self.state == "armed":
                if self.ewen:
                    self.busy_until = c + rig.cycles(self.rng.uniform(*self.busy_ns))
                    self.job = (self.addr, self.data)
                else:
                    self._err(rig, "WRITE while write-disabled (no EWEN): ignored")
            elif self.state in ("cmd", "data"):
                self._err(rig, "CS fell inside an instruction")
            self.state = "idle"
            self.status = False
            self.sched = []
            self._do(rig, T_CZ_NS, 1)      # K44.8: DO back to high-Z
        if cs and pcs and sk and not psk:
            self._clock(rig, di)
        if not cs and sk != psk and not any("SK moved" in e for e in self.errors):
            self._err(rig, "SK moved while CS was low")

    def _clock(self, rig, di):
        if self.busy_until is not None:
            if di:
                self._err(rig, "an instruction while the write cycle runs: ignored")
            return
        if self.state == "start":
            if di:
                self.state, self.bits = "cmd", []
            return
        if self.state == "cmd":
            self.bits.append(di)
            if len(self.bits) < 9:
                return
            op = self.bits[0] * 2 + self.bits[1]
            addr = int("".join(map(str, self.bits[2:])), 2)
            if op == 2:
                self.state, self.addr, self.k = "read", addr, 0
                self.log.append(("read", addr))
                self._do(rig, T_PD_NS, 0)          # dummy zero, K44.4
            elif op == 1:
                self.state, self.addr, self.dbits = "data", addr, []
            elif op == 0 and addr >> 5 == 3:
                self.ewen, self.state = True, "done"
                self.log.append(("ewen",))
            elif op == 0 and addr >> 5 == 0:
                self.ewen, self.state = False, "done"
                self.log.append(("ewds",))
            else:
                self._err(rig, "unexpected instruction %s" % "".join(map(str, [1] + self.bits)))
                self.state = "done"
            return
        if self.state == "data":
            self.dbits.append(di)
            if len(self.dbits) == 8:
                self.data = int("".join(map(str, self.dbits)), 2)
                self.state = "armed"
            return
        if self.state == "read":
            b = (self.mem[self.addr] >> (7 - self.k)) & 1
            self._do(rig, T_PD_NS, b)
            self.k += 1
            if self.k == 8:
                self.k, self.addr = 0, (self.addr + 1) & 127


# ------------------------------------------------------------ timing

def cs_spans(e_cs):
    out = []
    for i, (c, v) in enumerate(e_cs):
        if v == 1 and c > 0:
            end = e_cs[i + 1][0] if i + 1 < len(e_cs) else None
            out.append((c, end))
    return out


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(rig, t_end=None):
    """The limits TASK.md gives that the decoder does not check, measured on
    the edges in cycles. Returns a list of strings."""
    t_end = rig.cycle if t_end is None else t_end
    H = rig.cycles(HALF_NS)
    lo, hi = H * (1 - TOL), H * (1 + TOL)
    gmax = rig.cycles(GAP_MAX_NS)
    setup = rig.cycles(DI_SETUP_NS)
    e_cs, e_sk, e_di, e_do = (rig.edges(p) for p in (CS, SK, DI, DO))
    us = lambda n: "%.3f us" % (n * 1e6 / rig.clk_hz)  # noqa: E731
    bad = []
    if e_cs[0][1] or e_sk[0][1]:
        bad.append("CS or SK is high at the start of the run")
    spans = cs_spans(e_cs)
    if not spans:
        return ["CS never rose"]
    prev_end, prev_read = 0, False      # before the first packet: from cycle 0 (reset)
    sk_r = [c for c, v in e_sk[1:] if v == 1]
    sk_f = [c for c, v in e_sk[1:] if v == 0]
    for k, (r, f) in enumerate(spans):
        if f is None:
            bad.append("packet %d: CS still high at the end of the run" % k)
            break
        low = r - prev_end
        if low < lo:
            bad.append("packet %d: CS low for %s before it (at least 2 us%s)"
                       % (k, us(low), ", counted from the start of the run" if k == 0 else ""))
        if k > 0 and not prev_read and low > gmax:
            bad.append("packet %d: CS low for %s after a packet that was not a READ (2 to 10 us)" % (k, us(low)))
        rises = [c for c in sk_r if r <= c < f]
        falls = [c for c in sk_f if r <= c <= f]
        if level_at(e_sk, r):
            bad.append("packet %d: SK high when CS rose" % k)
        if not rises:                     # a status check
            ups = [c for c, v in e_do[1:] if v == 1 and r <= c < f]
            if not ups:
                bad.append("packet %d (status check): DO never rose while CS was high" % k)
            elif not lo <= f - ups[-1] <= gmax:
                bad.append("packet %d (status check): CS fell %s after DO rose (2 to 10 us)" % (k, us(f - ups[-1])))
            prev_read = False
        else:
            if not lo <= rises[0] - r <= gmax:
                bad.append("packet %d: first SK rise %s after CS rose (2 to 10 us)" % (k, us(rises[0] - r)))
            if not falls or falls[-1] < rises[-1] or level_at(e_sk, f):
                bad.append("packet %d: SK not low when CS fell" % k)
            else:
                if not lo <= f - falls[-1] <= gmax:
                    bad.append("packet %d: CS fell %s after the last SK fall (2 to 10 us)" % (k, us(f - falls[-1])))
            for x in rises:
                fx = [c for c in falls if c > x]
                if fx and not lo <= fx[0] - x <= hi:
                    bad.append("packet %d: SK high for %s at %s (2 us +-2 %%)" % (k, us(fx[0] - x), us(x)))
                    break
            for x, y in zip(rises, rises[1:]):
                fx = [c for c in falls if x < c < y]
                if fx and not lo <= y - fx[0] <= hi:
                    bad.append("packet %d: SK low for %s before %s (2 us +-2 %%)" % (k, us(y - fx[0]), us(y)))
                    break
            for c, v in e_di[1:]:
                if not r <= c < f:
                    continue
                if level_at(e_sk, c):
                    bad.append("packet %d: DI changed at %s while SK was high" % (k, us(c)))
                    break
                nxt = [x for x in rises if x >= c]
                if nxt and nxt[0] - c < setup:
                    bad.append("packet %d: DI changed %s before SK rose (at least 1 us)" % (k, us(nxt[0] - c)))
                    break
            si = [level_at(e_di, x) for x in rises[:3]]
            prev_read = si == [1, 1, 0]
        prev_end = f
        if len(bad) > 12:
            break
    for c, v in e_sk[1:]:
        if not any(r <= c <= (f if f is not None else t_end) for r, f in spans):
            bad.append("SK moved at %s while CS was low" % us(c))
            break
    return bad


# ------------------------------------------------------------ runs

def budget_ns(msgs):
    """The longest a run may take under TASK.md's limits, plus the host."""
    t = 50000
    for a, data in msgs:
        n = len(data)
        nbits = 10 + 18 * n + 10 + 10 + 8 * n
        packets = 3 + 2 * n
        t += nbits * 2 * HALF_NS + packets * 3 * GAP_MAX_NS + n * (BUSY_NS[1] + GAP_MAX_NS)
    return t


def run_fw(clk_hz, path=None, msgs=None, seed=7):
    msgs = msgs or messages()
    rig = pj.Rig(path or fw(), clk_hz)
    ee = rig.add(Eeprom(seed))
    rig.send(inbox(msgs))
    total = sum(len(d) for _, d in msgs)
    rig.run(until=lambda r: len(r.out[0]) >= total, limit=rig.cycles(budget_ns(msgs)))
    rig.run(cycles=rig.cycles(3 * GAP_MAX_NS))
    return rig, ee, msgs


class LineRig:
    """No core: a Python master drives CS, SK and DI; the models see the same
    interface as on pj.Rig. The judge's own waveform comes from here."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def vcd(self, path, pins, edges=None, res_ns=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, self.cycle, res_ns)

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.outv = {CS: 0, SK: 0, DI: 0}
        self.ext = 1 << DO
        self.models = []
        self.trace = [(0, self.pad())]
        self.out = {0: []}

    def pad(self):
        p = self.ext
        for pin, v in self.outv.items():
            p |= v << pin
        return p

    def level(self, pin):
        return (self.pad() >> pin) & 1

    def set_ext(self, pin, v):
        self.ext = (self.ext & ~(1 << pin)) | ((1 if v else 0) << pin)

    def driven(self, pin):
        return pin >= 16

    def add(self, m):
        self.models.append(m)
        return m

    def run(self, prog, tail):
        wait = 0
        while True:
            for m in self.models:
                m(self)
            while wait == 0 and prog is not None:
                try:
                    wait = next(prog)
                except StopIteration:
                    prog, wait = None, tail
            if prog is None and wait == 0:
                return
            wait -= 1
            self.cycle += 1
            p = self.pad()
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle, p))


def master(rig, msgs, half_ns=HALF_NS, first_ns=HALF_NS):
    """The judge's Microwire master, as TASK.md asks for: a generator that
    yields the cycles to wait."""
    H = rig.cycles(half_ns)
    o = rig.outv

    def packet(si):
        got = []
        o[DI], o[CS] = si[0], 1
        yield H
        for i in range(len(si)):
            o[SK] = 1
            yield H
            got.append(rig.level(DO))
            o[SK] = 0
            o[DI] = si[i + 1] if i + 1 < len(si) else 0
            yield H
        o[CS] = 0
        yield H
        return got

    yield rig.cycles(first_ns)
    for a, data in msgs:
        yield from packet([1] + EWEN)
        for i, d in enumerate(data):
            yield from packet([1, 0, 1] + bits(a + i, 7) + bits(d, 8))
            o[CS] = 1
            yield H
            while not rig.level(DO):
                yield 1
            yield H
            o[CS] = 0
            yield H
        yield from packet([1] + EWDS)
        got = yield from packet([1, 1, 0] + bits(a, 7) + [0] * (8 * len(data)))
        got = got[10:]
        rig.out[0] += [int("".join(map(str, got[8 * j:8 * j + 8])), 2) for j in range(len(data))]


def model_run(clk_hz, msgs, seed=7, **kw):
    rig = LineRig(clk_hz)
    ee = rig.add(Eeprom(seed))
    rig.run(master(rig, msgs, **kw), rig.cycles(3 * GAP_MAX_NS))
    return rig, ee


def broken_di(rig):
    """DI inverted around the 12th SK rise of the second packet (the first
    WRITE's data bit D6, or a bit of whatever packet is second)."""
    e_cs, e_sk, e_di = rig.edges(CS), rig.edges(SK), rig.edges(DI)
    spans = cs_spans(e_cs)
    r, f = spans[1] if len(spans) > 1 else spans[0]
    rises = [c for c, v in e_sk if v == 1 and r <= c < (f or rig.cycle)]
    x = rises[min(11, len(rises) - 1)]
    h = rig.cycles(HALF_NS) // 2
    return pj.invert(e_di, x - h, x + h)


def check_decode(rig, msgs, tmp, edges=None):
    """(problem text or None) for a recording."""
    vcd = rig.vcd(os.path.join(tmp, "mw.vcd"), PINS, edges=edges)
    got, problems = decoded(vcd)
    if problems:
        return "sigrok warnings: %s" % [(round(a.start), a.text) for a in problems[:5]]
    return compare(got, expected(msgs))


# ------------------------------------------------------------ tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_microwire_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    for line in report.splitlines():
        assert not any(w in line for w in ("LATE", "UNBOUNDED", "LIMIT")), \
            "--check-timing may not report LATE, UNBOUNDED or LIMIT, even waived: " + line


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_microwire_decodes(clk_hz, tmp_path):
    rig, ee, msgs = run_fw(clk_hz)
    assert not ee.errors, "the EEPROM model saw: %s" % ee.errors
    err = check_decode(rig, msgs, str(tmp_path))
    assert err is None, err
    want = b"".join(d for _, d in msgs)
    got = bytes(rig.out[0])
    assert got == want, "outbox %s, the EEPROM sent %s" % (got.hex(), want.hex())


def test_microwire_timing():
    rig, ee, msgs = run_fw(pj.CLOCKS[0])
    bad = timing_problems(rig)
    assert not bad, "\n".join(bad)
    assert not ee.errors, ee.errors


@pj.need_sigrok()
def test_microwire_broken(tmp_path):
    rig, ee, msgs = run_fw(pj.CLOCKS[0])
    assert check_decode(rig, msgs, str(tmp_path), edges={"si": broken_di(rig)}) is not None


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_microwire_selfcheck_model(clk_hz, tmp_path):
    msgs = messages()
    rig, ee = model_run(clk_hz, msgs)
    assert not ee.errors, ee.errors
    assert bytes(rig.out[0]) == b"".join(d for _, d in msgs)
    assert not timing_problems(rig), timing_problems(rig)
    err = check_decode(rig, msgs, str(tmp_path))
    assert err is None, err
    assert check_decode(rig, msgs, str(tmp_path), edges={"si": broken_di(rig)}) is not None


def test_microwire_selfcheck_timing_limits():
    """The timing check refuses a master that is too fast and accepts one at
    the edges of the tolerance."""
    msgs = messages(count=1)
    rig, _ = model_run(pj.CLOCKS[0], msgs, half_ns=HALF_NS * 0.985)
    assert not timing_problems(rig)
    rig, _ = model_run(pj.CLOCKS[0], msgs, half_ns=HALF_NS * 0.95)
    assert timing_problems(rig)
    rig, _ = model_run(pj.CLOCKS[0], msgs, first_ns=HALF_NS / 4)
    assert any("start of the run" in b for b in timing_problems(rig))


@pj.need_sigrok()
def test_microwire_selfcheck_decoder_limits(tmp_path):
    """sigrok at the tolerance limits (half periods 2 us -2 %) and on the
    1 MS/s grid of the bench recording reads the same packets."""
    msgs = messages(count=2)
    rig, _ = model_run(pj.CLOCKS[1], msgs, half_ns=HALF_NS * 0.98)
    assert check_decode(rig, msgs, str(tmp_path)) is None
    vcd = rig.vcd(os.path.join(str(tmp_path), "g.vcd"), PINS, res_ns=1000)
    got, problems = decoded(vcd)
    assert not problems and compare(got, expected(msgs)) is None


@pj.need_sigrok()
def test_microwire_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, ee, msgs = run_fw(pj.CLOCKS[0], str(null), msgs=messages(count=1))
    assert check_decode(rig, msgs, str(tmp_path)) is not None
    assert timing_problems(rig)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): one 3-byte message, written and read back.
    It needs the EEPROM model on DO, so the bench (which has no stimulus
    for DO yet) refuses it."""
    msgs = [(0x2C, b"Key")]
    ee = Eeprom(seed=3, busy_ns=(30000, 30000))

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            err = check_decode(rig, msgs, d)
        assert err is None, err

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox(msgs), models=[ee],
                cycles=int(round(budget_ns(msgs) * clk_hz / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_microwire_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert not case["models"][0].errors, case["models"][0].errors
