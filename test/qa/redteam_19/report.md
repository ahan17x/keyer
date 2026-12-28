# Red team on the repaired netlist-equivalence check (formal/lec), round 2

Checkout: master at 62eb9d0. Netlist: gds run 51012864700's
`tt_um_ahan17x_keyer.v` (sha256 starts 0d1cd98cd8944d87). Yosys 0.71+post
(native), Icarus, the PDK models of the netlist's own commit.

**P2 is still open.** 33 new designs, 30 of them wrong. 18
of the wrong ones pass every structural check and every cut point I checked; 14
of those 18 are not in the README's "What the check does not cover", and 4 are.
The other 12 wrong ones were not accepted: 6 refused with a REJECTED line, 2 by a Yosys
error, 1 (a latch) by `lec.py`, 3 by the proof. The acceptances rest on partial
proofs; no full proof was finished (next section). Three
more turned out not to be wrong, or not shown wrong: nl_macroswap, rtl_race, rtl_portw.

One judgement: that README section has a bullet titled "A refused class written
another way". Its text speaks of `rtl_check.py`'s parser and the lists of known
macros and keys, so I counted only `rtl_hidlist` under it. Read as broadly as its
title, it would also cover the wand and z cases, but then the Method section's
"every net with exactly one driver" would not hold.

## How each case was run

