# Keyer's latency

How long a signal takes through Keyer, in clock cycles and in nanoseconds at
the chip's 60 MHz clock (T = 16.667 ns, `src/config.json` `CLOCK_PERIOD`).
The cycle counts come from [SEMANTICS](SEMANTICS.md); the times were measured
on the RTL by `test/test_latency.py`, 10,000 runs a path, each input edge at a
random point in the clock period. Every run is checked against SEMANTICS to
the picosecond. `tools/test_latency.py` and the `latency` workflow keep the
numbers on this page equal to that measurement. The workflow builds the
chip's configuration (`NCORES=3 MEM512=1`: three tiles, and tile 1, which
holds the flip's bit, is a 256-word tile); the numbers are the same there
as in the build they were first measured on (three 512-word tiles). Nothing here changed the
hardware (FACTORY_LOG F-018).

## The paths

1. **Pad to pad through the crossbar.** Input pad `ui[7]` (firmware pin 15)
   passed through to output pad `uio[0]` (PASS, SEMANTICS 18.2). Measured with
   the bit flip off (XOR clear) and on (XOR set, the pin's owner, core 1,
   holding its bit at 1, so the output is the inverted input).
2. **Pad edge to pad answer.** The shortest firmware that waits for an edge
   and answers it, on one thread: `WTR 15` / `SET 21` / `WTF 15` / `CLR 21` /
   `BRA` back. Each edge of `ui[7]` is answered on `uo[5]`, as long as
   `ui[7]` stays high for at least 4 cycles and low for at least 6 (the
   minimum pulse widths, below). Measured on thread 0 and on thread 1.

## In cycles

With e the cycle in which the input pad changes:

- **Pass-through: cycle e + 2, in every run.** The crossbar's two-flop
  synchroniser (18.1) is the whole of it. The flip is an exclusive-OR with the
  owner's output bit in the same cycle (18.2): it adds no cycle.
- **Answer: cycle e + 5 or e + 6.** The tile's synchroniser makes the new
  level visible in e + 2 (5.2). The wait completes at the thread's next slot,
  which is e + 2 or e + 3, since the two threads take alternate cycles (2.1,
  7.2). `SET` runs at the thread's following slot, two cycles later, and the
  pad shows it the cycle after (5.3). So 5 when e + 2 is one of the thread's
  slots and 6 when it is not, about half the edges each. Threads 0 and 1 are
  the same, with the halves swapped.

**The minimum pulse widths of the answer.** The loop answers every edge
only when `ui[7]` stays high for at least 4 cycles and low for at least 6:
66.7 ns and 100.0 ns at 60 MHz. After a rising edge the thread is in
`SET` and `WTF` for two of its slots, and after a falling edge in `CLR`
and `BRA` for three, and a wait sees an edge at one slot only (5.2, 7.2).
An edge that comes sooner is missed: it gets no answer, not a late one.

These two limits are QA's measurement on the RTL, not this page's (branch
`qa`, `test/qa/redteam_16/report.md`, its finding F1; `build.sh`, then
`vvp -n lat_tb.vvp +MODE=2 +THREAD=0 +PHI0=5000`). QA ran trains of four
pulses, high for 1 to 8 cycles and low for 1 to 10, with the first edge in
an even and in an odd cycle: 160 trains on each thread
(`out/pulses_t0.txt`, `out/pulses_t1.txt`). On each thread, all 50 trains
with at least 4 cycles high and 6 low had all 8 edges answered, and 106 of
the 160 trains missed edges. For example, with 3 cycles high and 10 low,
the first edge in an odd cycle, thread 0 answered 4 of the 8 edges. This
page's own measurement spaces its edges 8 to 19 cycles apart, so it never
comes near the limits, and every edge in the table below was answered.

## In time

From the input edge to the output change:

<!-- table: python3 tools/test_latency.py -->
| Path | Cycles (SEMANTICS) | Runs: cycles seen | After the edge, clocks: min, max, mean, sd | ns at 60 MHz: min, max, mean, sd |
|---|---|---|---|---|
| pad to pad, pass-through (ui7 to uio0) | 2 | 10,000: 2 cycles 10,000 | 1.0002, 1.9996, 1.4948, 0.2868 | 16.7, 33.3, 24.9, 4.8 |
| pad to pad, pass-through with the bit flip on | 2 | 10,000: 2 cycles 10,000 | 1.0001, 1.9999, 1.5001, 0.2870 | 16.7, 33.3, 25.0, 4.8 |
| pad edge to pad answer, thread 0 | 5 or 6 | 10,000: 5 cycles 4,993, 6 cycles 5,007 | 4.0001, 5.9999, 5.0025, 0.5783 | 66.7, 100.0, 83.4, 9.6 |
| pad edge to pad answer, thread 1 | 5 or 6 | 10,000: 5 cycles 5,005, 6 cycles 4,995 | 4.0001, 5.9999, 5.0025, 0.5821 | 66.7, 100.0, 83.4, 9.7 |
<!-- end of table -->

**Run-to-run variation.** The pass-through's delay is spread evenly over one
clock (16.7 ns), between 1 and 2 clocks after the edge. Its only cause is
where the edge falls in the clock period. The answer is spread evenly over
two clocks (33.3 ns), between 4 and 6 clocks: the phase, plus whether the
edge reaches the thread in one of its own slots. Nothing else moved a
result: not the flip, and not which thread answers.

## What the synchroniser adds

Every input pin (pins 0 to 15) passes through two flip-flops before
anything inside reads it: the crossbar's for the pass-through (18.1) and
each tile's for firmware (5.2). They are there so that an input changing
at any moment has a clock period to settle before the logic reads it. Their cost
is the 2 cycles of the pass-through, and 2 of the 5 or 6 cycles of an
answer. In time, the first flop waits for the next clock edge (0 to 1
clock, depending on the phase) and the second adds one more clock. This
is why the pass-through takes 1 to 2 clocks, not a gate delay.

In simulation an input never changes exactly at a clock edge. On the chip,
an edge that falls inside the first flop's setup-and-hold window can be
taken at that clock edge or at the next one. Such an edge comes out up to
one cycle earlier or later than the rule above:
- just before a clock edge (the setup side) and taken at the next one, it
  is one cycle later: just over 2 clocks for the pass-through instead of
  just over 1;
- just after a clock edge (the hold side) and taken at that edge, it is
  one cycle earlier: just under 1 clock for the pass-through instead of
  just under 2.

The RTL simulation cannot show either case (its flops have no window).
This page gives no figure for how often the second flop's output is still
unsettled after such an edge: nothing in this repository measures it.

## What the pads add that simulation does not show

The RTL simulation gives zero delay to everything between a pad and the
design's port: an input reaches the first synchroniser flop at once, and
an output changes exactly at the clock edge. On the chip, every path
above also passes through:
- the input pad and the wiring to the design;
- the last flop's clock-to-output delay and the logic after it, including
  the flip's exclusive-OR gate;
- the wiring to the output pad, and the output pad driving the board's
  load.

These add a fixed delay to every row of the table and a small difference
between pins. The delay depends on supply voltage, temperature and what
the board connects. It does not change any cycle count. For the ASIC it
is not measured in this repository.

The bench does not measure the whole input-to-output delay either. What
BENCH.md 8.5 measures, on the FPGA build at 50 MHz with the Analog
Discovery (F-018 2), is the time from the `uo[5]` pad to the `uio[0]` and
`uio[2]` pads, with `uo[5]` jumpered to `ui[7]` and passed through. `uo[5]`
is driven by the chip's own clock, so its edge always reaches `ui[7]` at
the same point of the clock period and the reading is 2 clocks (40 ns at
50 MHz) plus the difference between two output pads' delays. The input
pad's delay is not in that figure: it only has to be short enough for the
edge to be taken at the next clock edge. The pads are the FPGA's, not the
ASIC's. The filmed run of 2026-12-25 read 40 ns at each of 12 edges on
both outputs, at 10 ns a sample (BENCH.md 8's results table;
`captures/bench_1225/8_5-delay_20261225_182259_film.log`).
