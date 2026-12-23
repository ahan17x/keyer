## 1. Area and timing in the RTL

Everything below is measured on `src/` at tag `keyer-s5` (ff7279b; the files
in the layout run's `GDS_logs/src/` are byte-identical to it) and on the
artifacts of layout run 51012864700. Nothing under `src/` was changed: every
idea lives in `review/p1/rtl/<idea>/` as a copy of the frozen module.

Set-up for every command in this section (from the repository root):

```sh
export LIB=<ihp-pdk>/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
export RUN=<directory holding run 51012864700>      # python3 scripts/gds_report.py 51012864700 --dir "$RUN"
export P1TMP=/tmp/p1                                 # scratch; results quoted below are files in it
# optional: export LOCK=<dir>   one yosys at a time on a shared machine (mkdir mutex)
```

Tools: Yosys 0.71, ABC as built into it, Python 3.9. A whole-chip synthesis
takes 7 s, a module equivalence proof 1 to 10 s.

### 1.1 Baseline

`synth/run_sram.ys` is stale for this chip: it reads only the 512 x 16 macro
and eleven source files (no `keyer_s0_*`) and elaborates the top with its
RTL defaults (`NCORES = 2`, `MEM512 = 8'hFF`: two 512-word tiles). The chip is
`NCORES = 3`, `MEM512 = 1` (`src/config.json` `SYNTH_PARAMETERS`): tile 0 is
`keyer_tile`, tiles 1 and 2 are `keyer_s0_tile`, 19 source files
(`info.yaml`). `docs/AREA.md`'s synthesis table stops on 2026-10-03 (single
tile, 8,182 cells, 1,470 flops, 141,004 um^2; `keyer_core` alone 55,576); it
has no Yosys row for any three-tile tree, so there is no repository number
to compare the baseline with. One tile of today's chip is 154,6xx to 164,738
um^2 and `keyer_core` alone 58,321 (1.2). `review/p1/synth_chip.sh`
is `run_sram.ys`'s recipe, verbatim, with the right file list and parameters
and both macros black-boxed.

```sh
review/p1/synth_chip.sh flat      # proc; flatten; opt -full; memory -nomap; opt; memory_map; opt -full; techmap; opt -fast; dfflibmap; abc -liberty
review/p1/synth_chip.sh synth     # the same mapping after yosys' `synth -flatten` (second opinion)
python3 review/p1/layout_synth.py $P1TMP/chip_flat.json
```

| Netlist | Std cells | Flops | Area (um^2) |
|---|---|---|---|
| Local, `run_sram.ys` recipe, flat (**the baseline of this section**) | 30,023 | 4,946 | **497,326** |
| Local, `synth -flatten` front end, same mapping | 30,066 | 4,952 | 496,114 |
| Layout run, step 06 synthesis, logic and flops only | 32,270 | 4,952 | 526,827 |
| Layout run, step 06 synthesis, as reported (`stat.rpt`) | 49,987 | 4,952 | 677,119 |
| Layout run, final (`metrics.csv`) | 56,862 | 4,952 | 815,458 |

The layout flow's own synthesis adds to the logic 12,575 buffers (112,974
um^2; ABC `buffer -c -N 10` of its `DELAY_4` script) and 5,142 tie cells
(37,319 um^2); the resizer later removes all but 7 of those buffers and puts
in its own (1.2). Its logic is 11% larger than the local one (284,234 against
255,027 um^2) because it maps for delay. The flop lists agree by name except
for two synthesis artefacts: the local flat recipe keeps `tx_state` binary
(2 flops per serializer) where the layout flow's `fsm` pass makes it one-hot
(4), which is the whole difference of 6; and **both** carry 48 flops that are
not in the RTL, a copy of the low four bits of every FIFO's read pointer
made by Yosys' `memory_dff` (anonymous `_00000_` to `_00047_` in the layout
netlist; idea 1 below removes them).

### 1.2 Area by module