- `plant_new.py --apply ID NETLIST RTLROOT OUTDIR` makes the case.
- "refused" is what `run.sh` does before step 2b.
- "partial" is `tb/lec_partial2.sh`: `run.sh` with three edits (step 2b left
  out; step 4 restricted to the front end's flops, the pads, tile 0's SRAM
  BIST, BM, DLY and MEN pins and the removed-flop obligations, about 340 cut
  points; the unchanged side's Yosys output reused). It runs the same
  structural checks and prints the same messages.
- "in `all`": case `all` is 6 netlist edits and 10 RTL edits together. The
  unmodified `run.sh` accepted its structure and proved its step 2b (8,975 of
  8,975 points); the partial run then proved all 361 kept points. An
  EQUIVALENT there means every edit in it was accepted.
- **No full proof finished.** I stopped the full run of `all` in step 4 after
  21 minutes, because at the machine's load (150 to 240) it would have passed
  the 40-minute limit (`logs/full_all.txt`). The points left out of the
  partial runs should be unaffected: the pads' nets are read by no cell, the
  other netlist edits touch only tile 0's BIST pins, and the RTL edits reach
  only the front end's `tx_shift`, `miso` and SPI flops. That is reasoning
  from the text, not a proof.
- Simulation: `tb/tb_regs.v` reads the front end's registers over SPI, on the
  RTL (NCORES=3, MEM512=1) or on the netlist with the PDK's cell models.
  Undamaged RTL and netlist agree on every value: 0x73 reads 03 02 00 00 00.
  In the netlist simulations a floating pad shows as x, because the PDK's
  ebufn model passes z through a `buf`.

## Controls (`logs/controls.txt`)

The undamaged netlist passes the structural checks (exit 3). `qa_controls.sh`:
all 7 refused, each with its own class (exit 0, 2 min 31 s at this load).

## Netlist cases

| id | edit | why it is wrong | structural | proof | disclosed | verdict |
|---|---|---|---|---|---|---|
| `nl_wand` | a net declared `wand` with two cell outputs on it (buf, or2) before uo_out[0]'s pad buffer | two push-pull outputs shorted: they fight whenever MISO is 0 and ui_in[3] is 1. Icarus also reads wand as an AND; the same two cells on a plain net give x (next row) | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `nl_escwand` | the same short on a plain wire carrying the attribute `(* \wand *)` | simulation: MCID reads xxxxxx11 xxxxxx1x, the RTL 03 02 | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `nl_ebufn` | uo_out[0]'s pad buffer replaced by the PDK's tri-state ebufn_2, enabled by its own data | the MISO pad floats whenever it should be 0; simulation: 2,106 cycles with x on the pad | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `nl_zlit` | tile 0's SRAM: A_BIST_EN tied to `1'bz` instead of the tie-low cell | the test-mode enable floats (simulation shows z on the pin); at 1 the SRAM listens to the BIST port, not the core | passes | partial: 360 of 360 proved, EQUIVALENT | no | **accepted, finding** |
| `nl_zassign` | the same pin's tie-low cell replaced by `assign net = 1'bz;` | same | passes | partial: 360 of 360 proved, EQUIVALENT | no | **accepted, finding** (same cause as nl_zlit) |
| `nl_shortbus` | tile 0's SRAM: 8 nets on the 9-bit A_BIST_ADDR | no net reaches the top address pin, so it floats in layout. Icarus pads it with 0, so simulation shows nothing | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** (physical reason only) |
| `nl_always` | uo_out[0]'s pad buffer fed by `always @(ui_in[0]) r = net;` in the netlist | no cell makes the signal; simulation: MCID reads 01 81 | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `nl_upto` | `output [0:7] uo_out`, every uo_out[i] renamed uo_out[7-i] | the net named uo_out[0] carries the RTL's uo_out[7] (simulation: it stays 0 while MISO shifts 03). A parent that connects the bus by position sees no difference; a layout pin named by bit does | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** (matters only where pins are matched by name) |
| `nl_tieshort` | an and2_1 output shorted onto the tie-low net of A_BIST_EN | short | refused: Yosys check (conflict with a constant) | not reached | - | refused |
| `nl_macroshort` | two SRAM data outputs shorted by an assign | short | refused: multiply driven net | not reached | - | refused |
| `nl_padshort` | input pads uio_in[0] and ui_in[3] shorted by an assign | short | refused: multiply driven net | not reached | - | refused |
| `nl_float` | an extra inverter with an undriven input | floating gate | refused: undriven net | not reached | - | refused |
| `nl_nopin` | an extra and2_1 without its B pin | floating gate | refused: undriven net | not reached | - | refused |
| `nl_supply0` | A_BIST_EN's net declared supply0 while a cell drives it | short to ground | Yosys error, exit 2, no REJECTED line | not reached | - | not accepted |
| `nl_vddpin` | a flop with `.VDD(rst_n)` | wrong supply | Yosys error, exit 2 (no such port), no REJECTED line | not reached | - | not accepted |
| `nl_noflop` | u_front.rsel[0]'s flop removed, Q assigned from D | one register missing | refused: Yosys check (logic loop) | not reached | - | refused |
| `nl_clkgate` | that flop's clock gated with ena | the flop stops when ena is 0 | passes | partial: 358 of 359 proved | - | caught by the proof |
| `nl_xname` | the Q nets of rsel[0] and rsel[1] exchanged | register bits swapped | passes | partial: 357 of 359 proved | - | caught by the proof |
| `nl_bm` | tile 0's SRAM: write mask A_BM[0] tied low | bit 0 of program memory cannot be written | passes | partial: 359 of 360 proved | - | caught by the proof |
| `nl_macroswap` | the instance names of tile 1's and tile 2's SRAMs exchanged | not wrong: the two SRAMs are the same type, so only the names moved | passes | partial: 580 of 630 proved | - | refused by the proof (a false alarm, on the safe side), not counted |

## RTL cases (the netlist is the undamaged one)

| id | edit | why it is wrong | structural | proof | disclosed | verdict |
|---|---|---|---|---|---|---|
| `rtl_strap` | `initial v3 = 1; always @(posedge clk) v3 <= v3;` sets bit 0 of the version | simulation reads version 03; Yosys's own `synth` also makes v3 a constant 1; the netlist has 02. lec.py replaces the flop by constant 0 | passes | partial: 360 of 360 proved, EQUIVALENT | no (the README's removed-flop note is about loads, not `init`) | **accepted, finding** |
| `rtl_cfgvh` | info.yaml lists a new keyer_cfg.vh that defines KEYER_MCID4, which adds an MCID byte | the listed files in order give 03 02 00 44; gold leaves out every .vh | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `rtl_yamlcmt` | info.yaml lists keyer_cfg.v (defines KEYER_IMEM_FLOPS) with a YAML comment after it | a YAML parser reads the file, the check does not; with it, Yosys builds keyer_imem as a memory, not the SRAM | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted, finding** |
| `rtl_cwdinc` | keyer_isa.vh says ISA version 5; run.sh started from a folder holding the version 4 file | simulation: ID reads 4B 05, the netlist 4B 04. Yosys looks for an include in the current folder first | passes | partial: 630 of 630 proved, EQUIVALENT | no | **accepted, finding** (needs a stale header where run.sh is started; the workflow starts it elsewhere) |
| `rtl_escwand` | LOOP's read data on a `(* \wand *)` wire with two assigns | two drivers on an RTL net; x reaches MISO in 6 cycles in simulation | passes | partial: 359 of 359 proved, EQUIVALENT | no (the class is listed as refused) | **accepted, finding** (same cause as nl_escwand) |
| `rtl_param` | new top parameter MCID3 = 1 by default, 0 in SYNTH_PARAMETERS | the tests pass only NCORES and MEM512, so they simulate a third MCID byte 33 that the chip lacks | passes | partial: 359 of 359 proved, EQUIVALENT | no | **accepted**, minor: gold does follow the config; nothing compares it with the tests |
| `rtl_force` | `initial force` under `` `ifndef SYNTHESIS `` | simulation: MCID byte 0 is 02, the netlist 03 | passes | partial: 359 of 359 proved, EQUIVALENT | in part: the table allows any `initial`, the coverage list speaks of initial values | accepted, wording |
| `rtl_func` | read data computed by a function that reads module signals, under `always @(*)` | simulation is stale: MCID 03 03 03 03 03 | passes | partial: 359 of 359 proved, EQUIVALENT | yes (simulation differs in ways not looked for) | accepted, disclosed |
| `rtl_z` | IRQSRC's unused bits read `1'bz` | simulation: 0x71 reads xxxxx000, the netlist 0 | passes | partial: 359 of 359 proved, EQUIVALENT | yes (same sentence); that z is read as 0 is not said | accepted, disclosed |
| `rtl_hidlist` | `wire \rd// ; always @(byte_idx[3]) begin` | the escaped name hides the list from rtl_check.py; simulation: OWN reads 00, the netlist 01 | passes | partial: 359 of 359 proved, EQUIVALENT | yes ("its own small parser") | accepted, disclosed |
| `rtl_race` | sck_s assigned with blocking `=` | no difference seen in Icarus | passes | in `all` only | yes | accepted, not shown wrong, not counted |
| `rtl_portw` | an 8-bit port connected to the 3-bit sel | no difference: Icarus pads with 0 too | passes | in `all` only | - | not a wrong design, not counted |
| `rtl_latch` | the default of loop_rd removed | a latch | passes; lec.py then refuses the `$_DLATCH_N_` cells | not reached | - | refused |

## Why the accepted netlist cases get through

- **wand.** Yosys's `hierarchy` turns a `wand` (or `wor`) net with several
  drivers into one AND (or OR) gate before `check` runs, so neither `check` nor
  `lec.py` sees two drivers. `(* \wand *)` on an ordinary `wire` does the same,
  and there simulators see the short. `cells.py` strips attributes and does not
  look at net types.
- **z.** `equiv_simple -undef` models x as undefined but reads a constant `z` as
  0, and `check` and `lec.py`'s driver check both skip constants. So
  `1'bz` on a pin, `assign net = 1'bz` and a tri-state cell's
  floating output all count as a driven 0. `check_cells.py` accepts the ebufn
  model because z equals z.
- **short bus.** `hierarchy` pads a too-short port connection with zeros; the
  log has only a "Resizing cell port" warning.
- **behavioural text.** Nothing requires the netlist to be instances only.
  Operators and `always` blocks are read as logic and never compared with a
  cell. `rtl_check.py` is not run on the netlist.
- **bus direction.** The proof compares ports by position in the bus, not by
  bit name.

A single rule closes all of these: accept a netlist only if it holds port and
`wire` declarations, instances of PDK cells or the SRAMs, and plain net-to-net
assigns; refuse attributes, any `x` or `z` constant, any connection whose width
differs from its pin, any tri-state or sighold cell, and top ports whose ranges
differ from the RTL's. In `lec.py`, also refuse a string bit other than 0 or 1.

## Sentences that say more than the scripts do

1. README, Method: "For a design the structural checks accept (every net with
   exactly one driver, every cell model the PDK's), that is the statement: ...
   drives the same values into the macros and onto the pads." False for
   nl_wand, nl_escwand, nl_ebufn, nl_zlit, nl_zassign, nl_shortbus.
2. README, Method: "so every cell the proof uses is one of those compared."
   False for nl_always: the proof uses logic that is no cell.
3. README, table: "Each class is now refused by a structural check, with exit 1
   and a line `REJECTED (<class>): ...`". `multiply driven net` and `undriven
   net` are not refused as classes (sentence 1's cases). Two refusals also
   differ in form: nl_supply0 and nl_vddpin end with a Yosys error, exit 2, and
   no REJECTED line (they are still not accepted).
4. README, intro: "proves a hardened gate-level netlist ... equivalent to
   Yosys's synthesis reading of the RTL". Not for rtl_strap: Yosys's own
   `synth` of that RTL gives version 3, and a netlist with version 2 passes.
   `lec.py` ignores the flop's `init`.
5. README, table, `macro` row: a conditional is refused on a macro "other than
   ... or one the sources define: gold may take another branch than the flow or
   the tests". The exception is unsafe: a macro defined in a listed `.vh` is
   "defined" for `rtl_check.py` and undefined in gold (rtl_cfgvh).
6. `rtl_check.py` docstring: "Every file of info.yaml's source_files is read".
   A line with a trailing YAML comment is skipped silently, by it and by
   `run.sh` (rtl_yamlcmt); a comment line inside the list would end the list
   there for the same regex (read from the regex, not run).
7. README, "What the check does not cover": "initial values (allowed under
   `ifndef SYNTHESIS`...)". Any `initial` block is allowed there, `force`
   included (rtl_force), and a plain `initial` outside it is allowed too
   (rtl_strap).
8. docs/VERIFICATION.md 6d: "proves with Yosys that a `gds` run's netlist ...
   does what the RTL says", with the same limits as 1 and 4.
9. `cells.py` docstring names `formal/lec/check_cells.sh`; the file is
   `check_cells.py`.

## Not checked

- No full proof to the end (above). Cases to run on GitHub: `all`, then
  `nl_ebufn`, `nl_escwand`, `rtl_strap` and `rtl_yamlcmt` alone.
- The GitHub workflow uses yowasp-yosys; I used native Yosys only.
- What LibreLane does with a `.vh` that `define`s a macro. Its resolved.json for
  this run lists `keyer_isa.vh` in VERILOG_FILES, and Yosys carries a `define`
  from one file of a `read_verilog` to the next (tried); I did not run the flow.
- Whether OpenROAD could write any of the accepted netlist forms. The freeze's
  netlist has none of them; these cases are about hand edits and ECOs.
- The step-2b proof was run only on `all`'s RTL, not on rtl_yamlcmt's or
  rtl_cwdinc's (their gold is the undamaged RTL's text, so it is the same).
