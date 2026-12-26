# Netlist equivalence (D-104 1)

`formal/lec/run.sh NETLIST` proves a hardened gate-level netlist (a `gds`
run's `tt_submission/tt_um_ahan17x_keyer.v`) equivalent to Yosys's
synthesis reading of the RTL in `src/`, after refusing the designs for which
that proof would not mean what it says (below). The `lec` workflow
(`.github/workflows/lec.yaml`) runs it after every successful `gds` run, on
the planted bugs and on QA's wrong designs.

```sh
formal/lec/run.sh /path/to/tt_submission/tt_um_ahan17x_keyer.v          # fetches the PDK models
formal/lec/run.sh NETLIST sg13cmos5l_stdcell.v sg13cmos5l_udp.v         # or give them
python3 -I formal/lec/plant.py NETLIST OUTDIR                           # the planted bugs
formal/lec/qa_controls.sh NETLIST RTLROOT OUTDIR [STDCELL_V UDP_V]      # QA's wrong designs, all refused
LEC_WORK=dir ...      # keep the work files; LEC_RTL_ROOT=dir: src/ of another checkout
LEC_STRUCTURE_ONLY=1  # stop after the structural checks (exit 3 if they pass)
```

Needs bash, python3, yosys (or yowasp-yosys) 0.71, iverilog, curl.

## Method

**Gold** is `src/` as Yosys reads it: the `.v` files of `info.yaml`'s
`source_files`, `SYNTH_PARAMETERS` from `src/config.json` (`NCORES=3
MEM512=1`), `SYNTHESIS` defined (Yosys defines it). That is the hardening
flow's reading only as far as the flow reads nothing else: step 0 refuses a
`config.json` key the check has not reviewed (below), and nothing models
defines or options the flow itself may add. **Gate** is the netlist, with
standard-cell models made by `cells.py` from the PDK's own simulation models
(`sg13cmos5l_stdcell.v` at the commit in the artifact's `pdk.json`;
`docs/FACTS.md` S93, I11-I13). Yosys cannot read the PDK file as it is
(user-defined primitives, `delayed_*` signals driven only by timing checks),
so `cells.py` deletes the specify blocks, ties each `delayed_X` to `X` and
replaces the three UDPs the netlist's cells use (`ihp_mux2`, `ihp_mux4`,
`ihp_dff_r`) by behavioural modules written from their tables.
`check_cells.py` then compares, in Icarus, every cell model `cells.py`
wrote with the PDK's (exhaustive for the combinational cells, 4,000 random
steps for the flop; cells without outputs are skipped); `run.sh` stops if
any output differs. The netlist may define no module but its top (checked
in the text by `cells.py` and by Yosys after reading the netlist alone),
so every cell the proof uses is one of those compared. The SRAM macros are
black boxes on both sides (`src/RM_*.v`, ports only).

Both sides are flattened to single-bit gates and flops (`techmap`). Gold
also gets the two transformations synthesis made that change the state
encoding, so that its flops correspond one to one: Yosys's FSM recoding
(the serializer's `tx_state`, 2 bits, becomes 4 one-hot flops in every
tile) and memory mapping (each FIFO gets a 4-bit read-address register).
Step 2b proves the FSM recoding itself: `equiv_make -encfile` with the
encoding `fsm` reports, sequential (`equiv_induct`), on the whole RTL.

`lec.py` pairs every flop and cuts both designs at flops and macros: each
flop becomes an input `q:NAME` and outputs `d:NAME` (data), `c:NAME`
(rising-edge clock) and `r:NAME` (asynchronous reset, active high; 0 if
none); each macro pin bit becomes a port `m:INST:PIN[i]`. Then every
output of the two cut designs is proved equal for all inputs
(`equiv_make`, `equiv_simple -undef`, `equiv_status -assert`). For a design
the structural checks accept (a netlist of PDK cells and SRAMs joined by
one-bit wires and nothing else, no cell whose output can float, every pin
connected, every net with exactly one driver), that is the statement: from paired states the
netlist loads every flop with the RTL's next value, clocks it by the same
clock, never resets it asynchronously, drives the same values into the
macros and onto the pads. `x` in the RTL (a variable a branch leaves
unassigned, or an `x` constant) is a don't care, as synthesis read it: the
inputs enter through `=== 1` so that only the RTL's own x is undefined. An
undriven RTL net is not treated as x: it is refused.

How each thing hardening adds or changes is handled:

| Netlist feature | Handling |
|---|---|
| buffers, delay cells (hold fixing), the clock tree | the cell models make them wires: they disappear when flattened. A clock tree that reached a flop inverted or from another net would show in `c:` |
| tie cells | the models drive constants. Every flop's `RESET_B` is a tie-high: `r:` is proved 0 |
| flops renamed or without a name | paired by any RTL name of the net they drive (Yosys keeps every name on both sides); the 48 FIFO read-address flops have none and are paired by simulated next-state function (`lec.py` step 2), the proof then checks the pairing |
| flops removed by synthesis | a gold flop left over is accepted only as a constant (its data input equals c when it holds c, and it has no asynchronous reset to the other value) or a duplicate of a paired flop (same data input, same clock and reset nets, polarities and reset value); each is replaced on the gold side and its condition is a proof obligation `k:NAME`. Valid once the flop has been loaded: from the first clock edge after reset for a flop with a reset, from its first load for one without (the freeze's 160 duplicates are pad synchronizers, loaded every clock) |
| FSM re-encoding | gold gets the same recoding; step 2b proves the recoding |
| antenna, fill, decap cells | no outputs; models without function |

Any flop unpaired on either side, a macro missing on one side, a flop type
other than a D flop with optional asynchronous reset, or an unproven point
fails the check, with the names.

## What is refused before the proof

QA's red team 14 (docs/QA.md on branch `qa`, P2) showed seven wrong designs
passing the whole check (EQUIVALENT, 15,312 of 15,312 points). After those
were refused, its red team 19 (P2b, 2026-12-26) wrote 30 more, and 18 of
them passed: the same faults in other words (a `wand` net for a short, z
for a floating pin). So the netlist side no longer lists what is wrong; it
accepts one form, the one the freeze's netlist has (`netlist form`). Each
class below is refused with exit 1 and a line `REJECTED (<class>): ...`,
before step 2b (`floating net` and `initial value` also in step 3, on
what Yosys read):

| Class (`REJECTED (...)`) | Where | Why the proof alone missed it | QA's design |
|---|---|---|---|
| `netlist form` | `netlist_form.py` (step 1) | Yosys resolves a `wand` into a gate, reads z as 0, pads a short bus with 0 and builds logic from statements; none of it is a cell. Accepted: port and one-bit `wire` declarations and instances of PDK cells or the SRAMs, every pin by name with its width. Refused: everything else, constants and `assign` included (right or not: the freeze has none), and cells that can float (`ebufn`, `einvn`, `sighold`) | `nl_wand`, `nl_escwand`, `nl_ebufn`, `nl_zlit`, `nl_zassign`, `nl_shortbus`, `nl_always`, `nl_upto`, `nl_macroshort`, `nl_padshort`, `nl_nopin`, `nl_supply0`, `nl_vddpin`, `nl_noflop` |
| `multiply driven net` | Yosys `check` on both sides, flattened and after `techmap` (step 2); `lec.py` again | `equiv_simple` keeps one driver per bit, so the second output on a net (a short) is never seen | `qa_short_q`, `qa_short_d` |
| `undriven net` | the same | a used net with no driver is x, and x on the gold side proves equal to anything | `qa_rtl_undriven`, `nl_float` (also the planted bug `cut`) |
| `Yosys check` | the same | any other problem `check` reports (a combinational loop, a driver against a constant) | `nl_tieshort` |
| `netlist defines a module` | `cells.py` (text) and Yosys's module list after reading the netlist alone | a model the netlist brings replaces the PDK's and is never compared with it | `qa_own_model` |
| `netlist text Yosys reads differently` | `cells.py` | a `translate_off` comment or an `` `ifdef `` hides netlist text from Yosys that layout and simulation keep | |
| `SYNTHESIS` | `rtl_check.py` (step 0) | gold is the SYNTHESIS reading; code a simulator reads instead (an `` `else `` of it, anything but `integer`s and `initial` blocks without `force` or `assign` under `` `ifndef SYNTHESIS ``) is what the RTL tests run | `qa_rtl_simonly`, `rtl_force` |
| `macro` | `rtl_check.py` | a conditional on a macro other than `SYNTHESIS`, `FORMAL`, `KEYER_IMEM_FLOPS`, `KEYER_S0_IMEM_FLOPS` or one the same file alone defines (an include guard): gold may take another branch than the flow or the tests; a `` `define `` of a known one, or of one macro in two files | (`qa_rtl_define`), `rtl_cfgvh`, `rtl_yamlcmt` |
| `source list` | `rtl_check.py` | a line of `source_files` this check cannot read, a file listed twice, or one that is no `.v` and is not included: gold would leave it out | |
| `include path` | `run.sh` (step 0) | Yosys looks for an include in the current folder first: a stale copy there would be read | `rtl_cwdinc` |
| `initial value` | `rtl_check.py`; `lec.py` | the flop starts from it in simulation, not in the chip; `lec.py` does not use it | `rtl_strap` |
| `net type`, `floating net`, `attribute`, `escaped name` | `rtl_check.py`; `lec.py` for z | in the RTL: resolved nets, z in a number, attributes other than `mem2reg` and `keep`, `\name` | `rtl_escwand`, `rtl_z`, `rtl_hidlist` |
| `event list` | `rtl_check.py` | an `always` with a level-sensitive list synthesises as `@*` and simulates as written: incomplete, the two differ | `qa_rtl_sens` |
| `hot comment` | `rtl_check.py` | `translate_off`, `full_case`, `parallel_case` (comments or attributes) change what Yosys builds, not what a simulator runs | |
| `config key` | `rtl_check.py` | gold reads only `SYNTH_PARAMETERS`; a key outside the list reviewed at the freeze (`KNOWN_CONFIG_KEYS`) may change the flow's reading; so may a `SYNTH_PARAMETERS` name the RTL tests do not set | `qa_rtl_define` (`VERILOG_DEFINES`), `rtl_param` |
| `top module` | `rtl_check.py` | `info.yaml`'s `top_module` is not the one the check reads | |

`qa_rtl_define` is refused for its `config.json` key whether or not
LibreLane passes `VERILOG_DEFINES` to synthesis (QA's case rests on that,
from memory, unverified; this check does not need it). The list of
reviewed keys is a judgement made at the freeze, not a reading of
LibreLane's documentation: a new key must be looked at and either modelled
in `run.sh` or added to the list.

The duplicate-flop gap QA found (gap 5: a removed duplicate's clock and
reset were never compared) is closed in `lec.py`; it was not reachable in
this RTL (every flop is `posedge clk`, reset synchronously), so there is no
planted design for it; `tools/test_lec_structure.py` covers it on a toy.

## What the check does not cover

- **Simulation semantics beyond the refused classes.** Gold is the
  synthesis reading. Where simulation of the same text differs in ways
  `rtl_check.py` does not look for, the netlist can match gold and differ
  from the RTL the tests simulate: x at run time (simulation's `if (x)`
  takes the else branch; synthesis and this proof treat the RTL's x as a
  don't care), races between blocking and non-blocking assignments, a
  function that reads module signals under `always @(*)` (QA's
  `rtl_func`, still accepted), `#` delays, initial values under
  `` `ifndef SYNTHESIS `` (the freeze's are only in the `KEYER_IMEM_FLOPS`
  branch, which the chip does not build). QA showed by SAT that no cut point of the freeze's RTL is x
  for defined inputs; the check does not repeat that proof, so a new
  reachable x in the RTL would be accepted.
- **Flow inputs other than `info.yaml` and `config.json`.** Defines or
  read options that Tiny Tapeout's or LibreLane's own scripts add are not
  modelled (not verified either way).
- **An RTL class written another way.** The netlist side accepts one form;
  the RTL side still lists what it refuses. `rtl_check.py` reads the text with its own small parser, not a
  Verilog front end (a `` `define `` that expands to an `always` list is
  read as the macro text, for instance), and the lists of known macros and
  keys are what the freeze needed.
- **Pins matched by position.** `netlist_form.py` wants every bus `[7:0]`; the
  layout's pin labels against the netlist's names are LVS's.
- **Removed flops without a reset**: their obligation holds from their first
  load, not from reset (table above).
- As before: the macros' insides (black boxes), power, timing (STA in the
  flow; SDF simulation, D-104 2), and the layout against the netlist (LVS
  in the flow).

## Controls

- `plant.py`: five planted bugs a layout or an ECO could make (`invert`,
  `swap`, `reset`, `reroute`, `cut`), each must fail, and an equivalent edit
  (`commute`) that must pass; one matrix case each in the `lec` workflow.
- `plant_qa.py`, `plant_qa2.py` (ported from QA's red teams 14 and 19) and
  `qa_controls.sh`: 32 of QA's wrong designs, each must be refused with its
  class by the structural checks (`LEC_STRUCTURE_ONLY`, so a miss fails in
  minutes). `plant_qa2.py` names the eight others of
  round two and why they are not here (three the proof catches, one
  `lec.py`, three not wrong, one accepted and listed above). A step of the workflow's `netlist` case, after the check.
- `tools/test_lec_structure.py`: the structural checks on toy designs, and
  `rtl_check.py` on this checkout's `src/` (which must pass).

## Results

See `docs/VERIFICATION.md` layer 6 for the run on the freeze's netlist and
the planted bugs.
