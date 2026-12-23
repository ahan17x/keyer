### 3d. Direct pass-through with no synchroniser

**Answer: the flow's I/O constraints allow it, with no change to the SDC or to
`src/config.json`.** A pad-to-pad path is timed as input delay + path + output
delay against one clock period; it has 9.75 ns and needs about 5.4 ns in the
slow corner. It costs 240 to 1,790 um^2 and no flops.

| Pin-to-pin delay, inside the block (pad pin to pad pin) | fast 1.32 V -40 C | typ 1.20 V 25 C | slow 1.08 V 125 C |
|---|---|---|---|
| **Direct, estimate** (source `ui[0..7]`, any of the 14 outputs): fastest pair .. slowest pair | 1.0 .. 2.1 ns | **1.6 .. 3.3 ns** | 2.5 .. 5.2 ns |
| its parts in the layout of run 51012864700: pad -> first synchroniser flop | 0.11 .. 0.63 | 0.16 .. 0.98 | 0.26 .. 1.56 |
| second synchroniser flop -> pad (16:1 mux, XOR, pass mux, buffers, wire) | 0.81 .. 1.69 | 1.23 .. 2.61 | 1.97 .. 4.13 |
| allowance for the one added 2:1 mux | 0.10 | 0.16 | 0.25 |
| **Today** (PASS, two flops): 1 to 2 clock periods + clock-to-pad (2.1-2.5 / 3.0-3.7 / 4.7-5.8 ns) | 18.7 .. 35.8 ns | **19.7 .. 37.0 ns** | 21.4 .. 39.1 ns |
| of which sampling jitter (one 60 MHz period) | 16.7 ns | 16.7 ns | 16.7 ns |

On the board both rows get the same addition for the Tiny Tapeout multiplexer
and the pads, which FACTS C24 gives as "about 10 ns round trip through the
pads and mux" (Tiny Tapeout's FAQ; an estimate by its own words, no CMOS5L
silicon measured). Direct is then about **12 to 13 ns typical (11 to 15 ns
over the corners, taking the 10 ns as fixed)**, against 30 to 47 ns today.

The direct figures are an estimate from the frozen layout's own extracted
delays, not a layout result: the path reuses today's input buffers and today's
output logic, and a new placement will differ. The placer would have no reason
to make the path short (4 ns of slack, below). Per-pair figures for all 8 x 14
pairs and the three corners are in `sdf_trace.out`; `ui[3]`->`uo[2]` and
`ui[4]`->`uo[3]` differ by 0.03 ns (typ), any `ui[3..7]` pair by at most
0.6 ns typ and 1.0 ns slow.

| Build of the sketch (front end + crossbar, NCORES = 3; frozen: 1,603 cells, 268 flops, 26,833 um^2) | cells | flops | um^2 | share of the 1,208,170 um^2 core |
|---|---|---|---|---|
| source any `ui` pad, bypass on `uo[2]` and `uo[3]` only | +43 | 0 | **+240** | 0.02% |
| source any `ui` pad, bypass on `uo[2..7]` | +114 | 0 | **+1,000** | 0.08% |
| source any `ui` pad, bypass on all 14 outputs | +204 | 0 | **+1,790** | 0.15% |
| source any of the 16 input pads, all 14 outputs (not recommended, see loops) | +190 | 0 | +3,099 | 0.26% |

| Timing | typ | slow |
|---|---|---|
| ABC, no wires: logic ending at the pads, frozen -> with the bypass (6 -> 8 cells) | 0.62 -> 0.68 ns | 0.98 -> 1.07 ns |
| the same logic in the layout (second flop -> pad, table above) | 1.2 .. 2.6 ns | 2.0 .. 4.1 ns |
| flow's budget for a pad-to-pad path: 16.667 - 0.25 - 3.3334 - 3.3334 | 9.75 ns | 9.75 ns |
| direct estimate with the flow's 5% late derate -> slack | 3.4 -> +6.3 ns | 5.4 -> **+4.3 ns** |
| for scale: the chip's worst path, same run (SRAM -> flop) | +7.62 ns slack | +2.08 ns slack |

