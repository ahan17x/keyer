# Area and hardening log

Numbers from Yosys against the IHP CMOS5L typical liberty
(`sg13cmos5l_stdcell_typ_1p20V_25C.lib`, flop with reset 48.99 um^2), scripts
in `synth/` (`run.ys` from `synth.ys`, `run_sram_lib.ys` from `run_sram.ys`,
`core_only.ys` with NTHREADS substituted). Area is standard-cell area before
placement. Budget: the 8x4 block core is 1,208,170 um^2 (D-045; 6x4 until
2026-12-11, core 902,417 um^2). The frozen chip uses 75.9% of it (run
51012864700, 2026-12-22).
Hardening results from the GitHub `gds` workflow are appended below.

The block's dimensions used before the first hardening run (6x4 block
1289.28 x 710.64 um, 916,214 um^2, core 902,417 um^2; signal routing on
Metal1 to Metal4 only; an IHP SRAM macro allowed on the shuttle, confirmed
by the organisers by email on 2026-09-28) were taken from the published
research notes of the parallel entry thomasgilbert481/tt_um_loom
(`docs/tt_cmos5l_facts.md` in that repository, Apache-2.0); every run below
confirms them from the flow's own `resolved.json` and `metrics.json`.

## Synthesis

| Date | Commit | What | Cells | Flops | Area (um^2) |
|---|---|---|---|---|---|
| 2026-10-01 | 090f90e | whole design, program memory as flops (before D-018) | 18,956 | 5,302 | 429,092 |
| 2026-10-01 | 090f90e | whole design, macro black-boxed (before D-018) | 6,410 | 1,190 | 114,169 |
| 2026-10-02 | d979e82 | whole design, program memory as flops | 21,210 | 5,365 | 433,110 |
| 2026-10-02 | d979e82 | whole design, program memory as the RM_IHPSG13_1P_256x16 macro (black box; add 28,127 um^2 for the macro) | 6,948 | 1,253 | 121,796 |
| 2026-10-02 | d979e82 | keyer_core alone, NTHREADS = 2 | 3,825 | 459 | 55,691 |
| 2026-10-02 | d979e82 | keyer_core alone, NTHREADS = 4 | 6,132 | 900 | 94,265 |
| 2026-10-02 | 6e02d4b | whole design with capture and replay, macro black-boxed (add 28,127 um^2 for the macro) | 8,336 | 1,463 | 142,277 |
| 2026-10-02 | 6e02d4b | whole design with capture and replay, program memory as flops | 24,559 | 5,575 | 450,369 |
| 2026-10-02 | 6e02d4b | keyer_capture alone (rtl subagent's run) | 1,152 | 203 | 18,548 |
| 2026-10-03 | 399a889 (`decode-onehot`) | whole design, macro black-boxed, registered one-hot thread select replicated per consumer | 8,182 | 1,470 | 141,004 |
| 2026-10-03 | 399a889 (`decode-onehot`) | keyer_core alone, NTHREADS = 2 (before: 3,866 cells, 459 flops, 55,735 um^2 on `sram-macro`) | 3,872 | 466 | 55,576 |

Capture and replay (D-024) cost 210 flops and 20,481 um^2; with the macro the
design is 170,404 um^2, 18.9% of the core (limit for the feature: 25%).
`decode-onehot` (D-028; equivalence with the `sram-macro` core proven on all
776 points): 154 fewer cells, 7 more flops, 1,273 um^2 less. The register
file is reached in 26 logic levels instead of 28 and its path no longer
starts at the thread decode (`cyc[0]`) but at the instruction word; the
link register and timer period drop from 27 levels to 9 and 7. Rough delay
estimates for the register-file path at the typical corner (no STA tool
locally): 13.9 ns to 11.3 ns with area mapping, 8.8 ns to 7.8 ns with delay
mapping. Not hardened yet.

The D-018 timer and timeouts cost 63 flops and about 7,600 um^2 over the
pre-D-018 core; the whole logic sits at 28% of the placeable area with the
macro (121,796 + 28,127 = 149,923 um^2 of 430,000). NTHREADS = 4 adds 441
flops and 38,600 um^2 to the core.

## Hardening (GitHub `gds` workflow)

### Run 37073185698, 2026-10-02/03, commit d979e82 (master, before capture and replay; program memory as flops)

Dispatched by hand. Jobs: `gds` success (3 h 00 min), `precheck` success
(2 h 17 min), `viewer` success, `gl_test` failure (see below). Numbers from
`runs/wokwi/final/metrics.json` of the `GDS_logs` artifact.

| Item | Value |
|---|---|
| Standard cells | 37,821 instances (5,365 flops, 21,944 combinational, 9,329 timing-repair buffers of which 5,548 hold buffers, 708 clock buffers and inverters, 188 antenna cells); 78,988 with fill |
| Cell area | 603,493 um^2 of the 902,417 um^2 core |
| Utilisation | 66.9% (the program memory as flops is about half of it) |
| Setup slack, 20 ns | fast (1.32 V, -40 C) **+11.46 ns**; typical (1.20 V, 25 C) **+7.09 ns**; slow (1.08 V, 125 C) **-0.59 ns, 12 violating endpoints** |
| Hold slack | fast +0.109 ns, typical +0.298 ns, slow +0.622 ns; no violations |
| Routing | detailed routing 1 h 59 min 48 s; 67 violations at iteration 0, 0 at iteration 5; wire length 1,554,847 um |
| Other long steps | Magic DRC 44 min 52 s; everything else under 2 min each |
| DRC | routing DRC 0; Magic DRC 0; illegal overlaps 0 (KLayout DRC is skipped by the template; the precheck runs it) |
| LVS | 0 errors |
| Antenna | 0 violating nets, 0 violating pins |
| Slew / cap / fanout | 33 max-slew violations (slow corner only), 2 max-cap, 378 max-fanout (reported, not fatal) |
| Clock skew (setup) | 0.34 ns fast, 0.36 typical, 0.41 slow |
| IR drop / power | worst IR drop 0.2 mV; 19.4 mW total at the typical corner |
| Precheck | all nine checks pass: KLayout SG13CMOS5L DRC, pin label overlap, zero area, KLayout checks, pin check, boundary check, layer check, cell name check, analog pin check |
| gl_test | **failed to compile**: `sg13cmos5l_stdcell.v` instantiates primitives (`ihp_mux2`, ...) defined in `sg13cmos5l_udp.v`, which the template's `test/Makefile` does not list. Fixed in the test configuration (the udp file added, a pads-only test mode for gate level); verified locally against this run's netlist |

**Timing fails at 20 ns in the slow corner.** Critical path (slow corner,
`55-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt`), data arrival 21.24 ns
against a required 20.65 ns:

1. Start: the instruction register, i.e. the program memory's read-data flop
   (`dbg_ir[13]`, a major-opcode bit; `dbg_ir[15]` for the four smallest
   violations), clock-to-Q 0.59 ns.
2. Major-opcode decode: a `nand4` into a `nor4` on high-fanout nets driven by
   size-1 cells, 1.6 to 2.1 ns slews, about 4 ns together.
3. Execute: sub-opcode decode and the ALU with its result selection, about
   6.5 ns (a chain of `a221oi`/`o21ai`/`xnor2`).
4. Register-file write: write-data and write-enable distribution through
   three fanout buffers, a `nand4` (1.66 ns), an `and2` and two more buffers,
   about 6.5 ns.
5. End: `u_core.regs[15][*]` (thread 1's r7); all 12 violating endpoints are
   bits of that register.

It is the single-cycle fetch-register to decode to execute to write-back
path, slowed by weak drivers on high-fanout decode and write-enable nets at
66.9% utilisation. `CLOCK_PERIOD` was not changed (Ahan's instruction);
options are listed in docs/HANDOFF.md for his decision.

### Run 37169889955, 2026-10-04, commit de17304 (`sram-macro`: program memory as the RM_IHPSG13_1P_256x16 macro, with capture and replay)

Dispatched by hand (D-028). Jobs: `gds` success (1 h 33 min), `gl_test`
**success**, `viewer` success, `precheck` success (34 min). Numbers from
`scripts/gds_report.py 37169889955`.

| Item | Value |
|---|---|
| Standard cells | 13,203 instances (1,463 flops, 2,876 timing-repair buffers) plus the macro; 72,012 with fill |
| Cell area | 194,522 um^2 of standard cells + 28,127 um^2 macro, of the 902,417 um^2 core |
| Utilisation | 24.7% (standard cells alone 22.2%); the flop-memory run was 66.9% |
| Setup slack, 20 ns | fast **+11.20 ns**; typical **+6.40 ns** (the sign-off corner, D-028); slow **-1.94 ns, 277 violating endpoints** |
| Hold slack | fast +0.092 ns, typical +0.270 ns, slow +0.593 ns; no violations |
| Routing | detailed routing 48 min 49 s; 55 violations at iteration 0, 0 at the end; wire length 560,364 um (1,554,847 um with the flop memory) |
| Other long steps | Magic DRC 34 min 31 s |
| DRC | routing DRC 0. Magic DRC 29,294 boxes, **every one inside the macro's bounding box** (x 12..248.8, y 40..158.78; SRAM rules Magic's cmos5l tech does not know; waived by `ERROR_ON_MAGIC_DRC`, the sign-off DRC is the precheck's KLayout deck). 10 "illegal overlap between obsm4 and metal4" boxes, all on the four POWER stripes (x 28.19, 95.63, 163.07, 230.51) within the macro's VDD!/VDDARRAY! split band (y 113.575..119.695): the one case `ERROR_ON_ILLEGAL_OVERLAPS` waives |
| PDN | the verifier in `src/pdn_cfg.tcl` passed: 4 VPWR stripes inside VDD!/VDDARRAY! columns, 4 VGND stripes inside VSS! columns, every macro supply carries 4 stripes, `check_power_grid` clean on both nets |
| LVS | 0 errors |
| Antenna | 0 violating nets, 0 violating pins |
| Slew / cap / fanout | 14 max-slew, 1 max-cap, 127 max-fanout (reported, not fatal) |
| IR drop / power | worst IR drop 0.2 mV; 5.5 mW total at the typical corner |
| Precheck | all nine checks pass: KLayout SG13CMOS5L DRC (the sign-off DRC, over the merged GDS with the macro), pin label overlap, zero area, KLayout checks, pin check, boundary check, layer check, cell name check, analog pin check |
| gl_test | success: the seven pads-only and host-interface tests pass on the gate-level netlist with the vendored macro model; the nine lockstep tests skip |

Slow-corner critical path (`nom_slow_1p08V_125C`, data arrival 22.42 ns
against 20.48 ns required): the macro's data output `u_imem.u_sram/A_DOUT[8]`
(266 of the 277 endpoints; `A_DOUT[9]` for the other 11), whose clock-to-output
is 5.38 ns at the slow corner against 0.59 ns for the flop it replaced, then
four fanout buffers (2.2 ns), the opcode decode, the ALU (about 7 ns) and the
register-file write-enable distribution (about 4.5 ns), ending in
`u_core.regs[11][*]` (thread 1's r3). The macro removed two thirds of the
cells and of the wire, which is worth about 3.4 ns on this path, but its own
access time costs 4.8 ns more than a flop, so the slow corner is 1.35 ns worse
than in the first run while the typical corner keeps +6.40 ns.

**Accepted and merged into master** (D-028, D-029): typical setup slack
+6.40 ns (at least +5 ns required) and every sign-off check passes.

### Run 37176010222, 2026-10-04, commit 23eb0dc (`decode-onehot`: the macro design with the registered one-hot thread select)

Dispatched because the slow corner still failed on the macro run (D-028).
Jobs: `gds` success (1 h 34 min), `gl_test` success, `viewer` success,
`precheck` success (30 min, all nine checks).

| Item | Value |
|---|---|
| Standard cells | 13,317 instances (1,470 flops, 2,989 timing-repair buffers) plus the macro; 72,309 with fill |
| Cell area / utilisation | 194,339 um^2 + 28,127 um^2 macro; 24.7% (standard cells 22.2%) |
| Setup slack, 20 ns | fast **+11.85 ns**; typical **+7.41 ns**; slow **-0.13 ns, 1 violating endpoint** |
| Hold slack | fast +0.123 ns, typical +0.317 ns, slow +0.657 ns; no violations |
| Routing | detailed routing 48 min 55 s; DRC 0; wire length 547,268 um |
| DRC / LVS / antenna | routing DRC 0; Magic DRC 29,294 and 10 illegal overlaps, the same macro-internal and stripe-over-OBS items as the `sram-macro` run; LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, 5 max-cap, 129 max-fanout |
| gl_test | success |

Against the `sram-macro` run the one-hot select gains 1.0 ns at the typical
corner and 1.8 ns at the slow corner, and the slow-corner violations drop
from 277 endpoints to one: `u_imem.u_sram/A_DOUT[8]` to
`u_core.deadline[0][15]`, the `WAITD` deadline update (macro output 5.36 ns,
then two chained 16-bit additions, the completion test and the write
enable), 0.134 ns late. **Merged into master** on 2026-10-04 (D-030).

### Run 37169341232, 2026-10-04, commit 794dfac (master before the merge: capture and replay with the program memory as flops)

Started by the push of master. Jobs: `gds` success (2 h 34 min), `gl_test`
**success** (the first green gate-level run: the test-configuration fixes
of b7cc046 work in CI), `viewer` success; `precheck` was still running when
the merge of `sram-macro` superseded this run.

| Item | Value |
|---|---|
| Standard cells | 41,436 instances (5,575 flops, 10,093 timing-repair buffers); 81,664 with fill |
| Cell area / utilisation | 631,780 um^2; 70.0% |
| Setup slack, 20 ns | fast +10.84 ns; typical +5.96 ns; slow -2.36 ns, 32 violating endpoints (`dbg_ir[11]` to `u_core.regs[6][*]`) |
| Hold slack | fast +0.116 ns, typical +0.307 ns, slow +0.637 ns |
| Routing | detailed routing 1 h 38 min 40 s; DRC 0; wire length 1,663,147 um |
| DRC / LVS / antenna | Magic DRC 0, illegal overlaps 0, LVS 0, antenna 0 |

Kept for the record: the flop-memory configuration is now the
`KEYER_IMEM_FLOPS` fallback, not the tapeout configuration.

### Run 37181323699, 2026-10-04, commit 8dab03a (master: the merge of `sram-macro`)

Started by the push of the merge (D-029); it re-hardens the design of run
37169889955 on master. Jobs: `gds` success (59 min), `gl_test` success,
`viewer` success, `precheck` success (27 min, all nine checks). Numbers from
`python3 scripts/gds_report.py 37181323699`.

| Item | Value |
|---|---|
| Standard cells | 13,203 instances (1,463 flops, 2,876 timing-repair buffers) plus the macro; 72,012 with fill |
| Cell area / utilisation | 194,522 um^2 + 28,127 um^2 macro; 24.7% (standard cells 22.2%) |
| Setup slack, 20 ns | fast +11.20 ns; typical +6.40 ns; slow -1.94 ns, 277 violating endpoints |
| Hold slack | fast +0.092 ns, typical +0.270 ns, slow +0.593 ns; no violations |
| Routing | detailed routing 31 min 33 s; DRC 0; wire length 560,364 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (the macro-internal and stripe-over-OBS items of the branch run); LVS 0; antenna 0 |
| Slew / cap / fanout | 14 max-slew, 1 max-cap, 127 max-fanout |
| gl_test | success |

Every number equals the branch run's (the flow is deterministic for the same
sources); only the wall-clock times differ with the runner. Master carried
this design until the merge of `decode-onehot` (D-030).

### Run 37228068179, 2026-10-04, commit 043091d (master: the merge of `decode-onehot`, D-030)

Started by the push of the merge. Jobs: `gds` success (1 h 05 min),
`gl_test` success, `viewer` success, `precheck` success (30 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37228068179`.

| Item | Value |
|---|---|
| Standard cells | 13,317 instances (1,470 flops, 2,989 timing-repair buffers) plus the macro; 72,309 with fill |
| Cell area / utilisation | 194,339 um^2 + 28,127 um^2 macro; 24.7% (standard cells 22.2%) |
| Setup slack, 20 ns | fast +11.85 ns; typical +7.41 ns; slow -0.13 ns, 1 violating endpoint (`A_DOUT[8]` to `deadline[0][15]`) |
| Hold slack | fast +0.123 ns, typical +0.317 ns, slow +0.657 ns; no violations |
| Routing | detailed routing 31 min 56 s; DRC 0; wire length 547,268 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (macro-internal and stripe-over-OBS, as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, 5 max-cap, 129 max-fanout |
| gl_test | success |

Every number equals branch run 37176010222. This is the master design.

### Run 37247680638, 2026-10-04, commit faaeee1 (`waitd-csa`: carry-save `WAITD` completion test)

Started by the push of the branch. Jobs: `gds` success (1 h 25 min),
`gl_test` success, `viewer` success, `precheck` success (29 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37247680638`.

| Item | Value |
|---|---|
| Standard cells | 13,501 instances (1,470 flops, 3,012 timing-repair buffers) plus the macro; 72,445 with fill |
| Cell area / utilisation | 195,781 um^2 + 28,127 um^2 macro; 24.8% (standard cells 22.4%) |
| Setup slack, 20 ns | fast **+12.33 ns**; typical **+8.12 ns**; slow **+0.76 ns, no violating endpoint** |
| Hold slack | fast +0.110 ns, typical +0.295 ns, slow +0.625 ns; no violations |
| Routing | detailed routing 42 min 55 s; DRC 0; wire length 547,368 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (macro-internal and stripe-over-OBS, as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, 1 max-cap, 131 max-fanout |
| gl_test | success |

Against master (37228068179) the carry-save step gains 0.7 ns at the
typical corner and 0.9 ns at the slow corner for 184 cells and 1,442 um^2
more, and **setup is met at all three corners for the first time**. The
core is proven equivalent to master's (533 of 533 points). Not merged:
Ahan decides (docs/HANDOFF.md).

### Run 37252116397, 2026-10-05, commit 1c6def3 (master before D-034: one-hot select, behavioural-memory change of D-032)

Started by the push of the session-4 commits, which touched `src/keyer_imem.v`
(only its `KEYER_IMEM_FLOPS` path, which the hardened design does not use).
Jobs: `gds` success (1 h 29 min), `gl_test` success, `viewer` success,
`precheck` success (31 min, all nine checks). Numbers from
`python3 scripts/gds_report.py 37252116397`.

| Item | Value |
|---|---|
| Standard cells | 13,317 instances (1,470 flops, 2,989 timing-repair buffers) plus the macro; 72,309 with fill |
| Cell area / utilisation | 194,339 um^2 + 28,127 um^2 macro; 24.7% (standard cells 22.2%) |
| Setup slack, 20 ns | fast +11.85 ns; typical +7.41 ns; slow -0.13 ns, 1 violating endpoint (`A_DOUT[8]` to `deadline[0][15]`) |
| Hold slack | fast +0.123 ns, typical +0.317 ns, slow +0.657 ns; no violations |
| Routing | detailed routing 46 min 56 s; DRC 0; wire length 547,268 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (macro-internal and stripe-over-OBS, as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, 5 max-cap, 129 max-fanout |
| gl_test | success |

Every number equals run 37228068179: the macro path of the memory is
unchanged, as intended. This is the last run of the one-hot master; the
merge of `waitd-csa` (D-034) follows.

### Run 37260270799, 2026-10-05, commit a56aae4 (master: the merge of `waitd-csa`, D-034)

Started by the push of the merge. Jobs: `gds` success (1 h 28 min),
`gl_test` success, `viewer` success, `precheck` success (35 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37260270799`.

| Item | Value |
|---|---|
| Standard cells | 13,501 instances (1,470 flops, 3,012 timing-repair buffers) plus the macro; 72,445 with fill |
| Cell area / utilisation | 195,781 um^2 + 28,127 um^2 macro; 24.8% (standard cells 22.4%) |
| Setup slack, 20 ns | fast +12.33 ns; typical +8.12 ns; slow +0.76 ns; no violating endpoint at any corner |
| Hold slack | fast +0.110 ns, typical +0.295 ns, slow +0.625 ns; no violations |
| Routing | detailed routing 44 min 55 s; DRC 0; wire length 547,368 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (macro-internal and stripe-over-OBS, as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, 1 max-cap, 131 max-fanout |
| gl_test | success |

Every number equals branch run 37247680638. This is the master design:
setup is met at all three corners.

### Run 37266431182, 2026-10-05, commit f0e0b96 (`serializer`: the serializer engine, D-036)

Started by the push of the branch. Jobs: `gds` success (2 h 17 min),
`gl_test` success, `viewer` success, `precheck` success (37 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37266431182`.

| Item | Value |
|---|---|
| Standard cells | 14,859 instances (1,600 flops, 3,256 timing-repair buffers) plus the macro; 72,820 with fill |
| Cell area / utilisation | 215,894 um^2 + 28,127 um^2 macro; 27.0% (standard cells 24.7%) |
| Setup slack, 20 ns | fast +12.53 ns; typical +8.41 ns; slow +1.37 ns; no violating endpoint at any corner |
| Hold slack | fast +0.075 ns, typical +0.254 ns, slow +0.569 ns; no violations |
| Routing | detailed routing 1 h 33 min (nine iterations); DRC 0; wire length 617,053 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (macro-internal and stripe-over-OBS, as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 13 max-slew, 0 max-cap, 140 max-fanout |
| gl_test | success |

Against master (37260270799) the engine costs 1,358 cells, 130 flops and
20,113 um^2 (2.2 points of utilisation); docs/SERIALIZER.md had estimated
12,000 to 13,000 um^2 and the Yosys estimate before layout was 16,246.
Setup slack did not fall: +8.41 ns typical and +1.37 ns slow (master: +8.12
and +0.76; the difference is placement, not a faster design). The new
items to watch are the 13 max-slew violations (none before) and detailed
routing, which took twice as long. Both conditions for the merge hold
(timing clean at all corners, utilisation under 40%): merged as D-037.

### Summary of the runs

| Run | Design | Cells | Utilisation | Setup fast / typical / slow (ns) | Routing | Precheck | gl_test |
|---|---|---|---|---|---|---|---|
| 37073185698 | flops, no capture (d979e82) | 37,821 | 66.9% | +11.46 / +7.09 / -0.59 (12) | 2 h 00 | 9/9 | compile error (fixed) |
| 37169341232 | flops + capture (794dfac) | 41,436 | 70.0% | +10.84 / +5.96 / -2.36 (32) | 1 h 39 | superseded | pass |
| 37169889955 | macro + capture (de17304, `sram-macro`) | 13,203 + macro | 24.7% | +11.20 / +6.40 / -1.94 (277) | 49 min | 9/9 | pass |
| 37176010222 | macro + capture + one-hot select (23eb0dc, `decode-onehot`) | 13,317 + macro | 24.7% | +11.85 / +7.41 / -0.13 (1) | 49 min | 9/9 | pass |
| 37181323699 | macro + capture (8dab03a, master after D-029; same design as 37169889955) | 13,203 + macro | 24.7% | +11.20 / +6.40 / -1.94 (277) | 32 min | 9/9 | pass |
| 37228068179 | macro + capture + one-hot select (043091d, master after D-030; same design as 37176010222) | 13,317 + macro | 24.7% | +11.85 / +7.41 / -0.13 (1) | 32 min | 9/9 | pass |
| 37247680638 | macro + capture + one-hot select + carry-save WAITD (faaeee1, `waitd-csa`) | 13,501 + macro | 24.8% | +12.33 / +8.12 / +0.76 (0) | 43 min | 9/9 | pass |
| 37252116397 | the same design as 37228068179 (1c6def3, master with the behavioural-memory change of D-032) | 13,317 + macro | 24.7% | +11.85 / +7.41 / -0.13 (1) | 47 min | 9/9 | pass |
| 37260270799 | macro + capture + one-hot select + carry-save WAITD (a56aae4, master after D-034; same design as 37247680638) | 13,501 + macro | 24.8% | +12.33 / +8.12 / +0.76 (0) | 45 min | 9/9 | pass |
| 37266431182 | the above + serializer engine (f0e0b96, `serializer`) | 14,859 + macro | 27.0% | +12.53 / +8.41 / +1.37 (0) | 1 h 33 | 9/9 | pass |
| 37286790227 | the same design as 37266431182 (da3e126, master after D-037) | 14,859 + macro | 27.0% | +12.53 / +8.41 / +1.37 (0) | 1 h 33 | 9/9 | pass |
| 37339746749 | the above + D-039 and the slew margin of D-041 (103b52d, `d039`) | 15,085 + macro | 27.1% | +12.39 / +8.25 / +0.99 (0) | 54 min | 9/9 | pass |
| 37363511492 | the same design as 37339746749 (71d8a6d, master after D-042) | 15,085 + macro | 27.1% | +12.39 / +8.25 / +0.99 (0) | 55 min | 9/9 | pass |
| 37534398328 | the same RTL with the capacitance repair margin of D-043 (19440d7, `d043`) | 15,109 + macro | 27.2% | +12.43 / +8.24 / +1.09 (0) | 55 min | 9/9 | pass |
| 37549369058 | the same design as 37534398328 (501d9d5, master after D-044) | 15,109 + macro | 27.2% | +12.43 / +8.24 / +1.09 (0) | 55 min | 9/9 | pass |
| 43211201559 | the same RTL and `config.json` on the template's `ttihp27a` flow (5e12596, `flow-ttihp27a`, D-046) | 16,480 + macro | 29.3% | +11.42 / +6.64 / **-1.61 (2)** | 25 min | not run | not run |
| 43227914573 | the above with `SYNTH_STRATEGY` `AREA 0` (1645837, `flow-ttihp27a`, D-048) | 15,057 + macro | 27.1% | +11.03 / +6.00 / **-2.52 (146)** | 18 min | not run | not run |
| 43232242925 | the above + the D-047 RTL line (a32ec41, `d047`; a timing sample, not for merging) | 14,961 + macro | 27.0% | +11.67 / +7.15 / **-0.59 (47)** | 19 min | not run | not run |
| 43241587919 | `flow-ttihp27a` with `PNR_CORNERS` = all three corners, default `DELAY 4` (afc9aef, D-049) | 16,485 + macro | 29.3% | +11.44 / +6.68 / **-1.56 (2)** | 22 min | not run | not run |
| 43237692551 | master + the D-047 RTL line, old flow (0271d86, `d047a`) | 15,136 + macro | 27.2% | +11.85 / +8.83 / +1.93 (0) | 31 min | 9/9 | pass |
| 43262602547 | the same design as 43237692551 (9402783, master after D-052; the last run on the old flow) | 15,136 + macro | 27.2% | +11.85 / +8.83 / +1.93 (0) | 32 min | 9/9 | pass |
| 48820628745 | 8x4 (D-045), max-cap 40 (D-053), old flow `@ihp-cmos5l` (9122eea, `t84-old`; **reference only, never merged**, D-051) | 15,145 + macro | 20.4% | +12.34 / +8.21 / +0.87 (0) | 1 h 51 | 9/9 | pass |
| 48820628880 | 8x4 (D-045), max-cap 40 (D-053), `ttihp27a` (715292c: LibreLane 3.1.0rc1), `PNR_CORNERS` three corners (`t84-new`, D-051 b) | failed in `OpenROAD.GeneratePDN` (PSM-0069) | | | 2 min | not run | not run |
| 48820629172 | `t84-new` + post-GRT repair, 1.0 ns setup margins (`t84-grt`, D-051 c) | failed in `OpenROAD.GeneratePDN` (PSM-0069) | | | 2 min | not run | not run |
| 48846928408 | `t84-grt` + 5.0 ns margins and `PL_TIMING_DRIVEN`, after AKLN0401/Nuntius 64aae83, Apache-2.0 (`t84-margin`) | failed in `OpenROAD.GeneratePDN` (PSM-0069) | | | 2 min | not run | not run |
| 48848559233 | `t84-margin` + D-055 attempt 1: our fatal PSM check dropped, `ERROR_ON_PDN_VIOLATIONS` false (`t84-pdn`, a9ab445) | failed in `OpenROAD.STAMidPNR` (STA-0103, BUGS 63) | | | | not run | not run |
| 48849707575 | the above, `PNR_CORNERS` removed (1fb8ec7) | routed; failed in `OpenROAD.IRDropReport` (PSM-0069) | | +13.55 / +10.01 / +3.98 (0) | | not run | not run |
| 48870999697 | the above, `RUN_IRDROP_REPORT` false (e18c6d1) | cancelled by the next push | | | | | |
| **48881681070** | the above, the PSM check fatal again with the one waiver of D-055 (81fb6ab, `t84-pdn`; **merged**, 582263d) | 15,403 + macro | **21.3%** | **+13.55 / +10.01 / +3.98 (0)** | 1 h 19 | 10/10 | pass |
| 48895754185 | master 6e2837f after the merge (`rtl-freeze`; same design as 48881681070) | 15,403 + macro | 21.3% | +13.55 / +10.01 / +3.98 (0) | 1 h 03 | 10/10 | pass |

### Run 37286790227, 2026-10-05, commit da3e126 (master after the serializer merge, D-037)

Started by the push of the merge. Jobs: `gds` success (2 h 12 min),
`gl_test` success, `viewer` success, `precheck` success (37 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37286790227`. **Every
number equals branch run 37266431182**: 14,859 cells (1,600 flops, 3,256
timing-repair buffers) plus the macro, utilisation 27.0%, setup +12.53 /
+8.41 / +1.37 ns (fast / typical / slow), hold +0.075 / +0.254 / +0.569 ns,
no violation at any corner, routing DRC 0, LVS 0, antenna 0, 13 max-slew,
0 max-cap, 140 max-fanout.

**The 13 max-slew entries** (`55-openroad-stapostpnr/nom_slow_1p08V_125C/
checks.rpt`; none at the typical or the fast corner). They are 13 pins on
two nets, both in our logic, both driven by a `sg13cmos5l_nor4_1`:

| Net | What it is | Loads | Slew at the slow corner (limit 2.507 ns) |
|---|---|---|---|
| `_02862_` (driver `_09913_`) | the `SERCFG` commit strobe: decode of the instruction word with `fetch_ok`, `running` and the thread select, from the core to the serializer's register resets | 7 | 3.618 ns (1.11 ns over) |
| `_02945_` (driver `_10000_`) | inbox 1's pointer comparison (`wr_ptr` against `rd_ptr`, low four bits) | 4 | 2.571 ns (0.06 ns over) |

Violations or warnings: they are real violations of the cell library's
`max_transition` at the slow corner (1.08 V, 125 C), which the flow reports
and does not fail on. The sign-off corner (typical, D-028) has none, and
setup is met at the slow corner with these slews in the calculation
(+1.37 ns), but a slew beyond the library's limit is outside the range the
cell delays were characterised for, so the slow-corner numbers of paths
through these two nets are extrapolated. Cause: the flow repairs slew once,
after global placement, at the typical corner, to 80% of the limit
(`DESIGN_REPAIR_MAX_SLEW_PCT` 20); a net left at up to 2.0 ns there is up
to about 3.6 ns at the slow corner, where the same cells are 1.7 to 1.8
times slower. Which nets end up above the limit is then a matter of
placement: earlier runs of other designs had 33, 14 and 0. Fix: D-041.

### Run 37339746749, 2026-10-05, commit 103b52d (branch `d039`: D-039 and the slew margin of D-041)

Started by the push of the branch. Jobs: `gds` success (1 h 37 min),
`gl_test` success, `viewer` success, `precheck` success (all nine checks).
Numbers from `python3 scripts/gds_report.py 37339746749`.

| Item | Value |
|---|---|
| Standard cells | 15,085 instances (1,601 flops, 3,287 timing-repair buffers) plus the macro; 73,033 with fill |
| Cell area / utilisation | 216,717 um^2 + 28,127 um^2 macro; 27.1% (standard cells 24.8%) |
| Setup slack, 20 ns | fast +12.39 ns; typical +8.25 ns; slow +0.99 ns; no violating endpoint at any corner |
| Hold slack | fast +0.104 ns, typical +0.286 ns, slow +0.610 ns; no violations |
| Routing | detailed routing 54 min (eight iterations); DRC 0; wire length 619,655 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (as before); LVS 0; antenna 0 |
| Slew / cap / fanout | **0 max-slew**, 1 max-cap, 138 max-fanout |
| gl_test | success |

Against master (37286790227): +226 cells, +1 flop (`rx_drop`), +823 um^2,
+0.1 point of utilisation, for D-039's logic and the extra slew repair.

**The slew fix is confirmed** (D-041): no pin is above the library's
`max_transition` at any corner (13 at the slow corner before).
`resolved.json` shows `DESIGN_REPAIR_MAX_SLEW_PCT` 50.

Setup is met at all three corners; the slow corner has +0.99 ns where the
last run had +1.37. The worst path is the same one (macro data output into
decode, 12 of the 12 worst start at the macro); the difference is within
what placement alone has moved this figure between runs (+0.76 to +1.37).

**One max-cap entry, at all three corners**: the macro's output pin
`A_DOUT[7]` drives 68.4 fF against the 64 fF the macro's library allows
(7% over; the net goes to one buffer over a long route). The flow reports
it and does not fail. Runs before the serializer had 1 or 5 entries of
this kind; the last two had none. Not fixed here: the key that would do it
(`DESIGN_REPAIR_MAX_CAP_PCT`, the same mechanism as D-041) is not covered
by Ahan's instruction for the slew step. Open, see HANDOFF.

Merge rule (timing clean at all corners, utilisation under 40%): met.

### Run 37363511492, 2026-10-05, commit 71d8a6d (master after the merge of `d039`, D-042)

Started by the push of the merge. Its first attempt, and the `docs` run of
the same push, were cancelled by GitHub after 15 minutes ("The job was not
acquired by Runner of type hosted even after multiple attempts"); both were
started again by hand and finished. Jobs: `gds` success (1 h 39 min),
`gl_test` success, `viewer` success, `precheck` success (36 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37363511492`
(downloaded once, 2026-10-06). **Every number equals branch run
37339746749**: 15,085 standard cells (1,601 flops, 3,287 timing-repair
buffers) plus the macro, 73,033 instances with fill, 216,717 um^2 + 28,127
um^2 macro, utilisation 27.1%, setup +12.39 / +8.25 / +0.99 ns (fast /
typical / slow), hold +0.104 / +0.286 / +0.610 ns, no violation at any
corner, detailed routing 55 min with DRC 0, wire length 619,655 um, Magic
DRC 29,294 and 10 illegal overlaps (macro-internal, as before), LVS 0,
antenna 0, 0 max-slew, 1 max-cap (the macro's `A_DOUT[7]`: 68.4 fF at the
slow corner, 68.5 typical, 68.7 fast, against 64), 138 max-fanout, power
5.9 mW, worst IR drop 0.3 mV. `resolved.json`: `DESIGN_REPAIR_MAX_SLEW_PCT`
50, `DESIGN_REPAIR_MAX_CAP_PCT` 20 (the default). The max-cap entry is
D-043's.

### Run 37534398328, 2026-10-06, commit 19440d7 (branch `d043`: `DESIGN_REPAIR_MAX_CAP_PCT` 30, D-043)

Started by the push of the branch. Jobs: `gds` success (1 h 41 min),
`gl_test` success, `viewer` success, `precheck` success (42 min, all nine
checks). Numbers from `python3 scripts/gds_report.py 37534398328`
(downloaded once).

| Item | Value |
|---|---|
| Standard cells | 15,109 instances (1,601 flops, 3,292 timing-repair buffers) plus the macro; 73,054 with fill |
| Cell area / utilisation | 216,888 um^2 + 28,127 um^2 macro; 27.2% (standard cells 24.8%) |
| Setup slack, 20 ns | fast +12.43 ns; typical +8.24 ns; slow +1.09 ns; no violating endpoint at any corner |
| Hold slack | fast +0.104 ns, typical +0.285 ns, slow +0.607 ns; no violations |
| Routing | detailed routing 55 min (ten iterations); DRC 0; wire length 617,009 um |
| DRC / LVS / antenna | Magic DRC 29,294 and 10 illegal overlaps (as before); LVS 0; antenna 0 |
| Slew / cap / fanout | 0 max-slew, **0 max-cap**, 139 max-fanout |
| gl_test | success |

Against master (37363511492): +24 cells (five more repair buffers), +171
um^2, +0.1 point of utilisation; the max-cap entry on the macro's
`A_DOUT[7]` is gone at all three corners (`resolved.json`:
`DESIGN_REPAIR_MAX_CAP_PCT` 30), and the slow-corner setup margin is +1.09
ns instead of +0.99 (placement). D-043 is confirmed at its first value;
merged as D-044. The sign-off checks now report nothing: no setup or hold
violation at any corner, no slew, capacitance or routing DRC entry, LVS and
antenna clean.

### Run 37549369058, 2026-10-06, commit 501d9d5 (master after the merge of `d043`, D-044)

Started by the push of the merge; logged 2026-11-12 (session 8) from
`python3 scripts/gds_report.py 37549369058` (downloaded once). Jobs: `gds`
success (1 h 40 min), `gl_test` success, `viewer` success, `precheck`
success (36 min, all nine checks). **Equal to branch run 37534398328 in
every number**: 15,109 standard cells (1,601 flops, 3,292 timing-repair
buffers) plus the macro, 73,054 instances with fill, 216,888 um^2 + 28,127
um^2 macro, 27.2% (standard cells 24.8%); setup +12.43 / +8.24 / +1.09 ns
(fast / typical / slow) with no violating endpoint, hold +0.104 / +0.285 /
+0.607 ns; detailed routing 55 min (ten iterations, the same DRC counts per
iteration), DRC 0, wire length 617,009 um; Magic DRC 29,294 and 10 illegal
overlaps (as before); LVS 0, antenna 0; 0 max-slew, 0 max-cap, 139
max-fanout; power 5.9 mW, worst IR drop 0.3 mV. `resolved.json`:
`DESIGN_REPAIR_MAX_SLEW_PCT` 50, `DESIGN_REPAIR_MAX_CAP_PCT` 30,
`TIMING_VIOLATION_CORNERS` `['*typ*']`, `DEFAULT_CORNER`
`nom_typ_1p20V_25C` (docs/FACTS.md T5). The run's artifacts expire on
2027-01-04 (FACTS G3).

### Run 43211201559, 2026-11-12, commit 5e12596 (branch `flow-ttihp27a`, D-046): **failed**

The first run on `tt-gds-action@ttihp27a` (LibreLane 3.1.0.dev4, the PDK
installed by ciel, version 89d42ee6). The RTL and `src/config.json` are those
of 37549369058; only the workflow tags differ. Numbers from
`python3 scripts/gds_report.py 43211201559`. Job `gds` **failed** after 1 h
14 min ("Setup violations found in the following corners: *
nom_slow_1p08V_125C"); `precheck`, `gl_test` and `viewer` were skipped.

| | 37549369058 (old flow) | 43211201559 (`ttihp27a`) |
|---|---|---|
| Standard cells | 15,109 (3,292 repair buffers) | 16,480 (2,603 repair buffers) |
| Utilisation | 27.2% | 29.3% |
| Setup fast / typical / slow | +12.43 / +8.24 / +1.09 | +11.42 / +6.64 / **-1.61** (2 endpoints, TNS -3.19) |
| Hold fast / typical / slow | +0.104 / +0.285 / +0.607 | +0.107 / +0.289 / +0.614 |
| Wire length | 617,009 um | 816,431 um |
| Routing | 55 min, DRC 0 | 25 min, DRC 0 |
| Magic DRC, overlaps, LVS, antenna | 29,294, 10, 0, 0 | 29,294, 10, 0, 0 |
| Slew / cap / fanout | 0 / 0 / 139 | 0 / 0 / 125 |

The two violators are the macro's `A_DOUT[10]` into two flops (arrival
22.09 ns at the slow corner against 19.45 ns for the worst path of the old
run, the same kind of path: memory output through the decode). What
changed, from the two runs' `resolved.json`:

- `SYNTH_STRATEGY` `AREA 0` -> `DELAY 4`: LibreLane's default changed
  between 3.1.0.dev3 and dev4 (docs/FACTS.md T12). Our `config.json` does
  not set it. Here the delay script gives more cells, longer wires and a
  worse slow corner (weak `buf_1` fanout buffers with up to 1.8 ns slew on
  the critical path).
- `TIMING_VIOLATION_CORNERS` `['*typ*']` -> `['*']`: the flow now fails on a
  violation at any corner, which is what our own merge rule (D-037) already
  asked for.
- `CTS_ROOT_BUFFER` `buf_8` -> `buf_16`; the PDK comes from ciel; IO
  liberty files are now read for timing (`PAD_LIBS`). The `FP_PDN_*` keys of
  `config.json` are reported deprecated and were translated to `PDN_*` with
  our values (67.44 / 26.36 / 3.52 / 2.1).

Not merged (D-037). What to do is open as DECISIONS D-048.

### Run 43227914573, 2026-11-12, commit 1645837 (branch `flow-ttihp27a`, D-048): **failed**

The same as 43211201559 with `"SYNTH_STRATEGY": "AREA 0"`. Job `gds` failed
after 56 min (setup violations at `nom_slow_1p08V_125C`); the other jobs
were skipped. 15,057 standard cells (1,601 flops, 3,262 repair buffers),
27.1%, wire length 603,652 um: the netlist is the size of the old flow's
(15,109, 27.2%, 617,009 um), and still setup is +11.03 / +6.00 / **-2.52
ns** (146 endpoints at the slow corner, all from the macro's `A_DOUT`),
hold +0.104 / +0.286 / +0.614; Magic DRC 29,294, 10 overlaps, LVS 0,
antenna 0, 0 slew, 0 cap. So `AREA 0` is worse than `DELAY 4` on this flow
and D-048's premise was wrong. What it is not, from files fetched or
downloaded on 2026-11-12:

- not the cell timing: the slow standard-cell library and the technology LEF
  are byte-identical at the two PDK commits (old flow `2bbec755`, from
  its `pdk.json`; new `89d42ee6`), and so are the extraction rules (the
  CMOS5L file is a link to SG13G2's, identical);
- not the constraints: LibreLane's default SDC is identical in dev3 and dev4,
  and the worst path's clock uncertainty (0.25 ns), clock arrival and setup
  time are the same;
- not the steps: the two runs have the same 72 steps, and setup repair in
  both works at the typical corner only.

The worst path is longer (84 pins against 78, cell delay 22.74 ns against
19.31; wire delay 0.2 ns in both), with weaker buffering: the placement and
the repair of the new tools build a slower path, and nothing repairs the
slow corner because LibreLane places and repairs for `PNR_CORNERS or
[DEFAULT_CORNER]`, the typical corner here (docs/FACTS.md T13). The old
flow's +1.09 ns at the slow corner was never optimised for either. Open as
DECISIONS D-049.

### Run 43232242925, 2026-11-12, commit a32ec41 (branch `d047`): a second sample of the new flow

`flow-ttihp27a` as in 43227914573 (`ttihp27a`, `AREA 0`) plus the one-line
D-047 change in `keyer_host.v`. Job `gds` failed (slow corner). 14,961
cells (3,225 repair buffers), 27.0%, wire length 615,917 um; setup +11.67 /
+7.15 / **-0.59 ns** (47 endpoints, from the macro's `A_DOUT[3]`), hold
+0.106 / +0.291 / +0.619; Magic DRC 29,294, 10 overlaps, LVS 0, antenna 0,
0 slew, 0 cap. Against 43227914573 (the same flow and settings, the RTL
one mux input apart) the slow corner moved by 1.9 ns: on this flow the
slow-corner slack of this design varies by about that much with
placement alone, which is the size of the old flow's +1.09 ns margin.
Recorded in DECISIONS (D-049 addendum). Branch `d047` deleted afterwards;
its RTL change is on `d047a`.

### Run 43241587919, 2026-11-12, commit afc9aef (branch `flow-ttihp27a`, D-049): **failed**

The new flow with `PNR_CORNERS` set to the three STA corners and D-048's
`AREA 0` removed (`resolved.json`: `PNR_CORNERS` all three, `SYNTH_STRATEGY`
`DELAY 4`). Job `gds` failed after 1 h 3 min (slow corner); the others
were skipped. 16,485 cells (2,603 repair buffers), 29.3%, wire length
816,247 um; setup +11.44 / +6.68 / **-1.56 ns** (2 endpoints, the macro's
`A_DOUT[10]`, as in 43211201559), hold +0.106 / +0.287 / +0.611; Magic DRC
29,294, 10 overlaps, LVS 0, antenna 0, 0 slew, 1 max-cap. Practically the
first run again (-1.61): with the slow corner loaded, post-CTS setup
repair still reports "No setup violations found" (RSZ-0098), because the
paths only become violating after routing, and the flow has no post-route
setup repair step (none in the step list). Per Ahan's instruction no
further flow iteration this session; open as DECISIONS D-051.

### Run 43237692551, 2026-11-12, commit 0271d86 (branch `d047a`, D-047): merged

Master's RTL with the one-line D-047 change in `keyer_host.v` (the
IMEM_DATA high byte from `wdata_q`), on the old flow (`@ihp-cmos5l`), so
it compares with 37549369058. Jobs: `gds` success (1 h 0 min), `gl_test`
success, `viewer` success, `precheck` success (all nine checks). 15,136
standard cells (1,601 flops, 3,314 repair buffers) plus the macro, 73,036
instances with fill, 217,035 um^2, 27.2% (standard cells 24.8%); setup
+11.85 / +8.83 / +1.93 ns (fast / typical / slow), no violating endpoint;
hold +0.111 / +0.292 / +0.610 ns; routing DRC 0, wire length 610,459 um;
Magic DRC 29,294 and 10 overlaps (as before), LVS 0, antenna 0; 0
max-slew, **1 max-cap**, 141 max-fanout; power 5.9 mW. The max-cap entry is
the macro's `A_DOUT[8]` at 66.4 fF against its 64 fF limit at all three
corners: the D-043 kind of entry on a neighbouring pin (D-043 cleared
`A_DOUT[7]` at 68.4 fF with `DESIGN_REPAIR_MAX_CAP_PCT` 30). Not part of
the D-037 rule; reported to Ahan. Against 37549369058: +27 cells, slow
corner +1.93 instead of +1.09 (placement; compare the 1.9 ns spread of
the new flow's two samples). Merged into master (DECISIONS D-052).

### Run 43262602547, 2026-11-12, commit 9402783 (master after the merge of `d047a`, D-052)

Started by session 8's push. Jobs: `gds` success (1 h 3 min), `gl_test`
success, `viewer` success, `precheck` success (35 min, all nine checks).
**Equal to branch run 43237692551 in every number**: 15,136 standard cells
(1,601 flops, 3,314 repair buffers) plus the macro, 27.2%; setup +11.85 /
+8.83 / +1.93 ns, hold +0.111 / +0.292 / +0.610 ns; routing DRC 0 (the same
counts per iteration), wire length 610,459 um; Magic DRC 29,294, 10
overlaps, LVS 0, antenna 0; 0 max-slew, 1 max-cap (the macro's
`A_DOUT[8]`), 141 max-fanout. The last master run on the old flow
(`@ihp-cmos5l`), which Ahan retired (D-051 and D-045 resolved): master
moves to `ttihp27a` at 8x4.


### Runs 48820628880, 48820629172, 48846928408, 2026-12-11 (`t84-new`, `t84-grt`, `t84-margin`; session 9)

All three stopped in `OpenROAD.GeneratePDN`, about two minutes into the
flow, before placement, so they say nothing about timing. Our
`src/pdn_cfg.tcl` wrapper laid the stripes through the macro's same-net
columns as before (its own check printed every stripe "runs inside"
VDD!/VDDARRAY! or VSS!, four stripes per supply), then its own
`check_power_grid -net VPWR` reported `[PSM-0043] Shorted shape on net
VPWR to instance u_imem.u_sram` on Metal4 at x 28.19, 95.63, 163.07,
230.51 um, y 113.575 to 119.695 um (macro-local 39.085 to 45.205: the OBS
between VDD! and VDDARRAY!) and failed with `[PSM-0069] Check connectivity
failed on VPWR`. The same wrapper passed this step on the `ttihp27a` flow
in November, when the tag still meant LibreLane 3.1.0.dev4; on 2026-12-08
the tag moved to 3.1.0rc1, which pins a newer OpenROAD (FACTS T18, T20).
`t84-margin` (the Nuntius margins, credited above and in its
`config.json`) had the same PDN configuration and failed identically; it
ended by itself, so there was nothing to cancel. The fix is D-055, branch
`t84-pdn`.

### Run 48881681070, 2026-12-11, commit 81fb6ab (`t84-pdn`, D-055 attempt 4; merged as 582263d)

The design on the chip: 8x4 tiles (D-045), the `ttihp27a` action (715292c,
LibreLane 3.1.0rc1), max-cap margin 40 (D-053), 5.0 ns setup margins and
`PL_TIMING_DRIVEN` after AKLN0401/Nuntius (D-051), `PNR_CORNERS` removed
(BUGS 63), the PSM check fatal except for the four known shorts (D-055),
IR-drop report off. Jobs: `gds` success (1 h 19 min), `gl_test` success
(16 + 7 tests, 0 failures), `precheck` success (all ten checks, KLayout
SG13CMOS5L DRC clean), `viewer` success. 15,403 standard cells (1,601
flops, 3,164 timing-repair buffers) plus the macro; standard cells
229,611 um^2 and the macro 28,127 um^2 of a 1,208,170 um^2 core:
**21.3%**. Setup **+13.55 / +10.01 / +3.98 ns** (fast / typical / slow),
hold +0.104 / +0.292 / +0.628 ns, no violation; the slow-corner slack at
50 MHz is 3.98 ns, against +0.87 on the old flow at 8x4 and +1.93 at 6x4.
Routing DRC 0 (79, 23, 2, 0, 1, 0 per iteration), wire length 537,767 um;
Magic DRC 29,294, the same multiset of markers as 48820628745 (compared
box by box; all within x 12.04-248.76, y 40.24-146.03 um, the macro),
10 overlaps, LVS 0 (every LVS count 0), antenna 0; max slew 0, max cap 0,
max fanout 3; disconnected pins 1, as on `t84-old`. Power 7.5 mW.

Power grid (D-055): `keyer_check_power_grid` logged PSM-0043 on exactly
the four VPWR boxes (x 28.19, 95.63, 163.07, 230.51 um; y 113.575-119.695)
and "PSM-0069 waived: exactly the four known VPWR stripes"; VGND passed
outright. LibreLane's metric `design__power_grid_violation__count` is 4
(VPWR 4, VGND 0), counted from its own report of the same check, not
fatal (`ERROR_ON_PDN_VIOLATIONS` false).

Connectivity, in place of the IR-drop report (off, D-055) that the post's
FAQ asks to read after an SRAM power fix (FACTS C14): LVS 0 on this run;
the check above, which stops the flow on any unconnected shape and passed
with only the four known shorts; and attempt 2's IR-drop step (48849707575),
whose log lists the same four VPWR shorts and no unconnected shape (it
stopped on VPWR before VGND). docs/VERIFICATION.md, layer 7, has the
details.

Corners repaired (Ahan's condition 3): `resolved.json` has `STA_CORNERS`
fast, slow and typical and `RSZ_CORNERS`, `CTS_CORNERS`, `PNR_CORNERS`
null, so the resizer and CTS steps use `STA_CORNERS` (FACTS T22). The logs
of `32-openroad-repairdesignpostgpl`, `35-openroad-cts`,
`37-openroad-resizertimingpostcts` and `43-openroad-resizertimingpostgrt`
each run `define_corners nom_fast_1p32V_m40C nom_slow_1p08V_125C
nom_typ_1p20V_25C` and read the slow corner's timing models.

### Run 48895754185, 2026-12-11, commit 6e2837f (master after the merge; tagged `rtl-freeze`)

Started by the push of the merge. Jobs: `gds` success (1 h 03 min),
`gl_test`, `precheck` (all ten checks) and `viewer` success. Every figure
equals run 48881681070: 15,403 cells plus the macro, 21.3%, setup +13.551
/ +10.014 / +3.979 ns, hold +0.104 / +0.292 / +0.628 ns, routing DRC 0
(79 23 2 0 1 0), wire length 537,767 um, Magic DRC 29,294, 10 overlaps,
LVS 0, antenna 0, max slew and cap 0, max fanout 3. The D-055 waiver
logged the same four VPWR boxes; VGND passed.

### Run 48820628745, 2026-12-11, commit 9122eea (`t84-old`: 8x4 on the old flow; reference only)

Jobs: `gds` success (1 h 51 min), `viewer` success, `gl_test` success,
`precheck` success (47 min, all nine checks). 15,145 standard cells (1,601
flops, 3,349 repair buffers) plus the macro; standard cells 218,016 um^2
and the macro 28,127 um^2 of a 1,208,170 um^2 core: **20.4%** (6x4 was
27.2%). Setup +12.34 / +8.21 / +0.87 ns (fast / typical / slow), hold
+0.097 / +0.295 / +0.625 ns, no violation. Routing DRC 0, wire length
549,498 um; Magic DRC 29,294 (inside the macro, as before), 10 overlaps,
LVS 0, antenna 0; max slew 0, **max cap 0** (D-053's margin of 40 cleared
`A_DOUT[8]`), max fanout 146. IR-drop report: worst 0.23 mV (this flow's
OpenROAD has no complaint about the macro's OBS). The post asks for the
Tiny Tapeout flow at its latest `ttihp27a` (FACTS C12), so by Ahan's rule
this run is recorded and never merged.

### Run 49634432923, 2026-12-15, commit 6a01ee6 (`multi`, D-061: the official grid, N = 1)

`gds` failed after 19 min in `OpenROAD.IRDropReport` (PSM-0069): nine
VPWR Metal4 stripes over the SRAM's OBS band at the VDD!/VDDARRAY! split
(FACTS T24, D-065). Routing finished with no DRC (13 min). `pdn_check`
(D-067) on this run: pass 1 classifies the nine shorts into nine band
rectangles, nothing unconnected; pass 2 (those rectangles removed in
memory) "All shapes on net VPWR/VGND are connected", worst IR drop 0.219
mV (VPWR) and 0.140 mV (VGND).

### Run 49663652464, 2026-12-15, commit e43a72e (`multi`: Keyer-N, N = 2, 60 MHz, D-062, D-063, D-065)

Jobs: `gds` success (**1 h 37 min**), `precheck` success (all ten
checks), `gl_test` success, `viewer` success. 31,129 standard cells (3,212
flops, 6,860 timing-repair buffers) plus two SRAMs; standard cells
463,846 um^2 and macros 56,254 um^2 of 1,208,170 um^2: **43.0%** (D-062
projected 42.9%). Setup at 16.667 ns (60 MHz): **+10.406 / +8.176 /
+2.982 ns** (fast / typical / slow), hold +0.106 / +0.294 / +0.611 ns, no
violation. Routing DRC 0 (256 33 23 0 1 1 0), wire length 1,138,371 um.
Magic DRC 58,592, every item inside the two macros (checked against the
macro boxes); 54 illegal overlaps, every one a Metal4 stripe over the OBS
band (y 77.355 to 83.475 um) of one of the macros, the cause the example's
config gives for `ERROR_ON_ILLEGAL_OVERLAPS`; LVS 0; antenna 0. Max slew
**7** (slow corner: tile 1's SRAM `A_ADDR[0..3,5..7]`, worst 0.823 ns
against the macro's 0.595 ns limit; typical: `A_ADDR[0]`), max cap **1**
(tile 0's SRAM `A_DOUT[3]`, 0.0663 pF against 0.064 pF, all corners), max
fanout 7 (CTS buffers at 16). N = 1 had slew and cap 0: tile 1's macro is
1,438 um from tile 0's, and its address drivers are long wires; the
setup slack includes the slow slew. IR-drop report off (D-065);
`pdn_check` on this run: 18 shorts (nine per macro, the same nine band
rectangles), nothing unconnected; pass 2 "All shapes on net VPWR/VGND are
connected", worst IR drop **0.230 mV (VPWR), 0.236 mV (VGND)**; a cut
VPWR rail is refused (2,005 problems). Longest steps: Magic DRC 51 min,
detailed routing 27 min, post-CTS resizer 4 min, post-GRT resizer 3 min.

### Run 49688109553, 2026-12-16, commit 2be6539 (`multi`: N = 2, 60 MHz, D-068 first try: tile 1's SRAM moved from x 1442.08 to 273.12)

Jobs: `gds` success (**1 h 14 min**), `precheck` success (all ten
checks), `gl_test` success, `viewer` success.
31,289 standard cells (3,212 flops, 6,993 timing-repair buffers) plus two
SRAMs; standard cells 468,513 um^2: **43.4%**. Setup at 16.667 ns:
**+10.172 / +8.246 / +2.997 ns** (fast / typical / slow), hold +0.070 /
+0.248 / +0.572 ns, no violation. Routing DRC 0, wire length 1,202,596 um.
Magic DRC 58,592 (the macros), 52 illegal overlaps (the stripes over the
OBS band), LVS 0, antenna 0. **Max slew 7** (slow corner: tile 1's SRAM
`A_ADDR[0,2..7]`, worst `A_ADDR[3]` 1.013 ns against 0.595 ns; fast: 1;
typical: 3), **max cap 3** (tile 0's `A_DOUT[5]` 0.0677 to 0.0681 pF,
tile 1's `A_DOUT[10]` 0.0659 to 0.0687 pF and `A_DOUT[2]` 0.0650 pF at
the fast corner, limit 0.064 pF), max fanout 2. **The move did not fix
the cause.** In the final DEF (cells assigned to a tile by the
hierarchical net names on their pins) tile 1's logic sits at a median x
of **1010 um** (10th to 90th percentile 723 to 1303 um, y median 242 um),
as in run 49663652464 (986 um) with the SRAM at the other end: the
placer puts tile 1's logic right of tile 0's (median 354 um, 101 to 785
um) wherever its SRAM is. `A_ADDR[3]` is driven by a `buf_1`
(`place3810`) at (915, 166) um, 640 um from the pin at x 394. Tile 0's
`A_DOUT[5]` drives a repeater (`wire6048`) at (198, 333) um, a 525 um
first segment. `pdn_check` 49700882444 on this run: green; 18 shorts
(nine per macro, the same nine band rectangles), nothing unconnected;
pass 2 connected, worst IR drop 0.247 mV (VPWR), 0.212 mV (VGND); the cut
rail refused (2,005 problems).


### Run 49688139810, 2026-12-16, commit 903f292 (`n3`: N = 3, 60 MHz period, SRAMs at x 3.36, 273.12, 542.88, density 74%)

The first three-tile hardening (D-069). Jobs: `gds` success (**2 h 27
min**; Magic DRC 1 h 04 min, detailed routing 46 min), `precheck`
success (all ten checks), `gl_test` success, `viewer` success.
47,258 standard cells (4,771 flops, 10,679 timing-repair buffers) plus
three SRAMs; standard cells 702,416 um^2: **65.1%** (the D-062 estimate
was 64.9%). Setup at 16.667 ns: **+8.863 / +6.462 / +2.501 ns** (fast /
typical / slow), hold +0.100 / +0.301 / +0.628 ns, no violation. Routing
DRC 0, wire length 1,916,188 um. Magic DRC 87,888, every item inside the
three macro boxes (checked); 70 illegal overlaps; LVS 0; antenna 0.
**Max slew 24** (slow corner; 14 typical, 5 fast): tile 2's SRAM `A_REN`
(1.255 ns against 0.595), `A_DIN[2..5,8..14]`, `A_ADDR[1..3,5..7]` and
tile 1's `A_ADDR[0..3,6,7]`. **Max cap 1**: tile 0's `A_DOUT[12]`, 75 fF
against 64 at every corner. Max fanout 12. The cause is the one D-068
found: the placer put the logic at median x **259** (tile 0), **950**
(tile 1) and **1459** (tile 2), and the SRAMs sat at the left, 560 to 800
um from tiles 1 and 2. Next: run 49712980251 (commit f0d0c72 on `n3`),
SRAMs at x 138.24, 812.64, 1352.16 under each tile's logic, the post-GRT
repair, `clock_hz` 60 MHz. `pdn_check` 49713099555 on this run: green;
27 shorts (nine per macro, the same nine band rectangles), nothing
unconnected; pass 2 connected, worst IR drop 0.266 mV (VPWR), 0.284 mV
(VGND); the cut rail refused (2,005 problems).

### Run 49701370194, 2026-12-16, commit 8a32b94 (`multi`: N = 2, D-068 second try: tile 1's SRAM at x 902.56, post-GRT design repair at 30%, `clock_hz` 60 MHz)

Jobs: `gds` success (**1 h 33 min**), `precheck` success (all ten checks),
`gl_test` success, `viewer` success. 31,096 standard cells (3,212 flops,
6,816 timing-repair buffers) plus two SRAMs; standard cells 463,764 um^2:
**43.0%**. Setup at 16.667 ns: **+10.101 / +8.268 / +3.012 ns** (fast /
typical / slow), hold +0.099 / +0.280 / +0.599 ns, no violation. Routing
DRC 0, wire length 1,181,720 um. Magic DRC 64,910, every item inside the
two macro boxes (checked); 48 illegal overlaps; LVS 0; antenna 0.
**Max cap 0** (was 3). **Max slew 2** (was 7): `A_REN` of both SRAMs,
0.757 and 0.753 ns against 0.595 at the slow corner (0.491 and 0.490
against 0.476 typical; none fast). Each is driven by a `nor2_1` (`A_REN =
~we`) 170 to 250 um away: tile 0's at (114.7, 291.1), tile 1's at
(1151.5, 241.9). Tile logic at median x 309 (tile 0) and 1119 (tile 1).
Max fanout 5. Not yet the merge rule (slew). Next: D-076, the wire-length
repair limit at 150 um.
`pdn_check` 49716131417 on this run: green; 18 shorts (nine per macro, the
same nine band rectangles), nothing unconnected; pass 2 connected, worst IR
drop 0.182 mV (VPWR), 0.176 mV (VGND); the cut rail refused (2,005
problems).

### Run 49716131240, 2026-12-16, commit 8a8981f (`multi`: N = 2, D-076: wire-length repair at 150 um on top of the D-068 second try, `clock_hz` 60 MHz)

Jobs: `gds` success (**1 h 50 min**), `precheck` success (all ten checks),
`viewer` success, `gl_test` running at the time of writing. 33,889
standard cells (3,212 flops, 9,625 timing-repair buffers, 2,809 more than
the last run: the wire-length repair) plus two SRAMs; standard cells
492,951 um^2: **42.8%** (45.5% with the macros). Setup at 16.667 ns:
**+9.783 / +8.119 / +3.471 ns** (fast / typical / slow), hold +0.074 /
+0.285 / +0.603 ns, no violation. Routing DRC 0, wire length
1,180,307 um. Magic DRC 64,910, every item inside the two macro boxes
(checked: 64,910 inside, 0 outside); 50 illegal overlaps; LVS 0; antenna
0. **Max slew 0, max cap 0, max fanout 0** at every corner (the slow
corner's `report_check_types -max_slew -max_cap -max_fanout -violators`
lists nothing). The first run that meets the slew and cap part of the
merge rule (D-071).

### Run 49712980251, 2026-12-16, commit f0d0c72 (`n3`: N = 3, each SRAM under its own tile's logic at x 138.24, 812.64, 1352.16, post-GRT design repair at 30%, `clock_hz` 60 MHz)

Jobs: `gds` success (**2 h 29 min**), `precheck` success (all ten checks),
`gl_test` success, `viewer` success. 48,119 standard cells (4,771 flops,
11,559 timing-repair buffers) plus three SRAMs; standard cells
708,558 um^2: **63.1%** (65.6% with the macros). Setup at 16.667 ns:
**+9.612 / +7.651 / +2.864 ns** (fast / typical / slow), hold +0.088 /
+0.286 / +0.611 ns, no violation. Routing DRC 0, wire length
1,867,685 um. Magic DRC 87,893, every item inside the three macro boxes
(checked: 0 outside); 78 illegal overlaps; LVS 0; antenna 0. **Max slew
0** (was 24). **Max cap 2**: `A_DOUT[14]` of tile 2's SRAM and `A_DOUT[5]`
of tile 0's, 66.5 and 66.0 fF against 64 at the slow corner (66.8/66.4
typical, 67.3/66.8 fast). Max fanout 17 (buffers of 9 to 16 against 8; not
part of the merge rule). Tile logic now at median x 249, 795 and 1412,
over SRAM centres 256.6, 931.0 and 1470.6. Not yet the merge rule (cap).
Next: D-076's wire-length repair on `n3` (run 49736284785).
### Run 49718590935, 2026-12-16, commit 5e06dc3 (`s1`: stage 1, N = 2, the 512 x 16 SRAM per tile (D-072) at x 3.36 and 902.56, post-GRT repair and the 150 um wire-length limit, `clock_hz` 60 MHz)

Jobs: `gds` success (**2 h 34 min**), `precheck` success (all ten checks),
`gl_test` success, `viewer` success. 34,676 standard cells (3,246 flops,
9,749 timing-repair buffers) plus two 512 x 16 SRAMs (90,619 um^2 of
macro, 34,364 more than two 256 x 16); standard cells 508,761 um^2:
**45.5%** (49.6% with the macros). Setup at 16.667 ns: **+9.365 / +7.442
/ +3.034 ns** (fast / typical / slow; the macro's slower clock-to-out,
FACTS I10, costs 0.44 ns at the slow corner against run 49716131240),
hold +0.087 / +0.269 / +0.595 ns, no violation. Routing DRC 0 (12
iterations; the first had 13,345), wire length 1,158,590 um. Magic DRC
128,383, every item inside the two macro boxes (checked against the
236.8 x 191.34 um outline: 0 outside); 50 illegal overlaps; LVS 0;
antenna 0. **Max slew 0, max cap 0, max fanout 0.** Tile logic at median
x 329 and 1142. `pdn_check` now takes the macro from the run's own
`src/config.json`, so it can check this run.


### Run 49735449935, 2026-12-16, commit a165d8c (`s2`: stage 2, N = 2, crossbar v2 (SEMANTICS 0.8: PASS, LOOP, the crossbar's own synchroniser), 256 x 16 SRAMs at x 3.36 and 902.56, post-GRT repair and the 150 um wire-length limit, `clock_hz` 60 MHz)

Jobs: `gds` success (**1 h 47 min**), `precheck` success (all ten checks),
`gl_test` success, `viewer` success. 35,898 standard cells (3,373 flops,
161 more than stage 0; 10,167 timing-repair buffers) plus two SRAMs;
standard cells 522,124 um^2: **45.3%** (47.9% with the macros), 29,173
um^2 more than stage 0's run 49716131240 (synthesis estimated 17,025).
Setup at 16.667 ns: **+10.066 / +8.556 / +3.583 ns** (fast / typical /
slow), hold +0.027 / +0.218 / +0.557 ns, no violation. Routing DRC 0,
wire length 1,266,755 um. Magic DRC 64,912, every item inside the two
macro boxes (checked: 0 outside); 50 illegal overlaps; LVS 0; antenna 0.
**Max slew 0, max cap 0, max fanout 0.**
`pdn_check` 49757120247 on this run: green; 18 shorts (nine per macro, the
same nine band rectangles), nothing unconnected; pass 2 connected, worst
IR drop 0.231 mV (VPWR), 0.199 mV (VGND); the cut rail refused.
`pdn_check` 49747880765 (on s1) on this run: green; 27 shorts (nine per
macro, the same nine band rectangles), nothing unconnected; pass 2
connected, worst IR drop 0.255 mV (VPWR), 0.281 mV (VGND); the cut rail
refused.

### Run 49736284785, 2026-12-16, commit bac2338 (`n3`: N = 3, SRAMs under each tile at x 138.24, 812.64, 1352.16, post-GRT repair and D-076's 150 um wire-length limit, `clock_hz` 60 MHz)

Jobs: `gds` success (**2 h 41 min**), `precheck` success (all ten checks),
`gl_test` success, `viewer` success. 52,880 standard cells (4,771 flops,
16,413 timing-repair buffers, 4,854 more than run 49712980251: the
wire-length repair) plus three SRAMs; standard cells 763,091 um^2:
**67.9%** (70.1% with the macros). Setup at 16.667 ns: **+9.150 / +6.953
/ +3.306 ns** (fast / typical / slow), hold +0.078 / +0.289 / +0.627 ns,
no violation. Routing DRC 0, wire length 1,897,510 um. Magic DRC 87,893,
every item inside the three macro boxes (checked: 0 outside); 80 illegal
overlaps; LVS 0; antenna 0. **Max slew 0, max cap 0, max fanout 0** (was
cap 2, fanout 17). The first N = 3 run that meets the slew and cap part
of the merge rule (D-071).
`pdn_check` 49767096011 on this run: green; 27 shorts (nine per macro, the
same nine band rectangles), nothing unconnected; pass 2 connected, worst
IR drop 0.361 mV (VPWR), 0.256 mV (VGND); the cut rail refused. **Passes
the whole merge rule: keyer-s0 (D-080).**

### Run 49780490540, 2026-12-16, commit 8e88ac5 (`s2`: stage 2, N = 3, crossbar v2 (SEMANTICS 0.8), keyer-s0's placement: 256 x 16 SRAMs at x 138.24, 812.64, 1352.16, post-GRT repair and the 150 um wire-length limit, `clock_hz` 60 MHz)

Jobs: `gds` success (**4 h 06 min**; four gds runs shared the runners),
`precheck` success, `viewer` success; `gl_test` failed on a testbench bug
(BUGS 113: MCID 3 against an expected 2), and `gl_rerun` 49836541008 ran
the same gate-level steps on this run's netlist with the fixed testbench:
28 passed, 0 failed (62 lockstep tests skip at gate level, as always).
55,780 standard cells (4,930 flops, 159 more than keyer-s0; 17,961
timing-repair buffers) plus three SRAMs; standard cells 795,266 um^2:
**70.8%** (72.8% with the macros), 32,175 um^2 more than keyer-s0.
Placement 65.2%; detailed placement **62.0% before the post-CTS hold
repair, 71.2% after** (6,163 hold buffers; keyer-s0 59.5% to 68.5%).
Setup at 16.667 ns: **+9.127 / +6.887 / +3.100 ns** (fast / typical /
slow), hold +0.091 / +0.274 / +0.601 ns, no violation. Routing DRC 0,
wire length 2,186,811 um. Magic DRC 87,892, every item inside the three
macro boxes (checked: 0 outside); 78 illegal overlaps; LVS 0; antenna 0.
**Max slew 0, max cap 0, max fanout 0.**
`pdn_check` 49836501010 on this run: green; 27 shorts (nine per macro, the
same nine band rectangles), nothing unconnected; pass 2 connected, worst
IR drop 0.624 mV (VPWR), 0.663 mV (VGND); the cut rail refused. (The
push-started 49830306034 failed in every job at the PDK download, "The
read operation timed out", before any check.) **Passes the whole merge
rule: keyer-s2 (D-084).**

### Run 50024157234, 2026-12-17, commit 7e22f29 (`s3s`: stage 3s, the hybrid with serializer mode 3, SPI master in tile 0 (SEMANTICS 0.11 15.8), D-090's cap margin 60)

(Logged on 2026-12-21 from `scripts/gds_report.py`; WORKLOG 2026-12-17
has the same figures.) Jobs: `gds` success (2 h 34 min; no other
hardening run shared its runners), `precheck` success (10 of 10),
`viewer` and `gl_test` success. 57,183 standard cells (4,951 flops;
18,866 timing-repair buffers) plus three SRAMs; standard cells 820,992
um^2: **76.4%** with the macros (74.2% standard cells). Setup at 16.667
ns: **+9.039 / +6.915 / +2.660 ns** (fast / typical / slow), hold +0.064
/ +0.233 / +0.528 ns, no violation. Routing DRC 0, wire length 2,311,047
um. 65 illegal overlaps; LVS 0; antenna 0. **Max slew 0, max cap 0, max
fanout 0.** Magic 50057454443: 116,528 markers, every one inside the
three macro boxes. `pdn_check` 50057459476: 27 shorts on 18 OBS
rectangles with no Metal4, 0 problems; pass 2 connected, worst IR drop
0.637 mV (VPWR), 0.343 mV (VGND); the cut rail refused. Mutation
49979880579: two survivors, both then proved equivalent (BUGS 124). **Passes the whole merge rule: keyer-s3.**

### Run 50211168011, 2026-12-18, commit 9aa4c80 (master = `keyer-s3`: the confirmation run of the merge)

Jobs: `gds` success (3 h 20 min; it shared the runners with 3b's
50219179772), `precheck` success (10 of 10), `viewer` and `gl_test`
success. **Equal to 50024157234 in every figure**: 57,183 standard
cells, 76.4%, setup +9.039 / +6.915 / +2.660 ns, hold +0.064 / +0.233 /
+0.528 ns, routing DRC 0 and wire length 2,311,047 um, 65 illegal
overlaps, LVS 0, antenna 0, max slew, cap and fanout 0 (only the step
times differ: detailed routing 1 h 35 against 1 h 13, with the runners
shared). Magic 50564369002: 116,528 markers, all inside the three macro
boxes (0 outside). `pdn_check` 50564372178: 27 shorts on 18 rectangles,
0 problems; pass 2 connected, worst IR drop 0.637 mV (VPWR), 0.343 mV
(VGND); the cut rail refused. (Both jobs of that pdn_check run showed an
"exit code 255" annotation: the informative IRDropReport step failing as
D-065 expects, under `continue-on-error`; BUGS 129.)

### Run 50219179772, 2026-12-18, commit 3af22d1 (`s3b`: stage 3b, 10BASE-T Manchester receive on pin 11 + k and capture/replay group 7 (SEMANTICS 0.12 15.9, D-092))

Jobs: `gds` success (**2 h 20 min**; it shared the runners with master's
50211168011 only), `precheck` success (10 of 10), `viewer` and `gl_test`
success. 56,839 standard cells (4,952 flops, one more than keyer-s3;
18,617 timing-repair buffers, 249 fewer) plus three SRAMs; standard
cells 819,046 um^2: **76.2%** with the macros (74.0% standard cells),
1,946 um^2 less than keyer-s3 (the repair buffers vary run to run more
than 3b adds). Setup at 16.667 ns: **+9.182 / +7.210 / +2.767 ns**
(fast / typical / slow), hold +0.043 / +0.195 / +0.458 ns, no violation.
Routing DRC 0 (30, 1, 0, 605, 2, 0 by iteration), wire length 2,166,767
um. 78 illegal overlaps; LVS 0; antenna 0. **Max slew 0, max cap 0**,
max fanout 1 (not in the merge rule). Magic 50564369002: 116,526
markers, all inside the three macro boxes (0 outside). `pdn_check`
50564372178: 27 shorts on 18 rectangles, 0 problems; pass 2 connected,
worst IR drop 0.338 mV (VPWR), 0.332 mV (VGND); the cut rail refused.
The layout part of the merge rule is met; lockstep passed (test_s3b);
merged as **keyer-s4** (d0284f3, 2026-12-22; src identical to 3af22d1): check 50982962385 green, mutation 50898517842 0 survivors after review (1,159 mutants, 1,138 killed, 21 equivalent).

### Run 51012864700, 2026-12-22, commit 384d9a0 (`h3`: QA's H3 fixed in the RTL, a host PC write landing in the START cycle (SEMANTICS 0.14, D-100); the freeze candidate)

Jobs: `gds` success (**2 h 30 min**), `precheck` success (10 of 10),
`viewer` and `gl_test` success. 56,862 standard cells (4,952 flops, as
keyer-s4; 18,634 timing-repair buffers) plus three SRAMs; standard cells
815,458 um^2: **75.9%** with the macros (73.7% standard cells). Setup at
16.667 ns: **+9.517 / +7.617 / +2.079 ns** (fast / typical / slow), hold
+0.053 / +0.223 / +0.498 ns, no violation. Routing DRC 0 (132, 30, 20,
0, 0 by iteration), wire length 2,114,672 um. 68 illegal overlaps; LVS
0; antenna 0. **Max slew 0, max cap 0**, max fanout 0. Magic
51153295665: 116,527 markers, all inside the three macro boxes (0
outside). `pdn_check` 51153302734: 27 shorts on 18 rectangles, 0
problems; pass 2 connected, worst IR drop 0.467 mV (VPWR), 0.421 mV
(VGND); the cut rail refused (2,005 problems). The layout part of the
merge rule is met (`scripts/gds_report.py 51012864700`).
