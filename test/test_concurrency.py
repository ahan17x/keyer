"""The concurrency matrix on the RTL (docs/concurrency.md section 8): one
drawn triple, three catalogue protocols on the three tiles at once,
replayed into the three-tile RTL cycle for cycle.

tools/concurrency.py runs the triple on the Keyer-N golden model (each
judge's check on its own member) and, with io, records for every cycle from
the chip's first the inputs the model was given (ui_in with the host SPI,
uio_ext with the line models' drive) and the pads it showed (uo_out,
uio_out, uio_oe). This test gives the RTL the same inputs from reset and
compares its pads with the model's in every cycle. A run that matches puts
the same wires in front of each judge, so the model's results are the
RTL's.

    cd test && make NCORES=3 KEYER_CONC_R=<R> KEYER_CONC_ORDER=1 COCOTB_TEST_MODULES=test_concurrency \\
        SIM_BUILD=sim_build/conc COCOTB_RESULTS_FILE=sim_build/conc/results_1.xml \\
        PLUSARGS=+keyer_cycle_cap=50000000

KEYER_CONC_R=dev runs the development set (R = 64 zeros);
KEYER_CONC_TRIPLE=a,b,c runs any triple of pool numbers. Nightly in
.github/workflows/concurrency.yaml.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "judges"))
from keyer_tb import Pads, reset  # noqa: E402

GL = os.environ.get("GATES") == "yes"
N = int(os.environ.get("KEYER_NCORES", "2"))
R = os.environ.get("KEYER_CONC_R", "")
ORDER = int(os.environ.get("KEYER_CONC_ORDER", "0") or 0)
TRIPLE = os.environ.get("KEYER_CONC_TRIPLE", "")     # "a,b,c": pool numbers, for a check by hand
PID = "triple %s" % (TRIPLE or ORDER)
SKIP = GL or N != 3 or not ((R and ORDER) or TRIPLE)


def _bits(sig):
    return str(sig.value)


@cocotb.test(skip=SKIP)
async def test_concurrency_rtl(dut):
    """Triple KEYER_CONC_ORDER of the draw for KEYER_CONC_R on the RTL, pad for pad."""
    import concurrency as cc
    import proto_judge as pj
    if not pj.sigrok_ready():
        assert os.environ.get("KEYER_REQUIRE_SIGROK") != "1", "sigrok-cli or the pinned decoders are missing"
        return
    if TRIPLE:
        t = tuple(int(x) for x in TRIPLE.split(","))
    else:
        rr = cc.ZEROS if R == "dev" else R
        t = cc.draw(rr, cc.N_DEV if R == "dev" else cc.N_DRAW)[ORDER - 1]
    io = {}
    r = cc.run_triple(t, io=io, log=dut._log.info)
    dut._log.info("%s %s on the model: %s %s" % (PID, "+".join(r["pids"]), r["status"], r.get("detail", "")))
    if not io:
        dut._log.info("%s: not run (%s)" % (PID, r.get("why")))
        return
    outcome = r["status"]
    ins, outs, total = io["ins"], io["outs"], io["cycles"]

    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    if hasattr(dut, "compat_on"):
        dut.compat_on.value = 0
    pads = Pads(dut)
    await reset(dut, pads)                    # cycle 0 begins: a fresh KeyerN
    if hasattr(dut, "lineage_on"):            # front-end traffic leaves SEMANTICS 17 (test.py lineage_off)
        dut.lineage_on.value = 0

    ii = oi = 0
    cur_in = cur_out = None
    x_uo = 0
    for c in range(total):
        if ii < len(ins) and ins[ii][0] <= c:
            while ii < len(ins) and ins[ii][0] <= c:
                cur_in = ins[ii][1:]
                ii += 1
            dut.ui_in.value = cur_in[0]
            dut.uio_ext.value = cur_in[1]
        while oi < len(outs) and outs[oi][0] <= c:
            cur_out = outs[oi][1:]
            oi += 1
        await ReadOnly()
        uo, uio_out, uio_oe = cur_out
        got = _bits(dut.uo_out)
        if all(b in "01" for b in got):
            ok_uo = int(got, 2) == uo
        else:                                  # a tile's MISO is X in an unsampled cycle (test_keyer_n)
            x_uo += 1
            ok_uo = all(b in "01" for b in got[:7]) and int(got[:7], 2) == uo >> 1
        for name, exp, ok in (("uo_out", uo, ok_uo),
                              ("uio_out", uio_out, _bits(dut.uio_out) == "{:08b}".format(uio_out)),
                              ("uio_oe", uio_oe, _bits(dut.uio_oe) == "{:08b}".format(uio_oe))):
            assert ok, "%s cycle %d of %d: %s model=%02X RTL=%s (ui_in %02X, uio_ext %02X)" % (
                PID, c, total, name, exp, getattr(dut, name).value, cur_in[0], cur_in[1])
        await RisingEdge(dut.clk)
    dut._log.info("%s: %d cycles, every pad as the model (%d cycles with MISO X); outcome %s" % (
        PID, total, x_uo, outcome))
