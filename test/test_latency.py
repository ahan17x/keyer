# SPDX-License-Identifier: Apache-2.0
"""Keyer's latency on the RTL, with random input phase (docs/LATENCY.md,
FACTORY_LOG F-018 1).

The clock runs at 60 MHz (a 16,666 ps period here; the doc converts clocks
to ns at exactly 60 MHz). Every run toggles input pad ui7 (firmware pin 15)
at a random picosecond inside a clock period, after a random number of
whole cycles (so the edge also lands on a random cycle parity), and times
the output pad's change in simulation time:

  pass        ui7 passed through by the crossbar to uio0 (SEMANTICS 18.2),
              XOR clear.
  pass_flip   the same with XOR set and uio0's exclusive owner, tile 1,
              holding its bit at 1: the output is the inverted input.
  respond_t0  tile 0's thread 0 runs `WTR 15 / SET 21 / WTF 15 / CLR 21`
  respond_t1  the same program on thread 1. uo5 (pin 21) answers each
              edge of ui7.

Each run is checked against SEMANTICS on its own: the output changes at
the clock edge that starts cycle e + 2 (pass) or e + 5 / e + 6 (respond,
e + 5 when e + 2 is one of the thread's slots, 5.2, 7.2, 5.3), where e is
the cycle in which the pad changed, and nowhere else. The summary goes
to KEYER_LATENCY_OUT (default sim_build/latency/latency.json), which
tools/test_latency.py compares with docs/latency_results.json and the
page. Fixed seeds: the summary is the same on every run.

Not in the default module list. From test/, on the chip's configuration
(three tiles, tiles 1 and 2 with 256 words: src/config.json), as the
latency workflow runs it:
  make NCORES=3 MEM512=1 SIM_BUILD=sim_build/latency COCOTB_RESULTS_FILE=sim_build/latency/results.xml COCOTB_TEST_MODULES=test_latency
"""
import json
import os
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, First, RisingEdge, Timer
from cocotb.utils import get_sim_time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import keyerasm  # noqa: E402
from keyer_tb import Pads, SpiMaster, reset  # noqa: E402

P = 16666                      # ps, the clock period (60 MHz to 0.004 %)
RUNS = int(os.environ.get("KEYER_LATENCY_RUNS", "10000"))
N = int(os.environ.get("KEYER_NCORES", "2"))
R_CORESEL, R_OWN, R_PASS = 0x70, 0x72, 0x74
OUT = os.environ.get("KEYER_LATENCY_OUT",
                     os.path.join(os.path.dirname(os.path.abspath(__file__)), "sim_build", "latency", "latency.json"))
IN_PIN, UIO_OUT, UO_OUT = 15, 0, 21          # ui7; uio0; uo5
RESPOND = """
loop:   wtr   15
        set   21
        wtf   15
        clr   21
        bra   loop
"""
HOLD = """
        set   0
hold:   bra   hold
"""
_results = {}


def words(src):
    w, _, _ = keyerasm.assemble(src)
    return keyerasm.to_list(w)[:max(w) + 1]


def now():
    return int(get_sim_time(unit="ps"))


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, P, unit="ps").start())
    if hasattr(dut, "compat_on"):
        dut.compat_on.value = 0
    pads = Pads(dut)
    pads.set_fw_inputs(0, 0xFF)
    await reset(dut, pads)
    t0 = now()                               # cycle 0 begins at this edge
    return pads, SpiMaster(dut, pads, half=4), t0


async def measure(dut, pads, t0, rnd, n, signal, bit, expect, gap):
    """n runs; expect(e) -> (output level, cycles after e) for the run whose
    pad edge is in cycle e. Returns [(phase_ps, delay_ps, cycles)]."""
    out, level = [], 0
    for _ in range(n):
        await ClockCycles(dut.clk, rnd.randrange(*gap))
        t_edge = now()
        e = (t_edge - t0) // P
        assert (t_edge - t0) % P == 0
        phase = rnd.randrange(1, P)
        await Timer(phase, unit="ps")
        level ^= 1
        pads.set_fw_inputs(level << 7, 0xFF)
        t_in = now()
        want, k = expect(e, level)
        got = await First(signal.value_change, Timer(8 * P, unit="ps"))
        assert got is not None and now() < t_in + 8 * P, "no output change within 8 clocks"
        t_out = now()
        await Timer(1, unit="ps")
        v = (int(signal.value) >> bit) & 1
        assert v == want, (e, level, v)
        assert t_out == t_edge + k * P, ("cycle %d: output at %d ps after the edge, SEMANTICS says %d clocks"
                                         % (e, t_out - t_edge, k))
        out.append((phase, t_out - t_in, k))
    return out


