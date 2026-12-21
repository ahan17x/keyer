"""The fault matrix on the RTL (docs/faults.md, F-011 b): one protocol's
fault run, replayed into the three-tile RTL cycle for cycle.

tools/faults.py runs the protocol on the Keyer-N golden model: tile 0 sends,
tile 1 flips one bit in-line through crossbar v2's pass-through with XOR,
tile 2 captures, the judge's line models answer, sigrok reads both copies.
With io_log it also records, for every cycle from the chip's first, the
inputs the model was given (ui_in with the host SPI, uio_ext with the
models' drive) and the pads it showed (uo_out, uio_out, uio_oe). This test
gives the RTL the same inputs from reset and compares its pads with the
model's in every cycle, the capture read-out at the end included. A run
that matches puts the same wire in front of sigrok and the same capture
in front of the check, so the model's outcome is the RTL's.

    cd test && make NCORES=3 KEYER_FAULT=wiegand COCOTB_TEST_MODULES=test_faults \\
        SIM_BUILD=sim_build/faults COCOTB_RESULTS_FILE=sim_build/faults/results_wiegand.xml \\
        PLUSARGS=+keyer_cycle_cap=50000000

(tb.v's cycle cap, BUGS 98, is 1,000,000 cycles; some fault runs are longer.)

Nightly in .github/workflows/faults.yaml, one simulator process per protocol.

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
PID = os.environ.get("KEYER_FAULT", "")
SKIP = GL or N != 3 or not PID


def _bits(sig):
    return str(sig.value)


@cocotb.test(skip=SKIP)
async def test_fault_rtl(dut):
    """KEYER_FAULT's fault run (tools/faults.py) on the RTL, pad for pad."""
    import faults
    import proto_judge as pj
    if not pj.sigrok_ready():
        assert os.environ.get("KEYER_REQUIRE_SIGROK") != "1", "sigrok-cli or the pinned decoders are missing"
        return
    row = faults.table()[PID]
    if not row.lines:
        dut._log.info("%s: n/a (%s), nothing to run" % (PID, row.note))
        return
    r = faults.run_one(PID, io_log=True)
    dut._log.info("%s on the model: %s, flip %s, capture %s" % (PID, r.outcome, r.flip, r.capture))
    if r.io is None:
        dut._log.info("%s: no fault run (%s)" % (PID, r.detail))
        return
    ins, outs, total = r.io["ins"], r.io["outs"], r.io["cycles"]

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
        PID, total, x_uo, r.outcome))
