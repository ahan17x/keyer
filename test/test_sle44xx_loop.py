# SPDX-License-Identifier: Apache-2.0
"""The sle44xx card with the reader inside the chip (tools/bench_sle44xx.py,
F-013 3 in docs/FACTORY_LOG.md) on the Keyer-N RTL, in lockstep with the
Keyer-N golden model (test_keyer_n.LockstepN: the pads, the front end and
every tile, every cycle).

Tile 0 plays the card (fw/sle44xx.s) and tile 1 the reader
(fw/sle44xx_reader.s). The host code is the
bench's (bench_sle44xx.load and start through keyerhost's SimTransport):
it loads both tiles, gives uo6 and uo7 to tile 1 and uio4 to both, loops
uo6 and uo7 back to ui3 and ui4, and starts both tiles in the same cycle.
Nothing outside the chip drives a line. The pads (the model's, which the
lockstep holds equal to the RTL's) are then judged by the judge's own
rtl_case check, through the case's remap (RST and CLK read on uo6 and
uo7), and the outboxes are read back: the reader's holds the ATR, the 4
bytes the card was given and status 0, the card's the command.

Not in the default module list. Run from test/, for the chip (three tiles,
tile 0 of 512 words, tiles 1 and 2 of 256: SEMANTICS 19's hybrid):
  make NCORES=3 MEM512=1 COCOTB_TEST_MODULES=test_sle44xx_loop SIM_BUILD=sim_build/sle_n3 \\
       COCOTB_RESULTS_FILE=sim_build/sle_n3/results.xml
It needs at least two tiles and also runs in the default build (NCORES=2,
MEM512=255) with SIM_BUILD=sim_build/sle.

Clock. Both programs are built for CLK_HZ = KEYER_SLE_CLK_HZ, 12 MHz by
default, the lowest clock both accept in whole 0.5 us ticks (the card's
2.5 us answer needs 11.2 MHz, the reader's tick a multiple of 2 MHz), so
the reader's 2.06 ms take 25,000 cycles and the test about 75 s (the
lockstep runs about 800 cycles a second). The wire timing in microseconds
is the same at every clock (both derive it from CLK_HZ); the cycle counts
change. KEYER_SLE_CLK_HZ=50000000, the bench's clock, takes about 3 min.
"""

import os
import sys
import time

import cocotb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import bench_sle44xx as bs  # noqa: E402
import keyerhost as kh  # noqa: E402
from test_keyer_n import GL, N, LockstepN, start, with_host  # noqa: E402

SKIP = GL or N < 2
CLK_HZ = int(float(os.environ.get("KEYER_SLE_CLK_HZ", "12e6")))


@cocotb.test(skip=SKIP)
async def test_sle44xx_reader_on_tile_1(dut):
    """Card on tile 0, reader on tile 1, RTL and model in lockstep; the
    judge's check on the pads and the outboxes (module docstring)."""
    t0 = time.time()
    clk = CLK_HZ                            # (start() runs a 20 ns clock; the check counts cycles)
    case = bs.loop_case(clk)
    pads = await start(dut)
    lsn = LockstepN(dut, pads)
    t = kh.SimTransport(dut, pads, half=4)
    await with_host(lsn, bs.load(t, case))
    rig = bs.PadRig(clk)
    lsn.on_cycle.append(lambda l: rig.record(l.cycle, l.model.pad()))
    await with_host(lsn, bs.start(t, case))
    c_run = lsn.cycle
    reader = lsn.model.tiles[bs.READER].threads[0]
    await lsn.run(case["cycles"], until=lambda l: reader.halted)
    assert reader.halted, "the reader did not finish within %d cycles" % case["cycles"]
    await lsn.run(10)
    out = await with_host(lsn, bs.outboxes(t, case))
    dut._log.info("at %d Hz the reader ran %d cycles; outboxes %s; %.0f s"
                  % (clk, lsn.cycle - c_run, out, time.time() - t0))
    case["check"](rig)
    assert not bs.outbox_problems(out, case), bs.outbox_problems(out, case)
    for k in (bs.CARD, bs.READER):
        assert lsn.ls[k].retired > 300, (k, lsn.ls[k].retired)
