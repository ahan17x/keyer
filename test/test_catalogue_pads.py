# SPDX-License-Identifier: Apache-2.0
"""The protocol catalogue through the pads only: each judge's rtl_case() with
no access to the design's internal signals, so it runs on the gate-level
netlist (FACTORY_LOG F-012 item 6) as well as on the RTL.

test/test_catalogue.py runs the same cases in keyer_tb.Lockstep, which reads
the tiles' internal registers; a flat netlist has none. Here the golden model
is the whole chip, tools/keyersim_n.KeyerN (NCORES and MEM512 of the build,
as test/Makefile exports them), with its own pin-level host interfaces
(TileHost, SEMANTICS 10.1 to 10.4; the front end, 16.2). Every cycle it takes
exactly the pad inputs the testbench drives (ui_in and uio_ext) and its pads
are compared with the design's:

  uio_out, uio_oe, uo_out[7:1]   every bit, an X or Z in the design is a
                                 mismatch (IRQ, uo_out[1], included: red
                                 team 15 G3; before, a floating IRQ passed)
  uo_out[0] (MISO)               where the design's bit is 0 or 1 (the host
                                 fails on any MISO bit it samples as X)

The first difference fails the test with the cycle and the pins. The host
traffic is the catalogue's own (test.py lockstep_firmware: the program, the
inbox bytes one write each, RUN of thread 0). The firmware's start cycle t0,
the recording and the judge's line models are test_catalogue.py's Recorder
and Adapt, acting on the model's pads exactly as they act on the ISS in the
RTL lockstep, so the recording is the design's pads (they equal the model's
every cycle) and the judge's own check decodes it with sigrok. After the
check the host reads LEVELS and both outboxes over SPI, compared bit by bit
on MISO as above, and the bytes must be the model's.

A judge whose RTL run names RTL_CLK_HZ keeps it here.

Run from test/ (one simulator process per judge in the workflows, FB-003):
  RTL, the chip's configuration:
    make NCORES=3 MEM512=1 SIM_BUILD=sim_build/catalogue_pads_n3_m1 \\
         COCOTB_RESULTS_FILE=sim_build/catalogue_pads_n3_m1/results.xml \\
         COCOTB_TEST_MODULES=test_catalogue_pads KEYER_CATALOGUE=uart,dali
  gate level (test/gate_level_netlist.v and PDK_ROOT, as gl_rerun.yaml):
    GATES=yes make SIM_BUILD=sim_build/gl_catalogue ... (the same variables)

KEYER_CATALOGUE lists the judges (all with rtl_case() when unset) and
`control`, the two negative controls below (also run when it is unset).
KEYER_CATALOGUE_AGREE=1 adds, at RTL only, test_agree_<judge>: the RTL
lockstep of test_catalogue.py and then this mode in one simulator process,
whose recordings must be equal from t0 to the end, cycle for cycle.

KEYER_CLK_PS sets the clock period in ps (20 ns when unset).

With SDF timing (test/Makefile SDF=<corner>, which sets KEYER_SDF and a
16.667 ns period; docs/GL_SDF_HARNESS.md) the inputs are written at the
rising edge as always and tb.v applies them 3.334 ns later; the pads of
cycle k are compared from tb.v's copy taken at the rising edge that ends
the cycle (sdf_uo, sdf_uio_out, sdf_uio_oe), one step after the model's
pads of that cycle are computed. Everything else is the same.
"""

import glob
import importlib
import os

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

import keyer_tb
import keyersim_n
import test_catalogue as tc
from keyer_tb import Pads, SpiMaster, drain_while, ival, reset, R_INBOX0, R_OUTBOX0
from keyer_tb import clock as clock_start
from test import GL, lockstep_firmware

pj = tc.pj
N = int(os.environ.get("KEYER_NCORES", "2"))            # tiles in the build (test/Makefile)
MEM512 = int(os.environ.get("KEYER_MEM512", "255"))     # per-tile memory (SEMANTICS 19)
CONTROL_JUDGE = "ir_rc5"                                # the controls' case: the shortest run
CONTROL_AT = 100                                        # wrong_pad: firmware cycle of the flip
CLK_PS = os.environ.get("KEYER_CLK_PS")                 # clock period in ps; 20 ns when unset
SDF = os.environ.get("KEYER_SDF", "")                   # the SDF corner (test/Makefile SDF=)


