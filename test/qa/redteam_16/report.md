# RT16: independent check of docs/LATENCY.md on the RTL

Checkout: master at 73966f2 (`<repo>`, not modified).
Work folder: `test/qa/redteam_16`.

## Method

- `lat_tb.v`: my own Icarus testbench (`iverilog -g2012 -DFUNCTIONAL`, SYNTHESIS
  undefined, the `.v` files of info.yaml `source_files` plus the three SRAM
  models test/Makefile names; top instantiated with `NCORES=3, MEM512=8'd1`,
  the chip's `SYNTH_PARAMETERS`). Timescale 1 ps. Clock 16,667 ps (8,334 low,
  8,333 high), and a check at 16,666 ps.
- **Everything is programmed over the SPI host interface** (SEMANTICS 10, 16.2,
  18): mode 0, SCK half period 5 cycles, CS_n high from time 0. CORESEL,
  OWN, PASS, IMEM_ADDR, IMEM_DATA, PC, CTRL writes. No memory preload.
- The one hierarchical reference is a *read* of tile 0's `u_core.cyc`, used only
  to label the cycle e in which the input edge falls (to check the slot rule).
- Firmware assembled with tools/keyerasm.py: `answer.s` (`WTR 15 / SET 21 /
  WTF 15 / CLR 21 / BRA loop`), `flip.s` (`SET 0 / HALT` on tile 1, the
  256-word tile in this configuration), `flip_<pin>.s`, `answer_p<p>.s`.
- Each run: align to a rising edge of a chosen cycle parity, wait `phi` ps,
  toggle the input, record the first output change, check exactly one
  output change in the window and the final level (input, or inverted with
  the flip), and check `delay == n*T - phi` with n = 2 (pass) or n = 5 when
  e + 2 is the thread's slot, else 6 (answer).
- Phase sweep (not random): phi = 1, 8, 15, ... ps up to T - 1 ps,
  plus T - 1 exactly, both parities of e, rising and falling edges:
  9,528 runs per path.
- I did **not** read test/test_latency.py, tools/test_latency.py,
  .github/workflows/latency.yaml or docs/latency_results.json until all my
  sweeps had finished (read at 2026-12-24 02:21 EST, after run.sh and
  run_pins_answer.sh had completed). I never opened the golden model or fw/.

Commands (from the work folder; `run.sh` takes about 5 min, nice 19):

```sh
./build.sh                       # compile lat_tb.vvp
./run.sh                         # all sweeps below + analyze.py -> run.log
./run_pins_answer.sh             # answer path on every input pin 0-15, both threads
python3 analyze.py               # summary of out/*.txt (saved: analysis.txt)
python3 replay_seeds.py          # the doc's sample statistics from the harness seeds (saved: replay.txt)
# single paths:
vvp -n lat_tb.vvp +MODE=0 +SRC=15 +DST=0 +XOR=0 +STEP=7                 # pass, flip off
vvp -n lat_tb.vvp +MODE=0 +SRC=15 +DST=0 +XOR=1 +FLIP=flip.hex +STEP=7  # pass, flip on
vvp -n lat_tb.vvp +MODE=1 +THREAD=0 +STEP=7                              # answer, thread 0
vvp -n lat_tb.vvp +MODE=1 +THREAD=1 +STEP=7                              # answer, thread 1
vvp -n lat_tb.vvp +MODE=2 +THREAD=0 +PHI0=5000                           # pulse widths (F1)
```

## Every number in LATENCY.md

