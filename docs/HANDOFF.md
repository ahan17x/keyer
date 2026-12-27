# Handoff: state of the project and the next task

Updated 2026-12-27 (Claude Code session 13; master frozen at `rtl-freeze`). This is the first file a
session reads. Keep it short: what exists, what is decided, what is open,
what to do next.

## Status (director: read this first; 20 lines, kept current)

```
Freeze:   FROZEN 2026-12-23: keyer-s5 = rtl-freeze = ff7279b (src 11695fed
          = gds 51012864700's). No hardware changes (D-104, D-108, D-110)
Order:    D-111 (Ahan 12-26): rounds until stopped; round 1 = D-110's rest,
          then the SDF extension in batches (GL_SDF.md 9), no questions
D-110:    DONE, green on gds 51012864700: lec 51929305443 (32 of QA's refused),
          gl_full 51659526282 (109, 3 x 13), gl_catalogue 51659529779 (109);
          claims updated; QA asked to re-check (table below)
Learn:    merged 12-26 as written: 8 of 20, disclosures kept
SDF ext:  DONE: the 97 undrawn, 291 of 291; the 12 drawn repeated, 36 of 36
          (GL_SDF.md 9)
Move:     not before Ahan's go. Dry run 6 rehearsed with fw 175a365: a, c, d
          PASS, b but one test, fixed (BUGS 205). Once more after fw merges
Campaign: DONE: 3,478 mutants, 3,340 killed, 0 survived (BUGS 190)
QA:       chip bugs: none open. QA closed P2, P3, P3b, C1 to C4; P1b fixed
          12-26 (BUGS 202, D-112), QA to re-check. F1-F25: fw session
Firmware: fw 175a365 green, merged on branch `fwmerge` only (D-114): master
          waits for Ahan's word on the Ethernet-port run (try it or skip it)
```

## Resume here (2026-12-26, session 13; D-111)

Working branch: **`master`** (frozen `src/`). Read runs with `gh run view <id>`
one id at a time; watchers list ids literally and keep stderr (BUGS 160).

1. **The SDF extension** is done (GL_SDF.md section 9, batches 1 to 6).
   Nothing is running for it.
2. **QA's answers** to the table below: `git show origin/qa:docs/QA.md`.
3. **Repo move**: finish the list below as its parts arrive; not before
   Ahan says go. Runbook: `scripts/repo_move/README.md` on the local branch
   `repomove`.

**The `fw` merge (D-114).** It is on branch `fwmerge`: read that branch's
runs. When Ahan has said skip or tried: `git fetch`, bring `fwmerge` up to
date with master and `fw` if either moved, then push it to master, then
dispatch `gl_full` on gds 51012864700. The merge scripts, if it must be made
again: `fw_merge_resolve.py`, `fw_merge_pages.py`, `fw_merge_bench.py`
(`scripts/repo_move/` on the local branch `repomove`), then
`tools/build_site.py`.

### What is still missing for the move (2026-12-26)

