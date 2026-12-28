# Red team 15: the gate-level and SDF evidence, and whether its controls can tell a wrong chip from a right one

Checkout: master 73966f2 (read-only copy at `rt15/repo`). Netlist: `tt_submission` of gds run 51012864700. The SDF files and the final netlist came from that run's `GDS_logs` artifact (`work/dl/gdslogs`, 2.7 GB unpacked, safe to delete). Real results came from gl_full 51370192306 (`gl_full_results`) and gl_catalogue 51260621552 (all shard artifacts). Nothing was dispatched, committed or pushed.

**Limits on what I could run locally.** The IHP PDK is not installed on this Mac. I did not download it.
- **SDF tooling.** `test/sdf_delays.py` reads only module names and output ports from the cell models. I wrote that information into a stub derived from the SDF and the netlist (`work/sdf/make_cell_stub.py`). With the stub, the script reproduces the CI run's printed counts and paths exactly for the slow corner (99,996 / 51,717 / 56,879 / 5,142; paths 7.341 / 8.469 / 14.413 / 0.931; shift 7.769).
- **Harness gaps.** For these I used a stand-in. It is the `GATES=yes` build of `test/Makefile` with the three PDK lines removed (`work/h/makefile_standin.diff`). `GL_NETLIST` is the RTL with the chip's parameters (NCORES=3, MEM512=1, as SYNTH_PARAMETERS sets them), concatenated into one file (`work/h/standin/clean.v`). Everything else is the real gate-level harness as the workflows run it: `-DGL_TEST`, no COMPAT or LINEAGE comparisons, `GATES=yes` in the environment, and the same tests.

## What the runs claim

- **GATELEVEL.md.** Every judge with an `rtl_case()` (109) ran through the pads on the zero-delay netlist: "109 run, 109 passed, 0 failed". The harness is "the Keyer-N golden model with its own pin-level host interfaces compared with the netlist's pads every cycle; the judge's line models on the pads; the judge's own sigrok check; the outboxes read back over SPI". "Negative controls: 2 of 2 failed the comparison as required (a wrong expected pad; the model's MOSI forced during RUN)".
- **GL_SDF.md (pre-registered).** 12 drawn judges × 3 corners, at 16.667 ns, with the SDF "annotated onto the design at time zero".
  - The pass rule: "A case passes when every pad comparison holds, the judge's check passes, and the readback equals the model's". "A case that does not finish inside its job's time limit is reported as not run, not as a pass or a fail".
  - Its controls:
    - "Delays present": one pad's clock-to-pad delay is greater than 0, and fast < typ < slow.
    - "Negative control": the slow corner at 10 ns must fail.
  - Its result: not yet run.
- **VERIFICATION 7b, EVIDENCE.md:65-66 and the `gl_full` workflow.**
  - Zero delay: "109 of the 111 tests run on the netlist and all 109 pass".
  - With delays: "13 tests pass at each of the three corners" (run 51370192306). The delays are written into the netlist by `test/sdf_delays.py`, and "a late or early path shows as a pad mismatch" (gl_full.yaml:19-20).

## Gaps shown by a planted fault

### G1. The `delays` job ignores `sdf_delays.py`'s own failure. A layout that misses 60 MHz goes on to the timing jobs.

**Where:** `.github/workflows/gl_full.yaml:104-109`.
- The script's exit status is piped into `tee`: `python3 test/sdf_delays.py ... | tee -a gl_timing/paths.txt`.
- The step runs in GitHub's default shell, `bash -e {0}`. Run 51370192306's `delays` log shows "shell: /usr/bin/bash -e {0}". There is no `pipefail`, so only `tee`'s status counts.
- The script exits 1 on "FAIL: an SDF entry is unmatched or a path does not fit the clock" (`sdf_delays.py:378-380`), but only after it has written the netlist with the `KEYER_DUT_CLK_DELAY` define.
- That check is the only one in the flow that looks at every path. The simulations see only the paths their tests exercise.

