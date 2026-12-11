# Handoff: state of the project and the next task

Updated 2026-12-11 (Claude Code session 9, in progress: the plan below is current). This is the first file a
session reads. Keep it short: what exists, what is decided, what is open,
what to do next.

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

Closed up to D-053. **D-045** (Ahan, session 9): 8x4 tiles, `tiles: "8x4"`
and nothing else of the design. **D-053**: `DESIGN_REPAIR_MAX_CAP_PCT` 40
on every 8x4 branch. **D-051** (resolved by Ahan): decided by three
hardening runs and the merge rule below. **D-054** is written only if the
fallback of the merge rule applies.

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

## State when session 9 stopped (usage limit; 2026-12-11)

- `t84-old` (48820628745, reference only, never merged): gds, precheck,
  gl_test all green. **Not yet logged in AREA**: run
  `scripts/gds_report.py 48820628745` and add its row.
- D-055 power-grid fix on `t84-pdn`: attempt 1 (48848559233) passed the
  power grid and failed in `STAMidPNR` (STA-0103); attempt 2 (48849707575,
  no `PNR_CORNERS`, FACTS T22) was running. Read it first: if it passes the
  power grid, let it finish and apply the D-051 merge rule; otherwise up to
  four more attempts, one change each, logged in WORKLOG; after six, write
  D-055 and stop for Ahan.
- Mutation campaign 48822072125: 13 of 16 shards gave 0 survivors (1,721
  mutants, one proof timeout `ser-4ecb1f42`); shards 0, 13, 14 failed
  before mutating (an apt 403; a `capture` baseline proof error that does
  not reproduce locally) and were re-run (attempt 2). Read the merged
  report, process survivors, record in VERIFICATION.
- Then: merge, branch cleanup, `rtl-freeze` tag (D-056), 6x4 figures,
  WORKLOG end entry. `.git/rebase-apply` holds a stale `git am` from
  2026-10-02, not from session 9: ask Ahan before aborting it.

## Next tasks, in order (session 9's plan; survives a pause)

1. **The four 8x4 runs** (session 9; `src/*.v` identical on all and on
   master; all 8x4 with `DESIGN_REPAIR_MAX_CAP_PCT` 40, D-053):
   `t84-old` (old flow, reference only, never merged) 48820628745;
   `t84-new` (`ttihp27a`, `PNR_CORNERS` three corners) 48820628880;
   `t84-grt` (+ post-GRT repair, 1.0 ns margins) 48820629172;
   `t84-margin` (+ 5.0 ns margins, `PL_TIMING_DRIVEN`, after
   AKLN0401/Nuntius 64aae83) 48846928408. `t84-new` and `t84-grt` failed
   in `OpenROAD.GeneratePDN` (PSM-0069, VPWR shorted to the macro on
   Metal4), DECISIONS D-051 second correction. Record every run in AREA.
2. **Merge rule (D-051, second correction).** Merge the first of
   `t84-margin`, `t84-grt`, `t84-new` that meets setup at all three
   corners with the `gds` job green, precheck all passing, `gl_test`
   passing, utilisation under 40%. Otherwise the one of those three with a
   green `gds` job, precheck and `gl_test` passing and the smallest
   slow-corner miss, and write D-054 ("the datasheet states the
   slow-corner frequency that run supports next to 50 MHz at
   `nom_typ_1p20V_25C` and marks `fw/usb_ls_device.s` as a typical-corner
   program"; frequency = 1 / (20 ns + miss)). If none has a green `gds`
   job with precheck and `gl_test` passing, **merge nothing**: write D-055
   with the cause from the logs and the proposed fix, and stop for Ahan.
   If `t84-margin` breaks hold or routing, say what broke. The
   `tt-gds-action` check is done: the runs used the newest `ttihp27a`
   (715292c, LibreLane 3.1.0rc1, FACTS T18).
3. **Branch cleanup** once merged: delete the two unmerged `t84-*`
   branches and `flow-ttihp27a`, `d047a`, `decode-onehot`, `serializer`,
   `sram-macro`, locally and on GitHub.
4. **The mutation campaign** (`mutation` workflow, full) was started on
   master in session 9 (run 48822072125, commit 7c6629b) instead of after the merge, since the RTL is the
   same (VERIFICATION.md records the check). Every survivor processed by
   the usual rule (directed test, or a proof, or a written reason that is
   then tested).
5. **Freeze (D-056)** on the merged commit: `check` green on the runner,
   the campaign complete with no unprocessed survivor, the master `gds`
   run of the merge logged; then tag `rtl-freeze` and push it. From then
   on nothing under `src/*.v` or `info.yaml` changes. `src/config.json`
   and `macro/` stay open until the layout freeze of 2026-12-20, for die
   art only, if Ahan sends an image by 2026-12-14: one run on a branch, by
   a session that first checks Tiny Tapeout's guidance on art for this
   flow, merged by the D-051 rule with the slow corner still met. No image
   by 2026-12-14: no die art.
6. **Docs from the merged run**: every 6x4 figure (CLAUDE.md header,
   README, info.md, AREA, SUBMISSION, PLAN) replaced from it;
   SUBMISSION's "D-001 to D-054" range set to the last entry; WORKLOG and
   this file updated.
7. Later, not required: the 17 documented equivalents without a verdict
   (strengthened miter, WORKLOG session 8); the unverified FACTS rows;
   the serializer round-trip proof beyond one byte.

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