Two views. Kept hierarchy (`synth_chip.sh hier`, every module mapped alone)
sums to 512,268 um^2 and 5,106 flops, 3.0% over the flat total: flattening
merges 160 flops that have the same D input in several modules (below), and
1.4% is logic simplified across module boundaries. The table therefore uses
the flat netlist, attributed cell by cell, which sums to the flat total
exactly: a flop belongs to the register that owns its Q net; a combinational
cell belongs to the instance whose flops it feeds, and the 3.4% that feed
several instances are charged to the instance holding most of their source
flops.

```sh
review/p1/synth_chip.sh hier
python3 review/p1/flopdiff.py $P1TMP/chip_flat.json $P1TMP/chip_hier.json   # the 160 merged flops; writes chip_flat.flops
python3 review/p1/attrib.py $P1TMP/chip_flat.json                            # every table of 1.2 and 1.3
```

| Module (instances) | Flops | Flop area | Logic | Total (um^2) | Share | Alone, kept hierarchy (um^2 each) |
|---|---|---|---|---|---|---|
| `u_core` (3) | 1,402 | 68,682 | 108,101 | 176,783 | 35.5% | 58,321 (`keyer_core`), 56,800 (`keyer_s0_core`) |
| FIFOs (12: 4 per tile) | 1,704 | 83,477 | 35,270 | 118,747 | 23.9% | 11,643 |
| `u_cr` capture/replay (3) | 618 | 30,275 | 23,860 | 54,136 | 10.9% | 19,662 / 18,728 |
| `u_host` (3) | 369 | 18,077 | 28,564 | 46,641 | 9.4% | 12,884 / 12,210 |
| `u_ser` (3) | 392 | 19,204 | 27,391 | 46,595 | 9.4% | 16,705 / 15,162 |
| `u_pins` (3) | 211 | 10,337 | 14,348 | 24,685 | 5.0% | 10,079 / 9,766 |
| `u_front` (1) | 235 | 11,512 | 8,237 | 19,750 | 4.0% | 19,810 |
| `u_imem` glue: address and data muxes in front of the SRAMs (3) | 0 | 0 | 6,198 | 6,198 | 1.2% | (in `keyer_tile`: 898 / 693) |
| pad outputs, `u_xbar`, tile glue | 15 | 735 | 3,056 | 3,791 | 0.8% | 7,458 (`keyer_xbar`) |
| **Total** | **4,946** | **242,299** | **255,027** | **497,326** | | 512,268 |

Tile 0 (512 words) is 164,738 um^2 and each keyer-s0 tile 154,6xx (6% less);
the three tiles are 95% of the total. The host's logic includes the 16:1 read
muxes of the two outbox FIFOs (they feed `tx_shift`), and the crossbar's
pad muxes are counted under "pad outputs".

The 160 flops merged by flattening are the same pad synchronised several
times: every tile's `u_pins` samples the same `uio_in` and (except CS_n) the
same `ui_in` through `sync1`, `sync2`, `lvl_d1`, `lvl_d2`, the crossbar's
`xs1`/`xs` sample them again, and four SPI slaves (three hosts and the front
end) each synchronise SCK and MOSI. Synthesis already shares them (the
layout has them once too), so there is nothing left to save there; the cost
is that one flop then feeds three tiles across the die.

**The layout netlist** (`final/nl`, fill excluded) by what each cell is for:

```sh
python3 review/p1/layout_cells.py
python3 review/p1/layout_hold.py
```

| Class (instance-name prefix) | Cells | Area (um^2) | Share of 815,458 |
|---|---|---|---|
| logic from synthesis (`_N_`) | 27,318 | 289,921 | 35.6% |
| flops | 4,952 | 242,593 | 29.7% |
| **hold-repair cells** (`hold*`, 6,075 of them `dlygate4sd3_1`) | 6,120 | 99,533 | **12.2%** |
| repair buffers `place*` (setup repair after placement and CTS) | 6,861 | 65,318 | 8.0% |
| repair buffers `wire*` (long-wire repair, `DESIGN_REPAIR_MAX_WIRE_LENGTH` 150) | 4,212 | 44,567 | 5.5% |
| **tie cells** (5,006 `tiehi`, 136 `tielo`) | 5,142 | 37,319 | **4.6%** |
| clock tree (`clkbuf*`, `clkload*`, `delaybuf*`) | 803 | 21,729 | 2.7% |
| repair buffers `rebuffer*`, `max_length*`, `fanout*`, `max_cap*`, `input*` | 1,441 | 14,343 | 1.8% |
| buffers left from synthesis, antenna diodes | 13 | 84 | 0.0% |
| **Total** (the 18,634 "timing-repair buffers" are the hold and repair rows: 223,759 um^2, 27.4%) | 56,862 | 815,403 | |

