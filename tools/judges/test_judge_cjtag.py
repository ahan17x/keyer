"""Judge for catalogue protocol 23, cjtag: compact JTAG (IEEE 1149.7) in
the OScan1 format on two pins, TCKC and TMSC (TASK.md, facts K23.n).

Keyer is the debug and test system (DTS, the probe): it drives TCKC on uo5
and TMSC on uio4, brings the target online with the reset escape, the
selection escape and the 12-bit OAC/EC/CP, then runs one DR scan per host
message in OScan1 packets (nTDI, TMS, TDO) at 100 kHz. The judge plays the
target system (TS) with a Python model on the pins: it drives TDO in the
third bit of every packet and keeps TMSC at its last level otherwise. The
firmware must therefore also receive: it returns the TDO bytes in its
outbox.

sigrok's `cjtag` decoder reads the recording: its DR TDI bitstrings must be
the host's messages and its DR TDO bitstrings the target's reply; the
timing the decoder does not check is measured on the edges.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "cjtag.s"
TCKC = 21                 # uo5
TMSC = 4                  # uio4
PINS = {"tckc": TCKC, "tmsc": TMSC}
TCKC_HZ = 100_000         # bit clock; T = 10 us
STACK = ["cjtag:tckc=tckc:tmsc=tmsc"]
OAC_BITS = [0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0]   # OAC 1100, EC 1000, CP 0000, LSB first (K23.5)
RESET_EDGES = 8           # K23.3
SELECT_EDGES = 6          # K23.4: the decoder accepts exactly 6
PAD_CLOCKS = 3            # K23.6
TOL = 0.01                # TCKC period and phase tolerance (TASK.md)
RESP_SEED = 1149


# ---------------------------------------------------------------- content

def messages():
    rng = random.Random(23)
    return [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))) for _ in range(4)]


def inbox(msgs):
    out = []
    for m in msgs:
        out += [len(m)] + list(m)
    return out


def response(nbytes):
    """The bytes the target shifts out on TDO in SHIFT-DR, in order, over
    all scans of a run."""
    rng = random.Random(RESP_SEED)
    return bytes(rng.randrange(256) for _ in range(nbytes))


def split(data, msgs):
    out, i = [], 0
    for m in msgs:
        out.append(data[i:i + len(m)])
        i += len(m)
    return out


def bits_to_bytes(bits):
    return bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8))


def period(clk_hz):
    return clk_hz / TCKC_HZ


# ---------------------------------------------------------------- the target

_ST = ("TEST-LOGIC-RESET RUN-TEST/IDLE SELECT-DR-SCAN CAPTURE-DR SHIFT-DR EXIT1-DR PAUSE-DR "
       "EXIT2-DR UPDATE-DR SELECT-IR-SCAN CAPTURE-IR SHIFT-IR EXIT1-IR PAUSE-IR EXIT2-IR "
       "UPDATE-IR").split()
NEXT = {                  # IEEE 1149.1 TAP controller (K23.10): state: (TMS = 0, TMS = 1)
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
}


class Target:
    """The TS on the pins, a model(rig) called before every cycle. It uses
    only rig.cycle, rig.level and rig.set_ext (the Rig interface the RTL and
    bench runs provide).

    Escapes: TMSC edges counted while TCKC is high, judged at the falling
    edge (8 or more: reset, offline; 6 or 7 after a reset: selection, the
    next 12 rising edges are OAC, EC, CP; anything else is an error). Online
    in OScan1: rising edges in threes, nTDI, TMS, TDO; the TAP advances at
    the third. From the falling edge that starts a TDO bit to its rising
    edge the target drives TMSC with TDO (the next response bit in SHIFT-DR,
    0 elsewhere); at all other times a keeper holds TMSC at its last level.
    """

    def __init__(self, resp=None):
        self.resp_bits = []
        for b in (resp if resp is not None else response(64)):
            self.resp_bits += [(b >> i) & 1 for i in range(8)]
        self.resp_pos = 0
        self.prev = None          # (tckc, tmsc)
        self.count = 0
        self.toggles = []
        self.phase = "offline"
        self.reset_seen = False
        self.oac = []
        self.slot = 0
        self.tap = "TEST-LOGIC-RESET"
        self.cur = {}
        self.driving = False
        self.tdo = 0
        self.rises = []           # dicts: c, fall, kind, tmsc, toggles
        self.packets = []         # dicts: rises (3), falls, tdi, tms, tdo, state
        self.scans = []           # dicts: first, last (packet indices), tdi, tdo (bit lists)
        self.errors = []
        self.drive_log = []       # filled by a DriveProbe in simulation runs
        self._scan = None

    def __call__(self, rig):
        c = rig.cycle
        tck = rig.level(TCKC)
        tms = rig.level(TMSC)
        if self.prev is not None:
            ptck, ptms = self.prev
            if tck and ptck and tms != ptms:
                self.count += 1
                self.toggles.append(c)
            elif tck and not ptck:
                self._rise(c, tms)
            elif ptck and not tck:
                self._fall(c)
        rig.set_ext(TMSC, self.tdo if self.driving else tms)
        self.prev = (tck, tms)

    def _rise(self, c, tms):
        self.count = 0
        self.toggles = []
        rec = dict(c=c, fall=None, kind=self.phase, tmsc=tms, toggles=[])
        self.rises.append(rec)
        if self.phase == "oac":
            self.oac.append(tms)
            if len(self.oac) == 12:
                if self.oac == OAC_BITS:
                    self.phase, self.slot, self.tap = "online", 0, "TEST-LOGIC-RESET"
                else:
                    self.errors.append("OAC/EC/CP %s at cycle %d, expected %s" % (self.oac, c, OAC_BITS))
                    self.phase = "offline"
        elif self.phase == "online":
            rec["kind"] = ("ntdi", "tms", "tdo")[self.slot]
            if self.slot == 0:
                self.cur = dict(rises=[c], tdi=1 - tms)
            elif self.slot == 1:
                self.cur["rises"].append(c)
                self.cur["tms"] = tms
            else:
                self.driving = False          # released at the rising edge; the keeper holds
                p = self.cur
                p["rises"].append(c)
                p["tdo"] = self.tdo
                p["state"] = self.tap
                idx = len(self.packets)
                self.packets.append(p)
                if self.tap == "RUN-TEST/IDLE" and p["tms"] == 1:
                    self._scan = dict(first=idx, tdi=[], tdo=[])
                if self.tap == "SHIFT-DR" and self._scan is not None:
                    self._scan["tdi"].append(p["tdi"])
                    self._scan["tdo"].append(p["tdo"])
                if self.tap == "UPDATE-DR" and self._scan is not None:
                    self._scan["last"] = idx
                    self.scans.append(self._scan)
                    self._scan = None
                if self.tap.endswith("-IR") or self.tap == "SELECT-IR-SCAN":
                    self.errors.append("TAP in %s at cycle %d (only DR scans are asked for)" % (self.tap, c))
                self.tap = NEXT[self.tap][p["tms"]]
            self.slot = (self.slot + 1) % 3

    def _fall(self, c):
        if self.rises:
            self.rises[-1]["fall"] = c
        n = self.count
        self.count = 0
        if n:
            self.rises[-1]["kind"] = "escape"
            self.rises[-1]["toggles"] = list(self.toggles)
            if n >= 8:
                self.phase, self.reset_seen, self.oac = "offline", True, []
            elif n in (6, 7) and self.phase == "offline" and self.reset_seen:
                self.phase, self.oac = "oac", []
            else:
                self.errors.append("escape of %d TMSC edges (TCKC high from %d to %d) in phase %s"
                                   % (n, self.rises[-1]["c"], c, self.phase))
                self.phase = "offline"
            self.driving = False
            return
        if self.phase == "online" and self.slot == 2:
            if self.tap == "SHIFT-DR":
                bit = self.resp_bits[self.resp_pos % len(self.resp_bits)]
                self.resp_pos += 1
            else:
                bit = 0
            self.driving, self.tdo = True, bit
            self.cur["falls"] = [c]


class DriveProbe:
    """Simulation only: records (cycle, the core drives TMSC) on change into
    `log` (a target's drive_log) for the timing rules."""

    def __init__(self, log):
        self.log = log

    def __call__(self, rig):
        d = rig.driven(TMSC)
        if not self.log or self.log[-1][1] != d:
            self.log.append((rig.cycle, d))


# ---------------------------------------------------------------- the judge's own DTS waveform

def dts_events(msgs, clk_hz, q=None, setup=None, esc=None, gap_t=3, release=True):
    """The DTS side as (cycle, 'tck' | 'out' | 'oe', level) events: what the
    firmware is asked to do. q is the quarter period; setup the time from a
    TMSC change to the next rising edge; esc the spacing of escape toggles
    (defaults T/4, T/4, T/2); release=False keeps TMSC driven in TDO bits."""
    T = period(clk_hz)
    q = q if q is not None else T / 4
    setup = setup if setup is not None else T / 4
    esc = esc if esc is not None else T / 2
    ev = []
    t = [4 * q]

    def at(dt, kind, v):
        ev.append((int(round(t[0] + dt)), kind, v))

    ev.append((int(round(2 * q)), "out", 0))
    ev.append((int(round(2 * q)), "oe", 1))

    def escape(n):
        at(2 * q, "tck", 1)
        for k in range(1, n + 1):
            at(2 * q + k * esc, "out", k & 1)
        at(2 * q + (n + 1) * esc, "tck", 0)
        t[0] += 2 * q + (n + 1) * esc

    def bit(v, release=False):
        at(2 * q - setup, "out", v)
        at(2 * q - setup, "oe", 1)
        at(2 * q, "tck", 1)
        if release:
            at(3 * q, "oe", 0)
        at(4 * q, "tck", 0)
        t[0] += 4 * q

    def tdo_bit():
        at(2 * q, "tck", 1)
        at(4 * q, "tck", 0)
        t[0] += 4 * q

    def packet(tdi, tms):
        bit(1 - tdi)
        bit(tms, release=release)
        tdo_bit()

    escape(RESET_EDGES)
    for _ in range(PAD_CLOCKS):
        bit(0)
    escape(SELECT_EDGES)
    for b in OAC_BITS:
        bit(b)
    packet(0, 0)
    for m in msgs:
        t[0] += gap_t * T
        for tms in (1, 0, 0):
            packet(0, tms)
        bits = [(b >> i) & 1 for b in m for i in range(8)]
        for i, b in enumerate(bits):
            packet(b, 1 if i == len(bits) - 1 else 0)
        packet(0, 1)
        packet(0, 0)
    t_end = int(t[0] + 4 * T)
    ev.sort(key=lambda e: e[0])
    return ev, t_end


class Replay:
    """A stand-in for pj.Rig that plays dts_events on the pins and runs the
    same line models, so the judge's own waveform goes through the same
    target, recording and checks as the firmware's."""

    def __init__(self, clk_hz, events, t_end, pullups=1):
        self.clk_hz = int(clk_hz)
        self.events = events
        self.t_end = t_end
        self.models = []
        self._c = 0
        self.tck, self.out, self.oe, self.ext = 0, 0, 0, pullups
        self.trace = [(0, self._pad())]
        self._i = 0
        self._apply()

    def _pad(self):
        tm = self.out if self.oe else self.ext
        return (tm << TMSC) | (self.tck << TCKC)

    def _apply(self):
        ev = self.events
        while self._i < len(ev) and ev[self._i][0] <= self._c:
            _, k, v = ev[self._i]
            setattr(self, k, v)
            self._i += 1

    @property
    def cycle(self):
        return self._c

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return (self._pad() >> pin) & 1

    def driven(self, pin):
        return pin >= 16 or bool(self.oe)

    def set_ext(self, pin, v):
        assert pin == TMSC
        self.ext = 1 if v else 0

    def add(self, model):
        self.models.append(model)
        return model

    def run(self, cycles=None):
        end = self.t_end if cycles is None else self._c + cycles
        while self._c < end:
            for mod in self.models:
                mod(self)
            self._c += 1
            self._apply()
            p = self._pad()
            if p != self.trace[-1][1]:
                self.trace.append((self._c, p))

    def edges(self, pin, trace=None):
        return pj.Rig.edges(self, pin, trace)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self._c, res_ns)


