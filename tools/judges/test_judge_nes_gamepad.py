"""Judge of catalogue protocol T2-1, `nes_gamepad` (tier 2): Keyer is the NES
standard controller (the 4021 shift register) answering a console that this
judge models on the pins. TASK.md is the writer's sheet; facts.md has the
sources (KT1.n).

The console (KT1.6 to KT1.9): the latch line (OUT) goes high and low, then
the clock line (CLK, idle high) pulses low 8 times; the console samples the
data line at each falling clock edge, and the controller moves to the next
bit at each rising edge. sigrok reads the same thing: `spi` with CPOL = 1,
CPHA = 0, MSB first, 8-bit words, data on MISO, no CS (the decoder's own
instructions, KT1.1), stacked with `nes_gamepad`.

Host interface: each latch loads the next byte of thread 0's inbox (the
previous byte again when the inbox is empty, 0xFF before the first) and the
firmware puts the loaded byte in its outbox. The byte goes out as it is,
most significant bit first; a 0 bit is a pressed button (KT1.2, KT1.3).

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing passes
  and prints no LATE, UNBOUNDED or LIMIT line (waived or not), also with no -D;
- decodes: sigrok's `spi` + `nes_gamepad` read, for every latch, the byte
  the latch loaded, with no warning row and no "not connected" reading;
  the outbox holds the loaded bytes;
- timing: the data line takes each new bit within 320 ns (KT1.5) of the
  edge that calls for it and holds it until the next such edge; after the
  8th bit it is low (KT1.4);
- broken: an inverted bit in the recording does not decode the same;
- self-checks: the judge's own 4021 waveform passes, broken copies fail, a
  firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "nes_gamepad.s"
LATCH = 11                 # ui3, pin 11: console's OUT (4021 parallel/serial control)
CLK = 12                   # ui4, pin 12: console's CLK (4021 clock), idle high
DATA = 21                  # uo5, pin 21: controller's data (4021 Q8)
PINS = {"latch": LATCH, "clk": CLK, "data": DATA}

CPU_NS = 1e9 / 1_789_773   # one NTSC CPU cycle, about 559 ns (KT1.9)
T_RESP_NS = 320            # 4021 propagation delay, max at 5 V (KT1.5)
LEAD_NS = 30_000           # reset to the first latch
SEND_NS = 20_000           # a message is sent at least this long before its first latch
STACK = ["spi:clk=clk:miso=data:cpol=1:cpha=0:bitorder=msb-first:wordsize=8", "nes_gamepad"]
BUTTONS = ["A", "B", "Select", "Start", "North", "South", "West", "East"]

# Console timing in CPU cycles (TASK.md): latch high, latch fall to the first
# clock fall, clock low, clock high between pulses, last clock rise to the
# next latch.
MIN_READ = (6, 2, 1, 3, 10)
NESDEV_READ = (9, 4, 1, 13, 10)   # the nesdev wiki's basic read loop (KT1.10, unverified cycle counts)


def messages():
    """Several messages of 1 to 8 random bytes, no 0x00 (TASK.md)."""
    rng = random.Random(21)
    return [bytes(rng.randrange(1, 256) for _ in range(rng.randrange(1, 9))) for _ in range(4)]


def text_of(b):
    """What nes_gamepad shows for a byte (KT1.2, KT1.3)."""
    if b == 0xFF:
        return "No button is pressed"
    if b == 0x00:
        return "Gamepad is not connected"
    return " + ".join(BUTTONS[i] for i in range(8) if not (b >> (7 - i)) & 1)


# ---------------------------------------------------------------- the console

class Plan:
    """The console's schedule in cycles: pin events, host sends, and the byte
    each latch must load."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.pins = [(0, CLK, 1), (0, LATCH, 0)]
        self.sends = []            # (cycle, bytes)
        self.loads = []            # the byte each latch loads, in order
        self.t = LEAD_NS           # ns
        self._queue = []
        self._last = 0xFF

    def c(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def send(self, data):
        self.sends.append((self.c(self.t), bytes(data)))
        self._queue += list(data)
        self.t += SEND_NS

    def read(self, latch, gap, low, high, idle, unit=CPU_NS):
        """One read: latch pulse, 8 clock pulses; times in `unit` ns."""
        t = self.t
        self.pins.append((self.c(t), LATCH, 1))
        t += latch * unit
        self.pins.append((self.c(t), LATCH, 0))
        t += gap * unit
        for k in range(8):
            self.pins.append((self.c(t), CLK, 0))
            t += low * unit
            self.pins.append((self.c(t), CLK, 1))
            t += (high if k < 7 else idle) * unit
        self.t = t
        if self._queue:
            self._last = self._queue.pop(0)
        self.loads.append(self._last)

    @property
    def end(self):
        return self.c(self.t)

    def model(self):
        """The console as a Rig model: it uses rig.cycle and rig.set_ext only."""
        ev = sorted(self.pins)
        pos = [0]

        def console(rig):
            while pos[0] < len(ev) and ev[pos[0]][0] <= rig.cycle:
                _, pin, v = ev[pos[0]]
                rig.set_ext(pin, v)
                pos[0] += 1
        return console


def full_plan(clk_hz, msgs=None):
    """The decode and timing tests' console: a read before any byte (0xFF),
    then per message: send it, read it back one byte per latch, and once
    more (the inbox is empty: the last byte again). Read timings: the
    minimum the sheet allows, the nesdev loop, and random ones."""
    rng = random.Random(7)
    p = Plan(clk_hz)
    p.read(*NESDEV_READ)
    for m in (msgs if msgs is not None else messages()):
        p.send(m)
        for i in range(len(m) + 1):
            if i == 0:
                p.read(*MIN_READ)
            elif i == 1:
                p.read(*NESDEV_READ)
            else:
                p.read(rng.randint(6, 20), rng.randint(2, 8), rng.randint(1, 3), rng.randint(3, 24),
                       rng.randint(10, 60))
    p.t += 10_000
    return p


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(bytes read per latch, texts, problems): sigrok's spi MISO words, the
    nes_gamepad texts, and any warning annotation or "not connected"
    reading (the judge never sends 0x00)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "Other" in a.row or "rror" in a.text
                or "arning" in a.text or "connected" in a.row or "connected" in a.text]
    words = [int(a.text, 16) for a in anns if a.pd.startswith("spi") and a.row == "MISO data"]
    texts = [a.text for a in anns if a.pd.startswith("nes")]
    return words, texts, problems


