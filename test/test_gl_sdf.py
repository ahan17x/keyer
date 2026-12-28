# SPDX-License-Identifier: Apache-2.0
"""The SDF harness's two checks (docs/GL_SDF.md section 4,
docs/GL_SDF_HARNESS.md), run before any drawn case. Both need the SDF build
(test/Makefile GATES=yes SDF=<corner>); without it they are skipped.

test_sdf_delays
    The control judge's case (test_catalogue_pads.CONTROL_JUDGE, the
    shortest) through the pads at the build's period, which must pass the
    comparison as any case does, while tb.v times every 0/1 change of every
    pad from the last rising clock edge. Every pad that changed did so more
    than 0 ps and less than one period after the edge (the second is the
    condition for sampling the pads at the next edge). The report
    (KEYER_SDF_REPORT, a JSON file) carries, per pad bit, the fewest and
    most ps and the number of changes; tools/gl_sdf.py delays compares the
    three corners' reports (the named pad: fast < typical < slow).

test_sdf_control_short_clock
    The same case at a period shorter than the corner's critical path
    (KEYER_CLK_PS, 7.5 ns at the slow corner: the period measured to fail,
    docs/GL_SDF.md section 8; section 4 registered 10 ns, where the case
    passed because the SRAM's delay is not simulated): the comparison must
    fail.
    It writes its outcome to KEYER_SDF_REPORT too.

  GATES=yes make SDF=nom_typ_1p20V_25C COCOTB_TEST_MODULES=test_gl_sdf \\
      COCOTB_TEST_FILTER=test_sdf_delays KEYER_SDF_REPORT=delays_typ.json
  GATES=yes make SDF=nom_slow_1p08V_125C KEYER_CLK_PS=7500 COCOTB_TEST_MODULES=test_gl_sdf \\
      COCOTB_TEST_FILTER=test_sdf_control_short_clock KEYER_SDF_REPORT=control_slow.json

test_sdf_sweep
    The measurement behind the replacement control (docs/GL_SDF.md
    section 8): the control judge's case once per period in
    KEYER_SDF_SWEEP (ps, comma-separated, longest first), in one simulator
    process so the file is annotated once. Each period is its own test,
    from reset. It records, per period, whether the comparison failed and
    where, in KEYER_SDF_REPORT, and never fails itself. Periods below
    2 x 3.334 ns are refused: tb.v applies inputs 3.334 ns after the
    rising edge, which must come before the falling edge.

    With SDF_SRAM=1 (the SRAM's clock-to-output delay added, test/Makefile)
    the same test is the SRAM-delay check: KEYER_SDF_SWEEP=16667,10000.

  GATES=yes make SDF=nom_slow_1p08V_125C COCOTB_TEST_MODULES=test_gl_sdf \\
      COCOTB_TEST_FILTER=test_sdf_sweep KEYER_SDF_SWEEP=9500,9000,8500 KEYER_SDF_REPORT=sweep.json
"""

import json
import os
import time

import cocotb
from cocotb.triggers import Timer

import test_catalogue_pads as tcp

SDF = tcp.SDF
CLK_PS = int(tcp.CLK_PS or 20000)
CASE = "test_judge_" + tcp.CONTROL_JUDGE
# docs/GL_SDF.md section 4: the slow corner's critical path, 16.667 - 2.079 ns
SLOW_CRITICAL_PS = 14588
PADS = ["uo_out[%d]" % b for b in range(8)] + ["uio_out[%d]" % b for b in range(8)] + \
       ["uio_oe[%d]" % b for b in range(8)]


def _words(sig):
    """tb.v's 24 x 32-bit vector as a list, bit 0 first."""
    v = int(sig.value)
    return [(v >> (32 * i)) & 0xFFFFFFFF for i in range(24)]