def pin_names(name, diff):
    """Firmware pin names (isa.md's pin space) of the set bits of `diff` in
    pad vector `name`."""
    out = []
    for b in range(8):
        if diff >> b & 1:
            if name == "uo_out":
                out.append("uo%d (pin %d%s)" % (b, 16 + b, {0: ", MISO", 1: ", IRQ"}.get(b, "")))
            else:
                out.append("uio%d (pin %d%s)" % (b, b, ", oe" if name == "uio_oe" else ""))
    return out


class ChipView:
    """What the Recorder and a judge's line models see (the `m` of
    keyer_tb.Lockstep): the Keyer-N model's pads from outside (pad(), the
    pad vector of SEMANTICS 5.1; uio_out, uio_oe, uo_out), its inputs
    (ext_ui, ext_uio, which the models change), the cycle, and anything else
    from tile 0, the tile the catalogue's host addresses (threads, ser)."""

    def __init__(self, chip):
        self.__dict__["chip"] = chip

    @property
    def cycle(self):
        return self.chip.cycle

    def pad(self):
        return self.chip.pad()

    @property
    def uio_out(self):
        return self.chip.pad_uio_out

    @property
    def uio_oe(self):
        return self.chip.pad_uio_oe

    @property
    def uo_out(self):
        return self.chip.pad_uo

    @property
    def ext_ui(self):
        return self.chip.ext_ui

    @ext_ui.setter
    def ext_ui(self, v):
        self.chip.ext_ui = v

    @property
    def ext_uio(self):
        return self.chip.ext_uio

    @ext_uio.setter
    def ext_uio(self, v):
        self.chip.ext_uio = v

    def __getattr__(self, name):
        return getattr(self.chip.tiles[0], name)


