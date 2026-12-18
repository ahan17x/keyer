"""Judge for T2-48, jtag_stm32 (docs/FACTORY.md): Keyer as the JTAG probe
of an STM32F10x, judged by sigrok's `jtag` decoder with `jtag_stm32` stacked
on it, at the pinned commit.

Keyer drives TCK (uo5), TMS (uo6) and TDI (uo7) at 100 kHz and reads TDO
(ui3). The judge's Python model of the STM32F10x scan chain (the boundary
scan TAP, IR 5 bits, then the Cortex-M3 JTAG-DP, IR 4 bits; RM0008 31.5)
drives TDO. Each host message names one instruction of the Cortex-M3 TAP
(IDCODE, DPACC, APACC or BYPASS) and its data; the firmware does one IR scan
and one DR scan for it and returns what it read on TDO in its outbox.

Facts (ids KT48.n) are in facts.md next to this file; TASK.md states them
for the firmware's writer.
"""

import bisect
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "jtag_stm32.s"
TCK, TMS, TDI = 21, 22, 23          # uo5, uo6, uo7 (bench set, F-007)
TDO = 11                            # ui3
PINS = {"tck": TCK, "tms": TMS, "tdi": TDI, "tdo": TDO}
TCK_HZ = 100_000                    # TASK.md: 10 us a TCK period
RTL_CLK_HZ = 20_000_000             # the nightly RTL run (F-005); H = 100 cycles
SEED = 48
STACK = ["jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms", "jtag_stm32"]

# The Cortex-M3 TAP's instructions and data register lengths (RM0008 Table
# 221, KT48.4 to KT48.7). Any other IR value selects a 1-bit register here.
IR_NAME = {0x0E: "IDCODE", 0x0A: "DPACC", 0x0B: "APACC", 0x0F: "BYPASS"}
DR_LEN = {0x0E: 32, 0x0A: 35, 0x0B: 35, 0x08: 35}
DP_REG = {0: "Reserved", 1: "DP CTRL/STAT", 2: "DP SELECT", 3: "DP RDBUFF"}   # RM0008 Table 222
ACK_NAME = {0b001: "WAIT", 0b010: "OK/FAULT"}                                    # RM0008 Table 221


def half(clk_hz):
    """H: cycles in half a TCK period (TCK high H, low at least H)."""
    return clk_hz // (2 * TCK_HZ)


def run_cycles(clk_hz, n_messages):
    """A run lasts 1 ms plus 1 ms per message (TASK.md)."""
    return clk_hz // 1000 * (1 + n_messages)


# ---------------------------------------------------------------- messages

def message(rng, cmd):
    if cmd in (0x0A, 0x0B):
        return bytes([cmd, rng.randrange(8)]) + rng.getrandbits(32).to_bytes(4, "little")
    if cmd == 0x0F:
        return bytes([cmd, rng.randrange(256)])
    return bytes([cmd])


def messages(seed=SEED):
    """Eight messages; the first is a DPACC (the broken test edits its DR),
    and every instruction appears."""
    rng = random.Random(seed)
    cmds = [0x0A, 0x0E, 0x0F, 0x0B] + [rng.choice((0x0A, 0x0B, 0x0A, 0x0B, 0x0E, 0x0F)) for _ in range(4)]
    rest = cmds[1:]
    rng.shuffle(rest)
    return [message(rng, c) for c in [cmds[0]] + rest]


def dr_bits(msg):
    """The TDI bits of the message's DR scan, in time order, without the
    boundary scan TAP's bypass bit."""
    cmd = msg[0]
    if cmd in (0x0A, 0x0B):
        v = (msg[1] & 7) | (int.from_bytes(msg[2:6], "little") << 3)
        return [(v >> i) & 1 for i in range(35)]
    if cmd == 0x0F:
        return [(msg[1] >> i) & 1 for i in range(8)]
    return [0] * 32


# ---------------------------------------------------------------- the device