async def _timed(dut, **kw):
    """run_pads_case with the wall time split: the SDF annotation (time
    zero, before the first event after it) and the cycles after it."""
    marks = {"start": time.monotonic()}

    async def after_time_zero():
        await Timer(1, "ps")
        marks["annotated"] = time.monotonic()
    cocotb.start_soon(after_time_zero())
    msg = None
    try:
        _, ls = await tcp.run_pads_case(dut, CASE, log=dut._log, **kw)
        cycles = ls.cycle
    except AssertionError as e:
        msg, cycles = str(e), None
    end = time.monotonic()
    t = {"annotate_s": round(marks["annotated"] - marks["start"], 1),
         "run_s": round(end - marks["annotated"], 1), "cycles": cycles}
    if cycles:
        t["ms_per_cycle"] = round(1000.0 * t["run_s"] / cycles, 2)
    dut._log.info("%s at %d ps: annotation %.0f s; then %s cycles in %.0f s%s", SDF, CLK_PS,
                  t["annotate_s"], cycles, t["run_s"],
                  ", %.2f ms a cycle" % t["ms_per_cycle"] if cycles else "")
    return t, msg


def _report(path, data):
    if path:
        with open(path, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)


@cocotb.test(skip=not SDF)
async def test_sdf_delays(dut):
    tcp._need_sigrok()
    timing, msg = await _timed(dut)
    assert msg is None, msg
    dmin, dmax, nchg = _words(dut.sdf_dmin), _words(dut.sdf_dmax), _words(dut.sdf_nchg)
    pads = {PADS[i]: {"min_ps": dmin[i], "max_ps": dmax[i], "changes": nchg[i]}
            for i in range(24) if nchg[i]}
    rep = {"corner": SDF, "clk_ps": CLK_PS, "case": CASE, "pads": pads, "timing": timing}
    _report(os.environ.get("KEYER_SDF_REPORT"), rep)
    for name, p in sorted(pads.items(), key=lambda kv: PADS.index(kv[0])):
        dut._log.info("%s %-11s %6d changes, %5d to %5d ps after the rising edge",
                      SDF, name, p["changes"], p["min_ps"], p["max_ps"])
    assert pads, "no pad changed"
    lo = min(p["min_ps"] for p in pads.values())
    hi = max(p["max_ps"] for p in pads.values())
    assert lo > 0, "a pad changed %d ps after the rising edge: the delays are not applied" % lo
    assert hi < CLK_PS, "a pad changed %d ps after the rising edge, not inside the %d ps period" % (hi, CLK_PS)


@cocotb.test(skip=not SDF or bool(os.environ.get("KEYER_SDF_SWEEP")))
async def test_sdf_control_short_clock(dut):
    """The comparison must fail at a period shorter than the slow corner's
    critical path."""
    assert SDF == "nom_slow_1p08V_125C" and CLK_PS < SLOW_CRITICAL_PS, \
        "the control runs at the slow corner below %d ps (KEYER_CLK_PS=%d, corner %s)" % (
            SLOW_CRITICAL_PS, CLK_PS, SDF)
    timing, msg = await _timed(dut)
    _report(os.environ.get("KEYER_SDF_REPORT"),
            {"corner": SDF, "clk_ps": CLK_PS, "case": CASE, "failed": msg is not None, "message": msg,
             "timing": timing})
    assert msg is not None, "control: the case passed at %d ps on the slow corner" % CLK_PS
    dut._log.info("control failed as it must at %d ps: %s", CLK_PS, msg)
    assert "pads differ from the model" in msg, "control: failed, but not in the comparison: %s" % msg


SWEEP = [int(p) for p in os.environ.get("KEYER_SDF_SWEEP", "").split(",") if p.strip()]
_sweep = {}


@cocotb.test(skip=not (SDF and SWEEP))
@cocotb.parametrize(clk_ps=SWEEP or [0])
async def test_sdf_sweep(dut, clk_ps):
    assert clk_ps > 2 * 3334, "%d ps: the inputs are applied 3334 ps after the rising edge" % clk_ps
    tcp.CLK_PS = str(clk_ps)                # read by test_catalogue_pads._start
    timing, msg = await _timed(dut)
    _sweep[clk_ps] = {"failed": msg is not None, "message": msg, "timing": timing}
    _report(os.environ.get("KEYER_SDF_REPORT"),
            {"corner": SDF, "case": CASE, "sram_delay": bool(os.environ.get("KEYER_SDF_SRAM")),
             "periods": {str(k): v for k, v in sorted(_sweep.items(), reverse=True)}})
    dut._log.info("sweep %s at %d ps: %s", SDF, clk_ps,
                  "the comparison FAILED: %s" % msg if msg else "passed")
