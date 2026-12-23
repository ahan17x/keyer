# Independent review of Keyer at `keyer-s5`

Written 2026-12-23 by a fresh reviewer session on branch `review`. The chip
is frozen at tag `keyer-s5` (= `rtl-freeze` = ff7279b; `src/` identical to
gds run 51012864700's). This review changes nothing in it: it measures and
proposes. Every claim carries a command that reproduces it; the scripts and
scratch RTL are under `review/` (`review/README.md` says how to set `LIB`
and `RUN`). This file is generated: `python3 review/assemble.py` builds it
from `review/top.md` and the `SECTION.md` of each part.

## If there were one more layout run

D-101 says no new features, and nothing below argues with that: this is the
answer to "if". The frozen layout has 815,458 um^2 of standard cells at
75.9% utilisation and +2.079 ns of setup slack at the slow corner; area is
the binding constraint (D-083). Areas are Yosys figures by the repository's
recipe (frozen chip 497,326 um^2; the layout is 1.64 times that), share of
the 1,208,170 um^2 core in brackets. **No layout was run for any of this.**

In this order, stopping wherever the time runs out:

| # | Change | Area | Evidence | Risk |
|---|---|---|---|---|
| 1 | **Share the core datapath** in both cores: one ALU adder, one zero detect, one PC-relative adder. No spec, ISA or model change. | **-9,858 um^2** (-0.82%); -10,484 and -11,333 under two other mappings | proven equivalent to the frozen cores, 605 of 605 and 597 of 597 points (1.5) | one more mux level on worst paths 1 to 3: est. +0.3 to +0.6 ns of their +2.08 to +2.5 ns |
| 2 | **Tick-timed pin writes** `SETW CLRW WRCW OUTRW`, all three tiles, in bits of existing encodings that no program sets | +1,339 um^2 (+0.11%), 0 flops | `WAITD k` then a pin write is the commonest fusable pair in the firmware: 361 words in 71 of 129 programs, 195 of them in bit loops (2.1, 2.6); with the encodings unused the cores are proven unchanged (3e) | the pin strobe now waits for the `WAITD` compare: est. +2.5 to +3.0 ns slack |
| 3 | **Pin shifts** `SHLO SHRO SHLI SHRI`, with timed forms, on top of 2 | +866 um^2 more (+0.07%), 0 flops | 183 more words; a timed data bit goes from 3 slots to 1: 30 Mbit/s unrolled and 15 in a loop against 10 and 7.5 today (3e) | ten times item 2's gates; 30 of the 183 sites need the loop re-cut, not a textual swap |
| 4 | **Direct pass-through** on `uo[2]` and `uo[3]`: PASS bit 4 (stored, unused today) selects the raw `ui` pad | +240 um^2 (+0.02%), 0 flops | pad to pad 1.6 to 3.3 ns typ inside the block against 19.7 to 37.0 ns today, 16.7 ns of which is sampling jitter; the run's SDC already allows it, about +4.3 ns slack; proven equal to the frozen crossbar with the bit off, 80 of 80 (3d) | that Tiny Tapeout accepts a combinational path through a project is unverified: fetch it into FACTS first. Outputs no longer all change on a clock edge |
| 5 | **Hardware-timed flip** in the crossbar: after N edges on a pin, invert the passed pins for M clocks (8-bit N and M, one shot) | +3,125 um^2 (+0.26%), 27 flops | the flip lands 1 clock after the Nth edge on a one-clock grid; firmware manages e + 5 or e + 6 on a two-cycle grid (3c). No program in `fw/` asks for it: it is here because flips are the README's headline | bench only, no proof yet; about one session |

Items 1 to 5 together: **-4,288 um^2**, so the run needs no area found
elsewhere. Items 2 and 3 cost about 3 session-days and 16 CI hours to
verify under the merge rule (spec, `keyer_isa.py`, model, `keytiming.py`
anchors, lineage, mutation); no firmware has to be ported.

In the same commit, at no area: `info.yaml:6` still says "Two-thread
pin-oriented CPU" (frozen file), and `docs/info.md`, which becomes the
datasheet, claims CAN "error counters and bus-off" (`fw/can.s` lists both as
not implemented) and that pass-through inversion NACKs an I2C byte
(`docs/faults.md` says pass-through cannot sit in-line on I2C). Part 4 has
41 such findings; the README draft's "No CRC hardware" is also wrong (the
serializer has CRC-5, CRC-16 and CRC-32).

What I would leave out, and why:

- **The CRC unit (3a).** +11,333 um^2 (+0.94%) and it becomes the worst
  path: its own layout run closed at +1.24 ns against +2.08. The lint fix
  is done and proven (64 of 64), but the one port that exists saved 7
  firmware words; the ceiling is 359.
- **Clock recovery (3b).** There is no gap to close: the receivers re-time on
  every edge and take +200,000 / -250,000 ppm (10BASE-T) and +-68,000 ppm
  (low-speed USB, 15,000 asked). What is missing is a FACTS row for the
  802.3 receiver jitter figure, which costs no area.
- **512 words in tiles 1 and 2.** +17,183 um^2 of macro per tile, and the
  512-word macro's 6.66 ns clock-to-output (5.3 ns for the 256) starts every
  one of the 1,000 worst paths. Three programs are within 2% of 256 words
  (2.3); a program-memory read (`LDM`, 2.6, not sized) would help them more.
- **The FIFO `mem2reg` attribute.** Proven, removes 48 flops, but its sign
  depends on the mapping (-8,469 to +4,380 um^2). One run of the layout
  flow's synthesis step settles it; until then it is not counted.

The largest numbers found are not in the chip at all, and are a decision
for Ahan, not a change I would slip into the one run: **6,120 hold cells,
99,533 um^2 (12.2% of standard-cell area)**, 4,684 of them on a flop's own
enable loop, where launch and capture are the same clock pin; they exist
because the flow's 0.25 ns clock uncertainty is applied to hold. With
5,142 tie cells (37,319 um^2; 5,006 of them on flops' unused asynchronous
reset pins) that is 16.8% of the standard-cell area (1.2). No idea here makes any path faster:
the limit is the SRAM's access time plus distance, not logic depth (1.4).

Not done: no layout, lockstep, golden-model or mutation run on any sketch;
standards' receiver figures in 3b are from memory; `WORKLOG.md` and
`docs/HANDOFF.md` are left to the hardware session.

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

## 2. What the firmware says the hardware lacks

Measured on `fw/*.s` at `origin/fw` = **c622f4d** (129 programs, 11,588
words, no `.word` data anywhere), with that commit's own assembler and
timing checker. The ISA, assembler, SEMANTICS and `src/` are the same at
`keyer-s5` and at `origin/fw` (`git diff --stat keyer-s5 origin/fw --
tools/keyer_isa.py tools/keyerasm.py docs/isa.md docs/SEMANTICS.md src`
prints nothing). Every script is in `review/p2/`, reads the firmware with
`git archive origin/fw fw tools docs` into a temporary directory, and
changes nothing in the repository but its own CSV beside it. All run in
under 10 s.

```sh
git rev-parse --short origin/fw           # c622f4d
python3 review/p2/ngrams.py               # 2.1  ngrams_{op,abs,imm,reg}.csv
python3 review/p2/idioms.py               # 2.1  idioms.csv, idioms_by_program.csv
python3 review/p2/encoding_space.py       # 2.1  free encodings
python3 review/p2/classify.py             # 2.2  classes.csv, loops.csv   (--show FILE.s lists one program word by word)
python3 review/p2/headroom.py             # 2.3  headroom.csv
python3 review/p2/tight.py                # 2.4  tight.csv
python3 review/p2/waivers.py              # 2.5  waivers.csv
python3 review/p2/tables.py               # 2.6  tables.csv
```

A **slot** is one instruction opportunity of a thread: two clock cycles
(SEMANTICS 1, 2.1). "In bit loops" means inside an innermost loop that
touches a pin or the serializer, so a word saved there is one slot (two
cycles) saved every time round.

Of the 129 files, 9 are not protocols of the catalogue: demos and fault
helpers `bitflip.s`, `fault_at.s`, `i2c_meddle.s`, `capture_demo.s`,
`melody.s`, `song.s`; stage tests and companions `spi_ser_master.s`,
`eth_10bt_echo.s`, `sle44xx_reader.s`. They are 559 words together
(`headroom.csv`) and are counted in every total below.

### Answer in brief

| Rank | Addition | Words saved (programs) | Slots saved in bit loops | Rate, waivers, memory |
|---|---|---|---|---|
| 1 | **A. Tick-timed pin writes** `SETW CLRW WRCW p, k`, `OUTRW` (the unused T bit of `SET CLR WRC`) | 361 (71); 495 (88) if k were unlimited | 195 sites, 1 slot each | software clock clock/8 -> clock/4; no waiver; can.s +4 words |
| 2 | **B. Pin shifts** `SHLO SHRO SHLI SHRI` and timed forms (4 free PINR sub-opcodes) | 183 more on top of A (265 alone) (71) | 123 sites, 1 to 2 slots each | timed data bit 3 slots -> 1; with D, FlexRay 10 Mbit/s fits (static count) |
| 3 | **C. Program-memory read** `LDM rd, rs` | about 204 (5), an estimate | none | removes 3 of 4 `JMPR` waivers; usb_ls_device 3 -> about 59 words free, usb_hid_keyboard 17 -> about 101 |
| 4 | **D. CRC unit** (branch `s3a`, as defined there) | 7 measured on the one port that exists; 359 words of software CRC in 16 programs is the ceiling | 34 to 110 slots a byte -> 1 or 2 | FlexRay 5 Mbit/s; part of CAN's 73-slot path; no waiver |
| 5 | E. Shift by n, `SHL r, n` | 115 (31) | 7 sites | none |
| 6 | F. `POP` to a word or to the high byte; `MOV`+`SWAP`; branch on zero | 114 (22), 66 (38), 72 (35), 74 (43); 84 programs have at least one | 3, 12, 8, 23 sites | none |
| 7 | G. 512 words in tiles 1 and 2 | 0 | none | the three programs at 98.8 to 100 % of 256 words |
| 8 | H. Fractional timer period | 0 | none | S/PDIF at 48 kHz (now 46.875 or 48.83 kHz) |
| - | Clock recovery, hardware bit flip, unsynchronised pass-through (candidates 3b, 3c, 3d) | no evidence in the firmware (2.6) | | |

The top two are A and B. Their functional descriptions, with before/after
assembly, are in `review/p2/TOP2.md` (C is described there too).

### 2.1 Recurring instruction sequences

`ngrams.py` counts every sequence of 2 to 8 consecutive instructions (not
crossing an unconditional jump) in four normalisations: opcodes only,
operands abstracted, immediates kept, registers kept. 11,588 words give
the four CSVs; the idioms below were picked from them by hand and then
counted exactly by `idioms.py` (non-overlapping, no branch target inside
the sequence). "Saved" is words saved if one 16-bit instruction replaced
the sequence; 0 means it does not fit in 16 bits or is two words of data.

```sh
python3 review/p2/ngrams.py && python3 review/p2/idioms.py
```

| # | Idiom | Programs | Matches | Words | Saved | In bit loops |
|---|---|---|---|---|---|---|
| 1 | `WAITD k ; SET\|CLR\|WRC\|OUTR p`: change a pin on the tick | 88 | 495 | 990 | 495 | 241 |
|   | ... with k = 1 | 66 | 281 | 562 | 281 | 155 |
|   | ... that fit proposal A (k = 1..4; `OUTR` k = 1) | 71 | 361 | 722 | 361 | 195 |
| 2 | `CMPI r, # ; Bcc`: compare with a constant and branch | 97 | 412 | 824 | 0 | 68 |
|   | ... with # = 0 (a zero test) | 43 | 74 | 148 | 74 | 23 |
| 3 | `LDI ; LDIH`: a 16-bit constant | 105 | 293 | 586 | 0 | 16 |
| 4 | `LDI r, # ; CALL`: a constant byte to a send routine | 41 | 196 | 392 | 0 | 26 |
| 5 | `LDI ; LDIH ; CALL`: a 16-bit constant to a send routine (tables as code) | 7 | 73 | 219 | 146 | 0 |
| 6 | `LDI ; LDIH ; SETT`: timer period from a constant | 64 | 73 | 219 | 0 | 2 |
| 7 | shift across 2 or more registers (`SHL r ; RCL r' ...`) | 31 | 73 | 221 | 0 | 55 |
| 8 | `MOV a, b ; ANDI a, #`: copy and mask a field | 50 | 99 | 198 | 0 | 13 |
| 9 | the same `SHL\|SHR r` 2 or more times in a row | 31 | 54 | 169 | 115 | 7 |
| 10 | `SHL\|SHR r ; WAITD k ; WRC p`: next data bit out on the tick | 20 | 52 | 156 | 104 | 27 |
| 11 | `POP a ; POP b ; SWAP b ; OR a, b`: a 16-bit value from the inbox | 22 | 38 | 152 | 114 | 3 |
| 12 | `ANDI r, # ; BEQ\|BNE`: test bits and branch | 41 | 72 | 144 | 0 | 15 |
| 13 | `MOV a, b ; SWAP a`: the other byte of a register | 35 | 72 | 144 | 72 | 8 |
| 14 | `POP r ; SWAP r`: a popped byte to the high half (MSB-first send) | 38 | 66 | 132 | 66 | 12 |
| 15 | `RDC p ; RCL\|RCR r`: sample a pin into a register | 41 | 62 | 124 | 62 | 50 |
| 16 | `SETD k ; timed wait ; BCS`: a wait with a timeout branch | 15 | 31 | 93 | 0 | 14 |
| 17 | `WAITD k ; WRC p ; SHL\|SHR r` (idiom 10 cut at another point) | 10 | 30 | 90 | 60 | 14 |
| 18 | `SET p ; CLR p` or `CLR p ; SET p`: a one-slot pulse (40 of 42 in aud.s) | 3 | 42 | 84 | 42 | 5 |
| 19 | `SHL\|SHR r ; WRC p` | 28 | 39 | 78 | 39 | 32 |
| 20 | `NOP` or `DELAY` padding | 17 | 69 | 69 | 0 | 23 |
| 21 | `SWAP r ; ANDI r, 255` | 16 | 29 | 58 | 29 | 7 |
| 22 | `DEC r ; BNE` back (not written as `DJNZ`) | 13 | 20 | 40 | 20 | 10 |

Rows overlap (1 with 10 and 17; 2 with its zero-test line), so the
"saved" column does not add up. Executed cycles are static: a match in a
bit loop saves one slot per iteration per word saved; how often a loop runs
depends on the data and was not simulated. The `WAITD` before a pin write
has k = 1 in 281 cases, 2 in 61, 3 in 11, 4 in 9, 0 in 6, above 4 in 127;
the write is `SET` 213, `CLR` 189, `WRC` 71, `OUTR` 22 (one-off count in
`TOP2.md`; `idioms.py` prints the k = 1 and k = 1..4 lines).

**Free encoding space** (`encoding_space.py` puts all 65,536 words through
`keyer_isa.decode`):

```sh
python3 review/p2/encoding_space.py
```

| | Words |
|---|---|
| canonical encodings of the 98 mnemonics | 28,097 |
| decode, but with bits set that no field uses (`x` bits; T bit where it has no meaning; bit 8 of majors 2 to 9) | 29,599 |
| undefined (a free sub-opcode) | 7,840 |

All 16 majors are used. Free sub-opcodes: ALU2 (major 0) f = 10..15;
ALU1 (major 1) f = 11..15; PIN (major C) f = 13..15; PINR (major D)
f = 2..7; MISC (major F) f = 12..15; serializer function codes g = 6..15
of XFER f = 15 (`s3a` uses 6..13 for the CRC unit). No firmware word is
non-canonical, and none uses an encoding that A, B, C or E would take
(same command, last line). So every idiom marked "saved" above has room;
`CMPI ; Bcc` and the 16-bit constant do not fit one 16-bit word.

`docs/isa.md` at c622f4d lists "Side-set style 'write pin and wait'
fusion" among its open questions (and its header still says "version 0.3
(draft, not yet frozen)"); idiom 1 is the measurement that question
lacked.

### 2.2 Words and slots by function

```sh
python3 review/p2/classify.py
python3 review/p2/classify.py --show flexray.s   # every word of one program with its class
```

Rules, in this order (first match wins), one class per word:

1. `tags.csv`, the hand-checked table (file, line range, class, note): CRC,
   checksum, parity and bit-reversal code, which no opcode identifies. 144
   ranges in 44 programs; the script warns if a range matches no word.
2. `REV8` -> bitrev.
3. timing: `WAITD DELAY SETT SETD RDT RDCYC NOP BDR`, the `LDI`/`LDIH` that
   feed a `SETT`, and loops that do nothing but count.
4. io: pin writes, reads and waits, `PUSH POP`, serializer and capture
   instructions.
5. shift (shifting and packing): `SHL SHR RCL RCR SWAP SETC CLC AND OR XOR
   NOT ANDI ORI XORI`.
6. state (protocol state and branching): branches, `JMP CALL RET JMPR
   RDLR CMP CMPI TST HALT START STOP RDS`.
7. data (not in the brief; what is left): `LDI LDIH MOV ADD SUB ADC SBC
   ADDI INC DEC NEG`.

| Class | Words | Share | Programs | Words in bit loops | Share of loop words |
|---|---|---|---|---|---|
| CRC | 359 | 3.1 % | 16 | 154 | 3.3 % |
| checksum (sums, XOR checks) | 44 | 0.4 % | 8 | 22 | 0.5 % |
| parity | 138 | 1.2 % | 14 | 58 | 1.2 % |
| bit reversal | 5 | 0.0 % | 3 | 14 (callees counted per loop) | 0.3 % |
| shifting, packing | 1,622 | 14.0 % | 126 | 736 | 15.8 % |
| timing | 1,469 | 12.7 % | 111 | 839 | 18.0 % |
| protocol state, branching | 3,366 | 29.0 % | 129 | 1,341 | 28.7 % |
| I/O | 2,561 | 22.1 % | 129 | 1,104 | 23.6 % |
| data (constants, moves, arithmetic) | 2,024 | 17.5 % | 129 | 405 | 8.7 % |
| all | 11,588 | | 129 | 4,673 in 393 loops, 123 programs | |

Per program: `classes.csv`; per loop, with slots per iteration and what
paces it: `loops.csv`.

- CRC by program: pjon 52, sipi 39, usb_power_delivery 32, atsha204a 27,
  ds28ea00 26, ds2408 25, mlx90614 23, modbus 23, flexray 21, can 15,
  sdcard_sd 15, sdcard_spi 14, ds243x 13, sdcard_spi_m3 13,
  sae_j1850_vpw 12, onewire_network 9. The three USB low-speed programs
  have none: the serializer's CRC-16/CRC-5 does theirs.
- Parity: dcf77 42, swim 17, em4100 15, spdif 13, lin 11, swd 9, qi 7,
  ps2_host 5, em4305 4, xy2_100 4, avr_pdi 3, modbus 3, sbus_futaba 3,
  miller 2. Checksum: lin 16, ook_oregon 7, am230x 5, edid 5, ade77xx 4,
  rfm12 3, maple_bus 2, qi 2. Bit reversal: 4 `REV8` and one hand loop.
- Bit reversal and timing loops are small because the chip already has
  `REV8` and the tick timer: 25 `DELAY` and 44 `NOP` in the whole
  catalogue.