NEXT = {   # TAP state -> (next with TMS 0, next with TMS 1); KT48.2
    "TLR": ("RTI", "TLR"), "RTI": ("RTI", "SDS"),
    "SDS": ("CDR", "SIS"), "CDR": ("SDR", "E1D"), "SDR": ("SDR", "E1D"), "E1D": ("PDR", "UDR"),
    "PDR": ("PDR", "E2D"), "E2D": ("SDR", "UDR"), "UDR": ("RTI", "SDS"),
    "SIS": ("CIR", "TLR"), "CIR": ("SIR", "E1I"), "SIR": ("SIR", "E1I"), "E1I": ("PIR", "UIR"),
    "PIR": ("PIR", "E2I"), "E2I": ("SIR", "UIR"), "UIR": ("RTI", "SDS"),
}


class Chain:
    """The STM32F10x scan chain: TDI -> boundary scan TAP -> Cortex-M3 TAP
    -> TDO (RM0008 31.5, KT48.3). The two TAPs share TCK and TMS, so one
    state machine stands for both, and their shift registers form one
    register with the M3 TAP's at the TDO (least significant) end.

    Capture-IR loads 0b0001 into the M3 TAP (ADIv5, KT48.9) and 0b00001 into
    the boundary scan TAP (its two low bits 01 by IEEE 1149.1, KT48.10; the
    rest unverified). Capture-DR loads the M3 TAP's register for its IR (the
    IDCODE; for DPACC and APACC a random DATA[31:0] with ACK OK/FAULT or
    WAIT; 0 for BYPASS and for an unlisted instruction) and 0 into the
    boundary scan TAP's bypass bit, which is the only data register it has
    here. TDO is the register's low bit from the falling TCK edge in a shift
    state, and 1 (released, the probe's pull-up) elsewhere. The model starts
    in Test-Logic-Reset with the M3 TAP's IR at IDCODE (KT48.8)."""

    def __init__(self, seed=SEED):
        self.rng = random.Random(seed * 1000 + 7)
        self.idcode = self.rng.getrandbits(32) | 1
        self.state = "TLR"
        self.ir = 0x0E
        self.sr, self.n = 0, 1
        self.tdo = 1
        self.captured = []                     # (ir, value) at each Capture-DR

    def capture(self):
        if self.ir == 0x0E:
            return self.idcode
        if self.ir in (0x0A, 0x0B):
            data = self.rng.getrandbits(32)
            return (data << 3) | self.rng.choice((0b010, 0b001))
        return 0

    def rise(self, tms, tdi):
        s = self.state
        if s in ("SIR", "SDR"):
            self.sr = (self.sr >> 1) | ((tdi & 1) << (self.n - 1))
        new = NEXT[s][tms & 1]
        if new == "CIR":
            self.sr, self.n = 0b0001 | (0b00001 << 4), 9
        elif new == "CDR":
            v = self.capture()
            self.captured.append((self.ir, v))
            self.sr, self.n = v, DR_LEN.get(self.ir, 1) + 1
        elif new == "UIR":
            self.ir = self.sr & 0xF
        elif new == "TLR":
            self.ir = 0x0E
        self.state = new

    def fall(self):
        self.tdo = (self.sr & 1) if self.state in ("SIR", "SDR") else 1
        return self.tdo


def tap_model(chain, clk_hz):
    """The chain on the rig's pins: it reads TMS and TDI at each rising TCK
    edge and changes TDO a quarter TCK period (H // 2 cycles) after each
    falling edge."""
    lag = half(clk_hz) // 2
    st = {"tck": 0, "at": None, "init": True}

    def model(rig):
        if st["init"]:
            rig.set_ext(TDO, chain.tdo)
            st["init"] = False
        tck = rig.level(TCK)
        if tck != st["tck"]:
            st["tck"] = tck
            if tck:
                chain.rise(rig.level(TMS), rig.level(TDI))
            else:
                chain.fall()
                st["at"] = rig.cycle + lag
        if st["at"] is not None and rig.cycle >= st["at"]:
            rig.set_ext(TDO, chain.tdo)
            st["at"] = None
    return model


# ---------------------------------------------------------------- expectations

def predicted(msgs, seed=SEED):
    """What the model captures for each message's DR scan, when the scans
    are the ones TASK.md asks for."""
    c = Chain(seed)
    out = []
    for m in msgs:
        c.ir = m[0] & 0xF
        out.append(c.capture())
    return out


