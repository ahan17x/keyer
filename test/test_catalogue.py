# SPDX-License-Identifier: Apache-2.0
"""The protocol catalogue on the RTL (docs/FACTORY.md): one cocotb test per
judge in tools/judges/ that has an rtl_case(). The judge's firmware and
message run on the RTL in lockstep with the golden model (keyer_tb.Lockstep
compares uio_out, uio_oe and uo_out every cycle, so the pads recorded here
are the RTL's). The judge's own check then decodes the recording with
sigrok's decoder.

Not in the default module list: the `protocols` workflow runs it nightly.
Run from test/:
  make SIM_BUILD=sim_build/catalogue COCOTB_RESULTS_FILE=sim_build/catalogue/results.xml COCOTB_TEST_MODULES=test_catalogue
  ... KEYER_CATALOGUE=uart,dali   (only these judges)
"""

import glob
import importlib
import os
import sys

import cocotb

from test import GL, lockstep_firmware

# KEYER_JUDGES names the folder of judges under tools/: `judges`, the
# catalogue (the default), or `judges_r2`, round 2 (docs/ROUND2.md).
_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
JUDGES = os.path.join(_TOOLS, os.environ.get("KEYER_JUDGES") or "judges")
for _d in (os.path.join(_TOOLS, "judges"), JUDGES):      # the pads mode's controls use ir_rc5's judge
    if _d not in sys.path:
        sys.path.insert(0, _d)
import proto_judge as pj  # noqa: E402


class Recorder:
    """What a judge's models and check see of a run (proto_judge.Rig's
    interface): the machine, the clock, and the pads from the lockstep. A case
    with "drain": True has a host that empties both outboxes over SPI during
    the run, as proto_judge.Rig does; without it nobody reads them, and a
    thread blocks on its 17th byte (FB-072)."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles
    level = pj.Rig.level
    set_ext = pj.Rig.set_ext
    driven = pj.Rig.driven

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.m = None
        self.t0 = None          # the ISS cycle in which the firmware starts
        self.trace = []
        self.out = {0: [], 1: []}       # what the host read, if the case says drain

    @property
    def cycle(self):
        """Cycles since the firmware started (0 before), as on the judge's
        Rig, where cycle 0 is the first cycle of the run. The SPI load and
        the inbox writes before the run are not part of the recording
        (FB-003)."""
        return 0 if self.t0 is None else self.m.cycle - self.t0

    def on_cycle(self, m):
        self.m = m
        if self.t0 is None:
            if not any(t.running for t in m.threads):
                return
            self.t0 = m.cycle
        p = m.pad()
        if not self.trace or self.trace[-1][1] != p:
            self.trace.append((m.cycle - self.t0, p))


class Adapt:
    """A judge's line model, model(rig), as a Lockstep model, on_cycle(m)."""

    def __init__(self, f, rec):
        self.f, self.rec = f, rec

    def on_cycle(self, m):
        self.rec.m = m
        self.f(self.rec)


class _LineageOff:
    """A Lockstep model that clears tb.v's lineage_on on its first cycle."""

    def __init__(self, dut):
        self.dut, self.done = dut, False

    def on_cycle(self, m):
        if not self.done and hasattr(self.dut, "lineage_on"):
            self.dut.lineage_on.value = 0
            self.done = True


def _make(modname):
    async def run(dut):
        mod = importlib.import_module(modname)
        # a judge may name a lower clock for the RTL run (F-005: slow
        # protocols; the wire timing stays real since the firmware derives it
        # from CLK_HZ)
        case = mod.rtl_case(getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0]))
        words, _, _ = pj.assemble(pj.fw_path(case["fw"]), case["clk_hz"], case.get("symbols"),
                                  case.get("max_words", 256))   # 512: tile 0 of keyer-s1
        used = max(i for i, w in enumerate(words) if w) + 1
        rec = Recorder(case["clk_hz"])
        models = [rec] + [Adapt(f, rec) for f in case["models"]]
        if case.get("max_words", 256) > 256:
            # a program past word 255 leaves the lineage constraint (tb.v,
            # SEMANTICS 17): keyer-s0's tile beside tile 0 wraps at 256 words.
            # As test.py's lineage_off(), but after start() has turned it on.
            models.insert(0, _LineageOff(dut))
        await lockstep_firmware(dut, words[:used], case["cycles"], models=models,
                                inbox0=case["inbox"], out=rec.out if case.get("drain") else None)
        assert rec.t0 is not None, "the firmware never started"
        case["check"](rec)
    return run


_only = [s for s in os.environ.get("KEYER_CATALOGUE", "").split(",") if s]
for _path in sorted(glob.glob(os.path.join(JUDGES, "test_judge_*.py"))):
    _mod = os.path.basename(_path)[:-3]
    _id = _mod[len("test_judge_"):]
    with open(_path) as _f:
        if "def rtl_case" not in _f.read():
            continue
    if _only and _id not in _only:
        continue
    _t = _make(_mod)
    _t.__name__ = _t.__qualname__ = "test_rtl_" + _id
    globals()[_t.__name__] = cocotb.test(skip=GL)(_t)
