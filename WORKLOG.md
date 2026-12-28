# Keyer work log

(The project was called Loom until 2026-10-02, DECISIONS D-017; entries before that date use the old names.)

Newest entries at the bottom. Times are US Eastern.

## 2026-10-01

- 00:30 Cloned the CMOS5L Tiny Tapeout template (`cmos5l` branch). The GDS action uses `pdk: ihp-sg13cmos5l`; default clock period 20 ns; tiles set in `info.yaml`. Note: the template's info.yaml comment still lists sky130 tile sizes; ignore it, Jane Street says 6x4.
- 00:35 Sparse-cloned the IHP open PDK `dev` branch. CMOS5L has an 84-cell standard library. Key areas: DFF w/ reset 49.0 um^2, mux2 18.1, NAND2 7.3, latch 30.8.
- 00:40 Found that `sg13cmos5l_sram` is a symlink to the SG13G2 SRAM macros. `RM_IHPSG13_1P_256x16` is 28,127 um^2 (< 1 tile). Flip-flop IMEM of the same size would be ~275,000 um^2. Decision: SRAM macro for program memory, flop model for simulation.
- 00:45 Wrote PLAN.md (architecture decisions, scope, milestones, risks, what needs Ahan).
- 01:10 Wrote `docs/isa.md` (ISA v0.1 draft): 2 barrel threads, 16-bit regs, 76 instructions, 24-pin space with open-drain mode, per-thread sticky-tick timer, inbox/outbox FIFOs, SPI host register map. Changed the draft so the register field is always at bits [11:9] (simpler decoder).
- 01:25 `tools/loom_isa.py`: encoding table, encode/decode/disasm, generates `src/loom_isa.vh`. Self-check: all 76 instructions round-trip, no opcode collisions.
- 01:40 `tools/loomasm.py`: two-pass assembler (labels, expressions, .org/.word/.equ, pin names uio0/ui0/uo0, LDW pseudo-op, range checks). Assembled a UART-style program correctly.
- 02:05 `tools/loomsim.py`: cycle-exact ISS. Models the 2-flop input synchroniser, edge detection, timer, DELAY, FIFOs, open-drain pins, both threads.
- 02:20 `tools/test_iss.py`: 18 tests, all passing. Three of my own expected values were wrong at first (hand arithmetic), the simulator was right each time. One finding worth keeping: a late loop iteration completes its WAITT immediately on the sticky tick and the next on-time WAITT is back on the tick grid, so phase is preserved. Test now asserts exactly that.
- 02:50 Firmware for all three required protocols runs on the ISS against independent protocol models (`tools/protomodels.py`): UART decoder with bit-timing checks, UART stimulus with baud error, SPI mode-0 slave, I2C EEPROM-style slave with clock stretching. 8 firmware tests pass; 27 tests total.
- ISA changes forced by writing real firmware (all in `docs/isa.md`):
  - `RDLR rd` / `JMPR rs`: nested subroutines need to save the link register (I2C byte -> bit routines).
  - `DJNZ rd, off`: decrement-and-loop without touching flags. `DEC` writes C and silently clobbered the data bit waiting for `WRC` — a classic bit-bang hazard, now documented. DJNZ also saves one slot per bit in every loop.
- Firmware findings worth keeping for the datasheet:
  - Push-pull outputs are 0 after reset, so active-low selects should use uio pins with pull-ups (tri-stated at reset).
  - For minimum-duration phases (I2C) use `SETT`+`WAITT` per phase; for phase-locked bit streams (UART/SPI) use one `SETT` per byte and `WAITT` per bit. Sticky ticks preserve phase but not minimum width after a late iteration (seen on SPI: a 20-cycle period after a byte boundary until the per-byte resync was added).
  - RX sampling needs a calibrated constant (`1.5 * period - 8`) to centre the sample; verified to land within 4 cycles of mid-bit.
  - The host must respect inbox levels: 16-deep, writes drop when full. Tests use a feeder model now; the demo-board driver will do the same.
- Program sizes: UART 37 words, SPI 31, I2C 110 (of 256).
- Committed to a local git repo (`/home/claude/loom`, commit 8616b33).
- 03:50 RTL written, Verilog-2005: `loom_fifo.v`, `loom_imem.v` (behavioural + `LOOM_IMEM_SRAM` wrapper for `RM_IHPSG13_1P_256x16`), `loom_pins.v`, `loom_core.v` (barrel core, timers, decode/execute), `loom_host.v` (SPI slave + register map), `tt_um_ahan17x_loom.v`. Icarus compiles; Verilator `-Wall` lint clean.
- 04:05 First Yosys synthesis against the CMOS5L typical liberty:
  - Flop-based program memory: 18,956 cells, 429,092 um^2. That is the entire usable budget; 4,096 of the 5,302 flops and most of the 3,932 mux2 are the memory. Confirms the SRAM-macro decision.
  - SRAM macro black-boxed: 6,410 cells, 1,190 flops, 114,169 um^2 of standard cells, plus the 28,127 um^2 macro. About a third of the usable area.
  - Scripts in `synth/`. No timing numbers yet (needs the LibreLane flow).
- 04:40 cocotb testbench: `test/tb.v` models the bidirectional pads (uio_in follows the DUT's drive when enabled, else the test's `uio_ext`). `test/loom_tb.py`: pad driver, SPI master, and the `Lockstep` harness: from reset, every cycle it feeds the RTL's exact inputs to the ISS, compares pin drive registers, PCs, timers, running state, the executing instruction and whether it committed, and the register file after each commit; host effects seen at the RTL host interface (IMEM writes, run/stop, PC writes, FIFO pushes/pops, pin mode, FIFO clear, soft reset) are mirrored into the ISS the same cycle.
- 04:50 Host interface tests pass at SCK = clk/8, clk/16, clk/32: ID, STAT, PINMODE, LEVELS, PINS, IMEM write + read-back, FIFO round trip through a running thread.
- 05:10 Lockstep found one real bug, in the ISS not the RTL: the simulator's synchroniser gave 1 cycle of input latency instead of 2. UART/SPI tests were parity-insensitive and passed anyway; the I2C clock-stretch wait polls every slot and caught it. Fixed, and added a test that checks the latency on both thread parities.
- 05:20 All 9 cocotb tests pass: 3 host-interface, 6 lockstep (ALU/branches, pins/timers/delays with two threads, UART loopback T0->T1, SPI master vs slave model, I2C with repeated start + clock stretching + SPI-fed commands, constrained-random programs on both threads with random pin noise). ~5.5 million simulated ns, 53 s.
- Filled `info.yaml` (6x4, 50 MHz, pinout), `docs/info.md`, README. Committed (ad24a2d). Delivered `loom.zip` (repo without .git).
- 05:50 Formal (SymbiYosys via `yowasp-sby`, z3, abc), see `formal/README.md`:
  - `loom_fifo`: occupancy bookkeeping fully proved by k-induction; FIFO data order checked by BMC to depth 20 (DEPTH=4 instance; RTL is parameter-generic). z3 ran out of memory on the 16-deep instance past depth ~20; the small instance covers the same logic.
  - `loom_pins`: fully proved: open-drain pins are never driven high under any command/host sequence; uo[1:0] fixed; synchroniser latency exactly 2 cycles; edge history exactly 2 cycles.
  - `loom_core`: 7 properties (tick never lost, disabled timer never ticks, PC only moves on commit/host write, threads start only via host or START, halted implies stopped, thread parity, blocked threads hold PC) proved by abc PDR in 0.1 s. z3 OOMs on the core; yowasp-sby's parser crashes on the abc engine, so `formal/run_core_pdr.sh` runs abc directly.
- Committed 090f90e. Delivered updated `loom.zip`.

## Status at end of session 1

Done: plan, ISA v0.1 (79 instructions), assembler, cycle-exact ISS (28 Python tests), UART/SPI/I2C firmware verified against protocol models, complete RTL (lint clean), SPI host interface, 9 cocotb tests including cycle-by-cycle lockstep from reset, formal proofs on FIFO/pins/core, Yosys area estimate (114k um^2 logic + 28k um^2 SRAM macro of ~430k usable), info.yaml at 6x4, datasheet draft, README.

Needs Ahan next:
1. Create the public GitHub repo (from the zip; `git init` is already done, just add the remote and push) and enable Actions + Pages. The `gds` workflow is the first real test of the flow at 6x4; the `test` workflow runs the cocotb suite.
2. Decide: project name, 2 vs 4 threads, 256 vs 512 words, SPI host interface (all fine to keep).
3. Sign-up form; teammates.