def expected(msgs, seed=SEED):
    """(commands, IR fields, BYPASS items, outbox bytes) for the messages."""
    cmds, fields, items, reply = [], [], [], b""
    for m, v in zip(msgs, predicted(msgs, seed)):
        name = IR_NAME[m[0]]
        cmds.append("IR: " + name)
        fields += ["IR (M3 TAP): " + name, "IR (BS TAP): BYPASS"]
        if name == "IDCODE":
            cmds.append("IDCODE: 0x%x" % v)
            reply += v.to_bytes(4, "little")
        elif name in ("DPACC", "APACC"):
            low, data = m[1] & 7, int.from_bytes(m[2:6], "little")
            a = DP_REG[low >> 1] if name == "DPACC" else format(low >> 1, "02b")
            cmds.append("New transaction: DATA: 0x%x, A: %s, RnW: %s"
                        % (data, a, "Read request" if low & 1 else "Write request"))
            cmds.append("Previous transaction result: DATA: 0x%x, ACK: %s"
                        % (v >> 3, ACK_NAME.get(v & 7, "Reserved")))
            reply += bytes([v & 7]) + (v >> 3).to_bytes(4, "little")
        else:
            items.append("BYPASS: " + format(m[1], "08b"))
            reply += bytes([(m[1] << 2) & 0xFF])     # two bypass bits (0) ahead of the data
    return cmds, fields, items, reply


