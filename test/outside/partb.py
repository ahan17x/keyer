# SPDX-License-Identifier: Apache-2.0
"""Part B of docs/outside_cores.md (Keyer's recovery): the shared harness.

One fault at a time on the line from the core into Keyer, through crossbar
v2 as docs/faults.md section 1 does it (tools/faults.py's FaultRig on the
model; here on the RTL):

- the core's output enters Keyer on ui7 (pin 15); the crossbar passes it
  (PASS, 0x74, SEMANTICS 18.2) to uio4, a pad no pair's firmware uses, with
  tile 1's XOR; the top wires the uio4 pad to the Keyer pin the firmware
  reads (for an open-drain line, the passed copy is the core's contribution
  to the wired-AND);
- tile 1 runs fw/fault_at.s (ACT 0, MASK uio4): after the first change of a
  reference pin (REF, assembled in as SRC) and a delay, it sets its uio4
  output for W cycles, which inverts the copy for those cycles.

The instant and the length come from a clean run of the same transfer in
the same test (rule 3's way: the line's own edges, never a decoder). That
run also measures fault_at.s's fixed overheads: tile 1 acts in it with the
XOR bit clear, so its output changes and the pad does not. The faulted run
then asks for the delay and width that land the inversion on the chosen
cycles; it must land within one cycle (rule 7), or the row is a harness
failure, not a result.

Times are cycles of the 50 MHz clock (simulation time / 20 ns); the tops
export `refpad` (the reference pin's pad), `raw` (the core's line before the
crossbar), `copy` (the uio4 pad) and `t1_bit` (tile 1's uio4 output).
"""
import json
import math
import os

import cocotb
from cocotb.triggers import ClockCycles, ReadOnly
from cocotb.utils import get_sim_time

import keyerhost as kh
import outside as o

X = 4                 # uio4: the passed copy (no pair's firmware uses uio4..7)
SRC = 15              # ui7: where the core's line enters
D0, W0 = 200, 64      # tile 1's action in the measuring run (XOR clear)