**Plants:**
- **S3:** the slow SDF with every delay × 1.2 (`work/sdf/plant_S3_slow_x1.2.sdf`). This is a chip that misses 60 MHz at slow.
- **S1:** every CELL instance name unmatched, so all IOPATH delays are lost.

Both were made by `work/sdf/make_sdf_plants.py`.

**Command:** `work/sdf/job/step.sh` is the step's lines verbatim, with two changes: the stub replaces the PDK cell file, and the summary line is dropped. It was run as `/bin/bash -e step.sh` in a job-shaped folder whose slow-corner SDF is the plant.

S3 output (`work/sdf/job/step_out.txt`):
```
== slow (nom_slow_1p08V_125C, --pick max --merge max)
  longest register to register                        17.296 ns  (net _00646_)
clock 16.666 ns: ... input and output pad paths keep -1.155 ns, register paths -0.630 ns (setup) and 1.117 ns (hold)
FAIL: an SDF entry is unmatched or a path does not fit the clock
step exit (bash -e, as GitHub's default shell) = 0
```
`gl_timing/slow.v` is written and would be uploaded as `gl_timing_netlists`.

S1 (`step_out_S1.txt`) prints "56879 with no IOPATH delay" and FAIL, and the step still exits 0.

**What follows:** the run's verdict is decided by the 13 timing simulations alone. The project's own data suggests they are weak against this. VERIFICATION 7b says that with every slow delay × 1.25, `test_lockstep_alu_and_branches` "passed before the audit existed", although its longest register path (14.41 × 1.25 = 18 ns) exceeds the clock. I could not run the 13 tests on S3 here; the command is in the "Not demonstrated locally" section.

**Fix:** add `set -o pipefail` (or `shell: bash`) to that step, or test `${PIPESTATUS[0]}`.

### G2. `sdf_delays.py` never checks that CELL (IOPATH) entries matched. Every flop's clock-to-Q delay can vanish with exit 0.

**Where:**
- `test/sdf_delays.py:242-257`: an output with no matching IOPATH gets delay 0 and is counted in `no_io`.
- `:356-357`: that count is printed as "(tie cells)".
- `:361, :378`: only INTERCONNECT entries are checked for a match.
- The docstring (`:42-43`) says the script "exits 1 if ... an SDF entry matches no pin".

**Plant S2:** the CELL entries of the 4,952 `sg13cmos5l_dfrbpq_1` flops are renamed (`plant_S2_flop_iopath_unmatched.sdf`). In practice this is any escaping or hierarchy difference that hits a subset of instances.

**Command:**
`python3 test/sdf_delays.py <nl> S2.sdf out.v --pick max --merge max --cells cells_stub.v macro/*/RM_*_c2_bm_bist.v`
It was run at each corner with that corner's pick and merge (`work/sdf/plants_S1_S2.txt`, `S2_three_corners.txt`):
```
cells: 99996 instances, 51717 in the SDF; 56879 driven nets, 10094 with no IOPATH delay (tie cells)
SDF interconnects not matched to a netlist pin: 0
... fast: register to output pad 3.105, hold 0.140; typ: 5.083, 0.332; slow: 8.157, 0.581
exit=0   (no FAIL line at any corner)
```
- The real count is 5,142, and those are exactly the 5,006 `tiehi` plus 136 `tielo` cells. S2 nearly doubles it, and nothing objects.
- The result also satisfies GL_SDF's "Delays present" control: a pad delay greater than 0, ordered fast < typ < slow. So that control would not catch partial annotation either.
- A netlist with less delay than the layout only gains setup margin. The hold margin printed above stays positive. So the timing jobs are expected to pass it (command in the "Not demonstrated locally" section).

**Fix:** fail when an SDF IOPATH (instance, output) has no netlist driver, except `clkload*` cells, whose outputs are unconnected. The real SDF drops 25 such keys: `work/sdf/audit_io.py` output, all of them `clkload*` cells. Also fail when `no_io` differs from the number of tie cells.