def check_decode(vcd, loads):
    words, texts, problems = decoded(vcd)
    assert not problems, "warnings or 'not connected' readings: %s" % (problems[:5],)
    assert words == loads, "latches loaded %s, sigrok's spi read %s" % (
        " ".join("%02X" % b for b in loads), " ".join("%02X" % b for b in words))
    want = [text_of(b) for b in loads]
    assert texts == want, "expected %s, nes_gamepad showed %s" % (want, texts)


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def reads_of(latch, clk):
    """[(latch rise, [8 clock rises])] from the recorded console lines."""
    rises = [c for (c, v), (_, pv) in zip(latch[1:], latch) if v == 1 and pv == 0]
    crises = [c for (c, v), (_, pv) in zip(clk[1:], clk) if v == 1 and pv == 0]
    out = []
    for i, lr in enumerate(rises):
        nxt = rises[i + 1] if i + 1 < len(rises) else float("inf")
        out.append((lr, [c for c in crises if lr < c < nxt]))
    return out


def check_wire_timing(latch, clk, data, loads, clk_hz, t_end):
    """The data line takes the bit an edge calls for within T_RESP_NS of that
    edge and keeps it until the next such edge: bit 7 after the latch's
    rise, bit 7-k after the k-th clock rise, 0 after the 8th (until the next
    latch, or the end). Before the first latch it is free."""
    resp = int(T_RESP_NS * clk_hz / 1e9)
    reads = reads_of(latch, clk)
    assert len(reads) == len(loads), "%d latches recorded for %d planned" % (len(reads), len(loads))
    dch = [c for c, _ in data[1:]]
    for n, ((lr, crs), b) in enumerate(zip(reads, loads)):
        assert len(crs) == 8, "read %d: %d clock pulses recorded" % (n, len(crs))
        nxt = reads[n + 1][0] if n + 1 < len(reads) else t_end
        starts = [lr] + crs
        stops = crs + [nxt]
        want = [(b >> (7 - k)) & 1 for k in range(8)] + [0]
        for k, (a, z, v) in enumerate(zip(starts, stops, want)):
            what = "after the latch rise" if k == 0 else "after clock rise %d" % k
            got = level_at(data, a + resp)
            assert got == v, "read %d (byte %02X): data is %d, not %d, %d cycles %s at cycle %d" % (
                n, b, got, v, resp, what, a)
            moved = [c for c in dch if a + resp < c < z]
            assert not moved, "read %d (byte %02X): data moves at cycle %s, %s at %d (settled by %d, held to %d)" % (
                n, b, moved[:3], what, a, a + resp, z)


def check_rig_timing(rig, loads):
    check_wire_timing(rig.edges(LATCH), rig.edges(CLK), rig.edges(DATA), loads, rig.clk_hz, rig.cycle)


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(plan, delay_ns=100):
    """A 4021 on the plan's console: {name: edges}, t_end."""
    d = plan.c(delay_ns)
    sig = {"latch": [(0, 0)], "clk": [(0, 1)]}
    for c, pin, v in sorted(plan.pins):
        name = "latch" if pin == LATCH else "clk"
        if sig[name][-1][1] != v:
            sig[name].append((c, v))
    data = [(0, 0)]
    for (lr, crs), b in zip(reads_of(sig["latch"], sig["clk"]), plan.loads):
        for t, v in zip([lr] + crs, [(b >> (7 - k)) & 1 for k in range(8)] + [0]):
            if data[-1][1] != v:
                data.append((t + d, v))
    sig["data"] = data
    return sig, plan.end


# ---------------------------------------------------------------- running

