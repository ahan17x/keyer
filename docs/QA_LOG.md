# QA log: decisions and worklog

Decisions are numbered Q-001 onward, append-only, with the alternatives
rejected. The worklog is dated, newest at the bottom.

## Decisions

### Q-001 (2026-12-21) The fuzz farm runs open loop: Verilator RTL and the model on one stimulus

The farm renders a run (host events and input noise) to a per-cycle
stimulus, runs the RTL top under Verilator (`test/qa/fuzz/harness.cpp`)
and `keyersim_n.KeyerN` with its own pin-level host interfaces on the
same stimulus, and compares the pads every cycle.

Why: speed and independence. The model steps three tiles at about
15,000 cycles a second in CPython and the Verilator RTL is far faster,
so one 4-core runner compares about 70,000 cycles a second, and 10^9
cycles take a few runner-hours instead of weeks. And nothing of the RTL
is mirrored into the model: the cocotb lockstep copies every tile's host
effects (and, since BUGS 100, `irq_en`) from the RTL into the model and
never compares a tile's MISO with the model, so the tiles' host
interfaces had never been compared with the model at all. The open loop
compares them through the pads.

Rejected: the cocotb `LockstepN` with random traffic (it compares far
more internal state, but runs at a few hundred cycles a second, and it
mirrors the host side, so it cannot find host-interface timing errors);
comparing internal state from Verilator (needs `public` signals and a
second mapping of SEMANTICS 13; the random register reads bring that
state to MISO anyway).

Consequence: where the model's `TileHost` makes a choice SEMANTICS
leaves open (its docstring lists them), a divergence may be the model's
choice and not a bug. Each is triaged; an open point becomes a question.

### Q-002 (2026-12-21) What the farm does not compare

Only where SEMANTICS says the result is open: MISO while a byte sampled
from an empty outbox is shifted out (8); from a host write of a capture or
replay configuration register while that engine is active, to the next
hard reset (14); an IMEM_DATA read while a thread of that tile runs (10.4,
which the generator never does: it stops the threads first). The host
keeps to 10.1's rules. Every masked or skipped cycle is counted in the
shard's summary. Rejected: masking whole transactions or tiles (would
hide real faults next to the open point).

### Q-003 (2026-12-21) Known deviations are patched into the model while a fix is pending

Once a divergence is reported, the farm runs with the model patched to the
RTL's behaviour for that one point (`KNOWN` in `tools/qa/fuzz.py`), so
every shard does not stop on the same finding, and the reproducer stores
`"allow": []` so that it replays without the patch and fails. Rejected:
filtering divergences by signature after the fact (the run stops at the
first divergence, so whatever lies behind it would go unseen).

### Q-004 (2026-12-21) Empty outbox reads: masked, and an open question

SEMANTICS 8 says a read of an empty outbox returns "the stale head" and
that before the first push the stale head is unspecified, which suggests
it is specified after one. The RTL FIFO returns `mem[rd_ptr]`, the slot
the next push will write (the byte pushed 16 pushes earlier, or never
written); the model's `TileHost` returns the last byte popped. These
differ after any pop. Until the spec says what the stale head is, the
farm masks MISO for such a byte.

### Q-005 (2026-12-21) The farm also fuzzes the gate-level netlist, and reads past byte 255