### G3. The catalogue harness does not compare the IRQ pad when the netlist shows X or Z there. A floating or unreset IRQ passes every judge and both controls.

**Where:** `test/test_catalogue_pads.py:161-163`. Bits uo[1:0] are skipped, not failed, when the design's bit is not 0 or 1. The skipped cycles are only counted and logged (`:291-294`); they are never asserted. MISO is safe, because `SpiMaster._byte` (`keyer_tb.py`) fails if the host samples an X. Nothing samples IRQ.

**Plants**, applied to the stand-in netlist (`work/h/standin/plant_irq_z.diff`, `plant_irq_noreset.diff`):
- `assign uo_out = {uo_int[7:2], 1'bz, uo_int[0]}`: the IRQ pad is undriven.
- IRQ from a register with no reset (in silicon, an arbitrary power-up interrupt level).

**Command** (from `work/h/repo/test`):
```
KEYER_CATALOGUE=ir_rc5,control KEYER_REQUIRE_SIGROK=1 GATES=yes make SIM_BUILD=sim_build/standin_irq \
  GL_NETLIST=$W/h/standin/plant_irq_z.v COCOTB_RESULTS_FILE=sim_build/standin_irq/results.xml COCOTB_TEST_MODULES=test_catalogue_pads
```
Output (`work/h/run_catalogue_plant_irq_z.log`):
```
test_judge_ir_rc5: 14622 cycles compared at the pads with readback (...; MISO undefined in 4 cycles, IRQ in 14622)
** test_catalogue_pads.test_pads_ir_rc5          PASS
** test_catalogue_pads.test_control_wrong_pad    PASS
** test_catalogue_pads.test_control_forced_pin   PASS
** TESTS=3 PASS=3 FAIL=0 SKIP=0
```
`tools/gl_catalogue.py summary` on that folder: "run 1, passed 1, failed 0 / negative controls ... 2 of 2 passed / ok = True". The unreset-register plant gives the same result (`run_catalogue_plant_irq_noreset.log`).

**Contrast:** the same plant under gl_full's harness (`keyer_tb.PadLockstep`, which compares uo[7:1] strictly) fails at once (`run_glfull_plant_irq_z.log`):
"AssertionError: cycle 0: uo_out[7:1]: model=00 DUT=000000Z0".

**Scope:** this gap is latent. In all 109 real catalogue logs (gl_catalogue 51260621552) IRQ was undefined in 0 cycles. So it hides nothing in the reported result, but the catalogue harness would not have caught a fault there. gl_full's suite does cover it.

### G4. The negative controls test the comparator, not the chip.

**Where:** `test_catalogue_pads.py:242-263` and `:333-357`.
- `wrong_pad` flips the model's expected uo2 at t0+100.
- `forced_pin` holds the model's MOSI.

Both change only the model's side. They pass whenever the design matches the model until the fault, whatever the design is. G3 shows them passing on a faulty design.

There is no control in which a changed netlist (a planted cell or net fault) must fail. The red-team 14 mutation work does that for LEC, not for gate-level simulation.

`gl_full` has no negative control in the run at all, neither zero-delay nor timing. VERIFICATION 7's flipped model pad and off-by-one PC, and 7b's ×1.5 and ×2 scaled delays, were local scratch runs ("not kept").

### G5. `gl_report.py`: skipped and errored tests count as passing, and the timing groups have no completeness check

**Where:**
- `test/gl_report.py:33-39`: only `<failure>` and `<skipped>` are read. cocotb 2.1's status `error` ("Test initialization failed", `regression.py:744-748`) is written as `<error>` and is counted as **passed**.
- `:99`: skipped tests do not set the exit status, even with `--expect-all`.
- `gl_full.yaml:296`: the timing lines run without `--expect-all`, and the 13 names live only in hand-written filters (`:195-211`).