def summary(runs):
    d = [r[1] for r in runs]
    hist = {}
    for r in runs:
        hist[str(r[2])] = hist.get(str(r[2]), 0) + 1
    mean = sum(d) / len(d)
    sd = (sum((x - mean) ** 2 for x in d) / len(d)) ** 0.5
    return dict(runs=len(runs), cycles=hist, period_ps=P,
                delay_min_clk=round(min(d) / P, 4), delay_max_clk=round(max(d) / P, 4),
                delay_mean_clk=round(mean / P, 4), delay_sd_clk=round(sd / P, 4))


def save(name, runs):
    _results[name] = summary(runs)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    old = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            old = json.load(f)
    old.update(_results)
    with open(OUT, "w") as f:
        json.dump(old, f, indent=1, sort_keys=True)
        f.write("\n")


async def set_pass(spi, xor, owner):
    own = [0] * 14
    own[0] = owner                           # uio0
    own[11] = 1                              # uo5: tile 0
    await spi.write(R_OWN, own)
    cfg = [0] * 14
    cfg[0] = 0x80 | (0x40 if xor else 0) | IN_PIN
    await spi.write(R_PASS, cfg)


@cocotb.test()
async def test_latency_pass(dut):
    """ui7 to uio0 through the pass-through, XOR clear: cycle e + 2."""
    pads, spi, t0 = await start(dut)
    await set_pass(spi, False, 0)
    runs = await measure(dut, pads, t0, random.Random(18001), RUNS, dut.uio_out, UIO_OUT,
                         lambda e, lv: (lv, 2), (3, 9))
    save("pass", runs)


@cocotb.test(skip=N < 2)
async def test_latency_pass_flip(dut):
    """XOR set, tile 1 (uio0's exclusive owner) holding its bit at 1: the
    inverted input, at cycle e + 2 again."""
    pads, spi, t0 = await start(dut)
    await spi.write(R_CORESEL, [0b10])
    await spi.load_program(words(HOLD))
    await spi.run(0b01)
    await spi.write(R_CORESEL, [0b01])
    await set_pass(spi, True, 0b10)
    await ClockCycles(dut.clk, 10)
    runs = await measure(dut, pads, t0, random.Random(18002), RUNS, dut.uio_out, UIO_OUT,
                         lambda e, lv: (lv ^ 1, 2), (3, 9))
    save("pass_flip", runs)


async def respond(dut, tid, seed):
    pads, spi, t0 = await start(dut)
    await spi.write(R_CORESEL, [0b01])
    await set_pass(spi, False, 1)            # uio0 unused here; uo5 owned by tile 0
    await spi.write(R_PASS, [0] * 14)
    await spi.load_program(words(RESPOND))
    await spi.set_pc(tid, 0)
    await spi.run(1 << tid)
    await ClockCycles(dut.clk, 10)

    def expect(e, lv):
        # WTR/WTF completes at the thread's slot in e + 2 or e + 3 (7.2);
        # SET/CLR at its next slot, two cycles on; the pad the cycle after (5.3)
        s = e + 2 if (e + 2) % 2 == tid else e + 3
        return lv, s + 3 - e

    runs = await measure(dut, pads, t0, random.Random(seed), RUNS, dut.uo_out, UO_OUT - 16,
                         expect, (8, 20))
    save("respond_t%d" % tid, runs)


@cocotb.test()
async def test_latency_respond_thread0(dut):
    await respond(dut, 0, 18003)


@cocotb.test()
async def test_latency_respond_thread1(dut):
    await respond(dut, 1, 18004)