**Slots.** Of the 393 bit loops, 222 are paced by the timer, 70 by a pin
wait, 101 by nothing (straight shifting). Slots per iteration on the worst
path, callees included: timer-paced median 11 (3 to 267), pin-paced
median 5 (2 to 60), unpaced median 3 (1 to 111):

```sh
python3 -c "
import csv,statistics as s
r=list(csv.DictReader(open('review/p2/loops.csv')))
for p in ('timer','pin','free'):
    v=[int(x['slots_per_iteration']) for x in r if x['paced_by']==p]; print(p,len(v),s.median(v),min(v),max(v))"
```

Software CRC cost, slots per input byte on the worst path including the
`CALL` (read by hand from `classify.py --show`; not produced by a script):
sae_j1850_vpw about 34, sdcard_spi_m3 35, mlx90614 36, onewire_network 36,
sdcard_spi 36, atsha204a 41, sdcard_sd 52, ds2408 67, ds243x 68,
ds28ea00 68 (per two bytes), sipi 68 (per 16-bit word),
usb_power_delivery about 100 (CRC-32), pjon about 110 (CRC-32). Bit-serial
CRCs sit in the bit loop instead: flexray 5 words a bit (`flexray.s`
lines 129 to 137, a 9-slot loop), modbus 8 or 9, can 7.

**Threads.** 120 programs run on thread 0 alone. Both threads are used by
aud, can, ds28ea00, i2s, maple_bus, melody, song and uart (8), and
capture_demo runs on thread 1 beside i2c_master (read from the file
headers; `grep -il 'thread 1' fw/*.s` and the lines it finds). maple_bus
needs the second thread only to place edges on odd cycles (one thread's
slots fall on one parity).

### 2.3 Memory headroom

```sh
python3 review/p2/headroom.py
```

Limit: 512 words for the six programs written for tile 0
(usb_hid_keyboard, eth_10bt_echo, spi_ser_master, spiflash_m3,
sdcard_spi_m3, nrf24l01_m3; the list is a table in the script, taken from
the file headers), 256 for the rest. Counts are the same at 60 and 50 MHz
for all six below.

| Program | Words | Limit | Used | Free | Note |
|---|---|---|---|---|---|
| can.s | 256 | 256 | 100.0 % | 0 | D-064 records three features cut to fit (the host packs the frame's bits) |
| usb_power_delivery.s | 254 | 256 | 99.2 % | 2 | |
| usb_ls_device.s | 253 | 256 | 98.8 % | 3 | its header: program memory is full |
| usb_hid_keyboard.s | 495 | 512 | 96.7 % | 17 | the only program over 256 words: tile 0 only |
| aud.s | 219 | 256 | 85.5 % | 37 | 80 of its words are 40 one-slot clock pulses, unrolled |
| seven_segment.s | 208 | 256 | 81.2 % | 48 | |

Within 10 % of the limit: the first four. 80 to 90 %: two. 50 to 80 %:
20. Under 50 %: 103; 103 programs fit in 128 words and 50 in 64.

Other limits, from the sources (not counted by a script unless a command
is given):

- **Registers.** ds28ea00 splits across two threads because "one thread
  has no room for 14 bytes plus its working registers" (`ds28ea00.s`
  line 22); modbus keeps only the first 6 bytes of a request
  (`modbus.s` line 31); microwire's `shift8` uses "no registers but the
  chain" (line 281). There is no data memory; `i2c_slave.s` line 18 keeps
  its data as code.
- **Host FIFO, 16 bytes.** 65 of the 81 timing waivers (2.5) are waits on
  the inbox or outbox inside a timed section, with a stated rule the host
  must keep; dmx512 and rgb_led_spi note frames longer than the inbox.
- **Threads.** 8 programs use both (2.2); none asks for a third.
- **Serializer.** Mode 3 (SPI) exists only in tile 0: the three `_m3`
  programs and spi_ser_master cannot run in tiles 1 and 2 (nor can
  usb_hid_keyboard, for its 495 words).
- **Timer.** One period per thread, a whole number of cycles (2.4,
  S/PDIF).

### 2.4 Rates

How full the timed paths are, from the firmware's own static check
(longest path in slots against the slots a `WAITD` allows):

```sh
python3 review/p2/tight.py     # 90 programs have a budgeted WAITD; 11 use 50 % or more of one, 7 use 75 % or more
```

| Program | Path ends at | Slots used / allowed |
|---|---|---|
| maple_bus.s | line 117 | 1 / 1 |
| lfast.s, sipi.s | lines 78, 230 | 5 / 6 |
| melody.s, song.s (demos) | lines 183, 227 | 13 / 16 |
| xy2_100.s | line 146 | 12 / 15 |
| flexray.s | line 129 | 9 / 12 |
| spi_master.s | line 47 | 5 / 7 |
| can.s | line 129 | 73 / 105 |
| i2s.s, spiflash_m3.s | lines 150, 161 | 3 / 6, 1 / 2 |

A program at more than 50 % cannot double its rate without fewer
instructions per bit. Row ids below are `docs/FACTS_PROTOCOLS.md` (K...)
and `docs/FACTS.md` (O28, U1) at c622f4d.

**Below a standard rate because of the chip:**

| Program | Runs at | Standard | Mechanism | Path |
|---|---|---|---|---|
| flexray.s | 2.5 Mbit/s (24 / 20 cycles a bit) | 2.5, 5, 10 Mbit/s (K2.10); v2.1A defines 10 only (K2.12) | instructions per bit: the loop is 9 slots = 18 cycles, 5 of them the CRC-24 step; 5 Mbit/s allows 6 slots, 10 Mbit/s 3 | `flexray.s` lines 129 to 137 |
| can.s | 250 kbit/s | 1 Mbit/s, 800, 500 kbit/s also standard (O28) | instructions per bit: 73 slots from bit start to the sample point (destuff, CRC-15, record, in software); 500 kbit/s leaves 53 at 60 MHz, 44 at 50 MHz (D-064) | `can.s` line 129 (`waitd CAN_SP`), `python3 tools/keyerasm.py fw/can.s --check-timing` in the extracted tree |
| spdif.s | 46.875 kHz at 60 MHz, 48.83 kHz at 50 MHz | 48 kHz (K16.8), +-1000 ppm for Level II (K16.11) | the timer period is a whole number of cycles: 60 MHz / 6.144 MHz = 9.77 -> 10; inside Level III's +-12.5 % only (K16.12, K16.17) | `spdif.s` `SETT` period |
| nrf24l01_m3.s | SCK 7.5 MHz (6.25 at 50 MHz) | the radio allows 10 MHz (KT4.1) | both SCK phases are T whole cycles, and a phase must cover the radio's output delay plus the pad round trip, 65 ns (KT4m3.1): 3.9 cycles -> T = 4, SCK = clock / 8; T = 3 (10 MHz) has 50 ns phases. Part chip (whole-cycle, equal phases; about 10 ns of pad), part the radio's 55 ns | `nrf24l01_m3.s` lines 35 to 39, 61 to 64 |
| eth_10bt_tx.s, eth_10bt_echo.s | 10 Mbit/s at 60 MHz; refuse 50 MHz | 10 Mbit/s | 50 ns half-bits are 2.5 cycles at 50 MHz: the same integer period | their `.assert` lines |

**At a standard rate, reduced feature set:**

| Program | What is offered | What is not, and why |
|---|---|---|
| usb_ls_device, usb_hid_keyboard, usb_power_delivery | USB low speed 1.5 Mbit/s (U1; 40 cycles a bit; +1.01 % at 50 MHz, inside +-1.5 %) | full speed, 12 Mbit/s = 5 cycles a bit: the receiver is "meant for T >= 4" (SEMANTICS 15.6) but a byte would leave the firmware 20 slots |
| sdcard_sd.s | identification mode, 250 kHz (K29.5: up to 400 kHz) | data transfer mode (to 25 MHz, K29.5) is not offered; its software CRC alone is 52 slots a byte |
| swim.s | low-speed format (K8.6, K8.7) | "No high-speed mode, no SWIM CSR" (`swim.s` line 45); the file gives no reason |
| lfast.s, sipi.s | LFAST low-speed mode, 5 Mbit/s (12 cycles a bit), 5 of 6 slots used | the high-speed mode is not offered |
| maple_bus.s | sends at the usual peripheral rate (250 ns phases, K31.13), needs both threads; receives the console's 160 ns phases | sending at the 2 Mbit/s maximum (K31.10) |
| ad79x0.s | SCLK 1 MHz | data valid in 250 ns, not the datasheet's 40 ns (PROTOCOLS.md row T40): a slave's reply passes the synchroniser and a slot |
| can.s | CAN 2.0A, host packs the frame bits | features cut for the 256-word limit (D-064) |
| spiflash_m3, sdcard_spi_m3 | SCK 15 MHz (12.5 at 50 MHz), T = 2 | T = 1 (30 MHz) fails the MISO rule; sdcard_spi_m3's software CRC (35 slots a byte) is longer than the 16-slot byte, so it spaces the bytes |

**Limited by something other than the chip** (`docs/PROTOCOLS.md` says so
in the row): the bit-banged SPI, I2C, JTAG and MDIO programs run at 100
kHz to 1 MHz because the bench's Analog Discovery 3 samples at 1 MS/s
(nrf24l01 250 kHz of 10 MHz, mrf24j40, sdcard_spi 250 kHz of 25 MHz,
max72xx 100 kHz of 10 MHz, adf435x 200 kHz, cfp MDC 1 MHz with "4 MHz not
judged"). For these the chip's ceiling was not measured by anyone; the
static ceiling of a software SPI is in 2.6 A and B.

### 2.5 Timing waivers

```sh
python3 review/p2/waivers.py    # waivers.csv: file, line, instruction, reason, verdict, what it waits on
```

81 waiver lines in 39 programs (`grep -c 'timing:'` gives 82: 
`onewire_link.s` line 33 is a header comment). A `; timing:` reason on a
`WAITD` waives WAITS, MARGIN and UNBOUNDED (LATE only if it says "late");
on a `JMPR` it waives "targets not bounded" (`tools/keytiming.py`, D-103).
With the waivers the checker reports 0 faults in all 129 programs.

| Group | Lines | Programs | Rule waived | Stated reason, in short | Hardware that would remove it |
|---|---|---|---|---|---|
| host `POP` inside a timed section | 48 | 25 | WAITS | the host has the byte in the inbox before the bit needs it | none on the chip (a deeper FIFO moves the rule, it does not remove it) |
| host `PUSH` inside a timed section | 11 | 10 | WAITS | the host drains the outbox | none |
| both | 6 | 6 | WAITS | | none |
| a pin wait inside a timed section | 2 | modbus.s:106, usb_power_delivery.s:233 | WAITS | waits for the line by design | none |
| late by design | 1 | can.s:233 (`e_six: waitd CAN_BIT`) | LATE | the error pad outlasts the flag (FACTS_PROTOCOLS OC11) | none |
| computed jump | 4 | i2c_slave.s:194, usb_hid_keyboard.s:372, usb_ls_device.s:320 (tables), usb_ls_device.s:217 (state pointer) | JMPR | the targets are the table's rows | **C** removes the three table walks |
| waiver present, checker reports nothing to waive at the default clock | 9 | 5 programs: ir_nec.s:102, :121, mcp230xx.s:150, melody.s:183, :216, song.s:124, :169, :227, swim.s:221 | | two (melody.s:216, song.s:169) are on a `BFE`, which the checker never reads | |

Per program: seven_segment 16; melody 5, song 5; eeprom24xx, mcp230xx,
sae_j1850_vpw 3 each; 13 programs with 2; 20 with 1 (`waivers.csv`).

No waiver concerns a pin edge the software could not place, clock
tolerance, or the synchroniser: the waivers give no support to clock
recovery, a hardware bit flip or an unsynchronised path.

**PENDING / xfail.** `tools/test_keytiming.py` at c622f4d has `PENDING =
{}`. `docs/HANDOFF.md` and D-103 still describe the four `JMPR` lines as
pending; they now carry `; timing:` reasons that
`tools/test_jmpr_waivers.py` keeps true. The documents are behind the
sources here.

```sh
git show origin/fw:tools/test_keytiming.py | grep -n 'PENDING'
```

### 2.6 Hardware additions the evidence supports, ranked

Words are from 2.1 unless marked as an estimate; "sites in loops" are
places where one slot (2 cycles) is saved per iteration.

**A. Tick-timed pin writes** (rank 1). `SETW p, k`, `CLRW p, k`,
`WRCW p, k` (k = 1..4) and `OUTRW p, rs`: wait as `WAITD k` does, write
the pin in the completing slot. Uses the T bit and bits 6:5 of `SET CLR
WRC` and bit 5 of `OUTR`, which mean nothing today. 361 words in 71
programs (3.1 % of the catalogue; sipi 28, lfast 20, eeprom24xx 19,
mcp230xx 18, tca6408a 17, atsha204a 16, cjtag 16), 195 sites in loops. A
software clock goes from 4 slots a period to 2 (clock/8 to clock/4: 7.5
to 15 MHz at 60 MHz). No new state. Does not help the programs at the
memory limit (can 4 words; the USB programs 0).

**B. Pin shifts** (rank 2). `SHLO p, r` / `SHRO p, r` (shift, write the
bit shifted out to the pin), `SHLI r, p` / `SHRI r, p` (shift the pin's
level in), each with a form that waits one tick first. Four of the six
free PINR sub-opcodes. 265 words alone; 183 beyond A, in 71 programs, 123
sites in loops (lfast 29 sites, sipi 24). A timed data bit is 1 slot
instead of 3, so the two programs at 5 of 6 slots (lfast, sipi) drop to 3
of 6, and with D FlexRay's bit loop (`flexray.s` lines 129 to 137, 9
slots) becomes `CRC1 r0 ; SHROW TXD, r0 ; DJNZ` on a bit-reversed byte: 3
slots = 6 cycles = 10 Mbit/s at 60 MHz. That is a count of the loop only;
the work between bytes was not laid out and nothing was simulated.

**C. Program-memory read** (rank 3). `LDM rd, rs`: `rd <= IMEM[rs]`, two
slots. `tables.py` finds 15 runs of constants written as instructions
(317 bytes in 470 words, 12 programs); with data at two bytes a word and
an assumed 8-word loop per run, about 204 words: usb_hid_keyboard 84,
edid 56, usb_ls_device 56, pan1321 5, eth_10bt_tx 3. It is the only
addition that relieves two of the four programs at the limit, and it
removes three `JMPR` waivers. It is the dearest to verify (it touches the
memory port).

**D. The CRC unit of `s3a`** (rank 4; sized as candidate 3a). Its
instructions (SEMANTICS 15.10 on `origin/s3a`): `CRCB rs` (8 steps),
`CRC1 rs`, `CRCWL/CRCWH`, `CRCPL/CRCPH`, `CRCRL/CRCRH`; one unit, in the
512-word tile only.

- Words: 359 words of software CRC in 16 programs is the ceiling. The one
  port that exists saved 7 words (usb_power_delivery 254 -> 247, 32 of
  them CRC by 2.2's count): loading a 32-bit polynomial once, presetting
  the register and reading it back in two places cost most of what the
  15-word subroutine and its set-up gave back. Applying "CRC words
  minus 8 of set-up" to the other 15 gives about 230; applying the
  measured 22 % gives about 80. Neither is a measurement.
- Slots: 34 to 110 a byte become 1 (`CRCB`) or 2 (`REV8 ; CRCB` for
  MSB-first CRCs). That frees sdcard_spi_m3 from spacing its bytes, takes
  FlexRay's loop from 9 slots to 5 (10 cycles: 5 Mbit/s fits, 12 cycles a
  bit), and takes about 6 slots off CAN's 73-slot path (500 kbit/s needs
  53 or fewer, so D alone does not get there).
- 15 of the 16 programs are written for a 256-word tile; they can use the
  unit only when loaded into tile 0, one at a time.

```sh
T=$(mktemp -d) && git archive origin/s3a tools/keyerasm.py tools/keyer_isa.py fw/usb_power_delivery.s fw/usb_power_delivery_crc.s | tar -x -C $T && (cd $T && python3 -c "
import sys; sys.path.insert(0,'tools'); import keyerasm
for f in ('usb_power_delivery','usb_power_delivery_crc'): print(f, len(keyerasm.assemble_lines(open('fw/%s.s'%f).read())[0]))")   # 254, 247
```

**E. Shift by n**, `SHL r, n` / `SHR r, n` in the five unused low bits of
the ALU1 shifts: 115 words in 31 programs (dcf77, ook_oregon,
usb_power_delivery 4 runs each), 7 sites in loops.

**F. Byte handling.** `POP` of two bytes into one register 114 words (22
programs); `POP` into the high byte 66 (38); `MOV` with swap 72 (35);
branch on zero or non-zero without `CMPI r, 0` 74 (43). Each is small;
together about 300 words, almost none in loops.

**G. 512 words in tiles 1 and 2.** can (0 free), usb_power_delivery (2)
and usb_ls_device (3) are at the 256-word limit and can.s lost features
to it (D-064); all three already fit tile 0. This matters only for
running two of them at once. Area is part 1's subject.

**H. Fractional timer period.** S/PDIF only (2.4).

**Not supported by the firmware:** a parity instruction (138 words in 14
programs, 42 of them in dcf77 alone and 58 inside bit loops, where the
parity is one `XOR` per bit beside work the loop does anyway; what an
instruction would save was not counted); clock recovery in the serializer
(candidate 3b): no program waives or works round receive tolerance, and
the 50 MHz refusal of 10BASE-T is the transmit divider; the hardware bit
flip (3c): one 28-word demo (`bitflip.s`) does it in software with edges
within 2 cycles of the bit, and nothing in the catalogue asks for more; an
unsynchronised pass-through (3d): the only related figure is ad79x0's 250
ns reply against 40 ns, which is a core reply, not a passed signal.

### Not measured, and soft spots

- No simulation was run: every cycle and rate figure is a static slot
  count. The rates A, B and D "unlock" are counts of slots, not passing
  judges.
- The CRC slots-per-byte figures and the two-thread list were read by
  hand.
- `tags.csv` is hand-made. Known soft spots: `modbus.s` lines 107 to 108;
  em4100's column parity is only partly tagged; the CRC and parity
  classes count the computation, not sending or comparing the result.
- C's 204 words assume an 8-word read loop; D's range is two
  extrapolations from one port.
- The reasons PROTOCOLS.md gives for slow bit-banged rates (the bench's
  sample rate) were taken from that file, not checked against
  `docs/FACTORY_LOG.md`.
- Documents behind the sources at c622f4d: HANDOFF and D-103 on the
  PENDING list (2.5); `docs/isa.md`'s "version 0.3 (draft, not yet
  frozen)" header against ISA version 4 in `tools/keyer_isa.py`.

## 3. Candidate additions, sized without a layout run

Five candidates, each with a spec note, an RTL sketch under `review/p3/`,
Yosys area by the repository's recipe (`synth/run_sram.ys`'s commands, typ
liberty), a pre-layout timing estimate (ABC, logic only, no wires) and the
cost to verify. No layout was run for any of them. Shares are of the
1,208,170 um^2 core; the frozen chip is 497,326 um^2 by the same recipe and
815,458 um^2 of standard cells in layout run 51012864700 (1.64 times).