Where the 18,634 went:

- **6,120 hold cells.** 4,684 of them (76,488 um^2, 9.4% of the standard-cell
  area) sit directly behind a flop output on that flop's own feedback path
  (Q, enable mux, back to D): all 1,536 FIFO storage bits, all 768
  register-file bits, 111 of the 112 PASS bits, the timers, `crc_m`. On such a
  path the launching and the capturing clock pin are the same pin. At the
  fast corner the path is 0.16 ns long (clock-to-Q 0.11 ns and two gates);
  the check asks for 0.23 ns (0.25 ns of clock uncertainty, the common clock
  path credited in full, flop hold time -0.02 ns), so each fails by about
  0.07 ns before any repair margin is added (the 582 such paths in
  `min.rpt`, with the hold cell's delay taken out: median -0.059 ns, worst
  -0.073 ns)
  and gets one 16.3 um^2 delay cell (`RSZ-0046 Found 4911 endpoints with
  hold violations`, `RSZ-0032 Inserted 6097 hold buffers`, step 38). This
  is a flow setting, not RTL: `resolved.sdc` has `set_clock_uncertainty
  0.2500 clk` (`CLOCK_UNCERTAINTY_CONSTRAINT` 0.25 in the run's
  `resolved.json`; `src/config.json` does not set it), applied to hold as to
  setup. D-082
  weighed and kept the 0.1 ns hold *margin* and D-083 froze it; these cells
  would be there at a margin of zero. With no hold uncertainty the same
  paths would pass the 0.1 ns margin with 0.08 ns to spare.
- **5,006 `tiehi`.** The library's only flops have an asynchronous reset pin
  (`dfrbpq_1`); the RTL resets synchronously (CLAUDE.md), so every flop's
  `RESET_B` is tied high through its own tie cell (`RSZ-0042 Inserted 5006
  tie sg13cmos5l_tiehi instances`, step 33) and the reset is a gate in front
  of D.
- **12,514 setup, slew and wire buffers** (124,228 um^2). The two timing
  repairs run with a 5 ns setup margin (kept by D-082): they see 1,116 and 1,310
  violating endpoints at a period where sign-off has none, and both end with
  `RSZ-0062 Unable to repair all setup violations`.

A stored bit that is written under an enable (FIFO, register file, timers,
configuration) therefore costs, in this layout, flop 49.0 + tie 7.3 + hold
cell 16.3 + enable mux about 18 = about 90 um^2, of which the flop is 54%.

### 1.3 The ten largest contributors

From the flat baseline (`attrib.py`, table "designer-level groups"; the
groups partition the 497,326 um^2). "Logic" is what feeds only that group.

| # | What | Flops | Area (um^2) | Share |
|---|---|---|---|---|
| 1 | FIFO storage: 12 FIFOs x 16 bytes, the flops and their write-enable muxes | 1,536 | 104,303 | 21.0% |
| 2 | Register files: 3 tiles x 2 threads x 8 x 16 bits, flops and write enables | 768 | 52,139 | 10.5% |
| 3 | Core execute datapath: register read (AND-OR over threads, two 8:1 muxes), ALU adders, result mux, flag logic | 0 | 50,630 | 10.2% |
| 4 | Timers: `period`, `prescale`, `now`, `deadline`, 64 bits per thread | 384 | 34,300 | 6.9% |
| 5 | Capture/replay configuration, counters and control (`cap_*`, `rep_*`) | 426 | 34,177 | 6.9% |
| 6 | Host SPI: receive shifter, write decode, IMEM port registers (`imem_rd_q`, `imem_addr_q`, `wdata_q`, `irq_en`) | 342 | 26,095 | 5.2% |
| 7 | Serializer other than its receive bit timer and CRC registers (see below the table): shifters, state, flags | 231 | 21,196 | 4.3% |
| 8 | Host SPI read-back: the register read mux in front of `tx_shift`, including both outbox FIFOs' 16:1 read muxes | 27 | 19,418 | 3.9% |
| 9 | PC, LR, the three branch-target adders and the fetch-address mux | 100 | 19,317 | 3.9% |
| 10 | Logic between modules (instruction decode into pins, FIFOs, serializer; data buses) | 0 | 16,968 | 3.4% |

