# Netlist equivalence (D-104 1)

`formal/lec/run.sh NETLIST` proves a hardened gate-level netlist (a `gds`
run's `tt_submission/tt_um_ahan17x_keyer.v`) equivalent to the RTL in
`src/`, with Yosys. The `lec` workflow (`.github/workflows/lec.yaml`)
runs it after every successful `gds` run, and on the planted bugs below.

```sh
formal/lec/run.sh /path/to/tt_submission/tt_um_ahan17x_keyer.v          # fetches the PDK models
formal/lec/run.sh NETLIST sg13cmos5l_stdcell.v sg13cmos5l_udp.v         # or give them
python3 -I formal/lec/plant.py NETLIST OUTDIR                           # the planted bugs
LEC_WORK=dir ...      # keep the work files; LEC_RTL_ROOT=dir: src/ of another checkout
```

Needs bash, python3, yosys (or yowasp-yosys) 0.71, iverilog, curl.

## Method

**Gold** is `src/` read as the hardening flow reads it: the `.v` files of
`info.yaml`'s `source_files`, `SYNTH_PARAMETERS` from `src/config.json`
(`NCORES=3 MEM512=1`), `SYNTHESIS` defined (Yosys defines it). **Gate** is
the netlist, with standard-cell models made by `cells.py` from the PDK's own
simulation models (`sg13cmos5l_stdcell.v` at the commit in the artifact's
`pdk.json`; `docs/FACTS.md` S93, I11-I13). Yosys cannot read the PDK file as
it is (user-defined primitives, `delayed_*` signals driven only by timing
checks), so `cells.py` deletes the specify blocks, ties each `delayed_X` to
`X` and replaces the three UDPs the netlist's cells use (`ihp_mux2`,
`ihp_mux4`, `ihp_dff_r`) by behavioural modules written from their tables.
`check_cells.py` then compares every cell model with the PDK's in Icarus
(exhaustive for the combinational cells, 4,000 random steps for the flop);
`run.sh` stops if any output differs. The SRAM macros are black boxes on
both sides (`src/RM_*.v`, ports only).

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
(`equiv_make`, `equiv_simple -undef`, `equiv_status -assert`), which is the statement: from paired states the netlist loads
every flop with the RTL's next value, clocks it by the same clock, never
resets it asynchronously, drives the same values into the macros and onto
the pads. `x` in the RTL (a variable a branch leaves unassigned) is a
don't care, as synthesis read it: the inputs enter through `=== 1` so that
only the RTL's own x is undefined.

How each thing hardening adds or changes is handled:

| Netlist feature | Handling |
|---|---|
| buffers, delay cells (hold fixing), the clock tree | the cell models make them wires: they disappear when flattened. A clock tree that reached a flop inverted or from another net would show in `c:` |
| tie cells | the models drive constants. Every flop's `RESET_B` is a tie-high: `r:` is proved 0 |
| flops renamed or without a name | paired by any RTL name of the net they drive (Yosys keeps every name on both sides); the 48 FIFO read-address flops have none and are paired by simulated next-state function (`lec.py` step 2), the proof then checks the pairing |
| flops removed by synthesis | a gold flop left over is accepted only as a constant (its data input equals c when it holds c) or a duplicate of a paired flop (same data input); each is replaced on the gold side and its condition is a proof obligation `k:NAME`. Valid from the first clock edge after reset |
| FSM re-encoding | gold gets the same recoding; step 2b proves the recoding |
| antenna, fill, decap cells | no outputs; models without function |

Any flop unpaired on either side, a macro missing on one side, a flop type
other than a D flop with optional asynchronous reset, or an unproven point
fails the check, with the names. Not covered: the macros' insides (black
boxes), power, timing (STA in the flow; SDF simulation, D-104 2), and the
layout against the netlist (LVS in the flow).

## Results

See `docs/VERIFICATION.md` layer 6 for the run on the freeze's netlist and
the planted bugs.