Next for me: SRAM macro flow config (copy from Tiny Tapeout's `ttihp-sram-test`), the demo-board Python driver, timing report once the action runs, then stretch features (CRC engine, capture buffer, serializer, USB LS).

## 2026-10-02

- Reviewed Thomas Gilbert's `tt_um_loom` (friend's entry, same model lineage, started 2026-09-14, hardware declared complete). Key differences: 4 threads / 4-stage pipeline vs our 2 / 2-stage; deadline-register timing with fractional ticks and timeouts vs our sticky tick; per-thread bit engine (CRC, NRZI/Manchester, stuffing) built; 512x16 SRAM in the flow and precheck-clean; LD/ST into imem; debug port; 15 firmware programs incl. USB LS; mutation testing, thread-isolation miter, static deadline checker. 31k cells at 54.7% util, 4-5 h hardening runs; ours 6.4k cells.
- Facts corrected from their research: 6x4 block = 1289.28 x 710.64 um = 916,214 um^2 (core 902,417), routing on Metal1-4 only; organisers confirmed (email, 2026-09-28) SRAM macros are allowed and a TT reference macro template is coming; 8x4 exists in the tools since 2026-09-21 but organisers say design to 6x4.
- Open decisions for Ahan: rename (two "Loom" entries); wait timeouts; 2 vs 4 threads; deadline-style timer; capture/replay feature as our differentiator; whether to team up.
- Process changes to adopt regardless: decision log, bug ledger, independent re-derivation of model or RTL from the spec, mutation testing.
- Handoff to Claude Code prepared: `CLAUDE.md` (read order, rules, commands, compact instructions), `docs/HANDOFF.md`, `docs/DECISIONS.md` (D-001 to D-016, four OPEN), `docs/BUGS.md` (10 rows), `docs/SETUP.md`, `docs/KICKOFF_PROMPT.md`, `.claude/agents/golden-model.md` and `rtl.md` (deny rules so neither can read the other's code), `scripts/setup_mac.sh`, `scripts/check_all.sh`, `.github/workflows/lint.yaml`.
- Bug 10: the FIFO data-integrity BMC had been passing vacuously (the `-DDATA_CHECK` line was lost from the sby file). Fixed; real BMC to depth 20 passes in ~90 s; check_all now verifies the define reached the model.
- Full check suite green at hand-off: 28 Python tests, 9 cocotb tests, lint, 3 formal groups.

## 2026-10-02, Claude Code session 1 (Keyer)

- Environment on the Mac (BUGS 11, docs/SETUP.md section 3): the venv had
  been created at `~/Claude/loom` and the repo moved, so every launcher
  failed with "bad interpreter"; macOS has no `timeout`; `formal/fifo_props.sv`
  had been deleted by commit 0b2d0af, so the FIFO proof had not run since.
  Rebuilt the venv on Homebrew Python 3.13, made the scripts detect a moved
  venv, restored the property file, untracked two generated files. Full check
  suite green on this machine (commit 37f9213).
- Decisions D-017 to D-021 taken by Ahan: name Keyer; NOW/DEADLINE timer with
  timeouts (proposal B); two threads with an NTHREADS parameter; capture and
  replay plus staying small as the differentiator, Hardcaml out; keep the core.
- Renamed Loom to Keyer everywhere in one commit (a9dd6e3): modules, files,
  tools, tests, docs, info.yaml, top module `tt_um_ahan17x_keyer`, ID byte
  'K'. History and the review of the sibling entry keep the old name.
- Wrote `docs/SEMANTICS.md` v0.2, the cycle-exact contract (da573d9); isa.md
  aligned (85 instructions, ISA v0.2). Reading the RTL against the spec found
  BUGS 12 (soft reset did not clear FIFOs) and 13 (PC/IMEM_ADDR not readable).
- D-018 implemented (f713984) by two restricted subagents working in parallel
  from SEMANTICS alone: golden-model (no `src/`) and rtl (no model). The ISA
  table, header, firmware (`WAITT` -> `WAITD 1`, timing unchanged; I2C
  stretch timeout with status 0xFF) and tests were written by the
  coordinating session. The subagents raised four spec questions
  (`docs/spec-questions.md`); all resolved into SEMANTICS (timer ticks while
  stopped; soft reset wins a same-cycle commit; T bit ignored elsewhere;
  NTHREADS > 2 is not part of the contract).
- First lockstep run: 9 of 11 passed, model and RTL in agreement everywhere,
  but both I2C tests failed functionally. Traced to BUGS 14: the host's
  byte counter saturates at 255, so IMEM_DATA stopped writing after word 127
  and the 136-word I2C firmware ran off into zeros. The lockstep comparison
  cannot see a wrong program load; the functional checks did. Fixed in the
  host (separate low/high phase bit); `test_imem_write_read` now loads and
  reads back all 256 words.
- Formal: core properties T1-T8 for the timer (a reached deadline completes
  the wait in the same slot, exact completion rule, NOW/DEADLINE move only as
  specified, timeout forms set C = !base, timed-out waits have no side
  effects) plus P3-P7; abc pdr in about 2 s. The rtl subagent also ran 19
  mutations (all caught) and a Yosys equivalence check between the two-thread
  core before and after parameterisation.
- Area (generic Yosys cells, not the CMOS5L library): core 397 -> 459 flops
  for the timer and timeouts; NTHREADS = 4 about 7,200 cells vs 4,580.
- End of step 3: 33 Python tests, 11 cocotb tests, lint, Icarus, three
  formal groups green.
- Step 4, independent re-derivation (D-012): the golden-model subagent
  rewrote `tools/keyersim.py` from SEMANTICS.md alone (first action on the
  path was a full overwrite; it never saw the old model or `src/`). 978
  lines against the previous 582, a dispatch table with one handler per
  encoding-table entry. All 33 Python tests passed on its first run, and the
  lockstep suite passed 11 of 11 with zero cycles of disagreement against
  the RTL, so there is no mismatch to log. Its five spec questions (Q5-Q9:
  level2 at reset, reserved pin indices 24-31, RUN write against a
  same-cycle START/STOP/HALT, FIFO occupancy without bypass, MISO/IRQ in the
  pad view) were resolved into SEMANTICS. Q6 exposed BUGS 15: the RTL
  aliased pin writes 26-31 onto uo[2..7]; reserved in the spec, fixed in the
  pin unit, and the random lockstep test now draws pin indices from 0-31.
- End of session: everything green on `bash scripts/check_all.sh` (33
  Python tests, 11 cocotb tests, lint, Icarus, three formal groups). Commits
  this session: 37f9213 (environment), a9dd6e3 (rename), da573d9
  (SEMANTICS), f713984 (D-018/D-019, BUGS 12-14), f03f726 (model re-derived,
  BUGS 15), plus this docs commit. Nothing pushed. Next session: design
  capture-and-replay (docs/HANDOFF.md task 1).

## 2026-10-02, Claude Code session 2 (GitHub, area, capture and replay, macro branch)

- GitHub: public repo `ahan17x/keyer` created and pushed; Actions on, Pages
  set to the workflow build. The `gds` trigger block got a `paths` filter
  (`src/**`, `info.yaml`, `macro/**`, the workflow file) plus
  `workflow_dispatch` and a per-branch concurrency group (D-022); the first
  hardening was dispatched by hand and superseded the push-triggered run,
  as designed. The template's `test` workflow fails on every passing run
  because its `! grep failure results.xml` matches cocotb 2's
  `failures="0"` (D-023, OPEN for Ahan: one-token fix in a template job).
  The project's own `check` workflow (renamed from `lint`) now runs the full
  `scripts/check_all.sh`, formal included, and passes on GitHub.
- Synthesis after D-018 (docs/AREA.md): 121,796 um^2 of logic with the macro
  black-boxed (6,948 cells, 1,253 flops); core alone 55,691 um^2 at two
  threads, 94,265 at four.
- Capture and replay (D-020, D-024; docs/CAPTURE.md, SEMANTICS section 14).
  Of three sizings only a 32-entry flop buffer (23.0% of the core) and the
  in-memory option (18.8%) fit the 25% limit; the in-memory one holds 120
  entries beside the I2C firmware and costs 203 flops. Entries are
  `{delta[11:0], pins[3:0]}` on a 4-pin group; the engines use the memory
  port only in a stopped thread's fetch slots, so the firmware under test
  keeps its timing. Model and RTL were written in parallel by the two
  restricted subagents from the spec; they raised twenty spec questions,
  all resolved into SEMANTICS (the departing-entry rule for queue and
  prefetch, the saturated-counter underrun the RTL side found by proof).
  First lockstep run: 13 of 14, the one failure a test bug (a DISARM sent
  over SPI outside the lockstep loop). Formal: ten properties by k-induction
  plus six covers; 14 mutations all caught. The demo `fw/capture_demo.s`
  records thread 0's I2C transaction and replays it on the same pins; the
  slave model sees two identical transactions with identical edge timing,
  in lockstep with the model. Whole design with the engines: 142,277 um^2,
  18.9% of the core with the macro.
- Branch `sram-macro` (D-025, committed locally, not merged): the 256 x 16
  macro vendored from the PDK, blackbox stub, config.json MACROS/PDN/Magic
  keys and the pdngen wrapper from the sibling entry with attribution; the
  macro's power columns sit at the same x as the sibling's 512 x 16 so the
  stripe grid carries over. The cocotb suite now runs against the vendored
  macro model and passes 14 of 14; check_all green on the branch.
- `test/Makefile` finds `cocotb-config` in the venv, so a plain
  `cd test && make` works (the `$(shell ...)` ran before the PATH export).
- First hardening run (37073185698, commit d979e82, flop memory, before
  capture): `gds` 3 h 00 min, `precheck` all nine checks pass, routing DRC,
  Magic DRC, LVS and antenna all 0, utilisation 66.9% (37,821 cells), hold
  clean. **Setup fails at the slow corner: -0.59 ns** (typical +7.09, fast
  +11.46); critical path instruction register -> opcode decode -> ALU ->
  register-file write (`regs[15]`), details in docs/AREA.md. `CLOCK_PERIOD`
  untouched; D-026 OPEN lists the options (recommended: harden the
  `sram-macro` branch first). The branch is therefore prepared and
  committed locally but not pushed or dispatched: step 5 was conditional on
  step 4 passing.
- `gl_test` failed in that run because the template's `test/Makefile` omits
  `sg13cmos5l_udp.v` (the cell models instantiate `ihp_mux2` and other
  primitives from it). Added, plus a gate-level mode for the suite: the
  lockstep tests (which read RTL internals) skip under `GATES=yes`, the
  host-interface tests run, and two new pads-only tests
  (`test_pads_uart_loopback`, `test_pads_capture_replay_demo`) drive the
  protocol models from the pads alone, in both RTL and gate-level runs.
  RTL: 16 of 16. Gate level, locally against the hardened netlist with the
  PDK cell models: see the next entry for the result.
- Gate-level simulation run locally against the hardened netlist of the
  first run (the unpowered `tt_submission` netlist, PDK cell models with
  `sg13cmos5l_udp.v`, `GATES=yes`), 2 min 13 s: `test_id_and_registers`,
  `test_pc_readback_and_soft_reset`, `test_imem_write_read` (256-word load),
  `test_fifo_roundtrip_and_status` and `test_pads_uart_loopback` pass on
  the netlist; the two capture tests fail there only because that netlist
  predates the capture logic; nine lockstep tests skip. Two more fixes were
  needed for the compile: `test/tb.v` connected `VPWR`/`VGND` under
  `GL_TEST`, but the IHP submission netlist has no power ports (now under
  `USE_POWER_PINS`); and the action's `! grep failure results.xml` matches
  cocotb 2's `failures="0"`, so `test/Makefile` now drops that attribute on
  a passing run (D-027, which also makes the template `test` workflow report
  correctly and closes D-023 without editing a template job).
- Session ends with D-026 OPEN (slow-corner setup, -0.59 ns): no clock or
  RTL change made; master pushed (its push starts a hardening run of the
  design with capture and replay); `sram-macro` kept local.

## 2026-10-03, Claude Code session 3 (macro hardening, one-hot decode, host driver, datasheet)

- D-026 resolved by Ahan (D-028): harden `sram-macro` now; Tiny Tapeout
  signs off timing at the typical corner only (`TIMING_VIOLATION_CORNERS`
  `*typ*`), so the slow-corner miss is tracked, not blocking. Branch pushed,
  `gds` dispatched on it (run 37169889955).
- The `check` workflow had failed on GitHub for the last master pushes: the
  runner's apt z3 4.8 could not finish the pin-unit induction after the
  replay port was added (killed after 4.5 minutes; one second with a current
  z3). The workflow now installs z3 from pip; `check` and `test` pass on the
  branch.
- `decode-onehot` (branch from `sram-macro`, rtl subagent in its own git
  worktree, commit 399a889, not pushed): four registered one-hot thread
  selects (register file, timers, PC/flags, pins/FIFO strobes), AND-OR reads,
  pre-decoded register write enables; no change to the cycle contract. Yosys
  equivalence with the `sram-macro` core: 776 of 776 points proven. New
  formal properties S1 (each copy one-hot and equal to the decode of `tid`)
  and D1; 71 asserts by PDR in 3 s. Full check suite green, also after
  merging the driver work in. Synthesis: 8,182 cells, 1,470 flops, 141,004
  um^2 (154 cells and 1,273 um^2 fewer, 7 flops more); the register-file
  path loses two logic levels and no longer starts at the thread decode.
  The subagent also noted two faults the existing core properties would
  miss but the equivalence check catches (a blocked timeout-form wait
  writing C; START/STOP hitting its own thread): properties to add.
- Host driver `tools/keyerhost.py`: one `KeyerHost` API over two transports
  that share the same `BitBangSPI` (demo board under MicroPython; cocotb
  testbench pads). Coroutines throughout, `run_sync()` on the board, a
  command line that runs on the board and is forwarded from a PC through
  mpremote, and `selftest_*` bodies that run unchanged on both. Tests: 9
  pytest cases against a pin-level fake chip, 4 cocotb tests through the SPI
  pads (self-tests alone and under the lockstep harness, UART loopback with
  more data than a FIFO holds, the datasheet's capture-and-replay example).
  The board transport has not run on hardware. Two things found on the way:
  two files both named `test_keyerhost.py` made cocotb import the pytest one
  (renamed the cocotb module `test_host.py`), and MISO is X for a cycle in
  simulation after a read that empties a never-written FIFO (the pad
  sampler now reads X as 0; the transport looks at the MISO bit only).
- `docs/info.md` rewritten as the Keyer datasheet: deadline timer, timeout
  forms, capture and replay, firmware table, and a "How to test" section
  built on the driver. Its capture example had a wrong wait (thread 1 halts
  twice); fixed, and the example now runs as a test.
- `scripts/gds_report.py` added: summarises a `gds` run from its artifacts
  (jobs, cells, utilisation, slack per corner, routing, sign-off counts,
  precheck table, worst violators); checked against the first run's
  hand-logged numbers.
- Hardening results (docs/AREA.md has the tables and paths):
  - `sram-macro` (37169889955): all four jobs green. 13,203 cells plus the
    macro, 24.7% utilisation, routing 49 min. Setup +11.20 / **+6.40** /
    -1.94 ns (fast / typical / slow), hold clean, LVS and antenna 0,
    precheck 9/9, `gl_test` passing on the netlist with the macro model.
    The waivers hold up: every Magic DRC box is inside the macro; the ten
    overlaps are the four power stripes over the supply-split band; the PDN
    verifier found every stripe inside same-net columns. The slow corner
    got worse than with flops because the macro's access time is 5.4 ns at
    that corner against 0.6 ns for a flop.
  - Rule of D-028 applied: typical slack at least +5 ns and all sign-off
    checks pass, so `sram-macro` was merged into master (D-029).
  - `decode-onehot` (37176010222), dispatched because the slow corner still
    failed: setup +11.85 / **+7.41** / **-0.13** ns, one violating endpoint
    left (`deadline[0][15]`, the WAITD update); 13,317 cells, routing
    49 min, `gl_test` passing. Left for Ahan to merge.
  - Master before the merge, flops with capture (37169341232): 70.0%
    utilisation, +10.84 / +5.96 / -2.36 ns, `gl_test` passing (the first
    green gate-level run); its precheck was superseded by the merge push.
- End of session 3: `decode-onehot` run finished with all four jobs green
  (precheck 9/9). Master is 8dab03a (the merge of `sram-macro`) plus this
  docs commit; on GitHub its `check`, `test` and `docs` workflows pass and
  its own `gds` run (37181323699) is in progress. Locally the full check
  suite is green on master: 52 Python tests, 20 cocotb tests, lint, Icarus,
  four formal groups. Open for Ahan: merging `decode-onehot`.

## 2026-10-04, Claude Code session 4 (merge of decode-onehot, FPGA build, mutation tool, more protocols)

- D-030 (Ahan): `decode-onehot` merged into master and pushed. Master runs
  logged in docs/AREA.md: 37181323699 (the `sram-macro` merge, equal to the
  branch run) and 37228068179 (this merge: +11.85 / +7.41 / -0.13 ns, one
  slow-corner endpoint, all four jobs green, precheck 9/9).
- `fpga/alhambra2/`: board wrapper, pin file, `build.sh` (Yosys, nextpnr-ice40,
  icepack), `sim.sh` (the pads-only cocotb tests on the post-synthesis
  netlist, 10 of 10). 3,557 of 7,680 logic cells, 5 block RAMs (program
  memory and the four FIFOs), 40.8 MHz against 12 MHz. Not run on the board.
- `tools/mutate.py`, first version, with `tools/test_mutate.py`. BUGS 16-18.
- Checkpoint at 20:15 after the session hit its usage limit with seven
  subagents running; six of them were cut off. State of their work:
  - Committed, passing on the model and in lockstep: `jtag_master` (67
    words), `ws2812` (33 words), `ps2_host` (79 words). The WS2812 and PS/2
    agents were cut off before reporting, so their bug lists were not
    delivered; the JTAG agent's is in BUGS.
  - **Not committed, in the working tree:** `i2c_slave` (firmware 86 words,
    model, 35 model tests passing, but both lockstep tests fail an
    assertion: unfinished); `spi_slave` (firmware 54 words and model, no
    tests); `swd` (firmware 116 words only, no model, no tests).
  - **Not committed, in the worktree `.claude/worktrees/agent-abc7f6433b0067f3a`
    (branch `waitd-csa`, no commits yet):** the carry-save `WAITD` change in
    `src/keyer_core.v`, `formal/equiv_core.sh`, the two formal properties,
    and edits to `formal/run_core_pdr.sh` and `scripts/check_all.sh`. Its
    last step was making `run_core_pdr.sh` fail on a counterexample;
    nothing in it has been verified by the coordinating session.
  - The first mutation campaign was killed about an hour in, after a
    simulator process had been killed by hand; its partial results were
    discarded. Treated as not run.
- After the checkpoint (same day, evening):
  - `waitd-csa`: the rtl subagent's uncommitted work was checked by the
    coordinating session (equivalence 533 of 533 against master, a seeded
    off-by-one caught; T9 and P8 each fail on their seeded fault; lint;
    full suite) and committed as faaeee1, pushed; `gds` run 37247680638: setup +12.33 / +8.12 / +0.76 ns, no violation at any corner, all four jobs green.
    It also made the check scripts fail on a failed proof (BUGS 19).
  - The three unfinished protocol sets were finished by hand: I2C slave (a
    stale assertion in its lockstep test), SPI slave (tests written; a late
    MISO release fixed, BUGS 24, 25), SWD (model and tests written; three
    firmware faults found by the model and fixed, BUGS 21 to 23). All six
    are in the cocotb suite.
  - `tools/mutate.py` reworked to D-031 (JSONL with `--resume`, verdicts
    from `results.xml`, fastest check first, `--sample`, `--shard`,
    timeout) and `.github/workflows/mutation.yaml` added. A 150-mutant
    sample (seed 1, four workers, 35 minutes): 128 killed at first; the 22
    others became 13 kills (nine through seven new tests in
    `test/test_corners.py`) and 9 equivalents (4 by Yosys, 5 documented).
    One survivor exposed a silent spot in the spec (MISO idle level,
    D-033 OPEN).
  - D-032: the behavioural memory holds its read data in a write cycle
    (rtl subagent, branch `imem-bram`, merged): one block RAM and one LUT
    instead of 42 flops and 29 LUTs around it. FPGA build now 3,501 logic
    cells, 45.5 MHz; post-synthesis simulation 10 of 10.
  - `docs/VERIFICATION.md` written; datasheet, README and HANDOFF updated.
  - End of session: `bash scripts/check_all.sh` green on master (278
    pytest, 39 cocotb, lint, Icarus, four formal groups). The full
    mutation campaign has not run (workflow, by hand). Open for Ahan:
    merging `waitd-csa`, D-033.

## 2026-10-04, Claude Code session 5 (merge of waitd-csa, mutation campaign, serializer, stretch firmware)

- Ahan's decisions applied: D-034 (`waitd-csa` merged into master; full
  check suite green on the merged tree), D-033 resolved (SEMANTICS 10.1
  states that MISO is 0 while CS_n is high; the test stays), D-035 (no
  hardware bring-up; README, VERIFICATION and the FPGA README say the FPGA
  build is a synthesis and post-synthesis-simulation result only; the task
  is gone from HANDOFF).
- Master run 37252116397 (commit 1c6def3, the one-hot master with D-032's
  behavioural-memory change) finished green and is logged in docs/AREA.md:
  identical to 37228068179 (+11.85 / +7.41 / -0.13 ns, 24.7%). The merge
  was pushed only after it finished (a newer master push cancels a running
  one); that push started run 37260270799 and the `mutation` workflow was
  started on the merged master (run 37260274984).
- Master run 37260270799 (the `waitd-csa` merge, commit a56aae4) finished
  green and is logged in docs/AREA.md: +12.33 / +8.12 / +0.76 ns, no
  violation at any corner, 24.8%, precheck 9/9, gl_test passing; equal to
  the branch run.

- Serializer RTL (rtl subagent, branch of `serializer`, written from
  SEMANTICS 0.4 section 15 without opening the golden model):
  `src/keyer_ser.v` (all 15.1 registers by name and width, every
  "don't care" value as specified), decode / blocking / timeout forms /
  write data / Z and C in `src/keyer_core.v`, a third write port in
  `src/keyer_pins.v` (after replay, before PINMODE, push-pull pins of the
  pair only), instance `u_ser` in the top; file lists updated (info.yaml,
  test/Makefile, check_all.sh, synth, FPGA; `tools/mutate.py` still lacks
  keyer_ser.v: tools/ was out of bounds for this task).
  Verified: Verilator -Wall lint and Icarus compile (both check_all lines,
  and the core alone with NTHREADS = 4); formal pins (open-drain
  invariant with the serializer port free, plus property 6), fifo, core
  PDR (T9 extended to the serializer strobes), capture: all pass; new
  directed bench `test/ser_unit/run.sh` (8 phases: NRZI and Manchester
  transmit and receive, CRC-16/CRC-32 catalog check values, CRC-5 token,
  stuffing, overrun, stuffing error, frame not on a byte boundary, owner
  thread, open-drain pin in the pair, SERCFG mid-frame, blocking and
  timeout forms) passes, and 19 seeded RTL mutations each make it fail.
  Area (Yosys, typ liberty, macro black-boxed): 8,155 -> 9,489 cells,
  1,470 -> 1,598 flops, 141,595 -> 157,841 um^2; the engine alone 1,080
  cells, 128 flops, 15,253 um^2. Not run: the cocotb suite and pytest (the
  model does not implement the new instructions yet). Spec questions
  Q21-Q25 in docs/spec-questions.md. `formal/equiv_core.sh` against
  master no longer applies (the core gains ports on purpose): run
  check_all with EQUIV_REF=none on this branch.
- **Mutation campaign** (run 37260274984, started with `gh`, 16 shards, on
  the merged master before the serializer): 1,542 mutants, 1,365 killed,
  42 equivalent by Yosys, 0 errors, 135 not killed. Processed by two
  agents, one per half, each re-running only its mutants locally: 80
  killed by 19 new tests (`test/test_mut_host.py`, `test/test_mut_core.py`),
  41 new equivalence rows, 5 rows already documented, 9 unresolved because
  SEMANTICS is silent (D-038 OPEN). Score 1,445 of 1,454 non-equivalent,
  99.4%. No RTL or model bug. docs/VERIFICATION.md section 8 has the
  tables; rows in docs/mutation_full.jsonl.
- **Serializer** (D-036): docs/SERIALIZER.md and SEMANTICS section 15
  written first (shared engine, half duplex, symbol period from the owner's
  timer, 48 MHz for USB low speed and 40 MHz for 10BASE-T, ISA version 3
  with ten instructions in XFER sub-opcode 15 and `SERI`/`SERIC`). The
  golden-model agent and the rtl agent then worked from SEMANTICS alone in
  separate worktrees. First lockstep run of nine new tests: no mismatch on
  any of the 33 engine registers, three random seeds included; the four
  failures were in the test stimulus (BUGS 31, 32). The agents' spec
  questions (Q21, Q22, R21 to R25) were settled by quoting or clarifying
  SEMANTICS 15; none needed a change of behaviour on either side.
  Formal (`formal/ser.sby`, a third agent): stuffing and CRC proved
  unbounded, round trip bounded; it found the J precondition now stated in
  15.3 (BUGS 41). Yosys estimate for the engine 15,253 um^2; layout
  20,113 um^2.
- **Stretch firmware**: `fw/usb_ls_device.s` (253 words; enumerates against
  `tools/protomodels_usb_host.py`; 56 model tests, 2 lockstep) and
  `fw/eth_10bt_tx.s` (88 words; `tools/protomodels_eth_10bt.py`; 28 model
  tests, 2 lockstep). BUGS 33 to 40.
- **Hardening**: branch run 37266431182: +12.53 / +8.41 / +1.37 ns, no
  violation at any corner, 27.0%, precheck 9/9, gl_test passing. Merged
  into master as D-037.
- The `check` workflow failed on the branch although the suite passed
  locally: sby's abc engine against the runner's older system Yosys (BUGS
  44): fixed by `--yosys yowasp-yosys` and by `formal/run_ser.sh`, which
  runs the two PDR tasks with abc directly.
- End of session: `bash scripts/check_all.sh` green on the merged master
  (406 pytest, 71 cocotb, lint, Icarus, the serializer unit bench, core
  equivalence 547 of 547, five formal groups). Pushed. Open for Ahan:
  D-038.


## 2026-10-05, Claude Code session 6 (D-038, D-039, slew, model vectors, mutation campaign, timing check, D-040)

- **D-038 resolved** (Ahan): SEMANTICS 0.5 section 10 (MISO is 0 except
  while a read data byte is shifted out; CS_n high from two cycles before
  `rst_n` rises; a fourth PINS byte of 0; IMEM_DATA while a thread runs
  unspecified), datasheet and isa.md. Tests:
  `test_miso_is_low_except_while_read_data_is_shifted_out`, the PINS read
  to eight bytes, `test_host_reset_through_the_driver`.
  `tools/keyerhost.py` parks the SPI pins around every reset in both
  transports, refuses a reset inside a transaction and a transaction under
  reset (two pytest cases, one with a fake MicroPython board). The ten
  mutants concerned, run again: five killed, five equivalent;
  `host-c6659575` is not a kill under the new rule and keeps its row with
  the reason rewritten. The lockstep harness's instruction-word comparison
  is fixed (BUGS 45) and `LockstepW` is gone. BUGS 48, 49.
- **D-039** (Ahan; cycle-exact form by Claude): `rx_drop`, status bit 10;
  a `SERCFG` that aborts a frame writes the idle state of the pair it
  leaves (NRZI: released with J in the output registers; Manchester: both
  low); a receive is abandoned when the transmitter starts. Model and RTL
  by the two subagents from SEMANTICS alone, in separate worktrees; the
  first lockstep run after merging had no mismatch. 27 model tests, five
  new phases in the unit bench, the stuffing proof without its J
  precondition plus properties S4 (every frame starts from idle), S5 (the
  abort) and later S6 (`rx_drop`). New scenario `drop_then_abort` on the
  model and in lockstep. Neither agent had a spec question; two sentences
  of 15.2 and 15.3 were clarified on the model agent's remarks.
- **Step 1.** Master run 37286790227 logged: success, equal to branch run
  37266431182. The 13 max-slew entries are 13 pins on two nets at the slow
  corner (the `SERCFG` strobe, inbox 1's pointer comparison): real
  violations of the library limit that the flow only reports. Fixed by
  `DESIGN_REPAIR_MAX_SLEW_PCT` 50 (D-041; not by RTL, the entry says why).
- **Step 2.** `tools/test_protomodels.py`, 10 cases: USB CRC-5 and CRC-16
  white-paper examples and 8.3.5 residuals, CRC-32 check value, the
  fpga4fun UDP frame with FCS B3 31 88 1B, hand-built SETUP and DATA0
  packets as J/K strings, the two models' decoders on them. The models
  agreed with every vector. Two vectors I first wrote from memory were
  wrong (a fourth CRC-5 example, the frame's FCS); both were caught by an
  independent computation before any test was written, and the frame was
  then checked against the published page.
- **Step 4.** `keyerasm.py --check-timing` (`tools/keytiming.py`, 24
  pytest cases): 38 `WAITD` sites in the twelve programs, none late, none
  unbounded; three behind a blocking instruction, each with a
  `; timing:` waiver in the source. Its count for the USB response path
  (15 slots of 48) equals the one derived by hand in the firmware header.
- **Step 5.** D-040 (OPEN) on 512 words, recommendation no: the 512 x 16
  macro adds 1.26 ns clock-to-output at the slow corner on the path all
  twelve worst endpoints share.
- **Hardening, branch `d039`**, run 37339746749: +12.39 / +8.25 / +0.99 ns,
  no violation at any corner, 27.1%, 0 max-slew (D-041 confirmed), one
  max-cap entry on the macro's `A_DOUT[7]` (68.4 fF against 64), precheck
  9/9, gl_test passing. Merged into master by the rule of step 6.
- **Step 3.** Mutation campaign 37339747331 on the same commit: 2,118
  mutants, 2,014 killed, 95 equivalent, 7 not killed, 2 errors. Processed:
  the 7 killed (pin 8 boundary: three lines in an existing test; `rx_drop`:
  one new lockstep test and formal property S6), the 2 errors proved
  equivalent by Yosys locally. 2,021 of 2,021 non-equivalent.
- The `check` workflow failed twice on the branch with the suite green
  locally: `yowasp-yosys` crashing in a model build when sby ran the
  serializer tasks side by side (BUGS 50); `run_ser.sh` now runs one task
  at a time and retries a task that ends without a verdict.
- GitHub refused artifact downloads for a while ("Egress is over the
  account limit", five of fourteen shards); they went through half an hour
  later. `scripts/gds_report.py` pulls about 300 MB per run: two runs were
  logged this session.
- End of session: `bash scripts/check_all.sh` green on master (473 pytest,
  75 cocotb, lint, the unit bench, five formal groups). Pushed.
- After the merge the master `gds` and `docs` runs (37363511492,
  37363511559) were cancelled by GitHub: no hosted runner took the jobs.
  Both re-run; not logged yet (HANDOFF, next task 1).

## 2026-10-06 (session 7)

- Ahan's answers: D-040 closed as no (256 words stay); D-043
  `DESIGN_REPAIR_MAX_CAP_PCT` 30 on branch `d043` (hardening run started;
  merged or reverted by the rule in the entry). Housekeeping: the eleven
  subagent worktrees under `.claude/worktrees/` and their branches, plus
  `d039` and `waitd-csa`, deleted locally and on GitHub (all were merged;
  `git branch --no-merged master` was empty); `.gitattributes` marks `.v`
  and `.vh` as Verilog and `macro/` as vendored for GitHub's language
  statistics; the attribution of the block facts and the macro recipe
  taken from thomasgilbert481/tt_um_loom now lives in D-025, D-040 and the
  head of docs/AREA.md, and `docs/review-of-tt_um_loom.md` is deleted with
  every link to it.
- **Step 1.** Master run 37363511492 (71d8a6d) logged: success, equal to
  branch run 37339746749 in every number (15,085 cells, 27.1%, +12.39 /
  +8.25 / +0.99 ns, 0 max-slew, 1 max-cap, precheck 9/9, gl_test passing).
  The `check` and `docs` runs of the last commit of session 6 had also been
  dropped by GitHub for want of a runner; both were started again (`docs`
  green; `check` noted below).
- **Step 3** (subagent, Opus, in the main tree): `keyerhost.py capture read |
  listing | decode` (UART, SPI, I2C, USB low speed, 10BASE-T Manchester)
  on the board, from a PC (listing and decode run on the PC from the
  forwarded `capture read`, or from a saved file) and in the simulation,
  which calls the same `command()`. The I2C slave model is a slave, not a
  decoder (on a read it substitutes its own memory for the wire), so a
  passive `I2cDecoder` joined `tools/protomodels.py`. Two pads-only cocotb
  tests capture the I2C master's pointer write, repeated START and
  one-byte read (102 entries; a two-byte read would need 116 to 128, more
  than the 117 words above the 139-word firmware) and eight UART bytes,
  and check the decodes against what the firmware was told to send and
  the entry deltas against the pad edges. `load FILE.s -D NAME=VALUE`.
  Found on the way: the board entry point reset the chip on every command
  (BUGS 51). 484 pytest, 77 cocotb, `check_all.sh` green.
- **Step 4.** `docs/SUBMISSION.md` (the form text and the datasheet's long
  form, with the numbers of run 37363511492 and the present suite).
  info.md's "How to test" now needs only the demo board and the driver:
  self-test; UART through the RP2350's own UART1 (`ui[3]` is GP20, UART1
  TX; `uo[4]` is GP37, UART1 RX; the firmware is loaded with `-D TX=20 -D
  BAUD_DIV=434`); a capture and decode of the chip's own UART transmitter
  (thread 0 alone, so the engine has the memory port); then the I2C
  capture, which needs pull-ups and an EEPROM, with the simulation's real
  output; "External hardware" says none for the first three. Stale facts
  fixed on the way: 98 instructions (not 86), ISA version 3 in the
  self-test's expected line, `uart.s` is 37 words (VERIFICATION's table
  had the sizes of three programs in the wrong rows).
- **Step 6.** Branch `d043` (only `DESIGN_REPAIR_MAX_CAP_PCT` 30) hardened as
  run 37534398328: 0 max-cap at all corners (1 before), +12.43 / +8.24 /
  +1.09 ns, 27.2%, 0 max-slew, precheck 9/9, gl_test passing: merged
  (D-044). The sign-off checks of the design now report nothing at all.
- **Step 2.** `tools/mutate.py prove-equivalents`: the reset-sequence
  miter (two copies of the chip, the memory everted out of each so its
  read data is a shared free input, pads and memory port asserted equal
  from the release of reset on under the host-timing assumptions of
  SEMANTICS 10.1, all-zero power-up, abc `scorr` then `pdr`), 1,200 s per
  mutant. Of the 50 reason-only rows: 20 proved (10 to 25 s each; now
  `equivalent` in docs/mutation_full.jsonl with the proof in the note), 23
  without a verdict in the time (reason only), 7 inside the macro (reason
  only), 0 counterexamples. `mutate_equivalents.md` has a Proof column;
  `report` prints the split (27 module level, 20 top level, 20 miter, 30
  reason only); controls in `test_mutate.py`. Four wrong turns on the
  way, each caught by a control that should have been trivial: Yosys's
  `miter` pass folds undriven wires to x and deleted the datapath (a
  hand-written wrapper instead); escaped dotted port names in the wrapper
  were silently dropped, so both copies ran on an undriven instruction
  word (`expose -evert -sep _` on the kept memory instance gives plain
  names); `opt_merge` cannot merge the two copies' state (feedback), so a
  structural merge never collapses them (abc's `scorr` does); and `pdr`
  reports UNDECIDED on a network `scorr` has reduced to constants
  (`iprove` settles it).
- End of session: `bash scripts/check_all.sh` green on master (485 pytest,
  77 cocotb, lint, the unit bench, five formal groups). Pushed. The merge
  of `d043` started master `gds` run 37549369058; not logged yet (HANDOFF).

## 2026-11-12 (session 8: external-facts audit, master run logged, timing check at the smallest dividers, proof variants)

- **Step 1.** Master run 37549369058 (501d9d5, the merge of `d043`) logged
  in AREA.md: success, equal to branch run 37534398328 in every number
  (15,109 cells, 27.2%, +12.43 / +8.24 / +1.09 ns, 0 max-slew, 0 max-cap,
  139 max-fanout, wire length 617,009 um, precheck 9/9, gl_test passing).
- **Audit of external facts: `docs/FACTS.md`.** 87 rows in eight tables
  (USB low speed 24, 10BASE-T 14, UART/SPI/I2C 8, other protocols 8, IHP 9,
  Tiny Tapeout 11, the competition 9, GitHub Actions 4; one of them, P6,
  only records that a model parameter is not an external fact), each with
  where it is used, the source, the source's words and a status. Fetched
  that day: the USB 2.0 specification and the USB-IF CRC paper (PDF text
  extracted with pypdf in a scratch venv), the CRC catalogue, fpga4fun's
  10BASE-T pages, the UNH-IOL MAU test suite, the IEEE EtherType registry,
  pid.codes, NXP UM10204, the WS2812B datasheet, ARM IHI 0031G, the RP2350
  datasheet, the Tiny Tapeout SDK, template, support tools and gds action,
  the IHP PDK's CMOS5L liberty, GitHub's limits page and the Jane Street
  post. Not reachable: IEEE 802.3 (Xplore needs an account), IEEE 1149.1,
  a PS/2 primary source, smbus.org. Result: 63 verified, 3 computed, 20
  unverified (each marked in the file that uses it), P6 not a fact.
  What came out wrong or changed:
  - `fw/usb_ls_device.s` said the host has 6.5 bit times to answer a
    device; USB 2.0 7.1.18.1 gives it 7.5 (6.5 is the device's limit with a
    detachable cable). A comment only: the firmware passes with every host
    handshake at 7.5 (and at 8; it fails from 9). New test, BUGS 52.
  - **A hub may not shorten a low-speed SYNC** (7.1.10's allowance is the
    high-speed sentence; 7.1.7.4.1 limits a hub to 5 ns on the first bit;
    11.7.2.2 keeps the first edge). So the receiver's eight-bit SYNC rule
    is not a spec bug and nothing under `src/` changed: no hardening run
    was needed this session.
  - The USB host model's 6.5-bit response limit and 25 ns jitter limit are
    stricter than what USB asks of a low-speed device (7.5, 95 ns): kept as
    margin and labelled.
  - PLAN.md's first tile estimate (720,000 um^2) marked superseded (BUGS 53).
  - **The competition post changed on 2026-11-09**: the maximum is now 8x4
    tiles ("Set the tile size in info.yaml to 8x4"), and the template's
    `main` branch targets CMOS5L with `tt-gds-action@ttihp27a` (LibreLane
    3.1.0.dev4, a tenth precheck). Both are open decisions for Ahan (D-045,
    D-046); nothing was changed for them. The post also asks entrants to
    describe their use of AI tools: SUBMISSION.md section 5 is a draft
    (BUGS 54).
  - Confirmed on the way: the demo board's pin claim of info.md (GP20 is
    UART1 TX and `ui[3]`, GP37 is UART1 RX and `uo[4]`) holds on the SDK's
    `GPIOMapTTDBv3` and the RP2350 datasheet's function table; D-028's
    `TIMING_VIOLATION_CORNERS` `*typ*` is in the run's `resolved.json`; run
    artifacts expire after 90 days (the October runs on 2027-01-04).
  CLAUDE.md has the rule: no external fact without a FACTS row from a
  fetched source.
- **Step 4 (`--check-timing` at the smallest dividers).** Ten
  program/divider pairs (UART 12, SPI 10 and 12, I2C 30, JTAG 18, SWD 12,
  PS/2 tick 2500, WS2812 6/10/26, USB 16, Ethernet at 20 MHz), now a
  parametrised test. One finding: at `SPI_HALF` 10 and 11 the SPI master's
  wait before CS_n rises is one slot late on every frame, and the check
  exited 0 because a waiver written for the blocking `PUSH` also waived
  LATE. Harmless there (CS_n rises 12 cycles after SCK fell), but the
  masking was not: `keytiming.py` now waives LATE only for a reason that
  says "late", and a setting below a program's minimum is reported even
  under another waiver (`ws2812.s` control). BUGS 55.
- **Step 2 (the 23 unsettled equivalence proofs).** `prove-equivalents
  --engine` runs abc variants on the reset-sequence miter (dprove, `scorr
  -F 2`, retiming, interpolation), with controls. Why the 23 are hard, from
  the kept models: when one register differs, signal correspondence merges
  almost nothing (2,935 to 3,028 latches left of 3,107; it is all or
  nothing, the 20 proved rows are the ones it merges completely), and PDR
  then has to rediscover the equality of 1,500 register pairs. Also tried
  by hand on three rows: the miter strengthened with "every register pair
  but the mutated one is equal" (bounded check clean to 91 frames, PDR
  still without a verdict in 150 to 240 s, its frames growing by hundreds
  of clauses: the invariants count SCK edges). The campaign on all 23 (the
  variants at 240 s each, then PDR at 3,600 s on what is left) is logged
  below.

- **The campaign on the 23, and what came of it.** Variants at 240 s:
  two counterexamples, 21 unknown; PDR at 3,600 s: unknown on the 18 rows
  it reached before the session was paused (Ahan turned the laptop off; the
  stage was stopped cleanly, logs in `test/sim_build/session8/`). Both
  counterexamples replayed on the unreduced miter (own AIGER simulator) and
  on the RTL under Icarus (`tools/miter_cex.py`, new, with a test):
  - `host-37c45961` was a real fault: an IMEM_DATA pair lost its high byte
    when CS_n rose one cycle after the last SCK edge, a timing SEMANTICS did
    not forbid (BUGS 56). D-047 (Ahan: both): SEMANTICS 0.5.1 requires SCK
    low when CS_n rises (datasheet and miter follow), and the RTL takes the
    high byte from `wdata_q` (one line by the `rtl` subagent, cycle argument
    checked against the code; new directed test fails on the old RTL with
    `01 00` for `0xFF01`). Hardened on `d047a` (old flow, 43237692551):
    +11.85 / +8.83 / +1.93 ns, 27.2%, precheck 9/9, gl_test pass, one
    max-cap entry on the macro's `A_DOUT[8]` (66.4 against 64 fF); merged
    (D-052).
  - `host-07c66559` is a read while a thread runs, which SEMANTICS 10.4
    leaves unspecified: the miter does not know 10.4's rule (BUGS 58). The
    tool no longer calls a counterexample "not equivalent".
  - BUGS 60: when signal correspondence merges every register the verdict
    comes from a combinational check, which reran plain `scorr` after an
    engine had used `scorr -F 2`, so proofs became "unknown". Fixed; a
    re-run of the 21 with `scorr -F 2` proved five more. Split now 27
    module, 20 top, 26 miter, 24 written reason (16 without any verdict,
    no counterexample). The seven rows the D-047 merge could touch are
    proved again on the merged RTL.
- **BUGS 59: master's `check` had been red since 2026-10-07.** The miter
  script used `flatten -noscopeinfo` (Yosys 0.39 on; the runner's Ubuntu
  Yosys is 0.33, from the CHANGELOG fetched). Fixed and green on the runner
  (43227914614). CLAUDE.md now makes the master workflows the first thing
  every session checks. BUGS 61: the D-047 test made 78 cocotb tests and
  `check_all.sh` still required 77.
- **D-046 to D-051, the new flow.** Ahan: follow the template to
  `tt-gds-action@ttihp27a` on `flow-ttihp27a`. Four runs on the new flow,
  all missing the slow corner: default -1.61 ns (43211201559), `AREA 0`
  -2.52 (43227914573, D-048, worse), the same plus the D-047 line -0.59
  (43232242925, a noise sample, D-049 addendum), `PNR_CORNERS` on all
  corners -1.56 (43241587919, D-049). Cell libraries, LEF, extraction rules
  and SDC are byte-identical between the old and new PDK commits and
  LibreLane versions (fetched and compared); the new tools place
  differently, nothing repairs setup after routing, and the slow corner
  moves by about 2 ns with placement alone. D-051 is open for Ahan with his
  fallback (46.4 MHz at the slow corner next to 50 MHz at sign-off) and the
  lead for a later run. D-050: Tiny Tapeout documents LibreLane 3.1.0.dev4
  for SG13CMOS5L; no source says the old flow is refused or accepted.
  Master stays on the old flow; `flow-ttihp27a` is unmerged.
- Icarus is 13 here (CLAUDE.md said 12; corrected).
- **End of session.** `bash scripts/check_all.sh` on master after the
  D-047 merge: all checks passed (504 pytest cases, cocotb 78 of 78, the
  serializer unit bench, lint, compile, every formal task). Counts
  refreshed in HANDOFF, SUBMISSION and VERIFICATION (SUBMISSION's numbers
  now from run 43237692551). Branches: `d047` deleted, `d047a` merged,
  `flow-ttihp27a` kept unmerged for D-051. The push starts master's
  `check` (green again after BUGS 59) and a `gds` run to log next session.

## 2026-12-11 (session 9: the 8x4 move, the new flow's power grid, the freeze)

In progress; the entry is completed at the end of the session.

- Master workflows green (check, test, docs, gds of 9402783); session 8's
  gds run 43262602547 was already in AREA.
- The post fetched again (FACTS section 7 rewritten; C10 to C13 new; the
  entrant submits the repository link, Jane Street tapes out about four
  designs). README links every item of "What do I submit?" from its first
  screen; SUBMISSION section 5 has Ahan's paragraph.
- Four 8x4 branches (D-045, D-053, D-051). `t84-new`, `t84-grt` and
  `t84-margin` all failed in `OpenROAD.GeneratePDN` (PSM-0069): the
  `ttihp27a` tag had moved on 2026-12-08 to LibreLane 3.1.0rc1 (FACTS T18),
  whose OpenROAD reports our stripes over the macro's VDD!/VDDARRAY! OBS as
  shorts, and our `pdn_cfg.tcl` ran that check fatally (FACTS T20).
- D-055 power-grid attempts on `t84-pdn` (from `t84-margin`, margins kept),
  one change each:
  1. (48848559233) Drop our own fatal `check_power_grid` and set
     `ERROR_ON_PDN_VIOLATIONS` false, as Tiny Tapeout's SRAM example does
     (LibreLane already runs the check non-fatally; LVS decides). Result:
     the power grid passed (VPWR warnings only, VGND connected); the run
     then failed in `OpenROAD.STAMidPNR` with STA-0103.
  2. (48849707575) Drop `PNR_CORNERS`: under rc1 the resizer and CTS steps
     already use all `STA_CORNERS`, and `STAMidPNR` handles one corner
     only (FACTS T22).
     Result: placement, CTS, routing, RCX and the post-route STA ran; the
     flow then stopped in `OpenROAD.IRDropReport` on the same PSM-0069.
     PSM's report lists only the four Metal4 "Shorts" against the macro's
     OBS, nothing unconnected; the macro GDS has no Metal4 at the crossings
     (0 polygons, 16 in the VDD! column below as the control; `gdstk`
     installed in `.venv` for this).
  3. (48870999697) `RUN_IRDROP_REPORT` false: the step has no non-fatal
     mode in rc1; LVS and the precheck stay as the checks of real metal.
     Cancelled by attempt 4's push.
  4. (48881681070) Ahan's condition 2: the PSM check fatal again in
     `pdn_cfg.tcl`, waiving exactly the four known VPWR shorts (type,
     sources, layer, box) and nothing else; `RUN_IRDROP_REPORT` stays
     false. `scripts/pdn_waiver_test/run.tcl`: nine cases, 0 wrong (two of
     my altered reports were at first not altered: `sed '0,/re/'` is GNU
     only; caught because those two cases failed). Result: all four jobs
     green; the waiver logged the four boxes, VGND passed.
- Ahan's three conditions, checked on 48881681070: routing DRC 0, Magic
  DRC the same 29,294 markers as `t84-old` box by box (inside the macro),
  KLayout DRC clean in the precheck, LVS 0; the stricter check is new in
  OpenROAD v26.4.post5 (`ir_short.cpp`, `getMasterObstructions`), absent
  at dev4's dcf36133 (FACTS S32, T23); the resizer and CTS logs define and
  load all three corners, slow included.
- Merge rule (D-051): `t84-pdn` met every term (setup +13.55 / +10.01 /
  +3.98 ns, 21.3%, precheck 10/10, `gl_test` pass). Merged as 582263d;
  D-054 not needed. D-055 written (the waiver, LibreLane's `pdn.tcl` as
  precedent, BUGS 55's rule); BUGS 62 to 64; ten branches deleted locally
  and on GitHub (tips: `t84-old` 9122eea, `t84-new` 57558ab, `t84-grt`
  16a8240, `t84-margin` cb3d05b, `t84-pdn` 81fb6ab, `flow-ttihp27a`
  afc9aef, `d047a` d807a63, `decode-onehot` 23eb0dc, `serializer` e54ea52,
  `sram-macro` 2fc8c9b).
- Freeze campaign: 2,118 mutants, 2,021 killed, 97 equivalent, 0
  survivors, 0 errors, every status as in session 8; the miter's new
  counterexample for `host-38125bb3` replayed: a read SEMANTICS 10.4
  leaves unspecified (VERIFICATION).
- 6x4 figures replaced from the merged run (CLAUDE.md, README, PLAN,
  AREA, SUBMISSION).
- `rtl-freeze` tagged on 6e2837f (master after the merge; differs from
  582263d in docs only), after `check` 48895753701, `test` 48895753715 and
  `docs` 48895753688 passed on it. Master `gds` 48895754185 was still
  running at the tag.
- Master `gds` 48895754185 (6e2837f): all four jobs green, every figure
  equal to 48881681070 (AREA). check, test and docs green on 39de54e.
  Session 9 ends green.

## 2026-12-11 (sigrok: verification layer 10, on branch worktree-agent-afb513d964cd7a2d2)

- sigrok-cli 0.7.2 installed with Homebrew (libsigrokdecode 0.5.3). The
  decoder lists of libsigrokdecode 0.5.3 and master `71f4514430`, the
  sigrok-cli manual, libsigrok's VCD input, Ubuntu noble's package pages
  and the decoder sources the cases rest on were fetched: FACTS section 9,
  M40 to M53, S70 to S74. Decoders exist for UART, SPI, I2C, JTAG, SWD,
  PS/2 (device to host only), WS281x, USB LS (signalling, packet) and
  MIDI; none for 10BASE-T or Manchester.
- `test/sigrok_dump.py`: with `KEYER_SIGROK_DIR` set, ten cocotb tests
  record their pads (VCD, 1 ns) and what they meant to send (JSON); unset,
  nothing is sampled. `test/sigrok_cases.json` (12 cases, 22 checks) and
  `scripts/sigrok_check.py` decode with sigrok and compare;
  `scripts/sigrok_decoders.sh` fetches the pinned decoders; new workflow
  `sigrok.yaml` (not run: nothing pushed).
- Local result: all 22 checks agree with the pinned decoders; with the
  packaged 0.5.3 decoders the `ps2` and `spi` warning checks fail, as
  BUGS 66 and 69 explain. BUGS 66 to 70 (the check's own set-up; nothing
  in the firmware, the models or the RTL). VERIFICATION layer 10.
- Full suite with recording on: 78 of 78; without: 78 of 78 (the count in
  `check_all.sh` is unchanged: no cocotb test was added). pytest: 503 of
  504; `test_mutate.py::test_miter_counterexample_replays` fails here
  ("AssertionError: (None, 6)": the replay finds no difference at the
  miter's frame 6) and fails the same way on an export of master 7e2148d,
  so it is not this branch's; master's `check` runs passed it on GitHub.
  Not diagnosed: a local tool version is the first suspect.
- Next: after the first push, copy the runner's `sigrok-cli` and
  `libsigrokdecode4` versions from the `Versions` step into FACTS M51; the
  melody test adds its MIDI case to `test/sigrok_cases.json`.

## 2026-12-11 to 2026-12-13 (session 10: hardware bring-up for the demo, D-057; the chip is frozen)

Nothing under `src/`, `info.yaml`, `src/config.json` or `macro/` changed
(`git diff origin/master..HEAD` on those paths is empty).

- Housekeeping: the stale `git am` of 2026-10-02 removed without
  `--abort`. Two subagent branches merged: tapmelody (tools/tapmelody.py,
  FACTS M20-M30, BUGS 65) and sigrok (verification layer 10, BUGS 66-70
  renumbered, FACTS M40-M53). BUGS 71: `miter_cex.py` assumed CI's AIGER
  input order (Homebrew Yosys differs). BUGS 72: make's `%: %.sh` rule had
  made a stray `fpga/alhambra2/sim`.
- Tang Primer 25K port (`fpga/tangprimer25k`, open flow: Yosys 0.71
  `synth_gowin -nolutram -noalu`, nextpnr-himbaechel, gowin_pack): 4,782
  LUT4 of 23,040, 1,412 DFF, 5 of 56 BSRAM, 80.4 MHz against 50.
  UART-to-SPI bridge in the wrapper; `keyerhost.py --serial PORT` drives
  it. Post-synthesis netlist simulation 13 pass / 10 skip / 0 fail after
  behavioural models of the GW5A block RAMs (BUGS 73); the bridge RTL at
  434 clocks a bit, 2 of 2. BUGS 74 (Yosys 0.69 ALU netlist, not
  reproducible on 0.71; kept -noalu), 75 (a Homebrew tcl-tk upgrade broke
  Yosys). FACTS M1-M10, S33-S40. Blinky in `blinky/`.
- `docs/BENCH.md`: wiring (Dock pin, Keyer pin, device, AD3 channel),
  WS2812 data level (3.3 V is below 0.7 VDD at 5 V, FACTS M13: what to do),
  both USB-C ports, evening-1 and evening-2 checklists with commands and
  what to see. `tools/bench.py`: OLED text (fw/i2c_master.s, SSD1306 init
  from the datasheet, FACTS M11, M12, our own 5x7 font), LEDs and a tone
  (fw/melody.s), tested on the golden model (5 of 5).
- AD3: WaveForms 3.24.4 and its SDK are installed and the AD3 is on USB,
  but the SDK enumerates 0 devices ("Adept NOK, dmgrEnumDevicesEx ERC:
  3090"); asked Ahan to open WaveForms and allow it in Privacy & Security.
  `tools/ad3_capture.py` (record mode at 500 kS/s, UART pattern or square
  stimulus on Digital-Out, VCD out, lost/corrupt checks, a WaveForms CSV
  reader for both column layouts it may take) and the GUI steps (BENCH 3),
  all from the bundled help and SDK manual (FACTS M15-M17, S43, S44); 7
  tests on synthetic samples, sigrok reads our VCD. Not run on the device.
- Melody: `fw/melody.s` (136 words; thread 0 MIDI on a 1600-cycle grid
  plus the LED stick, thread 1 the buzzer in segments), `tools/melody.py`
  (note list to event streams, with the cycle of every MIDI start bit and
  buzzer edge; offsets measured on the model), `tools/ad3_report.py`
  (capture vs plan, MIDI bytes to .mid via tapmelody). `test_melody.py`:
  on a made-up sequence every MIDI byte and start bit, every buzzer edge
  and every WS2812 frame equals the plan to the cycle; resampled at
  500 kS/s every edge within 2 us; sigrok's uart+midi decoders agree; the
  streamer keeps up at 1 ms per transaction. BUGS 76, 77 (firmware faults
  the first model run found), 78 (split events; the static timing check
  led to it). The sigrok workflow runs the bench tools' sigrok tests.
- AD3, later on 2026-12-13: the SDK still saw 0 devices with Claude's
  sandbox off and in Ahan's own Terminal (`tools/ad3_probe.py`), while
  the app connects: SDK route dropped (BUGS 80). The app's command line
  and Script tool (FACTS M18) drive it instead: `tools/wf_capture.sh NAME
  SECONDS` records and exports CSV to `captures/wf/`, run on the AD3 (a
  bench workspace with the Logic channels is saved once from the GUI).
- The full suite (`check_all.sh`, run in the background): every stage
  passed (cocotb 78 of 78, all formal) except pytest, which died with
  SIGTRAP in the Tk test (BUGS 79, fixed); pytest rerun on its own.
- Commits from here carry no AI attribution trailer (CLAUDE.md,
  `.claude/settings.json` `attribution`); earlier commits unchanged.
- Not done here: nothing has run on the board (it arrives today); the AD3
  reference manual (DIO limits) is behind Digilent's bot check, asked of
  Ahan; the bench workspace `tools/wf/keyer_bench.dwf3work` is his to save.

## 2026-12-14 (evening 1 on the bench, BENCH 2)

- 2.1 passed. The Mac sees the debugger (SIPEED, FT2232 0403:6010);
  openFPGALoader detects the GW5A-25 (idcode 0x1281b). Blinky first
  seemed silent: the buzzer was on the back header's pins K1/L2/J4 (FPGA
  ball labels), not on connector J4. Rewired from zero, one wire at a
  time. The AD3 capture through `tools/wf_capture.sh` gave J4-5 at 1.4901
  Hz (50 MHz / 2^25); after blinky was changed to run J4-6 at twice the
  rate, J4-6 gave 2.9802 Hz, which confirms the socket's top/bottom rows.
  BUGS 81: the CSV reader did not match WaveForms' column names.
  With the buzzer module on J4-5 (shared with AD3 DIO 0): faint clicks,
  S1 stops them, the pin still 1.4901 Hz. Step 2.1 passed.
- 2.2: Keyer built (4782 LUT4, 5 BSRAM, 80.4 MHz achieved) and loaded.
- 2.3: the bridge is on the second port, /dev/cu.usbserial-20250303171:
  `id 0x4B version 3`.
- 2.4: the first selftest timed out after 72 of 513 bytes. The Dock's
  USB-serial debugger loses bytes from a long write (BUGS 82); the bridge
  and the chip are fine. `BridgeTransport.xfer` now keeps at most 32 bytes
  in flight. test_keyerhost passes 28 of 28; the cocotb bridge test passes
  2 of 2 (8 minutes). On the bench: `selftest passed, ISA version 3`.
- 2.6: the WS2812 stick on 5 V (J3-11), with DIN on J5-5 and GND on J5-3.
  All 8 LEDs red, then 0-2 blue and the rest off, as expected, with no
  flicker. The 3.3 V data level was enough here.
- 2.5: the SSD1306 at 0x3C on J4 (SCL J4-7, SDA J4-8). 10 writes were
  ACKed and HELLO KEYER showed on the top line with the default settings.
  Keyer's I2C firmware (fw/i2c_master.s) works on a real device.
- 2.7: the buzzer module on J5-7 (+ on J5-2, - on J5-4). The first run
  flagged E1: bench.py started the thread before pushing (BUGS 83, fixed,
  test_bench 8 of 8). Then 440.001 Hz for 2 s and 523.253 Hz for 1 s, both
  heard and clearly louder than the clicks.
- 2.8: the AD3 on the OLED's I2C (DIO 3 SCL and DIO 4 SDA, shared on
  breadboard rows 30 and 35), recorded through wf_capture.sh at 1 MHz for
  8 s. Decoded: 10 writes to 0x3C, all ACKed, all 1061 data bytes as
  bench.py sent them, SCL at 76.9 kHz. The decoder was a scratch script,
  not in the repo. wf_capture.sh's "recording" line comes before the app
  actually records, so wait about 3 s before starting the traffic.
- BENCH 2 has passed on the board, steps 2.1 to 2.8. Two tool bugs were
  found (BUGS 82 and 83), both in host tools; no chip or RTL finding, so
  the freeze holds.

## 2026-12-14 (later): the full-song demo, in simulation (D-058)

- Ahan gave his song as MIDI (Basic Pitch; 2,743 messages over 216.9 s)
  and chose part A, the top line, for the buzzer from three 20-second
  renders. His files are in `captures/song/` (git-ignored) until he
  approves them. The tests use made-up sequences only.
- New: `fw/song.s` (141 of 256 words; the timing check passes) has thread 0
  for MIDI with running status and thread 1 for the buzzer plus 4-byte LED
  frames. `tools/song.py` has plan, feed, play and check (a .mid of the
  wire, and a WAV of the buzzer pin). `tools/test_song.py` has 13 tests:
  every MIDI start bit, every buzzer edge and every LED frame on the
  golden model to the cycle; a late event goes out whole and flagged; the
  check and the .mid at 250 kHz sampling; the feed bound against
  simulation; and `play` on the model at 8 ms per batch.
- `keyerhost`: `xfer_batch` and `KeyerHost.batch` put several
  transactions in one round trip. BRIDGE_WINDOW went from 32 to 48. On
  the bench, 2,000 batches of 48 bytes all came back right, median
  6.0 ms and longest 11.0 ms.
- The feed is safe by a worst-case bound (BUGS 84: a plan checked by
  simulation at chosen points was late between them). The song holds 6
  messages back by 5.2 to 7.2 ms. Simulated at 3.0 to 8.0 ms round trips
  and 20 phases, 3,340 cases, no event was late.
- Densest second: 39 messages. Inbox streams 12,306 + 7,867 bytes. The
  AD3 at 250 kHz for 228 s is within what a 220 s test recording did.
- BUGS 84 to 86, all in new code before commit.
- Correction: the evening-1 entry's "test_keyerhost passes 28 of 28"
  should read 27 of 27.

## 2026-12-15: the song chain on the board, with a made-up file

- Final demo wiring (BENCH 1 and 4.6), added one wire at a time:
  - AD3 DIO 0 into J5-6 (MIDI);
  - the buzzer's S wire moved to breadboard row 25;
  - a jumper from J5-7 to row 25;
  - AD3 DIO 1 into row 25.
  The OLED and the stick stay connected. The photo was skipped (Ahan).
- Keyer reloaded (the Dock had been unplugged), `id 0x4B version 3`.
- The first capture missed the song: the capture script's lines reach a
  log file only at its end, so `play` waited for the whole recording.
  Now `play` starts 8 s after the capture (BENCH 4.6).
- On a made-up 3.9 s file, the check failed on timing that grew steadily:
  the AD3's clock and the board's differ by +9.4 ppm, and the check
  compared to 20 ns (BUGS 87). Fixed: the check fits the ratio. Result:
  41 of 41 messages within 2.0 us, 2698 of 2698 buzzer edges within
  2.5 us, and `chip.mid` the same 41 messages. The chip side was right
  throughout.
- test_song 16 passed.
- The full song on the board: `play` 217 s with no late flags. The
  capture is 235 s at 250 kHz (58.75M samples, all there). The straight-line
  clock fit left 12.8 us of smooth drift (BUGS 88), so the fit is now
  quadratic. Result: 2743 of 2743 MIDI messages within 2.9 us of the plan,
  93,232 of 93,232 buzzer edges within 2.92 us, and `chip.mid` the same
  messages as his file, 0 to 7.29 ms later. test_song 17 passed.

## 2026-12-15 (later): the new song, trimmed, on the board

- Ahan replaced the song with a MIDI file he bought (8,332 messages,
  289 s), too dense for the host feed as it was. He chose to trim it
  over a faster feed (D-059). `song.py trim` keeps 5,708 messages; he
  listened in GarageBand: "Yes, sounds complete". The planner puts the
  first tick's setup in the lead-in, leaves the drums off the buzzer and
  holds the message before a late filler.
- Board: `play` 289 s, no late flags. The quadratic clock fit left 15 us
  (BUGS 89), so it is now piecewise straight. Result: 5708 of 5708 MIDI
  messages within 2.6 us, 199,602 of 199,602 buzzer edges within 2.76 us.
  The first song re-checked with the new fit: 2.30 and 2.33 us.
- pytest tools 591 passed (test_song 20); cocotb 78 of 78. `new_chip.mid`
  is open in GarageBand for him.
- Ahan listened to `new_chip.mid` in GarageBand: "Sounds right".
- The song files stay out of git (D-060, Ahan).
- Pushed. `check` went red on numpy (BUGS 90); the clock fit is now plain Python.

## 2026-12-15, session 11: Keyer-N on branch `multi` (D-061 to D-065)

Ahan's instruction: the most competitive design by 2026-12-26 on `multi`,
with master and `rtl-freeze` as the fallback (HANDOFF lists the steps).

- **Power grid (D-061, D-065).** Adopted Tiny Tapeout's official grid
  (`Project.ExtendPowerStripes`). Run 49634432923 routed with no DRC, then
  `OpenROAD.IRDropReport` stopped with PSM-0069. Each of the nine "shorts"
  is a VPWR stripe over the SRAM's Metal4 OBS at the VDD!/VDDARRAY! split
  (FACTS T24). The official grid stays; `RUN_IRDROP_REPORT` is false again,
  for any number of macros.
- **Keyer-N, N = 2 (D-062).** Synthesis projects N = 2 at 42% (N = 3: 63%, over the 55% bound)
  of the core; SEMANTICS 0.6 section 16 written. An `rtl` subagent built
  `keyer_front`, `keyer_xbar` and the new top; a `golden-model` subagent
  built `tools/keyersim_n.py`. Both are merged. The tiles are `tile0`/`tile1`:
  LibreLane's macro placer escapes brackets and its PDN regex does not.
  `src/config.json`: two SRAM instances at x = 3.36 and 1442.08, and
  CLOCK_PERIOD 16.667 (60 MHz, D-063).
- **Verification added.**
  - `formal/xbar.sby`: the crossbar's table, its pad properties and
    non-interference, at N = 2, 3 and 8. Five hand mutants all fail it.
  - `test/tb.v` runs the frozen design beside the top and stops on the
    first pad that differs (SEMANTICS 16.4), so every cocotb test is also
    a backward-compatibility check.
  - `test/test_keyer_n.py`: three lockstep tests (front end; CAN between
    two tiles; I2C controller/target between two tiles). Each compares the
    pads, `sel`, `own` and every tile's state with keyersim_n every cycle.
  - sigrok agrees on `can_pair` (10 of 10) and `i2c_pair` (19 of 19).
  - `tools/mutate.py` and `miter_cex.py` now prove on `keyer_tile`.
  - BUGS 94: the cocotb host read an X on MISO as 1.
- **CAN 2.0A (D-064).** `fw/can.s` uses all 256 of 256 words and runs at
  250 kbit/s with an independent protocol model (BUGS 92, 93).
- **Problem:** Ahan's Mac ran out of memory: a subagent's pytest run under
  the system Python 3.9 grew to 75 GB (BUGS 91). Every run now uses `.venv`.
- **Step 4** (CLK_HZ in every firmware) is with a subagent.
- **Step 4 (D-063) merged.** Every firmware takes its timing from
  `CLK_HZ`, and each image is unchanged at its old clock. Firmware tests run
  at 50 and 60 MHz. A firmware refuses a clock it cannot run at (keyerasm
  `.assert`); BUGS 95 to 97. info.md How to test has the clock paragraph.
- **Pushed e43a72e.** `test`, `sigrok` and `docs` green. Running: `check`,
  gds 49663652464 (N = 2, 60 MHz), mutation 49663718186 (224 mutants of
  the new files).
- **check_all after the merge:** ALL CHECKS PASSED. pytest 699 passed,
  2 skipped; cocotb 81 of 81; all formal proofs pass.

### 2026-12-15 (session 11, later): Ahan's clock decision, the runaway, the grid, the core count

- D-066 (Ahan): once gds 49663652464 reports, every firmware's default
  `CLK_HZ` and keyerhost's default clock become the hardened clock (60 MHz
  if the slow corner passes, else 50); nothing silently assumes the other.
- BUGS 98, the 75 GB runaway: reproduced under a watchdog and sampled.
  `/usr/bin/python3` (3.9.6, Tk 8.5.9) never returns from the `update()`
  in `test_record_window_builds_when_a_display_exists`; Tk's event loop
  redraws through AppKit without end, about 100 MB/s. Fixed (Tk < 8.6
  skips; the window builds in a child with a 30 s limit). New guards:
  `tools/conftest.py` (300 s per test, a faulthandler hard stop 60 s later
  for loops in C, a 4 GB process ceiling), cycle caps on three uncapped
  model loops, `test/tb.v` stops a test 1,000,000 cycles after reset,
  check_all's `make` under a 1-hour limit. Each guard was made to fire.
  pytest tools 699 passed, 2 skipped, peak 77 MB.
- Mutation 49663718186: 224 mutants of keyer_front, keyer_xbar and the
  top: 220 killed, 0 survivors, 4 not viable (do not compile).
- Power grid: the running gds has the official ExtendPowerStripes grid
  but no IR-drop report, and no step checks the final supply
  connectivity (the only PSM checker reads GeneratePDN's report from
  before the stripes are extended). Plan in HANDOFF: a `pdn_check`
  workflow on the run's final ODB, before the merge.
- Core count: the real design synthesised at N = 2, 3, 4: 318,979,
  476,146, 632,356 um^2; projected 42.9%, 64.1%, 85.1%.

### 2026-12-15/16 (session 11, later): pdn_check, Ahan's decisions D-067 to D-069, D-066 merged

- pdn_check built (D-067): PSM's shorts classified, then LibreLane's own
  IRDropReport with only the GDS-empty OBS rectangles removed in a
  scratch ODB, plus a cut-rail self-test. N = 2 run 49663652464: connected,
  0.230/0.236 mV. Tiny Tapeout's own example fails rc1's stock check the
  same way (FACTS T25, T26). Ahan: no in-flow step; pdn_check is the
  evidence; issue drafted in docs/upstream.
- gds 49663652464 (N = 2, 60 MHz) green: 43.0%, setup +2.982 ns slow,
  1 h 37 min; max slew 7 and cap 1 on the SRAM pins. Cause: tile 1's SRAM
  at the far right, every I/O pin at the top left. D-068: tile 1's SRAM
  beside tile 0's (gds 49688109553). D-069: N = 3 on branch `n3` (gds
  49688139810), lockstep tests by a subagent.