| | Candidate | Yosys area | Share of core | Worst path (slow, pre-layout) | Checked here | To verify | Verdict |
|---|---|---|---|---|---|---|---|
| 3a | CRC unit of `s3a`, `chain` restructured | +11,333 um^2, +64 flops (tile 0) | 0.94% | tile 8.80 -> 10.72 ns, becomes the worst path; `s3a`'s own layout: slack +1.24 ns against +2.08 | proven equal to `s3a`'s unit, 64 of 64; lint clean | rebase (8 conflicts, none in `src/`), suite, one gds; no mutation run has covered it | not worth the slack: 7 firmware words measured, 359 at most |
| 3b | Filtered phase for the Manchester receiver | +1,335 um^2, +7 flops | 0.11% | 6.00 -> 6.42 ns in the serializer (mapping noise) | 720 simulated logs equal with the filter off | 2 to 3 session-days, 45 to 50 runner-hours | do not add: there is no offset gap, and it buys random jitter only |
| 3c | Hardware-timed flip in the crossbar | +3,125 um^2 (8/8 bits, one shot) to +8,784 (16/16 with delay) | 0.26% to 0.73% | front end 2.83 -> 4.43 ns, far from the worst | bench, 8,675 cycle checks; no proof | about one session, one gds | sound and small; no firmware asks for it |
| 3d | Direct pass-through, no synchroniser | +240 um^2 (`uo[2]`, `uo[3]`) to +1,790 (14 outputs), 0 flops | 0.02% to 0.15% | pad to pad 1.6 to 3.3 ns typ in the block, against 19.7 to 37.0 ns today | proven equal to keyer-s5's crossbar with the bit off, 80 of 80; bench | about two days, one gds; no SDC change needed | cheap; one unverified fact first (below) |
| 3e A | Tick-timed pin writes, three tiles | +1,339 um^2, 0 flops | 0.11% | pin-strobe path 3.69 -> 4.19 ns, not the worst | proven equal with the new encodings unused, 605 of 605 and 597 of 597; bench | about 2 session-days | first addition: 361 words in 71 programs |
| 3e B | Pin shifts, on top of A | +866 um^2 more (A + B 2,205), 0 flops | 0.18% for both | as A (4.40 ns for A + B) | as A | about 1 more session-day; CI about 16 hours for both | second: 183 more words, timed bit from 3 slots to 1 |

Three things the sizing found that the brief or part 2 did not expect:

- **3b: the receivers already recover the clock.** Both re-time on every line
  edge. Measured on the frozen RTL, 10BASE-T receive takes +200,000 /
  -250,000 ppm of offset and low-speed USB +68,000 / -69,000 ppm (15,000
  asked, FACTS U1). The one open point is 10BASE-T edge jitter (16.5 ns
  between consecutive edges tolerated), and the standard's receiver figure
  is not in FACTS: +-13.5 ns here is **unverified, from memory**.
- **3d: the flow already allows it.** Run 51012864700's SDC gives a pad-to-pad
  path 9.75 ns and the estimate leaves about +4.3 ns at the slow corner. That
  Tiny Tapeout's top level accepts a combinational path through a project is
  **unverified (no FACTS row)** and must be fetched before building it.
- **3e corrects part 2's `TOP2.md`** on three points: 30 of B's 183 sites are
  not a textual replacement (`WAITD ; WRC ; SHL` writes the old carry); a
  software clock goes from clock/8 to clock/4 only unrolled (clock/10 to
  clock/6 in a `DJNZ` loop); and the timed forms act in the completing slot,
  one slot earlier against the tick, so a port must re-check its sampling
  point.

### 3a. The CRC unit (branch s3a) with `chain` restructured

| | cells | flops | area, um^2 | share of the 1,208,170 um^2 core |
|---|---|---|---|---|
| `keyer_crc` alone, origin/s3a | 835 | 64 | 10,983 | 0.91% |
| `keyer_crc` alone, restructured (`review/p3/a_crc/rtl/keyer_crc.v`) | 835 | 64 | 10,983 | 0.91% |
| tile 0 (`keyer_tile`, SRAM black-boxed) at keyer-s5 | 9,847 | 1,621 | 162,287 | |
| tile 0 at keyer-s5 + s3a's `src/` diff + the restructured unit | 10,667 | 1,685 | 173,620 | |
| **delta on the frozen tile** | **+820** | **+64** | **+11,333** | **+0.94%** |
| tile 0 at the merge base (keyer-s4) / at origin/s3a (for comparison) | 9,777 / 10,704 | 1,621 / 1,685 | 161,713 / 174,055 (+12,342) | +1.02% |

Yosys 0.71, `synth/run_sram.ys`'s commands, typ liberty; tiles 1 and 2 are
keyer-s0's and get no unit (D-091 1). s3a's own figure was +11,428 um^2
(WORKLOG 2026-12-18); SIZING 2 had estimated 7,000. In layout, s3a's one
evidence run reached 76.7% against the frozen design's 75.9%.

| Timing | typ | slow | what it is |
|---|---|---|---|
| frozen tile, worst combinational path (ABC, no wires) | 5.66 ns | 8.80 ns | `ir` (SRAM data out) -> decode -> ... -> a flop, 25 cells |
| tile with the unit, worst path (ABC, no wires) | 6.91 ns | 10.72 ns | `ir` -> `rs` select -> register read -> eight CRC steps -> `crc_r`, 23 cells |
| the unit's own chain, `crc_r[0]` -> `crc_r` | 5.10 ns | 7.85 ns | 17 cells; each step's feedback bit drives 32 AND gates |
| frozen layout, run 51012864700 (reg to reg) | +7.62 ns | **+2.08 ns** | slack at 16.667 ns; worst path SRAM `A_DOUT[11]` -> flop |
| s3a's layout, run 51012175389 (reg to reg) | +7.13 ns | **+1.24 ns** | 104.82 / 64.84 MHz possible; the job log, not the reports |

So `CRCB` is on the core's longest kind of path (memory read, decode,
register read, then the operation) and becomes the tile's worst path before
layout: +1.25 ns typ, +1.92 ns slow in ABC's estimate. The real layout of
s3a closed timing but gave up 0.83 ns of the 2.08 ns slow-corner slack. In
the frozen layout the SRAM's data arrives 8.09 ns after the clock edge at
the slow corner (1.43 ns clock + 6.66 ns clock-to-out) and the logic after
it takes 7.32 ns of the 9.40 ns available (required time 17.48 ns); the CRC
path has to fit in the same 9.40 ns. Not
verified: that the s3a run's worst path is the CRC path (its reports were
not downloaded; only the job log was read).

**Reproduce.**

```sh
export LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib RUN=.../run51012864700/GDS_logs/runs/wokwi
bash review/p3/a_crc/mk_trees.sh /tmp/p3a      # scratch trees from git objects; prints the apply and conflict lists
bash review/p3/a_crc/lint.sh                   # the project's Verilator lint on s3a and on s3a + the restructured unit
bash review/p3/a_crc/equiv.sh                  # restructured unit against origin/s3a's: proven 64 of 64
bash review/p3/a_crc/run_area.sh /tmp/p3a      # every area and ABC timing figure above (36 yosys runs, 10 to 15 minutes)
bash review/p3/a_crc/evidence_gds.sh           # s3a's layout run from its job log (gh, read-only), the frozen run from $RUN
sed -n 1,190p $RUN/58-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt   # the frozen worst path
```

Outputs as run on 2026-12-23: `lint.out`, `equiv.out`, `mk_trees.out`,
`run_area.out`, `evidence_gds.out` in this directory.

#### What the unit is (SEMANTICS 0.13 section 15.10 on origin/s3a, D-093)

