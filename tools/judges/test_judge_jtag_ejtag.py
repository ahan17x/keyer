"""Judge T2-26: MIPS EJTAG (sigrok `jtag` + `jtag_ejtag`, tier 2).

Keyer is the debug probe: it drives TCK (uo5), TMS (uo6) and TDI (uo7)
and reads TDO (ui3) from an EJTAG target that this judge models on the
pins (`Target`). The host puts scan commands in thread 0's inbox (TASK.md):
0x40 resets the TAP, 0x00-0x1F is a 5-bit instruction-register scan,
0x80-0xBF a data-register scan of 1 to 64 bits followed by its TDI bytes.
The firmware answers every scan with the TDO bits it read.

What is checked:
- fits: 60 and 50 MHz (and the source's own CLK_HZ), at most 256 words,
  keyerasm --check-timing with no LATE, UNBOUNDED or LIMIT line;
- decodes: the recording through sigrok's `jtag` and `jtag_ejtag` at the
  pinned commit equals the prediction from the commands sent and the TDO
  the target drove: jtag's IR/DR bitstrings and every jtag_ejtag row
  (instructions, register names, EJTAG Control fields, FASTDATA, PrAcc),
  with no error annotation; the target saw exactly the scans sent; the
  outbox holds exactly the TDO bits the target drove;
- timing: TCK phases, TMS/TDI only changing while TCK is low and well
  before the rising edge, the TAP path (no Pause, Test-Logic-Reset only for
  command 0x40), measured on the edges in cycles;
- broken: one TDI bit inverted in the recording changes what sigrok reads;
- self-checks without firmware: the judge's own probe waveform, with the
  same Target model run on it, passes; a broken copy fails; `halt` fails.

Decoder behaviour the prediction follows (read in the pinned pd.py files):
`jtag` sends 'NEW STATE UPDATE-DR' before that scan's 'DR TDI'/'DR TDO',
so `jtag_ejtag` names (and, for CONTROL, splits into fields) the *previous*
DR scan, under the instruction current at this scan's Update-DR. A CONTROL
Update-DR after a scan that is not 32 bits gives 'Error: length != 32',
and a FASTDATA scan shorter than 33 bits raises an exception; the judge's
command lists avoid both. See report.md.
"""

import ast
import bisect
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "jtag_ejtag.s"
TCK, TMS, TDI, TDO = 21, 22, 23, 11          # uo5, uo6, uo7, ui3 (bench set, F-007)
PINS = {"tck": TCK, "tms": TMS, "tdi": TDI, "tdo": TDO}
STACK = ["jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms", "jtag_ejtag"]

TCK_HZ = 250_000           # TASK.md: TCK at most 250 kHz (bench analyser at 1 MS/s)
PHASE_MIN_NS = 1900        # every TCK high and low phase
SETUP_NS = 1000            # TMS/TDI stable before a rising TCK edge
TDO_DELAY_NS = 500         # the judge's target changes TDO this long after TCK falls
TAIL_NS = 200_000          # run length: 1.25 x the minimal TCK time + 200 us
RESET = 0x40

# ----------------------------------------------------------------- commands

IR_LEN = 5
REG_LEN = {0x01: 32, 0x03: 32, 0x08: 32, 0x09: 32, 0x0A: 32, 0x0E: 33}   # KT26.7, KT26.8
BYPASSED = (0x1F, 0x0C, 0x0D, 0x05, 0x1E, 0x10)    # Bypass register in the model (KT26.18)


def cmd_ir(code):
    return [code & 0x1F]


