# Invalid mutants

Mutants that do not compile because the mutated design is not a valid
design in the project's Verilog subset (CLAUDE.md: Icarus 13, Verilator 5
`-Wall` and Yosys accept it), not because the campaign's compile check is
wrong (BUGS 122 was such a defect, and was fixed instead). One row each,
with the compiler's message and the reason. `tools/mutate.py report` reads
the ids from this table and counts a row of status `error` whose note
begins "does not compile" as `invalid`: neither killed nor survived, so
outside the score, and not a remaining error. A listed mutant that compiles,
or fails for another reason (a timeout, a harness fault), stays an error.
A row whose line of source changes gets a new id and must be judged again;
`tools/test_mutate.py` (`test_documented_invalid_mutants_do_not_compile`)
compiles every listed mutant and fails if one compiles.

## Mutation campaign 51237659057 (2026-12-23, frozen RTL `rtl-freeze`)

The three mutants of the tile-generate guard `(NCORES > K)` on line 72 of
`src/tt_um_ahan17x_keyer.v`. The line is inside the macro `KEYER_TILE`,
expanded once per tile slot K = 0..7, so each mutant changes all eight
slots. The guard is what keeps a slot K >= NCORES from being generated:
`uo_t`, `uio_out_t`, `uio_oe_t`, `ui_t` are `8*NCORES` bits and `irq` is
`NCORES`. With any of the three mutations a slot K >= NCORES is generated
for every NCORES from 1 to 7 (the RTL default 2, the hybrid and the chip's
3, D-080), and its output ports are connected to part-selects wholly
outside those buses. Checked 2026-12-23 at NCORES 1, 2, 3 and 8, MEM512
`8'hFF` and `8'h01` (Icarus 13.0, Verilator 5.052): every build with
NCORES < 8 is refused by Icarus and fails `verilator --lint-only -Wall`
(`SELRANGE`, as `scripts/check_all.sh` runs it, default and hybrid); Yosys
reads it and drops the out-of-range bits. At NCORES = 8 (SEMANTICS 16's
maximum, a build nobody runs) all three compile: there `>=` is the
original (K < 8 always) and the other two generate no tile at all.

| Id | Where | Mutation | Compiler's message (Icarus 13, the campaign's compile check, NCORES=2) | Why the design is invalid |
|---|---|---|---|---|
| `top-1d19c585` | `tt_um_ahan17x_keyer.v:72`, the tile-generate guard | `(NCORES > K)` -> `!((NCORES > K))` | `tt_um_ahan17x_keyer.v:91: error: Output port expression must support a continuous assignment.` (port 2, `uo_out` of `keyer_tile`, to `tile2.uo_t[2*8 +: 8]`; four errors, the last `Index irq[2] is out of range.`); Verilator: `%Warning-SELRANGE: ... Selection index out of range: 23:16 outside 15:0` | generates exactly the slots K >= NCORES, all wired outside the buses, and none of the NCORES real tiles |
| `top-b7a01afc` | `tt_um_ahan17x_keyer.v:72`, the tile-generate guard | `>` -> `<=` | the same four Icarus errors and the same Verilator `SELRANGE` | `NCORES <= K` is the inversion above: the same design |
| `top-c3aabb30` | `tt_um_ahan17x_keyer.v:72`, the tile-generate guard | `>` -> `>=` | the same four Icarus errors (`tile2`, the slot K = NCORES); Verilator `SELRANGE` 23:16 outside 15:0 (default), 31:24 outside 23:0 (hybrid) | generates the NCORES real tiles and one more, slot K = NCORES, whose ports are wired wholly outside the buses |