- D-066 merged: 60 MHz defaults everywhere (BUGS 99). pytest tools 716
  passed, 2 skipped; cocotb 81/81 (subagent's run).
- docs run 49689298133 (multi, e9373d6) failed in Tiny Tapeout's docs
  action before building anything: `apt-get update` on the runner stopped
  on the image's Microsoft package repository ("Failed to fetch
  https://packages.microsoft.com/ubuntu/24.04/prod/dists/noble/InRelease
  403 Forbidden", "no longer signed"), exit 100. A runner/infrastructure
  fault, not our docs (Ahan reproduced the action on 1a8561f: check-docs
  and the PDF pass; info.md/info.yaml unchanged). `gh run rerun --failed`:
  attempt 2 success. The docs runs before and after (49688109540,
  49694350518, 49694353649) all passed.

## 2026-12-16, session 11 continued (Ahan's decisions of 2026-12-16)

- docs failure 49689298133: the runner's apt (above); rerun green.
- D-070: Q23 settled (MISO through the acting cycle); SEMANTICS 0.6.1;
  the front end's model changed by the golden-model subagent (348f5c0,
  pytest 719 passed, 2 skipped); `test_n8_miso_in_the_cycle_that_acts_on_csn_high`
  fails against the old model (cycle 1386, RTL 1, model 0) and passes
  against the new; check_all runs it at NCORES=8.
