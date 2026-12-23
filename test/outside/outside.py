# SPDX-License-Identifier: Apache-2.0
"""Shared harness of the outside-core tests (docs/outside_cores.md, Part A).

Keyer is the three-tile RTL top in a per-pair Verilog top (top_<pair>.v);
the test drives its host interface with tools/keyerhost.py's KeyerHost
over SimTransport, exactly as the template's tests do, and runs the pair's
firmware on tile 0 (which owns every pin after reset, SEMANTICS 16).

Every top has: clk, rst_n (Keyer), core_rst_n (the outside core), ena,
ui_in and uio_ext (the host SPI pins and pull-ups; test/keyer_tb.py Pads
owns them), uo_out; the core's own signals are wired inside the top.
"""
import json
import os
import random
import sys
import time

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "test"))
import keyerasm  # noqa: E402
from keyer_tb import Pads  # noqa: E402
from keyerhost import KeyerHost, SimTransport  # noqa: E402

SEED = 20261221            # docs/outside_cores.md section 2
CLK_HZ = 50_000_000        # the board's clock, both sides
CLK_NS = 20
TRANSFERS = 20             # in each direction the pair allows


def rng():
    """The seeded generator: one per pair, each from the registered seed."""
    return random.Random(SEED)


def assemble(name, **symbols):
    """fw/<name> assembled for 50 MHz (keyerasm -D CLK_HZ=50000000, D-063)
    plus any other symbols; returns (program words, symbols)."""
    with open(os.path.join(REPO, "fw", name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=dict(CLK_HZ=CLK_HZ, **symbols))
    return keyerasm.to_list(words, 0), syms


async def start(dut, poll_idle=200, poll_limit=2000):
    """Clock, Keyer reset (the core held in reset), host. Returns the host."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.core_rst_n.value = 0
    for name in ("wb_cyc", "wb_stb", "wb_we"):      # a Wishbone bus idle from the start
        if hasattr(dut, name):
            getattr(dut, name).value = 0
    dut.ena.value = 1
    dut.rst_n.value = 1
    pads = Pads(dut)
    host = KeyerHost(SimTransport(dut, pads, half=4), poll_idle=poll_idle, poll_limit=poll_limit)
    await ClockCycles(dut.clk, 2)
    await host.reset()
    n, ver = await host.mcid()
    assert (n, ver) == (3, 2), "MCID %r: not the three-tile chip" % ((n, ver),)
    return host


async def release_core(dut, cycles=10):
    dut.core_rst_n.value = 0
    await ClockCycles(dut.clk, cycles)
    dut.core_rst_n.value = 1
    await ClockCycles(dut.clk, cycles)


async def until(dut, cond, limit, step=100, what="condition"):
    """Wait (in steps of `step` cycles) until cond() is true; fail after `limit` cycles."""
    waited = 0
    while not cond():
        if waited >= limit:
            raise AssertionError("timeout after %d cycles waiting for %s" % (waited, what))
        await ClockCycles(dut.clk, step)
        waited += step


class Record:
    """Per-pair result, written to results/<pair>.json for the write-up."""

    def __init__(self, pair):
        self.pair = pair
        self.t0 = time.time()
        self.dirs = {}           # direction -> transfers that passed
        self.notes = []

    def ok(self, direction):
        self.dirs[direction] = self.dirs.get(direction, 0) + 1

    def write(self, dut, passed, error=None):
        d = os.path.join(HERE, "results")
        os.makedirs(d, exist_ok=True)
        from cocotb.utils import get_sim_time
        with open(os.path.join(d, self.pair + ".json"), "w") as f:
            json.dump(dict(pair=self.pair, passed=passed, directions=self.dirs, error=error,
                           notes=self.notes, sim_ms=get_sim_time("ms"),
                           wall_s=round(time.time() - self.t0, 1)), f, indent=1)


async def run_pair(dut, pair, body, diag=None):
    """Run body(rec); record the outcome whether it passes or fails (on a
    failure diag(dut, rec), if given, adds what it measured)."""
    rec = Record(pair)
    try:
        await body(rec)
    except BaseException as e:
        if diag is not None:
            try:
                diag(dut, rec)
            except Exception as e2:
                rec.notes.append("diag failed: %s" % e2)
        rec.write(dut, False, "%s: %s" % (type(e).__name__, e))
        raise
    rec.write(dut, True)
    return rec


async def watch_strobe(valid, data, out):
    """Append data's value at every rising edge of `valid`, a strobe that
    is high for one cycle per item (an AXI stream sink with tready held 1)."""
    from cocotb.triggers import ReadOnly
    while True:
        await RisingEdge(valid)
        await ReadOnly()
        out.append(int(data.value))


class Wishbone:
    """Classic Wishbone master on the top's wb_* signals (wb_adr, wb_dat_w,
    wb_dat_r, wb_we, wb_stb, wb_cyc, wb_ack): a cycle holds CYC and STB
    until ACK is seen at a rising edge, where a read takes DAT_O."""

    def __init__(self, dut):
        self.dut = dut
        dut.wb_stb.value = 0
        dut.wb_cyc.value = 0
        dut.wb_we.value = 0
        dut.wb_adr.value = 0
        dut.wb_dat_w.value = 0

    async def _cycle(self, adr, we, dat=0, limit=64):
        d = self.dut
        d.wb_adr.value = adr
        d.wb_we.value = we
        d.wb_dat_w.value = dat
        d.wb_cyc.value = 1
        d.wb_stb.value = 1
        for _ in range(limit):
            await RisingEdge(d.clk)
            if int(d.wb_ack.value):        # values before this edge's updates
                got = None if we else int(d.wb_dat_r.value)
                break
        else:
            raise AssertionError("Wishbone: no ACK for %s 0x%X" % ("write" if we else "read", adr))
        d.wb_stb.value = 0
        d.wb_cyc.value = 0
        d.wb_we.value = 0
        await RisingEdge(d.clk)            # one idle cycle between bus cycles
        return got

    async def write(self, adr, dat):
        await self._cycle(adr, 1, dat)

    async def read(self, adr):
        return await self._cycle(adr, 0)


def spi_timing_note(dut, rec):
    """Read spi_timing.v's minima and compare them with fw/spi_slave.s's
    header limits; the result goes into the record (it is not a pass rule
    of the registration, which names only SCK; it says whether the core
    stayed inside what the slave documents)."""
    t = dut.timing
    got = dict(sck_half=int(t.min_half.value), cs_low_to_first_rise=int(t.min_cs_to_rise.value),
               last_fall_to_cs_high=int(t.min_fall_to_cs.value), cs_high_between=int(t.min_cs_high.value))
    need = dict(sck_half=10, cs_low_to_first_rise=20, last_fall_to_cs_high=2, cs_high_between=32)
    out = {k: (got[k], need[k], "ok" if got[k] >= need[k] else "BELOW the slave's limit") for k in got}
    rec.notes.append({"spi_timing_cycles(min, slave needs, verdict)": out})
    dut._log.info("SPI timing seen by Keyer's slave (min, needed): %s" % out)
    return out


async def handshake(clk, valid, ready, values, limit=1_000_000):
    """One valid/ready transfer: drive the `values` (signal -> int) and
    valid, wait for a rising edge at which ready was high, drop valid."""
    for sig, v in values.items():
        sig.value = v
    valid.value = 1
    n = 0
    while True:
        await RisingEdge(clk)
        if int(ready.value):               # the value during the cycle that just ended
            break
        n += 1
        assert n < limit, "no ready on %s" % ready._name
    valid.value = 0