| Missing | Whose |
|---|---|
| `fw` merged. At 175a365 (12-27 07:45; not declared the last) it has a fix for each of QA's F1 to F25 and for the two gaps this session found in the bench comparison (WORKLOG 12-26, 18:20); QA is to re-check F1 to F25. The merge is rehearsed on 175a365, the whole `tools/` suite passing on the merged tree (WORKLOG 12-27, 08:15): seven conflicts (`.gitignore`, `docs/GATELEVEL.md`, `docs/GL_SDF.md`, `site/playground/glue.py`, `site/playground/index.html`, `test/tb.v`, `test/test_catalogue_pads.py`), resolved by `scripts/repo_move/fw_merge_resolve.py` on the local branch `repomove`; run it in the merge's worktree, then `fw_merge_pages.py` beside it (README, info.md, VERIFICATION, DAY_ONE and dayone's counts for the new I2C and SPI firmware), then the whole suite and `cd test && make COCOTB_TEST_MODULES=test_i2c_master_rates` and `test_spi_slave_modes` (no workflow runs these two). It stops if `fw` has changed the text it expects. **Do not merge before the firmware session says its last hash is sent**: Ahan may still try a frame into a real Ethernet port. Its PEERS.md says 8 ns now | firmware session, then this one |
| All workflows green on `fw`'s last commit. On 175a365 `check` 52111147053, `docs`, `latency`, `test`, `protocols` and `sigrok` pass. `faults` passed on 787df8e (its files have not changed since). `dayone` 52081716212 is red on two expected word counts (uart.s 43, i2c_master.s 117); the merge fixes both, shown on the rehearsal | firmware session |
| `fw/i2c_master.s` gets new words with the merge (exact 100 and 400 kHz; 117 words, was 139). It is not one of the 109 of the catalogue, so gl_catalogue and the SDF results stand. What ran the old words: `test/test.py`, `test_host.py` and `test_keyer_n.py` (rerun by `test` on the merge push); `gl_full` 51659526282's zero-delay suite (dispatch it again on gds 51012864700); the outside cores' cases 2 and 4 (`docs/outside_cores.md`); the sigrok recordings (`sigrok`). Its pages are written by `fw_merge_pages.py` | this session, after the merge |
| The bench results of 12-25 and 12-26, onto master with the `fw` merge (BENCH 8.9, `docs/bench_1225.md`, `captures/bench_1225/`). They are in: the fourth filmed sweep (12-26 10:50 to 11:57, 3298414) passes 60 of 60, and passes again under the fixed checks, judged here from the recordings in git (ecfe77a). The earlier filmed takes did not pass (take 3: 59 of 60, the harness's fault, FB-054); cite it with them. It may be cited as "every line's edges as the golden model's", with the tolerances: 2 samples and 0.5 % of the distance, a pull-up's rise up to 2 us late, and the edges of the first 64 cycles counted but not timed. These 60 are the bench's list, not tier 2's 60 (59 pass). BENCH 8.4 (capture and replay, not filmed): a fail at 16:44 on the harness, then a pass at 18:13; cite both. The night of 12-27, not filmed (BENCH 8.12 to 8.15): USB keyboard on the Mac, a fail on the capture's limit, then a pass; the display at Fast-mode, 378.8 kHz measured; the board receiving what the AD3 plays, 19 of 21, then 21 of 21, of 51 rows; the 60 MHz bitstream sending one good 10BASE-T frame to the AD3. Nothing has gone into a real Ethernet port | firmware session |
| QA's re-check of P1b (the rest is closed) | QA |
| QA's files on master (docs/QA.md, docs/NUMBERS.md, tools/qa/, test/qa/): docs name them "on branch `qa`", which the new repository will not have (question 11) | this session, once QA's farm ends on 12-27 |
| README's two marked places (the opening paragraph; how the project was made, including AI use), and a read of SUBMISSION section 5, which is written | Ahan |
| A last dry run on the tree with all of the above, all four gates | this session |
| Ahan's go; then the new repository, the push, the rename and the visibility | Ahan |
| After the push: gate (c) on the new repository's own runs (`info.yaml`'s one-line description differs from the frozen one, D-108 1, so it hardens again); the lec, gl_full, gl_catalogue, protocols, seven mutation and five `gl_sdf_ext` dispatches; the fill of the run ids | this session |
| Before the old repository goes private: decide whether the logs of the runs that the new one cannot repeat (`learn` 51655991321, `gl_sdf` 51424814245) are kept anywhere. Their results are in `docs/learn_run.json` and GL_SDF.md; the raw logs end with the old repository's visibility and GitHub's artifact expiry. Default: results alone | this session |

### For QA: please re-check (D-110 6)

All of it is on `master`; use a fresh clone or worktree of the commit this
section is in, not `rtl-freeze` (the chip is the same, src tree 11695fed;
the checks are newer). For each row write "holds" or "does not hold" in
docs/QA.md with the command's own output. "Expect" is what this session
saw; anything else is a finding. `NL` is the freeze's netlist,
`tt_um_ahan17x_keyer.v` from the `tt_submission` artifact of gds run
51012864700.

| Item | Run | Expect |
|---|---|---|
| **P1b** proofs pass (BUGS 202) | `python3 formal/timing/run.py` (about a minute; `JOBS`, default 4, tasks at a time) | 26 of 26 PASS; new: `core_E`, `tile_W`, `tile_H`, both kinds; `pins_X` rewritten |
| P1b your 26 bugs (25 missed, and h02) | `python3 formal/timing/run.py --bugs` (about 2 min) | 95 of 95 runs caught; yours are `rt13_*` and `rt18_*` in `run.py`; also on GitHub, `timing_proof` 51937453946 |
| P1b your own scripts | red team 18's `rt.py` with `E`, `tile_W`, `tile_H` added to its task lists; new bugs of your own, best in the stand-ins' boundary (`free_stub`) and in `pin_ref.sv` against 5.3 | caught, or on the list of the next row |
| P1b the claim | `docs/PROOFS.md`, "Status, 2026-12-26", and the eight sentences your report names | "Still not proved" lists the memory address path, the host's reads, data on the tile's wires, the step to the theorem |
| **P2**, P2b: closed by you at 30633fa | the full proof has since run with those checks: `lec` 51929305443 | 15,312 of 15,312, EQUIVALENT; 32 of your designs refused |
| P2 the claim | `formal/lec/README.md`, "What the check does not cover" | try to build an eighth wrong design that passes and is not on that list |
| **P3** the gate-level run (BUGS 196; cc24bbd..657a394) | `gl_full` 51659526282, artifacts `gl_full_results`, `gl_controls`, `gl_timing_netlists` | 109 and 3 x 13 passes, none skipped; three controls failed as they must; 51,737 cell delays matched at each corner, 0 unmatched. **P3b** (BUGS 199): `python3 -m pytest -q tools/test_sdf_delays.py`, and your eight plants with `--corner nom_slow_1p08V_125C`: n1, n2, n3, n4, n6, n7 refused; n5 accepted (one value is both edges, FACTS V9); n8 accepted (cannot be seen from the two files) |
| P3 G1 to G6 | `python3 -m pytest -q tools/test_gl_shards.py tools/test_sdf_delays.py tools/test_gl_controls.py tools/test_gl_workflows.py tools/test_gl_catalogue.py`, then your red team 15 plants on master's scripts | all pass; S2 (flops without delay), the floating IRQ, the skipped test and the `<error>` result are each refused |
| P3 the catalogue | `gl_catalogue` 51659529779, artifact `gl_catalogue_netlist_control` and the 16 shards' logs | 109 of 109; `ir_rc5` with the IRQ pad cut fails at cycle 0 on uo1 |
| P3 the SDF subset (BUGS 197) | `docs/GL_SDF.md` section 8 against the logs of `gl_sdf` 51424814245 | 36 of 36; IRQ undefined in 0 of 2,234,718 cycles; what each gap means for these cases is stated right |
| New: the SDF extension | `docs/GL_SDF.md` section 9, `.github/workflows/gl_sdf_ext.yaml`, `tools/gl_catalogue.py sdf-ext` | the rules were pushed before the first batch; the order is the key order; no failed case is missing from the table |
| **C1** (BUGS 192; 9cf589a) | `python3 tools/keyerasm.py fw/uart.s -l X --check-timing` | X is written |
| **C2, C3** (d8d656c) | README's install block on a clean machine | works in a venv; the micropython package and the run times are stated |
| **C4** (d8d656c, 9a4607c) | your wording points against README, SUBMISSION and EVIDENCE | taken; the two "Ahan writes this" placeholders stay for Ahan |
| The claims now | README's list at the top, EVIDENCE's three gate-level rows, SUBMISSION, GATELEVEL, VERIFICATION 6d and 7 | nothing says more than the runs above show |

### For the firmware session (D-108; the review's findings in its files)

Checked against the chip on 2026-12-23; each is right.

- `tools/quickstart.py flip --clock 60e6` exits 2 ("tile 1 did not land
  the flip at (39703, 521) (got (39704, 522))"): at 60 MHz the bit period
  is 521 cycles, odd, and a thread acts every 2 cycles, so the flip lands
  one cycle late; the script demands an exact match. Accept a flip within
  one slot of the bit, default to 60 MHz (or say why 12 MHz), and add a
  60 MHz case to `tools/test_quickstart.py`. The README now says the
  quickstart runs the model at 12 MHz; change that line when this lands.
- The quickstart writes `keyer_quickstart*.vcd` into the current
  directory; `.gitignore` now covers the repository root, but a temp
  directory or a `--vcd` option is cleaner.
- `docs/PROTOCOLS.md` does not list eight files of `fw/` (`bitflip`,
  `capture_demo`, `eth_10bt_echo`, `fault_at`, `i2c_meddle`, `melody`,
  `song`, `spi_ser_master`); info.md now says the others are demos and
  engine examples. PROTOCOLS.md's head also uses internal ids (F-004,
  F-005, F-013, FACTORY_LOG.md, a process file) on a page the README
  links: say it in words (D-104 3).
- `--clock 60e6 --baud 9600` ran over two minutes with no progress line.

## Standing instructions (resume from here; DECISIONS has the full text)

A fresh session resumes from "Read CLAUDE.md and docs/HANDOFF.md, then
continue from the Status block". CLAUDE.md's rules hold; these add to them.
Later entries win where they differ.

- **D-071 (Ahan, unattended mode).** N = 3 is the target, 60 MHz stays.
  Never stop to ask: questions go under "Questions for Ahan" with a
  default, and the session proceeds on the default. Stop only on a usage
  limit, with HANDOFF current. At most two subagents at a time, Opus; on a
  usage limit, stop and say so rather than skip a check. The Status block
  above stays 20 lines or fewer. Do not read or borrow other entrants'
  code. RTL freeze 2027-01-03; stage 3 items not through lockstep by
  2026-12-30 are dropped.
- **Merge rule (D-071, D-086), every stage, on its own branch:** setup met
  at all three corners at 60 MHz; 0 max slew, 0 max cap; gds, precheck
  and gl_test green; LVS 0; the `magic` workflow on that run with every
  marker inside a macro box; `pdn_check` green on that exact run (add the
  id to `scripts/pdn_check_runs.json`); lockstep, formal, and a mutation
  run on the changed modules with 0 survivors after review. Each merge is
  tagged `keyer-sN` in merge order; master stays shippable.
- **Every hardening run** is read against the merge rule with
  `scripts/gds_report.py <run> --dir <scratch>`, and gets `magic.yaml`
  and `pdn_check.yaml` dispatched on it
  (`gh workflow run magic.yaml --ref master -f run_ids='["<run>"]'`, the
  same for pdn_check.yaml). pdn_check's "2005 problems" line is its
  self-test on a cut grid and is expected.
- **Runners (D-086 3):** a run used as merge evidence shares runners with
  at most one other hardening run. Pushing a tag starts a duplicate of
  every workflow: cancel those (`gh run list --branch keyer-sN`).
- **D-083 (Ahan):** area is the binding constraint at N = 3; the hold
  (0.1 ns) and setup (5 ns) repair margins do not change. Stage 3 items,
  each its own merge: 3s first (passes; merge pending), then by D-086 4.
  Area recovery allowed: D-076's wire length above 150 um, placement
  density and legaliser settings, placement regions.
- **D-086 (Ahan):** the hybrid is the main line (tile 0 at 512 words,
  tiles 1 and 2 keyer-s0's tile, D-085). `RUN_MAGIC_DRC` 0; Magic runs as
  its own workflow. D-086 4 (the FACTORY tally picks stage 3 on 12-20)
  is superseded by D-091 3: 3b, then 3a if area allows, then 3c.
- **D-091 (Ahan, 2026-12-18):** stage 3 in tile 0 only; the stale outbox
  head is one sentence in SEMANTICS 8 (done in 0.12); die art is back in
  as the last layout step (its own hardening run, no `src/*.v` change,
  dropped if it fails anything); RTL freeze 2027-01-03; on "pause", the
  safe wrap-up (subagents finish within ~15 min or are stopped and
  recorded, push only what passes, undo half-done work, Status and
  "Resume here" current on the working branch, watchers stopped, reply
  "Safe to close").
- **D-094 (Ahan, 2026-12-20; supersedes the dates and limits above where
  they differ).** One subagent at a time. 3b merges as keyer-s4 once its
  check and mutation runs pass. 3a gets **one** evidence gds: it fails the
  merge rule, it is dropped. 3c is dropped. Die art only if Ahan's image
  is in the project folder by **2026-12-23**. **RTL freeze 2026-12-27**;
  then the full mutation campaign on the frozen tree; then the repo move.
  Ahan's bench evening (12-25 or 12-26) does not gate the freeze.
- **D-095 (Ahan, 2026-12-21).** Two subagents at a time to 2027-01-03.
  **QA session** on branch `qa` (its files: docs/QA.md, QA_LOG.md,
  NUMBERS.md; it never edits `src/` or ours). Read "Bugs for the hardware
  session" in `git show origin/qa:docs/QA.md` at least twice a day. A bug
  reported by 2026-12-25 23:59 UTC is fixed before the freeze under the
  usual rules; a later one moves the freeze only if the chip would
  misbehave in documented use (wrong pin level, hang, lost or corrupted
  byte): say so at the top of Status with the new date; anything less goes
  to a "Known limitations" list in the docs. Status lists every QA bug as
  open, fixed or rejected, with the reason. **One machine, three
  sessions:** long jobs on GitHub Actions; before a full local suite or a
  long proof, `pgrep -fl 'pytest|vvp|yosys|sby'` and wait or use the
  cloud; cancel `qa_*` runs that hold back an evidence gds or a mutation
  run. Second subagent: (a) repo-move preparation (history script,
  milestone list under Questions for Ahan, tidy layout, the four gate
  checks as scripts, dry-run in a local scratch repo, nothing pushed),
  then (b) the day-one kit (BoardTransport under MicroPython in CI against
  the model; docs/DAY_ONE.md).
- **The repo move (D-094 5): only after the freeze and its campaign.**
  1. Tidy the frozen tree: CLAUDE.md, HANDOFF, WORKLOG, PLAN,
     KICKOFF_PROMPT, FACTORY_LOG and `.claude/` stay local and are not
     tracked in the new repo; docs grouped into design, verification,
     protocols, bench; DECISIONS, BUGS, FACTS kept (trimmed).
  2. Ahan creates the new public repo. Its history: about 30 to 60
     commits from real milestones, each the project as it stood then, real
     dates, one-line messages, process files absent from every commit. Tags
     keyer-s0 to keyer-s4 and rtl-freeze on commits whose `src/` is
     byte-identical to the old tags.
  3. README says plainly that the repo is a cleaned-up release of a
     private development repo.
  4. Gate before the old repo goes private: (a) one command shows the new
     repo's final tree equals the tidied old tree; (b) every test, proof
     and check passes there, those reading old tags included; (c)
     hardening, precheck, gl_test, magic and pdn_check pass there; (d) a
     script finds no commit hash or run id in the docs that the new repo
     lacks. Only then does Ahan make the old repo private.
- **Two sessions (D-083 5, D-086 5).** The firmware session works on
  branch `fw` and fast-forwards master with its own commits (fw/,
  tools/judges, FACTORY*, FACTS_PROTOCOLS, PROTOCOLS, catalogue); it does
  not touch `src/`, `info.yaml`, `macro/`, `src/config.json`, HANDOFF,
  DECISIONS, BUGS, WORKLOG or FACTS, which are this session's. So master
  moves while a stage is in flight: before moving master to a stage
  branch, fetch, merge master into the stage branch, check that the
  merge adds nothing under `src/`, `info.yaml` or `macro/` (then the gds
  evidence still holds), run pytest tools and cocotb, push the branch,
  then push it to master as a fast-forward.
- **D-087:** stage 3s is SEMANTICS 0.11 section 15.8 (serializer mode 3,
  SPI master, tile 0 only); spec questions Q43-Q46 resolved.
- **D-088:** the hybrid's size switch (`MEM512`) is in the top; `MACROS`
  and `SYNTH_PARAMETERS` in `src/config.json` may change with an entry.
- **D-089, D-090:** `GRT_DESIGN_REPAIR_MAX_CAP_PCT` is 60 (D-090; D-089's
  40 had no effect). Repair settings may change with a DECISIONS entry.
  `.github/workflows/rsz_probe.yaml` (ours) reruns the post-GRT repair on
  a finished run to see what the resizer sees on one net.
- **D-100 (Ahan 12-22):** QA's H3 fixed in the RTL (both tile kinds; D-085
  amended: tiles 1 and 2 are keyer-s0's tile plus that fix, proved under
  one assumption); its own tag; the other QA answers accepted. **Rule for
  later QA findings:** RTL when the chip does something a user of the
  documented chip would call wrong; spec when it was silent,
  contradicted itself, or the difference cannot be seen by firmware or a
  host; say which and why. **Order:** keyer-s4, then qafix and dayone
  into master, then 3a's one gds (merged by 12-25 or dropped), H3 on top
  of master as it then is, the last RTL change and the freeze candidate.
  **Runners:** our evidence runs first, then the firmware session's CI,
  then QA's farm (cancel `qa_*` ahead of ours). `[skip ci]` on docs-only
  pushes. No new features.
- **Privacy (D-060):** the bought song file and its audio stay out of the
  repo and out of anything public. Commits carry no AI attribution.

## Questions for Ahan

11. **QA's files in the release (C4: the fuzz figure and red-team links
   point at branch `qa`, which the new repository will not have).**
   **Default taken:** before the move's last dry run, bring branch `qa`'s
   `docs/QA.md`, `docs/NUMBERS.md`, `tools/qa/` and `test/qa/` onto master
   as QA's report (tidy.py already places QA.md and NUMBERS.md, Q3), and
   point the links at them. Nothing of QA's is edited.