def model_run(msgs, clk_hz, **kw):
    ev, t_end = dts_events(msgs, clk_hz, **kw)
    rig = Replay(clk_hz, ev, t_end)
    tgt = rig.add(Target(response(sum(len(m) for m in msgs))))
    rig.add(DriveProbe(tgt.drive_log))
    rig.run()
    return rig, tgt


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """{'tdi': [bytes per DR scan], 'tdo': [...], 'ir': [...], 'oac': [bits],
    'states': set, 'problems': [...]} as sigrok's cjtag decoder reads it."""
    out = dict(tdi=[], tdo=[], ir=[], oac=[], states=set(), problems=[])
    try:
        anns = pj.decode(vcd, STACK)
    except pj.SigrokError as e:
        # The decoder raises (TDI None in a shift state) when an escape it
        # did not take for a selection leaves it reading four-wire JTAG.
        out["problems"].append("sigrok failed: %s" % str(e)[-400:])
        return out
    for a in anns:
        if "arning" in a.row or "rror" in a.row or "rror" in a.text:
            out["problems"].append(a)
        if a.row == "Bitstrings (TDI)" or a.row == "Bitstrings (TDO)":
            head, _, rest = a.text.partition(": ")
            if head.startswith("IR"):
                out["ir"].append(a.text)
                continue
            bits, _, tail = rest.partition(" (")
            n = int(tail.split(", ")[1].split()[0])
            v = int(bits, 2) if bits else 0
            if len(bits) != n or n % 8:
                out["problems"].append(a)
                continue
            data = v.to_bytes(n // 8, "little")
            out["tdi" if head == "DR TDI" else "tdo"].append(data)
        elif a.row == "Bits (TMS)":
            out["oac"].append(int(a.text))
        elif a.row == "CJTAG states":
            out["states"].add(a.text)
    return out


def verdict(got, msgs, resp):
    """Problems (a list of strings) with a decode against what was sent."""
    bad = []
    if got["problems"]:
        bad.append("decoder problems: %s" % (got["problems"][:5],))
    if got["oac"] != OAC_BITS:
        bad.append("OAC/EC/CP bits read %s, expected %s" % (got["oac"], OAC_BITS))
    if "OSCAN1" not in got["states"]:
        bad.append("the decoder never reached OSCAN1 (states %s)" % sorted(got["states"]))
    if got["ir"]:
        bad.append("IR scans %s (only DR scans are asked for)" % got["ir"][:3])
    want = [bytes(m) for m in msgs]
    if got["tdi"] != want:
        bad.append("DR TDI sent %s, sigrok read %s" % ([m.hex() for m in want], [m.hex() for m in got["tdi"]]))
    if got["tdo"] != split(resp, msgs):
        bad.append("DR TDO driven %s, sigrok read %s" % ([m.hex() for m in split(resp, msgs)],
                                                         [m.hex() for m in got["tdo"]]))
    return bad


# ---------------------------------------------------------------- timing

def timing_problems(rig, tgt, msgs):
    """What the decoder does not check (TASK.md, rules W1 to W6), measured
    in cycles on the recording and the target's log."""
    clk = rig.clk_hz
    T = period(clk)
    half_lo, half_hi = T / 2 * (1 - TOL) - 1, T / 2 * (1 + TOL) + 1
    per_lo, per_hi = T * (1 - TOL) - 1, T * (1 + TOL) + 1
    quarter = T / 4 * (1 - TOL) - 1
    clear = clk / 500_000 - 1               # 2 us
    bad = list(tgt.errors)
    tck = rig.edges(TCKC)
    tms = rig.edges(TMSC)
    rises = [c for c, v in tck if v == 1 and c > 0]
    falls = [c for c, v in tck if v == 0 and c > 0]

    def drives(c):
        v = False
        for cc, d in tgt.drive_log:
            if cc > c:
                break
            v = d
        return v

    # W1: the activation: reset escape, three clocks, selection escape, OAC.
    esc = [r for r in tgt.rises if r["kind"] == "escape"]
    if [len(r["toggles"]) for r in esc] != [RESET_EDGES, SELECT_EDGES]:
        bad.append("escapes of %s TMSC edges, expected exactly [8, 6]" % [len(r["toggles"]) for r in esc])
    else:
        i0 = tgt.rises.index(esc[0])
        i1 = tgt.rises.index(esc[1])
        if i1 - i0 - 1 != PAD_CLOCKS:
            bad.append("%d TCKC clocks between the escapes, expected %d" % (i1 - i0 - 1, PAD_CLOCKS))
        for r in tgt.rises[i0 + 1:i1]:
            if r["tmsc"] != 0:
                bad.append("TMSC high at the clock between the escapes at cycle %d" % r["c"])
        for r in esc:
            if r["tmsc"] != 0:
                bad.append("TMSC high at the rising edge of the escape at cycle %d" % r["c"])
            pts = [r["c"]] + r["toggles"] + [r["fall"]]
            gaps = [b - a for a, b in zip(pts, pts[1:])]
            if min(gaps) < quarter:
                bad.append("escape at cycle %d: TMSC levels of %d cycles, under T/4 (%d)"
                           % (r["c"], min(gaps), T / 4))
    if not tgt.packets:
        bad.append("the target never came online (OScan1)")
        return bad

    # W2: the TCKC phases and periods of the OAC bits and inside every scan.
    oac = [r for r in tgt.rises if r["kind"] == "oac"]
    runs = [[r["c"] for r in oac]]
    for s in tgt.scans:
        runs.append([c for p in tgt.packets[s["first"]:s["last"] + 1] for c in p["rises"]])
    for run in runs:
        for a, b in zip(run, run[1:]):
            if not per_lo <= b - a <= per_hi:
                bad.append("TCKC period %d cycles at cycle %d, expected %.1f +-1%%" % (b - a, a, T))
                break
    fall_after = {}
    j = 0
    for r in rises:
        while j < len(falls) and falls[j] <= r:
            j += 1
        fall_after[r] = falls[j] if j < len(falls) else None
    esc_rises = {r["c"] for r in esc}
    for r in rises:
        if r in esc_rises:
            continue
        f = fall_after[r]
        if f is None or not half_lo <= f - r <= half_hi:
            bad.append("TCKC high for %s cycles at cycle %d, expected %.1f +-1%%"
                       % (None if f is None else f - r, r, T / 2))
            break
    for f in falls:
        nxt = next((r for r in rises if r > f), None)
        if nxt is not None and nxt - f < half_lo:
            bad.append("TCKC low for %d cycles at cycle %d, under T/2" % (nxt - f, f))
            break

    # W3: TMSC changes only while TCKC is low, 2 us from either edge (escapes
    # and the target's own TDO aside).
    windows = [(r["c"], r["fall"]) for r in esc]
    for c, v in tms[1:]:
        if any(a <= c <= b for a, b in windows):
            continue
        if not drives(c):
            continue                       # the target's TDO or the keeper
        # Before the first falling edge TCKC has been low since reset and
        # there is no falling edge to keep clear of: only the next rising
        # edge counts (FB-006; W3 names a falling edge, reset is not one).
        prev_f = max([f for f in falls if f <= c] or [None], key=lambda x: -1 if x is None else x)
        prev_r = max([r for r in rises if r <= c] or [-1])
        nxt_r = next((r for r in rises if r > c), None)
        if prev_f is None and prev_r >= 0:
            bad.append("TMSC changes at cycle %d while TCKC is high" % c)
        elif prev_f is not None and prev_r > prev_f:
            bad.append("TMSC changes at cycle %d while TCKC is high" % c)
        elif (prev_f is not None and c - prev_f < clear) or (nxt_r is not None and nxt_r - c < clear):
            bad.append("TMSC changes at cycle %d, %d cycles after a falling and %s before a rising "
                       "TCKC edge (at least %d)" % (c, None if prev_f is None else c - prev_f, None if nxt_r is None else nxt_r - c,
                                                    clear + 1))
        if len(bad) > 20:
            break

    # W4: drive TMSC at nTDI and TMS bits; release it for the whole TDO bit.
    for p in tgt.packets:
        for r in p["rises"][:2]:
            if not drives(r):
                bad.append("TMSC not driven at the nTDI/TMS rising edge at cycle %d" % r)
        f0 = p.get("falls", [None])[0]
        f1 = fall_after.get(p["rises"][2])
        if f0 is None or f1 is None:
            continue
        for c, d in tgt.drive_log:
            if f0 < c <= f1 and d and c < f1:
                bad.append("TMSC driven at cycle %d inside the TDO bit (%d to %d)" % (c, f0, f1))
                break
        if drives(f0):
            bad.append("TMSC still driven at the falling edge that starts the TDO bit (cycle %d)" % f0)
        if len(bad) > 20:
            break

    # W5: the content as the target saw it.
    want_tdi = [bytes(m) for m in msgs]
    got_tdi = [bits_to_bytes(s["tdi"]) for s in tgt.scans]
    if got_tdi != want_tdi:
        bad.append("the target shifted in %s, expected %s" % ([m.hex() for m in got_tdi],
                                                             [m.hex() for m in want_tdi]))
    return bad


# ---------------------------------------------------------------- the firmware

def need_fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the cjtag firmware has not been written yet" % p)
    return p


def budget(msgs, clk_hz):
    """Cycles: activation about 30 T, a scan (5 + 8n) packets of 3 T, and room."""
    T = period(clk_hz)
    return int(T * (40 + sum(3 * (5 + 8 * len(m)) + 10 for m in msgs)) + 2000)


_RUNS = {}


def run_fw(clk_hz, path=None, msgs=None):
    """(rig, target, msgs, reply) of the firmware on the golden model with the
    target on the pins; the default run at each clock is shared by the tests."""
    key = (clk_hz, path) if msgs is None else None
    if key in _RUNS:
        return _RUNS[key]
    msgs = msgs if msgs is not None else messages()
    rig = pj.Rig(path or need_fw(), clk_hz)
    resp = response(sum(len(m) for m in msgs))
    tgt = rig.add(Target(resp))
    rig.add(DriveProbe(tgt.drive_log))
    rig.send(inbox(msgs))
    total = sum(len(m) for m in msgs)
    rig.run(until=lambda r: len(tgt.scans) >= len(msgs) and len(r.out[0]) >= total,
            limit=budget(msgs, clk_hz))
    rig.run(cycles=int(4 * period(clk_hz)))
    if key is not None:
        _RUNS[key] = (rig, tgt, msgs, resp)
    return rig, tgt, msgs, resp


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cjtag_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cjtag_decodes(clk_hz, tmp_path):
    rig, tgt, msgs, resp = run_fw(clk_hz)
    got = decoded(rig.vcd(tmp_path / "c.vcd", PINS))
    bad = verdict(got, msgs, resp)
    assert not bad, "\n".join(bad)
    want = b"".join(split(resp, msgs))
    assert bytes(rig.out[0]) == want, "outbox %s, the target drove %s on TDO" % (
        bytes(rig.out[0]).hex(), want.hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cjtag_timing(clk_hz):
    rig, tgt, msgs, _ = run_fw(clk_hz)
    bad = timing_problems(rig, tgt, msgs)
    assert not bad, "\n".join(bad[:20])


def _first_ntdi(tgt):
    s = tgt.scans[0] if tgt.scans else None
    p = tgt.packets[s["first"] + 3] if s else tgt.packets[0]
    return p["rises"][0]


@pj.need_sigrok()
def test_cjtag_broken(tmp_path):
    rig, tgt, msgs, resp = run_fw(pj.CLOCKS[0])
    assert tgt.packets, "the target never came online"
    r = _first_ntdi(tgt)
    q = int(period(rig.clk_hz) / 4)
    broken = pj.invert(rig.edges(TMSC), r - q, r + q)       # nTDI of the first data bit
    got = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"tmsc": broken}))
    assert verdict(got, msgs, resp), "an inverted nTDI bit still decodes to the messages"