Next: core flags, DELAY, `cyc`, run state (15,646); capture/replay queue and
prefetch `q0 q1 pf0 pf1` (15,596); front-end PASS/OWN/LOOP/SEL registers
(14,129); pin drive registers and command decode (13,543); FIFO pointers and
the 48 read-pointer copies (11,523); serializer receive bit timer `rx_cnt`
with its reload values (11,441, of which the 48 flops are 2,351);
serializer CRC registers (11,089).

### 1.4 The ten worst timing paths of run 51012864700

```sh
python3 review/p1/layout_paths.py max nom_slow_1p08V_125C 10   # setup, slow corner
python3 review/p1/layout_paths.py min nom_fast_1p32V_m40C 6    # hold, fast corner
```

`58-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt` holds the 1,000 worst
setup paths (slack +2.079 to +4.336 ns at 16.667 ns; minimum period 14.59 ns,
68.5 MHz). **All 1,000 start at an SRAM's `A_DOUT`**: the instruction word.
The macro's clock-to-output is 6.66 ns at the slow corner for the 512 x 16
(tile 0) and 5.2 to 5.35 ns for the 256 x 16, 40% and 32% of the period,
before any logic. 673 of the 1,000 end in the register files, and tile 0
(the slower macro) holds the worst of every group. Ten distinct paths,
duplicates over tiles and bits folded, worst of each:

| # | Slack (ns) | Start | End (paths in the 1,000; tiles) | Logic cells, delay | Added buffers, delay | What it is in the RTL |
|---|---|---|---|---|---|---|
| 1 | +2.079 | tile 0 SRAM `A_DOUT[11]` | `u_core.regs[*][15]` (673; 256 / 192 / 225) | 12, 2.39 ns | 25, 4.93 ns | register select `ir[11:9]` -> `A` read (4 gates) -> 10 buffers -> result bit 15 (6 gates) -> 6 buffers -> the D mux of every register: few gates, two crossings of the register file |
| 2 | +2.467 | SRAM `A_DOUT[7]` | `u_core.fz` (6) | 17, 4.34 ns | 12, 2.58 ns | operand (`B` read or immediate) -> adder carry chain -> `wr_val == 0` -> Z flag |
| 3 | +2.508 | SRAM `A_DOUT[7]` | `u_core.fc` (6) | 17, 3.50 ns | 20, 3.39 ns | same adder, carry out and the wait-form `c_val` mux -> C flag |
| 4 | +2.576 | SRAM `A_DOUT[11]` | `u_core.pc[0]` (21) | 17, 3.59 ns | 20, 3.39 ns | `A` read -> `a_dec` -> DJNZ's `wr_val != 0` -> `pc_next` mux (read off the gate sequence: its first six gates are path 7's) |
| 5 | +2.625 | SRAM `A_DOUT[11]` | `u_core.pc[1]` (22) | 17, 3.96 ns | 18, 2.98 ns | as 4, thread 1 |
| 6 | +2.666 | SRAM `A_DOUT[3]` | `u_core.deadline` (96) | 13, 3.17 ns | 18, 3.55 ns | pin index `ir[4:0]` -> level mux (two `mux4` levels) -> wait base -> `done` -> `c_tm & dl_we`. Structural only: a pin wait never writes DEADLINE (`dl_we` is WAITD / SETD) |
| 7 | +3.257 | SRAM `A_DOUT[11]` | `u_core.prescale` (22, tile 0) | 10, 1.96 ns | 32, 4.35 ns | SETT: `A` read -> `a_dec` -> prescale load |
| 8 | +3.314 | SRAM `A_DOUT[3]` | `u_core.delay` (30) | 12, 2.58 ns | 18, 3.50 ns | as 6 into the DELAY counter's clear on `done` |
| 9 | +3.371 | SRAM `A_DOUT[11]` | `u_cr.cap_n`, `q0`, `q1`, `cap_done`, `q_count` (44, tile 0) | 11-12, 2.0-2.2 ns | 24-26, 3.9-4.2 ns | CAPC decode -> `core_ctrl_we` -> `arm` -> capture counters and queue |
| 10 | +3.510 | SRAM `A_DOUT[3]` | `u_core.blocked` (4) | 11, 2.42 ns | 18, 3.49 ns | wait condition -> `~done` |