My sweep gives the exact distribution (a deterministic rule: delay = n T - phi).
The doc's min/max/mean/sd are statistics of a 10,000-run seeded random sample,
so the sweep cannot reproduce their 4th decimal directly. To compare them to
the digit, `replay_seeds.py` takes the harness's seeds and draw order (read
after my sweep) and applies the rule I measured: **all 16 statistics and all 4
histograms reproduce exactly** (answer rows with the first run's e even).

| Line | Doc says | My measurement | Command | Agree? |
|---|---|---|---|---|
| 4 | 60 MHz, T = 16.667 ns, `CLOCK_PERIOD` | config.json `CLOCK_PERIOD` 16.667; info.yaml `clock_hz` 60000000. (The harness clocks at 16,666 ps; the ns column converts clocks at 16.6667 ns: no ns cell changes.) | read files | agree |
| 6 | 10,000 runs a path, random phase | harness `RUNS = 10000`, `randrange(1, P)` (read after) | - | agree (harness fact) |
| 14-15 | `ui[7]` (fw pin 15) to `uio[0]`, PASS | PASS byte 0 = 0x8F gives uio0 = ui7 two cycles later | pass sweep | agree |
| 16-17 | XOR set, owner core 1 at 1: inverted | OWN byte 0 = 0x02, PASS 0xCF, tile 1 `SET 0`: uio0 = NOT ui7, every run | pass_x1 sweep | agree |
| 19-21 | 5-instruction answer firmware, each edge answered on `uo[5]`, threads 0 and 1 | answered in every sweep run (edges 14 cycles apart); **not every edge when edges are closer** | see F1 | **disagree (F1)** |
| 27 | pass-through: e + 2 in every run | 9,528 + 9,528 runs (flip off/on): all 2 cycles, `delay == 2T - phi` to the ps, 0 mismatches | `+MODE=0 ... +STEP=7` | agree |
| 28-29 | XOR adds no cycle | flip on: same 2 cycles, same delay to the ps | pass_x1 | agree |
| 30 | answer e + 5 or e + 6 | 9,528 runs per thread: 5 cycles 4,764, 6 cycles 4,764, 0 mismatches against the slot rule | `+MODE=1 +THREAD=t +STEP=7` | agree (for edges ≥ 4 high / ≥ 6 low cycles apart, F1) |
| 31 | level visible in e + 2 (5.2) | consistent: the slot that completes WTR is e+2 or e+3 | - | agree |
| 32-35 | wait completes at e+2 or e+3; SET two cycles later; pad the cycle after; 5 when e+2 is a slot, 6 when not | thread 0: e even → 5 (4,764/4,764), e odd → 6 (4,764/4,764) | answer_t0 | agree |
| 35-36 | about half each; threads the same, halves swapped | thread 1: e even → 6, e odd → 5; same delays per (phase, parity) otherwise | answer_t1 | agree |
| 45 | pass: 2; 10,000: 2 cycles 10,000; 1.0002, 1.9996, 1.4948, 0.2868; 16.7, 33.3, 24.9, 4.8 | sweep: 2 cycles all; range (1, 2) clocks: 1.00006 to 1.99994 (1 ps from each end); population mean 1.5000, sd 0.2887 (sweep 1.49994, 0.28880); seeds: 1.0002, 1.9996, 1.4948, 0.2868 exactly; ns 16.7, 33.3, 24.9, 4.8 | `python3 replay_seeds.py` | agree |
| 46 | flip: 2; 2 cycles 10,000; 1.0001, 1.9999, 1.5001, 0.2870; 16.7, 33.3, 25.0, 4.8 | sweep identical to row 45 to the ps; seeds: 1.0001, 1.9999, 1.5001, 0.2870 exactly | same | agree |
| 47 | answer t0: 5 or 6; 5 cycles 4,993, 6 cycles 5,007; 4.0001, 5.9999, 5.0025, 0.5783; 66.7, 100.0, 83.4, 9.6 | sweep: range (4, 6) clocks: 4.00006 to 5.99994; population mean 5.0000, sd 0.5774; seeds (first e even): 4,993 / 5,007; 4.0001, 5.9999, 5.0025, 0.5783 exactly | same | agree |
| 48 | answer t1: 5 cycles 5,005, 6 cycles 4,995; 4.0001, 5.9999, 5.0025, 0.5821; 66.7, 100.0, 83.4, 9.7 | seeds: 5,005 / 4,995; 4.0001, 5.9999, 5.0025, 0.5821 exactly | same | agree |
| 45-48 | ns column | every cell = clocks x 16.6667 rounded to 0.1, recomputed | `analyze.py`, by hand | agree |
| 51-53 | pass spread evenly over one clock (16.7 ns), between 1 and 2; only cause the phase | uniform in phi; rise = fall; parity irrelevant; also 16,666 ps clock | sweep | agree |
| 53-56 | answer spread evenly over two clocks (33.3 ns), 4 to 6; nothing else moved a result (flip, thread) | uniform over (4, 6) given e's parity uniform; rise = fall; flip and thread change nothing | sweep | agree |
| 60-62 | every input pin 0-15 through two flops: crossbar (18.1) and tile (5.2) | pass: all 16 sources x all 14 outputs (uio0-7, uo2-7) x flip off/on, 432 cases, 12,096 runs, all 2 cycles. Answer: WTR/WTF on every pin 0-15, both threads, 2,048 runs, all 5/6 by the slot rule. RTL: `xs1 <= {ui_in, uio_in}` (keyer_xbar), `sync1 <= {ui_in, uio_in}` (keyer_pins) | `run.sh`, `run_pins_answer.sh` | agree |
| 64-65 | 2 cycles of the pass-through, 2 of the 5 or 6 | as above | - | agree |
| 65-67 | first flop 0 to 1 clock by phase, second one more | delay = 2T - phi exactly | sweep | agree |
| 69-74 | setup/hold window: up to one clock later ("just over 2 instead of just over 1"), never wrong level, never earlier | not measurable on RTL (zero-delay flops) | - | **not supported (F2)** |
| 78-80 | RTL: zero delay pad to port, output exactly at the clock edge | every output change is at a rising edge to the ps (delay + phi = n T exactly in all runs) | sweep | agree |
| 91-94 | the bench measures the whole input-to-output delay on the FPGA at 50 MHz (BENCH 8, F-018 2) | not measurable here; BENCH 8.5 says otherwise | - | **not supported (F3)** |

Other configurations I ran beyond the doc's (all agree with its rules):
- the answer on tiles 1 and 2 (the 256-word tiles), both threads (`+TILE=1|2`): 5/6 by the same slot rule;
- clock 16,666 ps symmetric: same cycle counts, delays n T - phi;
- tile 0's other thread stopped in all runs (the doc's "on one thread").