def cycle():
    return int(get_sim_time("ns") // o.CLK_NS)


def val(sig):
    try:
        return int(sig.value)
    except ValueError:
        return -1


# fault_at.s's host interface, as tools/faults.py encodes it (encode_delay,
# fault_inbox; copied here so that this harness does not import the
# model-side matrix and its judges)
def encode_delay(d):
    """(P, K, R) with P * K + R = d, K >= 1, P >= 16, R >= 64 (fault_at.s)."""
    d = int(d)
    if d < 80:
        raise ValueError("delay %d under 80 cycles" % d)
    k = max(1, math.ceil((d - 64) / 60000))
    p = (d - 64) // k
    return p, k, d - p * k


def fault_inbox(act, mask, d, w):
    p, k, r = encode_delay(d)
    w = int(w)
    if w < 16:
        raise ValueError("width %d under 16 cycles (fault_at.s)" % w)
    return [act, mask, p >> 8, p & 0xFF, k, r >> 8, r & 0xFF, w >> 8, w & 0xFF]


class Events:
    """Every change of the named one-bit signals of the top, as (cycle, value)."""

    def __init__(self, dut, names):
        self.dut = dut
        self.ev = {n: [] for n in names}
        self.init = {n: val(getattr(dut, n)) for n in names}     # the values when recording began
        for n in names:
            cocotb.start_soon(self._watch(n, getattr(dut, n)))

    async def _watch(self, n, s):
        prev = val(s)
        while True:
            await s.value_change
            await ReadOnly()
            v = val(s)
            if v != prev:
                self.ev[n].append((cycle(), v))
                prev = v

    def since(self, n, c0, c1=None):
        return [(c, v) for c, v in self.ev[n] if c >= c0 and (c1 is None or c < c1)]


class Rig:
    """Tile 1 with fault_at.s and the pass-through of ui7 to uio4. `host` is
    the pair's host (CORESEL tile 0, as in Part A); tile 1 is reached by
    setting CORESEL to it for its own transactions and back to tile 0."""

    def __init__(self, dut, host, ref, extra=()):
        self.dut, self.host, self.ref = dut, host, ref
        self.events = Events(dut, ["refpad", "raw", "copy", "t1_bit"] + list(extra))
        self.t_arm = None
        self.flipped = None          # the flip asked for, measured (dict)

    async def setup(self):
        words, _ = o.assemble("fault_at.s", SRC=self.ref)
        await self.tile1(lambda h: h.load_program(words))
        own = [0x01] * kh.OWN_BYTES
        own[X] = 0x02
        assert (await self.host.own(own)) == own
        await self.xor(False)

    async def tile1(self, fn):
        await self.host.coresel(0b010)
        try:
            return await fn(self.host)
        finally:
            await self.host.coresel(0b001)

    async def xor(self, on):
        cfg = [0] * kh.PASS_BYTES
        cfg[X] = kh.pass_byte(SRC, xor=on)
        assert (await self.host.passthru(cfg)) == cfg

    async def arm(self, d, w):
        async def f(h):
            await h.stop()                  # fault_at.s halts; a PC is set only while stopped
            await h.set_pc(0, 0)
            await h.push(0, fault_inbox(0, 1 << X, d, w))
            await h.run(0b01)
        await self.tile1(f)
        self.t_arm = cycle()

    async def tile1_halted(self):
        async def f(h):
            return (await h.status())
        st = await self.tile1(f)
        return bool(st["halted"][0])

    def first_ref(self):
        ev = self.events.since("refpad", self.t_arm)
        assert ev, "the reference pin never changed after tile 1 was armed"
        return ev[0][0]

    def flip(self):
        """(start, length) of tile 1's last action, from t1_bit."""
        ev = self.events.since("t1_bit", self.t_arm)
        on = [c for c, v in ev if v == 1]
        off = [c for c, v in ev if v == 0]
        if not on or not off:
            return None
        return on[0], off[0] - on[0]

    def latency(self):
        """Cycles from a change of `raw` to the same change of `copy` (two, 18.2)."""
        raw = self.events.since("raw", self.t_arm)
        cp = self.events.since("copy", self.t_arm)
        lats = sorted({c2 - c1 for (c1, v1), (c2, v2) in zip(raw, cp) if v1 == v2})
        return lats

    # ---- the three steps of a row
    async def measure(self, transfer):
        """The clean run: tile 1 acts at D0 for W0 with the XOR clear (the pad
        does not change). Returns (first edge, o_b, o_w) and keeps the events."""
        await self.xor(False)
        await self.arm(D0, W0)
        res = await transfer()
        fe = self.first_ref()
        fl = self.flip()
        assert fl is not None, "tile 1 did not act in the measuring run"
        self.o_b = fl[0] - fe - D0
        self.o_w = fl[1] - W0
        self.fe_m = fe
        self.t_m = self.t_arm
        lat = self.latency()
        assert lat == [2], "crossbar latency %s, not 2 cycles" % lat
        return res

    async def fault(self, transfer, start, width, calibrate=1, between=None, tol=1):
        """The faulted run of the same transfer: invert the copy from cycle
        `start` (of the measuring run) for `width` cycles. fault_at.s's
        overheads depend a little on the delay asked for (the timer's period
        against the slot grid), so first the same transfer is run again with
        the XOR clear and tile 1 asked for this flip, and the request is
        corrected (faults.py's correction, here with no effect on the line;
        the simulation is deterministic, so one run gives the exact
        correction); then the XOR is set and the transfer runs once more,
        faulted, and must land within one cycle (rule 7)."""
        rel = start - self.fe_m
        d, w = rel - self.o_b, width - self.o_w
        self.calibration = []
        for _ in range(calibrate):
            await self.xor(False)
            await self.arm(d, w)
            res = await transfer()
            fe, fl = self.first_ref(), self.flip()
            assert fl is not None, "tile 1 did not act in a calibration run"
            got = (fl[0] - fe, fl[1])
            self.calibration.append(dict(d=d, w=w, got_rel=got[0], got_width=got[1], transfer=res))
            if abs(got[0] - rel) <= 1 and abs(got[1] - width) <= 1:
                break
            d += rel - got[0]
            w += width - got[1]
        if between is not None:          # the pair's bookkeeping after the clean runs
            await between()
        # PARTB_DRY=1: a control run, everything as in the faulted run but the
        # XOR bit left clear (the line is not inverted)
        await self.xor(not os.environ.get("PARTB_DRY"))
        await self.arm(d, w)
        res = await transfer()
        fe = self.first_ref()
        fl = self.flip()
        await ClockCycles(self.dut.clk, 10)
        await self.xor(False)
        got = None if fl is None else (fl[0] - fe, fl[1])
        self.flipped = dict(asked_rel=rel, asked_width=width, got_rel=got and got[0],
                            got_width=got and got[1], abs_start=fl and fl[0], first_edge=fe,
                            fault_at_d_w=(d, w), calibration_runs=len(self.calibration))
        landed = got is not None and abs(got[0] - rel) <= 1 and abs(got[1] - width) <= 1
        self.flipped["landed"] = landed
        self.fe_f = fe
        assert landed, "tile 1 did not land the flip (rule 7): asked %d for %d, got %s" % (rel, width, got)
        # the transfer ran the same up to the flip: the raw line's changes
        # before it, relative to the reference edge, are the clean run's,
        # each within one cycle (a core clocked through its own prescaler
        # can move an edge by a cycle against the reference)
        a = [(c - self.fe_m, v) for c, v in self.events.since("raw", self.t_m) if 0 <= c - self.fe_m < rel]
        b = [(c - fe, v) for c, v in self.events.since("raw", self.t_arm) if 0 <= c - fe < rel]
        a.insert(0, ("level at the reference edge", self.level("raw", self.fe_m)))
        b.insert(0, ("level at the reference edge", self.level("raw", fe)))
        same = a[0] == b[0] and len(a) == len(b) and all(va == vb and abs(ca - cb) <= tol
                                                         for (ca, va), (cb, vb) in zip(a[1:], b[1:]))
        self.flipped["same_until_flip"] = "exact" if a == b else ("within %d cycle%s" % (tol, "s" if tol > 1 else "")
                                                                    if same else False)
        assert same, "the faulted transfer differs from the clean one before the flip:\n%s\n%s" % (a, b)
        return res

    def level(self, name, t):
        """The level of `name` just before cycle t: its last change before t,
        or its value when the recording began."""
        ev = [v for c, v in self.events.ev[name] if c < t]
        return ev[-1] if ev else self.events.init[name]

    def copy_low_pulses(self, t0, line="raw"):
        """[(fall, rise)] of `line` from t0 on (cycles)."""
        out, fall = [], None
        for c, v in self.events.since(line, t0):
            if v == 0:
                fall = c
            elif v == 1 and fall is not None:
                out.append((fall, c))
                fall = None
        return out


def write_row(pair, row):
    """results/B_<pair>_<row>.json: one file per row."""
    d = os.path.join(o.HERE, "results")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "%s_%s.json" % (pair, row["row"])), "w") as f:
        json.dump(row, f, indent=1, default=str)