def run_fw(clk_hz, path=None, msgs=None):
    plan = full_plan(clk_hz, msgs)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.add(plan.model())
    for c, data in plan.sends:
        rig.run(cycles=max(0, c - rig.cycle))
        rig.send(data)
    rig.run(cycles=plan.end - rig.cycle)
    return rig, plan


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the writer's firmware, TASK.md)" % pj.fw_path(FW))


FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not FAULT_LINE.search(report), "no LATE, UNBOUNDED or LIMIT line, waived or not:\n" + report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    plain = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, "--check-timing with no -D:\n" + plain
    assert not FAULT_LINE.search(plain), "no LATE, UNBOUNDED or LIMIT line with no -D:\n" + plain
    with open(pj.fw_path(FW)) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), ".equ CLK_HZ, 60000000 missing"


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nes_gamepad_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nes_gamepad_decodes(clk_hz, tmp_path):
    need_fw()
    rig, plan = run_fw(clk_hz)
    check_decode(rig.vcd(tmp_path / "nes.vcd", PINS), plan.loads)
    assert rig.out[0] == plan.loads, "outbox %s, latches loaded %s" % (
        bytes(rig.out[0]).hex(), bytes(plan.loads).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nes_gamepad_timing(clk_hz):
    need_fw()
    rig, plan = run_fw(clk_hz)
    check_rig_timing(rig, plan.loads)


@pj.need_sigrok()
def test_nes_gamepad_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, plan = run_fw(clk)
    reads = reads_of(rig.edges(LATCH), rig.edges(CLK))
    lr, crs = reads[1]                               # the first message's first byte
    data = rig.edges(DATA)
    broken = pj.invert(data, crs[2], crs[3])         # its bit 4 (Start), sampled at clock fall 4
    words, texts, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"data": broken}))
    assert words != plan.loads and texts != [text_of(b) for b in plan.loads]


@pj.need_sigrok()
def test_nes_gamepad_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    plan = full_plan(clk)
    sig, t_end = model_edges(plan)
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), plan.loads)
    check_wire_timing(sig["latch"], sig["clk"], sig["data"], plan.loads, clk, t_end)
    # a bit inverted: the decode differs
    lr, crs = reads_of(sig["latch"], sig["clk"])[1]
    bad = dict(sig, data=pj.invert(sig["data"], crs[2], crs[3]))
    words, texts, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, bad, t_end))
    assert words != plan.loads
    with pytest.raises(AssertionError):
        check_wire_timing(bad["latch"], bad["clk"], bad["data"], plan.loads, clk, t_end)
    # a 4021 slower than 320 ns: still decodes, fails the timing check
    slow, _ = model_edges(plan, delay_ns=400)
    check_decode(pj.write_vcd(tmp_path / "ms.vcd", clk, slow, t_end), plan.loads)
    with pytest.raises(AssertionError):
        check_wire_timing(slow["latch"], slow["clk"], slow["data"], plan.loads, clk, t_end)
    # the data line left high after the 8th bit: fails the timing check
    lr, crs = reads_of(sig["latch"], sig["clk"])[0]
    hi = dict(sig, data=pj.invert(sig["data"], crs[7] + plan.c(200), crs[7] + plan.c(2000)))
    with pytest.raises(AssertionError):
        check_wire_timing(hi["latch"], hi["clk"], hi["data"], plan.loads, clk, t_end)
    # the console as the Rig records it (the clock pad is 0 until cycle 1)
    # with the model's data line: passes both checks
    halt = tmp_path / "halt.s"
    halt.write_text("        halt\n")
    rig = pj.Rig(str(halt), clk)
    rig.add(plan.model())
    rig.run(cycles=plan.end)
    assert rig.edges(CLK)[:2] == [(0, 0), (1, 1)]
    check_decode(rig.vcd(tmp_path / "mr.vcd", PINS, edges={"data": sig["data"]}), plan.loads)
    check_wire_timing(rig.edges(LATCH), rig.edges(CLK), sig["data"], plan.loads, clk, rig.cycle)


@pj.need_sigrok()
def test_nes_gamepad_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, plan = run_fw(pj.CLOCKS[0], str(null))
    words, texts, problems = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert words != plan.loads
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n2.vcd", PINS), plan.loads)


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = bytes([0x7F, 0xB5, 0xEE])     # "A", "B + North + West", "Start + East"
RTL_READ_US = (12, 4, 4, 8, 20)          # latch, gap, clock low, clock high, idle: in microseconds


def rtl_plan(clk_hz):
    p = Plan(clk_hz)
    p._queue = list(RTL_MSG)            # the inbox is filled before the run
    for _ in range(len(RTL_MSG) + 1):
        p.read(*RTL_READ_US, unit=1000.0)
    return p


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: the inbox holds three bytes
    before the run; the console reads four times (three bytes and the last
    again), slowly enough (4 us pulses) for the AD3 at 1 MS/s. The console
    is a model, so the bench cannot run this case yet (bench_catalogue.py
    refuses a case with models)."""
    plan = rtl_plan(clk_hz)
    loads = list(plan.loads)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), loads)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(RTL_MSG), models=[plan.model()],
                cycles=plan.end + plan.c(10_000), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_nes_gamepad_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