- FACTS O28: all eight CANopen CC rows and the sample-point sentence
  quoted from S81 fetched again; fw/can.s cites O28 (image unchanged).
- SUBMISSION section 3: BUGS 100 as a closed gap of the lockstep.
- FPGA: `build.sh` takes NCORES. N = 3 fits the GW5A-25 at 50 MHz:
  13,397 LUT4 of 23,040, 3,564 DFF, 15 of 56 BSRAM, 74.7 MHz; N = 2
  rebuilt: 9,297 LUT4, 10 BSRAM, 63.9 MHz.
- gds 49688109553 (D-068 first try): green but max slew 7, max cap 3;
  the placer keeps tile 1's logic at x ~1000 um (AREA). D-068 addendum:
  SRAM 1 at x 902.56, post-GRT design repair, clock_hz 60 MHz; gds
  49701370194 started after 49688109553's gl_test passed.
- BUGS 101: BENCH 5.4's 4 MHz capture rate; now 500 kHz, with
  `scripts/sigrok_rate_check.py` (decodes at 0.5 to 4 MS/s).

## 2026-12-16: stage 1 RTL (SEMANTICS 0.7, D-072, D-074), branch s1

- Macro: `macro/RM_IHPSG13_1P_512x16_c2_bm_bist/` vendored unmodified
  from IHP-Open-PDK dev 5f23aff (blobs equal; LEF and GDS sha256 equal
  FACTS I10). The 256x16 blackbox is gone from `src/`; its macro directory
  stays because `scripts/pdn_check.py` and `pdn_check.yaml` analyse the
  0.6.1 gds runs with it (a stage-1 gds run needs pdn_check pointed at
  the 512x16).
- RTL: 512-word imem, 9-bit PC / LR / branches / JMPR / IMEM_ADDR /
  capture and replay, the 10.3 and 10.4 byte rules (CAP_BUF and REP_BUF
  byte by byte, BUGS 105), ID version 4. config.json: macro name only.
- Lineage: `formal/lineage_s1.sh` proves the 0.7 tile cycle-identical to
  branch multi's (`formal/legacy_s0/`) under SEMANTICS 17 (D-074) plus
  A6 (spec question Q36): BMC 24 and k-induction (k = 1) PASS, about
  4 min; `selftest` mutations FAIL. tb.v `LINEAGE` runs the 0.6.1 tile
  beside the 0.7 one in every cocotb test inside 17.
- BUGS 104 (Icarus `@*` and a function reading module scope), 105.
  Spec questions Q36 to Q38.
- FPGA (Tang Primer 25K, N = 2): 9,273 LUT4, 2,548 DFF, 10 of 56 BSRAM,
  62.4 MHz (50 required).

## 2026-12-16: crossbar v2 RTL (SEMANTICS 0.8 section 18, D-071 stage 2, branch s2)

RTL subagent, from SEMANTICS 18, 16, 10 and D-073/D-075; the golden model's
source was not opened (the harness uses its attributes `tile_miso`,
`tile_ui(k)`, `fe.pass_`, `fe.loop`, found by listing them).

- `src/keyer_front.v`: PASS (0x74) and LOOP (0x75), OWN's timing, every bit
  stored, reset 0; MCID version 2; 0x70-0x77 decoded (0x76/0x77 have no
  bytes: Q40). OWN/PASS/LOOP written and read through one decoded select per
  byte (BUGS 107: the array indexed by the 4-bit byte counter left Yosys
  with unreset phantom flops, 4 of them already in keyer-s0).
- `src/keyer_xbar.v`: the crossbar's own synchroniser `xs` on `uio_in` and
  `ui_in`, pass-through and loopback, and every tile's `ui_in` (the top is
  wiring only). Tiles unchanged; check_frozen passes.
- Formal: `xbar.sby` rewritten for 18 (tables, 18.4, non-interference,
  every enable 0 = keyer-s0's crossbar), k-induction depth 3 (a full proof:
  the only state is two-cycle shift registers), PASS at N = 2, 3, 8. Commit
  ad39f95 says depth 5: at depth 5 z3 never finished N = 2 (check_all's
  run hung on it; killed after 9 min), so the file is back at depth 3,
  where all three pass in 20 s. New `lineage.sby` (18.5): 0.8 front end + crossbar against
  `formal/legacy_s0_xbar/` (src at 41acda6), equal pads, tile inputs, sel
  and own under assumptions on the SPI pins; abc pdr proves it at N = 2, 3,
  8; weakening either assumption gives a counterexample.
- New `enoff.sby` (18.4 first bullet with the front end in the proof): with
  the host unconstrained, in every cycle with every PASS/LOOP enable 0 the
  pads and tile inputs equal keyer-s0's, MISO excepted while a read of
  0x73-0x75 is acted on; abc pdr proves it at N = 2, 3, 8.
- cocotb: `test/test_xbar2.py` (6 tests: registers and reset, latency 2 for
  every pin and source, XOR/owner/shared/unowned, LOOP every j and q, UART
  bit flip with internal loopback in lockstep, random OWN/PASS/LOOP in
  lockstep). `make`: 90, 87 passed, 3 skipped; `make NCORES=3`: 90, 89
  passed, 1 skipped; NCORES=8: test_n8 and the six test_xbar2 tests pass;
  NCORES=1: test.py and test_xbar2 22, 20 passed, 2 skipped (need tile 1).
  pytest tools: 832 passed, 2 skipped.
- `scripts/check_all.sh` (with the repo's .venv on PATH; the worktree has
  no .venv of its own): every step passed except the crossbar proof at depth
  5 (above), which passes at depth 3 with the same command. A first run
  without the venv on PATH skipped formal, could not find cocotb-config,
  and the system Python failed `test_melody.py::test_play_streams_in_time`
  once (wall-clock streaming under load; 832 passed with the venv).
- Area (synth/run_sram.ys flow, N = 2, IHP typ liberty): 319,074 um2 before,
  336,099 after (+17,025, +5.3%); flops 3,208 to 3,369 (Yosys merges `xs`
  with identical tile synchroniser flops).