The ABC figure is 2 to 4 times below the layout's for the same logic (buffers
and wire across the 8x4 block), so the layout-based estimate is the one to
use. The worst path of the front end + crossbar moves 2.83 -> 3.09 ns slow in
ABC; it starts at `u_front.byte_idx`, is not the pad path, and is far from the
tile's 8.80 ns (3a).

**Reproduce.**

```sh
export LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib
export RUN=.../run51012864700/GDS_logs/runs/wokwi        # the gds run's artifact, unpacked
python3 -I review/p3/d_direct_pass/sdf_trace.py $RUN     # delays above, from the three post-layout SDF files (3 s)
python3 -I review/p3/d_direct_pass/lib_io.py $RUN        # clock-to-pad and input setup/hold from the run's block .lib
python3 review/p3/d_direct_pass/mk_rtl.py                # rtl/keyer_xbar.v from keyer-s5 by exact replacement
bash review/p3/d_direct_pass/equiv_off.sh 1              # PASS bit 4 = 0: proven 80 of 80, EQUIVALENT to keyer-s5
bash review/p3/d_direct_pass/equiv_off.sh 0              # control, bit 4 free: 66 of 80, NOT EQUIVALENT (the 14 pads)
bash review/p3/d_direct_pass/run_tb.sh                   # bench, 3 builds: 180,000 checks, 506,112 on direct outputs, 0 mismatches
bash review/p3/d_direct_pass/run_area.sh /tmp/p3d        # area and ABC timing (7 builds, about 2 minutes)
verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL review/p3/d_direct_pass/rtl/keyer_xbar.v \
    --top-module keyer_xbar                              # clean; also -GDIRECT_SRC=16, -GDIRECT_MASK=14'h3F00, -GNCORES=3
grep -n 'set_input_delay\|set_output_delay\|create_clock\|uncertainty\|derate\|false_path\|max_delay' \
    $RUN/58-openroad-stapostpnr/nom_slow_1p08V_125C/resolved.sdc
```

Outputs as run on 2026-12-23: `sdf_trace.out`, `lib_io.out`, `equiv_off.out`,
`run_tb.out`, `run_area.out`.

#### What the flow applied to the pins (run 51012864700)

- `resolved.sdc` (the same file in each corner directory of
  `58-openroad-stapostpnr/`): line 9 clock 16.667 ns, line 11 uncertainty
  0.25 ns, lines 13-30 `set_input_delay 3.3334 -clock clk -add_delay` on
  `ena`, `rst_n`, every `ui_in` and `uio_in`, lines 31-54 `set_output_delay
  3.3334` on every `uio_oe`, `uio_out`, `uo_out`, lines 58-81 a 6 fF load on
  each output, lines 101-102 derates 0.95 / 1.05. No `set_false_path`,
  `set_max_delay` or `set_min_delay` anywhere (0 matches).
- `resolved.json`: `IO_DELAY_CONSTRAINT` 20 (percent of the period, line 72),
  `PNR_SDC_FILE` and `SIGNOFF_SDC_FILE` null (lines 369-370), so the SDC is
  LibreLane's `base.sdc` (`FALLBACK_SDC`, line 200). `src/config.json` names
  no SDC.
- So a combinational pad-to-pad path needs no exception: the tool times it as
  3.33 ns (outside, before the pin) + the path + 3.33 ns (outside, after the
  pin) within 16.667 - 0.25 ns. Hold is met by construction (arrival at least
  3.33 ns after the edge against a requirement 3.08 ns before it), so the
  flow adds no hold buffers to it. The frozen chip has no such path: the
  block `.lib` the run wrote has only arcs against `clk` on its pins (17
  setup, 17 hold, 24 clock-to-output), and the 1,000 paths of `max.rpt` end
  at flops (995) or the tile 0 SRAM (5).