Shard 3 of the four runs the hardened netlist of the candidate's
evidence gds run (`tt_submission/tt_um_ahan17x_keyer.v`, the PDK's cell
models at that run's PDK commit, Icarus 13) instead of the Verilator
RTL, at about 1,300 cycles a second against 20,000: what the netlist
adds over the RTL (synthesis, X from uninitialised flops, the SRAM
macro at the netlist's pins) is worth a quarter of the farm while the
RTL shards carry the count. Gate-level runs always start with every
memory word written (no random `xinit`: the netlist starts from X).
Rejected: a separate gate-level workflow (a fifth job, over the limit
of four).

The generator's reads had been at most 19 bytes, and IMEM_DATA reads at
most 40, so H2 (red team 2) was out of its reach. Now 2% of register
reads take 256 to 299 bytes and 5% of program read-backs 256 to 699.
H2 is a known deviation (`h2_sat` in `KNOWN`): MISO is masked from data
byte 255 of a tile read other than IMEM_DATA, which the replay of both
H2 reproducers shows hides exactly the deviation (582 masked cycles per
264-byte read; the unpatched replay still exits 1).

### Q-006 (2026-12-21) Coverage: the suite, then the fuzz farm's generator on a coverage build

Coverage is measured by running the existing cocotb suite under
Verilator with line and toggle coverage (`qa_coverage`), in the three
builds `check_all.sh` runs, and, in a job after it, the farm's generator
on a coverage build of the hybrid (same Verilator 5.055 from OSS CAD
Suite: Verilator 5.052 here numbers its points differently, so points
from two versions would not merge). The suite alone leaves tiles 1 and
2 (keyer-s0's tile) mostly unvisited; the farm is what drives them.
Rejected: Icarus (no coverage); coverage from the cocotb lockstep alone
(the farm reaches more). The four-job limit is read as the farm's;
`qa_coverage` runs at most three jobs, by hand and rarely (Questions 4).

### Q-007 (2026-12-22) qa follows the hardware session's spec answers (qafix); a settled item is checked, not trusted

The hardware session answered QA's list on `qafix` (D-096 to D-099,
SEMANTICS 0.12.1 to 0.12.3): every item settled in the spec as the RTL
behaves, the model moved to follow. The farm's reference is the model, so
qa merges `qafix` (no `src/` change, so no hardening run) and the farm
compares against the new model from the next chained run; the patch for
H1 is dropped (the model does it; applying it again would move IRQEN to
e + 2), the mask for H2 stays while H2a is open. Each settled item is
checked rather than taken on the decision's word: its red-team test is
rewritten to assert the new text and must pass on the RTL, and its
reproducer must replay clean on the new model. That check found H2a (the
new text is one byte off the RTL). The farm table carries the SEMANTICS
version of each run's model. Rejected: keeping the farm on the 0.12 model
until s3b moves (it would keep finding settled differences, as run
50917668983 did with S4); trusting the decision text (H2a).

### Q-008 (2026-12-22) Ahan's decisions of 2026-12-22, and what QA does with them

Ahan, 2026-12-22, recorded here as given:

1. H3 is fixed in the RTL, in all three tiles, and SEMANTICS returns to
   its original rule (the started thread executes from its PC as written).
   The other ten stay as spec changes. H2a and S9 are with the hardware
   session. Questions 1 to 4: QA's defaults. Question 5: red team 6's three
   wording notes and red team 9's go to the hardware session as wording
   notes for its docs pass, not as bugs.
2. When the H3 fix branch appears: `h3_pc_start_race.json` and red team
   5's test must agree with the restored text; the farm's RTL shards move
   to that branch at once, the gate-level shard to its evidence netlist
   when it exists. Target: 5 x 10^8 compared cycles on the final
   candidate before the freeze, counted apart from the 2.09 x 10^9.
3. Race sweep: every host-writable register against every instruction or
   engine that touches the same state, the host write swept across every
   cycle offset around the firmware action, model against RTL; report
   pairs swept, cycles, divergences.
4. Farm sensitivity: a sample of the hardware session's mutants on the
   modules the farm exercises, each built into the harness; caught,
   missed, cycles to catch, why for the misses.
5. Fuzz `keyerasm --check-timing` against the golden model: a program the
   checker passes that misses a deadline on the model is a bug for the
   hardware session.
6. Red team order: the H3 fix; stage 3a's CRC unit if pushed; then what
   the race sweep points at.
7. NUMBERS kept current; after the hardware session's docs pass, its four
   files checked again for which stale rows are fixed.
8. Runners: the hardware session's evidence runs, then the firmware
   session's CI, then the farm; `[skip ci]` stays on QA pushes.
9. After the freeze, QA's whole suite on the frozen tree is part of the
   gate for the repo move, and runs once more in the new repo.

How QA applies them: the farm table already keys rows by `src/` tree, so
the final candidate's cycles form their own row and total (a second
counter in the status block). For 8, a farm shard stops early when a run
of another branch is queued, and the chain waits for the queue to clear
before it dispatches the next run (`qa_fuzz.yaml`). For 9, one script
(`test/qa/run_all.sh`) runs the whole QA suite.

### Q-009 (2026-12-23) Ahan's decisions of 2026-12-23, and what QA does with them

Ahan, 2026-12-23, recorded here as given (run hands-off; everything on the
frozen tree, keyer-s5 = rtl-freeze):

1. Check the sigrok bug drafts independently (`docs/upstream/sigrok/`, 28
   drafts, six ranked first). For each, starting with the six: reproduce it
   from scratch against the current upstream sigrok source with the
   smallest input that shows it, without the firmware session's test
   harness. Mark each confirmed, not reproduced, or already fixed upstream.
   For each confirmed one, write a patch for the decoder with a test input
   and its expected output, in upstream's contribution format. Nothing is
   posted: Ahan decides what goes upstream. Results in
   `docs/upstream/sigrok/VERIFIED.md`, one table: draft, status, the
   command that shows it, patch file.
2. The same for the outside-core bug: `docs/outside_cores.md` says the one
   failing core's miss traces to a mode-0 bug in nandland's `SPI_Slave`.
   Reproduce it independently with the smallest test, against that
   project's current source, and say whether the claim holds exactly as
   written. Nothing is posted.
3. Clean-machine test: a CI job on a fresh Linux image clones the repo
   and runs every command the README and the quickstart tell a reader to
   run, in order, with only the stated prerequisites. Every failure or
   unclear step is a finding for the session that owns the file. Then
   three fresh subagents, each given only the README and the docs it
   links, write five sentences on what the chip does and try the "how to
   try it" steps; record where each got stuck.
4. Red team what is new, one fresh subagent at a time, a finding counting
   only with a test that fails on the current tree: the timing proofs in
   `formal/timing` (plant bugs the proof's authors did not); the netlist
   equivalence check; the gate-level and SDF runs' controls; each number
   in `docs/LATENCY.md` reproduced on the RTL; the playground (does the
   page's output ever differ from the command line's).
5. NUMBERS.md kept current for anything the above changes.

Heavy runs on GitHub, not the shared Mac; `[skip ci]` on intermediate
pushes; small pushed steps; status block current so "continue" resumes.
Nothing published compares Keyer with other entries.

How QA applies them (defaults taken, no questions):
- "Current upstream" is the master branch of libsigrokdecode and
  sigrok-cli as fetched on the day (commit recorded), run with the
  installed sigrok-cli 0.7.2 and libsigrokdecode via `SIGROKDECODE_DIR`;
  where a draft is about sigrok-cli itself, its current source is read and,
  if needed, built in CI. Each reproduction uses a capture QA writes itself
  (not the drafts' `.vcd` files) and its own command line. Upstream's
  format is a `git format-patch` patch against libsigrokdecode (HACKING),
  and a test case in sigrok-test's layout (`decoder/test/<pd>/test.conf`
  plus an expected `.output`), with the capture as for sigrok-dumps.
  Patches go in `docs/upstream/sigrok/patches/`.
- `docs/upstream/` and `docs/outside_cores.md` are the firmware session's;
  QA adds only `docs/upstream/sigrok/VERIFIED.md` and `patches/` (named by
  Ahan) and puts the nandland result in `docs/QA.md`, as a finding for the
  firmware session if the claim does not hold as written.
- The clean-machine job is `.github/workflows/qa_clean.yaml` (QA's file):
  `ubuntu-24.04`, a `git clone` of the repo at a given ref, and the
  README's commands verbatim, each step's exit code and output kept. The
  three readers are fresh subagents with a clean clone of master in the
  scratchpad, the README and what it links, and no other context; long
  steps (full pytest, cocotb) are left to the CI job, and the readers say
  so where they stop.
- Subagents: two at a time at most; red team rounds one at a time, in
  the order above.

### Q-010 (Ahan, 2026-12-26): the bench checks before filming, in rounds until stopped

Verbatim: "Loop until I stop you. Work in rounds, and commit and push at the end of every round so
that stopping at any moment loses nothing. Findings only: do not edit fw or master. No AI
attribution in commits. Don't ask me questions. 1. First, the bench checks on fw
(tools/evening.py, bench_record.py, the sweep and each test's check). Tonight they gave one false
pass (8.8 passed on a flat line, FB-045) and several false fails (FB-046 to FB-054). For every
check used by video 1 and by the 60-row sweep, take the recordings in captures/bench_1225 and
damage them: a flat line, the wrong pin, one bit flipped, the wrong rate, a stale file from an
earlier run, an empty file. Every damaged recording must fail its check. I film again tomorrow, so
put anything that still passes at the top of docs/QA.md under "Fix before filming", worst first,
with the exact command that shows it. 2. Check docs/bench_1225.md and BENCH 8.9 against the raw
logs: every number, time and pass or fail. Check that the three filmed sweeps and the harness
changes between them are described as they happened. 3. When master records the D-110 reruns,
re-check P1, P2, P3 and C1 to C4 with new planted bugs of your own, not the ones they were fixed
against. Report each as closed or still open. 4. Then keep going in rounds with new kinds of
damage, and keep the farm running."

Defaults: work on a private checkout of fw (0caa98c), reading the fw worktree's untracked captures
in place and writing nothing there; no bench hardware, no WaveForms; damage is applied to copies.

## Worklog

### 2026-12-21

- Master's latest runs all green (check, test, docs, faults, protocols,
  sigrok, magic, pdn_check). Worktree `.claude/worktrees/qa`, branch
  `qa` from `origin/s3b` (00a4941), the candidate named in s3b's
  HANDOFF.
- Fuzz farm: `test/qa/fuzz/harness.cpp` and `build.sh` (Verilator 5,
  the top with NCORES = 3, MEM512 = 1, the vendored SRAM models,
  `--no-timing` for the macro's `#0` check), `tools/qa/fuzz.py`
  (generator, render, compare, ddmin minimiser, shards), workflow
  `.github/workflows/qa_fuzz.yaml`. Local smoke test: 9 runs, about
  700,000 compared cycles, one divergence: H1 (IRQEN one cycle early),
  minimised to one host write; reproducer
  `test/qa/repro/h1_irqen_e3.json`. After `irqen_e3` went into `KNOWN`,
  eight seeds of 80,000 cycles passed.
- Gate-level fuzz path: `test/qa/fuzz/gl_tb.v`, `build_gl.sh`; on gds
  run 50219179772's netlist 66,120 compared cycles (seed 11), no
  divergence; the H1 reproducer diverges on the netlist too (chip cycle
  132). Shard 3 of `qa_fuzz` runs it from the next dispatched run on.
- Red team 2 (reset, host port): H2, reads past data byte 255
  (`byte_idx` saturates in both host kinds). Confirmed: the cocotb test
  fails, and both reproducers diverge model against RTL (the model
  follows 10.4). Reset: nothing (Yosys flop pass, one-cycle reset from
  all-X). Red team 3 (crossbar ownership) started.
- Generator: rare long reads with H2 masked (Q-005). Local shard seed
  500: 49 runs, 6,805,348 compared cycles, no divergence.
- NUMBERS.md drafted by a subagent from s3b 00a4941 and fw bd02148: 204
  rows, 32 stale, 12 needing a cloud run, 18 without a reproducer, nine
  disagreements between files.
- Coverage: `qa_coverage` 50903812089 green; suite on the hybrid line
  82.1%, toggle 80.2%; tile 0 has 5 points open (BFNE taken, four
  `default` arms); keyer-s0's modules 15 to 74% (the suite barely
  drives tiles 1 and 2). The fuzz harness gains a coverage build
  (`QA_COV_DIR`), and `qa_coverage` a fuzz job (Q-006).
- Red team 3 (crossbar ownership): S3, 16.1's two bullets disagree on
  pin 10 in an unselected tile; the RTL follows the first. Confirmed:
  the cocotb test fails, its two controls and the two other probes pass.
- Formal covers for unreachable `default` arms (`test/qa/formal/`):
  `keyer_pins.v:159` and `keyer_core.v:410` unreached, control reached.
- Cloud, dispatched: `qa_coverage` 50908410481 (suite plus the red team
  and smoke modules, plus 60 minutes of fuzz on a coverage build);
  `protocols` 50908695029 on qa (the catalogue on the candidate's RTL,
  NUMBERS group C). Red team 4 (replay and serializer pin writes,
  stuck states, capture and replay registers) running.
- Red team 4: S4 (IMEM_DATA word read at its request, so a capture
  write inside the read window is not seen) and S5 (one-byte CAP_CFG
  write ignored; the model agrees with the RTL). Both confirmed: 2 of
  the 4 tests fail, 2 probes pass.
- Red team 5: H3, a host PC write landing in the cycle the other thread
  commits START runs the old PC's word once. Confirmed: the cocotb test
  fails, and a model-against-RTL reproducer found by sweeping the
  write's timing (gap 60 of 0 to 299) diverges (model uo[3], RTL uo[2]).
- Red team 6 (stage 3b, mode 3): nothing; five probes pass (re-run
  here: 5 of 5). Its note on SERCFG meeting the MISO capture checked
  model against RTL by a directed sweep (1,080 runs, every slot of a
  frame, T = 1 to 3, all cpol and cpha): no divergence. The generator
  now sometimes has the other thread of the transmitting tile abort
  with SERCFG at an arbitrary cycle; local shard seed 600: 61 runs,
  7,614,572 compared cycles, no divergence.
- 22:29 UTC: qa_fuzz 50902880294 and 50903011486 and qa_coverage
  50908410481 cancelled (the hardware session's `mutation` 50898517842
  had been queued since 22:17; the brief allows this). Nothing of them
  was kept: the shards uploaded only on success. Now each shard writes a
  summary from its finished runs and uploads it even when cancelled
  (`fuzz.py summarise`, `if: always()`). The farm is dispatched again
  once the mutation run has runners.
- 22:46 UTC: the mutation run has its 16 shards running; farm
  re-dispatched (qa_fuzz 50917668983, 150 minutes, chained, gate-level
  shard on gds 50219179772) and qa_coverage 50917673877 (suite plus the
  QA modules, 60 minutes of fuzz on a coverage build).
- Red team 7 (256-word tiles against keyer-s0's spec): S6, bit 3 of the
  CAP_CFG and REP_CFG group bytes reads 0 (both tile kinds; the model
  agrees with the RTL). Confirmed: 1 of 4 tests fails, 3 probes pass.
- Red team 8 (chip level): nothing; four probes pass (re-run here: 4
  of 4). Red team 9 (SEMANTICS read whole for contradictions) started.
- Red team 9 (the spec's own consistency): S7 (START timing, 9 against
  2.1) and S8 (ARM with length 0, 14.2 against 14.4); both tests fail
  here (2 of 2). Its wording-only list goes in the red team table.

### 2026-12-22

- qa_fuzz 50917668983 done: 4 shards, 7,695 runs, 1,780,839,341 compared
  cycles (3 RTL shards 1,756.5 M, gate level 24.3 M), 1 divergence; the
  chain dispatched 50949692033. The shard had not minimised it (found in
  its last 10 minutes); minimised here to 4 host events (a long IMEM_DATA
  read while the replay engine runs, then CR_COUNT): the 0.12 model's
  per-byte IMEM_DATA sampling used the memory port in other cycles, so
  the replay engine's `rep_k` differed. It agrees with the 0.12.3 model
  (S4 settled): not a chip bug. Saved as
  `test/qa/fuzz/found/min_282703728000673.json`. Target of 10^9 compared
  cycles met.
- qa_coverage 50917673877 done (suite plus 60 minutes of fuzz): hybrid
  line 1132/1142 (99.1%), toggle 97.3%. Ten points left: eight `default`
  arms, each shown unreachable by a formal cover that fails
  (`run_defaults.sh`, ten tasks, two controls reached), and two `else`
  arms in `keyer_s0_host.v` (extra data bytes to FIFOCLR and REP_CFG),
  which no test sent. The generator now sends 1 to 3 extra bytes on 4% of
  fixed-length register writes (local seed 700: 66 runs, 5.2 M cycles, no
  divergence); the spec says nothing there (S9).
- protocols 50908695029 (dispatched on qa, s3b's `src/`): `rtl` 104 of
  104 catalogue cases pass, `judges` 1,321 passed. NUMBERS PG7 and
  group C updated.
- `qafix` found (D-096 to D-099): all eleven items settled in the spec.
  Merged into qa (f8a0a9a, Q-007). Checked: H1 and H3 reproducers replay
  clean on the new model; the six red-team modules with failing tests,
  rewritten to the new text, pass (16 of 16); H2's new text fails: H2a
  (the RTL's data index stops at 254, the text says 255, and 10.4's PINS
  row already says 254). Farm `KNOWN` is now only `h2_sat`; local seed
  710 on the new model: 79 runs, 5.6 M cycles, no divergence.
- The SBY status database committed by mistake under
  `test/qa/formal/defaults/` is untracked and ignored.
- qa_fuzz 50949692033 (the chain's run, on the 0.12 model) cancelled
  after 23 minutes so the farm's time goes on the 0.12.3 model; its shards
  uploaded their summaries: 287,499,454 compared cycles, no divergence.
  Total 2,094,274,042. The next run waits for `check` on qafix
  (50940795955, queued) to get runners.
- New farm run qa_fuzz 50953568879 (qa 02abf61, the 0.12.3 model,
  chained) started 02:24 UTC once nothing of the other sessions was
  queued.
- `keyer_s0_host.v:268` and `:272` reached by a directed run
  (`test/qa/repro/cov_extra_bytes.json`) on a local coverage build;
  `qa_coverage`'s fuzz job replays `test/qa/repro/cov_*.json` from now
  on. Commit d45f0c9's message says the workflow parses as YAML; the
  check in that command had failed to run (no `yaml` module in that
  Python) and was run after the commit: PyYAML and Ruby both parse it.
- Red team 10 (open-drain pads with the crossbar under 0.12.3, recovery
  without a hard reset): nothing. Two probes, both passing here (2 of 2);
  its spec checker is shown live by a mutant (22,965 mismatches).

- Timing-checker fuzz (Q-008 item 5), by a subagent, results checked
  here: 3,000 programs, 0 BUG inside the checker's rules; two holes
  outside them (T1 computed jumps, T2 thread entries fallen into), both
  reproduced here (checker exit 0, model late). Measured against shipped
  firmware with scratch patches of `keytiming.py` (not committed: not
  QA's file): no verdict changes. The reproducer tests are strict xfail
  so `run_all.sh` stays green and an XPASS flags the fix.
- Mutant sensitivity tool (Q-008 item 4), by a subagent: 6 mutants
  locally at 2 M cycles, 3 caught, 3 missed. One miss was a generator
  blind spot (status bit 10 never reached a pad); fixed in fuzz.py (both
  status bytes pushed). The cloud sample waits for the farm's 4 jobs
  (the 4-job cap).
- Race sweep (Q-008 item 3): 30 pairs, 56 pair-tiles, offsets -32..+32,
  3,640 runs, 28.9 M compared cycles, 0 divergences. The first sweep's
  zero was partly vacuous (11 pair-tiles had one outcome on the model);
  the outcomes check is now part of the tool and is recorded beside the
  table, so a zero is reported only with the evidence that the pair races.
- Mutant sensitivity run 50977847844: 56 of 60 caught (95 % weighted),
  median 597 k cycles. One miss equivalent at the pins (an unused fourth
  tile); three were generator blind spots, now covered by three directed
  scenarios. qa_mutsens.yaml was never registered by GitHub (a [skip ci]
  push does not), so its jobs moved into qa_fuzz.yaml behind mode=mutsens,
  sharing the farm's concurrency group (the two never overlap).
- Farm run 50953568879 (first on 0.12.3): 1.44e9 compared cycles, 3
  divergences, all reproduced locally, minimising; triage follows.
- Farm run 50953568879 triaged: its 3 divergences (and a fourth that
  the first fix exposed later in shard 0's run) are the farm's own: an
  empty-outbox read's unspecified MISO byte looped back into the tiles
  (LOOP q = 0), once kept across a reset in capture entries in program
  memory. fuzz.py: the looped-bit rule (only where the two sides' bits
  differ) and per-word program memory taint. A blanket carry across
  reset was tried first and rejected: 34 % of cycles undefined against
  11.9 %.
- The first form of the looped-bit rule noted the undefined state
  mid-cycle, after the cycle counted as compared; mutsens.py's trace
  check caught the off-by-one (its re-check crashed); fixed.
- Missed-mutant re-check: core-c5d1de32 and pins-bae6017d caught by the
  new scenarios; core-eb0259aa equivalent at the pins (prescale read
  only while period != 0, and only SETT makes period nonzero).
- 2026-12-22: merged qafix (SEMANTICS 0.12.4, D-100) into qa. H2a and S9
  settled in the spec: `h2_long_read.json` and `h2_long_read_s0.json`
  now agree with no masking (expect agree), red team 2's long read is
  rewritten to "saturates at 254" and passes on the RTL, its line leaves
  expected_failures.txt, and fuzz.py's KNOWN is empty (h2_sat stays for
  old runs' allow lists). Open hardware bugs: H3, T1, T2.
- 2026-12-22: s3a pushed (SEMANTICS 0.13, the CRC unit, D-093); red team
  11 started on it (spec and RTL only, in a scratch checkout of s3a).
  The farm does not run on s3a: s3a has not merged qafix, so its model
  would bring back S6 to S8 and H2a as false divergences; D-100 puts the
  H3 fix on top of master, with or without 3a, and that is what the farm
  fuzzes next.
- 2026-12-22: h3 pushed (the H3 fix, SEMANTICS 0.14). Merged into qa
  ([skip ci] head, so no gds), harness rebuilt: six reproducers agree;
  the H3 reproducer diverges with the 0.14 model on the pre-fix harness
  (it still discriminates); red team 5 back on the restored rule, 2 of 2
  pass. Red team 12 started on the fix (h3 scratch checkout, spec and
  RTL only). Full race sweep re-running on the h3 harness. Farm on
  cand_ref=h3 waits for the hardware session's queued jobs to get
  runners (others_waiting.py), then dispatches; its gate-level shard uses
  the old netlist until h3's evidence gds (51012864700) finishes, and the
  tally's new final-candidate line counts only h3's RTL shards and its
  own netlist's shards toward the 5e8 target.
- 2026-12-22: race sweep re-run on h3: 3,640 runs, 28.9 M compared cycles, 0 divergences; thread-control pairs still vary in outcome on 0.14.
- 2026-12-22: red team 12 (the H3 fix): nothing in the RTL, 13 probes pass on qa; three planted broken fixes caught; S10 (PC byte 1 to a 256-word tile, spec, low) and wording notes 15, 16 to the hardware session.
- 2026-12-22 09:19 UTC: farm dispatched on cand_ref=h3 (run 51020681027, chained) once no other branch's job was waiting; its gate-level shard is on the old netlist (50219179772) until h3's evidence gds finishes, and does not count toward the final candidate's 5e8.
- 2026-12-22: test/qa/run_all.sh, first full run (qa 780f1bb, h3's RTL): PASS in 9 minutes; started after the firmware session's cocotb run finished.
- 2026-12-22 ~14:00 UTC: h3's evidence gds (51012864700, h3 384d9a0, src 11695fed) passed (gds,
  precheck, gl_test). Farm runs 51020681027 and 51030030212 tallied; 51054416131 (chained, gate
  level still on the old netlist) cancelled so the next run takes the new netlist, and its
  flushed 45 M counted. Final candidate h3: 868,797,835 compared cycles at RTL, 0 divergences:
  Ahan's 5e8 target met. ledger final_candidate.gds_run = 51012864700, so only gate-level shards
  on h3's own netlist count from here. Total 6,188,529,593. Next run dispatches with
  gds_run=51012864700 once no other branch's job is waiting (s3a's gds was queued).
- 2026-12-23 04:30 UTC: master frozen at rtl-freeze = keyer-s5 = ff7279b (D-101 3; src 11695fed,
  the tree farmed as h3). master merged into qa (cb89617): qa now differs from ff7279b only in
  QA's files and master's later HANDOFF and WORKLOG. Master's workflows all green. T1 and T2 fixed
  by the hardware session (BUGS 162, 163): QA's two strict xfails XPASSed as designed and left the
  list; 1,800 fresh timing-fuzz programs: no BUG. S10 settled in 0.14.1. Queued farm run
  51234852550 cancelled (it would have gone ahead of the firmware session's queued protocols run;
  its flushed 609 M counted). Final candidate renamed rtl-freeze: 7.75e9 compared cycles, 0
  divergences. NUMBERS re-counted on rtl-freeze for the README's nine [re-count] marks (eight
  have values; mutation waits for the hardware session's campaign); new D10 (HDCP: pass on
  master, removed on fw for its licence). Gate (run_all.sh --full) queued behind another
  session's local pytest and cocotb.
- 2026-12-23 04:42-04:57 UTC: QA's gate on the frozen tree, test/qa/run_all.sh --full on qa b09b924
  (rtl-freeze ff7279b plus QA's files), started after the other session's local pytest and cocotb
  had exited: PASS. 13 cocotb modules, 45 tests, 0 unexpected failures; 6 reproducers agree; 10
  formal covers as expected; timing 4 passed; smoke shard 200 runs, 24,983,380 compared cycles, 0
  divergences; race sweep 3,640 runs, 28,935,616 cycles, 0 divergences. This is the QA condition
  of D-101 3; it runs again in the new repo (Q-008 item 9).
- 2026-12-23 09:55 UTC: farm run 51290386285 on cand_ref=rtl-freeze (gate level on 51012864700)
  started 08:48 when no other branch's job was waiting. HANDOFF (34cc3d9) asks QA for the README
  re-count: already in NUMBERS (b09b924). Corrected the mark count (8 marks; the legend line is the
  ninth match: 7 valued, mutation pending) and noted D-104 2's "35 of 102" (106 in the evidence
  run, 111 on the frozen tree). Mutation campaign: 2 of 4 runs finished (51237673114,
  51237699989); V23 waits for the other two and the hardware session's review.
- 2026-12-23 12:20 UTC: the full mutation campaign's ten new host survivors (run 51237699989,
  keyer_host.v reset lines 252, 254, 257) through the farm: qa_fuzz 51323795740 (mutsens,
  ms_ids; chained farm run 51319882628 cancelled to let it run, its flushed 191 M counted):
  missed 10 of 10 at 47.2 M cycles each. Read against the RTL: all ten are reset values of
  strobes or holding registers that either write the reset value once or are only read
  alongside a strobe that sets them. Written up for the hardware session's review (QA.md, Farm
  sensitivity). Campaign: ser+pins 51237686716 was cancelled at 11:42 UTC, so V23 still waits.
  Farm on the frozen src: 9.17e9 compared cycles, 0 divergences. Farm restarts on rtl-freeze.
- 2026-12-24: Q-009 item 2, nandland SPI_Slave. The project's current master is e12af34, the
  pinned commit. QA's own Icarus tests (test/qa/outside/nandland_spi_slave/run.sh): the
  claim's symptom holds exactly (E4h read as F2h at rising edges; A5h A5h as D2h D2h; correct
  before falling edges; 15 of 15 MISO changes at rising edges). Its cause is half right: in
  simulation the TX bit counter's restart at 7, with bit 7 preloaded, makes the read late;
  the negedge variant still fails and a restart at 6 alone passes in modes 0 to 2. Modes 1
  and 2 fail too, mode 3 passes, w_CPOL is unused. Finding F1 for the firmware session.
- 2026-12-24: two subagents started: sigrok drafts (the six ranked first) against current
  upstream, and red team 13 (formal/timing, plant bugs of its own).
- 2026-12-24: Q-009 item 1, the six sigrok drafts ranked first, by a subagent (spec: the
  drafts' claims only, its own captures, current upstream): all confirmed on libsigrokdecode
  master 71f4514 (unchanged since the drafts' pin) and sigrok-cli master f44dd91; none fixed
  upstream (sigrok.org bugzilla unreadable: 403; the GitHub mirror's PR #138 fixes one of the
  jtag cases only). sdcard_spi is wider than drafted (every ACMD but 41 raises; the draft's fix
  would still raise). Patches in git format-patch form (author a placeholder) plus sigrok-test
  cases, in docs/upstream/sigrok/patches/. QA re-ran avr_isp itself on a clean checkout of
  71f4514: KeyError 255 unpatched, the decoder's own warning patched.
- 2026-12-24: Q-009 item 1, the other 22 sigrok drafts (same subagent, resumed; it split the
  work over four helpers of its own, which went past the two-subagent limit while red team 13
  ran: recorded, not repeated). 18 confirmed with patches; sdcard_sd (a missing feature) and
  output-logic (a 0.5.3 library issue) not decoder defects; adxl345 half confirmed; ltc242x
  reproduced, unverified for FACTS (its data sheet did not fetch). Three defects not in the
  drafts (nrf905 CHANNEL_CONFIG, xfp thresholds one byte early, cjtag's 4-wire crash), and
  cjtag shares jtag's Pause defect. All 37 decoder patches apply together on 71f4514; 92 of 96
  sigrok-tests pass with them (the 4 are old avr_isp tests failing on master already). QA
  re-ran ds1307 and mcp230xx itself on a clean 71f4514: as reported. Scratch paths in nine
  traceback diffs replaced with <libsigrokdecode-71f4514>.
- 2026-12-24: Q-009 item 4, red team 13 (timing proofs) done: finding P1 (evidence, medium).
  18 planted bugs, 8 caught, 10 pass the suite; each of the 10 fails a check that passes on
  the frozen RTL (test/qa/redteam_13/). QA re-ran t_pin_pipe: tile_F PASS on both tile kinds,
  tile_G counterexample at frame 38, simulation 104 of 104 checks fail; and p_rep_drops_core:
  pins_P PASS, pins_X counterexample at frame 3; frozen pins_X, s0pins_X, core_R PASS (PDR).
  Scripts' scratch paths made relative before commit.
- 2026-12-24: Q-009 item 3, reader 3 done (test/qa/clean/readers/reader3.md). All three readers
  were stopped by the listing step (keyerasm writes no -l with --check-timing) and by plain
  `pip` with no Python or venv advice; all three flagged the README placeholders, "tile" used
  two ways, and the run-time and test-count disagreements.
- 2026-12-24: Q-009 item 3 done. CI run 51515502345 (mode clean, master at dispatch): on
  python:3.9-slim and ubuntu:24.04 the quickstart and flip pass and the clone stays clean; the
  playground build fails without pytest (F2, firmware) and the page 404s; keyerasm writes no
  listing with --check-timing (C1); `pip` is absent on Ubuntu and a Mac, a venv works (C2);
  with it, pytest tools/ 2,263 passed in 40 min 48 s (the README's figure holds) and
  `cd test && make` 107 pass, 4 skip, 0 fail on Icarus 12.0; dayone needs micropython, the
  Ubuntu package works (C3). The three readers' stalls are C4 (wording) and F3. Results in
  test/qa/clean/.
- 2026-12-24: Q-009 item 4, red team 14 (formal/lec): seven planted cases predicted to pass the
  check wrongly (test/qa/redteam_14/: two shorts, a cell model the netlist defines itself, an
  undriven RTL wire, simulation-only RTL, a sensitivity list, VERILOG_DEFINES). Shown locally
  by Icarus (MCID read differs) and a partial lec run; the full runs are qa_fuzz mode lec on
  master's formal/lec and gds run 51012864700, dispatched by a watcher when no other session's
  run is queued. Red team 15 (gate-level and SDF controls) started.
- 2026-12-24: Q-009 item 4, red team 15 (gate-level and SDF controls) done: finding P3. QA read
  gl_full.yaml's delays step on master: no `shell:`, so `bash -e` without pipefail, and
  `sdf_delays.py ... | tee` cannot fail the step (G1 holds). Large downloads left out of
  test/qa/redteam_15/ (fetch from gds run 51012864700). Findings P2 (red team 14) and P3 in
  QA.md under the hardware session.
- 2026-12-24: Q-009 item 4, red team 16 (docs/LATENCY.md on the RTL) done. Every number
  reproduces on NCORES=3 MEM512=1 with QA's own SPI-programmed testbench and a 7 ps sweep; the
  table's statistics reproduce exactly from the harness's seeds. Findings F4-F7 (firmware,
  low): the answer loop misses edges closer than 4 high / 6 low cycles (QA re-ran it), the
  setup/hold wording, BENCH 8.5's scope, and the latency workflow's configuration.
- 2026-12-24: Q-009 item 4, red team 17 (playground against the command line) done: ordinary
  use matches byte for byte (52 catalogue runs, 27 UART runs, VCD sha256, served files); F8-F11
  for the firmware session. QA read index.html:189 on master: the no-flip verdict is printed
  without a comparison (F9 holds). All five red-team targets of item 4 are done; red team 14's
  full runs are qa_fuzz run 51537713942.
- 2026-12-24: red team 14's full runs (qa_fuzz run 51537713942, master's formal/lec on gds run
  51012864700): the control passes and all seven planted wrong designs pass (EQUIVALENT,
  15312 of 15312 points), qa_short_d included. P2 updated. Q-009 is complete; the farm resumes
  on rtl-freeze.
- 2026-12-26: Q-010 item 1, round 1: 5,121 damaged recordings through every check of video 1
  and the 60-row sweep; F12-F19 published as "Fix before filming". Round 2: the 403 inverted
  bits that passed, sorted by what sigrok reads (30 change something); the chip's own capture in
  8.5 (F12); an old VCD in 8.8 (F13); an old results file in the sweep (F23); 8.4 on two flat
  files (F24); jtag_master's scan type (F25). Round 3: 1,435 bench-like damages, 360 pass, 128 of
  the 140 decoded read the same. The filmed lines equal the golden model on 55 of 59 rows compared.
- 2026-12-26: Q-010 item 2: docs/bench_1225.md and BENCH 8.9 against the raw logs: F20-F22.
- 2026-12-26: Q-010 item 3 (D-110 re-check): C1, C3, C4 closed; C2 closed after a second fix
  (python3-dev, make; runs 51915158441, 51920213969); P3's G1-G6 closed, P3b found, fixed by
  3696bf3 and closed; red team 19 on P2 (18 of 30 wrong designs accepted at 62eb9d0, four proved
  in full, run 51923558861), fixed by 30633fa, re-checked with 14 more and closed; red team 18 on
  P1: 25 of 38 new bugs not caught, P1b open. Corrected: QA had written that every wire delay was
  placed in the SDF run; 191 to 198 per corner were dropped, all 0.000 or 0.001 ns.
- 2026-12-26: farm at 34.54e9 cycles on the frozen tree, 0 divergences; its chain runs to
  2027-01-18. It stood still for about two hours today while the clean-machine and lec runs used
  its slot.
- 2026-12-28 (Ahan's re-check round of 12-27, on master 620cba2 merged as 0e3a44d): the two farm
  divergences on the frozen tree traced to QA's harness and fixed there; P1b does not hold (18 new
  bugs, 35 plants, 27 not caught: 19 on tile wiring that no page lists, 8 on values the page
  excludes); F1 to F25 re-checked with new damage, 22 closed, F10, F15 and F20 open (low); bench
  records 8.4 and 8.12 to 8.17 against logs and recordings, measurements all right, F26 to F32 on
  sentences, F33 to F36 found on the way; NUMBERS re-counted, 63 rows, 3 wrong, 7 stale. 8.17 was
  read at 965e43a (branches fw and fwmerge2), which is not on master. Slip of QA's own: the first
  sweep run lost time re-running the model on every copy (its cache was never written under a time
  limit); re-run with the bench's own cache.
- 2026-12-28: the hardware session's corrections read at 3f5f9ff (branch qafiles, D-118): README and
  EVIDENCE claim nothing that J or K breaks; four sentences of PROOFS.md do or leave them out (low).
  F20's "32 results" is still there. Reading only: the Mac was left to the final dry run.
- 2026-12-28 (Ahan's red team of branch proof2, 8e71b75): the 18 P1b bugs planted again with QA's own
  text, all caught on both tile kinds; round 1, 30 new bugs: 16 caught, 4 refused, 10 pass; round 2,
  30 around those: 7 caught, 3 refused, 20 pass. Five places: reset cycles, the tiles' clock at the
  top, the macro's BIST and delay pins, the tile kind, the encodings and `ifdef` text. PROOFS.md read
  against the tasks (table in "Red team 20"). A 12-line patch tried on a copy: 43 of 43 still pass,
  17 of the 30 closed; proof2 and master not touched. Which other test sees each bug is by reading,
  not by running them. Stopped after two rounds, as asked.