# ---------------------------------------------------------------- self-checks

@pj.need_sigrok()
def test_cjtag_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    resp = response(sum(len(m) for m in msgs))
    rig, tgt = model_run(msgs, clk)
    assert not timing_problems(rig, tgt, msgs)
    assert [bits_to_bytes(s["tdo"]) for s in tgt.scans] == split(resp, msgs)
    for res in (None, 1000):                                 # 1 ns, and the bench's 1 MS/s
        got = decoded(rig.vcd(tmp_path / ("m%s.vcd" % res), PINS, res_ns=res))
        assert not verdict(got, msgs, resp), verdict(got, msgs, resp)
    # At the limits given to the writer, at 50 MHz and at 1 us resolution.
    T = period(pj.CLOCKS[1])
    rig2, tgt2 = model_run(msgs, pj.CLOCKS[1], setup=T / 5 + 2, esc=T / 4 + 2, gap_t=40)
    assert not timing_problems(rig2, tgt2, msgs), timing_problems(rig2, tgt2, msgs)
    got = decoded(rig2.vcd(tmp_path / "lim.vcd", PINS, res_ns=1000))
    assert not verdict(got, msgs, resp), verdict(got, msgs, resp)
    # Broken copies: an nTDI bit inverted; a selection escape of 7 edges.
    q = int(period(clk) / 4)
    r = _first_ntdi(tgt)
    broken = pj.invert(rig.edges(TMSC), r - q, r + q)
    got = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"tmsc": broken}))
    assert verdict(got, msgs, resp)
    sel = [x for x in tgt.rises if x["kind"] == "escape"][1]
    t7 = sel["toggles"][-1] + q
    seven = sorted(rig.edges(TMSC) + [(t7, 1)])
    got = decoded(rig.vcd(tmp_path / "m7.vcd", PINS, edges={"tmsc": seven}))
    assert verdict(got, msgs, resp), "a 7-edge selection escape still decodes"


@pj.need_sigrok()
def test_cjtag_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()
    rig, tgt, msgs, resp = run_fw(pj.CLOCKS[0], str(null))
    got = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert verdict(got, msgs, resp)
    assert timing_problems(rig, tgt, msgs)


def test_cjtag_selfcheck_timing():
    """The timing rules reject a waveform that breaks them."""
    clk = pj.CLOCKS[0]
    msgs = messages()[:1]
    T = period(clk)
    for kw in (dict(setup=T / 10), dict(esc=T / 8), dict(q=T / 4 * 0.95), dict(release=False)):
        rig, tgt = model_run(msgs, clk, **kw)
        assert timing_problems(rig, tgt, msgs), kw


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py at the board's 50 MHz): activation and one DR
    scan of a 3-byte message, with the target model on the pins. TCKC is
    100 kHz at any core clock, so the analyser's 1 MS/s sees every phase."""
    clk = clk_hz
    msg = b"\xa5\x0f\x3c"
    resp = response(len(msg))

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        bad = verdict(got, [msg], resp)
        assert not bad, "\n".join(bad)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg),
                models=[Target(resp)], cycles=budget([msg], clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_cjtag_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