def cmd_dr(n, value):
    return [0x80 | (n - 1)] + list((value & ((1 << n) - 1)).to_bytes((n + 7) // 8, "little"))


def parse(cmds):
    """Host bytes -> [("reset",) | ("ir", 5, v) | ("dr", n, v)]."""
    ops, i = [], 0
    while i < len(cmds):
        b = cmds[i]
        if b == RESET:
            ops.append(("reset",))
            i += 1
        elif b < 0x20:
            ops.append(("ir", IR_LEN, b))
            i += 1
        elif 0x80 <= b < 0xC0:
            n = (b & 0x3F) + 1
            k = (n + 7) // 8
            ops.append(("dr", n, int.from_bytes(bytes(cmds[i + 1:i + 1 + k]), "little")))
            i += 1 + k
        else:
            raise ValueError("command byte 0x%02X is not used" % b)
    return ops


def scans(ops):
    return [op for op in ops if op[0] != "reset"]


def min_tck(ops):
    """TCK cycles of the TASK.md paths: reset 6, IR scan 11, DR scan n + 5."""
    return sum(6 if op[0] == "reset" else (IR_LEN + 6 if op[0] == "ir" else op[1] + 5) for op in ops)


def period(clk_hz):
    return clk_hz // TCK_HZ


def budget(ops, clk_hz):
    return int(1.25 * min_tck(ops) * period(clk_hz)) + int(TAIL_NS * clk_hz // 1_000_000_000)


def reply(ops, tdo_bits):
    """The outbox the firmware must produce: per scan, its TDO bits, LSB
    (first shifted) first, ceil(n / 8) bytes."""
    out = []
    for op, bits in zip(scans(ops), tdo_bits):
        v = sum(b << i for i, b in enumerate(bits))
        out += list(v.to_bytes((op[1] + 7) // 8, "little"))
    return bytes(out)


def messages(seed=26, count=4):
    """Each message: a TAP reset, then 3 to 5 accesses. An access is an
    instruction scan and 1 to 3 data scans of that register's length;
    CONTROL gets 2 or 3, so the decoder shows the fields of the first.
    A CONTROL access never follows a last data scan that is not 32 bits
    (jtag_ejtag would report 'Error: length != 32')."""
    rng = random.Random(seed)
    out, last_len = [], None
    for _ in range(count):
        codes = [0x0A, 0x0E, rng.choice((0x08, 0x09)), rng.choice((0x01, 0x03) + BYPASSED)]
        codes += [rng.choice(list(REG_LEN) + list(BYPASSED)) for _ in range(rng.randrange(0, 2))]
        while True:
            rng.shuffle(codes)
            ln, ok = last_len, True
            for c in codes:
                if c == 0x0A and ln not in (None, 32):
                    ok = False
                ln = REG_LEN.get(c, 0)
            if ok:
                break
        cmds = [RESET]
        for c in codes:
            cmds += cmd_ir(c)
            n = REG_LEN.get(c) or rng.choice((1, 7, 8, 9, 16, 32, 40, 64))
            for _ in range(rng.randrange(2, 4) if c == 0x0A else rng.randrange(1, 4)):
                v = rng.getrandbits(n)
                if c == 0x0A:            # Rocc written 0 (acknowledge) and PrAcc 0 (finish) often
                    v &= ~((rng.random() < 0.7) << 31) & ~((rng.random() < 0.6) << 18)
                cmds += cmd_dr(n, v)
                ln = n
            last_len = n
        out.append(cmds)
    return out


# ----------------------------------------------------------------- the target

TAP_NEXT = {
    "TEST-LOGIC-RESET": ("RUN-TEST/IDLE", "TEST-LOGIC-RESET"),
    "RUN-TEST/IDLE": ("RUN-TEST/IDLE", "SELECT-DR-SCAN"),
    "SELECT-DR-SCAN": ("CAPTURE-DR", "SELECT-IR-SCAN"),
    "CAPTURE-DR": ("SHIFT-DR", "EXIT1-DR"),
    "SHIFT-DR": ("SHIFT-DR", "EXIT1-DR"),
    "EXIT1-DR": ("PAUSE-DR", "UPDATE-DR"),
    "PAUSE-DR": ("PAUSE-DR", "EXIT2-DR"),
    "EXIT2-DR": ("SHIFT-DR", "UPDATE-DR"),
    "UPDATE-DR": ("RUN-TEST/IDLE", "SELECT-DR-SCAN"),
    "SELECT-IR-SCAN": ("CAPTURE-IR", "TEST-LOGIC-RESET"),
    "CAPTURE-IR": ("SHIFT-IR", "EXIT1-IR"),
    "SHIFT-IR": ("SHIFT-IR", "EXIT1-IR"),
    "EXIT1-IR": ("PAUSE-IR", "UPDATE-IR"),
    "PAUSE-IR": ("PAUSE-IR", "EXIT2-IR"),
    "EXIT2-IR": ("SHIFT-IR", "UPDATE-IR"),
    "UPDATE-IR": ("RUN-TEST/IDLE", "SELECT-DR-SCAN"),
}                                                   # KT26.3


class Target:
    """An EJTAG TAP with a small processor behind it (M4K manual, KT26.*):
    5-bit IR captured as 00001, IDCODE, IMPCODE, ADDRESS, DATA, CONTROL
    (the EJTAG Control register with Rocc, PrAcc, PRnW, Psz, ProbEn,
    ProbTrap, EjtagBrk, DM ...), FASTDATA (Data then the 1-bit SPrAcc),
    everything else the 1-bit Bypass register. A processor access to dmseg
    is pending at random once Rocc is acknowledged; writing PrAcc = 0 or a
    FASTDATA scan with SPrAcc = 0 finishes it.

    rise(tms, tdi) at each rising TCK edge, fall() at each falling edge
    returns the TDO level to drive; `tdo` is the level driven now. Each
    finished scan is in `log` as (kind, n, tdi_value, [tdo bits])."""

    IDCODE = 0x18ADE04F          # a made-up ID; bit 0 reads 1 (KT26.16)
    IMPCODE = 0x40004000         # EJTAGver 2, NoDMA (KT26.17)

    def __init__(self, seed=1):
        self.rng = random.Random(seed)
        self.state = "TEST-LOGIC-RESET"
        self.ir = 0x01
        self.sr, self.len = 0, 1
        self.tdo = 1
        self.log, self.cur = [], None
        self.rocc, self.pracc, self.prnw, self.psz = 1, 0, 0, 0
        self.perrst = self.prrst = self.proben = self.probtrap = self.dm = 0
        self.addr, self.data = 0xFF200200, 0

    def _new_access(self):
        r = self.rng
        self.pracc, self.prnw, self.psz = 1, r.randrange(2), r.choice((0, 1, 2, 2, 2))
        low = {0: r.randrange(4), 1: r.choice((0, 2)), 2: 0}[self.psz]
        self.addr = 0xFF200000 | (r.randrange(0x40000) << 2) | low
        self.data = r.getrandbits(32)

    def _ecr(self):
        if self.rocc == 0 and not self.pracc and self.rng.random() < 0.6:
            self._new_access()
        doze, halt = int(self.rng.random() < 0.2), int(self.rng.random() < 0.2)
        return (self.rocc << 31 | self.psz << 29 | doze << 22 | halt << 21 | self.perrst << 20
                | self.prnw << 19 | self.pracc << 18 | self.prrst << 16 | self.proben << 15
                | self.probtrap << 14 | self.dm << 3)

    def _capture_dr(self):
        ir = self.ir
        if ir == 0x01:
            return self.IDCODE, 32
        if ir == 0x03:
            return self.IMPCODE, 32
        if ir == 0x08:
            return self.addr, 32
        if ir == 0x09:
            return self.data, 32
        if ir == 0x0A:
            return self._ecr(), 32
        if ir == 0x0E:
            return (self.data << 1) | self.pracc, 33
        return 0, 1

    def _update_dr(self):
        ir, v = self.ir, self.sr
        if ir == 0x09:
            self.data = v
        elif ir == 0x0A and (self.rocc == 0 or not v >> 31 & 1):     # KT26.11
            rocc_was = self.rocc
            if not v >> 31 & 1:
                self.rocc = 0
            self.perrst, self.prrst = v >> 20 & 1, v >> 16 & 1
            self.proben, self.probtrap = v >> 15 & 1, v >> 14 & 1
            if v >> 12 & 1:
                self.dm = 1                    # EjtagBrk: the debug exception is taken
            if not v >> 18 & 1 and self.pracc and not rocc_was:   # KT26.10
                self.pracc = 0
        elif ir == 0x0E and not v & 1 and self.pracc:               # SPrAcc 0: finish
            if not self.prnw:
                self.data = v >> 1
            self.pracc = 0

    def rise(self, tms, tdi):
        st = self.state
        if st in ("SHIFT-DR", "SHIFT-IR"):
            self.cur[2].append(tdi)
            self.cur[3].append(self.tdo)
            self.sr = (self.sr >> 1) | ((tdi & 1) << (self.len - 1))
        elif st == "CAPTURE-IR":
            self.sr, self.len = 1, IR_LEN                            # KT26.5
        elif st == "CAPTURE-DR":
            self.sr, self.len = self._capture_dr()
        self.state = TAP_NEXT[st][1 if tms else 0]
        if self.state in ("CAPTURE-DR", "CAPTURE-IR"):
            self.cur = [self.state[-2:].lower(), 0, [], []]
        elif self.state == "TEST-LOGIC-RESET":
            self.ir = 0x01                                           # KT26.15
        elif self.state in ("UPDATE-DR", "UPDATE-IR"):
            bits = self.cur[2]
            self.log.append((self.cur[0], len(bits), sum(b << i for i, b in enumerate(bits)), self.cur[3]))
            if self.state == "UPDATE-IR":
                self.ir = self.sr & 0x1F
            else:
                self._update_dr()

    def fall(self):
        return (self.sr & 1) if self.state in ("SHIFT-DR", "SHIFT-IR") else 1


class TargetModel:
    """`target` on the pins, as a Rig model (rig.cycle, rig.level,
    rig.set_ext): TCK edges call rise()/fall(); TDO changes `delay` cycles
    after each falling edge."""

    def __init__(self, target, delay):
        self.target, self.delay = target, delay
        self.tck, self.due, self.started = 0, None, False

    def __call__(self, rig):
        if not self.started:                 # TDO high (not shifting) from the start
            rig.set_ext(TDO, self.target.tdo)
            self.started = True
        if self.due is not None and rig.cycle >= self.due[0]:
            self.target.tdo = self.due[1]
            rig.set_ext(TDO, self.target.tdo)
            self.due = None
        tck = rig.level(TCK)
        if tck and not self.tck:
            self.target.rise(rig.level(TMS), rig.level(TDI))
        elif self.tck and not tck:
            self.due = (rig.cycle + self.delay, self.target.fall())
        self.tck = tck


# ----------------------------------------------------------------- the judge's own probe

def model_edges(ops, clk_hz, high=None, low=None, setup=None, idle_tck=2, shortcut=False,
                gap_every=0, gap=0):
    """The judge's own probe waveform of `ops`. By default TCK_HZ with
    TMS/TDI changing a quarter period after TCK falls. The arguments move it
    to the limits TASK.md allows: `high`/`low` phases and `setup` (TMS/TDI
    change that many cycles before the rise; `setup == low`: in the cycle
    TCK falls) in cycles, `idle_tck` Run-Test/Idle clocks after a scan,
    `shortcut` (Update straight to Select-DR-Scan when a scan follows), TCK
    held low `gap` extra cycles every `gap_every` clocks. Returns
    ({tck, tms, tdi: edges}, t_end)."""
    T = period(clk_hz)
    high = high or T // 2
    low = low or T - high
    setup = setup or low // 2
    seq = []                                      # (tms, tdi) for each TCK cycle
    for i, op in enumerate(ops):
        if op[0] == "reset":
            seq += [(1, 0)] * 5 + [(0, 0)]
            continue
        n, v = op[1], op[2]
        seq += [(m, 0) for m in ((1, 1, 0, 0) if op[0] == "ir" else (1, 0, 0))]
        seq += [(1 if j == n - 1 else 0, v >> j & 1) for j in range(n)]
        seq.append((1, 0))                        # Exit1 -> Update
        if not (shortcut and i + 1 < len(ops) and ops[i + 1][0] != "reset"):
            seq += [(0, 0)] * (1 + idle_tck)      # -> Run-Test/Idle
    e = {"tck": [(0, 0)], "tms": [(0, 0)], "tdi": [(0, 0)]}
    t = T // 2                                    # a falling edge (or reset) at t
    for k, (m, d) in enumerate(seq):
        if gap_every and k and k % gap_every == 0:
            t += gap
        e["tms"].append((t + low - setup, m))
        e["tdi"].append((t + low - setup, d))
        e["tck"].append((t + low, 1))
        e["tck"].append((t + low + high, 0))
        t += low + high
    sig = {k: _clean(v) for k, v in e.items()}
    return sig, t + T


def _clean(edges):
    out = []
    for c, v in edges:
        if out and out[-1][0] == c:
            out[-1] = (c, v)
            if len(out) > 1 and out[-2][1] == v:
                out.pop()
            continue
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


class _Wire:
    """Stands in for a Rig for TargetModel over a fixed probe waveform."""

    def __init__(self, sig):
        self.sig = sig
        self.idx = {k: 0 for k in sig}
        self.cycle = 0
        self.tdo = [(0, 1)]

    def level(self, pin):
        name = {TCK: "tck", TMS: "tms", TDI: "tdi"}[pin]
        e, i = self.sig[name], self.idx[name]
        while i + 1 < len(e) and e[i + 1][0] <= self.cycle:
            i += 1
        self.idx[name] = i
        return e[i][1]

    def set_ext(self, pin, v):
        if self.tdo[-1][1] != v:
            self.tdo.append((self.cycle, v))


def model_run(ops, clk_hz, seed=1, **limits):
    """The judge's probe waveform (model_edges(**limits)) with the Target
    model driving TDO through TargetModel, as on the Rig (visiting only the
    cycles where something happens): (signals, t_end, target)."""
    sig, t_end = model_edges(ops, clk_hz, **limits)
    tgt = Target(seed)
    w = _Wire(sig)
    f = TargetModel(tgt, int(TDO_DELAY_NS * clk_hz // 1_000_000_000))
    pts = sorted({c for e in sig.values() for c, _ in e} | {c + 1 for e in sig.values() for c, _ in e})
    k = 0
    while k < len(pts):
        w.cycle = pts[k]
        f(w)
        k += 1
        if f.due is not None and (k >= len(pts) or f.due[0] < pts[k]):
            pts.insert(k, f.due[0])
    return dict(sig, tdo=w.tdo), t_end, tgt


def tdo_values(tgt):
    return [sum(b << i for i, b in enumerate(bits)) for _, _, _, bits in tgt.log]


# ----------------------------------------------------------------- what sigrok must read

STATE_MAP = {0x01: 1, 0x03: 2, 0x09: 3, 0x08: 4, 0x0A: 5, 0x0E: 6}   # pd.py ejtag_state_map
_TABLES = {}


def tables():
    """ejtag_insn, ejtag_reg and ejtag_control_reg from the pinned pd.py."""
    if not _TABLES:
        tree = ast.parse(pj.decoder_source("jtag_ejtag", "pd.py"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                    and node.targets[0].id in ("ejtag_insn", "ejtag_reg", "ejtag_control_reg"):
                _TABLES[node.targets[0].id] = ast.literal_eval(node.value)
    return _TABLES


def bitstring(kind, n, v):
    b = format(v, "0%db" % n) if n else ""
    return "%s: %s (0x%x), %d bits" % (kind, b, v, n)


def expected(ops, tdo=None):
    """{row: [texts]} that sigrok's jtag and jtag_ejtag put out for `ops`,
    with `tdo` the TDO value of each scan (None: rows that depend on TDO
    are left out)."""
    t = tables()
    insn, reg, ctl = t["ejtag_insn"], t["ejtag_reg"], t["ejtag_control_reg"]
    rows = {k: [] for k in ("Bitstrings (TDI)", "Instructions", "Registers", "Control fields in")}
    if tdo is not None:
        rows.update({k: [] for k in ("Bitstrings (TDO)", "Control fields out", "PrAcc")})
    timed = []                       # (scan index, order, row, text) for rows that are not in scan order
    state, last = 0, None
    pr = {"addr_out": None, "data_in": None, "data_out": None}
    for k, op in enumerate(scans(ops)):
        kind, n, v = op
        o = tdo[k] if tdo is not None else None
        rows["Bitstrings (TDI)"].append(bitstring(kind.upper() + " TDI", n, v))
        if tdo is not None:
            rows["Bitstrings (TDO)"].append(bitstring(kind.upper() + " TDO", n, o))
        if kind == "ir":
            if v in insn:
                rows["Instructions"].append("%s: %s (0x%02X)" % (insn[v][0], insn[v][1], v))
            else:
                rows["Instructions"].append("0x%02X" % v)
            state = STATE_MAP.get(v, 0)
            continue
        if last is not None and state != 0:              # Update-DR: the previous scan
            lk, ln, lv, lo = last
            timed.append((lk, -1, "Registers", reg[state]))
            if state == 5:
                assert ln == 32, "the command list makes jtag_ejtag report a length error"
                for f in ctl:
                    hi, lo_bit, _, desc = f
                    width = hi - lo_bit + 1
                    if len(desc) >= 2:
                        x = lv >> lo_bit & ((1 << width) - 1)
                        timed.append((lk, lo_bit, "Control fields in", desc[1][x] if x < len(desc[1]) else "?"))
                    if lo is not None:
                        x = lo >> lo_bit & ((1 << width) - 1)
                        timed.append((lk, lo_bit, "Control fields out", desc[0][x] if x < len(desc[0]) else "?"))
                if lo is not None and not lv >> 18 & 1 and lo >> 18 & 1:
                    s = "PrAcc: " + ("Store" if lo >> 19 & 1 else "Load/Fetch")
                    if pr["addr_out"] is not None:
                        s += ", A: 0x%08X" % pr["addr_out"]
                    d = pr["data_out"] if lo >> 19 & 1 else pr["data_in"]
                    if d is not None:
                        s += ", D: 0x%08X" % d
                    pr = {"addr_out": None, "data_in": None, "data_out": None}
                    timed.append((lk, 99, "PrAcc", s))
        if state == 4:
            pr["addr_out"] = o
        elif state == 3:
            pr["data_in"], pr["data_out"] = v, o
        elif state == 6:
            assert n >= 33, "a FASTDATA scan under 33 bits stops jtag_ejtag"
            timed.append((k, 0, "Control fields in", "%d" % (v & 1)))
            timed.append((k, 1, "Control fields in", "0x%08X" % (v >> 1 & 0xFFFFFFFF)))
            if o is not None:
                timed.append((k, 0, "Control fields out", "%d" % (o & 1)))
                timed.append((k, 1, "Control fields out", "0x%08X" % (o >> 1 & 0xFFFFFFFF)))
        last = (k, n, v, o)
    for _, _, row, text in sorted(timed, key=lambda x: (x[0], x[1])):
        if row in rows:
            rows[row].append(text)
    return rows


def decoded(vcd):
    """({row: [texts]} of jtag's bitstrings and every jtag_ejtag row, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "rror" in a.text or "arning" in a.row or "arning" in a.text]
    rows = {}
    for a in anns:
        if a.pd.startswith("jtag_ejtag") or a.row.startswith("Bitstrings"):
            rows.setdefault(a.row, []).append(a.text)
    return rows, problems


def compare(got, want):
    """A list of differences between decoded rows and the prediction."""
    diffs = []
    for row, texts in want.items():
        g = got.get(row, [])
        if g != texts:
            i = next((j for j in range(min(len(g), len(texts))) if g[j] != texts[j]), min(len(g), len(texts)))
            diffs.append("%s: %d read, %d expected; first difference at %d: read %r, expected %r"
                         % (row, len(g), len(texts), i, g[i] if i < len(g) else None,
                            texts[i] if i < len(texts) else None))
    for row in got:
        if row not in want and row not in ("Bitstrings (TDO)", "Control fields out", "PrAcc"):
            diffs.append("%s: unexpected row (%d annotations)" % (row, len(got[row])))
    return diffs


def check_decode(vcd, ops, tdo=None):
    got, problems = decoded(vcd)
    assert not problems, "error annotations: %s" % [(a.row, a.text) for a in problems[:5]]
    diffs = compare(got, expected(ops, tdo))
    assert not diffs, "sigrok read something else:\n  " + "\n  ".join(diffs[:8])


# ----------------------------------------------------------------- timing on the edges

def tap_walk(sig, start="RUN-TEST/IDLE"):
    """Replay TMS/TDI at TCK's rising edges (the decoder's start state):
    (scans [(kind, n, value)], states visited, entries into
    Test-Logic-Reset, [cycle of each Shift rising edge])."""
    def at(e, c):
        v = e[0][1]
        for cc, vv in e:
            if cc > c:
                break
            v = vv
        return v
    state, out, visited, tlr, bits, shifts = start, [], set(), 0, None, []
    for (c0, v0), (c1, v1) in zip(sig["tck"], sig["tck"][1:]):
        if not (v0 == 0 and v1 == 1):
            continue
        tms, tdi = at(sig["tms"], c1), at(sig["tdi"], c1)
        if state.startswith("SHIFT-"):
            bits.append(tdi)
            shifts.append(c1)
        new = TAP_NEXT[state][tms]
        if new.startswith("CAPTURE-"):
            bits = []
        if new.startswith("UPDATE-"):
            out.append((new[-2:].lower(), len(bits), sum(b << i for i, b in enumerate(bits))))
        if new == "TEST-LOGIC-RESET" and state != new:
            tlr += 1
        visited.add(new)
        state = new
    return out, visited, tlr, shifts


def timing_faults(sig, ops, clk_hz):
    """The TASK.md wire rules, measured in cycles. Returns a list of faults."""
    faults = []
    ph = int(PHASE_MIN_NS * clk_hz // 1_000_000_000)
    su = int(SETUP_NS * clk_hz // 1_000_000_000)
    tck = sig["tck"]
    if tck[0][1] != 0:
        faults.append("TCK is not low at reset")
    for (c0, v0), (c1, _) in zip(tck[1:], tck[2:]):      # phases after the first edge
        if c1 - c0 < ph:
            faults.append("TCK %s for %d cycles at cycle %d (at least %d)" % ("high" if v0 else "low", c1 - c0, c0, ph))
    cyc = [c for c, _ in tck]
    rises = [c for c, v in tck if v == 1]
    for name in ("tms", "tdi"):
        for c, _ in sig[name][1:]:
            i = bisect.bisect_right(cyc, c) - 1          # the last TCK edge at or before c
            if tck[i][1] == 1:
                faults.append("%s changes at cycle %d while TCK is high" % (name.upper(), c))
            j = bisect.bisect_left(rises, c)
            if j < len(rises) and rises[j] - c < su:
                faults.append("%s changes %d cycles before TCK rises at %d (at least %d)"
                              % (name.upper(), rises[j] - c, rises[j], su))
    got, visited, tlr, _ = tap_walk(sig)
    if visited & {"PAUSE-DR", "PAUSE-IR"}:
        faults.append("the TAP was taken through %s" % sorted(visited & {"PAUSE-DR", "PAUSE-IR"}))
    resets = sum(1 for op in ops if op[0] == "reset")
    if tlr != resets:
        faults.append("Test-Logic-Reset entered %d times for %d reset commands" % (tlr, resets))
    if got != scans(ops):
        i = next((j for j in range(min(len(got), len(scans(ops)))) if got[j] != scans(ops)[j]),
                 min(len(got), len(scans(ops))))
        faults.append("scans on the wire differ from the commands at scan %d of %d: %s, expected %s"
                      % (i, len(scans(ops)), got[i] if i < len(got) else None,
                         scans(ops)[i] if i < len(scans(ops)) else None))
    return faults


# ----------------------------------------------------------------- firmware runs

def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware under test)" % pj.fw_path(FW))


def run_fw(clk_hz, path=None, msgs=None):
    if path is None:
        need_fw()
    msgs = msgs or messages()
    cmds = [b for m in msgs for b in m]
    ops = parse(cmds)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    tgt = Target()
    rig.add(TargetModel(tgt, rig.cycles(TDO_DELAY_NS)))
    rig.send(cmds)
    rig.run(cycles=budget(ops, clk_hz))
    return rig, ops, tgt


def signals(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def check_target_and_outbox(rig, ops, tgt):
    seen = [(k, n, v) for k, n, v, _ in tgt.log]
    assert seen == scans(ops), "the target saw %d scans, %d were sent; first difference: %s" % (
        len(seen), len(scans(ops)),
        next(((a, b) for a, b in zip(seen, scans(ops)) if a != b), "a missing scan"))
    want = reply(ops, [bits for _, _, _, bits in tgt.log])
    got = bytes(rig.out[0])
    assert got == want, "outbox %s, the target drove %s" % (got.hex(), want.hex())


@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_jtag_ejtag_fits(clk_hz):
    need_fw()
    path = pj.fw_path(FW)
    if clk_hz is None:          # the source's own .equ CLK_HZ, no -D
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "check-timing lines CI refuses (waived or not):\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jtag_ejtag_decodes(clk_hz, tmp_path):
    rig, ops, tgt = run_fw(clk_hz)
    check_target_and_outbox(rig, ops, tgt)
    check_decode(rig.vcd(tmp_path / "fw.vcd", PINS), ops, tdo_values(tgt))


def test_jtag_ejtag_timing():
    rig, ops, _ = run_fw(pj.CLOCKS[0])
    faults = timing_faults(signals(rig), ops, pj.CLOCKS[0])
    assert not faults, "\n".join(faults[:10])


def _break(sig, ops):
    """TDI inverted around one rising edge in Shift: the 16th bit shifted
    (the first scan is a 5-bit IR scan, so this is a data bit)."""
    _, _, _, shifts = tap_walk(sig)
    c = shifts[IR_LEN + 10]
    q = (c - [cc for cc, v in sig["tck"] if v == 0 and cc < c][-1]) // 2
    return pj.invert(sig["tdi"], c - q, c + q)


@pj.need_sigrok()
def test_jtag_ejtag_broken(tmp_path):
    rig, ops, tgt = run_fw(pj.CLOCKS[0])
    sig = signals(rig)
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"tdi": _break(sig, ops)})
    with pytest.raises(AssertionError):
        check_decode(vcd, ops, tdo_values(tgt))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jtag_ejtag_selfcheck_model(clk_hz, tmp_path):
    msgs = messages()
    ops = parse([b for m in msgs for b in m])
    sig, t_end, tgt = model_run(ops, clk_hz)
    assert [(k, n, v) for k, n, v, _ in tgt.log] == scans(ops)
    tdo = tdo_values(tgt)
    assert not timing_faults(sig, ops, clk_hz)
    assert min_tck(ops) * period(clk_hz) < budget(ops, clk_hz)
    vcd = pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end)
    check_decode(vcd, ops, tdo)
    want = expected(ops, tdo)
    assert want["PrAcc"] and want["Control fields out"], "the messages show no processor access"
    broken = dict(sig, tdi=_break(sig, ops))
    with pytest.raises(AssertionError):
        check_decode(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, broken, t_end), ops, tdo)
    assert any("PAUSE" in f for f in timing_faults(dict(sig, tms=pj.invert(sig["tms"], *_pause_window(sig))),
                                                   ops, clk_hz))
    fast, _ = model_edges(ops, clk_hz // 2)          # TCK at 500 kHz
    assert any("TCK high" in f for f in timing_faults(fast, ops, clk_hz))
    late = dict(sig, tdi=[(c + period(clk_hz) // 4 if i else c, v) for i, (c, v) in enumerate(sig["tdi"])])
    assert any("before TCK rises" in f for f in timing_faults(late, ops, clk_hz))
    # The limits TASK.md gives the writer, decoded by sigrok as well.
    ns = lambda x: int(x * clk_hz // 1_000_000_000)          # noqa: E731
    for name, lim in (("limits", dict(high=ns(PHASE_MIN_NS), low=ns(PHASE_MIN_NS), setup=ns(SETUP_NS),
                                      idle_tck=0, shortcut=True, gap_every=37, gap=ns(50_000))),
                      ("at-fall", dict(setup=period(clk_hz) // 2, idle_tck=5, gap_every=101, gap=ns(3_000)))):
        sig, t_end, tgt = model_run(ops, clk_hz, **lim)
        assert [(k, n, v) for k, n, v, _ in tgt.log] == scans(ops), name
        assert not timing_faults(sig, ops, clk_hz), (name, timing_faults(sig, ops, clk_hz)[:3])
        check_decode(pj.write_vcd(tmp_path / ("%s.vcd" % name), clk_hz, sig, t_end), ops, tdo_values(tgt))


def _pause_window(sig):
    """TMS inverted over the TCK period after the first Exit1-IR: TMS low
    at that rising edge takes the TAP to Pause-IR."""
    _, _, _, shifts = tap_walk(sig)
    rises = [c for c, v in sig["tck"] if v == 1]
    after = rises[rises.index(shifts[4]) + 1]          # the first IR scan's 5th bit -> Exit1-IR
    falls = [c for c, v in sig["tck"] if v == 0]
    return [c for c in falls if c < after][-1], [c for c in falls if c > after][0]


@pj.need_sigrok()
def test_jtag_ejtag_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, ops, tgt = run_fw(pj.CLOCKS[0], str(null))
    assert not tgt.log and not rig.out[0]
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n.vcd", PINS), ops)


# ----------------------------------------------------------------- RTL and bench

def rtl_message():
    """16 bytes: reset, CONTROL with two 32-bit scans (the first is shown
    field by field), FASTDATA, BYPASS with an 8-bit scan."""
    return ([RESET] + cmd_ir(0x0A) + cmd_dr(32, 0x0004D000) + cmd_dr(32, 0x8000C000)
            + cmd_ir(0x0E) + cmd_ir(0x1F) + cmd_dr(8, 0xA5))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench (tools/bench_catalogue.py): one
    message, no model of the target (the bench cannot run one): TDO stays
    at its level, and the check compares what the decoder reads of TDI:
    jtag's IR/DR TDI bitstrings and jtag_ejtag's instructions, register
    names and Control fields written. TDO is not judged here."""
    msg = rtl_message()
    ops = parse(msg)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), ops)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(msg), models=[],
                cycles=budget(ops, clk_hz), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_jtag_ejtag_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