After them: `ir` into the pin drive registers `uio_oe` / `uio_out` (+3.70,
23 paths), into the SRAM address (the next fetch: +3.88, 5), into FIFO storage
(+4.14, 18). No path that starts at a flop is among the 1,000. On the worst
path the logic is 2.4 ns and the added buffers 4.9 ns: the limit is the
macro's access time plus distance (the register file and the FIFOs are
spread over each tile), not logic depth.

Hold, fast corner (`min.rpt`, 1,000 paths, +0.053 to +0.188 ns, all met):
the worst are in tile 0's replay prefetch (`pf_count` -> `pf0`, +0.053),
`q_count` -> itself, `rx_sh` -> `rx_hold`; 613 of the 1,000 are a flop's
path to itself and 582 of those pass through a hold cell (mean 0.24 ns).

The 5 ns of `PL_RESIZER_SETUP_SLACK_MARGIN` / `GRT_RESIZER_SETUP_SLACK_MARGIN`
(kept by D-082, "the placement estimates run 2.4 to 4.6 ns optimistic", and
frozen by D-083 item 2) is why the repair steps report over a
thousand violating endpoints on a design that signs off with +2.08 ns: they
are asked for 16.667 - 5 = 11.7 ns on estimated parasitics. The margin buys
the +2.08 ns and costs the `place*` / `rebuffer*` buffers and the upsizing
(1,567 and 1,656 instances resized up in steps 38 and 45).

**Pre-layout estimate, for the ideas below.** `review/p1/timing.sh` maps the
flat chip as the baseline does and finishes as the layout flow's ABC script
does (`buffer -c -N 10; upsize; dnsize; stime -p`). It finds the same
critical path as the layout, tile 0's `ir[11]` to `regs[*][15]`: 4.28 ns
(typ), 6.69 ns (slow), 47 gates of which 23 buffers. The layout's figure for
that path's logic and buffers is 7.31 ns (slow), so the estimate is 0.91 of
sign-off for this path; no wires, no clock-to-output, no setup. The mapping
is area-oriented, so the number moves by up to 2% (0.13 ns) between netlists
that differ only in a module off the path (1.5): it can show a large
change, not a small one.

```sh
review/p1/timing.sh            # typ and slow; prints start, end, gates
```

### 1.5 Ideas: smaller or faster with the same behaviour

Method, the same for every idea (`review/p1/idea.sh`):

- the change is a copy of the frozen module in `review/p1/rtl/<idea>/`,
  generated from `git show keyer-s5:src/...` by exact textual replacement
  (`review/p1/mkideas.py`; `diff` against the frozen file shows the idea);
- **proof**: `review/p1/equiv.sh`, the method of `formal/equiv_core.sh`: both
  modules through `read_verilog -mem2reg; proc`, every flop matched by name
  (the flop lists must be identical), `equiv_make`, `equiv_simple -seq 2`,
  `equiv_induct -seq 2`, `equiv_status -assert`: every output and every
  flop's next value equal for all inputs and all states. Self-test: a
  frozen FIFO against itself is EQUIVALENT (153 of 153 points), against a
  copy with `do_pop = pop` NOT PROVEN (148 of 153);