def decoded(vcd):
    """(commands, IR fields, BYPASS items, problems) as sigrok reads them.
    An IDCODE command is cut to its hexadecimal value. Problems: any
    annotation of a warning row or with 'rror' or 'WARNING' in it."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text or "WARNING" in a.text]
    st = [a for a in anns if a.pd.startswith("jtag_stm32")]
    cmds = [re.sub(r"^(IDCODE: 0x[0-9a-f]+) .*$", r"\1", a.text) for a in st if a.row == "Commands"]
    fields = [a.text for a in st if a.row == "Fields" and a.text.startswith("IR (")]
    items = [a.text for a in st if a.row == "Items" and a.text.startswith("BYPASS: ")]
    return cmds, fields, items, problems


# ---------------------------------------------------------------- timing

def timing_faults(edges, clk_hz, t_end):
    """The rules of TASK.md the decoder does not check, on edge lists
    {"tck", "tms", "tdi": [(cycle, level), ...]}. Returns a list of faults."""
    h = half(clk_hz)
    setup = h // 2
    out = []
    tck = edges["tck"]
    if tck[0][1] != 0:
        out.append("TCK is not low at reset")
    tck_e = [(c, v) for c, v in tck if c > 0]
    times = [c for c, _ in tck_e]
    rises = [c for c, v in tck_e if v == 1]
    for c0, n, v in pj.pulses(tck)[1:]:
        if v == 1 and not h - 2 <= n <= h + 2:
            out.append("TCK high for %d cycles at %d (H = %d, H - 2 to H + 2 allowed)" % (n, c0, h))
        if v == 0 and n < h - 2:
            out.append("TCK low for %d cycles at %d (at least H - 2 = %d)" % (n, c0, h - 2))
    if tck[-1][1] != 0:
        out.append("TCK is high at the end of the run (from cycle %d)" % tck[-1][0])
    for name in ("tms", "tdi"):
        for c, _ in edges[name][1:]:
            i = bisect.bisect_right(times, c) - 1
            if i >= 0 and tck_e[i][1] == 1:
                out.append("%s changes at %d while TCK is high" % (name.upper(), c))
            j = bisect.bisect_right(rises, c)
            if j < len(rises) and rises[j] - c < setup:
                out.append("%s changes at %d, %d cycles before a rising TCK edge (at least H/2 = %d)"
                           % (name.upper(), c, rises[j] - c, setup))

    def level(e, c):
        v = e[0][1]
        for cc, vv in e:
            if cc > c:
                break
            v = vv
        return v
    first = [level(edges["tms"], r) for r in rises[:5]]
    if first != [1] * 5:
        out.append("the first five rising TCK edges see TMS = %s, not 1 1 1 1 1" % first)
    return out


def scans(edges):
    """The scans on the pins as the decoder walks them from Run-Test/Idle:
    [("IR" or "DR", bits shifted), ...] at each Update, and the cycles of
    any rising edge that enters a Pause state."""
    tms = edges["tms"]
    out, pauses, state, n, k = [], [], "RTI", 0, 0
    for c, v in edges["tck"]:
        if v != 1 or c == 0:
            continue
        while k + 1 < len(tms) and tms[k + 1][0] <= c:
            k += 1
        if state in ("SIR", "SDR"):
            n += 1
        nxt = NEXT[state][tms[k][1]]
        if nxt in ("CIR", "CDR"):
            n = 0
        elif nxt in ("UIR", "UDR"):
            out.append((nxt[1:], n))
        elif nxt in ("PIR", "PDR"):
            pauses.append(c)
        state = nxt
    return out, pauses


def scan_faults(edges, msgs):
    """TASK.md: per message one 9-bit IR scan, then one DR scan of 33, 36 or
    8 bits, nothing else, and no Pause state."""
    want = []
    for m in msgs:
        want += [("IR", 9), ("DR", {0x0E: 33, 0x0F: 8}.get(m[0], 36))]
    got, pauses = scans(edges)
    out = []
    if pauses:
        out.append("Pause state entered at cycles %s" % pauses[:5])
    if got != want:
        out.append("scans (kind, bits) %s, expected %s" % (got, want))
    return out


def rig_edges(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


# ---------------------------------------------------------------- the judge's own probe

def model_sequence(msgs):
    """(TMS, TDI) for each TCK period, and for each message the indices of
    its DR shift periods: Test-Logic-Reset, Run-Test/Idle, then per message
    an IR scan and a DR scan, each from and back to Run-Test/Idle."""
    seq = [(1, 0)] * 5 + [(0, 0)]
    shifts = []
    for m in msgs:
        seq += [(1, 0), (1, 0), (0, 0), (0, 0)]
        ir = [(m[0] >> i) & 1 for i in range(4)] + [1] * 5
        seq += [(1 if i == 8 else 0, b) for i, b in enumerate(ir)]
        seq += [(1, 0), (0, 0)]
        seq += [(1, 0), (0, 0), (0, 0)]
        d = dr_bits(m) + ([] if m[0] == 0x0F else [0])
        shifts.append(list(range(len(seq), len(seq) + len(d))))
        seq += [(1 if i == len(d) - 1 else 0, b) for i, b in enumerate(d)]
        seq += [(1, 0), (0, 0)]
    return seq, shifts


def model_wave(msgs, clk_hz, seed=SEED, at_fall=False, gap=0):
    """The judge's own probe and device: edge lists for the four pins, the
    end cycle, and the bytes a probe reads on TDO. TMS and TDI change H/2
    before each rising edge, the latest TASK.md allows, or with `at_fall`
    on the falling edge before it (the earliest; at the start, cycle 1).
    `gap` adds that many cycles of TCK low after each message."""
    h = half(clk_hz)
    seq, shifts = model_sequence(msgs)
    ends = {s[-1] + 2 for s in shifts}
    chain = Chain(seed)
    e = {"tck": [(0, 0)], "tms": [(0, 0)], "tdi": [(0, 0)], "tdo": [(0, chain.tdo)]}

    def put(name, c, v):
        if e[name][-1][1] != v:
            e[name].append((c, v))
    samples = []
    t, last_fall = h, 1
    for k, (tms, tdi) in enumerate(seq):
        at = last_fall if at_fall else t - h // 2
        put("tms", at, tms)
        put("tdi", at, tdi)
        put("tck", t, 1)
        samples.append(e["tdo"][-1][1])
        chain.rise(tms, tdi)
        put("tck", t + h, 0)
        put("tdo", t + h + h // 2, chain.fall())
        last_fall = t + h
        t += 2 * h + (gap if k in ends else 0)
    reply = b""
    for m, idx in zip(msgs, shifts):
        bits = [samples[i] for i in idx]
        v = sum(b << i for i, b in enumerate(bits))
        if m[0] == 0x0E:
            reply += (v & 0xFFFFFFFF).to_bytes(4, "little")
        elif m[0] == 0x0F:
            reply += bytes([v & 0xFF])
        else:
            reply += bytes([v & 7]) + ((v >> 3) & 0xFFFFFFFF).to_bytes(4, "little")
    return e, t, reply


class _Replay:
    """Just enough of the Rig for tap_model: it replays edge lists of TCK,
    TMS and TDI cycle by cycle and records what the model puts on TDO."""

    def __init__(self, edges):
        self.e = {PINS[n]: edges[n] for n in ("tck", "tms", "tdi")}
        self.k = {p: 0 for p in self.e}
        self.cycle = 0
        self.tdo = []

    def level(self, pin):
        e, k = self.e[pin], self.k[pin]
        while k + 1 < len(e) and e[k + 1][0] <= self.cycle:
            k += 1
        self.k[pin] = k
        return e[k][1]

    def set_ext(self, pin, v):
        assert pin == TDO
        if not self.tdo or self.tdo[-1][1] != v:
            self.tdo.append((self.cycle, v))


def dr_shift_rises(edges):
    """Cycles of the rising TCK edges that shift a DR bit, per DR scan, as
    the TAP state machine follows TMS."""
    tms = edges["tms"]
    scans, state, k = [], "RTI", 0
    for c, v in edges["tck"]:
        if v != 1 or c == 0:
            continue
        while k + 1 < len(tms) and tms[k + 1][0] <= c:
            k += 1
        if state == "SDR":
            scans[-1].append(c)
        nxt = NEXT[state][tms[k][1]]
        if nxt == "SDR" and state != "SDR" and state != "E2D":
            scans.append([])
        state = nxt
    return scans


def broken_tdi(edges, clk_hz, bit=10):
    """TDI inverted for one TCK period around the rising edge that shifts
    bit `bit` of the first DR scan (DATA bit 7 of the first message, a
    DPACC)."""
    h = half(clk_hz)
    r = dr_shift_rises(edges)[0][bit]
    return pj.invert(edges["tdi"], r - h, r + h)


# ---------------------------------------------------------------- firmware runs

def fw_file(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s not found: the firmware is not written yet (KEYER_FW_DIR=%s)"
                    % (p, os.environ.get("KEYER_FW_DIR", "")))
    return p


def run_fw(clk_hz, path=None, msgs=None, seed=SEED):
    msgs = msgs if msgs is not None else messages(seed)
    chain = Chain(seed)
    rig = pj.Rig(fw_file(path), clk_hz)
    rig.add(tap_model(chain, clk_hz))
    rig.send(b"".join(msgs))
    rig.run(cycles=run_cycles(clk_hz, len(msgs)))
    return rig, msgs


def judge_run(rig, msgs, tmp_path, name, seed=SEED):
    cmds, fields, items, reply = expected(msgs, seed)
    got = decoded(rig.vcd(tmp_path / ("%s.vcd" % name), PINS))
    assert not got[3], got[3][:5]
    assert got[0] == cmds, "commands: sigrok read\n%s\nexpected\n%s" % ("\n".join(got[0]), "\n".join(cmds))
    assert got[1] == fields, "IR fields: sigrok read %s, expected %s" % (got[1], fields)
    assert got[2] == items, "BYPASS: sigrok read %s, expected %s" % (got[2], items)
    out = bytes(rig.out[0])
    assert out == reply, "outbox %s, expected %s (the bits on TDO)" % (out.hex(), reply.hex())


# ---------------------------------------------------------------- tests

def _no_fault_lines(report):
    return [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jtag_stm32_fits(clk_hz):
    p = fw_file()
    with open(p) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M), ".equ CLK_HZ, 60000000 missing"
    _, _, words = pj.assemble(p, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    assert not _no_fault_lines(report), report
    if clk_hz == pj.CLOCKS[0]:           # and with no -D: the file's own CLK_HZ
        r = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), p, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        text = (r.stdout + r.stderr).strip()
        assert r.returncode == 0, text
        assert not _no_fault_lines(text), text


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jtag_stm32_decodes(clk_hz, tmp_path):
    seed = SEED + pj.CLOCKS.index(clk_hz)       # other messages and IDCODE at 50 MHz
    rig, msgs = run_fw(clk_hz, seed=seed)
    judge_run(rig, msgs, tmp_path, "fw%d" % (clk_hz // 1_000_000), seed)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jtag_stm32_timing(clk_hz):
    rig, msgs = run_fw(clk_hz)
    faults = timing_faults(rig_edges(rig), clk_hz, rig.cycle) + scan_faults(rig_edges(rig), msgs)
    assert not faults, faults[:10]
    rises = [c for c, v in rig.edges(TCK) if v == 1 and c > 0]
    assert rises, "TCK never rises"


@pj.need_sigrok()
def test_jtag_stm32_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    e = rig_edges(rig)
    assert dr_shift_rises(e), "no DR scan on the pins"
    got = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"tdi": broken_tdi(e, clk)}))
    assert got[0] != expected(msgs)[0]


@pj.need_sigrok()
def test_jtag_stm32_selfcheck_model(tmp_path):
    msgs = messages()
    cmds, fields, items, reply = expected(msgs)
    for clk, kw in ((pj.CLOCKS[0], {}), (pj.CLOCKS[1], {"at_fall": True}),
                    (RTL_CLK_HZ, {"gap": 7 * half(RTL_CLK_HZ)})):
        e, t_end, got_reply = model_wave(msgs, clk, **kw)
        assert got_reply == reply
        assert not timing_faults(e, clk, t_end), timing_faults(e, clk, t_end)[:5]
        assert not scan_faults(e, msgs), scan_faults(e, msgs)
        assert t_end <= run_cycles(clk, len(msgs)) // 2       # the run length leaves room
        got = decoded(pj.write_vcd(tmp_path / ("m%d.vcd" % clk), clk, e, t_end))
        assert got[3] == [] and got[:3] == (cmds, fields, items), got
    # The rig's model of the device (tap_model) puts the same TDO on the pins.
    clk = RTL_CLK_HZ
    e, t_end, _ = model_wave(msgs, clk, gap=3 * half(clk))
    r, mod = _Replay(e), tap_model(Chain(), clk)
    for r.cycle in range(t_end):
        mod(r)
    assert r.tdo == e["tdo"], "tap_model differs from the event model"
    clk = pj.CLOCKS[0]
    e, t_end, _ = model_wave(msgs, clk)
    b = dict(e, tdi=broken_tdi(e, clk))
    got = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, b, t_end))
    assert got[0] != cmds
    # A timing fault is seen: TDI moved to just before a rising edge.
    r = dr_shift_rises(e)[0][3]
    assert timing_faults(dict(e, tdi=pj.invert(e["tdi"], r - 1, r + 1)), clk, t_end)


@pj.need_sigrok()
def test_jtag_stm32_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk, str(null))
    got = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got[:3] != expected(msgs)[:3]
    assert timing_faults(rig_edges(rig), clk, rig.cycle)
    assert scan_faults(rig_edges(rig), msgs)


# ---------------------------------------------------------------- RTL and bench

RTL_MSGS = [bytes([0x0A, 0x02, 0x00, 0x00, 0x00, 0x50]),      # DPACC write CTRL/STAT 0x50000000
            bytes([0x0F, 0xA5]),                              # BYPASS 10100101
            bytes([0x0B, 0x07, 0x78, 0x56, 0x34, 0x12])]      # APACC read A 11, DATA 0x12345678


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    50 MHz): three messages, 14 bytes, no model on TDO (the bench has none),
    so only what the probe sends is compared: the IR names, the two
    requests and the BYPASS bits. TDO reads 0 on the RTL; on the bench it
    is whatever DIO 13 sees, and no TDO-side text is compared."""
    clk = clk_hz
    msgs = RTL_MSGS
    cmds, fields, items, _ = expected(msgs)
    cmds = [c for c in cmds if not c.startswith(("Previous transaction", "IDCODE: "))]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not got[3], got[3][:5]
        gc = [c for c in got[0] if not c.startswith(("Previous transaction", "IDCODE: "))]
        assert gc == cmds, "commands: sigrok read %s, expected %s" % (gc, cmds)
        assert got[1] == fields, "IR fields: sigrok read %s, expected %s" % (got[1], fields)
        assert got[2] == items, "BYPASS: sigrok read %s, expected %s" % (got[2], items)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(b"".join(msgs)), models=[],
                cycles=run_cycles(clk, len(msgs)), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ, 50_000_000))
def test_jtag_stm32_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (at RTL_CLK_HZ) and the bench runs it (at 50 MHz); the timing rules hold
    there too."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(fw_file(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    faults = timing_faults(rig_edges(rig), clk_hz, rig.cycle) + scan_faults(rig_edges(rig), RTL_MSGS)
    assert not faults, faults[:10]