- Spec questions Q39 (XOR on an open-drain owned uio pin never flips), Q40
  (0x76/0x77), Q41 (18.5's "takes the second byte of MCID" at the pins).
## 2026-12-16, session 11 continued (D-071 unattended: stage 0 lands; stages 1 and 2 built)

- **Stage 0, N = 2** (`multi`): D-076, a 150 um wire-length limit in both
  design repairs. Run 49716131240 has slew 0, cap 0 and fanout 0, with
  setup +3.471 ns at the slow corner.
  - Everything else is green: gds, precheck and gl_test, LVS,
    pdn_check 49732702839, check_all, and mutation 49663718186 with 0
    survivors.
  - D-079 accepts the post-GRT repair and the limit.
- **Stage 0, N = 3** (`n3`):
  - Run 49712980251 had each SRAM under its own tile's logic, and slew
    went to 0 (from 24). Cap was 2, on two SRAM `A_DOUT` pins at 66 fF.
  - With D-076 added, run 49736284785 passed the whole rule:
    - slew, cap and fanout 0;
    - setup +3.306 ns at the slow corner;
    - 67.9% utilisation and a 2 h 41 min gds job;
    - pdn_check 49767096011 green;
    - check 49767096123 green.
  - **D-080: keyer-s0 is N = 3.** master is fast-forwarded to `n3` and
    tagged. `info.md` gains the three-core section, and SEMANTICS 16
    says N = 3.
- **Stage 1** (`s1`, the 512-word memory, SEMANTICS 0.7):
  - The model and RTL subagents finished, and the lineage proof is
    complete (VERIFICATION 6a).
  - Questions Q36–Q38 were settled. D-077 makes CAP_BUF and REP_BUF
    byte-wise.
  - Tests: cocotb 92 at NCORES=3; CAPTURE now allows 1..511 entries.
  - Run 49718590935 at N = 2 is green: slew, cap and fanout 0, setup
    +3.034 ns at the slow corner, 45.5%.
  - pdn_check now reads the macro from each run's own config. It passed
    on the 512x16 (49743565477).
  - Mutation 49747979829: 1,327 of 1,327 killed.
- **Stage 2** (`s2`, crossbar v2, SEMANTICS 0.8):
  - The RTL subagent's work is merged, with D-078 (Q39–Q41).
  - Proofs: `formal/lineage.sby`, `enoff.sby` and `xbar.sby` (VERIFICATION
    6b).
  - Run 49735449935 at N = 2 is green: setup +3.583 ns at the slow corner,
    45.3%; pdn_check 49757120247 green.
  - Mutation 49748015805: 275 of 275 compiled mutants killed (4 don't
    compile).
- **Bugs:**
  - 102: check_all's NCORES=3 clean.
  - 106: the runner's Microsoft apt 403.
  - 107 and 108: the stage 2 RTL session.
  - 109: sby's abc engine on the runner; `formal/run_pdr.sh`.
  - 110: two slow miter tests get a 900 s limit.
  - 111: mutate.py's baseline retries a proof that gave no verdict.
- **Next:** stages 1 and 2 at N = 3. Each branch merges master, then
  runs gds with the N = 3 placement and the merge rule.

## 2026-12-16, session 11 continued (D-083: keyer-s2)

- **D-083 (Ahan):** area decides the N = 3 feature set. The order is:
  - crossbar v2;
  - memory: 512 x 3 (time box 12-19), else the hybrid 512/256/256 (12-22), else 256;
  - stage 3: 3s, then 3b, 3a, 3c.

  Firmware moves to a session on branch `fw`.
- **Stage 2 at N = 3:** run 49780490540 passes the merge rule (D-084, AREA). master is fast-forwarded and tagged keyer-s2.
- **BUGS 112:** synthesis mapped a buffer to an I/O pad cell (D-081, on s1).
- **BUGS 113:** the gate-level tests took N = 2. New workflow `gl_rerun.yaml`.
- **pdn_check 49830306034:** every job timed out downloading the PDK; the single-run dispatch passed.
- **Stage 1 at N = 3:** 49792973030 failed detailed placement after the hold repair (65.6% to 75.5%). D-082 runs A (`s1`, 49810209715) and B (`s1-b`, 49810215431) are running.
- **Next:** merge master into stage 1's passing variant for 512 x 3 with crossbar v2; prepare the hybrid in parallel.

## 2026-12-16: serializer mode 3 RTL, the SPI master (SEMANTICS 0.11 section 15.8, D-087, branch s3s-rtl)

RTL subagent, from SEMANTICS 15.1 to 15.8, 5.2, 5.3, 13, 17 and D-087,
spec-questions Q43 to Q46; the golden model and its tests were not opened.

- `src/keyer_ser.v`: mode 3 in the 512-word tile's engine. New registers
  `rx_pend` and `rx_pipe` (a 2-bit shift register: a tick with `rx_pend`
  loads 2, otherwise it shifts, so 2, 1, 0; the capture is `rx_pipe[0]`,
  the same-cycle precedence of Q44). The start and the data-bit step are
  shared with modes 1 and 2 (`tx_sh`, `tx_n`, `tx_half` as the SCK phase,
  `tx_state` IDLE/DATA/TAIL); the MISO capture shares the receiver's byte
  completion (`rx_sh`, `rx_n`, `rx_hold`, `rx_valid`, `rx_ovr`). MISO is
  `level[14:11]` (pin 11 + k through the existing synchroniser, new port
  `miso_lv`). Registers 15.8 does not name are not written (Q46: `tx_n`
  stays 7 to the next start). Abort: `idle(3)` = SCK to the old cpol.
- Pin port: new `pin_sel` / `ser_sel` ({N, P}) so a write names SCK, MOSI
  or both; `keyer_pins` masks the pair with it (2'b11 for modes 1 and 2).
  Order of 5.3 and od_mask' unchanged. keyer-s0's tile (formal/legacy_s0)
  untouched.
- Modes 0 to 2 unchanged: an abc pdr miter of the new `keyer_ser` against
  HEAD's, every input free but no SERCFG of mode 3, proves every output
  and every register equal from reset (pin_sel = 2'b11, rx_pend = rx_pipe
  = 0). The area-trimmed final version is proved equal to the first
  straightforward one in all modes (every output and register).
- Formal: new `ser.sby spi` (`ser_spi_props.sv`, P1 to P8: pins, SCK
  toggles, SCK at cpol when idle and after an abort, 16 SCK writes per byte,
  MOSI at each sampling edge, MISO from the pad to rx_hold, no frame status)
  proved by abc pdr in about 1 min, and `spi_cover`. One-line bugs in the
  abort's SCK level, the rx_pipe precedence and MOSI's next bit each fail
  it. `stuff` and `crc_any` now assume no SERCFG of mode 3 (their monitor
  decodes line-coded frames). `pins.sby` drives `ser_sel` freely.
  `tools/mutate.py` runs `spi` for keyer_ser mutants.
- Lineage (`formal/lineage/gen.py`): A7 = SEMANTICS 17.5 (no SERCFG of
  mode 3), helpers cfg != mode 3 and rx_pend = rx_pipe = 0, the two
  registers 0.7-only. bmc 24 and prove pass (369 s, 124 s). Without A7 the
  induction fails on `u_ser.rx_valid`, and tb.v's 0.6.1 comparison stops
  fw/spi_ser_master.s at the first MOSI write (LINEAGE-MISMATCH).
- cocotb: `make` 98, 95 passed, 3 skipped (as before); SER_STATE has
  rx_pend and rx_pipe. test_ser passed at HEAD too (11 of 11) with the RTL
  lacking mode 3: its random scenarios give no mode-3 traffic (0 busy
  cycles over 10 further seeds). A lockstep run outside the repo (random
  two-thread programs with mostly mode-3 SERCFGs, random MISO, 12 seeds x
  20,000 cycles: about 174,000 mode-3 busy cycles, 38,000 captures, 1,600
  bytes; fw/spi_ser_master.s at T = 1, 2, 3) passes; such a test is not in
  the suite yet.
- Area (IHP typ, per-module flow of synth/run_sram.ys): keyer_ser 1,063 to
  1,203 cells (+140), 15,162 to 16,733 um2 (+1,571), flops 129 to 133
  (rx_pend, rx_pipe, and rx_sh[0], which modes 1 and 2 never read);
  keyer_pins +9 cells. Whole design at N = 2: 341,879 to 343,746 um2
  (+1,867, +0.55%), 3,403 to 3,411 flops.
## 2026-12-16, session 11 continued (D-086: the hybrid, 512 x 3 once more, 3s)

- **D-086 (Ahan):**
  - The hybrid is the main line. 512 x 3 gets one combined run only if run A or B passes.
  - Magic DRC moves out of the hardening job.
  - Stage 3 order is decided by evidence (3s first).
  - Two sessions with no shared files.
- **Runs A and B:**
  - Run B (49810215431) fails on one fast-corner hold violation, -0.012 ns.
  - Run A (49810209715) passes the whole merge rule: slow +1.792 ns, 63.8% to 75.5% at hold repair, gds 4 h 17, Magic 173,795 all inside the macros, pdn_check 49868562072, mutation 1327/1327.
  - Its one combined run with crossbar v2 is `s1x`, gds 49882194051.
- **Hybrid (`s1h`, D-085, D-088):**
  - RTL (rtl subagent):
    - the top picks `keyer_tile` or `keyer_s0_tile` per tile from `MEM512`;
    - `src/keyer_s0_*` come from tag keyer-s0 via `make.sh`, with `--check`;
    - `formal/legacy_s0/equiv.sh` proves 5724 of 5724 points.
  - Model (golden-model subagent): `KeyerN(mem512=)`, `tools/keyersim_s0.py`, 23 tests; BUGS 116.
  - Lockstep: `test/Makefile MEM512`; the full suite on the hybrid passes, 98 tests with 1 skipped.
  - Hardening: gds 49876896326, with `RUN_MAGIC_DRC` false.
- **Magic workflow:**
  - BUGS 117: the step config came from an OpenROAD step.
  - Run 49866269841 reproduced 87,892 and 87,893 markers, all inside the macros (67 and 59 min).
- **pdn_check:** BUGS 118. The PDK now comes from the Actions cache by version, and every listed run passes.
- **Stage 3s:**
  - D-087: SEMANTICS 0.11, section 15.8; Q43 to Q46 resolved, including lineage constraint 5.
  - Model (golden-model subagent): 80 tests in `tools/test_ser_spi.py`, plus `fw/spi_ser_master.s`.
  - RTL (rtl subagent): `keyer_ser` +4 flops, +1,571 µm²; the `spi` proof, with three bugs that each fail it; lineage A7.
  - `test/test_s3s.py`: the mode-3 lockstep, which fails on a broken `rx_pipe`.
  - BUGS 119: `start()` re-armed the 0.6.1 comparison before the reset.
  - Branch `s3s` (local) sits on the hybrid.
- **Runners:** pushing a tag or `n3` with master started duplicate gds runs, which were cancelled. master's keyer-s2 rerun was cancelled so that s1x and the hybrid share runners only with each other.
- **Next:**
  - Read gds 49876896326 (hybrid) and 49882194051 (s1x) against the merge rule, with pdn_check and the magic workflow on each.
  - Merge whichever passes; 3s goes on top as its own merge.
  - On 12-20, read docs/FACTORY.md's tally.

## 2026-12-16 (evening), session 11 continued: the hybrid merged as keyer-s1, 512 x 3 dropped

- **Hybrid gds 49876896326 (s1h, 84fc9e8): passes the merge rule.**
  - Setup +9.192 / +7.166 / +2.409 ns (fast / typ / slow), hold 0 violations, slew, cap and fanout 0, LVS 0, antenna 0, routing DRC 0.
  - Utilisation 64.3% after CTS, 73.8% after hold repair (6,039 hold buffers), 75.9% final; gds 3 h 07, precheck and gl_test green.
  - Magic workflow 49921973399: 116,529 markers, all inside the three macro boxes (57,933 in tile 0's 512x16; 29,297 and 29,299 in the 256x16s).
  - pdn_check 49921977504: 27 OBS shorts on 18 rectangles with no Metal4, 0 problems; worst IR drop VGND 0.421 mV, VPWR 0.263 mV; the broken grid refused.
  - Mutation of the top in the hybrid build (NCORES=3 MEM512=1, local): 9 mutants: 5 killed, 1 equivalent (`top-4f74ea35`, the unused MEM512 default, surviving once BUGS 123 was fixed), 3 do not compile (`NCORES > K` mutants that build a tile with no pins), none survived. The keyer-s0 copies are proved equal to tag keyer-s0; stage 1's own modules have campaign 49747979829.
  - check on s1h green after BUGS 120 (49901544366).
- **s1x gds 49882194051 (512 x 3 with crossbar v2): fails** at OpenROAD.ResizerTimingPostGRT, DPL-0033 (7 overlaps) after 1 h 40. D-086 1 allowed it one run, so 512 x 3 is dropped.
- **Bugs:**
  - BUGS 121 (s3s): the lockstep compared the SPI registers on keyer-s0's tiles.
  - BUGS 122: mutate.py's compile check lacked keyer-s0's files.
  - BUGS 123: `test_thread1_fifos_from_the_host` failed on its own (an outbox's power-up head is X), so it "killed" every mutant it ran on. Stage 1's six killing tests each pass on their own, so that campaign stands.
- **Question 2 for Ahan:** the stale head before the first push, default: unspecified, said in the next SEMANTICS revision.
- **Merged:** master into s1h (the fw session's catalogue orders 6-11; pytest 1130 passed, 2 skipped), then s1h to master, tagged keyer-s1.
- **Next:** s3s (check_all green with BUGS 121) to gds as the next evidence run, sharing runners only with master's gds; on 12-20 the FACTORY tally.

## 2026-12-17, session 11 continued: stage 3s merged as keyer-s3

- **gds 49951739578 (s3s, cbbde4f) and 49979816546 (b34caea, D-089's cap margin 40) both fail the merge rule** on one max-cap violation, tile 1's `A_DOUT[9]` (65.2 fF typical, 67.8 fF fast, against the SRAM's 64 fF). D-089 changed nothing; the second run matched the first to the picosecond.
- **rsz_probe** (`.github/workflows/rsz_probe.yaml`, `scripts/rsz_probe.tcl`, our own): reruns `OpenROAD.RepairDesignPostGRT` on a gds run's saved state with a probe script mounted over the step's. Run 50022713100: the net's loads are two `buf_8` upsized in step 38; the global-route estimate (19.6 fF of wire) is 1.7x short of extraction; `repair_design` leaves the net at margin 40 and inserts a `buf_2` at 60 (35.1 fF). BUGS 125: the probe's first two runs.
- **D-090:** `GRT_DESIGN_REPAIR_MAX_CAP_PCT` 60. D-090 guessed about 150 more buffers; the run added 8 (18,866 timing-repair buffers against 18,858).
- **gds 50024157234 (s3s, 7e22f29): passes the merge rule.**
  - Setup +9.039 / +6.915 / +2.660 ns (fast / typ / slow), hold 0 violations; slew, cap and fanout 0; LVS 0, antenna 0, routing DRC 0; 65 illegal overlaps as before.
  - Utilisation 76.4%; gds 2 h 34; precheck and gl_test green. No other hardening run shared its runners.
  - Magic 50057454443: 116,528 markers, all inside the three macro boxes (57,929, 29,302, 29,297).
  - pdn_check 50057459476: 27 OBS shorts on 18 rectangles with no Metal4, 0 problems; worst IR drop VGND 0.343 mV, VPWR 0.637 mV; the broken grid refused. The run list gains it and the hybrid's 49876896326.
- **Mutation 49979880579 on keyer_ser, keyer_pins, keyer_tile:** 888 mutants, 865 killed, 23 equivalent, 0 survivors.
  - `tile-2ff3e14f` and `tile-d5288eec` (`fetch_ok`'s reset, from stage 1) were proved equivalent by the reset-sequence miter after BUGS 124 (prove-equivalents could not see `keyer_tile.v` mutants).
  - The two serializer formal timeouts, `ser-dfd965b3` and `ser-8872db12`, were rerun locally with a 14,000 s timeout: both equivalent (module-level proof, 26 min each).
- **Merged:** master (the fw session's catalogue orders 33-42: fw, tools/judges and docs, no `src/`) into s3s; pytest tools 1739 passed, 2 skipped; cocotb 100 tests, 97 pass, 3 skip; pushed as f570790.
- **Not merged to master yet.** The push of s3s to master was rejected: the fw session had pushed tier 2 (34 commits, no `src/`). A second merge of master into s3s conflicted in `tools/test_lineage.py` (both firmware exclusions kept; test_lineage 94 passed), but the full suite could not finish before Ahan paused the session (one shard at 28% after 15 min, with the fw session's suite running alongside), so the merge commit was undone, unpushed. HANDOFF "Resume here" has the exact steps.
- **Next:** finish the keyer-s3 merge; on 2026-12-20, read docs/FACTORY.md's tally to pick 3a, 3b or 3c (D-086 4).

## 2026-12-18, session 12: keyer-s3 tagged; stage 3b specified; die art feasibility

- **Master workflows at 0dab90f:** all green (check 50059480722, test, protocols, sigrok, docs; Magic and pdn_check on the earlier runs). fw's check 50064968054 green. s3s's runs at f570790 and 341c3ba all green.
- **keyer-s3:** master merged into s3s (the fw session's tier 2 to 0dab90f; one conflict, `tools/test_lineage.py`, both lists kept; no `src/`, `info.yaml` or `macro/` change, so gds 50024157234 still holds). Locally: pytest tools 2096 passed, 2 skipped (37 min); cocotb 100 tests, 97 pass, 3 skip. Master fast-forwarded to s3s (9aa4c80) and tagged `keyer-s3`; the tag's nine runs and master's rsz_probe (a probe, not needed) cancelled. Master's own gds 50211168011 runs as a confirmation.
- **D-091:** Ahan's 2026-12-18 decisions: Questions 1 and 2 at their defaults; stage 3 order 3b, 3a, 3c, chosen by the post (FACTS C7, C18; the post re-fetched, sha256 unchanged since 12-11), since the FACTORY tally has no failure to pick by; die art back in; freeze dates unchanged.
- **D-092, SEMANTICS 0.12 section 15.9 (stage 3b):** Manchester receive on pin 11 + k (`rx_lr`), the window at odd T one cycle later (T = 3: a boundary edge may be a cycle late, a mid-bit edge a cycle early), capture and replay group 7 = the serializer (received bytes to program memory, a frame from memory to the transmitter at the line rate). Section 17 constraints 6 and 7; section 8 states the stale head before the first push (D-091 2).
- **Die art feasibility (FACTS T28-T33, by a fetch subagent):** Metal4 only on CMOS5L; the room beside tile 0's memory, about 35 x 170 um; density is no limit. Question 3 for Ahan with the default image format.
- **Firmware:** `fw/eth_10bt_echo.s` (56 words, tile 0) and `tools/test_fw_eth_10bt_echo.py`, waiting for the 3b model to run.
- **In flight:** golden-model subagent (s3b-model) and rtl subagent (s3b-rtl) on 15.9; master's gds 50211168011.

## 2026-12-18, session 12 continued: 3b in lockstep, 3a merged locally; paused by Ahan

- **Stage 3b (s3b):** model and RTL merged; `test/test_s3b.py` (random group-7 lockstep, the echo firmware in lockstep) passes. Local: pytest tools 2161 passed, 1 failed (BUGS 127, fixed in b9429d4); cocotb default 99 pass, 3 skip; hybrid 101 pass, 1 skip (a first hybrid run died silently in `test_n_can_two_tiles_lockstep` with no assertion or cycle-cap line; the test passes alone on s3b and s3s and the full rerun passed; not reproduced).
- **3b on GitHub:** evidence gds 50219179772 success (not yet read against the merge rule); test, protocols, sigrok, docs green; check 50219809368 red (cocotb steps all FAIL=0 but marked failed); mutation 50219254096 red (baseline proof `ser` timed out).
- **master (9aa4c80, keyer-s3):** check 50211167960 and confirmation gds 50211168011 green; magic and pdn_check on it not yet dispatched.
- **Stage 3a (s3a, local, not pushed):** D-093, SEMANTICS 0.13; model (`ser.crc_r`, `ser.crc_p`, test_iss_s3a 53) and RTL (`src/keyer_crc.v`, +11,428 um2 Yosys, formal crc.sby and lineage A10) merged; Q49 and Q50 resolved; BUGS 128. Firmware port `fw/usb_power_delivery_crc.s`: order 17's judge (22 tests) passes on it, 247 words from 254. pytest tools 2243 passed, 3 skipped; cocotb default 106 pass, 4 skip; hybrid 109 pass, 1 skip.
- **3c:** drafted only (HDLC framing on mode 1), in HANDOFF Resume here 6.
- **Paused** by Ahan: no subagent or watcher running; s3b pushed with this entry; s3a committed locally.

## 2026-12-21, session 13: Ahan's 2026-12-20 updates (D-094); 3b's red runs fixed

- **Master workflows at 3a1452f:** all green (check, test, docs, protocols, sigrok, faults; magic 50564369002 and pdn_check 50564372178 by dispatch). Local master fast-forwarded to it.
- **Merged** master into s3b (no `src/`, `info.yaml`, `macro/` change) and s3b into s3a (twice; conflicts in BUGS, DECISIONS and check_all.sh, both sides kept).
- **magic 50564369002:** 116,528 markers on master's 50211168011 and 116,526 on 3b's 50219179772, all inside the three macro boxes.
- **pdn_check 50564372178:** both jobs pass 1 at 0 problems, pass 2 connected at 0 problems, the cut rail refused. The "exit code 255" in each job was the informative IRDropReport step failing with PSM-0069 on VPWR, as D-065 expects, under `continue-on-error`. No job had failed, so the run's success was right; but the step hid any other failure too. BUGS 129: the step now checks that its failure is exactly that and fails the job otherwise (checked on all 13 jobs of 50211167904 and on three altered logs).
- **AREA:** keyer-s3's own evidence run 50024157234 had never been logged; it and master's confirmation 50211168011 are equal in every figure. 3b's 50219179772: setup +9.182 / +7.210 / +2.767 ns, 76.2%, slew and cap 0, LVS 0, precheck 10/10, gl_test green: the layout part of the merge rule is met.
- **Mutation (BUGS 130):** the baseline `ser` proof took 1,713 s on a runner against a fixed 1,800 s limit, so 15 of 16 shards failed twice. `mutate.py baseline` now proves the unmutated design once (7,200 s per check) in its own job; the shards read the file (`run --baseline`, refused if it does not cover the shard). Rerun: 50898517842.
- **Check (BUGS 131):** the cocotb steps compared with a hard-coded 100 against 102 tests. `scripts/cocotb_results.py` derives the expected tests from the test files and names what is missing, extra, failed or skipped. s3a's hard-coded 108 was wrong as well (110 tests).
- **D-094** recorded: keyer-s4 after the runs; one gds for 3a; 3c dropped; die art by 12-23; freeze 12-27; the repo move and its gate (also in HANDOFF's standing instructions).
- **In flight:** check 50898529397, mutation 50898517842, pdn_check 50898529720 on s3b 00a4941; the tools suite on s3b and 3a's formal on s3a, locally.

## 2026-12-22, session 13 continued: QA's eleven items, the day-one kit, repo-move preparation

- **D-095** (Ahan 12-21): two subagents, the QA session on `qa`, one machine for three sessions, the second subagent on repo-move preparation and then the day-one kit.
- **QA's list** (origin/qa, read 22:30 UTC 12-21 and 00:30 UTC 12-22): eleven items, all where the spec was silent or contradicted itself; the RTL is unchanged for all of them. D-096 (SEMANTICS 0.12.1: H1, S1, S2), D-097 (0.12.2: H2, H3, S3, S4, S5; H3's default put to Ahan, Questions 5), D-098 (0.12.3: S6, S7, S8, and the model's Q49, Q50; the IMEM_DATA address rule taken from the RTL). BUGS 132-139, 145-148.
- **Golden model** (qafix-model, golden-model subagent): follows 0.12.1 and 0.12.2 in both tile kinds (f858efc, bca1184); 25 new directed cases, 10 of which fail on the previous model; found BUGS 145 (the 512-word model wrote CAP_CFG byte by byte). pytest tools 2871 passed, 117 skipped, 1 failed (test_melody's wall-clock deadline under load, BUGS 144; also fails before the change). qafix pushed at bca1184 for lockstep in CI (test 50938265272); 0.12.3 in the model is in progress.
- **Repo move** (branch `repomove`, local): scripts/repo_move/ (history builder, tidy, gates a-d, milestone list of 44 commits, runbook); dry run in a scratch repo: gate a passes, gate d lists the old hashes and run ids still to rewrite, gate c fails only on the old pdn_check annotation (BUGS 129). Defaults under Questions for Ahan 4. Nothing pushed.
- **Day-one kit** (branch `dayone`, local): BUGS 140-144 (keyerhost under MicroPython, info.md's PCs, `--core` restoring the tile select, info.md's ISA, test_melody's flake); docs/DAY_ONE.md checked by `tools/dayone/run.py --check-doc`; the board half of keyerhost imports in 157 KB (was 295 KB). Defaults under Questions for Ahan 6. Merges after keyer-s4.
- **In flight:** check 50898529397 and mutation 50898517842 (s3b, 12 of 16 shards done, all green so far); qafix's test, check, protocols and faults runs; golden-model subagent on 0.12.3.
- **Mutation 50898517842** (keyer_ser, keyer_capture, keyer_tile; shards 12 and 13 hit the 300-minute job limit one mutant short, those two run locally): 1,159 mutants, 1,138 killed, 21 equivalent, 0 survivors after review. tile-afb2e253 and tile-d4e5e28c (the capture engine's ser_tx_we / ser_cfg_we tied 0) were a test gap: SEMANTICS 15.9 (c) defines the cycle, and test_s3b_group7_apply_held_by_sertx_and_sercfg (4019de5) kills both. capture-a847da02 and capture-9daf9b76 proved equivalent by the reset-sequence miter (2b2e264); ser-8872db12 and ser-dfd965b3 passed all tests and the ser proof, then were proved equal at module level. No src/ change.

## 2026-12-22, H3 fix in the RTL (rtl session, branch h3-rtl, from 931ead2)

- **RTL (D-100, SEMANTICS 0.14 9, 10.3, 17.8, 19):** `keyer_core.v` and `keyer_s0_core.v` fetch at the next slot's thread's PC as it stands after a host PC write applied in that cycle (`fetch_hw`: that thread's `host_pc_we` and not running). One 2:1 mux per address bit after `pc_oth`; its selects come from flops. BUGS 154. Yosys area (IHP typ liberty, hybrid NCORES=3 MEM512=1, SRAM black-boxed): 496,554 -> 497,326 um2 (+772, +0.16%); per core +115 um2 (512 words), -78 um2 (256 words, ABC noise).
- **keyer-s0 copy:** `formal/legacy_s0/make.sh` applies `formal/legacy_s0/d100.patch` to `keyer_s0_core.v` after the rename (`--check` compares with tag + rename + patch; `--tag DIR` writes the tag's tile without it).
- **Formal:** `legacy_s0/equiv.sh` (gold = tag + patch, exact): 5724 of 5724; with the mux taken out it fails at the SRAM read register. New `legacy_s0/fix.sh` (that tile against the tag as tagged, under D-100's one assumption; shared-memory miter, k = 1): prove PASS 70 s, bmc 20 PASS; selftest: without the assumption the induction fails on exactly the race, a mux that also redirects a running thread fails. `lineage_s1.sh` now compares with the tag as tagged and assumes constraint 8 (A10): prove PASS 80 s, bmc 24 PASS 262 s; selftest 3 of 3 fail as expected (two mutations, no A10). `run_core_pdr.sh` with new F1 (2.1: a running thread's word was fetched at its PC as it now stands): proved; fails in frame 3 without the mux. `equiv_core.sh master`: 596 of 605, the 9 unproven points the 9 `fetch_addr` bits (intended; `EQUIV_REF=none` on this branch until it is merged).
- **Tests:** `test/test_h3.py`: default build 2 pass 1 skip, hybrid 3 pass; on 931ead2's sources the race case fails with A's pin (tile 0, byte 1, tile 1). `test_host` 7 of 7 pass. Lockstep untouched. check_all's skip counts: default 3 -> 4, NCORES=3 1 -> 2 (the 256-word case), hybrid 1.
- **Timing:** `fetch_addr` was 2 cell levels from flops (a22oi, inv); now at most 5 (the select: nor2b, a22oi, nor2, then nand2, o21ai), the `pc_oth` data path 2 + 2, all inputs flops, before the tile's port mux and the SRAM address. The evidence gds's STA is the check.
- **Not run here:** the full cocotb suites, the mutation run on the changed cores, gds (no push).

- **H3 assembled on `h3`** (SEMANTICS 0.14 931ead2, model e59b620, RTL 0f18d63..22f8509, mutation tooling 6aa57a0..d249eab). Lockstep: default 101 passed, 4 skipped; NCORES=3 103 passed, 2 skipped; NCORES=3 MEM512=1 104 passed, 1 skipped; model files 410 passed. QA's reproducers (origin/qa eea8167) replayed on QA's harness built from h3: h3_pc_start_race, h2_long_read, h2_long_read_s0, cov_extra_bytes, h1_irqen_e3 all agree; h3_pc_start_race diverges (cycle 11,618) when the two cores are put back to qafix's, so the replay sees the race. Red team 5's race test as on origin/qa still states 0.12.2 (the old word runs) and fails only on that assertion (thread 1 runs SET 19 at the written PC, uo[3:2] = 10); with that one expectation changed to 0.14's text it passes, 2 of 2. QA to update its expectation. BUGS 156 is unused (numbers were handed out across branches).

## 2026-12-22, mutation run 51012965098's survivors (branch h3-kill, from h3 384d9a0)

- **Run 51012965098** (h3, `src/keyer_core.v src/keyer_s0_core.v`): 63 survivors (7 + 56) and 20 mutants without a result (three shards at 300 minutes). All 63 were test gaps (BUGS 161): case items mutable only since BUGS 158, never executed with an observable result, and in the hybrid no directed test on tiles 1 and 2.
- **`test/test_mut_tiles.py`** (new, in the Makefile's module list): five lockstep tests on every tile at once (CORESEL = all, one program, `test_keyer_n.LockstepN`): ALU, flags, branches, RDS, timer, reserved pin 24; INB and INW with the uio pads and CS_n low during an MCID read; soft reset, host RUN = 0 and STOP inside a DELAY; the DELAY count under a word the capture rewrites and while blocked. Unmutated: 5 of 5 pass in the default, `NCORES=3` and hybrid builds (about 20 to 32 s each).
- **Kills verified locally** (a helper applies each mutant with `mutate.prepare` and runs the module in the mutant's build): all 63 survivors fail it; 18 of the 20 without a result too; `s0_core-7b12cd72` fails the existing `test_ser` drop tests (LINEAGE-MISMATCH at MISO; they pass unmutated in the hybrid); `s0_core-bca7826d` (`dbg_retire`) is proved by `yosys_equiv` at the 256-word tile's top (36 s). No RTL bug; `src/` untouched.
- **`only` input** for `.github/workflows/mutation.yaml` and `mutate.py` (BUGS 164): `--only` is sharded, `report --expected --only` expects exactly the ids. YAML parses; the 83 ids spread over 16 shards once each; the report on 51012965098's rows names the 20 without a result.
- **Next:** dispatch `mutation` on h3 with files `src/keyer_core.v src/keyer_s0_core.v` and `only` = the 83 ids (listed in the session's report) once this branch is merged.

## 2026-12-22, session 13 continued: D-101 to D-103, 3a dropped, H3's evidence, the repo-move redaction

- **Runs read with `gh run view`** (Ahan, D-101 1; the background watcher had never fired: zsh passed its eight ids to `gh` as one argument, 404 hidden by `2>/dev/null`, BUGS 160; watchers now list ids literally and keep stderr). integ check 51012040872, master check 51011337720 and gds 51011337558, h3 gds 51012864700 and check 51012864666, 3a gds 51012175389: green. 3a check 51012175450: failed (Verilator UNOPTFLAT on keyer_crc.v:37). H3 mutation 51012965098: cancelled with 63 survivors and 20 mutants unrun.
- **D-101:** 3a dropped (no more runs on s3a); master fast-forwarded to integ (b44613b, no src/ change); early freeze on the H3 commit after mutation and QA's gate; keytiming T1/T2; the README; the repo move approved (row 46 dropped, H3 = keyer-s5 with rtl-freeze, one commit).
- **H3 evidence:** gds_report 51012864700 (75.9%, setup +9.517/+7.617/+2.079 ns, slew/cap 0, LVS 0, gl_test green), Magic 51153295665 (116,527 markers, 0 outside), pdn_check 51153302734 (connected, 0.467/0.421 mV); AREA entry, both run lists. Survivors killed by test_mut_tiles (subagent, h3-kill, BUGS 161, 164); rerun of the 83 with `--only`: mutation 51169572527; check 51169538899 on c42992b.
- **D-101 4:** S10 in SEMANTICS 0.14.1 (section 19); keytiming T1/T2 (subagent, branch kt, BUGS 162-163, D-103): keytiming tests 396 passed, 2 skipped, 10 xfailed; three fw files now fault on JMPR and go to the firmware session (Status).
- **D-102** (Ahan): no comparison with other entries in the new repository. `scripts/repo_move/redact.py` (21 rules, every one used), applied by tidy.py and build_history.py; `gate_entries.py` in gate (d) searches every file of every commit. Scratch build from h3 a7f5d3d: 47 commits, every tag's src/ identical, nothing outside the credits (HANDOFF question 7). SUBMISSION and the README draft without superlatives. Branch `repomove` stays local.
- **README draft** (D-101 5) on branch `readme`: placeholders for Ahan's first paragraph and the account of how it was made; nine `[re-count]` marks for QA's NUMBERS pass on the frozen tree.
- **In flight:** mutation 51169572527 and check 51169538899 on h3 c42992b. Then the freeze (merge h3 into master, tags keyer-s5 and rtl-freeze), the full campaign, the README numbers, the repo-move dry run.

## 2026-12-23, session 13 continued: the freeze

- **H3 mutation:** rerun 51169572527 of the 83 (63 survivors, 20 without a result): 82 killed, 1 equivalent (top level, `dbg_retire`), 0 survived. protocols 51169539046 and check 51169538899 on c42992b failed on `test_judge_usb_hid_keyboard`'s fit test, which runs `--check-timing` (BUGS 167: the kt merge's search for callers skipped `tools/judges/`); fixed in ff7279b, where check 51201942231 (pytest tools, cocotb default, NCORES=3 and hybrid: 111 tests each, 0 failed), test, protocols and faults are green.
- **Freeze (D-101 3):** master fast-forwarded to h3; annotated tags `keyer-s5` and `rtl-freeze` on ff7279b (src, info.yaml, macro identical to gds 51012864700's 384d9a0); the 12-11 freeze re-tagged `freeze-2026-12-11` and `rtl-freeze` moved (Q1's approved default). The 24 runs the tag pushes started were cancelled as duplicates. QA's gate and farm passed on this src tree (qa e0184d6).
- **Full mutation campaign** on rtl-freeze, 3,111 mutants split so each run fits the 300-minute shard limit: 51237659057, 51237673114, 51237686716, 51237699989.

## 2026-12-23, D-104 1: netlist equals RTL (subagent, branch lec, from master 208d0fb)

- **`formal/lec/run.sh NETLIST`** (Yosys, `formal/lec/README.md`): gold is `src/` with `SYNTH_PARAMETERS` (NCORES=3 MEM512=1), gate the netlist with cell models `formal/lec/cells.py` makes from the PDK's own simulation models (fetched at the run's `pdk.json` commit e73adb40, not vendored; FACTS S93, I11-I13), each compared with the PDK's in Icarus (`check_cells.py`: 52 cell types, 0 differences). SRAM macros black boxes; both sides cut at flops and macro pins and every cut point proved (`equiv_simple -undef`; the RTL's x is a don't care, the inputs defined).
- **Freeze netlist (gds 51012864700): EQUIVALENT.** 4,952 of 4,952 netlist flops paired (4,904 by an RTL name of the net they drive, 48 FIFO read-address registers with no name by simulated function); the RTL's other 160 flops are pad synchronizers synthesis merged, each a proved obligation; none removed as constant. 15,312 of 15,312 points (d, c, r of every flop, 272 macro pin bits, 24 outputs, 160 obligations). Yosys recoded the serializer's `tx_state` one-hot in each tile: the gold side gets the same recoding and step 2b proves it on the whole RTL by induction (`equiv_make -encfile`, 8,966 points). Runtime and memory: VERIFICATION 6d.
- **Planted bugs** (`formal/lec/plant.py`): invert (tile 1), swap (crossbar gate reading tile 2's level), reset (tile 0 flop on `rst_n`), reroute (crossbar `pass[72]` to `pass[73]`), cut (tile 1 SRAM `A_ADDR[3]`) all fail with the changed point named; the control `commute` (NAND inputs swapped) passes.
- **Workflow `lec`** (new; template workflows untouched): after every successful `gds` run (`workflow_run`, FACTS G5) or by hand with `gds_run`; one matrix job per case (the netlist and the six mutants), RTL at the artifact's `commit_id.json` commit (must equal the run's head), yowasp-yosys 0.71, Icarus 13. Not run on GitHub yet: it triggers only from master.
- On the way (in the tool, before any commit): a joint "constant" hypothesis for flops that only hold together accepted the tile 1/2 synchronizers as constants and gave 1,014 false differences; fixed (greatest fixed point; the proof had refused them, as designed).
- **Not done here:** `pytest tools/` and `cd test && make` not rerun (no file under tools/ or test/ changed); no DECISIONS entry (choices in the report).
## 2026-12-23, D-104 item 2: the whole suite at gate level, and timing simulation (branch glcov, from master 208d0fb)

- **Pads-only lockstep** (`test/keyer_tb.py` `PadLockstep`): at gate level (and with `make KEYER_PADS_ONLY=1` on the RTL) `Lockstep` and `test_keyer_n.LockstepN` become a comparison of all 24 output pads, every cycle, with the pin-level chip model `keyersim_n.KeyerN(tile_hosts=True)` (MISO not compared in the two cases SEMANTICS leaves open, counted), plus an end-of-test SPI read of CTRL, STAT, both PCs, LEVELS and PINOUT under the same comparison (`audit`, from `test.lockstep_firmware`). The `skip=GL` of 72 tests in 21 modules removed; `test_xbar2`'s XOR test, `test_h3`'s race tests and `test_mut_core`'s macro test reworked to need only the pads (or, for the macro test, the SRAM instances' pins), and `test_keyer_n`'s N3 tests run on the netlist (the three-tile chip). At gate level 109 of the 111 tests run; `test_x2_loop_every_j_and_q` (a tile's `ui_in` has no pad) and `test_n8_...` (eight-tile build) skip with a reason. The RTL run keeps its internal comparison.
- **Timing simulation** (`test/sdf_delays.py`, `tb.v` `GL_TIMING`, Makefile `GL_TIMING`/`GL_NETLIST`/`KEYER_CLK_PS`): Icarus's `$sdf_annotate` is unusable on this flat netlist (an eighth of the typical SDF in 20 min, then an abort; FACTS V3), so the script writes each corner's IOPATH and INTERCONNECT delays into the netlist as delayed assignments, times its own paths (slow: input 7.34, output 8.47, register 14.41 ns; agrees with signoff STA, FACTS V7) and clocks the DUT on the 60 MHz test clock delayed so both pad sides keep the same margin (0.43 ns at slow). No timing checks (Icarus has none, FACTS V1).
- **Workflow** `.github/workflows/gl_full.yaml` (new; input `gds_run`): `plan` (test/gl_shards.py, 12 shards by RTL cycles), `delays` (the three delay netlists from GDS_logs, path report in the summary), `gl` (zero-delay shards), `timing` (3 corners x 3 groups), `report` (test/gl_report.py: every test of the suite exactly once, counts per corner). Not pushed, not dispatched.
- **Local results:** RTL default build 111 tests: 107 passed, 4 skipped, 0 failed (as before plus the new tests); hybrid `NCORES=3 MEM512=1` 111: 110 passed, 1 skipped (N8), 0 failed. Pads-only on the hybrid RTL (`KEYER_PADS_ONLY=1`, before the audit existed): the 91 tests of the 17 other modules pass; the whole suite pads-only with the audit: 109 passed, 2 skipped (the gate-level two), after BUGS 172 (the pads-only `test_h3` setup left tb.v's lineage comparison on and its `$fatal` ended the run). `python3 -m pytest tools/ -q`: 2922 passed, 112 skipped, 13 xfailed. Gate level, zero delay, freeze netlist: `test_xbar2`, `test_h3`, `test_mut_tiles`, `test_keyer_n` 18 passed, 2 skipped (2,378 s); `test_lockstep_alu_and_branches` and the macro test pass. Negative checks: a model pad flipped at cycle 1500 and a model PC one word off both fail; every slow delay x1.5 or x2 fails `test_lockstep_alu_and_branches`. Timing subset (13 tests in 4 groups): 13 of 13 pass at fast, typ and slow.
- **Next:** push `glcov`, dispatch `gl_full` with `gds_run` 51012864700, put its counts in VERIFICATION row 7 and 7b.

## 2026-12-23, D-104 item 3: one front page (subagent, branch frontpage, from master 6f9c384)

- **Merged** `origin/readme` (fde73b6, README draft; no conflict) and `origin/fw` (494d3df; one conflict, README.md: the readme branch's structure kept, fw's quickstart and playground lines under "How to try it"). The merge changes nothing under `src/`, `info.yaml` or `macro/`. fw removes `fw/hdcp.s` and its judge (licence), so the README's protocol counts are fw's (105; tier 2 59 of 60), as QA's NUMBERS D10 asks.
- **README:** headline numbers after the cleaned-up-release sentence; every `[re-count]` replaced from QA's NUMBERS on qa 18831a8 ("Re-count on the frozen tree": S3 75.9 %, S4/S7/V22 slacks and checks, V8 111 tests, Q1 7.75e9 cycles, PG5 105 and 59 as on fw), AREA's run 51012864700 and VERIFICATION 6d/7; left `[pending: mutation]` (2), `[pending: gate-level]` (3), `[pending: netlist-equivalence]` (1). Limitations rewritten: what ran on the Tang Primer 25K (the single-tile chip's FPGA build, 2026-12-14 and 12-15, BENCH 2 and 4), the serializer's CRC-5/16/32 against the dropped general CRC unit, HDCP withdrawn for its licence (FACTS_PROTOCOLS KT27.29); no D-, F-, BUGS ids or stage names; no "only".
- **docs/EVIDENCE.md** (new): every README claim, its value, the command or workflow and file that checks it, where it is recorded.
- **Contradictions:** "no board has run the design" fixed in info.md, SUBMISSION (two places), VERIFICATION (section 7 and "What no layer covers yet"), both FPGA READMEs; VERIFICATION's H3 bullet names the freeze's layout run; isa.md's heading frozen 2026-12-23. info.md without DECISIONS ids or stage tags; factory ids out of the quickstart's and playground's doc lines.
- **Site:** `tools/build_site.py` read README's old "IHP 130 nm" (BUGS 180) and QA's files of 2026-12-22; it now reads qa 18831a8 (frozen chip 7,754,721,775 cycles, 0 divergences; red team as finding counts; open bugs none) and shows no ledger ids or stage names (new test). `site/index.html` rebuilt, links at f97de76 and 18831a8 (365 links resolve with git show).
- **BUGS 180-182:** the site regex; D-102's empty body in DECISIONS (not fixed: append-only); uart.s is 43 words since fw e732328 and info.md, DAY_ONE.md and the dayone script said 37 (fixed; `--check-doc` passes on both docs).
- **Checks:** `pytest tools/test_build_site.py tools/test_quickstart.py` 26 passed; `tools/dayone/run.py --check-doc` on info.md and DAY_ONE.md PASS; a relative-link check of every edited page, 0 bad. Not run: the full suites (another session on the Mac) and the TT docs action (no local tooling). Master's `gl_full` 51327918358 failed in 1 min 27 s (the hardware session's). Nothing pushed.

## 2026-12-23, the freeze campaign's fifteen survivors and errors (subagent, branch mutrev, from master 60c5f25; no src/ change)

- **Read:** campaigns 51237659057 (core, isa, fifo, imem, top) and 51237699989 (host, capture) on rtl-freeze. Fifteen to judge: ten `keyer_host.v` reset values (lines 252, 254, 257), `imem-5aba7c96`, `top-3dddaa96`, three `top-` errors. None is a test gap and none an RTL bug: no new cocotb test.
- **BUGS 176 (tool):** the program memory stand-ins of `yosys_equiv` and the reset-sequence miter (and `miter_cex.py`'s bench) still had the 256-word memory's 8-bit address, so neither compared address bit 8 (Yosys: "Resizing cell port ... from 9 bits to 8 bits"); a fault inverting bit 8 on every access was `top`-equivalent and miter-`proved`. Fixed (9 bits, 8 for `keyer_s0_imem`), with a width test and the bit-8 fault as a control in both control tests (4 passed, 323 s). No recorded verdict depended on it: the 25 top-level equivalents of the four campaigns are on lines that do not reach the address, and the documented miter rows were proved again with the fix: all 19 still in the sources (capture-9daf9b76 left to its rerun) proved, 10 to 19 s of proof each (six after a 300 s pdr timeout, by `scorr -F 2`, as session 8 proved them), 0 counterexamples.
- **Host, ten:** eight proved by the fixed miter (13 to 15 s each): `run_we`, `run_val`, `rst_pulse`, `pc_we` (old rows' mutants under new ids, the reset lines gained `pc_hi` and `buf_idx` in 2be68ff), `pc_hi`, `buf_idx` (new), `rep_cfg_we`, `rep_buf_we`. `imem_re` and `imem_lo`: pdr no verdict in 600 s, reason rows as their old ones (SEMANTICS 10.3, 10.4, D-038 answer 4).
- **BUGS 177:** the old `rep_cfg_we`/`rep_buf_we` rows' ids (`host-925dfa28`, `host-d51d82cf`) moved to the identical else-branch clearing line when 2be68ff edited the reset line; that is a real fault, killed by `test_capture_registers`, which the rows would have called equivalent had the kill stopped. Rows retired; `report` now fails on a killed mutant either table lists.
- **`imem-5aba7c96`** (`A_BIST_ADDR` 9'd1): reason only (macro), the 512x16 CDL traced: bit 0 reaches only BI of `XDFF<0>` in `COLDEC2`, a DFNQMX2IX1 with BE = `A_BIST_EN` = 0. **`top-3dddaa96`** (crossbar `rst_n` = 1): reason only: `xs` differs only in cycles 0 and 1 and is read only through a passed-through pin; PASS resets to 0 and needs a host write (18, 18.4).
- **`top-1d19c585`, `top-b7a01afc`, `top-c3aabb30`** (`(NCORES > K)` inverted, `<=`, `>=`): invalid designs, not a compile-check defect: each generates a tile slot K >= NCORES wired outside the buses; Icarus refuses (four errors) and Verilator -Wall fails (SELRANGE) at every NCORES < 8, default, hybrid and chip; they compile at NCORES=8. D-107: `report` counts a listed compile failure as `invalid` (tools/mutate_invalid.md, compiler message and reason), outside the score; a test compiles every listed mutant.
- **Report** over the four campaign files with these tables: 3,109 rows, 0 survived, 3 invalid, 1 error (`capture-9daf9b76`, rerunning in 51324891520 with ser-dfd965b3 and ser-8872db12, which have no row yet).
- **Not run:** the full `pytest tools/` and `cd test && make` (CI runs them; only tools/test_mutate.py was run: its yosys controls, and the fast tests at each commit's state). `docs/mutation_full.jsonl` and VERIFICATION not updated for this campaign (after the reruns). HANDOFF left to the session that merges this branch.

## 2026-12-23, receive tolerance as evidence (subagent, branch rxtol, from frontpage 8d6d247; no src/ change)

- **Harness** from the review (REVIEW 3b, branch review, db6833f) in `test/rx_tolerance/` (rxsim.cpp, rx_dut.v, replay_tb.v, build.sh against `src/`, which equals keyer-s5 for the four files). Two changes, both for portability: the uniform and Gaussian draws written out (libstdc++'s `normal_distribution` gives different values from libc++'s; checked with g++-16), and `-ffp-contract=off`.
- **Test** `tools/test_rx_tolerance.py`: 98 boundary rows (66 on keyer_ser: 10BASE-T offset and four jitter models at 0 / +-200 ppm, USB offset and jitter; the 32 USB rows again on keyer_s0_ser) and 11 Icarus replays. 109 passed in 22 s; every first-failing point has the review's failed-frame count. Skips without Verilator (fails with `KEYER_RXTOL_REQUIRE=1`).
- **Workflow** `rx_tolerance.yaml` (new; latency.yaml's changed-paths pattern). Not run on GitHub yet (not pushed).
- **FACTS** U25, U26 new (USB 2.0 fetched again: 500 ppm host rate; Table 7-10 receiver jitter), U1 re-read; E15 new, unverified (802.3 14.3.1.3.1 13.5 ns via S5); E1 still unverified (IEEE: 403 / 418).
- **Docs** `docs/RX_TOLERANCE.md` (new), VERIFICATION layer 11. Finding to carry: on S5's per-edge reading of 802.3's 13.5 ns the 10BASE-T receiver falls short (17 ns between edges loses frames); on an edge-to-edge reading it passes with 3 ns.
- **Not run:** the full `pytest tools/` and `cd test && make` (only test files and docs changed; this file's tests and tools/test_build_site.py, tools/test_quickstart.py were run).

## 2026-12-23, session 13: BUGS 186-189, gate level filled, the independent review's findings (D-108)

- **Gate level (D-104 2):** gl_full 51331694891 ran the two D-106 exclusions anyway (a cocotb filter overrides skip; BUGS 186, fixed in test/gl_shards.py `NOT_AT_GATE_LEVEL`); 51353047701 failed one test that read program memory an earlier test left (BUGS 189: test_mut_core's capture-queue test and test_n3_front_end_lockstep read the word after their range; both now write it; `KEYER_POISON_IMEM=1` and the new `poison` workflow run the whole suite with memory poisoned: 107 passed, 2 failed before the fix, all pass after). gl_full 51370192306 on 4969f4d: 109 of 109 pass, 2 not run with reasons, SDF timing 13 of 13 at fast, typical and slow.
- **Premove (P1-P5)** fast-forwarded to master fe2463a (BUGS 187, 188); six stray cocotb result files of 4969f4d removed (2e6e047).
- **D-108 1, the review's 41 findings** (docs/REVIEW.md part 4 on branch review, not merged), each checked against the frozen tree on frontpage: fixed on frontpage: 3 (CRC, already), 4 (the I2C NACK was by a third tile on a shared bus, not pass-through), 5 (CAN: no error counters or bus-off), 6, 7, 18 (isa.md: versions 4 and 3, tile table, front-end registers, 7.5 / 10 Mbit/s not 15, checked with --check-timing), 9 (all 129 programs pass the timing check, 77 waivers), 10, 11, 12, 13, 15, 16, 17 (a rate per program; the I2C controller's Fast-mode timing is not checked by any test, FACTS P6), 21 (credits), 22, 23, 24, 25, 26 (SUBMISSION, VERIFICATION, AREA to run 51012864700 and recounted on this tree), m1-m7, m10, m11, m13, m15; already fixed on frontpage before: 1 (except Ahan's two sections and mutation), 2 (HDCP), 14 (FPGA runs), m3; m12 by .gitignore; for the firmware session (HANDOFF): 8 (quickstart at 60 MHz exits 2, confirmed), m8 (PROTOCOLS.md), m12's cleaner fix; 19 (info.yaml) in the repo move's tidy (repomove b5d2dde); 20 and m14 by the repo move's own runs and markers; m9 (datasheet length) reduced, not shortened.
- **D-108 2:** receive tolerance as a test (subagent, rxtol, merged into frontpage): every frozen figure of the review reproduced (109 cases, 22 s); FACTS U25, U26 fetched; 802.3 not fetchable (E1, E15 unverified); README results line and a 10BASE-T jitter limitation.
- **Checks:** test_build_site and test_quickstart 26 passed; dayone --check-doc docs/info.md PASS; test_rx_tolerance 109 passed; tidy on a clone of frontpage changes only info.yaml's description line. **Not run** locally: the full `pytest tools/` and `cd test && make` (master's test, poison and gl_full ran them on 4969f4d; the merge of frontpage will run them again).

## 2026-12-23, session 13 continued: front page on master, the mutation campaign settled, the timing theorem (D-109)

- **Master:** frontpage merged (8770408); all 11 workflows it started green (check, test, poison, protocols, sigrok, docs, faults, dayone, latency, playground, rx_tolerance's first GitHub run). The superseded check on 4969f4d cancelled.
- **Repo-move dry run** on master: the first attempt (8770408) stopped in tidy.py (`docs/RX_TOLERANCE.md` not in MAPPING; placed in verification), the second in gate (d)'s entries search (README: a credit naming another entry's repository, "most", "only"; fixed on master bc21cf6: the credit points to docs/AREA.md, where D-102 keeps the names). Third, on bc21cf6: gates a (795 files), d and b's history checks PASS; runbook updated (repomove 7c43ad7, local; evidence_runs.tsv gains gl_full; old_runs.tsv fetched again, 1,500 runs).
- **Mutation:** rerun 51324891520: `ser-8872db12` equivalent, `capture-9daf9b76` survived (raw; its row in tools/mutate_equivalents.md, miter-proved, makes it equivalent), `ser-dfd965b3` a formal timeout; that one run locally on ff7279b with a 30,000 s limit: equivalent at module level, 2,624 s. The 3,111 (default files and keyer_s0_core.v): 2,997 killed, 59 proved equivalent (34 module level, 25 top level), 52 equivalent on a written reason, 3 invalid, 0 survived, 0 errors. The 367 of keyer_tile.v, keyer_front.v and keyer_xbar.v are not in that campaign; their last runs (49748015805, 50898517842) were on files equal to the frozen ones but at earlier commits, so they run again on rtl-freeze: 51423160652, running. `[pending: mutation]` not filled yet.
- **D-109, the timing theorem:** branch `proof` (formal/timing/, docs/PROOFS.md; nothing under src/, info.yaml or macro/) merged onto master. Rerun here with native Yosys 0.71: `run.py` 14 of 14 PASS for every depth (70 s); `run.py --bugs` 24 runs of 11 bugs, every one a counterexample (98 s); `trial.sh` the same verdicts, depths and frames as PROOFS.md. New workflow `timing_proof` (both commands on a push that touches src/ or formal/; tools from the OSS CAD Suite, since the pip Yosys has no yosys-abc). `trial.sh` reads the checkout's fw/ (was origin/fw). README: the theorem in three sentences after the numbers, its limits as PROOFS.md states them, the trial as a demonstration on three programs; EVIDENCE: a "timing theorem" section at the top. PROOFS.md's progress table and branch notes reworded; results and limits unchanged.
- **Not run locally:** the full pytest and cocotb suites (CI runs them on the push).

## 2026-12-23, session 13 continued: the mutation campaign closed (BUGS 190), timing_proof on GitHub

- **BUGS 190:** run 51423160652 (keyer_tile.v, keyer_front.v, keyer_xbar.v on rtl-freeze) left 29 front and crossbar survivors that 49748015805 had reported killed by BUGS 123's flaky test; the tool had judged both files in the two-tile build, where the three-tile tests are skipped. `tools/mutate.py` CONFIG now runs them in the chip build (2d92177, test_front_end_and_crossbar_run_in_the_chip_build). Run 51449484427 (master 2d92177, src identical to rtl-freeze) reran the 29 there: 11 killed by test_n3_front_end_lockstep (CORESEL and IRQSRC byte gating), 18 survive, all reset values.
- **The 18:** one row each in tools/mutate_equivalents.md (new section). Synchroniser resets as keyer_host's rows (c6659575, 3095941f, 646c02e9, 6c196bbf), with SEMANTICS 10.1's SCK-low-at-CS_n-fall for the rise the sck mutant would miss; receive resets: is_write, hit, rsel written by every command byte before any read; load_pending = 1 loads rd_byte at data_idx 15, which is 0 for every register; shift_in's reset bits shifted out before done2; sel_next's reset never read; sel_pend stuck after the first CORESEL repeats the same assignment; the crossbar's xs as top-3dddaa96. Reason only (Keyer-N files are outside the miter).
- **A mistake of mine, caught:** a scratch file I had taken for 51423160652's result was an older run's rows (from before test_s3b_group7_apply_held_by_sertx_and_sercfg), which showed tile-afb2e253 and tile-d4e5e28c surviving. The run's own log and artifact say killed by that test, and the mutant run by hand (current and rtl-freeze test trees) fails it at cycle 2871. Nothing in the repo used the stale file.
- **Final:** 3,478 mutants, 3,340 killed, 0 survived, 135 equivalent (34 module level, 29 top level, 72 on a written reason, 28 of which carry a miter proof from an earlier campaign on the same line), 3 invalid, 0 errors; `mutate.py report docs/mutation_full.jsonl --expected` names no mutant without a result. `docs/mutation_full.jsonl` replaced (3,478 rows). Filled: README (twice), EVIDENCE, SUBMISSION, VERIFICATION layer 8 and section 8. BUGS 190's last column records the outcome.
- **timing_proof** on GitHub (51448354790 on 445cc0c, 51449464513 on 2d92177): 14 of 14 PASS, every one proved for every depth, and the 24 planted-bug runs all caught, with the OSS CAD Suite's Yosys and z3. The other runs of both pushes green; check still running when this was written.
- **repomove** 5715d65 (local): evidence_runs.tsv lists every mutation run the docs cite.

## 2026-12-24, session 13 continued: CI of the mutation fill, the third repo-move dry run

- **CI of e1bffc6 (the mutation fill):** every run green: test, docs,
  protocols, sigrok, rx_tolerance, latency, timing_proof and check
  (51478750325, 4 h 11 min; gl_catalogue skipped by its paths). The two
  older checks (51448354861 on 445cc0c, 51449464499 on 2d92177) also ended
  green.
- **Repo move, third dry run** (branch `repomove`, local, efa1e03; scratch
  `rm7`), on e1bffc6 with a fresh clone and `old_runs.tsv` refetched
  (1,552 runs). tidy.py stopped at first on `docs/PROOFS.md` (D-109), not
  in MAPPING, as it is meant to; placed in verification, it exits 0 (121
  files moved, 0 links broken). build_history.py: 47 commits, every tag's
  `src/` identical to its old tag's, rows 1 to 46 identical to the
  2026-12-23 map. rewrite_refs.py: 626 tokens, 14 marker keys. Gates a
  (807 files), d (entries included) and b's history checks (legacy_s0
  5,724 of 5,724, keyer_core 605 of 605, 4 min 41 s) PASS.
- **Found by the dry run:** the docs now cite seven mutation runs, and the
  runbook's fill named only two. The runbook now lists all seven
  dispatches with the old runs' `files` and `only` inputs, read from their
  `baseline` logs, and every key the fill needs (gl_full was missing too).
- QA (qa 30fcf6c): open bugs none.
- Not run: local pytest or cocotb (no code change since the green suite of
  2026-12-23 on the same tools; CI's check and test ran them on e1bffc6).

## 2026-12-24, session 13 continued: D-110, QA's red teams 13 to 15

Ahan's D-110: QA's red teams found holes in the evidence, not the chip.

- **Claims first (item 5, 9a4607c):** README, EVIDENCE, PROOFS, SUBMISSION
  and info.md cut back to what was shown. gl_full 51370192306's own result
  files read: 109 gate-level and 39 timing passes, none skipped or errored.
- **C1 to C4 (9cf589a, d8d656c; BUGS 192):** keyerasm writes `-o`/`-l`
  before `--check-timing` returns; README install block with a venv and
  QA's measured times; micropython package; C4's wording points. The two
  "Ahan writes this" placeholders are Ahan's.
- **P1 (706d217; BUGS 191):** QA's tile_glue.sv, pins_exact.sv and Q_R
  block as six tasks; QA's ten missed bugs as `rt13_*` planted bugs.
  Locally: run.py 20 of 20 PASS (86 s), --bugs 44 runs all caught (135 s),
  trial.sh unchanged. Includes now by absolute path (QA G11). PROOFS.md
  "Status, 2026-12-24" lists what is still not proved (other pin-writing
  instructions' exact cycle, the memory address path, host decoding).
- **P2 (subagent, cherry-picked 8e7bc64..3324355; BUGS 193 to 195):**
  formal/lec refuses all seven of QA's designs before the proof (37 s
  locally); QA's plant script ported and run by the `lec` workflow after
  every real check. Two holes found on the way (hot comments in netlist
  and RTL) are refused too. The full control run is on GitHub.
- **P3 (subagent, cherry-picked cc24bbd..cba0a11; BUGS 196):** G1 to G6:
  no pipes in the gate-level workflows, IOPATH match counted (gds
  51012864700: 51,737 matched, 0 unmatched), IRQ X/Z a mismatch,
  gl_report fails on errors, unlisted skips and missing tests, the clock
  from keyer_tb, netlist-side controls in gl_full and gl_catalogue.
  Run 51370192306's results pass the new checks.
- Tests run: the 54 tests of the new and touched gate-level and lec
  files; test_keytiming and its siblings (436). Not run locally: the full
  pytest and cocotb (CI's `check` and `test` on 7c56fd6).
- Superseded push runs cancelled so the evidence runs (lec 51659445477,
  gl_full 51659526282, gl_catalogue 51659529779) get runners.

## 2026-12-26, session 13 continued: D-111, round 1

- **The three reruns read, from their artifacts:** lec 51659445477
  (15,312 of 15,312; `commute` passes, five planted bugs fail, QA's seven
  refused), gl_full 51659526282 (109 and 3 x 13 passes, none skipped; IRQ
  floating, PC bit stuck and doubled delays each fail as they must),
  gl_catalogue 51659529779 (109 of 109; IRQ cut fails at cycle 0). README,
  EVIDENCE, SUBMISSION, info.md, VERIFICATION and GATELEVEL say so (993e876).
- **Found on the way (BUGS 197):** master's GL_SDF.md said the 36
  pre-registered SDF cases had not run and that red team 15's gaps were
  fixed first. They had run on `fw` on 12-23 (gl_sdf 51424814245, 36 of
  36). Corrected, with what each gap means for them; IRQ was undefined in 0
  of their 2,234,718 cycles.
- **The SDF extension** (GL_SDF.md section 9, `gl_sdf_ext.yaml`,
  `gl_catalogue.py sdf-ext`): 97 judges in the draw's key order in five
  batches, the twelve drawn again as the sixth, on master's delay netlists,
  which include the SRAMs' output delay. ir_rc5 run locally first at each
  corner (pass) and on doubled delays (fails, cycle 5,483). Batch 1:
  51911919032.
- **HANDOFF** has QA's re-check list with commands and expected results.
- **learn merged** (29b5bbd) as written, 8 of 20. Locally: 222 learner
  tests in five parts, 31 rig and playground tests, the bench tool's.
- **Repo move, fourth dry run on 29b5bbd:** gates a (1,113 files), c (this
  repository's runs) and d PASS. Gate b in full was started with a new
  parallel runner and stopped after two minutes, because the QA session was
  running its own sweeps on this Mac; it starts again when they end.
- Not run locally: the full pytest and cocotb (CI's `check` and `test` on
  29b5bbd, in progress when this was written).

## 2026-12-26, session 13 continued: D-111, round 2

- **Extension batch 1** (gl_sdf_ext 51911919032): 60 of 60, 4,864,161
  cycles, each case read from its log and xml, cycles equal to the
  zero-delay run's. Batch 2 started: 51917770820.
- **BUGS 198:** the extension's workflow test needed PyYAML, which neither
  the README nor `check` installs. Now plain text.
- **QA's P3b, BUGS 199:** `sdf_delays.py` accepted SDF files without wire
  delays or of another corner. While fixing it: it had also left out 191 to
  198 of the real files' 108,309 wire entries per corner without saying so.
  All are 0.000 ns, or 0.001 ns on constant nets, so no result changes; the
  statements that said otherwise are corrected. QA's eight plants on the
  real slow file: six refused (three before), n5 accepted rightly, n8 not
  detectable from the two files.
- Verified: 35 gate-level tool tests; the three real netlists written by the
  old and the new script compared line by line. Not run: `gl_full` with the
  new script (batch 3 runs the same step).
- **Extension batch 2** (gl_sdf_ext 51917770820): 60 of 60, 4,057,689
  cycles, checked as batch 1. Batch 3 started on the fixed script:
  51921723543.
- **QA C2:** the README's Ubuntu line now names `python3-dev` and `make`
  too (QA's clean ubuntu:24.04 had neither). Not re-run here; QA's run is.
- **Gate b, first pass (still running):** four steps failed on time limits
  with the Mac at load 160 to 200: `tools/test_mutate.py` (one test past its
  900 s) and three cocotb runs (check_all.sh's 3,600 s). They count as failed
  until run again, one at a time.
- **Gate b, first pass ended:** 22 of check_all.sh's 25 other steps passed, and
  pytest had 3,566 passed, 149 skipped and 4 failed of 3,719. Besides the four on
  time limits, a real one: BUGS 200, `test_commit_proto.py` in the moved
  tree. Fixed and run on both trees. The four run again one at a time.
- **Extension batches 3 and 4** (gl_sdf_ext 51921723543, 51927938849): 60
  of 60 each, 4,911,579 and 4,531,587 cycles, checked as before. 240 of
  240 so far. Batch 5 running: 51933603996.
- **QA's P2b, BUGS 201:** `formal/lec` now accepts one form of netlist
  (cells and SRAMs joined by one-bit wires) and has stricter RTL rules.
  Full proof with it: `lec` 51929305443, 15,312 of 15,312, 32 of QA's
  designs refused, the planted bugs as before. QA closed P2b.
- **QA's P1b, BUGS 202, D-112:** three new timing-proof tasks per tile kind
  and a complete `pins_X`. 26 of 26 tasks proved for every depth (54 s),
  47 planted bugs, 95 runs, every one caught (108 s). `run.py` runs four
  tasks at a time. PROOFS.md, README, EVIDENCE, SUBMISSION, VERIFICATION
  updated. Not run locally: the full pytest and cocotb suites (gate b's
  reruns have the Mac); `check` runs them on this push.
- **`fw`'s `check` is red** (four runs, one test, `test_evening.py`): the
  cause and the fix are in HANDOFF's list for the move. Master's `check` on
  3696bf3 was still running, the one on 0bb9033 queued.
- **Extension batch 5** (gl_sdf_ext 51933603996): 51 of 51, 4,149,243
  cycles, checked as before. All 97 undrawn judges are done: 291 of 291,
  22,514,259 cycles, none rerun. Batch 6 (the twelve drawn, repeated)
  running: 51937401811.
- **BUGS 203:** `timing_proof` red on 0bb9033 (51935347799): the tool
  installer met GitHub's anonymous API limit; no proof ran. The workflow
  now passes the job's token. Rerun by hand on 00fc6eb, 51937453946: success,
  26 of 26 tasks and 95 of 95 bug runs, read from its log.
- **Extension batch 6** (gl_sdf_ext 51937401811): the twelve drawn judges
  repeated, 36 of 36, 2,234,718 cycles, checked as before; not added to the
  291. D-111's extension is complete: all 109 judges have run with SDF at
  three corners and no case failed.
- **CI on 0bb9033:** `test`, `docs`, `latency`, `protocols`, `sigrok`,
  `rx_tolerance` green; `timing_proof` green on its rerun; `check` running.
- **Repo move, fifth dry run on fa4695a** (local; without `fw`): gates a
  (1,119 files), c (this repository's runs), d and b's history checks PASS;
  in the moved tree the five changed test files (124 passed) and the timing
  proofs (26 of 26) too. Gate b's 26 steps in full: the fourth dry run's,
  22 passed first time; the three cocotb steps and pytest's two failed files
  are being rerun one at a time (two cocotb steps passed so far).
- **Gate b, fourth dry run's reruns, one at a time:** the three cocotb steps
  (1,383, 1,688, 1,692 s) and `test_mutate.py` (337 s) pass, so those
  failures were the load. `test_commit_proto.py` fails (3 of 25 tests), as it
  must on that tree (BUGS 200, fixed since): gate b is FAIL on 29b5bbd.
  Started in full on the fifth dry run's tree (fa4695a), which has the fix.
- **`check` green on 3696bf3** (51918271828, 4 h 20 min): 2,692 pytest
  passed, 1,034 skipped; the three cocotb builds 0 failed; "ALL CHECKS
  PASSED". Every workflow of that push is green. `check` on 0bb9033
  (51935347849) is still running.
- **Gate b PASS in full** on the fifth dry run's tree (fa4695a, without
  `fw`; 53 min, four steps at a time): all 26 check_all.sh steps, pytest
  3,654 passed and 149 skipped of 3,803, 0 failed, the formal steps run and
  not skipped. With gates a, c (this repository's runs) and d, that tree
  passes all four. It has to be done once more after `fw` merges.
- **`check` green on 0bb9033** (51935347849, 3 h 45 min): 2,769 pytest
  passed, 1,034 skipped, the three cocotb builds 0 failed, "ALL CHECKS
  PASSED". With the rerun of `timing_proof` (51937453946) that push is green
  whole; the scheduled `faults` (51940121670) and `concurrency`
  (51952317500) runs are green too. Later pushes changed docs, and the
  `timing_proof` workflow file.
- **`fw` a7d742b read** (10:34; no new commit on `qa`): preparation for a
  fourth filmed sweep. Not merged: it has none of F1 to F11, and its bench
  is still in use. It does not mention QA's F12 to F25 either, so I sent the
  firmware session a pointer to QA's "Fix before filming" list. Read-only in
  its worktree: no `captures/bench/marathon.jsonl`, so F23 (rows of an
  earlier run counted) does not apply to a film started now. The 17 of 17
  its page quotes for 10:30 has recordings on this Mac and no result rows in
  git (as QA's F22). HANDOFF's list updated.
- **`fw` 5a87cd3 read** (10:38), after the firmware session's answer: the
  17 rows of the 10:30 run are now in git (17 rows, all pass, one build),
  so the note above about missing rows is closed. F1 to F25 stay open
  there. The third take kept all 60 recordings (19 GB, on this Mac), so a
  stricter check can be run on a take's recordings after the film.
- **`fw` 3298414 read** (11:57): the fourth filmed sweep, 60 of 60 pass.
  Checked here from the kept row file and the recordings, read-only: 60
  rows, 60 different protocols, one build (keyer-s5-97-g24b0e02 N=3), dates
  10:50:23 to 11:56:55, every recording present and written during the take.
  Not checked here: the judges' own strictness (QA's F18, F19 and F25 are
  open). `seven_segment` was predicted to fail on 12-21 and passes since the
  harness fix, so the count is 59 as predicted. Nothing merged.
- **`fw` ecfe77a read** (12:03): the fourth take's recordings as edge-only
  `.vcd.gz` files. Compared here with the CSVs they came from, by a script
  of this session's own: all 60 rows and the wire check have the same
  changes at the same samples on all 16 lines. So QA and the stricter checks
  can use the files in git, not only this Mac's CSVs.
- **`fw` e842d04 read** (14:28; eight commits): fixes for QA's F12 to F19
  and F23 to F25, and for the test that kept its `check` red. Checked here
  in a scratch checkout, on the fourth take's recordings from git:
  - `bench_marathon.py rejudge`: 60 of 60 pass, as the firmware session says.
  - 548 plants of this session's own (each moving line stuck low and high,
    lines swapped, a pulse removed, an edge moved): the comparison with the
    model alone caught 498; with the case's own check, 528. Every stuck
    line and every swap is caught. The 20 that pass are single moved edges
    and single removed pulses.
  - Finding, sent to the firmware session: `_line_diff` moves the ends of its
    window past any edge closer than its tolerance, so up to 64 edges at
    each end of a line are not judged. On undamaged rows it compares, for
    example, 36 of i2s's 361 edges and 415 of t55xx's 2,689; about 15 rows
    are below 91 %. So "edge for edge" is not true for those rows yet.
    Six of the 20 have full coverage and are probably inside the stated
    tolerance; not confirmed.
- **`fw` 8be8e47 checked** (17:00; its commits since e842d04). In a scratch
  checkout, on the fourth take's recordings from git:
  - The gap this session reported in `_line_diff` is closed (936bf76): no
    edge is trimmed, and every gap between two edges is compared. The 548
    plants of this morning: 548 caught by the comparison alone (it was 498).
  - Rejudged: 60 of 60 pass, 0 differ from the filmed result.
  - A second set, not shown to the firmware session before: 2,135 plants at
    seeded places along each recording (a pulse removed, a glitch added, an
    edge late by 30 % of its gap, a line shifted). 2,112 caught, 23 not:
    12 are the last pulses of a recording (below); 2 are a first pulse that
    the row's own check catches (max72xx, ltc26x7, both run); 4 are rises
    1.2 us late on a pulled-up line, inside the stated allowance
    (sdcard_sd); 5 are edges of the first 64 cycles, which are counted but
    not timed (spi_master, lfast; for spi_master the whole row passes too).
  - Finding, sent: the model's edges within 0.5 % of the recording's length
    of its end may be absent, so on an 11 s recording a line can stop early
    unseen. em4305 with its last 20 ms removed (5,000 edges) passes; with
    40 ms removed it fails. The filmed result does not depend on it: the 60
    rows are 12 edges short of the model's 4,691,488 in all.
  - F1 to F11, F20 to F22: each fix read against QA's text; F2, F8, F10,
    F11's clock and F21 run. They hold, except one line of FACTORY_LOG that
    still gives F20's old count. QA has not re-checked them yet.
- **The merge of `fw` rehearsed**, locally, on 60d823e + 8be8e47; nothing
  pushed. Seven conflicts, not five: the playground's `glue.py` and
  `index.html` changed on both sides (learn is on master). Two needed more
  than a side: `keyer_tb.clock()` gets an odd period's shorter high half
  (`fw`'s SDF build runs at 16.667 ns), and the learner's calls on the page
  follow the new rule for a stopped Pyodide. On the merged tree: `src/` and
  `macro/` equal `rtl-freeze`; test_quickstart 30 passed; playground_learn
  and build_site 23; the bench, gl, iss and latency tests 405 (19 skipped);
  the pads-only `ir_rc5` and its two controls at 20 ns, `ir_rc5` at
  16.667 ns. The whole suite has not run on it, and the SDF build is still
  running as this is written.
- **`fw`'s `check`**, 51979645330 on ecfe77a: red on
  `test_video1_keeps_a_fail_and_goes_on` alone, fixed later in 45983c0.
- **The rehearsed merge with the layout's delays** (17:24): `fw`'s SDF
  build on the merged tree, slow corner, the freeze's netlist, locally.
  `ir_rc5` passes at 16.667 ns (14,622 cycles compared at the pads), and the
  7.5 ns control fails as it must (cycle 5,483, uo5). One judge at one
  corner: it shows that the merged testbench works, not a new result. The
  whole suite is still to run on the real merge.
- **`fw` 97e0794 checked** (18:20; six commits since 8be8e47). In the
  scratch checkout, on the fourth take's recordings from git:
  - The end-of-recording gap is closed (eeb0d95). The first set of plants:
    548 of 548 caught. The second: 2,126 of 2,135; the 9 left are the two
    limits the check now states (5 edges in the first 64 cycles, which are
    counted and not timed; 4 rises inside the pull-up allowance).
  - A third set, new: all lines stopping at once before the end, and a line
    frozen for 2, 4 or a fifth of its edges somewhere in the middle. 491 of
    492 caught, every stop among them. The one left is a 100 ns glitch on
    seven_segment, shorter than that row's stated 300 ns settling time.
  - Rejudged: 60 of 60 pass, 0 differ.
  - The `gl_sdf.py filter` finding is fixed too (ca78171).
  - Finding, sent: `test_a_missing_need_fails_before_the_board` is flaky
    (it failed once in 8 runs here).
- **The merge rehearsed again** on 896abe4 + 97e0794: the same seven
  conflicts, the same script, `src/` and `macro/` equal `rtl-freeze`. Then
  the move's first steps on that tree, locally: `tidy.py` stopped on three
  new pages without a place (PEERS, GL_SDF_HARNESS, bench_1225; placed) and
  missed one path behind a `%s` (fixed). Now: no link broken by the move,
  a history of 47 commits, the tags' `src/` identical, gate a PASS, and 154
  tests of the bench, site, SDF and quickstart pass on the moved tree. Gates
  b, c and d have not run on it.
- **D-113:** the new repository will not carry the Mac's folder path or the
  scope's serial number. Checked on the rehearsal: 0 files in all 47 commits.
- **`fw` 271035c checked** (two commits): BENCH 8.4, capture and replay, ran
  on the board at 18:13, not filmed, and passed; the 16:44 run had failed on
  the harness. Checked here from the two recordings in git with an I2C
  decoder of this session's own: 106 transfers in each, the same 1,263
  bytes, no missing ACK, one clock beyond the last byte in every transfer
  (the STOP), the same number of edges on SCL (22,947) and SDA (3,495), and
  the bytes are the text's. Not checkable here: that no core ran firmware
  during the replay (the log's word) and what the display showed (Ahan's
  reading). A limit of `bench_replay.py compare`: it compares what sigrok
  decodes, and in the all-zero parts of the display's data one lost clock
  decodes to the same bytes (seen on damaged copies, in both decoders); the
  clock counts above rule it out for this run.
- The merge and the tidy step rehearsed again on 5c758b5 + 271035c: the
  same, and 59 tests of the changed tools pass on the moved tree.
- **`fw` 271035c is green on every workflow** (`check` 52025754644), but it
  is not merged: the firmware session says Ahan is at the bench again and
  more commits are coming, among them new words for `fw/i2c_master.s`.
  HANDOFF lists what on master ran the old words.
- **The 10BASE-T jitter limit is 8 ns on each edge, not 9 ns** (23:55). `fw`'s
  PEERS.md and its sentences for master's pages say every frame is received
  up to 9 ns; that came from three short frames a point. On the frozen
  receiver (`test/rx_tolerance`, 20,000 frames of 64 bytes a point): 8 ns
  loses 0, 8.5 ns 404, 9 ns 1,602. RX_TOLERANCE.md had the boundary already
  and now has the table. README, SUBMISSION and info.md give 8 ns; the
  firmware session was asked to correct PEERS.md.

## 2026-12-27 (session 13, continued)

- **`fw` 787df8e checked, not merged** (ten commits; Ahan's night at the
  bench, the two rates and modes of FACTS C17). `src/`, `macro/` and
  `info.yaml` are untouched, and the three board builds used have the
  freeze's `src/`. With this session's own tools:
  - `fw/i2c_master.s` (117 words) against a bus model with a rise time of 0
    to 300 ns, stretching and a slow host: 84 runs at 50 and 60 MHz, 100 and
    400 kHz. Every bus time is inside its mode's minimum and the rate is
    never above the one asked (100.0 and 400.0 kHz at 60 MHz, 100.0 and
    396.8 at 50).
  - `fw/spi_slave.s` against an SPI master that holds wrong data until two
    cycles before the sampling edge: 960 runs over the four modes, half
    periods 10 to 25 cycles, all right. A build for another mode fails,
    except for the pairs that sample on the same edge (master 0 with build
    3, master 2 with build 1), which work together.
  - The recordings: 8.14 has 13 bytes, no missing ACK, 378.8 kHz; 8.13 has
    64 bytes with a right FCS, 100.02 ns a bit; the 21 rows of 8.15 pass
    again, with the model's outbox, and 82 of 84 damaged copies fail (the
    two others are pulses that no clock edge samples).
  - Findings, sent: `docs/bench_rx.md` counts `swd` among the rows that
    cannot be played, but the survey tool crashed on it (29 cannot, one was
    not surveyed); `dayone` is red on two word counts.
- **The merge rehearsed** on e4aa7a8 + 787df8e: the same seven conflicts.
  `fw_merge_pages.py` (branch `repomove`, local) writes master's pages for
  the new firmware. On that tree: the whole day-one session passes and
  matches DAY_ONE.md; the two new RTL modules pass (2 of 2, 4 of 4); after
  `tidy.py` no link is broken, no file names the machine, and 336 tests of
  the bench tools, the firmware, the two judges and the site pass.
- BUGS 204: VERIFICATION gave `uart.s` 37 words; it has 43.
- **`fw` f7a3fef checked** (03:50; docs and tools only). The survey now gives
  swd's check the outbox it reads, and swd is not played for a real reason:
  its lines change every 20 ns and the recording samples every 1,000 ns. The
  same answer came from running the survey of that row here, so "30 of 51 not
  played" is right now; it was 29 and one not surveyed. No other row of the
  plan changed. The page also says which SPI builds the bench rows cannot
  tell apart. The merge, `fw_merge_pages.py` and `tidy.py` rehearsed again
  on dac3503 + f7a3fef: the same result, 31 tests of the receive bench and
  the site pass on the moved tree.
- **`fw`'s `check` is red on f7a3fef** (run 52083764458, read 07:30): 2
  failed, 2,555 passed in `tools/`; every other step passed, the three
  cocotb configurations included. The two are
  `test_a_check_that_reads_the_outbox_gets_it` and
  `test_what_the_spi_rows_tell_apart` in `tools/test_bench_rx.py`, both new
  in f7a3fef. They need `sigrok-cli`, which the `check` runner does not
  have. Repeated here: the same 2 fail with `sigrok-cli` off the PATH, all
  16 pass with it. A fault of the tests, not of the survey or the page. My
  rehearsal missed it because this machine has `sigrok-cli`. Sent to the
  firmware session; `fw` is not merged. `test`, `protocols` and `sigrok`
  are green on f7a3fef.
- **`fw` 175a365 checked, and the merge rehearsed on it with the whole suite**
  (08:15). The two tests now skip without `sigrok-cli` and run in the
  `protocols` workflow; the receive bench's tool refuses to survey or judge
  without it. Here: 18 of 18 pass with sigrok required, 16 pass and 2 skip
  with it hidden. The merge on fc3831d + 175a365: the same seven conflicts,
  resolved by the script; `src/`, `macro/` and `info.yaml` as at
  `rtl-freeze`; all 132 firmware files assemble. On the merged tree all of
  `tools/` passes: 4,124 passed, 0 failed, 137 skipped (112 the fault
  matrix, 17 the long bench rehearsals, 5 10BASE-T at a clock it is not
  written for or a slow switch, 2 outside projects not fetched here, 1 set
  by the latency workflow), and the two new RTL modules pass (2 of 2, 4 of
  4). Not run on it: the rest of the cocotb suite, formal, and the move's
  gates b, c and d. `fw` is not merged: its session has not sent its last
  hash.
- Master's `faults` 52101636259 (cf5f6c8, scheduled): green.
- **The repo move's sixth dry run, a rehearsal with `fw` in it** (08:25 to
  09:25; local, nothing pushed for it), on master 847d472 merged with `fw`
  175a365: gates a, c and d PASS; 47 commits, none naming the bench
  machine. Gate b: every step passes (the cocotb suites, formal, the
  history checks) but one test of 4,261, `tools/test_gl_sdf.py`: a fault of
  the move's tools (BUGS 205), which also would have left five workflows
  asking for a layout run the new repository does not have. Fixed on
  `repomove`; the new tree differs in that test file alone and the file
  passes. Gate b in full comes again on the real merge.
- **`fw` 175a365 is green** (12:40; read with `gh run view`): check
  52111147053, test 52111147024, docs 52111147042, sigrok 52111147147,
  latency 52111147044, protocols 52111147029. The firmware session calls it
  its last hash unless Ahan tries the Ethernet port. No new commit on `qa`.
- **The merge is being made on branch `fwmerge`, not on master** (D-114).
  Its tree is the rehearsed one of 08:15 plus the bench results on README,
  SUBMISSION, EVIDENCE, VERIFICATION and info.md, which said the three-tile
  chip had not run on a board. The board's build is of the frozen `src/`
  (24b0e02 against `rtl-freeze`: no difference in `src/` or `macro/`).
  BUGS 206: info.md's step 5 still had the old I2C firmware's output.
- **The Ethernet run was made** (Ahan and the firmware session, 15:58; BENCH
  8.16, F-029): pass. `fw`'s last hash is d760a1b (docs, recordings, tools
  and tests; nothing in `src/`, `fw/` or the workflows). Read here from the
  files: `eth_port.pcap` holds five 60-byte frames with the staged bytes;
  `ethport_frame.csv.gz` decodes, with a decoder written for this check, to
  64 bytes on TX+, FCS right, equal to tcpdump's first frame. The 60 MHz
  build is of the frozen `src/`.
- **Merge, second part:** d760a1b into `fwmerge`; README, SUBMISSION,
  EVIDENCE, VERIFICATION, info.md, PEERS.md and the FPGA README cite the
  run with its limits. VERIFICATION still said no USB host had seen the
  chip's waveforms, wrong since BENCH 8.12 (the Mac took the keyboard):
  corrected. `fwmerge` 06a831c: 12 of its 13 runs green at 16:58, `check`
  52147216886 running.
- **One more bench run on `fw`** (965e43a; BENCH 8.17, F-030, 19:15, pass): the
  10BASE-T link pulses' interval, no cable. Read here from the three
  recordings with a separate script: rises 16.000230, 160.002320 and
  1600.023160 ms after the trigger's, 70 ns wide, TX- low; 54 sweep buffers,
  54 time stamps, no hole. Merged on `fwmerge2`, after 620cba2 (D-116).
- **The first `fw` merge is on master** (620cba2, 21:23), after `check`
  52178046733 (the merge) and 52177505043 (d760a1b) ended green with all the
  others. `gl_full` 52209135515 started on it. The outside cores' pairs 2 and
  4, Parts A and B, run here on it: 2 of 2 and 8 of 8 pass. Their note gave the
  old firmware's rate, 96 kHz, for a 100 kHz bus: BUGS 207, fixed, pair 2 run
  again.

## 2026-12-28 (session 13: the move prepared for Ahan's review; D-117, D-118)

- **`gl_full` 52209135515** (gds 51012864700, the new words of
  `fw/i2c_master.s`): 109 of 109, 13 of 13 at each corner, the three controls
  fail as they must.
- **QA's files are on the tree** (qa 3d18bb4), without its log and its two
  workflows. QA's F26 to F32 and its recount corrected (BUGS 209, 210): 71 of
  the 111 cocotb tests run in lockstep, 40 check stated values.
- **Statements the readers found wrong** (branch `read`), each checked against
  its source, corrected (BUGS 211).
- **QA's verdict:** P1b "does not hold": the proofs stop at the pin unit, and
  two kinds of tile wiring were neither proved nor listed. The claims are cut
  back and both gaps listed; no new proof (BUGS 212, D-118). QA read the
  corrected pages: README and EVIDENCE hold; its four spots in PROOFS.md and
  F20's last "32" are corrected too.
- **Move rehearsals** (local, `make_move.sh`): the first failed gate (d), 11
  old hashes and run ids in QA.md's status block, which the rewriter skipped;
  I first read that run as a pass, because the wrapper hid its exit code. The
  second, on 9b3f415, passes gates (a) and (d). On 6036d26: (a), (c), (d) and
  the history half of (b) pass; (b)'s other half **fails** on three items:
  test_build_site (BUGS 213, a real fault of the test) and two cocotb steps at
  their 3,600 s limit, the load average up to 54 with another session's
  proofs. They are run again; the result is in the runbook on `repomove-tools`.
- **Two commit messages of mine were written before their result was read:**
  ac81617 says 23 passed (22 did; fixed in 3f5f9ff), and dba44ec says the
  test passes in the rebuilt repository, where the first try gave 12 failures
  (I had copied the file with the old tree's paths). With the paths moved, 15
  of 15 pass there.
- **QA's files are on master** (fast-forward 6f207f8 to dba44ec, then the
  worklog commit, [skip ci]). Before the push 3f5f9ff was green in every
  workflow; dba44ec, which adds pages and one test to it, in all but `check`,
  still running. The push's own runs are 52267089392 (`check`) and its
  siblings.
- **The last dry run** (22a3901, 47 commits, 3,522 files): gates (a), (c), (d)
  and the history half of (b) pass; the three items that failed on 6036d26
  pass on this tree on a quiet Mac (cocotb N=3 in 1,843 s, hybrid in 1,846 s,
  pytest 46 of 46). The rest of (b) was not repeated: the two trees differ in
  BUGS.md, SUBMISSION.md and `tools/test_build_site.py`.
- `proof2` (43 proof tasks, two of the listed gaps) and `round2` are other
  sessions' branches from 620cba2, not on master and not in the move; whether
  they go in is Ahan's (MOVE_REVIEW.md, decision 7). `proof2` uses D-119 and
  BUGS 213 and 214; master has its own 213, so the later merge renumbers.