- **area**, the whole chip three ways, because the answer depends on the
  mapping: (A) the baseline recipe; (B) the same mapping after Yosys'
  `synth -flatten`; (C) the baseline front end mapped with the layout run's
  own ABC script (`06-yosys-synthesis/DELAY_4.abc`, delay-oriented, with its
  buffering; the frozen chip gives 639,807 um^2, where the layout run's own
  step 06 has 639,800 without its tie cells). Also each changed module
  mapped alone (`review/p1/idea_mod.sh`);
- **worst path**: `review/p1/timing.sh` before and after, with mapping A and
  with mapping C (`MAP=layout`), slow corner.

```sh
python3 review/p1/mkideas.py                      # regenerate rtl/<idea>/ (no change expected)
review/p1/equiv.sh review/p1/rtl/selftest_same keyer_fifo; review/p1/equiv.sh review/p1/rtl/selftest_broken keyer_fifo
for i in fifo_mem2reg fifo_muxtree alu_share zdet_share pcrel_share ser_reload core_share best all; do
  review/p1/idea.sh $i; review/p1/idea_mod.sh $i                      # proofs; area A, B; longest path, mapping A
  O=$P1TMP/ovm_$i; MAP=layout review/p1/timing.sh $O tt_um_ahan17x_keyer $P1TMP/tml_$i   # longest path, mapping C
  python3 review/p1/statsplit.py $P1TMP/tml_$i.typ.stat                # area C: flops, logic, buffers
done
MAP=layout review/p1/timing.sh "$P1TMP/frozen/src" tt_um_ahan17x_keyer $P1TMP/tml_frozen
```

**Resolution.** ABC is deterministic, but a change in one module perturbs
its choices everywhere in a flat netlist. With mappings A and B,
`ser_reload` (one module, -348 um^2 when that module is mapped alone) shows
+186 and -635 on the chip: differences under about 500 um^2 mean nothing.
With mapping C the scatter is about 4,000 um^2: `zdet_share` alone shows
+4,185, yet adding it to `alu_share` and `pcrel_share` (`core_share`) gives
1,039 less than `alu_share` alone. The longest path moves by up to 0.13 ns
(A) and 0.62 ns (C) for a change that is off it (the FIFO ideas). Only what
agrees across A, B and C is counted in 1.6.

All six ideas and the three combinations are **proven equivalent** to the
frozen modules (points proven of points: each FIFO 153 of 153, `keyer_core`
605 of 605, `keyer_s0_core` 597 of 597, `keyer_ser` 187 of 187, for every
row below).

