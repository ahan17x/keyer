# SPDX-License-Identifier: Apache-2.0
"""Pad recordings for sigrok (verification layer 10, docs/VERIFICATION.md).

When the environment variable KEYER_SIGROK_DIR names a directory, a test
that calls `start()` records the pads it names once per clock cycle and,
at `finish()`, writes there

  CASE.vcd   the named pads as one-bit wires, timescale 1 ns, a value
             change at the start of the cycle in which the pad took it;
  CASE.json  the clock, the channel map, the parameters the decoders need
             (a divider, a mode) and what the test or firmware meant to put
             on the wire ("meant"), for scripts/sigrok_check.py.

When the variable is unset, `start()` returns an object whose methods do
nothing and the test runs exactly as before (nothing is sampled).

Pad numbers are SEMANTICS 5.1's: 0..7 uio (the level on the pin: the chip's
drive where uio_oe is set, the external level elsewhere, as tb.v resolves
it), 8..15 ui, 16..23 uo.

Time in the VCD is cycle x the clock period the test *means* (`clock_hz`),
not the simulator's: the RTL is cycle-based and the USB test, for one, runs
its 48 MHz design on the testbench's 20 ns clock. With a period that is not
a whole number of nanoseconds every edge is rounded to the nearest
nanosecond (at most 0.5 ns of jitter); the JSON says so.
"""

import json
import os

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge
from cocotb.utils import get_sim_time

ENV = "KEYER_SIGROK_DIR"


class _Off:
    """What start() returns when no recording was asked for."""

    enabled = False

    def mark(self, name):
        pass

    def finish(self, params=None, meant=None):
        pass


class MarkWhen:
    """A model for the lockstep harness (it drives nothing) that marks the
    recording `name` in the first cycle in which cond() holds. A case can
    then decode from a mark or up to one (test/sigrok_cases.json, "from" and
    "until"), where a decoder cannot follow the whole recording."""

    def __init__(self, dump, name, cond):
        self.dump, self.name, self.cond, self.done = dump, name, cond, not dump.enabled

    def on_cycle(self, m):
        if not self.done and self.cond():
            self.dump.mark(self.name)
            self.done = True


def _level(sig):
    try:
        return int(sig.value)
    except ValueError:                 # X or Z: counted, written as 0
        return None


class Recorder:
    enabled = True

    def __init__(self, dut, case, channels, clock_hz, sim_period_ns, outdir):
        self.dut, self.case, self.channels = dut, case, dict(channels)
        self.clock_hz, self.sim_period_ns, self.outdir = float(clock_hz), sim_period_ns, outdir
        for name, pad in self.channels.items():
            assert 0 <= pad < 24 and name.isidentifier(), (name, pad)
        self.changes = []              # (cycle, pad vector) whenever a named pad changes
        self.unknown = 0               # cycles in which a named pad was X or Z
        self.last_cycle = 0
        self.marks = {}                # name -> cycle
        self._mask = sum(1 << p for p in self.channels.values())
        self._task = cocotb.start_soon(self._sample())

    async def _sample(self):
        dut, prev = self.dut, None
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle = self._cycle_now()
            uio, ui, uo = _level(dut.uio_in), _level(dut.ui_in), _level(dut.uo_out)
            if None in (uio, ui, uo):
                self.unknown += 1
                uio, ui, uo = uio or 0, ui or 0, uo or 0
            v = (uio | (ui << 8) | (uo << 16)) & self._mask
            if v != prev:
                self.changes.append((cycle, v))
                prev = v
            self.last_cycle = cycle

    def _cycle_now(self):
        return int(round(get_sim_time("ns") / self.sim_period_ns))

    def mark(self, name):
        self.marks.setdefault(name, self._cycle_now())

    def _ns(self, cycle):
        return int(round(cycle * 1e9 / self.clock_hz))

    def finish(self, params=None, meant=None):
        self._task.cancel()
        os.makedirs(self.outdir, exist_ok=True)
        names = list(self.channels)
        ids = {n: chr(33 + i) for i, n in enumerate(names)}
        t0 = self.changes[0][0] if self.changes else 0
        lines = ["$date %s $end" % "keyer cocotb", "$version test/sigrok_dump.py $end",
                 "$timescale 1 ns $end", "$scope module keyer $end"]
        lines += ["$var wire 1 %s %s $end" % (ids[n], n) for n in names]
        lines += ["$upscope $end", "$enddefinitions $end"]
        prev = None
        for cycle, v in self.changes:
            lines.append("#%d" % self._ns(cycle - t0))
            if prev is None:
                lines.append("$dumpvars")
            for n in names:
                b = (v >> self.channels[n]) & 1
                if prev is None or b != (prev >> self.channels[n]) & 1:
                    lines.append("%d%s" % (b, ids[n]))
            if prev is None:
                lines.append("$end")
            prev = v
        lines.append("#%d" % self._ns(self.last_cycle + 1 - t0))
        base = os.path.join(self.outdir, self.case)
        with open(base + ".vcd", "w") as f:
            f.write("\n".join(lines) + "\n")
        period_ns = 1e9 / self.clock_hz
        info = dict(case=self.case, clock_hz=self.clock_hz, clock_period_ns=period_ns,
                    sim_clock_period_ns=self.sim_period_ns,
                    timescale="1 ns", rounded_to_ns=abs(period_ns - round(period_ns)) > 1e-9,
                    first_cycle=t0, cycles=self.last_cycle + 1 - t0, unknown_cycles=self.unknown,
                    channels=self.channels, params=params or {},
                    marks={k: self._ns(c - t0) for k, c in self.marks.items()},
                    meant=dict(meant or {}, none=[]))      # "none": a check that expects no items
        with open(base + ".json", "w") as f:
            json.dump(info, f, indent=1, sort_keys=True)
            f.write("\n")


def start(dut, case, channels, clock_hz=50e6, sim_period_ns=20):
    """Start recording `channels` ({name: pad}) for case `case` if KEYER_SIGROK_DIR
    is set; otherwise return an object that does nothing. clock_hz is the
    clock the firmware was built for: 50 MHz is test.CLK_HZ, the cocotb
    tests' stated clock (not the firmware default, 60 MHz, D-066)."""
    outdir = os.environ.get(ENV)
    if not outdir:
        return _Off()
    return Recorder(dut, case, channels, clock_hz, sim_period_ns, outdir)


def host_spi(spi):
    """What the host SPI bus was meant to carry, from SpiMaster.log: MOSI is
    the command byte and the data of every transaction; MISO is 0x00 during
    the command byte and during written data (SEMANTICS 10: MISO is low
    except while read data is shifted out) and the bytes the test read."""
    mosi, miso = [], []
    for cmd, data, rx in spi.log:
        mosi += [cmd] + data
        miso += [0] + (rx if not cmd & 0x80 else [0] * len(data))
    return {"host_mosi": mosi, "host_miso": miso}