class PadLockstep:
    """The design and the Keyer-N model cycle by cycle, through the pads
    only (module docstring). Start it right after reset(), as Lockstep.

    Hooks for the negative controls: `force_ui` = (mask, value) holds those
    ui bits of the model's input (not the design's) for as long as it is
    set; `tamper(cycle, expected)` may change the expected (uo, uio_out,
    uio_oe) before the comparison."""

    def __init__(self, dut, pads, models=()):
        self.dut, self.pads, self.models = dut, pads, list(models)
        self.chip = keyersim_n.KeyerN(n=N, mem512=MEM512)      # tile_hosts: pin level
        self.view = ChipView(self.chip)
        self.cycle = 0
        self.compared = 0
        self.undefined = 0                  # cycles MISO (uo[0]) was X or Z in the design
        self.unspecified = 0                # cycles MISO shifted out a byte the spec leaves open
        self.force_ui = None
        self.tamper = None
        self.pending = None                 # SDF: (cycle, expected pads, ui_in, uio_ext, unspec) not yet compared
        for h in self.chip.hosts:           # marks reads of an empty outbox (SEMANTICS 8, D-096)
            keyer_tb.PadLockstep._hook_host(h)

    def _unspec(self):
        """Is MISO shifting out a byte whose value the spec leaves open in
        this cycle? keyer_tb.PadLockstep's rule: an outbox read past its last
        byte, or IMEM_DATA read while a thread runs. The host interface
        fetches the next byte as one ends, so each drain ends in such cycles
        although the host never samples them (FB-074)."""
        return any(h.pl_unspec or h.pl_txn_unspec for h in self.chip.hosts)

    @staticmethod
    def _bits(sig):
        s = str(sig.value)
        return [s[7 - b] for b in range(8)]           # [bit 0 .. bit 7], '0', '1', 'x', 'z'

    def _check(self, sampled=None):
        """Compare the design's pads with the model's. With `sampled` (the
        SDF build: (cycle, expected, ui_in, uio_ext, unspec) of the cycle that just
        ended) the design's pads are tb.v's copies from that rising edge."""
        if sampled is None:
            cycle = self.cycle
            exp = self.chip.pads()
            if self.tamper is not None:
                exp = self.tamper(self.cycle, exp)
            sigs = {n: getattr(self.dut, n) for n in ("uo_out", "uio_out", "uio_oe")}
            ui, uio, unspec = self.dut.ui_in.value, self.dut.uio_ext.value, self._unspec()
        else:
            cycle, exp, ui, uio, unspec = sampled
            sigs = {"uo_out": self.dut.sdf_uo, "uio_out": self.dut.sdf_uio_out,
                    "uio_oe": self.dut.sdf_uio_oe}
        diffs, got = [], {}
        for name, e, lo in (("uo_out", exp[0], 0), ("uio_out", exp[1], 0), ("uio_oe", exp[2], 0)):
            bits = self._bits(sigs[name])
            got[name] = "".join(reversed(bits))
            bad = 0
            for b in range(8):
                v = bits[b]
                if name == "uo_out" and b == 0 and v not in "01":
                    self.undefined += 1                     # MISO: compared where defined
                    continue
                if name == "uo_out" and b == 0 and unspec:
                    self.unspecified += 1
                    continue
                if v != str(e >> b & 1):
                    bad |= 1 << b
            if bad:
                diffs.append((name, e, bad))
        self.compared += 1
        if diffs:
            pins = [p for name, _, bad in diffs for p in pin_names(name, bad)]
            raise AssertionError(
                "cycle %d: pads differ from the model at %s; %s; ui_in %s uio_ext %s" % (
                    cycle, ", ".join(pins),
                    ", ".join("%s model=%s design=%s" % (n, "{:08b}".format(e), got[n])
                              for n, e, _ in diffs),
                    ui, uio))

    async def run(self, cycles):
        if SDF:
            return await self._run_sdf(cycles)
        dut, chip = self.dut, self.chip
        for _ in range(cycles):
            # 1. the models set this cycle's external levels from the model's pads
            for mod in self.models:
                mod.on_cycle(self.view)
            self.pads.set_fw_inputs(chip.ext_ui, chip.ext_uio)
            await ReadOnly()
            # 2. the model takes exactly the design's inputs for this cycle
            chip.ext_ui = ival(dut.ui_in)
            chip.ext_uio = ival(dut.uio_ext)
            if self.force_ui is not None:
                mask, value = self.force_ui
                chip.ext_ui = (chip.ext_ui & ~mask & 0xFF) | (value & mask)
            # 3. the pads during this cycle, then the model's step
            self._check()
            chip.step()
            await RisingEdge(dut.clk)
            self.cycle += 1

    async def _run_sdf(self, cycles):
        """run() in the SDF build: the inputs exactly as run() takes them
        (written at the rising edge that starts cycle k, read back in that
        edge's ReadOnly phase, after every writer); the pads of cycle k
        compared at the next edge's ReadOnly phase, from tb.v's copies taken
        at that edge. finish() compares the last cycle."""
        dut, chip = self.dut, self.chip
        for _ in range(cycles):
            for mod in self.models:
                mod.on_cycle(self.view)
            self.pads.set_fw_inputs(chip.ext_ui, chip.ext_uio)
            await ReadOnly()
            if self.pending is not None:
                self._check(self.pending)
                self.pending = None
            chip.ext_ui = ival(dut.ui_in)
            chip.ext_uio = ival(dut.uio_ext)
            if self.force_ui is not None:
                mask, value = self.force_ui
                chip.ext_ui = (chip.ext_ui & ~mask & 0xFF) | (value & mask)
            exp = chip.pads()
            if self.tamper is not None:
                exp = self.tamper(self.cycle, exp)
            self.pending = (self.cycle, exp, dut.ui_in.value, dut.uio_ext.value, self._unspec())
            chip.step()
            await RisingEdge(dut.clk)
            self.cycle += 1

    async def finish(self):
        """SDF build: compare the last cycle run() stepped (its pads were
        copied at the rising edge run() ended on). Nothing to do otherwise."""
        if self.pending is not None:
            await ReadOnly()
            self._check(self.pending)
            self.pending = None

    async def host(self, coro, step=200):
        """Run the comparison while a host coroutine drives SPI."""
        task = cocotb.start_soon(coro)
        while not task.done():
            await self.run(step)
        return task.result()