10. **info.yaml's description in the new repository (D-108 1).** The text
   is mine. **Default taken:** "Three two-thread pin-oriented CPUs that
   bit-bang UART, SPI, I2C and more from firmware loaded over SPI, with a
   pin crossbar, capture and replay" (`scripts/repo_move/tidy.py`,
   `INFO_DESCRIPTION`), the only change to info.yaml; the new repository's
   own `gds` run checks it.

9. **Repo move: the evidence commit and the new docs' places.** (a) The
   new repository cannot show the old runs (D-101 6), so the dry run marks
   the final evidence (gds, precheck, gl_test, Magic, pdn_check, lec,
   gl_full, mutation) as `{{run:KEY}}` and fills them with the new repo's
   own run ids after gate (c). That fill is a commit after row 47, which
   MILESTONES does not have. **Default taken:** a row 48, "Evidence: the
   run ids of this repository's runs on the frozen commit", author Ahan
   Shah, dated the day of the fill. (b) The 14 docs added since 12-21 were
   placed by the session (`scripts/repo_move/README.md` lists them:
   EVIDENCE at the top, GATELEVEL and GL_SDF in verification, and so on).
   **Default taken:** as placed.

8. **Mutants that do not compile (D-107).** Three mutants of the top's
   tile-generate guard (`top-1d19c585`, `top-b7a01afc`, `top-c3aabb30`)
   build a tile slot past NCORES whose ports fall outside the buses;
   Icarus and Verilator reject them at every NCORES below 8. **Default
   taken:** a new status `invalid`, outside the score, only for an id in
   `tools/mutate_invalid.md` with the compiler's message, and a test fails
   if a listed mutant ever compiles. The alternative is to count them as
   errors, which leaves the campaign at 3 errors forever.