| # | Idea (modules) | Changed module alone (um^2) | Chip, A: baseline recipe (of 497,326) | Chip, B: `synth` front end (of 496,114) | Chip, C: layout run's mapping (of 639,807) | Longest path, slow, A (frozen 6.69 ns) / C (frozen 5.23 ns) |
|---|---|---|---|---|---|---|
| 1 | `alu_share` (both cores): one 17-bit adder for ADD SUB CMP ADC SBC INC ADDI CMPI | `keyer_core` 58,321 -> 55,509 (-4.8%); `keyer_s0_core` 56,800 -> 55,062 (-3.1%) | **-5,578 (-1.12%)** | -7,901 (-1.59%) | -10,294 (-1.61%) | 6.95 / 5.88 ns |
| 2 | `zdet_share` (both cores): the Z flag as one `wr_val == 0` after the result mux, instead of one comparison per instruction arm | -200; +61 | +268: nothing alone | +71 | +4,185 (scatter) | 6.85 / 5.33 ns |
| 3 | `pcrel_share` (both cores): one PC-relative adder with the offset muxed, instead of three | -647; +415 | -361 (-0.07%): below resolution | -596 | not run | 6.74 ns / not run |
| | **`core_share` = 1 + 2 + 3** | `keyer_core` -3,818 (-6.5%); `keyer_s0_core` -3,078 (-5.4%) | **-9,858 (-1.98%)**, 30,023 -> 29,060 cells | **-10,484 (-2.11%)** | **-11,333 (-1.77%)** | 7.25 / 5.32 ns, both ending at `fz` |
| 4 | `fifo_mem2reg` (`keyer_fifo`, `keyer_s0_fifo`): `(* mem2reg *)` on the storage array, which removes Yosys' copy of the read pointer (48 flops) | 11,643 -> 10,962 (-5.8%), 142 -> 138 flops; x 12 | **-8,469 (-1.70%)**, -48 flops | -9,352 (-1.88%), -48 flops | **+4,380 (+0.68%)**: -48 flops, but +4,179 of logic and +2,673 of buffers | 6.82 / 5.85 ns |
| 5 | `fifo_muxtree`: as 4, with the read written as a binary mux tree | 11,643 -> 11,390 (-2.2%) | -2,122 (-0.43%) | -3,720 (-0.75%) | +772 (+0.12%) | 6.74 / 5.80 ns |
| 6 | `ser_reload` (`keyer_ser` only): the mode-2 bit-timer reload `T + (T >> 1) - 2 + T[0]` as one addition from `T - 1` | 16,706 -> 16,357 (-2.1%) | +186: below resolution | -635 | not run | 6.71 ns / not run |
| | `best` = 1 + 3 + 4 + 6 | | -16,055 (-3.23%), -48 flops | -17,184 (-3.46%) | -4,552 (-0.71%) | 6.59 / 5.58 ns |
| | `all` = 1 + 2 + 3 + 4 + 6 | core -3,898 (-6.7%), s0 core -3,078 (-5.4%) | -18,508 (-3.72%) | -20,416 (-4.12%) | -13,477 (-2.11%) | 6.98 / 5.47 ns, ending at `fz` |

What the two that matter are:

- **One adder (1, with 2 and 3).** The frozen execute stage writes `+` and
  `-` per instruction arm; all three recipes build several 16-bit adders and
  mux their results. The copy decodes the operand, its inversion and the
  carry-in first and adds once (NEG becomes `~a_dec`); flags come from the
  same 17-bit sum. The zero detect (2) is worth nothing alone and about
  1,000 to 4,000 um^2 once the adder is shared; it also puts the result mux
  in front of the Z flag. **About 10,000 um^2 in every recipe (2.0% of the
  baseline).** Cost: the path into `regs` and the flags (layout paths 1 to
  3) passes one more mux level. Mapping A gives +0.26 ns (`alu_share`) to
  +0.56 ns (`core_share`) at the slow corner, against a scatter of 0.13;
  mapping C +0.09 to +0.65 ns, inside its scatter. With the zero detect
  shared the longest path ends at `fz`. The layout has +2.08 ns (`regs`)
  and +2.47 ns (`fz`) there.
- **The FIFO read-pointer copy (4).** `keyer_fifo.v` reads
  `mem[rd_ptr[3:0]]` combinationally. Yosys infers a memory, turns the read
  into a registered read port (`memory_dff`) and so keeps a second 4-bit
  register with the value of `rd_ptr[3:0]` in each of the 12 FIFOs. The
  layout has all 48 (`python3 review/p1/layout_anon.py`: the 48 unnamed
  flops are each driven from one FIFO's pointers and feed `u_core.regs` or
  `u_host.tx_shift`). The attribute (already on the core's `regs`, `pc`,
  timers) makes the array plain registers and the copy goes: 2,351 um^2 of
  flops for certain, and their 48 tie cells in a layout. The RTL is
  otherwise unchanged, so the proof (which reads both sides with
  `-mem2reg`) only shows that the attribute is the one difference. But the
  inferred memory's read is a `mux4` tree (830 `mux4_1` in the frozen chip
  under mapping C, 341 with the attribute) and the attribute's read is a
  decoded AND-OR: smaller under the area-oriented mappings (-8,469,
  -9,352), larger under the layout run's (+4,380, at a scatter of about
  4,000). Writing the tree by hand (5) gives -2,122, -3,720, +772. **This
  one cannot be counted from here: its sign depends on the mapping script.**
  It is a one-line change that a single run of the layout flow's synthesis
  step would settle.

Tried, rejected, or not behaviour-preserving (none of these is in the totals):