async def _start(dut, clock=True):
    """test.py's start(); clock=False for a second run in the same test (the
    clock is already running)."""
    if clock:
        clock_start(dut, ps=CLK_PS)         # 20 ns when unset; GL_TIMING and the SDF build set it
    pads = Pads(dut)
    await reset(dut, pads)
    if hasattr(dut, "lineage_on"):          # RTL only (tb.v, SEMANTICS 17)
        dut.lineage_on.value = 1
    return pads


def _case(modname):
    """(case, program words to load) as test_catalogue.py builds them."""
    mod = importlib.import_module(modname)
    case = mod.rtl_case(getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0]))
    words, _, _ = pj.assemble(pj.fw_path(case["fw"]), case["clk_hz"], case.get("symbols"),
                              case.get("max_words", 256))
    used = max(i for i, w in enumerate(words) if w) + 1
    return case, words[:used]


async def run_pads_case(dut, modname, clock=True, control=None, log=None, notes=None):
    """One judge's case through the pads; returns (recorder, lockstep).
    control: None, "wrong_pad" or "forced_pin" (test_control_*), which note
    in `notes` (a dict) the cycle the fault begins."""
    notes = {} if notes is None else notes
    case, words = _case(modname)
    pads = await _start(dut, clock)
    rec = tc.Recorder(case["clk_hz"])
    models = [rec] + [tc.Adapt(f, rec) for f in case["models"]]
    if case.get("max_words", 256) > 256:
        models.insert(0, tc._LineageOff(dut))        # as test_catalogue.py, RTL only
    ls = PadLockstep(dut, pads, models)
    spi = SpiMaster(dut, pads, half=4)

    if control == "wrong_pad":
        def tamper(cycle, exp):
            if rec.t0 is not None and cycle == rec.t0 + CONTROL_AT:
                notes["fault"] = cycle
                return (exp[0] ^ 0x04,) + tuple(exp[1:])       # uo2 expected inverted
            return exp
        ls.tamper = tamper
    if control == "forced_pin":
        # the model's MOSI (ui1) held low through the data byte of the RUN
        # write: the model's thread 0 is not started, the design's is
        real, n = spi._byte, [0]

        async def byte(b, stale=False):
            n[0] += 1
            ls.force_ui = (0x02, 0) if spi.arm and n[0] == 2 else None
            if ls.force_ui is not None:
                notes.setdefault("fault", ls.cycle)
            try:
                return await real(b, stale)
            finally:
                ls.force_ui = None
        spi._byte, spi.arm = byte, False

    async def host():
        await spi.load_program(words)                   # test.py lockstep_firmware's order
        for b in case["inbox"]:
            await spi.write(R_INBOX0, [b])
        if control == "forced_pin":
            spi.arm, n[0] = True, 0
        await spi.run(0b01)

    await ls.host(host(), step=500)                     # lockstep_firmware's step
    if case.get("drain"):
        await drain_while(ls, spi, case["cycles"], rec.out)
    else:
        await ls.run(case["cycles"])
    assert rec.t0 is not None, "the firmware never started"
    case["check"](rec)
    recorded = len(rec.trace)
    # the end-of-run readback: LEVELS and both outboxes, MISO compared
    # (every MISO bit the host samples is compared above; while a thread
    # still runs it may push during the readback, so the bytes are compared
    # with the model's outboxes only when both threads have stopped)
    m0 = ls.chip.tiles[0]
    want = [list(m0.threads[t].outbox) for t in (0, 1)]
    still = any(t.running for t in m0.threads)

    async def readback():
        return [await spi.drain_outbox(t) for t in (0, 1)]
    got = await ls.host(readback())
    await ls.finish()
    assert still or got == want, "outboxes read over SPI %s, the model's %s" % (got, want)
    if log is not None:
        log.info("%s: %d cycles compared at the pads with readback (t0 %d, %d pad changes recorded "
                 "for the check; MISO undefined in %d cycles, unspecified by the spec in %d); outbox bytes read back %s",
                 modname, ls.compared, rec.t0, recorded, ls.undefined, ls.unspecified,
                 [len(g) for g in got])
    return rec, ls