Plants are on copies of run 51370192306's real `gl_full_results` (`work/report_plants/plant_results.py`, output in `out.txt`):
```
R1 one zero-delay test turned <skipped>:  gl_report.py --expect-all  -> "109 tests: 108 passed, 0 failed, 1 skipped", exit=0
R2 one zero-delay test given <error>:     gl_report.py --expect-all  -> "109 tests: 109 passed, 0 failed, 0 skipped", exit=0
R3 slow tile0 file without uart_loopback: gl_report.py timing_slow_*  -> "12 tests: 12 passed", exit=0
```
- **R2:** the shard's own `make` would fail, because cocotb's `check_results` counts errors. So the run would be red, but the report's summary would say "109 passed".
- **R3:** in practice this would come from a renamed test, and the job stays green. I ran the stand-in with a timing-style filter that names one existing and one missing test, `'^(test_s1\.test_s1_id_version|test\.test_lockstep_uart_loopback_RENAMED)\Z'`. Result: make exit 0, "TESTS=1 PASS=1", `gl_report.py` exit 0 (`work/h/run_filter_renamed.log`).
- There are no runtime skips in the suite today. With a filter, cocotb's TESTCASE mode overrides skip decorators (`regression.py:388`). So R1 is latent too.

### G6. The catalogue harness ignores the timing clock and always runs at 20 ns

**Where:** `test/test_catalogue_pads.py:210` uses `Clock(dut.clk, 20, unit="ns")`. Every other suite uses `keyer_tb.clock()`, which honours `KEYER_CLK_PS`.

**Command:** the stand-in with `GL_TIMING=slow`. The Makefile then exports `KEYER_CLK_PS=16666` and compiles `-DGL_TIMING`; the stand-in carries the slow shift define:
`KEYER_CATALOGUE=ir_rc5 KEYER_REQUIRE_SIGROK=1 GATES=yes make GL_TIMING=slow GL_NETLIST=.../clean_timing_slow_shift.v ... COCOTB_TEST_MODULES=test_catalogue_pads`

Output (`work/h/run_catalogue_gl_timing_clock.log`): "14622 cycles compared" in 292,540 ns, the same as at zero delay. That is 20.0 ns a cycle, not 16.667.

**Consequences:**
- If GL_SDF's harness is built on this file, its 36 cases would run at 20 ns, not the "16.667 ns for every case" of GL_SDF:73.
- The I/O shift computed for 16.666 ns would give every output path 3.33 ns of extra margin.
- The 10 ns control would not get 10 ns either. It would then fail as a control, so that one, at least, would notice.

## Not demonstrated locally (need the PDK; commands for GitHub or a machine with `PDK_ROOT` at pdk.json's e73adb4)

1. **Do the 13 timing tests catch S3 (×1.2 at slow)?** Prediction: some, maybe all, pass. Either way the step of G1 is green.
   ```
   python3 test/sdf_delays.py nl.v plant_S3_slow_x1.2.sdf /tmp/slow_x12.v --pick max --merge max \
     --cells $PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v macro/*/RM_IHPSG13_1P_*_c2_bm_bist.v   # prints FAIL, exit 1, file written
   cd test && GATES=yes make GL_TIMING=slow GL_NETLIST=/tmp/slow_x12.v COCOTB_TEST_MODULES=test,test_s1,test_mut_core \
     COCOTB_TEST_FILTER='"<gl_full.yaml:195 tile0 filter>"' COCOTB_RESULTS_FILE=$PWD/s3.xml; python3 gl_report.py s3.xml
   ```
   Repeat for the groups `ser_xbar`, `tiles` and `n3`. If all 13 pass, the timing subset cannot see a chip that fails slow-corner setup by 0.63 ns.