- The precheck's nine checks (FACTS T6) are layout checks; none is about
  timing.
- Not verified: that Tiny Tapeout's own top-level timing accepts a
  combinational path through a project. **Unverified (from memory, no FACTS
  row):** purely combinational projects are common on Tiny Tapeout shuttles.
  This wants a FACTS row from the Tiny Tapeout documentation before it is
  built.

#### Spec note

- **Control.** Bit 4 of a PASS byte (0x74; stored today, unused, 18.2):
  `direct`. With `en` = 1, the pin not shared, `direct` = 1 and `src` in 8-15
  (a `ui` pad), the output is `pad[src] XOR b` instead of `xs[src] XOR b`:
  the level on the source pad now, not two cycles ago. With `direct` = 1 and
  `src` in 0-7 (a `uio` pad) the synchronised path is used, as if `direct`
  were 0. Reset value 0, so a host that never sets the bit sees keyer-s5
  (proven: `equiv_off.sh 1`). No new register, no new flop.
- **Why `ui` sources only.** `ui` pads are inputs, so no setting of PASS can
  close a combinational loop on the chip. With `uio` sources a pad passed
  directly to itself, or two pads passed to each other, is a loop through the
  pad cells; with XOR set it is a ring oscillator. Today the same setting is
  harmless (two flops in the loop). The build with all 16 sources is sized
  above for completeness and is not recommended. LOOP (18.3) is unaffected:
  a looped tile input follows the direct `uo` pin (the bench checks it) and
  goes into the tile's own two-flop synchroniser (`keyer_pins.v`), and a PASS
  source is always a pad, never a looped value.
- **Asynchronous by design.** The output moves when the pad moves, at any
  time in the clock period, and at any clock frequency including a stopped
  clock once PASS is written. Pulses shorter than a clock, which the
  synchroniser drops or stretches today, pass as they are. Nothing samples
  the direct path, so it has no metastability; the synchronisers still sample
  the same pads for firmware (`level`, edges, capture), unchanged.