async def run_row(dut, pair, row_id, body):
    """body(row) fills the row dict; the verdict is computed here:
    pass = no hang, the next clean transfer passed, and the fault reported
    where the protocol lets Keyer detect it."""
    import time
    row = dict(row=row_id, pair=pair, wall_s=None)
    t0 = time.time()
    err = None
    try:
        await body(row)
    except BaseException as e:      # noqa: BLE001 - recorded, then raised
        err = "%s: %s" % (type(e).__name__, e)
        row["error"] = err
    row["wall_s"] = round(time.time() - t0, 1)
    row["sim_ms"] = get_sim_time("ms")
    harness = err is not None and not row.get("keyer_side_failure")
    if err is None:
        bad = []
        if row.get("hung"):
            bad.append("Keyer hung")
        if not row.get("next_clean_ok"):
            bad.append("the next clean transfer failed")
        if row.get("detectable") and not row.get("reported"):
            bad.append("Keyer did not report a fault the protocol lets it detect")
        if row.get("keyer_bug"):
            bad.append("Keyer bug: " + row["keyer_bug"])
        row["verdict"] = "pass" if not bad else "fail: " + "; ".join(bad)
    else:
        row["verdict"] = ("fail: " if row.get("keyer_side_failure") else "harness error: ") + err
    write_row(pair, row)
    dut._log.info("%s %s: %s" % (pair, row_id, json.dumps(row, default=str)))
    if row["verdict"] != "pass":
        raise AssertionError("%s %s: %s" % (pair, row_id, row["verdict"]))
    del harness