## Findings

**F1 (fails on the current tree). "Each edge of `ui[7]` is answered on
`uo[5]`" (line 20), and "Answer: cycle e + 5 or e + 6" (line 30), hold only
for edges far enough apart; closer edges are never answered, not answered late.**
The firmware is in `SET`/`WTF` for two slots after a rising edge and in
`CLR`/`BRA` for three after a falling one, and WTR/WTF see an edge at one slot
only (SEMANTICS 5.2, 7.2). Measured with 4-pulse trains, both edge-cycle
parities, both threads (`+MODE=2`, out/pulses_t0.txt, out/pulses_t1.txt):
every edge answered **only when the high time is ≥ 4 cycles and the low time
≥ 6 cycles**; with high = 3 or low = 5, edges are missed (e.g. W=3 L=10 e odd,
thread 0: 4 of 8 edges answered; W=8 L=5 e odd: 4 of 8). The
harness spaces edges 8 to 19 cycles plus phase (`gap=(8, 20)`, read after), so
its runs never reach this. Neither the page nor its table states the
condition; at 60 MHz it is 66.7 ns high and 100 ns low.
Test: `vvp -n lat_tb.vvp +MODE=2 +THREAD=0 +PHI0=5000 | grep -v "answers=8"`.

**F2 (cannot fail on RTL; reasoning). Lines 69-74, "never earlier".** The
paragraph says an edge inside the first flop's setup-and-hold window "can be
taken at that clock edge or at the next one" and comes out "up to one clock
later … never earlier". That holds for an edge in the setup part (just before
the clock edge). For an edge in the hold part (just after clock edge R_e), the
rule above gives "taken at the next edge" (delay 2T - δ, just under 2 clocks),
and the page's own "taken at that clock edge" is R_e, one clock *earlier*:
the pass-through then comes out just under 1 clock after the edge, outside
the stated 1 to 2 clocks. Whether that is possible depends on the IHP flop's
hold time and the pad-to-flop delay, which the repo does not measure (an SDF
gate-level run could). "Never at a wrong level" is also an MTBF statement for
a two-flop synchroniser, not an absolute; no figure supports it.

**F3 (cannot fail on RTL; cross-reference). Lines 91-94.** "The bench
measures the whole input-to-output delay on the FPGA build at 50 MHz … that
figure includes the FPGA's pads". BENCH.md 8.5 (lines 1406-1427) measures
uo5's pad (driven at a clock edge, looped to ui7 by a jumper) to uio0/uio2:
its prediction is exactly 2 clocks plus the *difference of the two output
pads'* delays; the input pad's delay is absorbed into "less than one clock"
and does not appear in the figure. So it is not the whole input-to-output
delay. And no figure exists yet: BENCH's results row for it (line 1657) is
empty and FACTORY_LOG F-018 2 calls these predictions before any board run.

**F4 (scope of the CI measurement; no number changes).** The `latency`
workflow runs `make … COCOTB_TEST_MODULES=test_latency` with no NCORES or
MEM512, so it measures the Makefile default (NCORES=2, MEM512=255: two
512-word tiles); the original run was NCORES=3 (FACTORY_LOG F-018 1) with
MEM512 also at its default 255. Neither is the chip's NCORES=3 MEM512=1, where
the flip's owner, tile 1, is the 256-word keyer_s0_tile. The page says
"measured on the RTL" without the configuration. My sweeps are on the chip's
configuration and agree with every number, so this check closes the gap for
now; the workflow would not catch a difference specific to the chip's tiles.

**Not findings, noted.** The table's 4-decimal statistics are a seeded random
sample (exactly reproduced); the population values are mean 1.5000 / 5.0000
clocks, sd 0.2887 / 0.5774, bounds (1, 2) and (4, 6) open. The doc's means
and sds are within 1.8 standard errors of these. The harness clocks at 16,666
ps while the page states T = 16.667 ns; the difference (0.004 %) changes no
printed digit. Cycle formulas checked against SEMANTICS text: 18.1, 18.2
("e + 2 … no more and no less"), 5.2, 7.2 ("WTR/WTF at the one slot of each
thread in e + 2, e + 3"), section 1 / 2.1 (slots), 5.3 ("the pad shows the new
value during cycle c + 1"): all match lines 25-36.

## Files

- `lat_tb.v`, `build.sh`, `run.sh`, `run_pins_answer.sh`, `analyze.py`, `replay_seeds.py`
- firmware: `answer.s`, `flip.s`, `flip_<pin>.s`, `answer_p<p>.s` (+ `.hex`)
- outputs: `out/*.txt` (raw runs), `run.log`, `analysis.txt`, `replay.txt`
