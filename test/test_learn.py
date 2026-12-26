"""The learning test's runs on the RTL (docs/LEARN.md section 7): every run
that tools/learn_rig.py made on the Keyer-N golden model (a recording
window, or a trial of the learned program) replayed into the three-tile
RTL from reset, comparing every pad in every cycle, the method of
test/test_concurrency.py.

tools/learn_rig.py writes, for each run, the inputs the model was given
from the chip's first cycle (ui_in with the host SPI, uio_ext) and the pads
it showed (uo_out, uio_out, uio_oe). The SPI bytes the host read back (the
capture entries among them) are on uo[0], so a run that matches gives the
same recording and puts the same wires in front of the judge.

    cd test && make NCORES=3 MEM512=1 COCOTB_TEST_MODULES=test_learn \\
        KEYER_LEARN_IO=<directory of *.json.gz> KEYER_LEARN_OUT=<result.json> \\
        SIM_BUILD=sim_build/learn COCOTB_RESULTS_FILE=sim_build/learn/results.xml \\
        PLUSARGS=+keyer_cycle_cap=2000000000

The trials (`trial*`) come first, then the controls' runs (`ctl*`), then
the recordings (`rec*`) in order (LEARN.md 7). KEYER_LEARN_SHARD=i/n deals
the recordings over n runs of this test (the trials and controls go to
shard 0); KEYER_LEARN_SECONDS stops taking new files after that many
seconds, and the result says how many were replayed. The chip is the one that is
built: NCORES=3, MEM512=1 (tile 0 with 512 words, tiles 1 and 2 with 256).

SPDX-License-Identifier: Apache-2.0
"""
import glob
import gzip
import json
import os
import time

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

from keyer_tb import Pads, reset

GL = os.environ.get("GATES") == "yes"
N = int(os.environ.get("KEYER_NCORES", "2"))
MEM = int(os.environ.get("KEYER_MEM512", "255"))
IO = os.environ.get("KEYER_LEARN_IO", "")
OUT = os.environ.get("KEYER_LEARN_OUT", "")
LIMIT = float(os.environ.get("KEYER_LEARN_SECONDS", "0") or 0)
SHARD = os.environ.get("KEYER_LEARN_SHARD", "0/1")       # "i/n": the recordings are dealt over n runs of this test
SKIP = GL or N != 3 or MEM != 1 or not IO


def _bits(sig):
    return str(sig.value)


def files():
    f = sorted(glob.glob(os.path.join(IO, "*.json.gz")))
    i, n = (int(x) for x in SHARD.split("/"))
    rec = [x for x in f if os.path.basename(x).startswith("rec")]
    other = [x for x in f if not os.path.basename(x).startswith("rec")]
    first = [x for x in other if os.path.basename(x).startswith("trial")]
    first += [x for x in other if x not in first]
    return (first if i == 0 else []) + rec[i::n]


def zero_memories(dut):
    """Every tile's instruction memory to zero, as a new model has it. The
    model starts each run from a new KeyerN; the simulated memory keeps its
    contents over reset (SEMANTICS 3.1), so without this a word that one
    run wrote and the next did not shows on MISO when the host's last read
    fetches one word past what it asked for. That happened once
    (stepper_motor, development run 51571695668; docs/LEARN.md log,
    2026-12-24): the pads differed in four cycles no host samples. Returns
    the number of memories zeroed."""
    n = 0
    while True:
        try:
            t = getattr(dut.user_project, "tile%d" % n).u_tile
        except AttributeError:
            break
        mem = t.u_imem.u_sram.i_SRAM_1P_behavioral_bm_bist.memory
        for i in range(len(mem)):
            mem[i].value = 0
        n += 1
    assert n == N, "found %d tile memories, the chip has %d" % (n, N)
    return n


async def replay(dut, pads, path):
    """One run from reset, every memory zero. Returns (cycles, cycles with MISO X) or raises."""
    with gzip.open(path, "rt") as fh:
        io = json.load(fh)
    ins, outs, total = io["ins"], io["outs"], io["cycles"]
    pads.ui, pads.uio_ext = 0x04, 0xFF
    zero_memories(dut)
    await reset(dut, pads)
    ii = oi = 0
    cur_in = cur_out = None
    x_uo = 0
    name = os.path.basename(path)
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
        for sig, exp, ok in (("uo_out", uo, ok_uo),
                             ("uio_out", uio_out, _bits(dut.uio_out) == "{:08b}".format(uio_out)),
                             ("uio_oe", uio_oe, _bits(dut.uio_oe) == "{:08b}".format(uio_oe))):
            assert ok, "%s cycle %d of %d: %s model=%02X RTL=%s (ui_in %02X, uio_ext %02X)" % (
                name, c, total, sig, exp, getattr(dut, sig).value, cur_in[0], cur_in[1])
        await RisingEdge(dut.clk)
    return total, x_uo


@cocotb.test(skip=SKIP)
async def test_learn_rtl(dut):
    """Every run of KEYER_LEARN_IO on the RTL, pad for pad."""
    todo = files()
    if not todo:
        dut._log.info("learn replay: nothing in shard %s of %s" % (SHARD, IO))
        return
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    if hasattr(dut, "compat_on"):
        dut.compat_on.value = 0
    if hasattr(dut, "lineage_on"):            # front-end traffic leaves SEMANTICS 17 (test.py lineage_off)
        dut.lineage_on.value = 0
    pads = Pads(dut)
    t0 = time.time()
    done, cycles, bad, x_miso = [], 0, None, 0

    def result():
        res = dict(files=len(todo), replayed=len(done), cycles=cycles, seconds=round(time.time() - t0, 1),
                   trials=sum(1 for d in done if d.startswith("trial")),
                   trials_total=sum(1 for d in todo if os.path.basename(d).startswith("trial")),
                   miso_x_cycles=x_miso, mismatch=bad)
        if OUT:                                # after every run: a job stopped by its time limit keeps what it did
            with open(OUT + ".tmp", "w") as fh:
                json.dump(res, fh)
            os.replace(OUT + ".tmp", OUT)
        return res

    result()
    for path in todo:
        if LIMIT and time.time() - t0 > LIMIT:
            break
        try:
            n, x = await replay(dut, pads, path)
        except AssertionError as e:
            bad = str(e)
            break
        done.append(os.path.basename(path))
        cycles += n
        x_miso += x
        result()
    res = result()
    dut._log.info("learn replay: %s" % json.dumps(res))
    assert bad is None, bad