def _need_sigrok():
    # a judge's check returns at once without sigrok (pj.sigrok_ready()), so
    # a run that must decode says so before it starts
    assert pj.sigrok_ready() or not pj.REQUIRE, \
        "KEYER_REQUIRE_SIGROK is set but sigrok-cli or the decoders (%s) are missing" % pj.DECODERS


def _make(modname):
    async def run(dut):
        _need_sigrok()
        await run_pads_case(dut, modname, log=dut._log)
    return run


def _make_agree(modname):
    async def run(dut):
        _need_sigrok()
        # 1. test_catalogue.py's RTL lockstep, with its Recorder kept
        case, words = _case(modname)
        rec = tc.Recorder(case["clk_hz"])
        models = [rec] + [tc.Adapt(f, rec) for f in case["models"]]
        if case.get("max_words", 256) > 256:
            models.insert(0, tc._LineageOff(dut))
        await lockstep_firmware(dut, words, case["cycles"], models=models, inbox0=case["inbox"],
                                out=rec.out if case.get("drain") else None)
        case["check"](rec)
        # 2. this mode, after a fresh reset (the clock already runs)
        rec2, _ = await run_pads_case(dut, modname, clock=False, log=dut._log)
        assert rec2.t0 == rec.t0, "t0: RTL lockstep %d, pads %d" % (rec.t0, rec2.t0)
        n = len(rec.trace)
        assert rec2.trace[:n] == rec.trace, "the recordings differ from change %d" % next(
            (i for i, (a, b) in enumerate(zip(rec.trace, rec2.trace)) if a != b), min(n, len(rec2.trace)))
        dut._log.info("%s: the RTL lockstep and the pads mode recorded the same %d changes", modname, n)
    return run


def _make_control(kind):
    async def run(dut):
        """A negative control: the comparison must fail, at the cycle and on
        the pin the fault predicts, and say so."""
        notes = {}
        try:
            await run_pads_case(dut, "test_judge_" + CONTROL_JUDGE, control=kind, notes=notes)
        except AssertionError as e:
            msg = str(e)
        else:
            raise AssertionError("control %s: the run passed; the comparison saw no fault" % kind)
        dut._log.info("control %s failed as it must (the fault from cycle %s): %s",
                      kind, notes.get("fault"), msg)
        assert "fault" in notes, "control %s: the fault was never applied: %s" % (kind, msg)
        assert "pads differ from the model" in msg, msg
        cycle = int(msg.split(":")[0].split()[1])
        if kind == "wrong_pad":
            # the flip is at t0 + CONTROL_AT on uo2 alone, and is reported there
            assert cycle == notes["fault"], (notes, msg)
            assert ": pads differ from the model at uo2 (pin 18);" in msg and msg.count("model=") == 1, msg
        else:
            # the model's thread 0 never starts: the first pad the design's
            # firmware changes after the RUN write is reported
            assert cycle > notes["fault"], (notes, msg)
    return run


_only = [s for s in os.environ.get("KEYER_CATALOGUE", "").split(",") if s]
_agree = os.environ.get("KEYER_CATALOGUE_AGREE") == "1"
for _path in sorted(glob.glob(os.path.join(tc.JUDGES, "test_judge_*.py"))):
    _mod = os.path.basename(_path)[:-3]
    _id = _mod[len("test_judge_"):]
    with open(_path) as _f:
        if "def rtl_case" not in _f.read():
            continue
    if _only and _id not in _only:
        continue
    _t = _make(_mod)
    _t.__name__ = _t.__qualname__ = "test_pads_" + _id
    globals()[_t.__name__] = cocotb.test()(_t)
    if _agree:
        _t = _make_agree(_mod)
        _t.__name__ = _t.__qualname__ = "test_agree_" + _id
        globals()[_t.__name__] = cocotb.test(skip=GL)(_t)

if not _only or "control" in _only:
    for _kind in ("wrong_pad", "forced_pin"):
        _t = _make_control(_kind)
        _t.__name__ = _t.__qualname__ = "test_control_" + _kind
        globals()[_t.__name__] = cocotb.test()(_t)