2. **Does S2 (no flop clock-to-Q) pass the 13 tests?** Use the same commands with `plant_S2_flop_iopath_unmatched.sdf` at each corner, using `make_sdf_plants.py`'s S2 rule on the fast and typ SDFs. Expected: pass at all three corners.
3. **GL_SDF's harness, if it uses Icarus `$sdf_annotate` as section 4 states.**
   - Nothing in the tree counts annotated arcs, and Icarus reports a missed instance only as a warning.
   - FACTS V3 records that `$sdf_annotate` aborted on this netlist after 20 minutes.
   - A harness that greps the vvp log for `SDF WARNING` or `ERROR`, and compares the count of annotated IOPATH and INTERCONNECT entries with the SDF's (151,485 IOPATH, 108,111 INTERCONNECT at slow), is needed before section 4's controls mean what they say.
4. **The readback is skipped when a thread still runs.** `test_catalogue_pads.py:283-289` compares the outbox bytes only when both threads have stopped (`assert still or got == want`). How many of the 109 judges skip it is not logged.
   To measure it, log `still` per judge and rerun the RTL pads mode: `make NCORES=3 MEM512=1 COCOTB_TEST_MODULES=test_catalogue_pads`. MISO is still compared bit by bit during the readback, so this weakens only the "readback equals the model's" clause of the pass rule.

## What I checked that holds

- **The netlist simulated is the hardened one.**
  - `GDS_logs` `nl/tt_um_ahan17x_keyer.nl.v` is byte-identical (`cmp`) to `tt_submission/tt_um_ahan17x_keyer.v`.
  - The shard logs print commit 384d9a0, SYNTH_PARAMETERS `["NCORES=3","MEM512=1"]`, and a 7,746,088-byte netlist.
  - The iverilog line of a gl_catalogue shard and of a gl_full timing job compiles only:
    - the PDK io, stdcell and udp files;
    - the three macro models;
    - `gate_level_netlist.v` (or `gl_timing/slow.v`, with `-DGL_TIMING`);
    - `tb.v`.
  - No `src/` RTL is compiled, so nothing can shadow a netlist module.
  - `-DGL_TEST` leaves out COMPAT and LINEAGE.
  - The `delays` job's `cmp` of the SDF's netlist against tt_submission is not in a pipe, so it is enforced.
- **The timing jobs really simulate the delays.** They run at 16.666 ns: uart loopback took 704,821.8 ns, about 42.3 k cycles, against 41 k on the RTL. They run at 1.6 to 2.2 k sim-ns per wall second, against the zero-delay speed.
- **`sdf_delays.py` on the real SDF.**
  - 0 unmatched interconnects.
  - All 5,142 no-IOPATH drivers are tie cells.
  - The only 25 dropped IOPATH keys are on `clkload*` cells.
  - The SRAM macros' A_CLK→A_DOUT delays *are* applied: about 6.3 ns at slow, for example `assign #(6.387, 6.259) \tile0.u_tile.dbg_ir[15]`.
  - Slow register path 14.41 ns, against STA's 14.34 ns.
- **gl_full's pads comparison** (`keyer_tb.PadLockstep._check_pads`) treats X or Z on uio_out, uio_oe and uo[7:1] as a mismatch. The G3 plant fails there at cycle 0. MISO X is tolerated only where SEMANTICS leaves the value open, and `SpiMaster` fails if a sampled MISO bit is X, except for stale reads.
- **Test discovery.**
  - `gl_shards.tests()` finds exactly the 111 decorated tests that an AST walk finds, and no module of the Makefile registers tests dynamically.
  - `--expect-all` matched 109 results plus the 2 listed as not run.
  - cocotb 2.1's TESTCASE mode runs skip-decorated tests under a filter (`regression.py:388`).
- **Catalogue counting.** `gl_catalogue.py summary` counts a judge as failed when it is skipped, missing or has an unparsable results file. In the real run the controls really ran at gate level, on the netlist, in the shard that lists `control`.
- **The pre-registered draw.**
  - SHA-256 of the published signature equals R (`d566d3c1…6e44`).
  - The round start computes to 1798016400 (09:00:00 UTC).
  - `sdf_draw(R)` at HEAD (pool 109) gives the recorded twelve in the recorded order.
  - `git diff 0cfc668 HEAD -- docs/GL_SDF.md` changes only section 8.