One unit in tile 0 only (the 512-word tile; D-091 1), shared by its two
threads, for CRCs the firmware computes over bytes it already holds. It is
separate from the serializer's fixed CRC-16/CRC-32 registers. State:
`crc_r` (the register) and `crc_p` (the polynomial), 32 bits each, cleared
by `rst_n` only. One step is the reflected form: `fb = r[0] ^ b`,
`r' = r >> 1`, `r' ^= crc_p` if `fb`. Eight instructions, taken from the
serializer's unused function codes 6 to 13, each one slot, none blocking:
`CRCB rs` (eight steps, `rs[0]` first), `CRC1 rs` (one step), `CRCWL/CRCWH
rs` and `CRCPL/CRCPH rs` (write the halves of `crc_r` and `crc_p`),
`CRCRL/CRCRH rd` (read a half and set Z, so a residue check is a read and a
branch). Any width up to 32 works right-aligned; there is no width, final
XOR or reflect register. Most-significant-bit-first CRCs (SD, CAN, FlexRay)
run mirrored: `REV8` before `CRCB` and one reflection at the end. ISA
version 5. s3a's one firmware port (`fw/usb_power_delivery_crc.s`) went
from 254 to 247 words (commit 87d1ba2's message).

#### The UNOPTFLAT failure and the fix

- **What failed.** check 51012175450, step "Verilator lint", default and
  hybrid builds, with Verilator **5.020** (Ubuntu 24.04's package):
  `%Warning-UNOPTFLAT: src/keyer_crc.v:37:21: Signal unoptimizable: Circular
  combinational logic: '...u_crc.chain'`. Every other step of that check
  passed, including the unit's own proof (`formal: CRC unit`, PASS), the
  three cocotb suites (111 tests each, 0 failed) and 2,112 Python tests
  (`gh run view 51012175450 --log-failed`).
- **Not reproducible as-is on this Mac.** Homebrew's Verilator is 5.052,
  which rewrites the logic before it orders it and reports nothing on the
  s3a tree with the project's command. That is also why a local
  `check_all.sh` passed before the push. With `-O0` added (its rewriting
  off) 5.052 reports the same loop through `chain` on s3a (`lint.out`); the
  frozen tree is clean with `-O0`. I could not run 5.020 here.
- **Cause.** `chain` is one 288-bit signal. Each generate stage reads
  bits `32i +: 32` and assigns bits `32(i+1) +: 32`. Verilator orders
  combinational logic per signal, so it sees `chain` depending on `chain`.
  There is no real loop: each bit depends only on lower stages.
- **Fix.** The step is a function `cstep(r, p, b)`, as 15.10 writes it, and
  each stage's result is its own wire: `s1 = cstep(crc_r, crc_p, wdata[0])`
  to `s8 = cstep(s7, crc_p, wdata[7])`. No signal is read and written by the
  step logic, so the order is a line. No lint pragma. Ports and state are
  unchanged.
- **Checked.** The project's lint command is clean on s3a with the new
  file, default and hybrid, with and without `-O0`; the same on keyer-s5
  with s3a's diff applied; Icarus compiles both builds. Yosys proves the new
  module equal to origin/s3a's at every flop input and output bit (64 of
  64, `equiv_make`, `equiv_simple`, `equiv_induct`, as
  `formal/equiv_core.sh` does); a copy with two data bits swapped fails 32
  of 64. Same cell count and area. **Not checked: Verilator 5.020 itself.**
  The first push would show it; the argument that it passes is that 5.020's
  complaint was one signal feeding itself and there is none now.

#### Rebasing on the freeze

keyer-s5 is 66 commits past the merge base (keyer-s4); origin/s3a is 17.
- **`src/` applies cleanly**: `git apply` of s3a's diff to `keyer_core.v`,
  `keyer_tile.v`, `keyer_isa.vh` and the new file succeeds on keyer-s5 with
  line offsets only (the freeze side changed 17 lines of `keyer_core.v` for
  H3, elsewhere in the file).
- **A full merge conflicts in eight files, none in `src/`**: `.gitignore`,
  `docs/SEMANTICS.md`, `docs/spec-questions.md`, `formal/README.md`,
  `formal/legacy_s0/equiv.sh`, `formal/lineage/gen.py`,
  `formal/lineage_s1.sh`, `test/Makefile` (`git merge-tree --write-tree
  --name-only keyer-s5 origin/s3a`).
- **Two real collisions behind those conflicts**: H3 took "section 17
  constraint 8" and lineage assumption "A10" (D-100) that s3a also used, so
  the CRC's become constraint 9 and A11, and SEMANTICS 0.13 becomes a
  version after 0.14.1. `tools/mutate.py` changed by 220 lines on the
  freeze side and must list `keyer_crc.v` again.

#### Cost to verify

Already on s3a (commits 8ab10bd, a2b7bc6, 68295e2, fb14967; all green in
check 51012175450 except lint):
- formal `crc.sby`: the unit against 15.10 with free inputs, `CRCB` against
  a byte-at-once reference; lineage assumption that no CRC instruction runs;
- golden model with 53 ISS tests and known answers (CRC-8, CRC-16/ARC,
  CRC-32, CRC7, XMODEM);
- cocotb: directed tests through the pads, six seeds of random CRC programs
  in lockstep, the USB PD port in lockstep;
- one layout run (51012175389): gds, precheck and gl_test green.

Still to do, in order:
1. Rebase and resolve the eight conflicts, renumber the constraint and the
   assumption (half a day; the lineage proof must be rerun, about 6 minutes).
2. One push: `check` (about 3.5 hours on a runner) must be green on 5.020.
3. A mutation run on `keyer_crc.v`, `keyer_core.v`, `keyer_tile.v` with 0
   survivors after review. None was ever run on the unit. The cores' last
   run (51012965098) was 1,300 mutants in shards of up to 300 minutes.
4. A new layout run on the rebased commit (about 4 hours; s3a's took
   4 h 02 min), then precheck, gl_test, magic, pdn_check. The old evidence
   run does not count: it has no H3 fix.

#### Cheaper variants of the datapath (unit alone, same recipe)

| steps `CRCB` does in a slot | cells | area, um^2 | own chain, typ / slow |
|---|---|---|---|
| 8 (as specified) | 835 | 10,983 | 5.10 / 7.85 ns |
| 4 (a nibble; two slots a byte) | 572 | 8,158 | 2.96 / 4.56 ns |
| 2 | 457 | 6,921 | 2.16 / 3.35 ns |
| 1 (`CRC1` only) | 325 | 5,611 | 1.63 / 2.49 ns |

`rtl/keyer_crc_steps.v` (a parameter on the restructured unit; datapath
only, no encoding proposed). The 64 flops are 3,135 um^2 of every row. Four
steps would give back most of the slow-corner slack for 2,800 um^2 less, at
two slots a byte instead of one; neither variant has a spec, a model or
tests.

### 3b. Clock recovery in the serializer's receivers

**Finding.** Both receivers already recover the clock: each re-times on line edges (`docs/SEMANTICS.md` 15.6), so a clock offset never accumulates over a frame. Offset is not a gap in either mode, and low-speed USB has no gap at all. The one open point is 10BASE-T edge jitter, and it is set by 3 samples per half-bit, not by missing clock recovery. The candidate sized below (a filtered phase, 6 register bits) helps only against random jitter, does nothing for worst-case bounded jitter and cuts the offset range from 20 % to 1 %. **I would not spend area on it.**

#### Verdict table (frozen RTL, tag `keyer-s5`)

| Mode | Offset tolerated today | Offset required | Jitter tolerated today | Jitter required | Margin | Verdict |
|---|---|---|---|---|---|---|
| 10BASE-T receive, tile 0 (`keyer_ser`, T = 3), 64 and 1518 bytes | +200,000 / -250,000 ppm, any frame length | 100 ppm transmitter (FACTS E1, unverified) + about 100 ppm for the chip's clock (demo board +92 ppm on one board, FACTS C15) | 16.5 ns between two consecutive edges (17.0 fails), whatever the cause: +-8.0 ns on each edge about an ideal clock (8.5 fails), or 16.5 ns of duty-cycle distortion; Gaussian sigma 2.0 ns | no FACTS row for the receiver. **Unverified (from memory, no FACTS row):** +-13.5 ns at the receiver input (IEEE 802.3 14.3.1.3.1). FACTS E11 (unverified): a transmitter may show +-11 ns after the cable model, measured from a trigger edge | offset: 1,000 times. Jitter: **+3 ns if the 13.5 ns is edge to edge, -5.5 ns if it is each edge about an ideal clock** | offset pass; jitter **open** until the 802.3 receiver clause is fetched, marginal either way |
| USB low speed receive, tiles 0, 1, 2 (`keyer_ser`, `keyer_s0_ser`, T = 40), 8-byte data packet with worst-case stuffing | +68,000 / -69,000 ppm (tokens the same; a handshake +98,000 / -95,000) | 15,000 ppm (FACTS U1; a host is tighter) + about 100 ppm for the chip | to the next transition: +-220 ns with the transmitter 15,200 ppm fast (240 fails), +-260 ns with it 15,200 ppm slow (280 fails), +-300 ns at zero offset | **unverified (from memory, no FACTS row; USB 2.0 Table 7-10):** device receiving +-75 ns next, +-45 ns paired; host receiving +-152 ns next, +-200 ns paired. FACTS has the source side only: a device sends within +-95 / +-150 ns (KT51.9), a host port within +-25 ns (U24) | offset 4.5 times; jitter 2.9 times as a device, 1.4 times as a host | **pass** |

The receiver acts on each interval from one edge to the next, so "paired" jitter matters only through the consecutive intervals it produces (measured: the `--pair` rows equal the `--alt` rows).

#### How each receiver samples today

- **Manchester (15.6 mode 2, 15.9 b).** Every mid-bit edge re-times the receiver. After a mid-bit edge first seen in cycle c, edges in c + 1 to c + 4 are ignored (the bit-boundary edge, nominal c + 3), the next edge in c + 5 to c + 10 is the next mid-bit edge (nominal c + 6), and no edge by c + 10 ends the frame. Two edges d ns apart are seen floor(d / 16.67) or one more cycles apart, depending on phase. So a boundary edge is safe up to 66.67 ns after its mid-bit edge (nominal 50) and a mid-bit edge from 83.33 ns (nominal 100): **+-16.67 ns on the interval between two edges**, and anything from 16.67 to 33.3 ns is phase luck. Lock is per bit: bit time down to 83.33 ns (+20 %) or half-bit up to 66.67 ns (-25 %), for any frame length.
- **NRZI (15.6 mode 1).** Every edge of P (D+) re-times: the line is sampled 21 cycles after the cycle the edge is seen in, then every 40. Bit stuffing bounds the gap between transitions at 7 bit times, so the seventh sample (261 cycles after the edge) must come before the next edge is seen and the next edge must be seen by cycle 301: an interval of nominally 280 cycles may be 262 to 301, which is +6.87 % / -6.98 % of rate, or -300 / +350 ns at zero offset. SE0 at a sample point ends the packet. The NRZI receiver of tiles 1 and 2 is the same logic (`same_as_frozen.sh`: identical logs).

#### Step 1: measurement

Method: `tb/rxsim.cpp` builds the line in real time (a transmitter with its own bit clock, a random start phase per frame, displaced edges), samples it once per chip cycle and drives the pads of `tb/rx_dut.v`, which is the frozen `keyer_pins` (the real two-flop synchroniser) in front of the frozen `keyer_ser` and nothing else. A frame passes if the bytes a `SERRX` loop would read equal the bytes sent, there is one frame end, the CRC verdict is good and no error flag is set. Icarus replaying the same pad levels writes the same log (`crosscheck.sh`: 17 cases, 0 differ). The boundary is the last grid value with no failed frame and the first with one. Fixed seed 20261223.

```sh
export OUT=/tmp/keyer_p3b
CR_VARIANTS="k1:1:1 k8:8:1 k16:16:1" review/p3/b_clock_recovery/build.sh $OUT
review/p3/b_clock_recovery/crosscheck.sh $OUT          # Verilator harness = Icarus
python3 review/p3/b_clock_recovery/sweep.py --out $OUT --variant frozen eth_offset usb_offset eth_jitter usb_jitter
# tables: review/p3/b_clock_recovery/results/frozen_*.tsv
```

| Frozen receiver | Frames per point | Last pass | First fail |
|---|---|---|---|
| 10BASE-T offset, 64 B and 1518 B (5,000 ppm grid) | 2000, 100 | +200,000 / -250,000 ppm | +205,000 / -255,000 (every frame) |
| 10BASE-T, each edge +A or -A at random (`--bin`), at 0 and +-200 ppm | 1000 (64 B), 60 (1518 B) | 8.0 ns | 8.5 ns |
| 10BASE-T, duty-cycle distortion (`--dcd`, either sign) | same | 16.5 ns | 17.0 ns |
| 10BASE-T, uniform in +-A (`--uni`) | same | 8.0 to 8.5 ns | 8.5 to 9.0 ns |
| 10BASE-T, Gaussian sigma (`--gauss`) | same | 2.0 to 3.0 ns | 2.5 to 3.5 ns |
| USB data, 8 bytes of 0xFF, offset (1,000 ppm grid) | 2000 | +68,000 / -69,000 ppm | +69,000 / -70,000 |
| USB token; handshake | 2000 | +68,000 / -69,000; +98,000 / -95,000 | |
| USB data of 0xFF, edges alternately +A, -A (`--alt`: 2A to the next transition) at 0 / +15,200 / -15,200 ppm | 1000 | A = 150 / 110 / 130 ns | 160 / 120 / 140 ns |
| USB, uniform in +-A at 0 / +15,200 / -15,200 ppm | 1000 | 150 / 110 / 140 ns | 160 / 120 / 150 ns |

Every boundary is where the analysis above puts it (8.33 ns, 16.67 ns, 6.87 %, 6.98 %, 300 ns).

What the project's own tests cover: `tools/test_fw_eth_10bt_echo.py` and `test/test_s3b.py` move edges late by 0 or 1 whole cycles on the chip's grid (and show that 2 cycles fail); no test has a real-valued phase or a ppm offset on 10BASE-T. The USB host model runs at exactly 1.5 Mbit/s against the firmware at 50 MHz (33 cycles a bit: a 1 % offset, edges rounded to cycles). `git grep -il 'ppm\|jitter\|drift' origin/fw -- test tools` (and the same on `origin/qa`) finds nothing else on the receive side. The docs claim no tolerance: D-092 states the window "in cycles, not a compliance claim", which the measurement confirms.

Two things follow that the docs do not say. 10BASE-T receive needs no accurate oscillator (`docs/info.md` asks for one for the Ethernet firmware; that is a transmit requirement). And D-092's rejected alternative, sampling on both clock edges, would not have raised the guaranteed figure: the threshold of 75 ns falls on the half-cycle grid, so the dead zone becomes 8.3 ns wide but sits beside it (66.7 to 75, or 75 to 83.3 ns).

Side measurement, same harness: the NRZI receiver at T = 5 (12 Mbit/s at 60 MHz, D+ and D- swapped at the pins) takes +25,000 ppm (30,000 fails), -60,000 ppm with no failure (not swept further), and 12 ns to the next transition at +2,500 ppm (16 ns fails). Full-speed receivers must take +-18.5 ns (**unverified, from memory**). So full speed is a few ns short, again from samples per bit and not from clock recovery.

```sh
$OUT/rxsim_frozen --mode usb --T 5 --kind data --len 8 --ones --frames 2000 --seed 20261223 --ppm 2500 --alt 6   # fail=0; --alt 8: fail=553
```

#### Step 2: the candidate, a filtered phase for the Manchester receiver

**Spec note.** Tile 0, mode 2 only. Today the window for the next mid-bit edge is placed from the last mid-bit edge, so one displaced edge moves the window for the next. The candidate places it from a filtered phase:

- The open window (`rx_w` = 1) is split by one new flop `rx_l` into the cycles before the expected cycle, the expected cycle, and the cycles after it. The window opens, and the frame ends, in the same cycles as today.
- A mid-bit edge before the expected cycle is *early*, after it *late*. Two new registers count them: `rx_fd` (side) and `rx_fm` (count, 4 bits). An early or late edge on the counted side adds 1; an edge on time or on the other side takes 1 off.
- Until the count reaches FK = 16, the reload after an early edge is one cycle longer and after a late edge one cycle shorter, so at T = 3 the next expected cycle stays where it was. At 16 the edge is followed as today and the count clears. An edge from the idle line re-times as today.
- Software sees nothing new: no instruction, configuration bit or status bit; bytes, frame end, CRC verdicts and capture group 7 as before. With every edge on its nominal cycle the receiver is cycle-for-cycle the frozen one. `rx_end` can move by one cycle on a jittered line.
- Unchanged: mode 1 (USB), mode 3, the transmitter, tiles 1 and 2 (`keyer_s0_ser`), the ISA, all firmware. Lineage needs no new constraint: SEMANTICS 17 constraint 6 already excludes mode 2 with `rxen`.

**RTL sketch.** `rtl/keyer_ser_cr.v`, derived from the frozen file by `rtl/make_sketch.py` (11 replacements, `rtl/keyer_ser_cr.diff`, 56 changed lines), Verilog-2005, `verilator --lint-only -Wall` clean. With FK = 1 it is the frozen receiver, and with the default FK the NRZI receiver is untouched: 720 comparisons of byte and status logs, 0 differ (Manchester at T = 1, 2, 3, 8; USB data and tokens; simulation evidence, not a proof).

```sh
python3 review/p3/b_clock_recovery/rtl/make_sketch.py
verilator --lint-only -Wall review/p3/b_clock_recovery/rtl/keyer_ser_cr.v
review/p3/b_clock_recovery/same_as_frozen.sh $OUT
python3 review/p3/b_clock_recovery/sweep.py --out $OUT --variant cr_k16 eth_offset eth_jitter
review/p3/b_clock_recovery/rates.sh $OUT > review/p3/b_clock_recovery/results/rates_eth_200ppm.tsv
```

`cr_k16` is the sketch with its default parameters (FK = 16, FW = 1). Its two tables were re-run at their boundary points with the final sketch: 102 points, 0 differ.

| 10BASE-T, last value with no failed frame | Frozen | Sketch (FK = 16) |
|---|---|---|
| Offset | +200,000 / -250,000 ppm | **+-10,000 ppm** (15,000 fails: the phase moves one cycle per 16 edges) |
| Each edge +A or -A, at +-200 ppm | 8.0 ns | 8.0 ns |
| Duty-cycle distortion, at +-200 ppm | 16.5 ns | 16.0 ns |
| Uniform in +-A, 1518 B, at +-200 ppm | 8.0 ns | 12.5 ns |
| Uniform in +-A, 64 B | 8.0 to 8.5 ns | 9.0 ns, then 1 frame in 1000 up to 11 ns |
| Gaussian sigma, at +-200 ppm | 2.0 to 2.5 ns | 3.5 ns |

| Failed frames at +200 ppm (64 B of 2000; 1518 B of 100) | Frozen | Sketch FK = 16 | Sketch FK = 8 |
|---|---|---|---|
| uniform +-10 ns | 882; 100 | 1; 0 | 1; 0 |
| uniform +-12 ns | 1787; 100 | 8; 0 | 16; 19 |
| uniform +-14 ns | 1999; 100 | 136; 65 | 241; 90 |
| Gaussian sigma 4 ns | 235; 94 | 5; 4 | 2; 1 |
| each edge +-9 ns | 1397; 100 | 785; 100 | 1085; 100 |
| duty-cycle distortion 18 ns | 1396; 100 | 1029; 100 | 1169; 100 |

Why it stops there: with edges in two groups more than one cycle apart (two-point jitter, duty-cycle distortion), a drifting phase passes through positions where two window placements are both valid, and which one survives the next cycle of drift depends on the drift's sign. A first-order filter cannot know that sign. Closing it needs a frequency term or a deferred decision on an edge in the doubtful cycle, both larger than this sketch.

**Area** (each module alone, the recipe of `synth/run_sram.ys`):

| Module | Cells | Flops | Area um^2 | Longest path typ / slow |
|---|---|---|---|---|
| `keyer_ser` (frozen) | 1197 | 134 | 16,705.48 | 3.838 / 6.002 ns |
| `keyer_s0_ser` (frozen, not changed by the candidate) | 1063 | 129 | 15,162.26 | 3.719 / 5.767 ns |
| sketch, FK = 16 | 1299 | 141 | 18,040.96 | 4.134 / 6.415 ns |
| sketch, FK = 8 | 1305 | 141 | 18,042.81 | 3.173 / 4.996 ns |
| sketch, FK = 1 (filter off) | 1303 | 141 | 18,028.41 | 4.273 / 6.645 ns |

**+102 cells, +7 flops, +1,335 um^2** (8.0 % of the serializer; 0.16 % of the layout's 815,458 um^2 of standard cells, about +0.12 points of utilisation before repair buffers). Nearly all of it is there with the filter off: it is the reload adder taking a variable third operand, which a tuned version would replace with a hold or skip of the counter. The sketch declares 6 register bits; the mapped netlist has 7 more flops and I did not trace the seventh.

```sh
LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib review/p3/b_clock_recovery/run_area.sh $OUT   # results/run_area.out
```

**Timing estimate (pre-layout: ABC `stime`, logic only, no wires).** The longest path of the frozen serializer already starts at `rx_cnt`; in the sketch it still does. Four filter settings give 3.17 to 4.27 ns typical against 3.84 ns frozen, which is the spread of ABC's mapping, not a trend: at worst +0.44 ns typical, +0.64 ns slow. At 6.6 ns slow against a 16.667 ns period the serializer is not near the chip's worst path (slow-corner setup slack +2.079 ns in run 51012864700).

**Cost to verify**, judged from stage 3b (specified 2026-12-18, in lockstep the same day, red runs fixed 12-21, merged 12-22):

- Spec: 15.6 mode 2 rewritten, three registers added to 15.1, 15.2, 15.4 and the lockstep name list of section 13, 15.9 b, a DECISIONS entry, and a fetched FACTS row for the 802.3 receiver jitter figure. That row is the blocker: the standard could not be fetched before.
- Golden model (`tools/keyersim.py`) by the model subagent from the spec alone; RTL about 35 lines in `keyer_ser.v`.
- Lockstep: `test/test_s3b.py` and `test/test_ser.py` rerun; the existing stimulus (edges 0 or 1 cycle late) reaches early, late and hold but not a phase move after 16 edges, so a drifting stimulus is new work. This section's harness can supply it.
- Formal: all 12 tasks of `formal/run_ser.sh` rerun. `rt_manch` drives on-grid edges, so it would pass and say nothing about the filter; a new property file for the window and the counter is needed. Lineage proofs rerun unchanged.
- Mutation on `keyer_ser.v`: 625 mutants; 3b's campaign over three modules (1,159 mutants) ran 16 shards with two at the 300-minute limit. About 40 runner-hours, and the filter will leave survivors until a test moves the phase.
- One evidence `gds` (2 h 20 min to 4 h), magic, pdn_check, gl_test; `tools/test_fw_eth_10bt_echo.py` rerun.

**About 2 to 3 session-days and 45 to 50 runner-hours**, roughly half of stage 3b.

#### Recommendation

Do not add it. USB needs nothing. For 10BASE-T the candidate buys random-jitter margin only (frame loss at uniform +-10 ns from 44 % to 0.05 %), leaves the worst-case figure at 16 ns between edges, and gives up the 20 % offset range for 1 %. The useful step costs no area: fetch IEEE 802.3 14.3.1.3 and enter the receiver jitter figure in FACTS. If it is +-13.5 ns edge to edge, the frozen receiver meets it with 3 ns left for the external comparator's rise and fall mismatch, and `docs/info.md` should say so. If it is per edge about an ideal clock, 10BASE-T receive should be described as working with short cables and clean transmitters, and no change this size fixes that at 60 MHz.

#### Not measured, not verified

- The standards' receiver figures (10BASE-T +-13.5 ns, USB Table 7-10 receiver rows, full speed +-18.5 ns) are from memory; FACTS has no row for them.
- The line model is a clean digital level at the pin: no analogue comparator, no metastability, no D+ / D- skew, no noise pulses.
- The repo's cocotb, lockstep and formal suites were not run on the sketch; only this section's harness was.
- Area and timing are for the serializer alone, pre-layout. No layout run.
- The 1518-byte rows use 60 or 100 frames a point, so they bound the failure rate at a few percent, not at zero.

### 3c. Hardware-timed bit flip for pass-through

| Build of the sketch (N bits / M bits / delay bits) | unit alone: cells, flops, um^2 | added to front end + crossbar: cells, flops, um^2 | share of the 1,208,170 um^2 core |
|---|---|---|---|
| 8 / 8 / none, one shot (counts in the registers the host writes) | 155, 27, 2,641 | +201, +27, **+3,125** | 0.26% |
| 16 / 16 / none, one shot | 266, 43, 4,322 | +282, +43, **+4,569** | 0.38% |
| 8 / 8 / none, N and M kept (re-arm, REPEAT) | 258, 43, 4,135 | +285, +43, **+4,413** | 0.37% |
| 16 / 8 / none, kept | 351, 59, 5,637 | not run | (0.47%, unit alone) |
| 16 / 16 / none, kept | 442, 75, 7,045 | +455, +75, **+7,302** | 0.60% |
| 16 / 16 / 16, kept | 547, 91, 8,607 | +561, +91, **+8,784** | 0.73% |

The frozen front end and crossbar without tiles (NCORES = 3) are 1,603 cells,
268 flops, 26,833 um^2 by the same recipe; the third column is the difference
against that with the scratch copies, so it includes the two register
decodes, the read-back and the 14 AND/XOR pairs on the pads.

| Timing (ABC on the mapped netlist, no wires) | typ | slow |
|---|---|---|
| unit alone, worst path (a 16-bit decrement and compare) | 1.3 ns | 2.1 ns |
| front end + crossbar, worst path: frozen -> with the unit (16/16 kept) | 1.87 -> 2.89 ns | 2.83 -> 4.43 ns |
| logic ending at the pads (clock to `uo`/`uio`): frozen -> with the unit | 0.62 -> 0.60 ns | 0.98 -> 0.94 ns |
| for scale: the frozen tile's worst path, same method (3a) | 5.66 ns | 8.80 ns |

The unit is nowhere near the chip's critical path, and it adds no cell depth
to a passed-through pad (6 cells before and after; the difference is ABC
noise). `hf` comes from two state flops.

**Reproduce.**

```sh
export LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib
python3 review/p3/c_bitflip/mk_rtl.py          # scratch keyer_xbar.v, keyer_front.v from keyer-s5 by exact replacement
bash review/p3/c_bitflip/run_tb.sh             # self-checking bench, four builds: 8,675 cycle checks, 0 mismatches
bash review/p3/c_bitflip/run_area.sh /tmp/p3c  # every area and timing figure above
(cd review/p3/c_bitflip/rtl && verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
    keyer_flip.v keyer_xbar.v keyer_front.v p3_fx_flip.v --top-module p3_fx_flip)   # clean, also with -GFLIP_DB=2, -GFLIP_SHADOW=0
```

Outputs as run on 2026-12-23: `run_tb.out`, `run_area.out`.

#### What firmware can do today (from SEMANTICS and `fw/` on origin/fw)

- **Pass-through** (18.1, 18.2): pad -> two flops (`xs`) -> 16:1 mux -> XOR
  with the owning tile's output bit -> pad. Exactly two cycles (33.3 ns at
  60 MHz) behind the source, sampled on the 60 MHz clock.
- **A flip** is a tile driving its output bit to 1 for the cycles to invert
  (`fw/bitflip.s`, 28 words; `fw/fault_at.s`, 39 words; `fw/i2c_meddle.s`,
  22 words, pulls a shared line low instead).
- **Reaction time.** A pad change in cycle e reaches `level` in e + 2 and is
  seen by `WTF`/`WTR` at the thread's one slot in e + 2 or e + 3 (7.2). The
  next instruction runs two cycles later and its pin write shows on the pad
  the cycle after (isa.md 1). So the earliest flip starts in e + 5 or
  e + 6: 3 or 4 cycles after the edge appears on the passed copy, and which
  of the two is decided by the edge's phase against the slots.
- **Placement and width.** A thread acts only in its slots, every second
  cycle, whether or not the tile's other thread runs (2.1), and every tile
  has the same slot parity (16). Start and width are therefore on a
  2-cycle grid: `fault_at.s` lands "within one cycle of the cycle asked
  for"; `bitflip.s` at 115,200 baud (521 cycles a bit) flips 520 to 522
  cycles, each end within 2 cycles of the bit edge. The narrowest flip is 2
  cycles (`SET` then `CLR`).
- **Counting edges** costs two slots an edge (`wtf SCL` / `djnz`,
  `i2c_meddle.s`), so same-polarity edges must be at least 4 cycles apart:
  15 MHz at best, with the thread doing nothing else.
- **Fastest line on which one bit can be flipped:** docs/faults.md rule 4
  sets it at a unit interval of 8 cycles (7.5 Mbit/s at 60 MHz), "tile 1's
  actions land on every second cycle, and the pass-through adds two". Two
  rows of the fault matrix are "too fast" for it: AUD (4 cycles) and
  10BASE-T transmit (3 cycles a half bit).
- It also costs a tile: the fault matrix gives tile 1 to `fault_at.s`.

#### Spec note

One unit in the crossbar. No new opcode, no tile change: it is two more
front-end registers, written with the timing of OWN and PASS (a byte takes
effect at the end of e + 4). 0x76 and 0x77 already decode as front-end
registers that tiles ignore (`keyer_front.v`'s header), so they are free.

| Reg | Name | Write | Read |
|---|---|---|---|
| 0x76 | FLIPN | bytes of N, then M, then D, least significant byte first | 0 |
| 0x77 | FLIPC | byte 0: bit 7 ARM, bit 6 REPEAT, bit 5 FALL, bit 4 RISE, bits 3:0 SRC (input pin 0-15) | bit 7 busy, bits 6:0 as written |

- **Which pins flip.** Bit 5 of a pin's PASS byte (stored today, unused):
  a passed-through pin with it set shows `xs[src] XOR b XOR hf`. Any number
  of the 14 pins can opt in, so both lines of a differential pair flip in
  the same cycle and a clean copy beside them does not.
- **Timing.** `x(c) = xs(c)[SRC]`, which is what a pass-through of SRC shows
  on its pad during cycle c. An edge is seen in cycle c when `x(c) !=
  x(c - 1)` with the chosen polarity. If the Nth counted edge is seen in
  cycle c, `hf` is 1 during cycles c + 1 + D to c + D + M and 0 otherwise.
  So with D = 0 the copy is inverted from the second cycle of the level
  that edge brought, for exactly M cycles; resolution one cycle, no
  software in the path. N and M are 1 to 2^width (0 means 2^width); D is 0
  to 2^width - 1.
- **Arming.** A FLIPC write with ARM = 1, landing at the end of cycle w,
  counts edges from w + 2 (w + 1 is skipped: the edge detector still holds
  the old SRC's level; the bench found this) and restarts a busy unit. ARM
  = 0 stops it, `hf` 0 from w + 1. After the flip: REPEAT = 1 counts N edges
  again from the next cycle (a fault every N edges); REPEAT = 0 goes idle
  and busy reads 0. Reset: idle, all 0, so the crossbar is today's.
- **One-shot build.** Without the kept copies of N and M the counters are
  the registers the host writes: FLIPN must be rewritten before each ARM,
  and there is no REPEAT and no delay.
- **LOOP and capture.** The unit reads `xs`, the pads only, never a looped
  value (as 18.3 says of the crossbar's synchroniser). A tile that loops a
  flipped `uo` pin back, or captures a flipped `uio` pad, sees the flip as
  it sees any pad level: two cycles later. Nothing in a tile changes.
- **Limits.** The count is on synchronised edges, so a level shorter than
  one cycle can be missed; the bench counts a 30 MHz square wave only
  because its edges are aligned to the clock. A flip cannot start in the
  same cycle as its trigger edge (that needs a third data flop or a
  combinational detect on the output path). The trigger is an edge count:
  "bit 5 of the third UART frame" still needs firmware, or D measured from
  the first start bit. Only the host can arm it, not a tile. The
  pass-through's own one-cycle sampling uncertainty is unchanged.
- **Lineage.** As 18.5: equal to keyer-s5 while the host never addresses
  0x76 or 0x77 (and the MCID version byte, 3). PASS bit 5 alone changes
  nothing, because `hf` is 0 until FLIPC is written.

#### RTL sketch and bench

`rtl/keyer_flip.v` (the unit, about 100 lines of logic; parameters NB, MB, DB,
SHADOW), `rtl/keyer_xbar.v` and `rtl/keyer_front.v` (keyer-s5's files with
the edits of `mk_rtl.py`: five ports, one instance, `^ (pb[5] & hf)` on
two lines; two register decodes and one read-back), `rtl/p3_fx_frozen.v`
and `rtl/p3_fx_flip.v` (front end + crossbar without tiles, for the area
comparison). Verilog-2005, `default_nettype none`, synchronous active-low
reset, clean under the project's Verilator flags.

`tb_flip.v` drives the scratch crossbar with random pads and compares five
passed pads and `hf` in every cycle with a reference written from the
timing rule in absolute cycle numbers. From `run_tb.out` (16/16 build):

| Case | Result on the pads |
|---|---|
| 3rd rising edge, M = 5 | flipped copy differs from the clean copy in 5 cycles, c + 1 to c + 5 |
| 1st falling edge, M = 1 | 1 cycle, c + 1 |
| 10th edge of a 15 MHz line, M = 2 | 2 cycles, c + 1 to c + 2 |
| 7th rising edge of a 30 MHz clock-aligned line, M = 3 | 3 cycles, c + 1 to c + 3 |
| D = 7, M = 4 (delay build) | 4 cycles, c + 8 to c + 11 |
| D = 300, M = 4 | 4 cycles, c + 301 to c + 304 |
| trigger on pin 14, 40th edge, M = 100 | 100 cycles, c + 1 to c + 100 |
| ARM = 0 during a 200-cycle flip | the copies are equal from the next cycle |

#### Cost to verify

Stage 2 (crossbar v2, the same two modules, 2026-12-16) is the measure: it
took `formal/xbar.sby` (233 lines of properties), `enoff.sby`,
`lineage.sby`, `test/test_xbar2.py` (482 lines), 15 firmware tests on the
three-tile model and a mutation run, in about one session. For this unit:
1. SEMANTICS 18.6 with the table above; a DECISIONS entry (the ISA is
   untouched; the front-end version becomes 3).
2. Golden model: the unit in the three-tile model (about 40 lines), written
   from the spec by the model side.
3. Formal: `hf` is 1 in exactly the M cycles the rule names (a reference
   counter in the property file); a passed pad equals `xs[src] ^ b ^
   (pass[5] & hf)`; with FLIPC never written the pads equal keyer-s5's
   (extends `enoff.sby` and `lineage.sby`). The state is 43 to 91 flops of
   counters, so induction needs the usual counter invariants.
4. cocotb lockstep through the pads (extend `test_xbar2.py`), and one row
   of the fault matrix redone with the unit instead of tile 1.
5. Mutation on `keyer_flip.v`, `keyer_front.v`, `keyer_xbar.v` (those two
   and `keyer_tile.v` are 367 mutants today) with 0 survivors.
6. One layout run under the merge rule. The tiles' lineage proofs are not
   touched.

About two sessions of work and three long CI runs (check, mutation, gds).

**Caveat.** It does not replace firmware flips: it removes the 2-cycle grid,
the 3-to-4-cycle reaction and the tile, for flips that an edge count and a
delay can name. Whether any protocol in the catalogue needs that is part
2's question; the two "too fast" rows of the fault matrix are the only
evidence in the repo.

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

### 3e. The top two additions from part 2: tick-timed pin writes and pin shifts

Sized without a layout run. **A** = tick-timed pin writes `SETW CLRW WRCW p, k`
(k = 1..4) and `OUTRW p, rs`; **B** = pin shifts `SHLO SHRO p, r`, `SHLI SHRI
r, p`, each with a wait-one-tick form (`…W`). What they are and the firmware
evidence: `review/p2/TOP2.md` (A: 361 words in 71 programs; B: 183 more words,
265 alone; 99 of the 129 programs have a site for A or B). Sketches:
`review/p3/e_top2/rtl/{A,B,AB}/`, both cores, generated by `mk_rtl.py`. The
chip is not changed.

| | A | B | A + B |
|---|---|---|---|
| RTL change, each core (lines added; patch in `rtl/*/keyer_core.patch`) | +26 | +43 | +53 |
| New flops | 0 | 0 | 0 |
| Logic gates before mapping, per tile (frozen tile 0: 11,768) | +26 | +245 | +267 |
| Yosys area, tile-0 core (frozen 4,112 cells, 470 flops, 57,560.86 um^2) | +86 cells, **+704 um^2** (+1.2%) | +58 cells, **+1,025 um^2** (+1.8%) | +28 cells, **+732 um^2** (+1.3%) |
| Yosys area, core of tiles 1 and 2 (frozen 4,084 cells, 466 flops, 56,990.42 um^2) | +7 cells, +318 um^2 | -16 cells, +480 um^2 | +55 cells, +736 um^2 |
| Tile 0 only: share of the 1,208,170 um^2 core / of the layout's 815,458 um^2 of cells | 0.058% / 0.086% | 0.085% / 0.126% | 0.061% / 0.090% |
| All three tiles: um^2 and the same two shares | **1,339**: 0.111% / 0.164% | **1,984**: 0.164% / 0.243% | **2,205**: 0.183% / 0.270% |
| Plausible layout cost, all three tiles (x1.0 to x1.64, see Area) | 1.3k to 2.2k um^2 | 2.0k to 3.3k um^2 | 2.2k to 3.6k um^2: 75.9% -> 76.1 to 76.2% |
| Equivalent to the frozen core when no instruction word is a new encoding | 605 of 605 points (tile 0), 597 of 597 (tiles 1, 2) | 605 of 605, 597 of 597 | 605 of 605, 597 of 597 |
| Testbench (random trials finished / never due with the timer off / errors) | 1,527 / 73 / 0 | 3,123 / 77 / 0 | 4,658 / 142 / 0 (tile 0), 4,643 / 157 / 0 (tiles 1, 2) |
| Worst path of tile 0, pre-layout, slow corner (frozen 4.48 ns) | 4.52 ns | 4.49 ns | 4.52 ns |
| Path instruction word -> pin drive registers, same conditions (frozen 3.69 ns, 22 cells) | 4.19 ns, 29 cells | 4.16 ns, 25 cells | 4.40 ns, 28 cells |
| Firmware words saved (TOP2.md) | 361 | 265 alone | 544 |
| Yosys um^2 per word saved, all three tiles | 3.7 | 7.5 | 4.1 |
| Cost to verify (session-days / CI wall hours), all three tiles | 2 / about 16 | 2.5 / about 16 | 3 / about 16 |

Every area figure is smaller than the synthesis noise around it (Area, below):
read them as "about 0.3k to 1k um^2 per core for either, about 2k um^2 for both
in all three tiles".

```sh
export LIB=<ihp-sg13cmos5l>/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
export RUN=<directory of scripts/gds_report.py 51012864700 --dir>     # only for MAP=layout
export T=<scratch dir>          # optional; LOCK=<dir> serialises the yosys runs
python3 review/p3/e_top2/mk_rtl.py                 # regenerates rtl/{A,B,AB} from keyer-s5; lists the lines added
for v in A B AB; do for c in keyer_core keyer_s0_core; do
  verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -I$T/src_frozen -Ireview/p3/e_top2/rtl/$v \
    review/p3/e_top2/rtl/$v/$c.v --top-module $c; done; done          # scripts/check_all.sh's flags: no warning
bash review/p3/e_top2/area.sh                      # the eight "cells, flops, area" lines
```

The output of every command of this section, as run for it, is in
`review/p3/e_top2/results/`.

#### Spec notes

Written in `docs/SEMANTICS.md`'s terms (version 0.14.1). Field names: major C
is `1100 ffff t kk ppppp`, major D is `1101 rrr fff w ppppp`.

**A. Tick-timed pin writes.**

- `SET`, `CLR` or `WRC` with t = 1 is `SETW p, k`, `CLRW p, k`, `WRCW p, k`
  with k = 1 + kk (1..4). `OUTR` with w = 1 is `OUTRW p, rs`, k = 1.
- At slot c: `target = DEADLINE(c) + k`. It completes iff `reached(NOW(c),
  target)`; then `DEADLINE <= target` and `pinwrite(p, v)` (5.3), v = 1, 0,
  `C(c)` or `rs(c)[0]`, both registered at the end of c. Otherwise it blocks
  (7.1): no state changes, `blocked[t]` is 1, and it is evaluated again at
  c + 2. Flags unchanged.
- With t = 0 the kk field is ignored, as today (the sketch does this; TOP2.md
  left it open). The T bit stays meaningless for `OEN OEF OD PP RDC TSTP`.
  7.4's sentence "The T bit has no meaning for any other instruction of the PIN
  and XFER majors" has to name the three writes as the exception.
- Timer disabled (6.2's last consequence): there is no k = 0, so the
  instruction blocks unless the frozen `NOW` has already reached `DEADLINE +
  k`; after reset or `SETT 0` it blocks until the timer is enabled. (The
  testbench's "never due" trials, 73 in A's run: no pin command, no state
  change, `blocked` set.)
- A soft reset in the completing cycle (3.2): `DEADLINE` is 0, the pin write
  stands, as for any committed instruction. Host RUN = 0 or `STOP` while it
  blocks: nothing has happened; it is evaluated again when restarted (2.3).
- Pin unit (5.3): unchanged. The write is the core's one pin command, first in
  the cycle's order, before the replay engine, the serializer and PINMODE; only
  the command's valid now depends on the timer. Capture sees the pad change as
  it sees any `SET`. The serializer's tick (15.1) does not read `DEADLINE`.
- Timing to state: with `WAITD k ; SET p` the write is registered at the end of
  the slot after the wait completes, with `SETW p, k` at the end of the
  completing slot: one slot (two cycles) earlier against the tick (measured).

**B. Pin shifts.** Sub-opcodes 2 to 5 of major D; r is both source and
destination.

| | w = 0, at slot c | equals |
|---|---|---|
| `SHLO p, r` | `v = r[15]`; `r <= r << 1`; `C <= v`; `Z <=` (new r = 0); `pinwrite(p, v)` | `SHL r ; WRC p` |
| `SHRO p, r` | `v = r[0]`; `r <= r >> 1`; `C <= v`; Z; `pinwrite(p, v)` | `SHR r ; WRC p` |
| `SHLI r, p` | `r <= {r[14:0], level(c)[p]}`; `C <= r[15]`; Z | `RDC p ; RCL r` |
| `SHRI r, p` | `r <= {level(c)[p], r[15:1]}`; `C <= r[0]`; Z | `RDC p ; RCR r` |

- w = 1 (`SHLOW SHROW SHLIW SHRIW`): completes iff `reached(NOW(c),
  DEADLINE(c) + 1)`; then `DEADLINE <= DEADLINE + 1` and the row above happens
  in that slot, with `level(c)` of the completing slot; blocked, nothing
  changes. `INR` ignores w, as today.
- Pins 8 to 17 and 24 to 31: the write is ignored and the register and flags
  still change; a read of 24 to 31 shifts in 0 (5.1, 5.2).
- Timing to state (TOP2.md states it for A only): `SHLOW` writes the pin in
  the completing slot. Against `SHL r ; WAITD 1 ; WRC p` that is one slot
  earlier when the wait blocks (the normal case) and two when the deadline was
  already reached; `SHLIW` samples the pin one slot earlier than `WAITD 1 ; RDC
  p`. A port has to re-check its sampling point.

**What TOP2.md got wrong or left open.**

1. "A port is a textual replacement" holds for three of B's four shapes. The
   30 sites of `WAITD k ; WRC p ; SHL|SHR r` write the *old* C and then shift;
   `SHLOW` shifts and writes the new bit. Those loops have to be re-cut
   (TOP2's own lfast example does it by keeping a `WRCW` in front), so they
   are ports with a changed first and last iteration, not replacements.
2. The rates are right, with one qualifier. Measured on the sketch (below):
   software clock `clock / 8 -> clock / 4` unrolled, but `clock / 10 -> clock /
   6` in a `DJNZ` loop; a timed data bit `6 -> 2` cycles unrolled and `8 -> 4`
   in a loop, as TOP2.md says.
3. "No new state" is right: the flop lists of frozen and sketch are equal by
   name (the equivalence script refuses otherwise), 470 and 466 flops.
4. Which tiles. TOP2.md does not say. Stage-3 additions went into tile 0 only
   (D-091), but those were modes a program selects; A and B are instructions 99
   of the 129 programs would use, and a ported program would then not run on
   tiles 1 and 2. Tile 0 only is cheaper to verify and worth little; the sizes
   above therefore give both. In all three tiles the 256-word tile stops being
   "keyer-s0's tile with D-100's one fix" (section 19) and becomes that plus one
   more patch under one more constraint, as D-100 did.
5. The lineage constraint, exactly (section 17, constraint 9; proved below): no
   executed word is major C with bit 7 set and sub-opcode 0, 1 or 10 (A), major
   D with sub-opcode 0 and bit 5 set (A), or major D with sub-opcode 2 to 5
   (B). `review/p2/encoding_space.py` finds no such word in the 129 programs.
   `tools/keyer_isa.py`'s `decode` accepts `SET` with t = 1 as `SET` today, so
   the disassembler changes too; the ISA version byte (4, and 3 in tiles 1 and
   2) has to move, which 17's constraint 3 already allows for.

#### RTL sketch

No new module, no new flop, no new port. In each core (`rtl/AB/keyer_core.patch`):

- the timer datapath's two uses of the immediate take k instead when the
  major is PIN or PINR: the `DEADLINE` addend (`tm_sum`) and the K of the
  carry-save completion test (`tm_k`, D-034's path). K is decoded from the
  major and "is a pin wait" only: in major PINR nothing else reads the
  comparator, and in major PIN only the timeout forms of the waits do (K = 0);
- one flag `tw` set by the new forms; where it is set, `done = tm_reached`,
  `dl_we = 1`, and the pin strobe (and, for B, the register and Z write
  enables, which use "executes" and not "commits": formal D1) are gated by
  `tm_reached`;
- B: four case items in major PINR.

The new names are in `rtl/*/keyer_isa_top2.vh` only because this is a sketch;
in the chip they are rows of `tools/keyer_isa.py`. The `ifdef FORMAL` block is
left as frozen: its T4 and T5 would have to name the new forms.

#### Checks

**(i) Equivalence under "no program uses".** Method of `formal/equiv_core.sh`
(same flops by name, `$equiv` on every output and flop bit, `equiv_simple`,
`equiv_induct`). The constraint is applied to both sides by replacing the one
line `wire [15:0] ir = imem_rdata;`: an excluded word becomes `NOP`.

| Run | Result |
|---|---|
| A, B, AB against keyer-s5's `keyer_core`, constraint = that sketch's encodings | 605 of 605 proven, each |
| A, B, AB against keyer-s5's `keyer_s0_core` | 597 of 597 proven, each |
| AB, no constraint (control) | 310 of 605: not equivalent |
| AB, only A's encodings excluded (control) | 310 of 605: not equivalent |
| AB, constraint only on words a thread executes (`exec`) | 604 of 605; the one open point is `pin_data[0]`, which the pin unit reads only under `pin_valid` |

So the constraint in section 17 can speak of executed words, as its other
rows do: a new encoding that is fetched and not executed (a stopped thread's
PC, a word the replay engine reads) changes nothing but an unused data bit.

```sh
for c in keyer_core keyer_s0_core; do for v in A B AB; do bash review/p3/e_top2/equiv.sh $v $c new; done; done
bash review/p3/e_top2/equiv.sh AB keyer_core none; bash review/p3/e_top2/equiv.sh AB keyer_core A
EQUIV_SHOW=12 bash review/p3/e_top2/equiv.sh AB keyer_core exec
```

**(ii) Testbench** (`tb/tb_top2.v`, Icarus): three rigs of core + frozen pin
unit + memory on the same clock and pads: the sketch running the new
instruction, the sketch running the sequence it replaces, the frozen core
running that sequence. 200 trials per instruction form and timer mode, random
registers, flags, pin modes, pads, thread, pin 0 to 31, k, timer period and
phase (`NOW` near the wrap one time in three), deadline reached or not. It
checks, in every trial: the new instruction completes in exactly the slot the
rule names and changes nothing in a slot it blocks in; after both have
halted, all 16 registers, Z, C, LR, `DEADLINE`, `NOW`, period, prescale and
the four drive registers are equal and the PCs differ by the words saved; the
pin command and the end come the expected slots earlier; and the sketch and
the frozen core agree in every cycle on the old sequence.

| Form | Replaces | Slots earlier (pin write, and end of sequence) |
|---|---|---|
| `SETW CLRW WRCW p, k`, `OUTRW p, rs` | `WAITD k ; SET/CLR/WRC/OUTR` | 1, always |
| `SHLO SHRO` | `SHL/SHR r ; WRC p` | 1 |
| `SHLI SHRI` | `RDC p ; RCL/RCR r` | 1 |
| `SHLOW SHROW` | `SHL/SHR r ; WAITD 1 ; WRC p` | 1 if it had to wait, 2 if the deadline was already reached |
| `SHLIW SHRIW` | `WAITD 1 ; RDC p ; RCL/RCR r` | 2 |

Results: sketch AB on tile 0's core 4,658 trials finished (1,366 waited at
least one slot, 3,292 did not) and 142 never due, 0 errors; A 1,527 + 73; B
3,123 + 77; AB on the core of tiles 1 and 2 (seed 2) 4,643 + 157; all PASS.
The testbench fails on each of five one-line faults put into the sketch
(`tb_selftest.sh`: 87 to 9,810 errors each).

Rates, measured by the same testbench (smallest timer period at which the
thread still keeps up, and the resulting distance between edges, in clock
cycles; 60 MHz):

| Shape | Today | With A | With B |
|---|---|---|---|
| Clock, unrolled (`WAITD 1 ; SET ; WAITD 1 ; CLR` / `SETW ; CLRW`) | 8 (7.5 MHz) | 4 (15 MHz) | |
| Clock in a `DJNZ` loop | 10 | 6 | |
| `fw/adf435x.s` bit loop (8 words / 6 words) | 16 per bit (3.75 Mbit/s) | 12 (5 Mbit/s) | |
| Timed data bit, unrolled (`SHL ; WAITD 1 ; WRC` / `SHL ; WRCW` / `SHLOW`) | 6 | 4 | 2 (30 Mbit/s) |
| Timed data bit in a `DJNZ` loop | 8 | 6 | 4 (15 Mbit/s) |

```sh
for v in AB A B; do bash review/p3/e_top2/run_tb.sh $v keyer_core 200 1; done
bash review/p3/e_top2/run_tb.sh AB keyer_s0_core 200 2
bash review/p3/e_top2/tb_selftest.sh               # the five faults: all detected
```

Not done: no assembler, no golden model, no lockstep; the instruction words in
the testbench are built by hand from the encodings above. `tools/keyersim*.py`
was not opened.

#### Area

`area.sh` is `synth/core_only.ys`'s command list on each core. The same
sketch costs +704 um^2 in one core and +318 in the other, and A + B costs less
than B alone in tile 0: the deltas are inside ABC's mapping noise. Three more
samples per variant from the tile-level timing runs below (area after ABC's
buffering and sizing; tile 0 / tile 1):

| um^2 added per tile | A | B | A + B |
|---|---|---|---|
| The repo's recipe, core alone (the figure asked for) | +704 / +318 | +1,025 / +480 | +732 / +736 |
| Recipe + buffering and sizing, whole tile, typ | +37 / +609 | +169 / +7 | +175 / +2,332 |
| The same, slow liberty | +839 / +677 | +783 / +332 | +571 / +1,412 |
| The layout flow's own ABC script (delay-oriented), typ | +1,219 / +2,801 | +5,138 / +916 | +354 / +4,883 |
| The same, slow liberty | +1,334 / +2,621 | +4,968 / +1,294 | +279 / +4,575 |

The only noise-free figure is the gate count before mapping: +26 (A), +245
(B), +267 (A + B) on 11,768 per tile, the same in both tile kinds to within
one gate (A: +27 in tiles 1 and 2). In the layout, 18,634 repair buffers sit on
38,228 other cells and the cell area is 1.64 times Yosys's (815,458 against
497,326 um^2, `review/p1/SECTION.md`), so the recipe's 2,205 um^2 for A + B in
three tiles would be 2.2k to 3.6k um^2 (0.18 to 0.30% of the core area). That
is the size of the layout's own variation: stage 3b added logic and its run
came out 1,946 um^2 smaller than keyer-s3's ("the repair buffers vary run to
run more than 3b adds", docs/AREA.md, run 50219179772), and the delay-oriented
rows above show the mapping alone moving a tile by up to 5k um^2.
So: not measurable short of a layout run, and not a threat to the 75.9%
utilisation (keyer-s3 passed at 76.4%).

#### Timing

Pre-layout, logic only (no wires, clock tree, clock-to-Q, setup or repair
buffers). `timing.sh` synthesises a whole tile (SRAM black-boxed) and `sta.py`,
a small NLDM timing analysis written for this (it agrees with ABC's `stime -p`
within 3% on each of the 32 netlists), gives the longest path to every end point.
Numbers below: the layout flow's own ABC script (`MAP=layout`), slow liberty,
tile 0, paths from the instruction word, where all 1,000 of the layout's worst
setup paths start. ns (cells on the path).

| End point | Frozen | A | B | A + B | Layout slack today (slow, 16.667 ns) |
|---|---|---|---|---|---|
| Core registers (the worst) | 4.42 (29) | 4.52 (26) | 4.41 (29) | 4.47 (31) | +2.079 |
| Z | 4.39 (26) | 4.39 (24) | 4.22 (27) | 4.32 (26) | +2.467 |
| PC | 4.33 (29) | 4.07 (29) | 4.16 (27) | 4.19 (29) | +2.576 |
| `DEADLINE` | 4.30 (29) | 4.14 (29) | 4.19 (27) | 4.29 (26) | +2.666 |
| `blocked` | 4.13 (28) | 3.75 (26) | 3.92 (26) | 3.57 (25) | +3.510 |
| **Pin drive registers** (`uio_out`, `uio_oe`, `uo_out`) | **3.69 (22)** | **4.19 (29)** | **4.16 (25)** | **4.40 (28)** | +3.704 |
| Worst, any start point | 4.48 | 4.52 | 4.49 | 4.52 | +2.079 |

- **The block's worst path does not move**: 4.48 ns to 4.49..4.52 ns (+0.2 to
  +1.0%), inside the mapping noise (unaffected end points move by up to 14%
  between the columns). Typ corner: 2.83 -> 2.87 / 2.81 / 2.82 ns. Tiles 1 and
  2: 4.58 -> 4.51 / 4.40 / 4.46 ns.
- **The one path that changes is the pin write.** Its strobe now waits for the
  `WAITD` comparator: 3.69 -> 4.2..4.4 ns in tile 0 (+0.5 to +0.7 ns, 83% of the
  worst path -> 93 to 99%) and 3.34 -> 4.49 ns for A in tiles 1 and 2 (99.7% of
  that netlist's worst). With the recipe's area-oriented mapping the same path
  goes 3.66 -> 5.1..5.4 ns against a worst of 5.6..6.0 ns. Over the 24 sketch
  netlists (3 sketches, 2 tile kinds, 2 corners, 2 mappings) it is 86 to 99.7%
  of the worst path, against 64 to 84% frozen: never the worst, but in the
  group just behind it.
- B's own worry, the comparator reaching the 256 register-file enables through
  `wr_en`, does not show: the register path is 4.42 -> 4.41 (B), 4.47 (A + B).
  (`RDT` already brings the comparator's result to the register file's data.)
- Calibration against the layout: the end points that today sit at 93 to 99% of
  the worst pre-layout delay (Z, PC, `DEADLINE`, `blocked`) closed at +2.47 to
  +3.51 ns. Expect the pin-register paths, today +3.70 ns, at about +2.5 to
  +3.0 ns, and no worse than a tie with the worst (+2.08 ns). The margin at the
  slow corner stays above 2 ns; hold is untouched (no new flop, the changed
  paths only get longer). The relation between pre-layout delay and layout
  slack is loose (25 repair buffers and 4.9 ns of the worst path are wire
  repair), so this is an estimate, not a bound.
- If it ever mattered: only `OP_WRITE` depends on the timer, so the pin unit
  can compute the written and unwritten next values and select late.

```sh
MAP=layout bash review/p3/e_top2/timing.sh keyer_tile keyer_s0_tile   # 16 netlists, the layout flow's ABC script
bash review/p3/e_top2/timing.sh keyer_tile keyer_s0_tile              # 16 more, the recipe's mapping
python3 review/p3/e_top2/timesum.py $T keyer_tile slow _lm            # the table above; also: typ, keyer_s0_tile, '' for the recipe
python3 review/p1/layout_paths.py max nom_slow_1p08V_125C 12          # the layout slack column (review/p1)
```

#### Cost to verify

From the project's own record: stage 3a (a new unit, three instructions, one
lineage constraint) was specified, modelled, written, proved and merged
locally in one session-day (WORKLOG 2026-12-18), +327 lines in `src/`,
`formal/` and `tools/keyer_isa.py`; D-100's fix (one mux, both cores) took one
session-day plus half a day for 63 mutation survivors that were test gaps;
`check` takes about 4 h on a runner, an evidence `gds` 2 h 20 to 3 h 20, a
mutation run on the two cores 16 shards of up to 300 minutes.

| Step | What changes | A | B |
|---|---|---|---|
| Spec | SEMANTICS 5.3, 6.2, 7.4, 7.5 (A); 12 (rows); 17 constraint 9; 19 if all tiles; `docs/isa.md`; a DECISIONS entry; version 0.15, ISA version 5 | 0.25 d | 0.25 d |
| Encoding table | `tools/keyer_isa.py`: 4 rows with a fixed t / w and a k operand stored as k - 1 (a new operand kind) for A, 8 rows for B; `decode`; both headers regenerated | small | small |
| Assembler, disassembler | derived from the table; the k - 1 operand; their tests | with the table | with the table |
| Golden model | independent rewrite by the golden-model subagent, both tile kinds if all tiles | 0.25 d | 0.25 d |
| `tools/keytiming.py` | `ANCHORS = ("SETT", "SETD", "WAITD")` gains instructions that are anchor and pin event at once: the largest tool change; 394 pytest cases today (VERIFICATION) | 0.5 d | shares A's |
| Directed ISS tests | 3a had 53; here on time, late, k, timer off, wrap, soft reset in the completing cycle, stop while blocked, pin classes, open-drain | about 30 | about 40 |
| Lockstep (cocotb) | a directed file per addition; `test_lockstep_random_programs` must keep the new words out of any comparison against the keyer-s0 netlist | 0.25 d | 0.25 d |
| Lineage | `formal/lineage/gen.py` assumption A11 = constraint 9 and its selftest; all tiles: a second patch in `formal/legacy_s0/` and the assumption in `fix.sh` | 0.25 d | shares A's |
| Core formal | T1, T4, T5 name the new forms (exact completion rule, who may write `DEADLINE`); T9 and D1 hold as they are; `run_core_pdr.sh` | 0.25 d | shares A's |
| Mutation | `keyer_core.v` (and `keyer_s0_core.v`): every new case item is a mutant; the last run's survivors were all untested case items, so expect a round of directed tests on every tile | 0.5 d + 1 run | 0.5 d + 1 run |
| Layout evidence | one `gds` + precheck + gl_test, Magic, `pdn_check` under the merge rule; then the confirmation run on master | 2 runs | same runs |

Totals: A alone about 2 session-days, B alone about 2.5, both together about
3 (they share the wait logic, the lineage constraint, the formal properties and
the runs); tile 0 only saves about a quarter of a day (no `legacy_s0` patch).
CI, wall time: `check` twice (8 h), `gds` twice (5 to 6.5 h), mutation once
(5 h, up to 80 runner-hours), Magic and `pdn_check`: about 16 hours with
nothing failing. Firmware: nothing has to be ported, the old encodings are
untouched (proved). If ported, 71 programs have a site for A, 71 for B, 99 for
either; each port moves its edges by one slot against the tick and has to pass
its judge and `--check-timing` again.

```sh
python3 review/p2/idioms.py             # the site counts; 71 / 71 / 99 from review/p2/idioms_by_program.csv
git diff --stat keyer-s4 origin/s3a -- src formal tools/keyer_isa.py     # 3a's footprint
```

#### Verdict

**A, tick-timed pin writes: worth having if there is another layout run, in all
three tiles.** About 1.3k um^2 by the recipe for three tiles (2k in a layout,
0.2% of the cells), 3.7 um^2 per firmware word saved, no flop, and it is the
commonest two-word sequence in the catalogue. It takes one slot out of every
timed edge: a timer-paced clock goes from clock / 8 to clock / 4 unrolled and
from clock / 10 to clock / 6 in a loop, and adf435x's bit from 16 cycles to
12. The risk is timing, not area: the pin strobe now hangs on the `WAITD`
comparator, the path D-034 was made for, and moves from 83% to 93..99% of the
worst path before layout. It should close with more than 2 ns in hand, but
only a `gds` run shows it, and it does nothing for the three programs at the
memory limit.

**B, pin shifts: second, and only on top of A.** About 2k um^2 by the recipe
for three tiles alone, 0.9k more than A when added to it (2,205 against
1,339), for 183 more words: 4.7 um^2 per word on top of A, 7.5 alone. It is what
takes a timed data bit from three slots to one (30 Mbit/s unrolled, 15 Mbit/s
in a loop, against 10 and 7.5 today), which is the only one of the two that
opens a new rate class. It adds ten times the gates of A (245 against 26), four
sub-opcodes of the six left in major D, twice the directed tests, and 30 of its
183 sites are loop rewrites, not replacements. The main risk is verification
time before the deadline, not silicon.

#### C, `LDM rd, rs` (rough, not synthesised)

Not sketched: no time after A and B. From the structure in TOP2.md: two flops
(a pending bit per thread), one more source on the tile's memory-address mux
(9 bits, on the path into the SRAM address, +3.88 ns slack in `review/p1/SECTION.md`'s reading of the layout), one
more source on the register write data (16 bits, the SRAM output, which is
already the worst path's start), and a new row in 2.1's fetch-validity rule.
My estimate is 100 to 200 cells, 1.5k to 3k um^2 in tile 0, the smallest of the
three in gates and the largest to verify: it is the only one that touches the
memory port, needs the capture and replay engines and the host port in its
tests, and a formal property that the other thread's fetch is never displaced.
An estimate from reading, with no script behind it.

## 4. Reading as a judge

Read 2026-12-23 as a judge with twenty minutes would: someone who knows
digital design, wire protocols and Tiny Tapeout, has never seen this
repository, and checks a handful of claims. Nothing in the project was
changed. Files of this part: `review/p4/` (this section, two checking
scripts, five assembly snippets, and `dayone_info.log`, the output of the
datasheet replay of 4.3).

**What was read, and at which commit.**

| Document | Ref | Note |
|---|---|---|
| README draft | `origin/readme` fde73b6, `README.md` (171 lines) | master's README (102 lines) and `origin/fw`'s (113 lines) are two other texts; three READMEs exist today |
| Datasheet | `docs/info.md`, blob aafa080 | the same blob on master, `keyer-s5`, `origin/readme`, `origin/fw`, `origin/qa` |
| ISA reference | `docs/isa.md`, blob c306c80 | the same blob on all five refs |
| Quickstart | `origin/fw` c622f4d: `tools/quickstart.py`, `tools/test_quickstart.py` | presented only in `origin/fw:README.md:23-32`; not in `info.md`, `DAY_ONE.md`, `BENCH.md` or the `readme` draft |

`git rev-parse --short origin/readme:README.md keyer-s5:docs/info.md origin/fw:docs/info.md keyer-s5:docs/isa.md origin/fw:docs/isa.md`
prints `9081ff4 aafa080 aafa080 c306c80 c306c80`.

**Count.** About 165 claims of fact were checked against the repository
(README draft about 45, `info.md` about 75, `isa.md` about 35, the
quickstart about 10). About 125 hold. 41 findings follow: 26 in the main
table, 15 minor. What held is listed after the findings, so the table is
not read as the whole picture.

**Conventions for the commands.** Run from the repository root. `$T5` and
`$TF` are scratch copies of the frozen tree and of the firmware branch:
`mkdir -p $T5 $TF && git archive keyer-s5 | tar -x -C $T5 && git archive origin/fw | tar -x -C $TF`.
The "Cmd" column names a reproducer in section 4.2, which gives the
command and what it printed here.

### 4.1 Findings, most serious first

Severity: **Wrong** (the repository contradicts it), **Unbacked** (nothing
in the repository shows it), **Misleading** (true in a sense a judge will
not take it in), **Missing**, **Unclear**, **Minor**. `R:` is
`origin/readme:README.md`, `I:` is `docs/info.md`, `A:` is `docs/isa.md`.

| # | Severity | Where | Claim (quoted) | What the evidence says | Cmd | Fix, one line |
|---|---|---|---|---|---|---|
| 1 | Missing | R:6, R:140, R:53-118 | "[First paragraph: Ahan writes this.]" | The draft is not finished. The two paragraphs a judge reads first (what Keyer is and why; how it was made and how AI was used, which the post asks for, FACTS C6) are placeholders, and eight `[re-count]` marks stand where the utilisation, the protocol counts, the test count, the fuzz cycles and the mutation result go. QA's re-count on the frozen tree has seven of the eight (75.9 %; 103 protocols at `keyer-s5` or 105 on `fw`; 57 or 59 of tier 2; 111 cocotb tests in 21 modules; 7.75 billion cycles; 35 of 106 at gate level). The mutation figure is not counted yet. | K1 | Fill from `origin/qa:docs/NUMBERS.md`, "Re-count on the frozen tree"; decide which `fw` commit ships before filling the protocol counts. |
| 2 | Wrong | R:125-126 | "HDCP failed its hidden tier 2 test and was withdrawn." | It passed its hidden test, 17 of 17 on the first hand-in. It was withdrawn because the HDCP specification says implementing it needs a licence (`origin/fw:docs/PROTOCOLS.md:124`). On `origin/readme` and `keyer-s5` the row still says `pass` and `fw/hdcp.s` and its judge are still in the tree, so on the branch the sentence sits on it is wrong twice. | K2 | "One protocol withdrawn: HDCP passed its test and was taken out because its specification requires a licence." Ship a tree without `fw/hdcp.s` and `tools/judges/test_judge_hdcp.py`. |
| 3 | Wrong | R:127-129 | "No CRC hardware. ... CRCs are left to the firmware." | The serializer computes CRC-5 (receive), CRC-16 and CRC-32 in hardware and appends the CRC to a frame (`src/keyer_ser.v:126-256`; `I:129-134` says so). What was dropped (D-101 2) is a separate CRC unit that firmware could use for other polynomials. The README's own "Limitations" undersells the chip and contradicts the datasheet. | K3 | "No general CRC unit: the serializer does USB's CRC-5 and CRC-16 and Ethernet's CRC-32 for its own frames; every other CRC (CAN's CRC-15, 1-Wire, ...) is computed in firmware." |
| 4 | Wrong | I:71-75, R:38-40 | "flips a UART bit or NACKs an I2C byte" | Both sentences give the I2C NACK as a result of pass-through inversion. The repository's own fault matrix rules that out: "the pass-through drives push-pull and carries one direction, so it cannot sit in-line between two ends that both drive" (`docs/faults.md:56-60`), and lists the I2C controller as n/a. The NACK that is tested (`tools/test_fw_xbar_v2.py:225`) is a third tile on a shared wired-AND bus that holds SDA low through the first address bit (`fw/i2c_meddle.s:8-12`): the target misreads the address, and it works only for addresses from 0x40 up. | K4 | Keep "flips a UART bit" for pass-through; give the I2C case its own sentence under the shared-bus bullet, with the address limit. |
| 5 | Wrong | I:202 | "automatic retransmission, error counters and bus-off" | `fw/can.s:36-38` (the same on `origin/fw`): "Not implemented: remote frames ..., overload frames, error frames for CRC errors ..., error counters and bus-off." The row also omits that the node runs at 250 kbit/s only ("the fastest standard rate that fits", `fw/can.s:30-31`), does not resynchronise inside a frame (clocks must agree to about 0.1 %, `fw/can.s:32-35`), and is exactly 256 words. | K5 | Replace with what the header says: "active error flag; no error counters, bus-off, remote or overload frames; 250 kbit/s; hard sync only". |
| 6 | Wrong | A:1, A:3, A:23, A:210, A:259, A:334-358, A:366-372 | "Keyer ISA, version 0.3 (draft, not yet frozen)" | The chip is frozen, the encoding table says version 4, and the contract is at 0.14.1. The document describes one 512-word core: the word "tile" does not occur in it. Two of the chip's three cores are ISA version 3 with 256 words, an 8-bit PC, `JMPR rs[7:0]` and two-byte `CAP_BUF`/`REP_BUF` (SEMANTICS 19, lines 1500-1512); isa.md gives the 512-word values only ("256 before ISA version 4" reads as history). Section 7 still lists "Open questions before freezing v1.0" (`DELAY` semantics, a `WTA` instruction). | K6 | Retitle "ISA version 4 (tile 0) and 3 (tiles 1 and 2), frozen"; add a four-line table of what differs per tile; delete section 7. |
| 7 | Wrong | I:164 | "The full map is in `docs/isa.md` section 6." | isa.md section 6 ends at 0x16. The six front-end registers (CORESEL 0x70 to LOOP 0x75), without which a host cannot reach tiles 1 and 2, pass a pin through or loop one back, are in `info.md` (prose) and SEMANTICS 16.2 and 18 only. | K6 | Add 0x70-0x75 to isa.md's table, or point at SEMANTICS 16.2 and 18. |
| 8 | Wrong | `origin/fw:tools/quickstart.py:61,337`; `origin/fw:README.md:23-29` | "Try it in one minute, with Python alone" | Both commands work as printed (2.6 s and 5.7 s, Python 3.9.6, nothing installed). But they run the model at 12 MHz, not the chip's 60 MHz, and nothing in the README says so. At the chip's clock the headline demo fails: `quickstart.py flip --clock 60e6` exits 2 with "tile 1 did not land the flip at (39703, 521) (got (39704, 522))". The bit period is 521 cycles (odd) and a thread acts every 2 cycles, so the flip is one cycle late and one cycle long; the script demands an exact match. Its comment (line 337) says the offsets were "measured ... at 12 and 60 MHz". `tools/test_quickstart.py` never runs 60 MHz. 50 MHz works (434 cycles, even). | K7 | Accept a flip within one slot (2 cycles) of the bit, default to 60 MHz or say why 12, and add a 60 MHz case to the test. |
| 9 | Wrong | I:224-226 (and master `README.md:81-82`) | "bounds, for every timed wait of every program" | On the frozen tree the checker exits 1 on three of 123 programs: `i2c_slave.s`, `usb_hid_keyboard.s` and `usb_ls_device.s` (computed jumps it cannot bound); two of them are in the datasheet's own firmware table. On `origin/fw` all 129 exit 0, because 38 programs carry 77 `; timing:` waivers: a written reason stands in for the bound, and four computed jumps are still reported "not bounded". | K8 | "bounds every timed wait it can follow; N waits carry a written waiver with a test (list)"; merge `fw`'s waivers before quoting the claim. |
| 10 | Misleading | R:28-30, I:39-41 | "Every instruction takes exactly one slot of its thread" | isa.md:14-17 says the opposite for 24 of the 98 instructions: the waits, FIFO and serializer transfers and `WAITD` hold the thread until their condition is met, and `DELAY n` takes 1 + n slots. "No stalls" also has one exception in the contract (a thread started in a cycle whose fetch an engine used first executes two cycles later, SEMANTICS 2.1). | K9 | "Every instruction that does not wait takes exactly one slot; a wait takes a whole number of slots and nothing else can delay a thread." |
| 11 | Misleading | I:51-53 | "the pad can never be driven high (proved formally)" | True of a tile's pin unit. At the pad it has an exception the sentence does not give: a `uio` pin with pass-through enabled is driven push-pull with the source's level whatever its mode (`src/keyer_xbar.v:84`, `uio_oe = thru or ...`; SEMANTICS 18.2 and 18.4: "a `uio` pad driven high has exactly one owner or is passed through"). "Safe by construction" holds only while the host leaves PASS off for that pin. | K10 | Add "unless the host passes another pin through to it (PASS)". |
| 12 | Misleading | R:48-50, I:144-148, I:208-209 | "Tile 0 receives a 10BASE-T frame ... into program memory" | Four limits are not in either document. (a) A frame must fit the words left after the firmware, one word a byte: at most 454 bytes with the 58-word echo program (the test uses 448); a standard frame is up to 1518, and a longer one "is not echoed" (`fw/eth_10bt_echo.s:22-26`). (b) Every 802.3 figure the firmware and its model use is unverified against the standard: 11 of the 14 E rows of FACTS say "unverified", and both firmware headers say "UNVERIFIED ... could not be fetched"; CLAUDE.md requires the file that uses such a fact to say so, and info.md does not. (c) At 60 MHz the link pulse is 67 ns, "short of the nominal 100 ns" (`fw/eth_10bt_tx.s:21-23`). (d) No figure is given for the clock offset or jitter the receiver tolerates. The comparator, line driver and magnetics are outside the chip (info.md says so at lines 208 and 462; the README says only "through a comparator"). | K11 | State all four next to the claim; call it "10BASE-T line coding, frames up to 454 bytes, simulated against our own model of 802.3". |
| 13 | Unbacked | R:90-94 | "protocols pass hidden tests (judges) written from the protocol" | The sentence cannot be evaluated as written. "Hidden" (hidden from the agent that wrote the firmware, not from the reader: the tests are in `tools/judges/`), "judges" (also the reader's own title), "tier 1 pool" (the 45 sigrok decoders that read logic lines and pass six rules; 23 excluded, `docs/heldout.md:82-108`) and "tier 2" (sigrok's stacked decoders: device and upper-layer protocols on top of UART, SPI, I2C, 1-Wire, `docs/catalogue.md:202-206`) are not defined and not linked. So 59 of the "105 protocols" are layers above a wire protocol the chip already had. Where they passed is not said: on the Python model at 60 and 50 MHz; on the RTL, 26 of the 45 tier 1 rows and 38 tier 2 rows ran with the clock set below 60 MHz. "Pre-registered" rests on push times in the private repository, which the cleaned-up release will not show. | K12 | Three sentences with links: what the pool is and what was excluded, what tier 2 is, where each pass was run; count the tiers separately in the headline. |
| 14 | Wrong | I:259-260; `docs/VERIFICATION.md:864-868`; `docs/SUBMISSION.md:213,259` against R:111-114 | "No board has run the chip yet (DECISIONS D-035)" | The four documents disagree. The README draft says the demo ran on a Tang Primer 25K with the single-tile chip; `docs/BENCH.md` is that bench and `WORKLOG.md:847-866` records the evening ("On the bench: `selftest passed, ISA version 3`"). VERIFICATION says "no firmware has run against hardware and no hardware bring-up is planned" and SUBMISSION says "No board has run the design". The FPGA run is real evidence (at 50 MHz, one tile) and the README mentions it only under Limitations, with no link to BENCH.md. | K13 | One sentence everywhere: "run on an FPGA (Tang Primer 25K, one tile, 50 MHz, docs/BENCH.md); the three-tile chip and silicon: not yet." |
| 15 | Misleading | R:97-99 | "Formal proofs cover the FIFO, the pin unit, the core, ..." | For the core the proofs are of the timer, the control rules and the thread select (`docs/VERIFICATION.md:31`; info.md:226-228 says "the core's timer and control rules"). The datapath and the instruction semantics are not proved, and "the host interface and the top level have no formal properties" (`docs/VERIFICATION.md:869-870`). | K14 | Use info.md's wording, and name what has no proof. |
| 16 | Misleading | R:37-38, I:71-72 | "with exactly two clocks of latency" | Exact in the cycle model. For a real, asynchronous edge it is 1 to 2 clock periods (16.7 to 33.3 ns, mean 24.9) plus the pads, as `origin/fw:docs/LATENCY.md` measures on the RTL; the signal is re-sampled at 60 MHz, so every passed edge carries up to 16.7 ns of jitter. The documents give no highest rate a passed signal survives, and do not say the pass-through is one-directional and push-pull. | K15 | "re-sampled at 60 MHz: 1 to 2 clocks behind the input (17 to 33 ns), one direction, push-pull"; link LATENCY.md once it is merged. |
| 17 | Missing | README, info.md | (no table of rates) | The post names "common UART rates, SPI modes 0-3, I2C at 100 and 400 kHz" as a good target (FACTS C17). The datasheet shows I2C at 90 to 100 kHz only (no 400 kHz figure: the number does not occur in info.md), bit-banged SPI in mode 0 only, at most clk/20 to clk/30 (2 to 3 MHz), with other modes only on tile 0's serializer, CAN at one unstated rate, and no UART range. A judge's first question, "which protocols, how fast, against what the standard asks", has no one place that answers it. | K16 | One table: protocol, role, rate at 60 MHz, the standard's rate, the test that shows it. |
| 18 | Unbacked | A:302-304 | "F / 4 = 15 Mbit/s at 60 MHz" | `WRC` + `WAITD 1` alone sends no data: each bit must first be shifted into C. The repository's own timing check rejects the shortest data loop (`SHR`, `WRC`, `WAITD 1`, `DJNZ`) at a period of 4 cycles: "LATE ... 4 slots of 2". A loop reaches F / 8 = 7.5 Mbit/s; unrolled (three slots a bit) F / 6 = 10 Mbit/s. No test runs 15 Mbit/s. | K17 | "7.5 Mbit/s in a loop, 10 Mbit/s unrolled", or show the program that does 15. |
| 19 | Wrong | `info.yaml:6` | "Two-thread pin-oriented CPU that bit-bangs UART, SPI, I2C" | This is the line Tiny Tapeout shows in its index. The chip is three such CPUs with a crossbar, capture and a serializer. `info.yaml` is in the frozen set (a change starts a `gds` run), so this is a candidate for the next layout run, not a docs edit. | K18 | Change it in the same commit as any other change that re-hardens. |
| 20 | Unbacked | R:85-89, R:1, R:148 | "The frozen commit's evidence run meets setup and hold" | The claims are true of run 51012864700 (setup +9.517 / +7.617 / +2.079 ns, hold +0.053 / +0.223 / +0.498 ns, 0 slew, 0 cap, LVS 0, precheck 10 of 10). But the README names no run; that run was on `h3` 384d9a0 (same `src/` tree as the frozen commit) in the private repository; and the badges and the `gds` link point at the Actions of whatever repository the README is in. A judge in the new repository sees that repository's runs only. D-101 6 already says so ("Nothing in the new repo claims evidence that only the old repo can show"). | K19 | Name the run and its commit; run `gds`, `check` and `test` in the public repository on the submitted commit before the README says "meets". |
| 21 | Missing | R:130-134; root of the tree | "Power-grid evidence is our own." | Two files at the repository root are not this project's: `librelane_plugin_sram_pdn.py` and `odb_stripes.py` come from Tiny Tapeout's SRAM example and say in their headers that they derive from another entrant's repository (Apache-2.0). `docs/AREA.md:12-17` says the first block dimensions were taken from another entrant's published notes. Neither is in the README, which says only that the evidence is "our own". The headers attribute correctly; a judge who finds them unannounced will wonder what else was borrowed. (Only this repository's own headers were read.) | K20 | One line under "How it was made": what is third-party, from where, under what licence. |
| 22 | Unclear | R:23 and R:26; I:10; R:90 | "three small processors (tiles)" two lines after "in 8x4 tiles" | "Tile" is Tiny Tapeout's unit of area and Keyer's name for a core, in adjacent sentences; the quickstart says "core" and has to explain ("a tile is one of the chip's three cores"). "Judge" is both a hidden test and the reader. Project-internal names appear undefined in judge-facing text: "tag `keyer-s0`" (R:33, R:99, I:30), "section 19", seven DECISIONS numbers in the datasheet, "evidence run", "tier 1 pool", "slot" (defined only in isa.md). | K21 | Call the processors "cores" everywhere; call the tests "hidden tests"; move tag names and decision numbers to VERIFICATION.md. |
| 23 | Unclear | R:31-32, I:11 | "on the chip's 24 pins" | 24 pin numbers exist; five belong to the host interface (SCK, MOSI, CS_n, MISO, IRQ). Firmware has 19: 8 bidirectional, 5 input-only, 6 output-only (`info.yaml`, I:179-185; NUMBERS R4 has the same caveat). | K22 | "19 pins for firmware (8 bidirectional, 5 inputs, 6 outputs) beside the 5 of the host SPI". |
| 24 | Unclear | R:41-43 | "record its pins as timestamped entries in program memory" | Four pins of one group at a time; at most 511 entries (255 on tiles 1 and 2) less the firmware's words; the engine needs the memory port in the slots of a thread that is not running, so a tile running two threads cannot capture ("capture overflows after two queued entries", `docs/CAPTURE.md`); a gap over 4095 cycles (68 us) costs an entry, so a 9600-baud line uses one per bit. | K23 | "four pins at a time, up to 511 edges, on a tile with one thread free". |
| 25 | Missing | R:60-81 | "In simulation, with Python 3, Icarus Verilog and cocotb" | No time and no versions. `python3 -m pytest tools/ -q` took 41 min on CI and `check_all.sh` about four hours (`docs/VERIFICATION.md:17-20`); the README gives both as if they were quick. The Python version is not stated (CI uses 3.11 and 3.12, `docs/SETUP.md` 3.13; the suite does collect on macOS's 3.9.6: 3,047 tests in 3.4 s). `tools/dayone/run.py` needs the `micropython` binary. `docs/SETUP.md` is not linked. The one path that does take a minute, `origin/fw`'s quickstart, is not in this draft. | K24 | Put the quickstart first; give each other command its time and its prerequisites; link SETUP.md. |
| 26 | Wrong | `docs/VERIFICATION.md:874-877`; `docs/AREA.md:7-8`; `docs/SUBMISSION.md:3-8` (all linked from R:104, R:148, R:153) | "its evidence runs ... are pending" | The three documents the README sends a judge to are behind the freeze: VERIFICATION says the H3 fix's runs are pending (they ran: 51012864700) and gives s3b's counts; AREA's opening paragraph says "The merged design uses 21.3%" (it is 75.9 %); SUBMISSION quotes run 50219179772. | K25 | One truth pass on the frozen tree after the README's numbers are filled. |

**Minor (15).**

| # | Where | What | Cmd |
|---|---|---|---|
| m1 | A:14-17, A:71-74, I:95-98 | isa.md's list of blocking instructions omits the ten serializer ones (`SERTX` ... `SERIC`). "Every blocking instruction has a timeout form" is false for `WAITD`, `DELAY`, `SERI` and `SERIC`; info.md's "every ... serializer wait has a timeout form" misses `SERI`/`SERIC`. | K6 |
| m2 | A:193-206 | The assembler's alias `JR` (= `RET`) is not documented; the other four aliases are. | K6 |
| m3 | R:10-17 | The README's source carries working comments (`<!-- AHAN: ... -->`, `<!-- N:R1, R2 -->`) and cites `docs/NUMBERS.md`, which is not in the tree (it is on `qa` only). Anyone who opens the raw file sees them. | K26 |
| m4 | I:277-280 | "one board measured +92 ppm. 10BASE-T asks for tighter than that (... +-100 ppm)": +92 is inside +-100. The point (other boards will differ) is in FACTS C15, not in the sentence. | `sed -n 277,280p docs/info.md` |
| m5 | A:288-291 against I:376-378 | isa.md: "The bit edge lands on the timer tick". info.md's own capture shows bits of 520 or 522 cycles for a period of 521: with an odd period the edge moves to the thread's next slot. isa.md should say "within one cycle". | `sed -n 376,378p docs/info.md` |
| m6 | R:160, I:189-190 | "Every file takes its clock from `CLK_HZ`": 4 of the 123 files define none (`capture_demo.s`, `i2c_meddle.s`, `spi_ser_master.s`, `spi_slave.s`; they are clock-independent). | K27 |
| m7 | R:27-28, I:43-44 | "98 instructions in one 16-bit format": the width is one, the formats are sixteen (isa.md section 3). The 98 counts ten timeout forms and eight branch conditions as instructions. Say "98 mnemonics, all 16 bits wide". | K6 |
| m8 | I:212-213 | "lists every protocol written for the chip": eight firmware files are not in PROTOCOLS.md, among them `eth_10bt_echo.s` (the 10BASE-T receive the README headlines) and `spi_ser_master.s`. | K28 |
| m9 | I:30-34, I:48-50, I:228-230 | The datasheet is 4,431 words, and proof lineage (which tile equals which tag under which decision) sits in "How it works". A user of the chip needs none of it; it hides the three sentences that say what the chip is. | `wc -w docs/info.md` |
| m10 | I:395-397, I:408 | Step 5 records 0x75 entries at word 0x8B: the layout for a 256-word tile, on tile 0, which has 373 words free. Harmless; a reader checking 139 + 117 = 256 will ask why. | - |
| m11 | `origin/fw:README.md:31-32` | The playground: "then serve `site/`" gives no command, and the page loads Pyodide from a CDN, so it needs a network. `python3 tools/playground.py build` works (27 entries, 0.5 s). Not opened in a browser here. | K7 |
| m12 | `origin/fw:tools/quickstart.py` | Each run writes `keyer_quickstart[_flip].vcd` into the current directory, the repository root as the README has it; `.gitignore` covers `test/*.vcd` only, so a judge's clone turns dirty. | K7 |
| m13 | I:149-152, R:46-47 | "15 MHz at T = 2", "a fast SPI master": MISO timing rests on the pad round trip, which FACTS C24 records as an estimate ("these aren't measured numbers"). | `grep -n "^. C24 " docs/FACTS.md` |
| m14 | R:8 | "a cleaned-up release of a private development repository": the documents lean on tags (`keyer-s0`), DECISIONS numbers and run ids. Each must exist in the release or the sentence that cites it has no evidence. | - |
| m15 | R:155-164 | The layout table omits `fpga/`, `synth/`, `scripts/` and `docs/BENCH.md`, `docs/heldout.md`, `docs/catalogue.md`, `docs/faults.md`: the evidence for the FPGA demo, the protocol pool and the bit-flip matrix is not reachable from the README. | K26 |

### 4.2 Reproducers (command, and what it printed here)

```
K1  git show origin/readme:README.md | grep -n 're-count\]\*\*\|writes this'
      -> 10 lines: 6, 53, 88, 90, 92, 97, 100, 102, 118, 140
    git show origin/qa:docs/NUMBERS.md | sed -n '/^## Re-count on the frozen tree/,/^## Disagreements/p'
      -> the table of values, row by row; "Not yet counted" for mutation

K2  git show origin/fw:docs/PROTOCOLS.md | grep -n hdcp | cut -c1-330
      -> 124: ... fail | other: the HDCP specification says implementing it requires a licence ...
         (F-013; it had passed 17 of 17 on hand-in 1) | (removed, F-013) ...
    git ls-tree --name-only origin/readme fw/ tools/judges/ | grep hdcp
      -> fw/hdcp.s   tools/judges/test_judge_hdcp.py
    git show origin/readme:docs/PROTOCOLS.md | grep -c 'hdcp. | .i2c. | pass'      -> 1

K3  grep -n -i crc src/keyer_ser.v | head -12
      -> 7: "CRC-5 (receive) and CRC-16 / CRC-32"; 126: reg [31:0] crc_m; 127: reg [4:0] crc5;
         161: poly_m = crc32 ? 32'hEDB88320 : 32'h0000A001; ...
    sed -n 129,134p docs/info.md      -> "... CRC-5 (receive check), CRC-16 and CRC-32 ... the engine appends the CRC"

K4  sed -n 56,60p docs/faults.md
      -> "2. Shared lines are not applicable. ... the pass-through drives push-pull and carries
         one direction, so it cannot sit in-line between two ends that both drive"
    sed -n 1,12p fw/i2c_meddle.s
      -> "A third core on a shared I2C bus ... MODE 1, NACK: holds SDA low through the first
         address bit. The master sends that bit as 1 (every 7-bit address from 0x40 up) ..."
    grep -n "i2c_master" docs/faults.md     -> 261: | I2C controller (`fw/i2c_master.s`) | - | n/a | ... (rule 2) |

K5  sed -n 36,38p fw/can.s ; git show origin/fw:fw/can.s | sed -n 36,38p
      -> "; Not implemented: remote frames ..., overload frames, error frames for CRC errors
         (the receiver withholds the ACK instead), error counters and bus-off."   (both refs)
    python3 tools/keyerasm.py fw/can.s -o /dev/null | head -1     -> 256 words (50% of 512)

K6  python3 review/p4/check_isa_md.py
      -> keyer_isa.py: 98 instructions, 5 aliases
         isa.md section 4: 102 mnemonics found
         in the table, not in isa.md : []
         aliases not in isa.md       : ['JR']
         in isa.md, not in the table : []
         sub-opcode/blocking mismatches: 0
         blocking in the table (24): DELAY POP POPT PUSH PUSHT SERI SERIC SERRX SERRXT SERTX
           SERTXC SERTXCT SERTXT SERWT SERWTT WAITD WT0 WT0T WT1 WT1T WTF WTFT WTR WTRT
         blocking instructions section 1 does not name: ['SERI', 'SERIC', 'SERRX', 'SERRXT',
           'SERTX', 'SERTXC', 'SERTXCT', 'SERTXT', 'SERWT', 'SERWTT']
         ISA_VERSION in the table: 4 | isa.md title: # Keyer ISA, version 0.3 (draft, not yet frozen)
    grep -c -i tile docs/isa.md              -> 0
    grep -c "0x7[0-5]" docs/isa.md           -> 0
    sed -n 1500,1512p docs/SEMANTICS.md      -> the 256-word tile: 8-bit PC, JMPR rs[7:0], two-byte CAP_BUF, ID byte 3
    sed -n 366,372p docs/isa.md              -> "## 7. Open questions before freezing v1.0" and four open items

K7  see the walk-through, section 4.3

K8  cd $T5 && for f in fw/*.s; do python3 tools/keyerasm.py $f --check-timing -o /dev/null >/dev/null 2>&1 || echo $f; done
      -> fw/i2c_slave.s  fw/usb_hid_keyboard.s  fw/usb_ls_device.s      (3 of 123 exit 1)
    cd $T5 && python3 tools/keyerasm.py fw/usb_ls_device.s --check-timing -o /dev/null | head -1
      -> usb_ls_device.s: 3 WAITD checked, 2 faults (2 computed jumps, 2 not bounded)
    cd $TF && (same loop)                    -> nothing (129 of 129 exit 0)
    cd $TF && grep -l '; timing:' fw/*.s | wc -l ; cat fw/*.s | grep -c '; timing:'    -> 38 ; 77
    cd $TF && python3 tools/keyerasm.py fw/usb_ls_device.s --check-timing -o /dev/null | head -1
      -> usb_ls_device.s: 3 WAITD checked, 0 faults (2 computed jumps, 2 not bounded)

K9  sed -n 14,18p docs/isa.md      -> "Every instruction completes in exactly one slot, except the blocking instructions ..."
    (the count of 24 blocking instructions is K6's)

K10 sed -n 84p src/keyer_xbar.v    -> assign uio_oe[p]  = thru | (multi ? |(o & oe & ~out) : |(o & oe));
    sed -n 1430,1433p docs/SEMANTICS.md   -> "`uio` p: `uio_oe[p] = 1` and `uio_out[p] = xs(c)[src] XOR b(c)`"

K11 sed -n 22,26p fw/eth_10bt_echo.s
      -> "CAP_BUF  base BUF, length LEN (at most the free words after this program; one word per
         byte, the FCS included) ... A frame longer than LEN bytes is not echoed."
    python3 tools/keyerasm.py fw/eth_10bt_echo.s -o /dev/null | head -1    -> 58 words   (512 - 58 = 454)
    grep -n "^LEN" tools/test_fw_eth_10bt_echo.py                          -> 35: LEN = 448
    grep '^| E[0-9]' docs/FACTS.md | grep -c unverified                    -> 11   (of 14 E rows)
    sed -n 3,6p fw/eth_10bt_tx.s     -> "The 802.3 figures in this header ... are UNVERIFIED against the standard"
    sed -n 21,23p fw/eth_10bt_tx.s   -> "the link pulse is then 4 cycles, 67 ns ... but short of the nominal 100 ns"

K12 sed -n 82,108p docs/heldout.md        -> the 23 excluded decoders and why (9 already in fw/, 3 over 8 pins, 2 by rate, ...)
    sed -n 202,206p docs/catalogue.md     -> "Tier 2: the stacked decoders ... the device protocols over I2C, SPI and UART"
    git show origin/fw:docs/PROTOCOLS.md | awk -F'|' 'NR>=37 && NF>10 && $5 ~ /pass|fail/ {n++; if ($8 ~ /RTL [0-9]|250 kHz|RTL and bench/) m++} END {print n, m}'
      -> 45 26      (tier 1 rows; those whose RTL run used a clock below 60 MHz)
    git show origin/fw:docs/PROTOCOLS.md | awk -F'|' 'NR>=37 && NF>12 && $6 ~ /pass|fail/ {n++; if ($9 ~ /RTL [0-9]|250 kHz|RTL and bench/) m++} END {print n, m}'
      -> 61 38      (tier 2 rows and the HID row)
    git show origin/fw:docs/FACTORY.md | sed -n 28,35p     -> the one pass with a rate caveat: spdif, 46.9 kHz frames at 60 MHz

K13 grep -n "No board has run" docs/info.md docs/SUBMISSION.md     -> info.md:259, SUBMISSION.md:213, :259
    sed -n 864,868p docs/VERIFICATION.md      -> "no firmware has run against hardware and no hardware bring-up is planned (D-035)"
    sed -n 847,850p WORKLOG.md                -> "## 2026-12-14 (evening 1 on the bench, BENCH 2) ... On the bench: `selftest passed, ISA version 3`."
    sed -n 12,17p docs/BENCH.md               -> "The Dock runs the core on its 50 MHz crystal."

K14 sed -n 31p docs/VERIFICATION.md | cut -c1-200     -> "| 5 | Formal | ... | FIFO, pin unit, core (timer, control, thread select), ..."
    sed -n 869,870p docs/VERIFICATION.md              -> "The host interface and the top level have no formal properties"

K15 git show origin/fw:docs/LATENCY.md | sed -n 43,47p
      -> "| pad to pad, pass-through (ui7 to uio0) | 2 | 10,000: 2 cycles 10,000 | 1.0002, 1.9996, 1.4948, 0.2868 | 16.7, 33.3, 24.9, 4.8 |"
    git cat-file -e origin/readme:docs/LATENCY.md     -> fails: the page is on fw only

K16 grep -c 400 docs/info.md                 -> 0
    sed -n 21,24p fw/i2c_master.s            -> "Standard mode ... about 96 and 97 kHz; I2C_Q = 50 gives ~300 kHz at 60 MHz"
    sed -n 1p fw/spi_master.s ; sed -n 20p fw/spi_master.s
      -> "; SPI master, mode 0 (CPOL=0, CPHA=0), MSB first, one thread."  /  .assert SPI_HALF >= 10 ("SPI_HZ above clk / 20")
    grep -n "CAN_BPS" fw/can.s | head -1     -> .equ CAN_BPS, 250000   (not in info.md)

K17 python3 tools/keyerasm.py review/p4/snip/fast.s --check-timing -o /dev/null
      -> fast.s: 1 WAITD checked, 1 fault
           LATE               line 6 (waitd 1): 4 slots of 2, period 4, from line 6 (waitd 1)
    python3 tools/keyerasm.py review/p4/snip/fast2.s --check-timing -o /dev/null
      -> fast2.s: 2 WAITD checked, 0 faults     (WRC + WAITD 1 with no data shifted in: the only form that fits)

K18 grep -n description info.yaml    -> 6: description: "Two-thread pin-oriented CPU that bit-bangs UART, SPI, I2C and more ..."

K19 sed -n 980,994p docs/AREA.md     -> "Run 51012864700, 2026-12-22, commit 384d9a0 (`h3` ...)" and the figures quoted in the row
    python3 scripts/gds_report.py 51012864700 --dir $RUN      (the coordinator's copy of its output agrees: utilisation 75.9 %,
      setup +9.517 / +2.079 / +7.617, hold +0.053 / +0.498 / +0.223, LVS 0, max slew 0, max cap 0, precheck all pass)

K20 sed -n 5,6p librelane_plugin_sram_pdn.py ; sed -n 1p odb_stripes.py     -> the two attribution lines
    sed -n 12,17p docs/AREA.md                                             -> "taken from the published research notes of the parallel entry ..."
    git show origin/readme:README.md | grep -c -i "sram-example\|third"     -> 0

K21 git show origin/readme:README.md | sed -n 21,27p      -> "in 8x4 tiles" (line 23), "three small processors (tiles)" (line 26)
    grep -o 'D-[0-9]\{3\}' docs/info.md | wc -l ; grep -c keyer-s0 docs/info.md      -> 7 ; 2

K22 sed -n 179,185p docs/info.md ; sed -n 41,69p info.yaml     -> 8 uio, ui[2:0] host SPI, ui[7:3] inputs, uo[1:0] MISO and IRQ, uo[7:2] outputs

K23 sed -n 13,26p docs/CAPTURE.md ; sed -n 54,61p docs/CAPTURE.md
      -> one nibble of pins at a time; idle entries past 4095 cycles; "With both threads running, capture overflows after two queued entries"

K24 sed -n 16,20p docs/VERIFICATION.md       -> "about four hours on a GitHub runner ... its pytest step alone 41 min"
    cd $T5 && python3 -m pytest tools/ -q --collect-only -p no:cacheprovider | tail -1      -> 3047 tests collected in 3.39s   (Python 3.9.6)
    grep -n "python-version" .github/workflows/check.yaml .github/workflows/test.yaml       -> '3.12', '3.11'

K25 sed -n 874,877p docs/VERIFICATION.md ; sed -n 7,8p docs/AREA.md ; sed -n 3,8p docs/SUBMISSION.md

K26 python3 review/p4/check_paths.py origin/readme README.md
      -> README.md @ origin/readme: 49 distinct links/paths, 6 not found in the tree
         (five GitHub-relative badge and Actions links, and line 11: docs/NUMBERS.md)
    python3 review/p4/check_paths.py keyer-s5 docs/info.md docs/isa.md      -> 19 and 6 paths, 0 not found
    git show origin/readme:README.md | grep -c "fpga\|BENCH\|heldout\|catalogue\|faults\|SETUP"     -> 0

K27 cd $T5 && for f in fw/*.s; do grep -q -i -E '^\s*\.equ\s+CLK_HZ\s*,\s*60000000' $f || echo $f; done
      -> fw/capture_demo.s fw/i2c_meddle.s fw/spi_ser_master.s fw/spi_slave.s     (no CLK_HZ at all; the other 119 default to 60 MHz)

K28 cd $T5 && for f in fw/*.s; do b=$(basename $f .s); grep -q -- "$b" docs/PROTOCOLS.md || echo $b; done
      -> bitflip capture_demo eth_10bt_echo fault_at i2c_meddle melody song spi_ser_master
```

### 4.3 The quickstart, followed as a newcomer

From a clean copy of `origin/fw` (c622f4d) made with `git archive`, system
`python3` (3.9.6, `/usr/bin/python3`), no virtualenv, nothing installed for
it. The only instructions are `origin/fw:README.md:23-32`.

| Step | Command (in the copy's root) | Outcome |
|---|---|---|
| 1 | `python3 tools/quickstart.py` | exit 0 in 2.6 s. "Keyer quickstart: fw/uart.s on the three-core golden model, 12,000,000 Hz, 115200 baud (104 cycles a bit)"; the line decodes to 'Hello Keyer!'; core 2 received it; "OK"; writes `keyer_quickstart.vcd` (2.3 kB) in the current directory; prints the next command. |
| 2 | `python3 tools/quickstart.py flip` | exit 0 in 5.7 s. Flips the stop bit of byte 6 ('K'), draws the clean and the flipped frame as two rows of characters, "CAUGHT: core 2's receiver reported the corrupted byte to the host." Writes `keyer_quickstart_flip.vcd`. This is a good demo: three cores, the crossbar and the flip in one screen. |
| 3 | `python3 tools/quickstart.py flip --bit 3` | exit 0. 'Hello Ceyer!', "SILENT: the byte changed and nothing reported it", with the reason. Good. |
| 4 | `python3 tools/quickstart.py --clock 60e6` | exit 0 in 6.9 s; 73,772 cycles. |
| 5 | `python3 tools/quickstart.py flip --clock 60e6` | **exit 2**: "quickstart: tile 1 did not land the flip at (39703, 521) (got (39704, 522))". The chip's own clock, the flag the help text offers. Finding 8. |
| 6 | `python3 tools/quickstart.py flip --clock 50e6` | exit 0 in 13.3 s (434 cycles a bit, even). |
| 7 | `python3 tools/quickstart.py flip --clock 60e6 --baud 9600` | did not finish in 120 s; stopped by hand. No progress line while it runs. |
| 8 | `python3 tools/playground.py build` | exit 0 in 0.5 s, "27 entries -> site/playground/catalogue.json". "then serve `site/`": no command given; the page loads Pyodide from a CDN. Not opened in a browser here. |

What a newcomer is not told: why 12 MHz (the chip is 60); that "core" in the
output is "tile" in every other document; that the run is the Python model
and not the RTL (the first output line says "golden model", the README
says "the repository's own assembler and golden model", which is enough
for a reader who knows the term); that two `.vcd` files are left in the
repository root; how to open them (it names GTKWave and Surfer, which is
enough). Nothing failed for want of a package or a Python version.

For comparison, the `readme` draft's "How to try it" (R:60-81) on the
frozen tree: `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing`
prints "uart.s: 4 WAITD checked, 0 faults" and four `ok` lines at once.
`python3 tools/dayone/run.py --check-doc docs/info.md` (MicroPython 1.29.0
from Homebrew) replays the datasheet's five steps against the model and
ends "5 steps, 92 s, PASS": every console block of info.md's "How to test"
matches what runs. The full `pytest tools/` and `cd test && make` were not
run (shared machine; CI times in K24).

### 4.4 What held

So the findings are read in proportion: these were checked and are right.

- **The ISA table.** All 98 mnemonics of isa.md section 4, their
  sub-opcodes and their blocking marks equal `tools/keyer_isa.py` (K6); the
  sixteen format rows of section 3 equal its `FIELDS`; the status word
  equals SEMANTICS 11; the 23 register addresses of section 6 equal
  `src/keyer_host.v:86-92`. The four recipes of section 5 assemble and pass
  the timing check as written (`review/p4/snip/uart_tx.s`, `rx.s`,
  `timeout.s`); 521 and 0.03 % are right.
- **The datasheet's numbers.** Word counts (uart 37, i2c_master 139,
  pca9571 56, usb_ls_device 253, eth_10bt_tx 88, eth_10bt_echo 58,
  spi_ser_master 28) by assembling each; `eth_10bt_tx.s` refuses 50 MHz
  with the message the datasheet describes; dividers 521 and 434; receiver
  entry 0x0F; USB 40 cycles a bit exact and 33 at 50 MHz, 1.0 % off; the
  I2C listing's 92 kHz inside "90 to 100"; the GPIO map equals FACTS T8;
  the pin table equals `info.yaml` and the top level's header; the five
  console steps replay (4.3).
- **The README draft's structure.** A "Limitations" section that says "No
  silicon yet", that the current chip has not run on an FPGA, that
  gate-level simulation is partial and that one proof has an assumption is
  what a sceptical reader wants to find, and most entries will not have
  one. All 43 in-tree paths it names exist on its branch. The hardening
  sentence is true of run 51012864700 (K19).
- **Links.** Every path info.md (19) and isa.md (6) name exists at
  `keyer-s5` (K26).

### 4.5 What a judge takes away after twenty minutes

The judge opens the README and meets a placeholder where the pitch should
be, then a dense and competent list: three two-thread cores, a crossbar
that passes a pin through and flips bits on the way, capture and replay, a
serializer for USB and 10BASE-T, 60 MHz, a Limitations section that is
more candid than most. They form a good opinion of the engineering and a
poor one of the finish: eight `[re-count]` marks, no picture of the chip,
no table of rates, and a vocabulary ("tile", "judge", "tier 1 pool",
"tag keyer-s0", "evidence run", decision numbers) that belongs to the
team. They cannot tell from the page what "105 protocols" means, and when
they learn that 59 are device protocols layered on SPI, I2C and UART and
that the passes are in simulation, they discount the number more than it
deserves, because nobody told them first. They spot-check five claims.
Two of the easiest to check are wrong against the repository's own files:
"No CRC hardware" (the datasheet lists three CRCs) and the CAN node's
"error counters and bus-off" (its header says not implemented); a third,
HDCP, is wrong about why it left. They open isa.md and read "version 0.3
(draft, not yet frozen)" above a description of a single 512-word core
with open questions at the end. If they try the chip, the README draft
offers a 41-minute test suite; the one-minute quickstart that would have
won them over is on another branch, runs at 12 MHz without saying why,
and fails at 60. Net: a strong design and an unusually deep verification
record, presented as an internal working state. The risk is not that the
judge disbelieves the big claims. It is that three small wrong ones, found
in the first ten minutes, make them stop trusting the rest, in an entry
whose whole case is that every claim has a reproducer.

**The five changes that would most improve the impression.**

1. **One finished README, with the quickstart at the top.** Merge the
   three READMEs; Ahan's two paragraphs; the re-counted numbers; the
   Python-only quickstart as the first command, fixed to run at 60 MHz
   (finding 8); one block diagram; one table of rates (finding 17).
2. **Correct the five statements the repository contradicts**: HDCP (2),
   "No CRC hardware" (3), the I2C NACK by pass-through (4), CAN's error
   counters (5), "No board has run" (14). Each is a one-line edit.
3. **Make isa.md describe the frozen chip** (6, 7, m1): version 4 and 3,
   a short table of what tiles 1 and 2 do differently, the six front-end
   registers, no "draft" and no open questions.
4. **Put each limit beside its headline** (10, 11, 12, 16, 23, 24):
   waits are not one slot; open-drain is safe unless PASS drives the pin;
   10BASE-T frames up to 454 bytes with unverified 802.3 figures and
   outside analogue parts; pass-through is 1 to 2 clocks, one direction,
   push-pull; 19 pins for firmware; capture is four pins and needs a free
   thread. A judge who finds a limit stated trusts the claim next to it.
5. **Explain the protocol evidence in three sentences with links** (13,
   m15): the pool is sigrok's logic-level decoders under stated rules with
   the exclusions listed; tier 2 is the stacked decoders and is counted
   apart; each pass ran on the model at 60 and 50 MHz and on the RTL,
   where the clock was often lowered. Link `heldout.md`, `catalogue.md`,
   `faults.md` and `BENCH.md`, and use plain words for "judge" and "tile".

### 4.6 Not checked

- The full `pytest tools/`, `cd test && make`, the formal proofs, yosys and
  `scripts/check_all.sh` were not run (shared machine; their results are
  taken from `docs/VERIFICATION.md`, `origin/qa:docs/NUMBERS.md` and the
  coordinator's copy of `gds_report.py`'s output for run 51012864700).
- No GitHub run was opened; run ids are quoted from AREA.md, HANDOFF.md
  and NUMBERS.md. The mutation campaign on the frozen tree has no result
  yet, so R:100-101 could not be checked at all.
- Nothing outside the repository was fetched. Claims about the
  competition post, Tiny Tapeout, the demo board, USB and 802.3 were
  checked against the FACTS rows only, and a row marked "verified" was
  taken as such.
- The browser playground was built but not opened.
- No step of info.md's "How to test" was run on a board; the five steps
  were replayed against the model with `tools/dayone/run.py`.
- `docs/DAY_ONE.md`, `docs/BENCH.md`, `docs/SERIALIZER.md` and
  `docs/CAPTURE.md` were read only where one of the four documents cites
  them.
- No other competition entry was read. Finding 21 quotes this
  repository's own file headers and AREA.md.
