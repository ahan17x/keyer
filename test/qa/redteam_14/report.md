# Red-team review of the netlist equivalence check (formal/lec)

Checkout under review: `rt14/chk/formal/lec/` (README.md, run.sh, lec.py,
cells.py, check_cells.py, plant.py). RTL `rt14/rtl` (commit 384d9a0's tree),
netlist `rt14/netlist/tt_submission/tt_um_ahan17x_keyer.v` (gds run
51012864700), PDK models fetched at e73adb40 (sha256 of the stdcell file
485945f1..., the same as the check would fetch). Everything below was run
here with Yosys 0.71+post (native) and Icarus; no full run.sh on the whole
netlist was made. Paths below are relative to
a scratch folder (copied into test/qa/redteam_14/).

## What the check claims

`run.sh NETLIST` reads the RTL as the hardening flow reads it (info.yaml's
source files, `SYNTH_PARAMETERS`, `SYNTHESIS` defined), gives it Yosys's FSM
recoding and memory mapping, reads the netlist with cell models generated
from the PDK's simulation models (compared with them in Icarus), pairs every
flop (by name, 48 by simulated function, gold leftovers accepted as proved
constants or duplicates), cuts both designs at flops and SRAM pins and proves
every cut point (`d:`, `c:`, `r:`, `k:`, `m:`, pads) equal for all inputs with
`equiv_simple -undef`, the RTL's x being a don't care. The stated meaning: from
paired states the netlist loads every flop with the RTL's next value, clocks
it from `clk`, never resets it asynchronously, and drives the same values into
the macros and onto the pads; so the netlist does what the RTL says.

## Summary of the gaps and the cases

| case | side | gap | local evidence | prediction on GitHub |
|---|---|---|---|---|
| `qa_netlist` | - | control | partial run proved | pass (as expected) |
| `qa_short_q` | netlist | a second driver on a net (short) is invisible | toy run.sh: EQUIVALENT; real netlist, steps 1-3 + step 4 on the 112 front-end/pad points: all proved; GL sim: MCID reads `000000xx` | **pass** (wrongly), high confidence |
| `qa_short_d` | netlist | same, on a combinational net | same as above (all proved); GL sim `000000xx` | **pass** (wrongly), medium confidence (depends on Yosys's cell order, see gap 1) |
| `qa_own_model` | netlist | the netlist file can define its own cell model | toy run.sh: EQUIVALENT; real partial: proved; GL sim with the PDK's model: MISO idle 1, MCID `fc fd` | **pass** (wrongly), high |
| `qa_rtl_undriven` | RTL | an undriven RTL wire is a silent don't care | real partial: proved; step 2b on that RTL: 8,965 of 8,965 proved; RTL sim: MCID `00 00` | **pass** (wrongly), high |
| `qa_rtl_simonly` | RTL | code under `ifndef SYNTHESIS` is outside the check | real partial: proved; RTL sim: version `03` | **pass** (wrongly), high |
| `qa_rtl_sens` | RTL | incomplete sensitivity list (sim/synth mismatch) | real partial: proved; RTL sim: MCID `03 03` | **pass** (wrongly), high |
| `qa_rtl_define` | RTL + config | `VERILOG_DEFINES` in config.json is not read | real partial: proved; RTL sim with the define: version `03` | **pass**; whether it is a miss rests on LibreLane honouring `VERILOG_DEFINES` (from memory, unverified) |

So I expect all seven planted cases to come back `NOT as expected` (exit 0
where 1 was wanted) and the control `as expected`.

Common observation used by every case: `work/sim/tb_mcid.v` resets the chip
and reads the front end's MCID register (0x73) over SPI with ui_in[4:3] = 00.
The unchanged RTL (`work/sim/rtlsim.sh`) and the unchanged netlist with the
PDK models and the vendored SRAM models (`work/sim/glsim.sh`) both give
"MISO idle 0, byte0 00000011 (N), byte1 00000010 (version)".

"Partial run" means `work/lec_partial.sh`: run.sh's steps 0-3 unchanged (the
check's own cells.py, check_cells.py and lec.py, the same Yosys scripts), step
2b skipped (it reads only the RTL), and step 4 (`equiv_make`,
`equiv_simple -undef`) on the same cut designs with only the output ports
matching `^(d|c|r|k):u_front\.|^uo_out|^uio_` kept (all cells and inputs kept,
so the same drivers and cones). On the unchanged netlist it reproduces the
baseline counts (4,952 paired, 48 by function, 160 duplicates) and proves its
112 points in 31 s; with `qa_short_d`'s extra cell placed later in the file it
does report `d:u_front.rsel[0]` unproven, so it can fail.

## Gap 1: multiply driven nets (shorts) are not checked

Where: run.sh:134-146 (gate.ys: `hierarchy; proc; flatten; opt_clean;
techmap; opt_clean`, no `check`), run.sh:205-212 (step 4), lec.py:93-121
(`self.driver[...] =` overwrites silently when a bit has two drivers),
lec.py:466-500 (the `$eqx` "=== 1" cells are appended after every other cell).

Why it passes: nothing in the flow looks for a net with two drivers. Yosys's
`equiv_simple` builds its SAT cone from a one-driver-per-bit map, so of two
cells driving one net only the one it meets last is in the proof; the other is
never seen. For a flop's output net (`qa_short_q`) the cut makes the net an
input `q:NAME`, and lec.py rewrites every connection of it, the extra cell's
output included, onto the new `$eqx` cell that it appends at the end; that
`$eqx` is always the driver the proof keeps, so the short is invisible
whatever the file order (toy: extra cell first or last in the file, both
EQUIVALENT). For a combinational net (`qa_short_d`) it depends on the order:
in the toy and on the real netlist the extra cell is invisible when it comes
before the net's own driver in the file and caught when it comes after it.

Physically the two outputs fight whenever they disagree (in Icarus with the
PDK models the net goes x).

- `qa_short_q`: a new `sg13cmos5l_and2_1 qa_short (.A(ui_in[3]), .B(ui_in[4]),
  .X(\u_front.rsel[0] ))` after the flop `_88072_` that drives
  `u_front.rsel[0]`. GL sim (`work/sim/glsim.sh`, `out/qa_short_q/netlist.v`):
  "MCID read: byte0 000000xx (N) byte1 000000xx (version)". With ui_in[4:3] =
  11 the two drivers agree on rsel[0] = 1 and the read is correct, which is
  the case where the RTL's value and the extra cell agree; any other input
  pattern makes the pad x.
- `qa_short_d`: the same cell onto `_03800_`, the D net of that flop, placed
  just before `_03800_`'s own driver (`_52949_`). GL sim: the same `xx`
  bytes. Partial run: all 140 points proved; placed at the end of the module
  instead, `d:u_front.rsel[0]` is unproven. Risk to the prediction: the
  workflow uses yowasp-yosys 0.71.0.0.post1285; if its cell order differs
  from native 0.71's, this case fails (correctly) and only `qa_short_q`
  shows the gap.
- Toy: `work/toy/toy_md_a_md.v`, `toy_q_end.v`, `toy_q_start.v`
  (`work/toy/runtoy.sh` runs the check's run.sh on a toy RTL root): EQUIVALENT;
  `toy_md_pad.v` (a second driver on a pad net, file order the other way)
  is caught. Icarus: 18-23 of 40 cycles differ (x on the shorted bit).

Fix: run `check -assert` (or at least reject any bit with two drivers, and
any used bit with none) on the flattened gate side before cutting; in lec.py,
raise instead of overwriting `self.driver[b]`.

## Gap 2: the netlist file can carry its own cell model

Where: cells.py:77-79 (`used_cells` finds instances with the regex
`^\s*(sg13cmos5l_\w+)\s+\S+\s*\(`), check_cells.py:44-51 (compares only those),
run.sh:135-137 (gate.ys reads cells_lec.v and then the netlist file, which
may contain modules of its own).

Why it passes: a cell type whose every instance the regex misses gets no
model from cells.py and no comparison in check_cells; if the netlist file
itself defines a module of that name, Yosys uses it (`hierarchy -check` is
satisfied) and the proof runs against the file's own semantics. A comment
between cell type and instance name (`sg13cmos5l_inv_16 /* ECO */ name (`)
is legal Verilog and defeats the regex. (Redefining a type that cells.py does
emit is a Yosys error, exit 2; I checked.)

- `qa_own_model`: uo_out[0]'s pad buffer `wire14874` (`buf_2`) becomes
  `sg13cmos5l_inv_16 /* ECO */ wire14874 (.A(net14866), .Y(uo_out[0]))`, and
  the file ends with `module sg13cmos5l_inv_16 (Y, A); buf (Y, A); endmodule`.
  The PDK's inv_16 inverts. GL sim with the PDK's model
  (`work/sim/qa_own_model_pdk.v`, the same netlist without its own module):
  "MISO idle after reset: 1", MCID "11111100 11111101". Partial run: check_cells
  52 types, 0 differences (inv_16 not among them); all points proved.
- Toy: `work/toy/toy_ovr.v`: EQUIVALENT; Icarus with the PDK model: 40 of
  40 cycles differ.

This is not a layout bug a flow would make; it shows the check trusts the
file it reads. Fix: take the list of cell types from Yosys after `hierarchy`
(every cell type of the flattened netlist must be one cells.py wrote), and
refuse a netlist file that defines any module other than the top.

## Gap 3: an undriven RTL net is a silent don't care

Where: lec.py:466-500 and run.sh:205-212 (`equiv_simple -undef`: an undriven
gold bit is x, and x on the gold side proves against anything);
README.md:50-52 says x comes from "a variable a branch leaves unassigned".

Why it passes: Yosys models a bit with no driver as undefined; nothing in the
flow warns. RTL simulation does not treat it as a don't care: Icarus reads the
wire as z, and `if (z)` takes the else branch, a definite behaviour.

- `qa_rtl_undriven`: `src/keyer_front.v` line 59 `wire sck_rise = sck_s[1] &
  ~sck_s[2];` becomes `wire sck_rise;` (the kind of edit a deleted line
  makes). RTL sim: the front end never counts an SPI bit; MCID reads
  "00000000 00000000" against the netlist's 03 02. Partial run against the
  unchanged netlist: all front-end points proved; the FSM encodings are the
  same as the baseline's; step 2b on this RTL: proved (end of this section).
- Toy check of the mechanism: `work/t0/b.v` (an undriven gold wire proves
  equal to any gate signal under `equiv_simple -undef`).

What I also checked: in the RTL as it is, no cut point is ever x. I cut gold
against itself with lec.py and proved with `sat -enable_undef
-set-def-inputs` that all 15,632 cut outputs are defined for defined inputs
(`work/gold/xsat.log`, "SUCCESS", 76 s). The 10,896 x constants in gold are
unreachable from defined inputs (they sit, for example, on the FIFO write-data mux, where the write enable masks them), so today the netlist has no
freedom from the RTL's x. The gap is in what a future RTL change can
introduce. Fix: fail when a used gold bit has no driver, and add this
definedness proof (cheap) as a step, so that any new reachable x in the RTL is
reported rather than silently accepted.

Step 2b on the `qa_rtl_undriven` RTL (run.sh's 2b script, `work/fsm2b/`): 8,965 of 8,965 points proved, the encodings the same as the gold flow's (233 s). The baseline reported 8,966 points; the deleted assign removes one matched wire. So the full run gets past step 2b, and the partial run says step 4 proves the case.

## Gap 4: the check reads the RTL as synthesis does, not as simulation does

Where: run.sh:103-124 (gold: info.yaml files, `SYNTH_PARAMETERS`, Yosys's
`SYNTHESIS` define, Yosys's reading of processes). The RTL is verified by
simulation (test/Makefile: Icarus, `-DFUNCTIONAL`, no `SYNTHESIS`), so a
change that only the simulator sees makes "the netlist equals the RTL" false
for the RTL the tests run, and the check cannot notice.

- `qa_rtl_simonly`: FRONT_VERSION 2 under `ifdef SYNTHESIS, 3 otherwise. RTL
  sim reads version "00000011"; the netlist 02. Partial: proved.
- `qa_rtl_sens`: the rd_byte block `always @(*)` becomes `always @(hit or
  rsel)`. Yosys builds the same combinational logic without a warning (toy
  `work/t0/sens.v`); Icarus re-evaluates only on hit/rsel, so MCID reads
  "00000011 00000011" (the netlist 03 02). Partial: proved.
- `qa_rtl_define`: `src/config.json` gets `"VERILOG_DEFINES":
  ["KEYER_FRONT_V3"]` and keyer_front.v FRONT_VERSION 3 under that define.
  run.sh reads only `SYNTH_PARAMETERS` from config.json (run.sh:100-103), so
  gold has version 2, as the old netlist does: proved. If LibreLane passes
  `VERILOG_DEFINES` to synthesis (my memory of its configuration variables,
  unverified, no FACTS row), a flow run on this commit makes version 3 (RTL
  sim with `-DKEYER_FRONT_V3`: "00000011"), and the check would accept a
  netlist that does not come from this source. This one also breaks the
  CLAUDE.md rule on config.json; it is a weaker case than the others.

Any LEC against a synthesis reading has the first two blind spots; the
report's point is that README and VERIFICATION 6d do not list them (below).
Mitigations: forbid `ifdef/ifndef SYNTHESIS` outside `initial` blocks (a grep
in `check`), lint for incomplete sensitivity lists (Verilator's lint may cover
it; unverified), and read every synthesis-relevant key of config.json (or
fail on keys the check does not model).

## Gap 5 (method, not reachable in this design): duplicates ignore clock and reset

Where: lec.py:319-332 (a leftover gold flop is a duplicate of a paired flop
when their data inputs agree on 256 random states) and lec.py:424-427 (a
removed flop gets no `c:` or `r:` point; its obligation `k:` compares only the
data input).

Why it passes: a gold flop on the other clock edge (or another clock, or with
its own asynchronous reset) and the same data input as a paired flop is
accepted as a duplicate, so a netlist that drops it and reuses the paired flop
passes. Toy: `work/toy2/rtl` (a posedge `a` and a negedge `b` sampling the
same pad) against `work/toy2/gate_dupclk.v` (one posedge flop for both pads):
run.sh says EQUIVALENT ("1 duplicates of a paired flop", 28 of 28 proved);
Icarus (`work/toy2/tb.v`): 20 of 40 cycles differ. In this RTL every flop is
`posedge clk` with synchronous reset, so no case was planted; it matters if a
negedge or second-clock flop is ever added.

Related, also not a planted case: a removed flop without a reset is accepted
as a constant when it holds c once it is c (lec.py:333-349) and as a
duplicate when it loads the same data; both are true only after the flop has
once been loaded, not "from the first clock edge after reset". For the 160
pad-synchronizer duplicates of this netlist that is one clock edge, so nothing
is lost today.

## What I tried that the check does catch (or refuses)

- An odd combinational loop in the gate cone (`y = ~y`, `work/t0/loop*.v`):
  under `-undef` the loop solves to x and the point is unproven.
- A tri-state driver (`bufif0`) whose output floats: unproven
  (`work/t0/tb.v`).
- A second driver on an output pad net in the toy (`toy_md_pad.v`), and on a
  combinational net placed after its driver: unproven (the order-dependent
  half of gap 1).
- A netlist that redefines a cell type cells.py emits: Yosys "Re-definition
  of module", exit 2.
- A macro pin missing on one side, or a port only one side has: `equiv_make`
  errors ("Can't match gold port"), exit 2 (not a pass).
- Gate x (a pin tied to 1'bx) against a defined gold value: unproven.
- x freedom in the current RTL: none (gap 3's definedness proof).
- Flop pairing by name or function: a wrong pairing can only pass if the two
  flops really have the same next-state function; I found no way round the
  inductive argument for paired flops.
- Constant removal: the obligation is proved for all inputs, reset included,
  so a removed flop with a synchronous reset to c is really constant after
  reset.

Not a false pass but worth knowing: lec.py names its `$eqx` cells
`lec_def_<bit number>` on both sides (lec.py:479-481). `equiv_make` matches
cells by name, so when the two sides' bit numbers overlap it pairs unrelated
`lec_def` cells and reports their inputs as unproven points: my first toy
control failed that way (`ui_in[5]` against `q:r[7]`). On the real design the
ranges are far apart (gold 122,969-127,987, gate 78,617-83,635), so it does not
happen today, but a much smaller or larger netlist could give a false
NOT EQUIVALENT. Prefix the names per side.

## Wording that claims more than the check proves

- README.md:46-50 ("which is the statement: from paired states the netlist
  loads every flop with the RTL's next value ... drives the same values into
  the macros and onto the pads"): true only for nets with one driver and for
  the cell models the proof actually used (gaps 1 and 2).
- README.md:29-30 ("compares every cell model with the PDK's"): every cell
  type the regex finds; the netlist may supply others (gap 2).
- README.md:50-52 ("`x` in the RTL (a variable a branch leaves unassigned) is
  a don't care"): any x is, including undriven nets, with no warning, and RTL
  simulation does not treat them as don't cares (gap 3).
- README.md:19-21 ("Gold is `src/` read as the hardening flow reads it"): only
  the info.yaml files, `SYNTH_PARAMETERS` and `SYNTHESIS`; other flow inputs
  such as `VERILOG_DEFINES` are not read (gap 4, unverified for LibreLane).
- README.md:61 ("Valid from the first clock edge after reset"): for a removed
  flop without a reset, from the first edge that loads it; and duplicates are
  judged by data input only, not clock or reset (gap 5).
- docs/VERIFICATION.md:299 ("does what the RTL says") and its "Would miss"
  list: the check proves the netlist equal to Yosys's synthesis reading of the
  RTL; sim-only code, simulation/synthesis mismatches and undriven nets are
  not in the "Would miss" list, nor are shorts in the netlist.

## Files

- `work/plant_qa.py`: the cases (`--ids`, `--apply`, `--expect`); `--apply`
  also copies `pdk.json` from beside NETLIST into OUTDIR when OUTDIR has none.
- `work/lec_partial.sh`: run.sh steps 0-3 and a port-restricted step 4.
- `work/sim/tb_mcid.v`, `rtlsim.sh`, `glsim.sh`: the MCID observation.
- `work/toy/`, `work/toy2/`, `work/t0/`: toy designs and Yosys experiments.
- `work/xprove.py` (builds `work/gold/xdef.json`), `work/gold/xsat.log`: the definedness proof; `work/gold/selfcut/`: gold cut against itself.
- `work/out/<case>/netlist.v`, `work/roots/<case>/src`: the planted files as
  tested; `work/p_<case>/`: their partial-run work files.