7. **What remains about other repositories in the new history (D-102 3),
   for your look.** `scripts/repo_move/gate_entries.py` (run by gate (d))
   searched every file of every commit of a scratch build of the new
   history (47 commits, from h3 a7f5d3d, redactions applied by
   `redact.py`): no comparison wording is left ("other entry", "other
   entrant", "public entries", "competitor", "parallel entry", "sibling
   entry", "a friend's entry", "no entry has", "entrants' code"). Only
   these credits name another repository, each with its licence:
   - **thomasgilbert481/tt_um_loom (Apache-2.0):** D-025 (the 512 x 16
     macro recipe and `pdn_cfg.tcl`), D-028 (the sign-off corner, from its
     `docs/tt_cmos5l_facts.md`), D-040 (the recipe), D-061 ("after
     tt_um_loom"); the head of `docs/AREA.md` (the block dimensions from its
     research notes); `macro/RM_IHPSG13_1P_256x16_c2_bm_bist/README.md`;
     `src/config.json`'s source note; `src/pdn_cfg.tcl`'s header.
   - **AKLN0401/Nuntius (Apache-2.0):** D-051 (the 5.0 ns margins and
     timing-driven placement; credited), D-055 (the IR-drop setting and the
     `t84-pdn` branch note); AREA's run row 48846928408 and its
     `t84-margin` lines; FACTS S28, S31 (technical sources) and T21;
     `src/config.json`'s `t84-margin` note.
   Left as written in `src/` (frozen) and `macro/` (gds input): "sibling"
   there means the 512 x 16 macro or, in one `src/config.json` comment,
   "the sibling's run" (tt_um_loom's); both stay. D-071's "Why" keeps the
   post's reasons; D-013 is one line. **Default taken:** this list ships.

5. **QA's H3** (D-097 2): **answered 2026-12-22 (D-100 1): fixed in the
   RTL**, in both tile kinds, its own tag; D-085 amended.
6. **Day-one host-tool behaviour (D-095 4b).** **Defaults taken:** `load`
   zeroes both PCs (BUGS 141: info.md's I2C step started mid-program);
   `--core K` restores the tile select afterwards (BUGS 142); the board
   half of keyerhost.py is split from the PC half so the board compiles
   less (FACTS T50: memory). BUGS 140: keyerhost.py did not compile under
   MicroPython at all (an `await` in a comprehension, since 12-14); fixed
   on branch `dayone`.

4. **The repo move (D-094 5, D-095 4a): approve the milestone list and
   nine questions.** Prepared and dry-run on the local branch `repomove`
   (not pushed; worktree `.claude/worktrees/agent-a94c8f74d602e01fd`,
   files in `scripts/repo_move/`): `MILESTONES.md` (44 old commits plus
   keyer-s4, the freeze and the tidied final tree; real dates, one-line
   messages), `QUESTIONS.md` (Q1 to Q9 with defaults), `README.md` (the
   runbook), `tidy.py`, `build_history.py`, `gate_a.sh` to `gate_d.py`.
   Dry run: 45 commits, no process file in any, tags' `src/` identical to
   the old tags, gate (a) passes; gate (d) finds 77 old commit hashes and
   105 old run ids in the docs (the rewrite rule is Q2); no song, MIDI,
   audio or token in any commit. **Defaults taken:** Q1 `rtl-freeze` goes
   to the 12-27 freeze, the 12-11 one becomes `freeze-2026-12-11`; Q2
   milestone hashes rewritten to the new ones, others to dates, the final
   evidence runs replaced by the new repo's, older run ids to "run of
   <date>"; Q3 QA_LOG is a process file, QA.md and NUMBERS.md go to
   docs/verification; Q4 `docs/review-of-tt_um_loom.md` dropped from every
   commit, commit email unchanged; Q7 the docs grouping as proposed; Q8 the
   individual pre-registration commits are lost in the rebuilt history and
   faults.md / heldout.md say so; Q9 the old repo is renamed `keyer-dev`
   before the public `keyer` is created. DECISIONS, BUGS and FACTS keep
   every entry (code cites 74 decisions, 62 bugs, 125 facts); "trimmed"
   means process-only DECISIONS entries cut to one line. Pre-move fixes P1
   to P6 (scripts only) are listed in the runbook.

   **The milestone list (D-100 6), for approval before 12-27.** One row
   per commit of the new repository: the old commit's tree without the
   process files, its real author date, the message below. Rows 33 and 41
   (made on the firmware branch, pre-registrations) join the main line as
   merges at rows 37 and 44, so their real dates survive. Rows 45 to 49 do
   not exist yet. **Defaults taken:** 3a, if merged, is `keyer-s5`; the H3
   fix is the next tag (`keyer-s6`, or `keyer-s5` if 3a is dropped);
   `rtl-freeze` goes on the H3 commit if nothing follows it (rows 47 and
   48 then one commit with both tags).

   | # | Old commit | Date | Message | Tag |
   |---|---|---|---|---|
   | 1 | 8616b33 | 2026-10-01 | ISA v0.1, assembler, instruction-set simulator and the first firmware (UART, SPI, I2C) with protocol-model tests (the project was named Loom) | |
   | 2 | ad24a2d | 2026-10-01 | First RTL and the SPI host interface; cocotb runs the RTL in lockstep with the simulator | |
   | 3 | 090f90e | 2026-10-01 | Formal proofs: FIFO, pin unit, core timer and thread properties | |
   | 4 | a9dd6e3 | 2026-10-02 | Project renamed Keyer (D-017) | |
   | 5 | f03f726 | 2026-10-02 | Cycle-exact contract (SEMANTICS.md) with the deadline timer; golden model rewritten from it alone (D-012, D-018) | |
   | 6 | 6e02d4b | 2026-10-02 | Capture and replay of pin waveforms (D-020, D-024) | |
   | 7 | 794dfac | 2026-10-03 | Gate-level test mode; first hardening run logged (D-026, D-027) | |
   | 8 | 8dab03a | 2026-10-04 | The IHP 256 x 16 SRAM macro becomes the program memory (D-028, D-029) | |
   | 9 | 043091d | 2026-10-04 | Registered one-hot thread select (D-030) | |
   | 10 | 1cb0f70 | 2026-10-04 | Firmware for JTAG, WS2812, PS/2, SWD, I2C target and SPI target, each with a protocol model and lockstep tests; mutation tool; Alhambra II FPGA build | |
   | 11 | a56aae4 | 2026-10-04 | Carry-save WAITD completion test (D-034); MISO idle level settled (D-033) | |
   | 12 | 41c82bf | 2026-10-05 | Serializer engine with USB low-speed device and 10BASE-T transmit firmware (D-036, D-037) | |
   | 13 | da3e126 | 2026-10-05 | First full mutation campaign: 1,445 killed, 88 equivalent, 9 survivors taken to the spec (D-038) | |
   | 14 | 26604f8 | 2026-10-05 | SEMANTICS 0.5 host-interface rules (D-038); spec vectors for the protocol models; assembler timing check for every WAITD | |
   | 15 | 71d8a6d | 2026-10-05 | Serializer overrun and abort rules (D-039); max-slew repair margin (D-041) | |
   | 16 | 501d9d5 | 2026-10-06 | Max-cap repair margin 30% (D-043); program memory stays at 256 words (D-040) | |
   | 17 | dea6e2c | 2026-11-12 | External facts audited against fetched sources (FACTS.md) | |
   | 18 | 6ad6e52 | 2026-11-12 | CS_n timing rule in SEMANTICS 0.5.1 and the IMEM_DATA write margin in the RTL (D-047) | |
   | 19 | b541f4d | 2026-11-13 | Last hardening run on the old flow; tile size and flow decided (D-045, D-051) | |
   | 20 | 582263d | 2026-12-11 | 8x4 tiles on the ttihp27a flow, its power grid and one PSM waiver (D-051, D-055) | |
   | 21 | 6e2837f | 2026-12-11 | First RTL freeze (D-056) | freeze-2026-12-11 |
   | 22 | 1bdf511 | 2026-12-11 | sigrok decoders check the recorded wire traffic (verification layer 10); tapmelody | |
   | 23 | 664d1e5 | 2026-12-13 | The frozen chip brought up on the Tang Primer 25K FPGA for the demo (D-057) | |
   | 24 | 297fc80 | 2026-12-14 | Full-song demo in simulation: MIDI and buzzer from two threads (D-058) | |
   | 25 | 5678b8d | 2026-12-15 | Song demo on the board; the song files stay out of git (D-059, D-060) | |
   | 26 | 6a01ee6 | 2026-12-15 | Tiny Tapeout's official power grid, stripes extended over the SRAM (D-061) | |
   | 27 | e6fb28c | 2026-12-15 | Keyer-N: tiles behind a host front end and a pin crossbar, in lockstep (D-062) | |
   | 28 | 7a5e906 | 2026-12-15 | CAN 2.0A node and two-tile exchanges; every firmware takes its clock at load time, 60 MHz first (D-063, D-064) | |
   | 29 | 20f4d20 | 2026-12-15 | pdn_check, the power-grid connectivity evidence (D-067); SRAM placement for slew and cap (D-068) | |
   | 30 | 8b5c18d | 2026-12-15 | Staged hardware growth with a merge rule per stage (D-071); held-out protocol test pre-registered | |
   | 31 | bac2338 | 2026-12-16 | Three tiles with each SRAM under its tile and wire-length repair (D-068, D-076) | |
   | 32 | a2ca062 | 2026-12-16 | keyer-s0: three tiles at 60 MHz pass the merge rule (D-080) | keyer-s0 |
   | 33 | 9fc5365 | 2026-12-16 | Protocol catalogue pre-registered before drand round 34880212 was published (firmware branch, cut from keyer-s0) | |
   | 34 | 52d857b | 2026-12-16 | keyer-s2: crossbar v2 on three tiles (D-084) | keyer-s2 |
   | 35 | 26cf789 | 2026-12-16 | Stage 1 (512-word program memory, SEMANTICS 0.7) joined with crossbar v2 | |
   | 36 | 0b5cdba | 2026-12-16 | Hybrid RTL: tile 0 with 512 words, tiles 1 and 2 proved equal to keyer-s0's tile (D-085) | |
   | 37 | cafa864 | 2026-12-16 | keyer-s1: the hybrid passes the merge rule (D-086, D-088) | keyer-s1 |
   | 38 | f570790 | 2026-12-17 | Serializer mode 3, the SPI master, passes the merge rule (D-087, D-090) | |
   | 39 | 9aa4c80 | 2026-12-17 | keyer-s3: the hybrid with the serializer SPI master; protocol catalogue tier 2 | keyer-s3 |
   | 40 | 65f6c36 | 2026-12-17 | Stage 3 order (D-091); stage 3b specified, SEMANTICS 0.12 (D-092) | |
   | 41 | be81fdf | 2026-12-17 | Fault matrix pre-registered: the rule, the line flipped and a prediction per protocol (firmware branch) | |
   | 42 | 3af22d1 | 2026-12-17 | Stage 3b: 10BASE-T receive through capture group 7, in lockstep | |
   | 43 | dba5226 | 2026-12-18 | Stage 3b's evidence hardening run passes | |
   | 44 | 16f6f71 | 2026-12-21 | Protocol catalogue tier 2 (T46 to T57) and the fault matrix merged into stage 3b | |
   | 45 | KEYER_S4 | (when tagged) | keyer-s4: stage 3b passes the merge rule (D-094) | keyer-s4 |
   | 46 | KEYER_S5 | (if 3a merges by 12-25) | keyer-s5: stage 3a, the serializer CRC unit, passes the merge rule (D-093, D-094) | keyer-s5 |
   | 47 | KEYER_H3 | (when tagged) | A host PC write that lands in the START cycle takes effect, in all three tiles (D-100) | keyer-s6 (keyer-s5 if 3a is dropped) |
   | 48 | RTL_FREEZE | 2026-12-27 to 12-29 | RTL freeze (D-094, D-100) | rtl-freeze |
   | 49 | FINAL | (after the freeze) | Release layout: docs grouped by topic, development process files removed | |

(Each with the default taken; sessions proceed on the default. Questions 1
and 2 of session 11 were answered on 2026-12-18 at their defaults: D-091.)

3. **Die art: what the image must be (D-091 5; FACTS T28 to T33).**
   On CMOS5L art can only be on Metal4: TopMetal1 is Tiny Tapeout's power
   grid and there is no Metal5. It goes in as a macro in a gap between the
   power stripes, and it takes placement room from the logic under it, so
   the place is beside tile 0's memory, where cells are sparse: about
   35 x 170 um (x 376 to 412, y 6 to 179 on the die). Density allows far
   more (Metal4 is at 21.9% against a 60% cap), so room is the limit.
   **Default:** a 1-bit (black and white) PNG, portrait, at most
   58 x 280 pixels, drawn at 0.6 um a pixel (which meets every Metal4
   width, space and area rule), line art rather than large solid areas (no
   solid patch wider than 50 pixels: metal wider than 30 um needs slits),
   in the project folder by 2026-12-23 (D-094). Pixels that touch only at a corner are removed. The
   top-metal power grid and fill cover it, so it shows only on a delayered
   die (T29). It goes in after stage 3 as its own hardening run under the
   merge rule, with no change to `src/*.v`; if it fails anything it is
   dropped and the last tag ships. No image by 12-23: no art.

## Session 11 (2026-12-15 on): Keyer-N on branch `multi` (read this first)

Ahan's session-11 instruction (WORKLOG 2026-12-15, session 11): the most
competitive design by **2026-12-26** on branch `multi`, without lowering
the verification standard; master and `rtl-freeze` stay the fallback and
nothing merges unless it passes all of step 6. Steps: 1 power grid
(D-061), 2 Keyer-N design (D-062), 3 build (model, RTL, lockstep, formal,
miter, mutation, gl_test), 4 CLK_HZ and 50/60 MHz (D-063), 5 CAN 2.0A and
an I2C pair between cores, 6 harden and merge, 7 FPGA and BENCH. Out of
scope: the core's ISA and 2-thread scheduling, a bigger program memory,
new engines in the core. At most two subagents at a time (Opus); on a
usage limit, stop and say so. If step 6 has not merged by 2026-12-26:
stop, leave master, report the blocker.

State (update after every step):

- Done: master workflows checked; FACTS C15 to C24 (on master, 6833419,
  pushed by the other session with a7bb0c8; master green).
- Step 1 (outcome recorded): run 49634432923 (official recipe, 6a01ee6)
  routed with no DRC and stopped in `OpenROAD.IRDropReport` with PSM-0069
  on nine VPWR stripes over the macro's VDD!/VDDARRAY! OBS (FACTS T24).
  D-065: the official grid stays, `RUN_IRDROP_REPORT` false (names no
  instance, so it holds for N macros). Open: a geometry-derived
  check_power_grid step that fails on any other short (D-065).
- Step 2 done (46884da): SEMANTICS 0.6 section 16, D-062, N = 2.
- Step 3 (in progress):
  - Done:
    - RTL and model merged; tiles named `tile0`/`tile1`.
    - `src/config.json`: two SRAMs at [3.36, 3.78] and [1442.08, 3.78],
      `RUN_IRDROP_REPORT` false, CLOCK_PERIOD 16.667.
    - `formal/xbar.sby`, in check_all.
    - The frozen-design comparison in `test/tb.v` (COMPAT).
    - `test/test_keyer_n.py`: three lockstep tests against keyersim_n.
    - mutate.py and miter_cex.py prove on `keyer_tile`.
  - Pushed e43a72e: `gds` 49663652464 (N = 2, 60 MHz, two macros, the
    D-065 waiver), check 49663652541, test 49663652418, sigrok
    49663652529, docs 49663652611; `mutation` 49663718186 on keyer_front,
    keyer_xbar and the top (224 mutants). Read each; log gds in AREA.
  - Mutation 49663718186 (done): 224 mutants, 220 killed, **0
    survivors**, 4 do not compile (the generate guard `NCORES > K`
    mutated: not viable); keyer_front 183/183, keyer_xbar 32/32.
  - Next:
    - gl_test comes from the gds run.
    - Settle spec question Q23 (MISO in the CS_n-high cycle).
- Step 4 (done, merged): every firmware's timing derives from `CLK_HZ`
  (keyerasm `.assert` refuses a clock a file cannot run at: 10BASE-T at
  50 MHz, melody/song below 48 MHz, USB beyond 1.5% off). The firmware
  tests run at 50 and 60 MHz (pytest 699 passed, 2 skips: 10BASE-T at 50
  MHz). Images at each file's old clock are word-for-word unchanged.
  BUGS 95 to 97. info.md How to test has the clock paragraph (D-063).
  **D-066 (Ahan):** once gds 49663652464 reports, the board driver's
  default clock (keyerhost `clock_hz`) and every firmware's default
  `CLK_HZ` become the hardened clock: 60 MHz if the slow corner passes,
  50 MHz otherwise; nothing silently assumes the other.
- Step 5 (firmware done, 7ff2c7d): `fw/can.s` (256 of 256 words), CAN 2.0A
  at 250 kbit/s between two cores on one wired-AND pin, arbitration, ACK,
  retry, CRC-15, stuffing, error flags; `tools/protomodels_can.py`
  (independent model), `tools/can_host.py`, `tools/test_fw_can.py` (12
  tests, 50 and 60 MHz, sigrok's `can` decoder), D-064, BUGS 91 to 93,
  FACTS O20 to O28, S80, S81. On the RTL: CAN and an I2C
  controller/target pair between the two tiles, in lockstep, decoded by
  sigrok (`can_pair`, `i2c_pair`). Step 5 is done, apart from a FACTS check
  of the 250 kbit/s row.
- **N = 2 and the bench**: CAN takes both threads of both cores, so a
  concurrent CAN + song + OLED run needs 3 cores. Put to Ahan.
- BUGS 98 (the 75 GB runaway): Tk 8.5.9 under the system Python 3.9
  never returns from `update()` in test_tapmelody's window test. Fixed
  (skips Tk < 8.6; the window builds in a time-limited child), and
  `tools/conftest.py` now limits every test (300 s, then a hard stop) and
  the process (4 GB); `test/tb.v` stops a cocotb test 1,000,000 cycles
  after reset. `.venv` is still the Python to use.
- **Power grid (D-067, Ahan decided).** No in-flow IR-drop step:
  `pdn_check.yaml` is the evidence, run on every hardening run (add the
  run id to `scripts/pdn_check_runs.json`; a merge needs it green on the
  exact run). Tiny Tapeout's own example fails the same stock check on
  rc1 (FACTS T25, VERIFICATION layer 7). Issue drafted for Ahan to post:
  `docs/upstream/tt-sram-psm-issue.md`.
- **Hardening runs, merge rule (D-068):** 0 max slew, 0 max cap, setup at
  all three corners at 60 MHz, gds, precheck, gl_test, LVS 0, pdn_check
  green on the exact run, and `info.yaml` `clock_hz` 60000000 in it.
  - 49663652464 (SRAM 1 at x 1442): green, max slew 7, max cap 1.
  - 49688109553 (D-068 first try, SRAM 1 at x 273): green, max slew 7,
    max cap 3. Tile 1's logic sits at median x 1010 um wherever its SRAM
    is (986 before), so the move went the wrong way (AREA).
  - **49701370194 (D-068 second try, 8a32b94, running):** SRAM 1 at x
    902.56 under its logic; `RUN_POST_GRT_DESIGN_REPAIR` with 30% margins
    for the macro output caps; `clock_hz` 60000000 (D-068 addendum). When
    it reports: `gds_report.py`, AREA, add it to `pdn_check_runs.json`.
    If slew remains: placement regions; if cap remains: explicit
    buffering.
- **D-069 (by 2026-12-22):** branch `n3`, gds 49688139810 running with
  the old SRAM positions (x 3.36, 273.12, 542.88), so it likely shows the
  same slew. When it reports: map each tile's logic (AREA's method) and
  put each SRAM under its own tile, plus the D-068 second try's repair
  setting, as the one N = 3 run Ahan allowed with the D-068 fix. The N = 3
  lockstep (`make NCORES=3`, 83 of 83) and the FPGA build at N = 3 (fits:
  13,397 LUT4 of 23,040, 74.7 MHz) are done.
- **D-066 done (merged f3e491b):** 60 MHz is every firmware's and host
  tool's default; the Tang Primer commands pass 50 MHz explicitly (BUGS
  99). `info.yaml` `clock_hz` 60000000 since 8a32b94.
- **D-070 (Q23 settled):** MISO carries data through the cycle that acts
  on CS_n high (what the frozen tile does); SEMANTICS 0.6.1; model
  changed; `make NCORES=8` test in check_all.
- **Bench (step 7):** a subagent is writing `tools/bench_multi.py` (n3:
  CAN on tiles 0 and 1, the song on tile 2, all started in one CTRL
  write; n2: the song on tile 0, OLED then LEDs on tile 1). BENCH section
  6 is written from its interface; every run records at 500 kS/s (BUGS
  101: 5.4's 4 MHz was over the AD3's streaming rate).
- **Core count (asked 2026-12-15).** The real design (front end and
  crossbar included) synthesised by Yosys 0.69 against the typical
  liberty, macro black-boxed: N = 2 318,979 um^2 (19,264 cells), N = 3
  476,146 (28,793), N = 4 632,356 (38,233). Projected utilisation (N = 1's
  placed/synthesised ratio 1.448, plus 28,127 um^2 per macro): 42.9%,
  64.1%, 85.1%. The front end and crossbar add 1.9% over D-062's N copies
  (5,832 um^2 at N = 2), not "well under 1%". N = 3 also exceeds
  `PL_TARGET_DENSITY_PCT` 60, which would have to rise (a config change
  with a DECISIONS entry). Hardening time at N = 2: 1 h 37 min (Magic
  DRC 51 min, routing 27 min; N = 1: about 1 h 03); N = 3 would likely
  take about 2.5 h, inside 4.5 h, but 64% is over the 55% bound.
- The main checkout is shared with another session (hardware demo) on
  `master`; this session works in `.claude/worktrees/multi`.

## What exists (all tests green)

- GitHub: <https://github.com/ahan17x/keyer>, public, branch `master`.
  Workflows: `check` (`scripts/check_all.sh` in full), `test` (template),
  `docs`, `gds` (hardens only on changes to `src/**`, `info.yaml`,
  `macro/**`, or by dispatch; a newer run on a branch cancels the older,
  D-022), and `mutation` (by hand only, 16 shards, D-031).
  `scripts/gds_report.py RUN_ID` summarises a `gds` run for `docs/AREA.md`.
- **Master is the macro design with the one-hot thread select, the
  carry-save `WAITD` (D-034), the serializer engine (D-036, D-037), D-039,
  the repair margins of D-041 (slew) and D-043 (capacitance), and the
  D-047 margin (IMEM_DATA high byte from `wdata_q`).** Hardened on branch
  `d047a` as run 43237692551 on the old flow (`@ihp-cmos5l`): 15,136 cells
  plus the macro, 27.2%, setup +11.85 / +8.83 / +1.93 ns (fast / typical /
  slow), hold clean, LVS and antenna 0, 0 max-slew, **1 max-cap** (the
  macro's `A_DOUT[8]`, 66.4 against 64 fF, all corners), precheck 9/9,
  gl_test passing; merged as D-052. The push of session 8 starts the
  master run, which should equal it: log it in AREA.md.
- **`docs/FACTS.md`** (session 8): every external fact the project rests
  on, where it is used, its source, the source's words and a status
  (92 rows: 68 verified, 3 computed, 20 unverified and marked so where
  they are used, P6 not an external fact). CLAUDE.md: no external fact
  without a row there from a fetched source.
- `docs/SEMANTICS.md` v0.5.1 is the contract (0.5.1: SCK low when CS_n rises, D-047) (section 15: the serializer);
  `docs/SERIALIZER.md` is the serializer's design note and programmer's
  guide; `docs/VERIFICATION.md` describes the nine verification layers.
  ISA version 3.
- `tools/`: `keyer_isa.py`, `keyerasm.py` (with `--check-timing`,
  `keytiming.py`: every `WAITD` against the slots that can precede it),
  `keyersim.py` (golden model), `protomodels*.py` (11 protocol models and
  a passive I2C decoder, the USB and Ethernet models checked against
  published vectors in `test_protomodels.py`), `ser_scenarios.py`,
  `keyerhost.py` (holds CS_n high across every reset; `capture read |
  listing | decode` for UART, SPI, I2C, USB low speed and 10BASE-T on the
  board, from a PC or in simulation; `load FILE.s -D NAME=VALUE`),
  `mutate.py` with `mutate_equivalents.md` and the `prove-equivalents`
  mode (reset-sequence miter, `--engine`), `miter_cex.py` (replays a miter
  counterexample on the miter and the RTL); 504 pytest cases.
- `fw/`: twelve programs. New: `usb_ls_device.s` (253 of 256 words, one
  thread, clock 48 MHz; enumerates against the USB host model, responses
  3.7 to 4.7 bit times after the host's packet) and `eth_10bt_tx.s` (88
  words, one thread, clock 40 MHz or 20 MHz; link pulses and frames with
  CRC-32 checked by the 10BASE-T receiver model). Nothing has run against
  a real device and no hardware bring-up is planned (D-035).
- `test/`: cocotb, 78 tests in 14 modules (two decode captures of the I2C
  master and the UART through the driver); `test/ser_unit` (plain Verilog
  bench of the serializer, no model).
- `formal/`: FIFO, pins, core, capture, serializer (`ser.sby`, ten tasks),
  `equiv_core.sh`.
- `fpga/alhambra2/`: synthesis and post-synthesis simulation only (D-035).
- Mutation testing: the full campaign on the present RTL (run
  37339747331, 2,118 mutants): 2,021 killed, 97 equivalent (27 proved at
  the module level, 20 at the top level, 26 by the reset-sequence miter,
  24 on a written reason: 17 where no engine gave a verdict and 7 inside
  the macro), no survivor, no error. The campaign predates D-047's line;
  the freeze-week campaign covers it.
- `docs/SUBMISSION.md`: the text for the Jane Street form and the
  datasheet; info.md's "How to test" works with the demo board and the
  driver alone.

## Decisions (docs/DECISIONS.md)

Closed up to D-056. **D-045**: 8x4 tiles. **D-053**: `DESIGN_REPAIR_MAX_CAP_PCT`
40. **D-051** resolved: master is on the `ttihp27a` flow (LibreLane
3.1.0rc1) with 5.0 ns setup margins and `PL_TIMING_DRIVEN`; `PNR_CORNERS`
removed (BUGS 63). **D-055**: the one PSM waiver in `src/pdn_cfg.tcl`
(exactly the four VPWR stripes over the macro's VDD!/VDDARRAY! OBS; any
other power-grid violation is fatal; `RUN_IRDROP_REPORT` false).
**D-054** was not needed. **D-056**: RTL freeze at the `rtl-freeze` tag,
layout freeze 2026-12-20.

## Schedule (deadline 11:59 pm AoE, Monday 2027-01-18; FACTS C1)

The schedule slipped a week; session 9 (2026-12-11) replaces the freeze
week. Jane Street tapes out the selected designs itself (about four, FACTS
C10): the entrant submits the repository link through the form the post
will carry (C5, C11). There is no Tiny Tapeout submission of ours.

| Date | Milestone |
|---|---|
| session 9 (2026-12-11 on) | D-051 settled by the runs, the merge, the freeze checks on the merged commit, tag `rtl-freeze` pushed. **RTL freeze when that tag lands** (D-056): nothing under `src/*.v` or `info.yaml` changes after it. |
| by 2026-12-14 | Ahan sends a die-art image, or there is none. |
| to 2026-12-20 | **Layout freeze** (D-056): `src/config.json` and `macro/` open only for the die-art run, if any. |
| to Wed 2026-12-30 | Docs only: SUBMISSION, info.md, README, VERIFICATION, AREA final from the freeze run and the freeze campaign. That session may also try free primary sources for the unverified FACTS rows: the SMBus spec (smbus.org), the WorldSemi WS2812B datasheet, Arm IHI 0031 for SWD, the EEPROM's own datasheet, TI PC16550D. |
| Thu 2026-12-31 to Sun 2027-01-03 | That day first fetch the post and the releases and tags of `TinyTapeout/tt-gds-action` again (FACTS rule), and run on the latest `ttihp27a` release. The final hardening run, started by hand (`gds`, dispatch) on the tagged `submission` commit, logged in AREA with `scripts/gds_report.py`; it must equal the freeze run in every number; precheck and `gl_test` green. |
| before 2027-01-05, or 2027-01-10 to 2027-01-17 | Ahan submits the Jane Street form (text from SUBMISSION.md) once it is posted. |

## Where session 9 left it

- Master 582263d merges `t84-pdn` (run 48881681070: setup +13.55 / +10.01
  / +3.98 ns fast / typ / slow at 50 MHz, 21.3% of 8x4, LVS 0, routing
  DRC 0, precheck 10/10, `gl_test` pass). AREA has every session-9 run.
- Master's `gds` run of the merge (48895754185, on 6e2837f) is green and
  equal to 48881681070 in every figure (AREA).
- Freeze campaign (48822072125): 0 survivors, 0 errors (VERIFICATION).
- `rtl-freeze` is tagged on 6e2837f (check 48895753701 green on it). From the tag on, nothing under `src/*.v` or `info.yaml`
  changes (D-056).
- All side branches deleted; only `master` remains.
- `gdstk` is installed in `.venv`. (The stale `git am` of 2026-10-02 was
  removed in session 10, without `--abort`.)

## Where session 10 left it (hardware bring-up for the demo, D-057)

The chip is frozen; session 10 changed nothing under `src/`, `info.yaml`,
`src/config.json` or `macro/`.

- `fpga/tangprimer25k`: Keyer and a UART-to-SPI bridge on the Tang Primer
  25K Dock, open flow, tested after synthesis (README there).
  `keyerhost.py --serial PORT` talks to it.
- `docs/BENCH.md`: wiring, the evening-1 checklist (blinky first, then
  `id`, `selftest`, OLED, LEDs, tone, one AD3 capture), the AD3 on its own
  (section 3) and the evening-2 melody checklist (section 4).
- `tools/bench.py`, `tools/melody.py`, `tools/ad3_capture.py`,
  `tools/ad3_report.py`, `fw/melody.s`: tested on the golden model and on
  synthetic captures.
- **Evening 1 (2026-12-14): BENCH 2 passed on the board, steps 2.1 to 2.8**
  (results under each step in BENCH, and in WORKLOG):
  - the clock is exactly 50 MHz;
  - `id 0x4B version 3` and `selftest passed`;
  - HELLO KEYER on the OLED;
  - the stick showed its frames on 3.3 V data;
  - both tones were heard;
  - the AD3's I2C capture equals `oled_stream` byte for byte, at 76.9 kHz.
  
  Two host-tool bugs were fixed: BUGS 82 (the Dock's USB-serial drops a
  long write, so `BridgeTransport` keeps at most 32 bytes in flight) and
  BUGS 83 (`bench.py` started a thread before filling its inbox). There
  was no chip finding, so the freeze holds. The bench is still wired as in
  BENCH 1, except that the buzzer module is on J5-7 with + on J5-2 and - on
  J5-4, and SCL and SDA go through breadboard rows 30 and 35, shared with
  AD3 DIO 3 and DIO 4. The bridge is on `/dev/cu.usbserial-20250303171`.
- AD3 captures come from the WaveForms app (`tools/wf_capture.sh`; the
  SDK sees no device on this Mac, BUGS 80). Open with Ahan: saving the
  bench workspace `tools/wf/keyer_bench.dwf3work` (BENCH 3.1); the AD3
  reference manual for the DIO input limits (he downloads it); his melody
  take (until it arrives, tests use the made-up sequence; no notes from an
  existing song anywhere in the repo).

## Next tasks, in order

0. **The new song passed on the board** (2026-12-15, BENCH 4.6 result,
   D-059: Ahan's bought MIDI file, trimmed). Ahan listened to
   `captures/song/new_chip.mid` in GarageBand: "Sounds right"
   (2026-12-15). The song files stay out of git (D-060), and
   nothing from the song goes in the tests. Before a video of the demo
   is published, Ahan checks the bought file's licence. The old Basic Pitch song is superseded. Still open: what he
   heard from the buzzer and saw on the stick during the run.
   Then BENCH 4 as before:
   evening 1 is done. Wire
   MIDI and the stick's DIN to the AD3 as BENCH 1 says, one wire at a
   time (Ahan's wiring guidance). In `wf_capture.sh`, the "recording" line
   comes before the app records: start the traffic about 3 s later, or
   change the script to wait for the real start. An I2C decoder for WaveForms
   CSVs is not in the repo yet (evening 1 used a scratch script). A difference between the board and the model is
   either a bench problem (wiring, levels, the bridge) or reopens the
   freeze: if anything points at the RTL, stop and tell Ahan. Put real
   captures (`captures/`, not in git) through `ad3_report.py`; record the
   figures in BENCH and VERIFICATION. Check the CSV reader against his
   first real WaveForms export (FACTS M15). FACTS rows for the AD3 manual
   once he gives its path.
0b. **README for the docs session**, in this order: what Keyer is; the
   demo (melody audio and the bench video); protocols and how each was
   checked; the verification story, including where the AI's own checks
   failed (BUGS); honest limits.

1. **Die art** (D-056): only if Ahan sends an image by 2026-12-14. One
   branch run that changes `src/config.json`/`macro/` only, by a session
   that first fetches Tiny Tapeout's guidance on art for this flow; merged
   by the D-051 rule with the slow corner still met and the D-055 waiver
   still matching exactly (a new die layout that moves a stripe makes
   the waiver fail by design: then the boxes in `pdn_cfg.tcl` are
   re-derived from the run's report, re-checked against the macro GDS,
   and a DECISIONS entry records it). No image by 2026-12-14: no art.
   Layout freeze 2026-12-20.
2. **Docs to 2026-12-30**: info.md and the datasheet (SUBMISSION) from
   run 48881681070; note in VERIFICATION or SUBMISSION that the post's
   IR-drop advice cannot run on rc1 with this macro (D-055) and the old
   flow's figure for the same stripes was 0.23 mV.
3. **Final run** 2026-12-31 to 2027-01-03 as in the schedule (re-fetch the
   post and the action's tags first; if `ttihp27a` moved again, the
   waiver and the corner settings are the first things to re-check).
4. Later, not required: the 17 documented equivalents without a verdict;
   the unverified FACTS rows; the serializer round-trip proof beyond one
   byte; BUGS 64 (keep a failing baseline proof's log in the shard
   artifact).

Notes for whoever logs a run: artifacts expire 90 days after the run
(FACTS G3; the October runs on 2027-01-04). "The account has an egress
limit", as session 7 wrote here, has no source (FACTS G4, unverified);
`GDS_logs` is 147 MB compressed and one download per run is still enough.

Rules that proved their worth: a lockstep harness cannot see a wrong
program load or a host action sent outside its loop, so keep functional
checks next to it; a check script must test the verdict, not that a verdict
was printed, and must print why when it fails; in firmware, `SETD 0` goes
directly before the `WAITD` it arms (BUGS 20, 21); a mutation kill is a
reported test failure and nothing else; at most two subagents at a time,
each in its own worktree; hold pushes that touch `src/` until a hardening
run you need has finished; stimulus models start with the thread, not with
the program load (BUGS 31); a proof that passes locally is not a proof
that passes on the runner until it has (BUGS 44, 50); a mutant that only
a random program kills is not killed: give it a directed test; a vector
written from memory is checked by an independent computation before it
goes into a test; a formal flow is trusted only after its controls behave
(a fault that must fail and a change that must prove, both quick): four
broken flows this session each looked like "hard proofs" until a control
failed to prove in seconds (WORKLOG, step 2); a waiver or an allowance is
written for one cause and must not cover another (BUGS 55); an outside
fact is fetched, not remembered, and the post and the template are fetched
again before they are relied on (FACTS, session 8); a counterexample from a
proof is replayed on the RTL before it is believed, and a written reason is
a claim to test with a proof, not a verdict (BUGS 56, 58); read the result
of every workflow your push starts (BUGS 59); a test added changes the
count the check script expects in the same commit (BUGS 61).