| Candidate | Result | Why |
|---|---|---|
| Share the duplicated pad synchronisers across tiles (`sync1`, `sync2`, `lvl_d1`, `lvl_d2`, `xs1`, `xs`, `sck_s`, `mosi_s`) | 0 | synthesis already merges them: 160 flops, in the layout too (1.2) |
| `pcrel_share`, `ser_reload` (3 and 6 above) | proven; -361 / +186 um^2 (A) | below what the chip-level measurement resolves; -647 / +415 and -348 with the module mapped alone |
| One `cyc` counter for the three tiles instead of one per core (all are reset by `rst_n` only and count every cycle) | not done; at most 2,220 um^2 (0.45%: two cores' 15 flops and incrementer, `attrib.py`) | needs a port through five modules and a chip-level proof whose flops do not match by name; not attempted in the time |
| Keep `tx_state` binary in the layout flow (its `fsm` pass recodes it one-hot: +2 flops per serializer) | about 300 um^2 | a synthesis attribute, below resolution |
| Reset through the flops' `RESET_B` pin instead of a gate in front of D | **not behaviour-preserving** (asynchronous assertion; CLAUDE.md requires synchronous reset). Measured cost of today's choice: 9,389 um^2 of reset gating in the Yosys netlist (1.9%: `review/p1/est_noreset.sh`, an upper bound) and 5,006 `tiehi` = 36,332 um^2 in the layout | changes when reset takes effect; would need the reset synchronised and a new reset argument for every module |
| Gated-clock write enables for the FIFO storage and the register files (one clock gate per byte / word instead of one mux per bit) | **not proven, not synthesised**; arithmetic from cell areas: 2,304 enable muxes x 18.1 = 41.8k um^2 out, 240 `lgcp_1` x 27.2 = 6.5k in; and those bits' 2,304 hold cells (37.6k um^2 in the layout) lose their cause | the equivalence method here cannot relate a gated clock to an enable; clock-tree and hold behaviour of 240 gated branches is unknown without a layout run |
| Hold cells on flop self-loops (76,488 um^2 in the layout, 1.2) | not RTL | a constraint question: 0.25 ns clock uncertainty applied to hold on paths whose launch and capture pin are the same. D-082 / D-083 fixed the hold margin, not this |
| Delay-select or faster read of the SRAM (the start of all ten paths) | none found | the macro's liberty has one clock-to-output arc, so STA shows no alternative; `A_DLY` is tied to 1 in `keyer_imem.v` and what it does to the real access time was not examined |
| Anything faster | none | no idea here shortens a listed path; see 1.6 |

### 1.6 What is recoverable

Proven equivalent **and** consistent across the three mappings: the shared
core datapath (`core_share`), **about 10,000 um^2 of Yosys area: 9,858
(2.0% of 497,326) with the repository's recipe, 10,484 with `synth`, 11,333
with the layout run's mapping.** Against the layout's 815,458 um^2 of
standard cells that is 1.2% to 1.4%. Proven, but with a sign that depends on
the mapping: the FIFO attribute, -8,469 to +4,380 um^2 around a certain 48
flops (2,351 um^2). With it and the two small ones the repository's recipe
says 16,055 to 18,508 um^2 (3.2% to 3.7%; 2.0% to 2.3% of the layout's
standard-cell area), the layout run's mapping 4,552 to 13,477. These are
synthesis figures; what a layout keeps of them only a layout run measures.

None of the ten timing paths gets shorter. The worst paths are an SRAM
access (5.2 to 6.7 ns) followed by 2 to 4 ns of logic and 3 to 5 ns of
buffers on wires. `core_share` adds a mux level to paths 1 to 3 (estimated
+0.3 to +0.6 ns of the +2.08 to +2.5 ns they have); the other ideas do not
touch a listed path's logic. The largest numbers in this section are not in
the RTL at all: 99,533 um^2 of hold cells and 37,319 um^2 of tie cells
(16.8% of the standard-cell area together) follow from the clock-uncertainty
constraint and from a library whose only flop has an asynchronous reset pin.