- **XOR and the flip unit (3c).** `b` (the owner's output bit) and 3c's `hf`
  are clocked; the data no longer is. A flip still works, and there is no
  metastability in an XOR, but its edges sit on the clock grid while the data
  edges do not, so each end of a flip window can leave a sliver up to one
  clock wide (16.7 ns), and the unit sees an edge two cycles after it has
  left the direct output. A flip aligned to a bit therefore needs the
  synchronised path (`direct` = 0); on a direct pin an XOR is good for
  inverting a line for whole bits or for good.
- **Changing PASS while the source moves.** The PASS byte is a register, so
  the select changes at a clock edge; switching a pin between the owner's
  value, the synchronised copy and the direct copy can make one extra edge
  when the three differ (the two copies differ for up to two cycles after
  every source edge). Rule for firmware and host: write PASS while the source
  is idle. The same holds today for `en` and `src`.
- **What it buys.** (a) Latency 12-13 ns instead of 30-47 ns on the board
  (C24's estimate included), and no 16.7 ns sampling jitter. At 12 Mb/s
  (83.3 ns a bit) that jitter is 20% of a bit on every edge today. (b)
  Signals faster than the sampling allows: a 25 MHz clock comes out today
  with half-periods of 16.7 or 33.3 ns, and anything above 30 MHz aliases;
  the direct path passes both up to the pads' limit, which Tiny Tapeout
  estimates at about 66 MHz (FACTS T4, C24). (c) What it does not buy: `uio`
  sources, so bidirectional lines (I2C SDA) stay on the synchronised path.

#### RTL sketch

`rtl/keyer_xbar.v` (written by `mk_rtl.py` from `git show
keyer-s5:src/keyer_xbar.v`; the whole change is 2 parameters and 4 lines per
output loop):

```verilog
wire dsel = pb[4] & DIRECT_MASK[p] & ((DIRECT_SRC == 16) | pb[3]);
wire dv   = (DIRECT_SRC == 16) ? pads[pb[3:0]] : ui_in[pb[2:0]];
wire sv   = dsel ? dv : xs[pb[3:0]];            // direct or two flops late
assign uio_out[p] = thru ? sv ^ b : ~multi & |(o & out);
```

`DIRECT_MASK` picks the outputs that get the bypass (the area table's three
rows), `DIRECT_SRC` the sources. `rtl/p3_xbar_wrap.v` is the harness of the
equivalence check; `tb_direct.v` drives the sketch and keyer-s5's crossbar
with the same random stimulus, moves the pads twice inside each clock period
and checks every output 0.1 ns later.

#### Cost to verify

| Item | Work | Size |
|---|---|---|
| Spec | SEMANTICS 18.2 (bit 4, `ui` sources only, the asynchronous statement; its sentence "two cycles of latency, no more and no less" becomes conditional), 18.4 second bullet (`xs[src] XOR b` gains the direct case), a DECISIONS entry, `docs/info.md`, host tool flag | half a day |
| Model | `tools/keyersim.py` is cycle-based: a direct pin is `pad(c)` instead of `pad(c - 2)` when pads move on clock edges, which is all lockstep can see | small; by the model's own subagent (CLAUDE.md independence rule) |
| Formal | `formal/xbar.sby` (tasks N = 2, 3, 8): one more case in the reference of `xbar_props.sv`; the keyer-s0 equality (18.4 first bullet) holds as is, since `en` = 0 there; plus `equiv_off.sh` as a regression that bit 4 = 0 is keyer-s5 | hours; the proofs run in seconds to minutes |
| Simulation | `test_xbar2.py` (latency 2 for every pin pair) gains latency 0 for direct pairs; a bench that moves pads between clock edges (`tb_direct.v` here is the start), since cocotb lockstep samples on the clock | a day |
| Gate level | `gl_test` as today (functional). A pad-to-pad delay is not visible there; it comes from the layout run's STA | none new |
| Timing sign-off | Read the pad-to-pad paths in the new run's `max.rpt` / block `.lib` (they will be the first combinational arcs on the pins) and record min/typ/max in `docs/AREA.md`; a small script in a new workflow file, not an edit of the template's jobs | hours |
| Layout | one `gds` run (about 4 hours on GitHub), precheck 9/9 | one run |

**What would have to be decided.**

1. Whether to constrain the path. Without a `set_max_delay` the delay is
   whatever the placer leaves (it has about 4 ns of slack to spend); the
   estimate above assumes it spends none beyond today's nets. A bound needs a
   project SDC (`PNR_SDC_FILE`, `SIGNOFF_SDC_FILE`), which is an edit of
   `src/config.json` that CLAUDE.md forbids (only `CLOCK_PERIOD` and
   `PL_TARGET_DENSITY_PCT` may change). Recommendation: do not; take the
   base SDC, measure the result, document the measured delay.
2. Whether "every output changes on a clock edge" may stop being true of the
   chip. Every proof, the model and the lockstep tests rest on it today; the
   direct path is the one exception and is off at reset.
3. How many outputs. Two (`uo[2]`, `uo[3]`: one differential pair or clock +
   data) cost 240 um^2; all 14 cost 1,790 um^2. At 75.9% utilisation the
   small build is the one to ask for.

**Caveats.** No layout was run: the delay is an estimate from the frozen
run's SDF (extracted wires, three corners) with a 2:1 mux added, scaled 0.40 /
0.62 / 1.00 across corners as the measured paths scale. The 10 ns outside the
block is Tiny Tapeout's estimate, one figure, no corners. The pad-side duty
cycle distortion (rise against fall) was not separated; `sdf_trace.py` takes
the slower edge for "max" and the faster for "min". The formal proof of the
direct path itself (as opposed to its absence when off) was not written; the
bench stands in for it here.