- **No catalogue run actually hid anything through the X rules.** IRQ was undefined in 0 cycles in every one of the 109 real logs. MISO was undefined in 4 cycles in 67 judges (stale outbox reads) and in 0 cycles in 42.

## Doc wording that claims more than the runs show

- **GATELEVEL.md:12.**
  - "compared with the netlist's pads every cycle": IRQ (and MISO) are compared only where the netlist shows 0 or 1 (G3).
  - "the judge's line models on the pads" and "the judge's own sigrok check": both act on the **model's** pads (`ChipView`). Those equal the netlist's only on the bits that were compared.
- **GATELEVEL.md:14.** The controls are described as showing that "the comparison" fails as required. They show the comparator responds to a change on the model side. They do not show that a wrong netlist fails (G4).
- **gl_full.yaml:19-20 and VERIFICATION 7b**, "a late or early path shows as a pad mismatch":
  - This holds only for paths the 13 tests exercise. 7b's own ×1.25 result is the counterexample.
  - The one all-paths check, the script's fit check, is not enforced in CI (G1).
- **sdf_delays.py:42-43 and :356-357.**
  - "It exits 1 if ... an SDF entry matches no pin" covers INTERCONNECT entries only (G2).
  - "(tie cells)" labels any output that lacks a delay.
- **GL_SDF.md, sections 1 to 7 (frozen).** They describe a harness that does not match the tooling the repo can run:
  - **SDF value.** "the run uses the typical value of each, Icarus's default" (:24-25), against gl_full's min at fast and max at slow, with arcs merged.
  - **Annotation.** "compiled with Icarus 13's specify paths on and the corner's file annotated" (:75-76), against FACTS V3: `$sdf_annotate` aborted on this netlist.
  - **SRAM delays.** "the SDF entries of the three SRAM instances are not applied" (:97, and section 7), against `sdf_delays.py`, which applies them.
  - **Clock.** "16.667 ns for every case" (:73), against the 20 ns the catalogue harness actually runs (G6).

  Whichever harness gets finished, section 8 will have to depart from the pre-registration or use a method the repo has already found unworkable.
- **GL_SDF.md:78.** It says the clock points are ones "the harness states and checks before the round's value is used". Section 8 (:140) says the harness is still "being finished" after R was published at 09:00 UTC on 2026-12-23. The harness is therefore being written with the twelve judges known.
- **GL_SDF.md:104-105.** A case that times out is "not run, not as a pass or a fail". Section 6's prediction, "All 36 cases pass", cannot then be refuted by a drawn case that hangs or runs slowly. A timeout should count against the prediction, or the time limit should be pre-registered per case.
- **README.md:155-157** still gives only the template job's "35 tests ... 71 skipped" as the gate-level result. That is an understatement: gl_full's 109 of 109 is not mentioned.

## Files

All under `work/`:

- **`sdf/`**
  - `make_cell_stub.py`, `cells_stub.v`: the stub for the cell models.
  - `make_sdf_plants.py`: makes the S1, S2 and S3 plants, which are in the same folder (`plant_S*.sdf`).
  - `audit_io.py`, `plants_S1_S2.txt`, `S2_three_corners.txt`.
  - `job/step.sh`, `job/step_out.txt` (S3), `job/step_out_S1.txt`.
- **`h/`**
  - `makefile_standin.diff`.
  - `standin/clean.v`, `standin/plant_irq_z.v`, `standin/plant_irq_noreset.v`, `standin/*.diff`, `standin/clean_timing_slow_shift.v`.
  - The run logs `run_*.log`.
  - `repo/`: a working copy whose `test/Makefile` has the stand-in edit.
- **`report_plants/`**: `plant_results.py`, the R1 to R3 trees, `out.txt`.
- **`dl/`**: the downloaded artifacts. `gdslogs` is 2.7 GB and can be deleted.
