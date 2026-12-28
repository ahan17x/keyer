# QA: status and bug lists

Owned by the QA session (branch `qa`, cut from the hardware session's
candidate). The hardware session reads "Bugs for the hardware session",
the firmware session "Bugs for the firmware session". Decisions and the
worklog are in `docs/QA_LOG.md`. Nothing here edits `src/` or `fw/`.

## P1b on branch `proof2` (8e71b75), red team of 2026-12-28

**Verdict: P1b does not hold yet, by a much smaller margin.** The two gaps QA reported are closed:
all 18 bugs fail a task, on both tile kinds, and 43 of 43 tasks pass on the frozen chip. Every wire
delay, crossed wire and lost strobe tried inside the running units was caught too. But 30 of 60 new
bugs pass every task, in five narrow places at the edges, and PROOFS.md claims more than is proved
there. **Nothing here is a bug in the chip.** Section "Red team 20" has every bug, the reading of
PROOFS.md, and a patch.

| | Open on `proof2` | Severity | Passes today | Closes when |
|---|---|---|---|---|
| P1c | the cycles of a reset: pads, MISO, IRQ, and writes to program memory | medium | a reset that wipes a program word; all eight uio pads driven during reset | `suggested.patch`, or "outside reset" in lines 25, 29 and 33 |
| P1d | the tiles' clock at the top | medium | every tile on the falling edge, or stopped unless selected | `suggested.patch`, or a line under "Not proved" |
| P1e | the SRAM macro's BIST enable in a write, and its delay pin | low: a cocotb test checks both pins | no program word is ever written | `suggested.patch` for BIST; a line for the delay pin |
| P1f | which kind of tile is built (256 or 512 words) | low | tile 0 with 256 words | a check in `chip_T`, or a line |
| P1g | what the proofs take from the source text: the encodings in `keyer_isa.vh`, and text under `ifdef FORMAL` | low: the frozen tile and top have none, the core only its assertions | SET drives low and CLR high | two lines under "Not proved" |

## Still open, worst first (re-check round of 2026-12-28, master 620cba2)

Nothing is open in the chip. No high finding is open. Everything below is
about what a page says or a check misses. Line numbers are master 620cba2's;
the branch `fwmerge2` (BENCH 8.17, 965e43a, not on master yet) has the same
lines unless noted. NUMBERS rows are in `docs/NUMBERS.md`, "Re-count after
the fw merge".

**Fixed on master now** (06d4bc5, read again by QA): rows 2 to 8 below, F20 ("33 results"), F29 to
F32, F34 and F35. Row 1: master's PROOFS.md now lists both gaps as not proved, so its claim is cut
back; `proof2` is the table above. **Still open on master, all low:** F10, F15, F33 and F36.

| | Id | Severity | What is open | Closes when |
|---|---|---|---|---|
| 1 | **P1b** | medium | **Does not hold.** The 26 timing tasks pass with the tile's own output pins a cycle late or crossed, its input pins a cycle late, and strobes lost between the core and the serializer or capture. README:217 and EVIDENCE's theorem paragraph claim that wiring, and PROOFS.md does not list it as unproved | assertions at the tile's ports and units' strobes, or the claims cut back (section "Re-check of D-110", P1b) |
| 2 | N-a | medium | "111 cocotb tests run the RTL in lockstep with the golden model, every cycle": 40 of the 111 never start the model; they check pads or registers against expected values (9 in `test_mut_host`, 7 in `test_s1`, 6 in `test_host`, ...). README:25, :210, EVIDENCE:72, SUBMISSION:154 | "111 tests, 71 of them in lockstep" or the like |
| 3 | N-b | medium | the fuzz figure is four days old: 9.17 billion cycles, now 56,271,767,367 on the frozen chip. README:27, :224, EVIDENCE:95. The branch `qafiles` has the right one | that branch lands |
| 4 | F26 | medium | two sentences say a run was not made that was: BENCH.md:1234 (8.4 "not run yet") and :940 ("the run into a real network port has not been made") | corrected |
| 5 | F28 | medium | "21 of 21" received rows, without saying they are the 21 of 51 the AD3 can play. README:256, SUBMISSION:243, EVIDENCE:105 | the 51 is named |
| 6 | F27 | medium | "Every run, practice and fails included, is in BENCH section 8": board trials outside the ledger are not (8.4, 8.16), nor are F35's 12 checks. README:260, SUBMISSION:246 | the sentence says "every run of the bench command since ..." or they are added |
| 7 | N-c | medium | README:48 "the 109 catalogue protocols": 109 judges, for 105 protocols (README:21 is right) | corrected |
| 8 | N-d | medium | SUBMISSION's old counts: 3,289 pytest cases (4,284), 175 BUGS rows to id 189 (192, to 206), 77 waits in 38 programs (74 in 39; info.md:279 too) and, low, D-108 (D-115) | re-counted on the commit submitted |
| 9 | F10 | low | the playground's `uart` entry says "MASKED" or "CAUGHT" without looking at the unflipped copy | table "F1 to F25 re-checked" |
| 10 | F15 | low | 8.5-delay passes with an extra pulse on DIO 3 that uo5 did not make (none in the film) | same table |
| 11 | F20, F29 to F36, N-e | low | small slips in bench pages: a count of 32 for 33, "125 ppm" read from one frame, a dead log name, 12 unlisted checks, and so on; SUBMISSION:209 "0 survivors" (that run's log has 2, settled later in BUGS 124); README:159 "about 40 min" (1 h 05 min in `check` now) | their tables |

**Closed in this round:** F1 to F9, F11 to F14, F16 to F19, F21 to F25 (22 of
25), each with damage its fix had not seen. **Held:** every measurement of
8.4 and 8.12 to 8.17, and every run in the ledger, fails included; 46 of the
63 number rows, 7 not checked (they say why).

## Status

```
Now:       red team 20 (Ahan 12-28) done 2026-12-28 on branch proof2 8e71b75: P1b's two gaps closed,
           P1c to P1g open (top of this page). Two rounds, stopped as asked. Next: the farm runs
Candidate: FROZEN: rtl-freeze = keyer-s5 = ff7279b (D-101 3), src 11695fed (the H3 fix), SEMANTICS
           0.14.1, evidence gds 51012864700; master 620cba2 merged into qa 2026-12-27 (0e3a44d)
Freeze:    2026-12-23 (D-101 3: early, on H3); QA's gate on the frozen tree is one of its conditions
Fuzz farm: 61.59e9 compared cycles over every candidate (target 1e9 met); on the frozen src tree
           56.27e9 (55,597.4 M RTL, 674.3 M gate level), 0 divergences in the chip, 2 reports, both
           traced to QA's harness and fixed (section "The two divergences"); tallied 2026-12-28
           up to run 52203678323; runs until 2027-01-18 or until stopped
Mutants:   farm catches 56 of 60 sampled (95 % weighted); the 4 misses: 2 caught after
           three generator scenarios were added, 2 equivalent at the pins. The full campaign's 10
           new host survivors (51237699989): farm misses all 10 at 47.2 M cycles each; QA reads
           all 10 as equivalent (reset values only; reasons in "Farm sensitivity")
Red team:  20 attempts (table below); on the RTL and spec 12 (S2, H2, S3, S4, S5, H3, S6, S7, S8, S10 found; 6, 8, 10, 11 (3a CRC) and
           12 (the H3 fix) found nothing in the RTL); 13 to 20 on the proofs, the netlist check, the
           gate-level runs and the playground;
           tests rewritten to 0.12.3: 16 of 16 pass; test 2's long read, moved to 0.12.4
           (D-100 put H2a in the spec), passes too
Coverage:  hybrid, suite + fuzz (50917673877): line 99.1%, toggle 97.3%; of the 10 points left,
           8 unreachable (failing formal covers), 2 reached by a directed run (local build)
Races:     30 pairs, 56 pair-tiles, every offset -32..+32: 3,640 runs, 28.9 M cycles, 0 divergences;
           again on h3 (the H3 fix, 0.14 model): 3,640 runs, 28.9 M cycles, 0 divergences
           (54 of 56 pair-tiles change outcome in the window: the zero means something)
Timing:    --check-timing fuzz, 3,000 programs: 0 BUG in its rules; T1, T2 outside them, fixed at the
           freeze (BUGS 162, 163); 1,800 fresh programs on the fixed checker: 0 BUG
NUMBERS:   README, EVIDENCE and SUBMISSION re-counted on master 620cba2 (2026-12-28): 63 rows, 46 OK,
           3 wrong, 7 stale, 7 not checked
Gate:      PASS on the frozen tree: test/qa/run_all.sh --full on qa b09b924 (= rtl-freeze ff7279b plus
           QA's files), 2026-12-23 04:42-04:57 UTC: 13 cocotb modules, 45 tests, 0 unexpected failures;
           6 reproducers agree; 10 formal covers as expected; timing pytest 4 passed; smoke shard
           200 runs, 25.0 M cycles, 0 div; race sweep 3,640 runs, 28.9 M cycles, 0 div.
           (First run 2026-12-22 on qa 780f1bb, h3's RTL: PASS.) It runs again in the new repo
Open bugs: chip none; evidence 1 (P1b medium: does not hold; P2, P3 closed on master 30633fa, 3696bf3); pages 7 medium (N-a to N-d, F26 to F28), the rest low; clean machine: C1-C4 closed; bench checks F15 low; firmware F10 low. List: top of this page. Fixed at the freeze: H3 (RTL), T1, T2 (keytiming), S10 (spec 0.14.1);
           12 settled in the spec (H2a and S9 in 0.12.4, D-100)
```

## Fuzz farm: running total

The chip's RTL (Verilator build of `tt_um_ahan17x_keyer`, NCORES = 3,
MEM512 = 1, the hybrid) against `tools/keyersim_n.KeyerN(n=3, mem512=1)`
with the model's own pin-level host interfaces, compared on every pad
(`uo_out`, `uio_out`, `uio_oe`) in every cycle from cycle 0 of every
reset. Random programs on all three tiles (random encodable instructions
and raw words), random host traffic (every tile and front-end register,
CORESEL including 0 and several tiles, OWN, PASS, LOOP, program loads and
read-backs, FIFOs, capture and replay, soft and hard resets, half-periods
4 to 12), random input noise on ui[7:3] and the uio pads; half the runs
start from random flop and memory contents (Verilator
`+verilator+rand+reset+2`) and write every memory word first.
Command: `python3 tools/qa/fuzz.py shard --seed S --budget SECONDS --out DIR`
after `test/qa/fuzz/build.sh test/qa/fuzz/obj`; a divergence replays with
`python3 tools/qa/fuzz.py replay FILE.json`.

<!-- fuzz-total -->
| Runs | Candidate (src/ tree) | Design under test | Model (SEMANTICS) | Compared cycles | Divergences |
|---|---|---|---|---|---|
| local smoke runs, 2026-12-21 | s3b 00a4941 | RTL (Verilator) | 0.12 | 0.7 M | 1 (H1) |
| local gate-level run, 2026-12-21 (seed 11) | s3b 00a4941 | gate-level netlist of gds run 50219179772 (Icarus) | 0.12 | 0.1 M | 0 |
| local shard seed 500, 2026-12-21 (long reads) | s3b 00a4941 | RTL (Verilator) | 0.12 | 6.8 M | 0 |
| local shard seed 600, 2026-12-21 (cross-thread SERCFG) | s3b 00a4941 | RTL (Verilator) | 0.12 | 7.6 M | 0 |
| local shard seed 700, 2026-12-22 (extra bytes on fixed-length writes) | s3b 00a4941 | RTL (Verilator) | 0.12 | 5.2 M | 0 |
| local shard seed 710, 2026-12-22 (first run on the merged model) | s3b 00a4941 | RTL (Verilator) | 0.12.3 | 5.6 M | 0 |
| qa_fuzz 50917668983, 50949692033 (2 runs, 6 shards) | s3b d0284f3 | RTL (Verilator) | 0.12 | 2041.36 M | 1 (shard 0, seed 282703728000673: the 0.12 model's per-byte IMEM_DATA sampling (S4); agrees with the 0.12.3 model; test/qa/fuzz/found/min_282703728000673.json) |
| qa_fuzz 50917668983, 50949692033 (2 runs, 2 shards) | s3b d0284f3 | gate-level netlist of gds run 50219179772 (Icarus) | 0.12 | 26.98 M | 0 |
| qa_fuzz 50953568879 ... 51006923072 (4 runs, 12 shards) | s3b d0284f3 | RTL (Verilator) | 0.12.3 | 3183.93 M | 6 (3 divergences, none a chip bug: an empty-outbox read's unspecified MISO byte looped back into the tiles by LOOP q = 0 (18.3), once more through capture entries in program memory read after the next reset; fuzz.py now treats both as unspecified (QA.md, Fuzz farm); test/qa/repro/loop_unspecified_miso.json; 3 divergences, all the looped-MISO family of run 50953568879 (this run predates the fuzz.py fix); all three agree on replay with fuzz.py at b679a42) |
| qa_fuzz 50953568879 ... 51006923072 (4 runs, 4 shards) | s3b d0284f3 | gate-level netlist of gds run 50219179772 (Icarus) | 0.12.3 | 30.16 M | 0 |
| qa_fuzz 51020681027 ... 51147455390 (6 runs, 18 shards) | h3 (src 11695fed) | RTL (Verilator) | 0.14 | 5160.58 M | 0 |
| qa_fuzz 51020681027, 51030030212, 51054416131 (3 runs, 3 shards) | h3 (src 11695fed) | gate-level netlist of gds run 50219179772 (Icarus) | 0.14 | 11.37 M | 0 |
| qa_fuzz 51075532505, 51112938564, 51147455390 (3 runs, 3 shards) | h3 (src 11695fed) | gate-level netlist of gds run 51012864700 (Icarus) | 0.14 | 54.10 M | 0 |
| qa_fuzz 51180127646, 51209213712, 51234852550 (3 runs, 9 shards) | h3 (src 11695fed) | RTL (Verilator) | 0.14.1 | 2507.31 M | 0 |
| qa_fuzz 51180127646, 51209213712, 51234852550 (3 runs, 3 shards) | h3 (src 11695fed) | gate-level netlist of gds run 51012864700 (Icarus) | 0.14.1 | 32.74 M | 0 |
| qa_fuzz 51290386285 ... 52203678323 (53 runs, 158 shards) | rtl-freeze (src 11695fed) | RTL (Verilator) | 0.14.1 | 47929.55 M | 2 (a fault of the harness, not of the chip: an unspecified looped MISO bit stored in program memory by the RTL alone and read back after the next reset; with that bit handed to the model both runs' full cases agree on every pad (QA.md, 'The two divergences on the frozen tree')) |
| qa_fuzz 51290386285 ... 52203678323 (51 runs, 51 shards) | rtl-freeze (src 11695fed) | gate-level netlist of gds run 51012864700 (Icarus) | 0.14.1 | 587.50 M | 0 |
| **total** | | | | **61,591,499,125 cycles** | |
| **final candidate** rtl-freeze (src 11695fed; gate level: its gds run 51012864700 only) | | | | **56,271,767,367 of 500,000,000 cycles** | 2 |
<!-- /fuzz-total -->

Masked or not compared (SEMANTICS leaves the result open): MISO while a
byte sampled from an empty outbox is shifted out (8: unspecified, always,
from 0.12.1; see Q-004 in QA_LOG), and everything from a capture or replay
configuration write while that engine is active to the next hard reset
(14). Runs on the 0.12.2 and 0.12.3 models also masked MISO of read data
bytes 255 on, other than IMEM_DATA (H2a, `fuzz.py` `h2_sat`); 0.12.4 put
the RTL's behaviour in the spec, and the farm masks nothing for it from
qa d20e951 on. Runs on the 0.12 model also patched
IRQEN to e + 3 (H1), which 0.12.1 settled. The counts
are in each shard's `summary.json` (`masked_miso`, `undefined`).

Two more rules, from the first farm run on the 0.12.3 model (50953568879:
1.44e9 compared cycles, 3 divergences, none a chip bug):

- **An unspecified MISO bit looped back.** An empty outbox reads an
  unspecified byte (8, 10.4), and LOOP with q = 0 feeds MISO to every
  tile's pin 11 + j (18.3); a capture or a thread reading that pin then
  legitimately differs. Found as a CR_CTRL status of 0x2B against 0x21
  after a group-2 capture triggered on the looped bits (reduced to a
  5-instruction program, `test/qa/repro/loop_unspecified_miso.json`). The
  farm treated the tiles as unspecified from the first masked cycle in
  which LOOP q = 0 is enabled and the two sides' MISO bits differ, until
  reset; since 36ab74f it hands the model the RTL's bit instead (below).
- **Program memory survives reset (3.1).** A word a tile or an engine
  writes while the run is unspecified stays unspecified after the reset
  that ends the stretch; reading it (fetch, replay fetch, host IMEM_DATA)
  makes the run unspecified again. Found as shard 0's later divergence:
  capture entries recorded from looped unspecified bits, read back at
  word 23 after the next reset. A host IMEM_DATA write stores known bytes
  and is not marked, except in an abuse segment.

Cost, on a 300 s shard (seed 857102064, 46 runs): 11.9 % of cycles
undefined (it was 24.4 % with the loop rule on every masked cycle, and
34 % with the whole run carried across resets); all three of that run's
full divergent runs now agree.

### The two divergences on the frozen tree: the harness, not the chip

Farm runs 52010540400 (2026-12-26) and 52148559429 (2026-12-27) each
reported one divergence on rtl-freeze. Both are the looped MISO bit above,
by a way the two rules missed. The rules wrote the rest of the run off as
undefined and marked the words the **model** wrote in that stretch. Here
the capture engine took the looped bit as 1 in the RTL and 0 in the model,
so the RTL alone wrote a word. Nothing marked it, and the host read it
back after the next hard reset, which program memory survives (3.1).

Shown by handing the model the RTL's own value of that bit, in the cycles
where the spec leaves it open, and comparing every pad in every cycle with
nothing written off:

| Full case | Compared cycles | Bits handed over | Mismatching cycles without | With |
|---|---|---|---|---|
| 52148559429, seed 776950864200077 | 406,340 | 292 | 136 | **0** |
| 52010540400, seed 168646401300429 | 398,544 | 3,636 | 8 | **0** |

`fuzz.py` now does this always (36ab74f), so these stretches are compared
instead of written off, except for a gate-level X, which has no value to
hand over. Reproduce, exit 0 with the fixed `fuzz.py`:
`python3 tools/qa/fuzz.py replay test/qa/fuzz/found/52148559429_min_776950864200077.json`
and the same with `52010540400_min_168646401300429.json`. With the old one
the second case fails on 17 of 24 random starts of the RTL's registers, with
this one on none of the same 24.
The older cases in `found/` still agree. The change did not blind the
comparison: with a looped MISO bit inverted in a copy of `keyer_xbar.v`
both cases fail at once, and 1 of 4 new random runs. A rarer planted bug
(only `loop[4]` with q = 6 reads uo2) was not caught in 19 runs that set
it, so a short farm run says little about single LOOP settings; 18.3 itself
is proved in `formal/xbar.sby`.

## Bugs for the hardware session

Severity: **high** the fabricated chip misbehaves in documented use;
**medium** it misbehaves in a use the spec allows but no shipped firmware
or host tool makes; **low** the RTL and the spec disagree where no
documented use can tell; **spec** the spec contradicts itself or is
silent.

### Open

No chip bug is open at rtl-freeze (ff7279b). One finding against the evidence:

| # | Found | What | Failing test | Severity | Smallest fix |
|---|---|---|---|---|---|
| P1 | 2026-12-24, red team 13 (Q-009 item 4) | The timing proofs do not prove what README:41-50, EVIDENCE.md:17-18 and PROOFS.md's plain-words section say. The theorem is stated for `keyer_tile` and `keyer_s0_tile`, but its slot, commit and wait parts are proved on the core alone (every input free), the pin part only as "a drive register does not change without a write" (`pins_props.sv`), and the tile only for the fetch rule (`tile_props.sv`). So the wiring between core, pin unit, FIFOs, serializer and host (`keyer_tile.v:69-79`, `:128-150`) is unproved, and "a pin written by a thread changes at the end of exactly that slot" does not follow. Ten planted bugs pass the suite, among them every pin edge one cycle late (`t_pin_pipe`), WT0/WT1 two cycles late (`t_level_swap`), PUSH completing with its own outbox full (`t_outbox_flip`), and a same-cycle replay write dropping the core's pin write (`p_rep_drops_core`). Also: replay group 7 fills the serializer's holding register, so "replay cannot delay it at all" is too wide; F2 restates `keyer_tile.v:41-44`; the SRAM stub ignores address and enables. No chip defect: every new check passes on the frozen RTL | `test/qa/redteam_13/` (`rt.py --mut t_pin_pipe tile_F tile_G`: the suite's `tile_F` PASS on a wrong tile; `harness/runall.sh` for all ten) | medium (evidence: the front page claims a machine proof wider than the proof) | add QA's three property files as tasks (`tile_glue.sv`, `pins_exact.sv`, the `Q_R` block; PDR proves all six on the frozen RTL in seconds), or narrow the three claims to "the core" and "no pin changes without a write" |
| P2 | 2026-12-24, red team 14 (Q-009 item 4) | The netlist equivalence check (`formal/lec`) passes designs that differ from the RTL: nothing rejects a net with two drivers (`lec.py:111-121` keeps one; a short on a flop's output passes whatever the order, `lec.py:466-500`); the netlist file can define a cell model of its own that `cells.py:77-79`'s regex misses, so `check_cells.py` never compares it; an undriven RTL wire is a silent don't care under `equiv_simple -undef`; gold is read only as synthesis reads it (`ifndef SYNTHESIS` code and sensitivity lists are outside it; run.sh:100-103 reads only `SYNTH_PARAMETERS`); a duplicate flop is accepted without comparing clock or reset (`lec.py:319-332`, not reachable in this RTL). README lines 19, 29, 47, 50, 61 claim more. No chip defect: the frozen netlist has none of these (no cut point is x, by SAT over all 15,632 points) | `test/qa/redteam_14/plant_qa.py`; `qa_fuzz` run 51537713942: the control passes and all seven wrong designs pass (`EQUIVALENT`, 15312 of 15312 points), e.g. `qa_short_q` adds `sg13cmos5l_and2_1 qa_short (.A(ui_in[3]), .B(ui_in[4]), .X(\u_front.rsel[0]))` | medium (evidence: the check would not catch these classes on a future netlist) | reject multiply-driven nets (`check -assert` after reading the netlist); read cell models before the netlist and refuse a netlist that defines modules; `check -assert` on gold for undriven wires; say in the README what the check does not cover |
| P3 | 2026-12-24, red team 15 (Q-009 item 4) | The gate-level and SDF runs can stay green on a broken run: gl_full's delays step ignores `sdf_delays.py`'s exit status (no pipefail under `| tee`, gl_full.yaml:104-109); `sdf_delays.py` does not check that cell delays (IOPATH) matched instances, so an SDF that drops every flop's clock-to-Q passes it and GL_SDF's "delays present" control; the catalogue harness skips IRQ on X or Z; the controls test the comparator, not the netlist; `gl_report.py` passes skipped and errored tests and does not check the timing groups are complete; the catalogue harness keeps a 20 ns clock under `GL_TIMING`. No chip defect: the real runs did apply the real delays at 16.666 ns | `test/qa/redteam_15/` (`sdf/job/step.sh` under `bash -e` on `plant_S3_slow_x1.2.sdf`: FAIL printed, exit 0; `report_plants/plant_results.py`) | medium (G1, G2), low (G3-G6) | `shell: bash` on that step (or `set -o pipefail`); count matched IOPATH entries per cell and fail on a shortfall; treat X on IRQ as a mismatch; a netlist-side negative control in gl_full; `gl_report.py` to fail on skipped or errored tests and on a missing expected test; the clock from `KEYER_CLK_PS` |
| C1 | 2026-12-24, clean-machine test (Q-009 item 3) | README:136-140 "Assemble a program and read its listing and its timing check": `keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` prints the timing report and writes no listing, because `tools/keyerasm.py:368-373` returns after the report, before `-o` and `-l` are written. All three readers and every CI image hit it | `test/qa/clean/ci_51515502345/clean-minute-0/08.log` (`head: cannot open '/tmp/uart.lst'`); readers 1-3 | low (the README's own example does not do what it says) | write `-o`/`-l` before the timing check returns, or give the README two commands |
| C2 | 2026-12-24, clean-machine test | README:126-131 "Python 3.11 or later ... `pip install cocotb pytest`": on a fresh ubuntu:24.04 with python3 there is no `pip` (exit 127) and `python3 -m pip` says "No module named pip"; on a stock Mac there is no `pip` and `python3` is 3.9. A venv works (it needs `python3-venv` on Ubuntu, not stated). SETUP.md has a venv recipe the README's block does not use. With a venv, everything else in the block passed: `pytest tools/` 2,263 passed, 1,136 skipped in 40 min 48 s (the README's "about 40 min" holds), `cd test && make` 111 tests, 107 pass, 4 skip, 0 fail (38 min, with Ubuntu's Icarus 12.0) | `clean-full-2/03.log`, `04.log`, `05.log`; readers 1-3 | low | `python3 -m venv .venv && . .venv/bin/activate` before the pip line, and say how long `make` takes |
| C3 | 2026-12-24, clean-machine test | README:143-147: `tools/dayone/run.py` "needs the `micropython` binary" with no hint where it comes from on Linux; the script's own message says `brew install micropython, or build the unix port`. Ubuntu's `micropython` package works (the five steps pass in 58 s). The README gives no time; readers saw 131-204 s on the Mac | `clean-dayone-3/01.log`, `03.log` | low | name the distribution package and the run time |
| C4 | 2026-12-24, three fresh readers (Q-009 item 3) | Points where all three readers stalled in the README and its links (wording; no test can fail): the two "Ahan writes this" placeholders (the opening and the AI-use account; SUBMISSION.md 5 has one); "tile" for both the Tiny Tapeout area unit and a core; the timing-theorem paragraph uses slot, `WAITD`, deadline, `STOP` before any is introduced; run times disagree (`check_all.sh` "about two minutes" in SETUP.md, "about four hours" in VERIFICATION.md, `pytest tools/` 40 min in the README); gate-level counts given as both "of the 106" and 111; the freeze named `rtl-freeze` in EVIDENCE.md and `keyer-s5` in PROOFS.md; SETUP.md says CLAUDE.md and the handoff files are not part of the release, yet they are in the tree; the fuzz figure links to docs/QA.md on the `qa` branch; 19 firmware pins in the README against 14 and 24 in the datasheet (reader 3) | `test/qa/clean/readers/reader1.md`, `reader2.md`, `reader3.md` | wording | Ahan's docs pass |

### Fixed at rtl-freeze (ff7279b), checked by QA

QA's checks on `qa` with master merged (cb89617; `src/` 11695fed, SEMANTICS 0.14.1):
- **H3** (RTL): red team 5's race test on the restored rule and red team 12 (13 probes) pass;
  `h3_pc_start_race.json` agrees, and diverges on the pre-fix RTL; the race sweep on the fixed RTL
  had 0 divergences; the farm compared 7.75e9 cycles on this `src/` tree, 0 divergences.
- **T1, T2** (`tools/keytiming.py`, BUGS 162, 163, D-103): both reproducers (`bug_5029.s`,
  `bug_6019.s`) now fail the check as they should; they left the strict-xfail list, and
  `test/qa/timing` passes 4 of 4. `timing_fuzz.py run` on fresh seeds 90000, 91000 (`--jtab`)
  and 92000 (`--fallentry`), 600 programs each: no BUG.
- **S10** (spec): SEMANTICS 0.14.1 section 19 says a host may send PC byte 1 to a 256-word
  tile and the tile ignores it; red team 12's `test_rt12_bypass_matrix` checks exactly that
  on tiles 1 and 2 and passes.

The rows keep the text as reported.

| # | Found | What | Failing test | Severity | Smallest fix |
|---|---|---|---|---|---|
| H3 | 2026-12-21, red team 5; reopened 2026-12-22 by Ahan's decision | **Fixed on branch h3** (src 11695fed, SEMANTICS 0.14, D-100), in both tile kinds: `fetch_addr` takes the PC a host write sets in the START cycle (`keyer_core.v` `fetch_hw`, `fetch_lo`; `keyer_s0_core.v` `fetch_hw`). Checked by QA on qa after merging h3: red team 5's race test, back on the restored rule, passes; `h3_pc_start_race.json` agrees, and with the 0.14 model diverges on the pre-fix RTL (chip cycle 11618: model uo 08, RTL uo 04), so it still tells the two apart; all six reproducers agree. All three checks QA set are in: red team 12 found nothing, the race sweep on h3 had 0 divergences, and the farm compared 868.8 M cycles on h3's RTL with 0 divergences (5e8 target met 2026-12-22). QA moves the row to Settled when h3 is on master (not yet at origin/master src 926914b9); the gate-level shard on h3's evidence netlist (gds 51012864700) keeps running until then. (Earlier text: **To be fixed in the RTL, in all three tiles** (Ahan, 2026-12-22), and SEMANTICS 9 and 10.3 go back to the original rule: the started thread executes from its PC as written (0.12.2's race paragraph is ...) | `test_redteam_05_pc_write_races_start` (restored rule: passes on h3); `h3_pc_start_race.json` (expect agree) | medium | RTL: the fetch for the started thread's first slot takes the PC written in that cycle (tile 0 `keyer_core.v:225`, the s0 core `keyer_s0_core.v:222`), as QA's original row says; spec: drop 0.12.2's race paragraph from 9 and 10.3. |
| T1 | 2026-12-22, timing-checker fuzz (Q-008 item 5) | `keyerasm --check-timing` passes a program that misses a deadline on the model: a computed jump `ldi r5, tab; add r5, r6; jmpr r5`. With the register unknown, `tools/keytiming.py:314` follows `JMPR` only to the labels loaded into it, so `tab+1`, `tab+2`, ... are never explored and their paths to a `WAITD` are not counted. Reproducer: the checker counts 9 slots, the model runs 28 against a budget of 20, late at cycle 3758. Shipped firmware: `seven_segment.s` has such a table (`jtab`); 30 of its (anchor, `WAITD`) pairs were never checked, and with every table entry followed (a scratch patch, not committed) all 30 are on time (9 slots), so no shipped verdict changes (`morse.s`'s chain is entered at most at its label, which is its longest path). | `python3 tools/qa/timing_fuzz.py replay test/qa/timing/bug_5029.s` (class BUG); `python3 -m pytest test/qa/timing` (`test_saved_bug_is_fixed[bug_5029.s]`, strict xfail while open) | low (a tool, not the chip; no shipped firmware affected) | `keytiming.py:314`: for an unknown register, the targets are every code address from a loaded label up to the next label (or say in the checker's limits, `:62`, that a computed jump is checked only at its base and require a `; timing:` reason). |
| T2 | 2026-12-22, timing-checker fuzz | `--check-timing` passes a program whose thread 1 starts at a label thread 0 falls into: `entries()` (`keytiming.py:376-389`) drops any label a previous instruction can fall into, so it is not analysed as an entry, and `constants()` (`:393`) then gives it thread 0's register values at that point. In the reproducer thread 0 sets r3 before falling into `t1`; thread 1 starts there with r3 = 0, the branch over `delay 20` that the checker pruned is taken, and the `WAITD` is late at cycle 53 (24 slots against the checker's 3, budget 7). Shipped firmware: 14 files have unreferenced labels that are fallen into (for example `usb_ls_device.s` `busrst`, `in_tok`, `setup`; `eth_10bt_tx.s` `pre`, `hdr`); with all of them treated as entries no verdict changes. | `python3 tools/qa/timing_fuzz.py replay test/qa/timing/bug_6019.s` (class BUG); `test_saved_bug_is_fixed[bug_6019.s]` (strict xfail while open) | low (a tool; no shipped firmware affected) | `entries()`: keep every unreferenced label as an entry even when fallen into (the analysis of each entry starts from an unknown state, `St(e)`), or take the entry points from a directive (`.entry t1`) and refuse a host-set PC that is not one. |
| S10 | 2026-12-22, red team 12 | SEMANTICS does not say whether a host may send PC byte 1 to a 256-word tile. 19: that tile's host registers "have 0.6.1's bytes", and 0.6.1's PC row says "Byte 1 ignored (must be 0)"; 0.14's 10.3: "A write carrying more data bytes than its row lists ignores the further bytes". A host that does not know the tile's size, or writes several tiles at once (CORESEL 7), sends byte 1 to tiles 1 and 2 (QA's `keyer_tb.SpiMaster.set_pc` always sends two bytes). The RTL ignores it (`keyer_s0_host.v` pulses `pc_we` for data byte 0 only), and the model does the same. | none (the RTL and model agree; `test_redteam_12_multi_tile` and `_bypass_matrix` show byte 1 ignored in tiles 1 and 2) | spec, low | 19: say that byte 1 to a 256-word tile is ignored, whatever its value (drop 0.6.1's "must be 0"), as 10.3's rule for further bytes already does for every other register |

### Wording notes for the docs pass (Ahan, 2026-12-22: not bugs)

No failing test is possible: the chip and the model agree; the text is
loose. From red team 6 (serializer, 15.2 and 15.8):

1. 15.2 says SERCFG overrides "every engine update of 15.3 to 15.6" and
   does not name 15.8's MISO capture, so its "an instruction and the
   engine never write different values to one register in one cycle" is
   false when SERCFG meets `rx_pipe`; the RTL lets SERCFG win (QA swept
   it: 1,080 runs, model and RTL agree).
2. 15.8 "the last bit's capture with cpha = 1 falls at rule 4's tick":
   only the pad sample does; the capture lands two cycles later, when the
   transmitter is idle.
3. A replay-fed SPI frame: `SERWT` right after CAPC START completes
   before the frame is out; the recipe needs RDS bit 8 clear first, which
   15.8 does not say.

From red team 9 (SEMANTICS and isa.md read whole):

4. Section 4 cites "sections 7.4 and 8.3"; there is no 8.3.
5. isa.md 1: "Every blocking instruction has a timeout form", but WAITD,
   DELAY, SERI and SERIC have none.
6. isa.md's list of blocking instructions omits the serializer waits.
7. isa.md's pin table says pins 16-23 read the "driven value"; SEMANTICS
   5.2 says 16 and 17 read 0 (the RTL reads 0).
8. 16.1 "`ui[3..7]` reach every tile unchanged" and 16.3's input property
   predate LOOP (18.3 and 18.4 supersede them).
9. 7.6 calls a soft reset a stop, where 3.2 leaves `running` unchanged.
10. isa.md 5a gives the pair `uio[2k]`, `uio[2k+1]` for Manchester
    receive; 15.9 a says pin 11 + k.

Red team 11's (stage 3a, the CRC unit, SEMANTICS 0.13 on `s3a`; for when 3a
merges):

11. isa.md has no rows for serializer function codes 6 to 13 and still says
    "function codes 6 to 15 free" (line 371), against 15.2 and 15.10.
12. Section 4: Z "is written by the instructions marked Z in `docs/isa.md`";
    CRCRL and CRCRH are not in isa.md, so only 15.10 says they write Z.
13. Section 12's per-instruction summary does not list the eight CRC
    instructions.
14. 15.10 gives the codes as 6 to 13 and names the eight instructions in
    an order that matches `tools/keyer_isa.py` (CRCB = 6 ... CRCRH = 13),
    but does not pair code and name itself.

Red team 12's (the H3 fix, SEMANTICS 0.14 on `h3`):

15. Section 13's observability table lists `u_host ... .pc_we .pc_val`
    and the model API only `host_set_pc(tid, pc)`, but 10.3 gives PC bytes
    0 and 1 different effects and the H3 race has a byte-1 case; the test
    bench already uses `h.pc_hi` and `m.host_pc_byte`, which 13 does not
    name.
16. 17's constraint 8 and 19's equivalence assumption exclude any host PC
    write landing in the START cycle, including one for a running thread,
    which is ignored and takes no bypass (keyer-s0's behaviour exactly).
    Wider than needed, not wrong.

### Settled in SEMANTICS 0.12.1 to 0.12.3 (D-096 to D-099, branch `qafix`), checked by QA

H3 below was reopened and then fixed in the RTL (Fixed at rtl-freeze, above): Ahan decided on 2026-12-22 to fix it
in the RTL. Every other item below was settled in the spec as the RTL behaves (no `src/`
change), and the model follows (qafix-model). QA's check on `qa` with
`qafix` merged (f8a0a9a), 2026-12-22: each red-team test, rewritten to
assert the new text, passes on the RTL (`test_redteam_01`, `03`, `04`,
`05`, `07`, `09`: 16 tests, 16 pass); `h1_irqen_e3.json` and
`h3_pc_start_race.json` replay with no divergence against the new model;
`q004_stale_head.json` is retired (S1: the byte is unspecified always, and
the farm masks it); the farm's divergence of run 50917668983 (seed
282703728000673) does not reproduce on the new model. H2's text was the
exception (H2a, settled by 0.12.4 with S9: D-100; `h2_long_read*.json` now
agree, and red team 2's long read passes). The rows keep the text as
reported.

| # | Found | What | Failing test (then) | Severity | Smallest fix (then) |
|---|---|---|---|---|---|
| H1 | 2026-12-21, fuzz farm (smoke run, seed 1) | IRQEN takes effect one cycle early. SEMANTICS 10.2: a written byte's side effect "is registered at the end of e + 4". `keyer_host.v:288` (and `keyer_s0_host.v:267`) write `irq_en <= rx_byte` at the end of e + 3, in the cycle the byte completes, where every other register goes through a pulse asserted in e + 4. So `uo[1]` rises one cycle before the spec says, after a write of IRQEN. The cocotb lockstep cannot see it: since BUGS 100, `Lockstep.sync_irq_en` copies the RTL's `irq_en` into the model every cycle. Reproducer: reset, then one write of IRQEN = 0x9A to tile 0 (inbox 0 empty, bit 4): RTL `uo[1]` = 1 in chip cycle 132, model from 133. | `python3 tools/qa/fuzz.py replay test/qa/repro/h1_irqen_e3.json` (exit 1) | low | Spec, not RTL: the 256-word tile must stay keyer-s0's tile exactly (19), and keyer-s0 has the same line, so state in SEMANTICS 10.3 that IRQEN lands at the end of e + 3 (both tile kinds), and move the model's `TileHost` (and the 0.6.1 fixture's, through `keyersim_s0.TileHost256`) to it. Then drop `irqen_e3` from `KNOWN` in `tools/qa/fuzz.py`. |
| H3 | 2026-12-21, red team 5 | A host PC write that lands in the cycle the other thread commits `START` is half applied: the started thread runs the word at its old PC once, then continues from new PC + 1, so the word at the new PC never runs. SEMANTICS 2.1: "During cycle c the memory port presents IMEM[PC[t](c)] for the thread t = c mod 2"; 9, `START`: "The other thread executes from PC[other] at its next slot (the very next cycle)"; 10.3: a PC write is applied "only if thread t is not running during that cycle" (it is not: the write is accepted). `keyer_core.v:225` (`fetch_addr = pc_oth`) fetches with the PC as it stands in the START cycle, and `:656` applies the host write at the end of that cycle. Same structure in `keyer_s0_core.v:222, 651`. The model follows the spec. Reproducer: thread 0 `DELAY 100; START; HALT`, thread 1 at 0x40 (`SET 18`), host writes PC1 = 0x50 (`SET 19`) timed to land in the START cycle: RTL drives uo[2], the model uo[3]. | `make -C test/qa MODULE=test_redteam_05` (`test_redteam_05_pc_write_races_start` fails; it checks first that START commits and the PC write lands in the same cycle, e + 4); `python3 tools/qa/fuzz.py replay test/qa/repro/h3_pc_start_race.json` (exit 1) | medium (silent: one wrong instruction runs and the intended one is skipped, with no status; needs a host retargeting a stopped thread while firmware may START it, a use the spec allows; no shipped host tool is known to do it) | RTL, tile 0: `fetch_addr` takes the incoming host PC when a write to the thread that runs next is applied that cycle (`(\|(host_pc_we & osel_pc & ~running)) ? (host_pc_hi ? {host_pc_val[0], pc_oth[7:0]} : {1'b0, host_pc_val}) : pc_oth`), one mux on the fetch path; the same in `keyer_s0_core.v` would break the 256-word tiles' equivalence to keyer-s0 (19), so for them state the behaviour in 9 or 10.3 with a DECISIONS entry. Or spec only, for both tile kinds: a PC write landing in the START cycle of that thread takes effect after one instruction from the old PC. |
| S1 | 2026-12-21, while setting up the farm's masks (Q-004) | The stale head of an empty outbox is not defined. SEMANTICS 8: a host outbox read of an empty outbox "return[s] the stale head", and "before the first push to an outbox the stale head is unspecified", which reads as if it were specified after one; 10.4 says "stale head and no pop when empty". Nothing says which byte that is. The RTL (`keyer_fifo.v`: `rd_data = mem[rd_ptr]`) gives the slot the next push will write, i.e. the byte pushed 16 pushes earlier, or a never-written slot; the model's `TileHost` gives the last byte popped (its docstring calls this its own choice, and the cocotb lockstep never compares a tile's MISO). Reproducer: a thread pushes 0x10..0x1F (every slot written), the host reads 17 bytes of OUTBOX0: RTL 0x10, model 0x1F for the 17th. | `python3 tools/qa/fuzz.py replay test/qa/repro/q004_stale_head.json` (exit 1; the farm masks this byte) | spec (a host that reads past LEVELS gets a byte nobody defined; no shipped firmware or tool does) | Say in SEMANTICS 8 that the byte a read of an empty outbox returns is unspecified (always, not only before the first push), and keep the farm's mask; or define it as the FIFO slot at the read pointer (the RTL) and move the model to it. |
| S2 | 2026-12-21, red team 1 | SEMANTICS 16.4 contradicts 18. 16.4: "While the host never addresses registers 0x70 to 0x73, ... the pads equal those of the frozen design given the same inputs, in every cycle." A host that writes only PASS (0x74) makes the crossbar drive a uio pad (18.2: `uio_oe[p] = 1`), and LOOP (0x75) changes tile 0's inputs (18.3), without addressing 0x70 to 0x73. 18.4's first bullet states the right condition (every `pass[P][7]` and `loop[j][7]` 0). The RTL (`keyer_xbar.v:87-88`) does what 18.2 says. Also seen, no test: section 1's notation still says `IMEM[a]` for a in 0..255 (2.4: 512 words). | `make -C test/qa MODULE=test_redteam_01` (fails: after one PASS write, uio_oe/uio_out 01/01 where the frozen tile drives 00/00) | spec (documentation; the chip does what 18 says; a reader or an equivalence check built from 16.4 would be wrong) | 16.4: "registers 0x70 to 0x75", or add "and every PASS and LOOP enable bit is 0" (18.4's wording); section 1: 0..511. |
| H2 | 2026-12-21, red team 2 | Reads longer than 255 data bytes leave the spec's pattern. SEMANTICS 10.2: "A transaction may carry any number of data bytes"; 10.4: "Reading past the listed bytes returns the pattern given by the byte index modulo its period (the implementation indexes on the low bits of the byte count)", and PINS "the four-byte pattern then repeats, sampled anew". `keyer_host.v:146` (`if (byte_idx != 8'hFF) byte_idx <= byte_idx + 8'd1;`) saturates the count, so from data byte 255 on every byte is index 255's: ID gives 0x4B for ever, PINS gives `uo_out` for ever (no fresh levels), and PC, IMEM_ADDR, PINOUT, CAP_CFG, LEVELS, CAP_BUF, REP_BUF, CR_COUNT likewise. IMEM_DATA (own phase bit) and writes are not affected; the front end's saturation at 15 matches its "then 0". `keyer_s0_host.v` has the same line, and keyer-s0's SEMANTICS 10.4 has the same sentence, so the 256-word tiles deviate too. The model follows the spec (modulo) on both tile kinds; the fuzz generator's transactions are shorter than 256 bytes, so the farm could not see it. | `make -C test/qa MODULE=test_redteam_02` (`test_redteam_02_long_read_pattern` fails: ID byte 255 = 0x4B, PINS bytes 256 to 263 = 0); `python3 tools/qa/fuzz.py replay test/qa/repro/h2_long_read.json` and `..._s0.json` (exit 1, model against RTL) | low (a host streaming PINS in one transaction, as a logic analyser would, gets 255 bytes of levels and then a constant; no shipped tool or firmware reads that long; 10.4 says "firmware should not rely on it" but states the PINS repeat as behaviour) | Spec, not RTL, for the same reason as H1 (the 256-word tile is keyer-s0's tile exactly, and keyer-s0's RTL saturates too): in 10.4, "the byte index saturates at 255: from data byte 255 on, every byte is the pattern's byte for index 255", and move the model's `TileHost` and `TileHost256` to it. An RTL fix (a 2-bit wrapping phase for the read mux) would break the 256-word tile's equivalence to keyer-s0 unless applied to tile 0 only. |
| S3 | 2026-12-21, red team 3 | SEMANTICS 16.1 contradicts itself on pin 10. Its first bullet: tile k's CS_n input `ui[2]` is "`cs_k = CS_n \| ~sel[k]`"; its second: "So every tile reads the actual pad level of the bidirectional pins 0-7 and the input pins 8-15". For a tile that is not selected the first gives 1 for ever, the second the CS_n pad. The RTL (`keyer_xbar.v:110`, `ui_in[2] \| ~sel[k]`) does what the first says, and the crossbar's own synchroniser `xs[10]` (18.1) sees the pad, so a PASS from source 10 shows CS_n low while every unselected tile reads 1. | `make -C test/qa MODULE=test_redteam_03` (`test_redteam_03_unselected_tile_reads_cs_pad` fails: tile 0, unselected, reads pin 10 as 1 in all 1,572 cycles the CS_n pad is low; tile 1 the same; the controls (SCK copied, pin 10 PASSed to `uo[6]`) pass) | spec (the chip does what the first bullet says; firmware written from the second, e.g. a tile watching the host bus with capture group 2 or `WT0`/`RDC 10` while unselected, would see CS_n stuck high) | 16.1, second bullet: "the input pins 8-15, except that pin 10 reads `cs_k` (1 in a tile that is not selected)"; a tile that needs the real pad can PASS source 10 to a `uo` pin and LOOP it back. No RTL change. |
| S4 | 2026-12-21, red team 4 | The bytes of an IMEM_DATA read are not sampled when 10.2 says. 10.2: read byte k "is sampled from the state during the cycle in which the interface acts on the first SCK falling edge after the last rising edge of the previous byte"; 10.4: IMEM_DATA returns "IMEM[address] low byte, high byte". `keyer_host.v:300-305` (and `keyer_s0_host.v:248`) read the whole word once, at e + 4 of the command byte or of the previous word's high byte, and shift both bytes out of `imem_rd_q`. With the threads stopped, a capture that writes the word inside its read window makes the difference visible: IMEM[100] goes 0xFFFF to 0x000E at cycle 99, the high byte is sampled at cycle 134, and the chip returns 0xFF (the word read at cycle 68). | `make -C test/qa MODULE=test_redteam_04` (`test_redteam_04_imem_read_samples_early` fails) | spec (the chip returns a whole old word, never a torn one, which is the better behaviour; only a host reading a word the capture engine writes at that moment sees it) | 10.4: "each IMEM_DATA word is read from memory at e + 4 of the command byte or of the previous word's high byte, and both its bytes come from that read". No RTL change (the 256-word tiles must stay keyer-s0's). |
| S5 | 2026-12-21, red team 4 | A one-byte CAP_CFG write is ignored, which the spec does not say. 14: configuration registers are "read back as written"; 10.4: CAP_CFG reads "the bytes last written"; 10.3 lists CAP_CFG as "bytes 0, 1" with no rule that byte 0 waits for byte 1. `keyer_host.v:291` (and `keyer_s0_host.v:270`) raise `cap_cfg_we` only when data byte 1 completes: after `[0x30, 0x00]` then `[0x51]`, CAP_CFG reads `30 00` and the engine keeps group 0, mask 3. The model does the same (replay of that sequence: no divergence). | `make -C test/qa MODULE=test_redteam_04` (`test_redteam_04_cap_cfg_one_byte` fails) | spec (`SpiMaster.cap_config` and the shipped tools always send both bytes) | 10.3: "CAP_CFG is written as a whole when byte 1 completes; a shorter write is ignored" (as 0.6.1 behaves, which section 17 relies on). |
| S6 | 2026-12-21, red team 7 | CAP_CFG byte 0 and REP_CFG do not read back "as written": bit 3 of the group byte reads 0. SEMANTICS 10.4 (and keyer-s0's, which section 19 applies to tiles 1 and 2): CAP_CFG, CAP_BUF, REP_CFG, REP_BUF read "the bytes last written"; 14: configuration is "read back as written"; isa.md lists the reads as "same". `keyer_s0_capture.v:257, 259` and `keyer_capture.v:307, 309` build the read-back with `1'b0` in bit 3 (the bit is not stored, line 262). Written CAP_CFG [A9, 5C], REP_CFG [68]; read [A1, 5C], [60] on tile 1, the same on tile 0. The model does the same (replay of that sequence on tiles 0 and 1: no divergence). | `make -C test/qa MODULE=test_redteam_07` (`test_redteam_07_cfg_readback_bit3` fails) | spec (bit 3 has no meaning, capture and replay behave correctly; only a host tool that verifies its writes by reading back and sets bit 3 sees a mismatch) | 10.4: "CAP_CFG, REP_CFG: the fields last written (bit 3 of the group byte reads 0)", and the same note in isa.md. No RTL change (the 256-word tile must stay keyer-s0's). Also seen, no test: 19's summary "read patterns repeat with period 2 (16-bit) or 1" leaves out LEVELS and PINS (period 4). |
| S7 | 2026-12-21, red team 9 | SEMANTICS 9 contradicts 2.1 on when a thread started by `START` first runs. 9: "The other thread executes from PC[other] at its next slot (the very next cycle)"; 2.1: "the only way a running thread loses a slot is to be started (host RUN or `START`) at the end of a cycle in which an engine used its fetch: it then first executes two cycles later". The RTL follows 2.1 (`keyer_tile.v:43` `fetch_ok <= ~(host_access \| cr_access)`; the capture writes in the START cycle, `keyer_capture.v:132, 173`). 16.2's "Synchronised start: ... their threads start (or stop) together" has the same gap across tiles. | `make -C test/qa MODULE=test_redteam_09` (`test_redteam_09_start_next_cycle` fails: thread 1's first `SET` is on its pad 5 cycles after thread 0's, not 3; the control without capture gives 3) | spec (firmware timed off `START` runs two cycles late, only while an engine uses the port; 2.1 already states it) | 9: "(the very next cycle, unless an engine used that cycle's fetch: two cycles later, 2.1)"; the same qualifier in 16.2. |
| S8 | 2026-12-21, red team 9 | SEMANTICS 14.2 contradicts 14.4 for ARM with `cap_len = 0`. 14.2: "At the end of the cycle in which ARM lands: `cap_armed <= 1`, `cap_trig <= 0`, `cap_done <= 0`"; 14.4: "ARM clears it" but also "If `cap_len = 0`, ARM produces no entries: the engine is done at once". The RTL follows "done at once" (`keyer_capture.v:184` `armed_n = (cap_len != 0)`, `:204` sets `cap_done` in the ARM cycle), so after a finished capture an ARM with length 0 never clears `cap_done` and the IRQ (IRQEN bit 6) stays 1. | `make -C test/qa MODULE=test_redteam_09` (`test_redteam_09_arm_len0_clears_done` fails: the cycle after ARM, `cap_armed` 0, `cap_done` 1, IRQ pad 1) | spec (a host waiting for a new IRQ edge after re-arming with length 0 never sees one: the line stays high) | 14.2: "if `cap_len != 0`, as now; if `cap_len = 0`, `cap_armed <= 0` and `cap_done <= 1` at the end of the ARM cycle". |
| H2a | 2026-12-22, checking D-097 on `qafix` | SEMANTICS 0.12.2's fix for H2 is off by one from the RTL, and 10.4 now contradicts itself. 10.4's paragraph: "The byte index counts the data bytes of a read from 0 and saturates at 255: from data byte 255 on, every byte is the one the register gives for index 255"; its PINS row: the pattern repeats "up to data byte 254". `keyer_host.v:114` `byte_idx` is 0 for the command byte and k + 1 for data byte k (`next_idx`, :165), and :146 stops it at 0xFF, so the data index stops at **254**: from data byte 254 on every byte is index 254's. ID: data byte 255 reads 0x4B in the RTL, 0x04 by the text (index 255 is odd). `keyer_s0_host.v` has the same lines. The model (`keyersim_n.TileReads`, `k = min(k, 255)`) follows the text, so the two diverge. | `make -C test/qa MODULE=test_redteam_02` (`test_redteam_02_long_read_pattern` fails: ID bytes 250 to 263 = 4B 04 4B 04 4B **4B** 4B ...); `python3 tools/qa/fuzz.py replay test/qa/repro/h2_long_read.json` and `..._s0.json` (exit 1 at data byte 255, model 0, RTL 1) | low (as H2) | Spec and model: 10.4 "saturates at 254: from data byte 254 on, every byte is the one the register gives for index 254" (the PINS row already says 254); `TileReads.read_byte` `k = min(k, 254)`. |
| S9 | 2026-12-22, coverage (`keyer_s0_host.v:268`, `:272` never reached) | SEMANTICS 10.3 is silent on data bytes after the listed ones for PINMODE, IRQEN, FIFOCLR, CR_CTRL, CAP_CFG, CAP_BUF, REP_CFG and REP_BUF; it says "Further bytes ignored" only for CTRL, PC0/PC1, IMEM_ADDR (and CORESEL, 18). Both hosts ignore them (`data_idx == 0` / `== 1` guards), and the model agrees. | none fails: the farm now sends 1 to 3 extra bytes on 4% of fixed-length register writes (seed 710 on the merged model: 79 runs, 5.6 M cycles, no divergence) | spec | 10.3: one sentence under the table, "A write carrying more data bytes than its row lists ignores the further bytes." |

### Re-check of D-110 (Q-010 item 3), master 62eb9d0

New faults only, none the fixes were made against. "Closed" = every new
fault of that item was caught and its claim holds.

| Item | New faults tried | Result | Verdict |
|---|---|---|---|
| P1 timing proofs | red team 18: 38 new bugs in core, pin unit, tile, host, FIFO and capture, each planted on both tile kinds where the code is there, through master's 20 tasks | 12 caught, 25 not, 1 without a verdict. Of the 25: 19 inside or beside what PROOFS.md claims, 4 disclosed, 2 outside the claim and not listed | **still open** (P1b below); none of the bugs is in the chip |
| P2 netlist equivalence | red team 19: 30 new wrong designs through the check at 62eb9d0; then, after master's second fix 30633fa, the 18 that had passed again and 14 more of QA's own | at 62eb9d0: 12 not accepted, 18 accepted; four of those proved in full on GitHub (run 51923558861), all "EQUIVALENT", one of them 16 edits at once. At 30633fa: 17 of the 18 refused, the 18th (`rtl_func`) is disclosed; of the 14 new, two pass, both notes | **closed** by 30633fa (P2b) |
| P3 gate-level and SDF runs | 8 SDF files that do not carry the layout's delays, through `test/sdf_delays.py` (slow corner, the freeze's netlist); 6 pad faults through the catalogue harness (MISO floating, MISO X when 1, MISO X now and then, uio7's enable floating, uo5 a clock late, a one-clock glitch) | pads: 6 of 6 caught, at the first wrong cycle; clean copy passes. SDF: 3 of 8 refused | **the six gaps G1 to G6 closed; P3b closed** by 3696bf3 |
| C1 `keyerasm.py -l` with `--check-timing` | `-o` and `-l` together, the options in the other order, a late program (exit 1, both files written), listing equal to the one without the check | 5 of 5 right | **closed** (a listing path in a folder that does not exist gives a Python traceback, exit 1: cosmetic) |
| C2 README install block | the README's own lines on a fresh ubuntu:24.04 with git, python3 and Icarus only (run 51915158441, master 62eb9d0) | the venv and pip lines work. `cd test && make` does not: first "make: command not found", then, with make installed, cocotb's "find_libpython was not able to find a libpython". `pytest tools/`: 1 failed (no `yaml`; fixed since, BUGS 198), 2,571 passed, 41 min 35 s | **closed** by master's c220289, which names the three packages. QA's own first fix was short: its 12-24 run had installed `python3-pip`, which brings both along. Fix: "On Ubuntu, install `python3-venv python3-dev make` first". Confirmed on master 3696bf3 (run 51920213969): with those three the whole block passes, `pytest tools/` 2,579 passed, 1,147 skipped in 34 min 15 s, `make` 111 tests, 107 pass, 4 skip, 0 fail in 29 min 9 s |
| C3 micropython | the package line and `tools/dayone/run.py` on the same image | installs in 3 s; 5 steps, PASS, 68 s ("about one minute") | **closed** |
| F2 the browser page, firmware's | `tools/playground.py build` on python:3.9-slim and ubuntu:24.04 | exit 1 on both, "No module named 'pytest'"; the page then lacks `py/` and `learn/` | **still open** (medium: the README offers it under "Python alone, nothing to install") |
| C4 wording | the points against README, SETUP, EVIDENCE, SUBMISSION, info.md | all taken but the two "Ahan writes this" places, which are Ahan's; the links to branch `qa` wait for the move (HANDOFF question 11) | **closed**, Ahan's two left |

**P3b (low; found 2026-12-26).** `test/sdf_delays.py`'s docstring says it
exits 1 if "the SDF and the netlist do not match", and GL_SDF.md 9 that it
"must match every delay entry". It checks one direction for wires: an
INTERCONNECT entry that names no pin fails, but a pin that gets no
INTERCONNECT is only counted ("193 cell input pins without one (delay 0:
the macros' tied inputs)") and the count is not compared with anything.
Accepted, exit 0:

| Fault | What the script prints |
|---|---|
| `n1` every wire delay missing | "interconnects: 0 in the SDF ... 108285 cell input pins without one (delay 0: the macros' tied inputs)" |
| `n2` every second wire delay missing | 54,237 pins without one |
| `n4` wire delays written as one number, `(0.214)`, a form the reader does not parse and drops in silence | as `n1` |
| `n7` another corner's file (header 1.32 V, -40 C; delays 0.37 of slow) given as slow | nothing: the header's voltage, temperature and time scale are never read |
| `n8` every cell given the delays of the next cell of its type | nothing; longest path 16.485 ns of 16.666 instead of 14.413 |

Refused: `n3` (time scale 1,000 times off), `n5` (fall delays missing: hold),
`n6` (slowest arc missing: flops). **The real run is not affected:** run
51659526282's log has 108,118 / 108,117 / 108,111 wire delays for the three
corners and different path times at each corner. **Correction
(2026-12-26, after master's BUGS 199):** this entry first said all of them
were placed. They were not: the reader dropped the entries that give one
delay instead of two, 191 / 192 / 198 per corner. Counted here in the slow
corner's file: 198 of 108,309, 192 of them 0.000 ns and 6 of them 0.001 ns
on SRAM test address inputs tied low. No simulated value depends on them.
**Fixed on master in 3696bf3** (`--corner` is now required, entries not read
and pins without a delay fail); re-checked: `n1`, `n2`, `n4`, `n7` now refused, `n5`
read as SDF means it (one delay for both edges), `n8` accepted and named in
the docstring as out of reach. **P3b is closed.** Of nine new faults
(`plant_sdf2.py`, `sdf2.log`) `o1`, `o3`, `o4`, `o9` are refused and five
accepted: all wire delays 0.000 (`o2`), INCREMENT for ABSOLUTE (`o5`), the
right header over another corner's numbers (`o6`), one cell's delays negative
(`o7`), arcs from a pin the cell does not have (`o8`). None is something
OpenSTA writes and the freeze's files have none of them, so these are notes,
not an open bug; `o5`, `o7` and `o8` could be refused in a few lines. Files: `test/qa/recheck_110/p3/`.

**P1b (medium, the claim; red team 18, 2026-12-26).** Master's six new tasks
catch the ten old bugs and their near neighbours. They miss the same faults
through another writer, another pin mode or another wire. Every miss below
breaks SEMANTICS in a directed Icarus test that the frozen RTL passes.

| | Not proved | Smallest bug that passes every task |
|---|---|---|
| A | that a completed instruction advances the PC, and that branches test the right thing | `c01`: a wait that blocked runs twice; the `SET` after `WT1` lands in cycle 14, not 12 |
| B | "`running` rises only by a host RUN write ... or the other thread's `START`" (H1) | `c03`: `HALT` also starts the other thread |
| C | "a core pin write changes its pin ... unless a later writer writes the same pin" (`pins_X`) | `p01`: a PINMODE write of pin 7 drops a `SET 3` of the same cycle; `p02`, `p03` the same with the serializer |
| D | `SET` and `CLR` on open-drain pins | `p04`: a `CLR` reaches the pad only at the next pin command, not within 50 cycles |
| E | that a `SET` leaves the pin driven (minor) | `p05`: `SET` clears the output enable |
| F | the same as C at the tile's own wiring | `t09`: replay on pins 0-3 drops a `SET 20` |
| G | the wires from the host's strobes to the core | `t01`: the RUN bits are swapped, `CTRL = 0x01` starts thread 1 |
| H | "a FIFO clear is never a soft reset" | `h01`: it soft-resets the thread one cycle later |
| I | the reset values (minor) | `c08`: `CYC` starts at 2, PROOFS.md says 0 |

QA ran `p01` and `c03` again itself on a fresh clone with the project's own
runner: all tasks pass on both tile kinds. What this says about the chip:
nothing is wrong with it; these rules rest on the lockstep tests and the fuzz
farm (34.5e9 cycles, 0 divergences), not on a proof. Closes when the missing
rules are asserted (`test/qa/redteam_18/props/` has two short files, proved on
the frozen RTL on both tile kinds; the core one fails on all 7 bugs of A, B
and I, the tile one on `t10`), or when PROOFS.md, README and EVIDENCE say
A to I are not proved. The report lists the eight sentences that say too much.

**P1b, second re-check (2026-12-28, master 620cba2): does not hold, narrower than before.**
`python3 formal/timing/run.py`: 26 of 26 PASS. `run.py --bugs`: 47 bugs, 95
runs, every one caught, QA's earlier ones among them, so A to I above are
closed. New bugs of QA's own (`test/qa/recheck_110/p1b/plant.py`, planted
with the project's own runner on both tile kinds; output in `plant.txt`
there) find two kinds of tile wiring that no task looks at and no page lists:

| | Not proved, not listed | Smallest bugs that pass every tile task |
|---|---|---|
| J | the last wires between the tile's ports and its pin unit. `tile_W` asserts on the pin unit's output `uo_fw`, not on the tile's `uo_out`, and nothing ties the pin unit's inputs to `ui_in` and `uio_in` | `uo_late`: every edge on uo2 to uo7 leaves the tile a cycle late; `uo_cross`: uo6 and uo7 crossed; `ui_late`, `uio_late`: every wait on those pins sees them a cycle late; `uio_cross`: a wait on pin 0 watches pin 1 |
| K | the strobes and ticks between the core and the serializer and capture. `core_E` proves what the core sends; that it arrives, and at the right unit, is in no task | `sertx_lost` (tile 0's kind only): `SERTX` completes during a capture and sends nothing; `sercfg_tid`: `SERCFG` hands the serializer to the other thread's timer; `tick_swap`: the serializer runs on the other thread's timer; `capc_lost`: `CAPC` of thread 1 does nothing; `rxack_lost`: `SERRX` during a replay leaves its byte, read twice |

README:217 says the proofs cover the core's "wiring to its own pins"; EVIDENCE
says "the levels are the pads two cycles earlier" and "every pin-writing
instruction changes its pins at the end of exactly its slot". J breaks all
three. PROOFS.md's "Still not proved" names *data* on the tile's wires from
the core, which is neither J nor K. Nothing is wrong with the chip: the frozen
lines are right as written (`keyer_tile.v` 71, 227, 238), and the lockstep
tests and the fuzz farm compare every pad in every cycle. Closes with
assertions on the tile's own ports and on the units' strobe inputs, or with
two lines in "Still not proved" and the three sentences cut back.

The other eight: two controls in the same wiring (`ctl_fetchok`,
`ctl_reppins`), a FIFO control and a new host bug (byte 200 of a FIFOCLR write
clears a FIFO again, counterexample at depth 3235) are caught on both kinds.
Four wrong *values* pass (`DJNZ` counting by two, `INR` and `RDC` reading the pin two
cycles late, `RDCYC` a slot old), as PROOFS.md's "Values" says they would. In
all 18 bugs, 35 plants: 27 not caught, of which 19 are J and K, and 8 caught.

**P1b, the claim read again at 3f5f9ff (branch `qafiles`, 2026-12-28; not on
master yet).** The hardware session cut the claim back (D-118) and lists J and
K. **README and EVIDENCE claim nothing that J or K breaks, so P1b goes from
medium to low there**; the proofs themselves are unchanged. Left, all in
PROOFS.md, by reading:

- "The theorem in plain words" says a thread's pin changes at the end of its
  slot and "you know the cycle of every pin change the program makes (within
  the limits in Status above: the memory path is not proved, and the step ...
  is an argument, not a proof)". The bracket names two limits and leaves out J,
  the one that breaks this sentence.
- Default 1 ("the crossbar and front end between tile pins and pads have their own
  proofs") and "What is not covered" ("The path from tile pins to pads")
  start at the tile's pins, so the stretch from the pin unit to them reads as
  covered. Neither J nor K is in the "What is not covered" list.
- "When the serializer is ready follows from its bit clock
  (`formal/ser.sby`)": which thread's timer drives that clock is K.
- A sibling of K, not listed: the host's CAP_CFG, CAP_BUF, REP_CFG, REP_BUF
  and CR_CTRL strobes. `tile_H` proves that the host sends them; no assertion
  looks at their arrival at the capture unit (`keyer_tile.v` 228 to 232).
  Read from the property files, not planted.

**P2b (closed; low for the frozen chip, medium for the claim; red team 19, 2026-12-26).**
The plain shorts and undriven nets of red team 14 are refused now. The same
faults written another way are accepted, and `formal/lec/README.md` says "every
net with exactly one driver" and "Each class is now refused".

| Accepted | Why | Checked by QA itself |
|---|---|---|
| two outputs shorted on a `wand` net, or on a wire with `(* \wand *)` | Yosys turns the drivers into one AND gate before `check` runs | yes, on a 3-line circuit |
| a pad or macro pin left floating: `1'bz`, `assign n = 1'bz`, the PDK's tri-state `ebufn_2` as pad buffer | the proof reads z as 0 | yes, on a 2-output circuit (z passes, 1 does not) |
| a macro bus one net short | Yosys pads it with 0, a warning only | no |
| an `always` block in the netlist | nothing asks that a netlist hold only cells | no |
| a flop with `initial` 1 that holds itself, replaced by constant 0 | `lec.py` does not read the flop's initial value | no |
| a macro defined in a listed `.vh`; a source line with a YAML comment after it | `run.sh` skips `.vh` files; its pattern skips the line | no |

**The frozen chip is not affected:** its netlist (sha256 0d1cd98c...) has no
`wand`, z or x constant, tri-state cell, `always`, attribute or reversed bus
(0 lines each), and its RTL has `initial` only in the two simulation-only
memory branches, no `.vh` macro used in an `ifdef` and no comment in the
source list. The 15,312-point proof stands. **Closed by master's 30633fa** (BUGS 201): the netlist
must now be wires, PDK cells and SRAMs and nothing else, and `lec.py` refuses
z, x and initial values in what Yosys read. Re-checked by QA the same day with
14 more designs (`test/qa/recheck_110/p2/plant3.py`): 9 refused by a check, 1 by the proof, 1
stopped by a Yosys error, 1 not wrong (an unconnected ring of two buffers), 2
accepted. The two are notes, not an open bug: `r_dupkey`, a second
`source_files:` key in info.yaml (YAML readers take the last, the check the
first), and `r_constblk`, `always @(*) nc = NC8;`, which no simulator ever runs
(the register reads x, so the RTL tests would show it). Files: `test/qa/redteam_19/`.

### Red team 20: the 43 timing tasks of branch `proof2` (2026-12-28)

`proof2` at 8e71b75 (D-119), the RTL at keyer-s5. QA's own runner `test/qa/recheck_proof2/rt.py`
plants a bug with proof2's builder and runs every task whose model holds the edited file. Nothing
here is a bug in the chip. "Refused" means the suite goes red without a trace: an induction step
fails, or Yosys will not build a model with two clock edges.

**QA's 18 P1b bugs: all 18 caught, on both tile kinds** (36 plants, `p1b.txt`; QA's own text of each
bug, not proof2's copy). The clean run: 43 of 43 tasks pass on this Mac too (`tasks43.txt`).

**Round 1: 30 new bugs, 16 caught, 4 refused, 10 pass every task** (`r1.txt`). What was caught
includes a counter fault 4,099 cycles deep and a CRC residue wrong in one bit. The ten that pass:

| Bug | What the chip would do | Why no task sees it |
|---|---|---|
| `rst_mem` | every reset writes 0 over the first word of the program | the tasks assert nothing while `rst_n` is low, and `tile_U`'s reference memory takes whatever the port writes, so a stray write in reset is "the last word written" |
| `bist_write` | no program word is ever written | `sram_track.v` looks at the macro's BIST enable for reads and not for writes |
| `dly_low` | the macro's delay pin tied the wrong way | `sram_track.v` ignores the pin |
| `isa_setclr`, `isa_wt01` | SET drives low and CLR high; WT0 waits for 1 | the RTL and the references take the encodings from the same header, `keyer_isa.vh` |
| `clk_tile_inv` | every tile runs on the falling edge | `chip_T` checks each tile's inputs and reset, not its clock |
| `tile_kind` | tile 0 has 256 words, tiles 1 and 2 have 512 | `chip_T` puts a stand-in for each tile and never checks which kind it is |
| `rst_pads` | all eight bidirectional pads driven low during reset | `chip_T` checks the pads only outside reset |
| `rst_irq` | IRQ is high during reset | `uo_out[1:0]` is checked only outside reset |
| `synth_only` | uo2 to uo7 a cycle late in the chip that is built | the tile and the top are read with `FORMAL` defined; synthesis defines `SYNTHESIS` |

**Round 2: 30 more around those ten, 7 caught, 3 refused, 20 pass every task** (`r2.txt`). The
gaps are as wide as they looked, and no new kind came up:

- **Reset, the pads:** uo2 to uo7 high, MISO high, IRQ high, the uio output values at 1 (harmless with
  the enables at 0), all during reset. Caught: a tile's own uo2 to uo7 (`tile_P` does check reset), the
  pass-through flops not cleared, the tiles reset by `ena`.
- **Reset, the memory:** a write over the word being fetched, and over word 0 or the last word as SCK
  stands. The same stray write outside reset is caught in 1 s.
- **The macro's pins:** words of the upper half never written; a zero word never written. BIST in read
  cycles, and the macro's enable tied to a data bit, are caught.
- **The tiles' clock:** gated with `sel` or `ena`, or inverted in tile 1 alone. An inverted front-end or
  memory clock is refused.
- **Which tile:** all three with 512 words, or none. A chip with a tile missing is refused.
- **The header:** START and STOP exchanged, LDI and LDIH exchanged (every task on the 512-word tile;
  on the 256-word one all but `s0tile_G`, still undecided), the timeout bit moved.
- **Text under `ifdef FORMAL`:** in the core, the tile and the top. The crossbar is read as synthesis
  reads it, and there the same trick is caught.

**These are real faults.** `harm.py` simulates a planted bug on the whole chip with the foundry's memory
model: after `rst_mem`, word 0 reads 0000 where 1234 was written before the reset; with `bist_write`
no word can be read back; with `tile_kind`, tile 0's ID register says version 3 where the chip says 4; `rst_pads` shows
all eight enables on during reset.

**Which other test would see them** (by reading, except where a run is named; none of these is a gap in
the project's evidence as a whole). The farm compares every pad in every cycle of every reset, and
memory after a reset. `test_program_memory_macro_static_inputs` checks the macro's tied pins by value.
`check_all.sh` compares the header with `keyer_isa.py`. The gate-level runs use the netlist, so text
under `FORMAL` does not reach them.

**PROOFS.md on `proof2`, read against the tasks.** Its counts are right: 43 tasks, 125 planted bugs in
255 runs, 4 of them refused, 14 of QA's 18 passing before. Wider than the proof:

| Where | Says | Proved |
|---|---|---|
| line 25 | each link "states what is at its port in every cycle" | in every cycle outside reset for `tile_U`, `tile_M` and `chip_T`; line 345 says so, the table does not |
| line 29 | "every word executed is the last one written to that address" | the last one the port wrote; writes during reset are not checked, and SEMANTICS 3.1 keeps the memory's contents over a reset |
| line 33 | "every pad is, in the same cycle, what the ... tables make of the tiles' ports" | outside reset |
| line 62, D-119 item 3 | the SRAM macro is the only assumption about the chip that no task proves | also: the macro's BIST enable in write cycles and `A_DLY`, the tiles' clock at the top, which kind each tile is, the encodings in `keyer_isa.vh`, and that `FORMAL` and `SYNTHESIS` select the same text |
| line 69 | "`chip_T` is for three tiles, tile 0 with 512 words" | three tiles; the kind is not checked |
| line 53 | the host sends byte numbers 0 to 2 only (`cap_X`, `tile_H`) | `cap_X` assumes it in every cycle, `tile_H` proves it in strobe cycles. Harmless here, since capture reads it only with a strobe |
| line 48 | the assumptions of one task that another proves | the list leaves out one of `ser_X`: no tick while the period is 0. It is proved (`tile_U`, `core_V`) |
| line 66 | `chip_T` assumes CS_n high during reset | and SCK low |

Everything else in the section says what its task proves. `tile_H` and `tile_R` do assume nothing but
the first reset.

**A fix QA tried, not applied anywhere:** `suggested.patch`, 12 lines in five files of `formal/timing/`.
It checks the pads, MISO and IRQ during reset too, asserts that the memory's write enable is the host's
or the engines', reads the BIST enable on writes, and puts a flop on each stand-in's clock. With it all 43 tasks still
pass on the frozen chip, and 17 of the 30 bugs that got through are caught or refused
(`patched.txt`; "NO VERDICT" there is Yosys refusing the gated clock).
It leaves `dly_low`, the tile kind, the header and `ifdef FORMAL`: for each of these one sentence under
"Not proved" is enough.

## Bugs for the firmware session

| # | Found | What | Failing test | Severity | Smallest fix |
|---|---|---|---|---|---|
| F1 | 2026-12-24, Q-009 item 2 | `docs/outside_cores.md` (pair 6) gives the wrong cause for nandland `SPI_Slave`'s mode-0 miss. The symptom is exactly as written (E4h read as F2h; checked independently on the core's current master, e12af34). But in simulation the one-bit-late read comes from the TX bit counter restarting at 7 (`SPI_Slave.v:158`) while the preload already drives bit 7, not from the rising edge (`:154`): the block on negedge still reads F2h, and a restart at 6 alone reads right. The rising edge is a separate hold-time hazard in hardware. Modes 1 and 2 fail the same way; mode 3 reads right; `w_CPOL` is unused. See "Outside core: nandland's SPI_Slave" | `test/qa/outside/nandland_spi_slave/run.sh` | low (a doc's explanation of an outside core; no Keyer change) | name the counter as the cause seen in simulation and the edge as a hardware hazard; say modes 1 and 2 fail too; the same in `docs/FACTORY_LOG.md`'s line for this core, and in any upstream report |
| F2 | 2026-12-24, clean-machine test (Q-009 item 3) | README:111-124 "with Python alone (Python 3.9 or later, nothing to install) ... The same runs in a browser: `python3 tools/playground.py build`": the build fails without pytest, because `build_catalogue` (`tools/playground.py:146-154`) imports every `tools/judges/test_judge_*.py`, which import pytest. The page then 404s on `catalogue.json`, `files.json` and `py/`. Fails on both fresh images (python:3.9-slim-bookworm, ubuntu:24.04); the readers' Macs passed only because their Python already had pytest | `test/qa/clean/ci_51515502345/clean-minute-0/05.log`, `06.log` (and `clean-minute-1`) | medium (the one-minute browser demo does not build on a clean machine) | read the judges' catalogue data without importing pytest (guard the import, or move the data out of the test modules), or say pytest is needed |
| F3 | 2026-12-24, readers 2 and 3, clean-machine test | The playground page links to `https://github.com/ahan17x/keyer/blob/fw/docs/...` (`faults.md`, `isa.md`): branch `fw`, not master | `clean-minute-0/06.log` ("external, not fetched" lines) | low | link to master or to a relative path |
| F4 | 2026-12-24, red team 16 (Q-009 item 4) | `docs/LATENCY.md:20` "Each edge of `ui[7]` is answered on `uo[5]`": the answer loop misses edges closer than its own length. Every edge is answered only when the input stays high for at least 4 cycles and low for at least 6; with 3 high and 10 low, 4 of 8 edges are answered (the others are missed, not late). The harness spaces edges 8 to 19 cycles apart, so it never meets this | `test/qa/redteam_16/` (`build.sh`, then `vvp -n lat_tb.vvp +MODE=2 +THREAD=0 +PHI0=5000`: 106 of 160 pulse shapes miss edges) | low | state the minimum pulse widths |
| F5 | 2026-12-24, red team 16 | `docs/LATENCY.md:69-74` "never earlier" for an edge in the setup and hold window covers only the setup side: an edge just after a clock edge, taken at that edge (which the page allows), comes out one clock earlier, just under one clock for the pass-through. "Never at a wrong level" has no figure behind it | not testable on the RTL (a flop's window); the report argues it | low | say "up to one cycle earlier or later" |
| F6 | 2026-12-24, red team 16 | `docs/LATENCY.md:91-94` says the bench measures the whole input-to-output delay; BENCH.md 8.5 measures from `uo5` to `uio0`/`uio2`, two clocks plus the difference of two output pads, so the input pad's delay is not in it, and its results row is empty | not testable on the RTL | low | describe what 8.5 measures |
| F7 | 2026-12-24, red team 16 | the `latency` workflow runs the Makefile default (NCORES=2, every tile 512 words), not the chip's configuration, so the 256-word tile that does the flip in the chip is never the one measured in CI. QA's runs at NCORES=3 MEM512=1 give the same numbers, so nothing changes today | `test/qa/redteam_16/report.md` | low | run the latency test at NCORES=3 MEM512=1 |
| F8 | 2026-12-24, red team 17 (Q-009 item 4) | The playground's Python dies on an edited program the CLI rejects cleanly: `.equ ZZ, not not ... 1` with 1,456 or more `not`s (or a long chain of unary minus) in st7735's program gives the CLI `assembler: ... unsupported expression`, exit 2 (Python 3.9, 3.13, 3.14), but the page `RangeError: Maximum call stack size exceeded` from `ast.parse` (`tools/keyerasm.py:95`); afterwards every run, even unedited flexray, says "Pyodide already fatally failed" until the page is reloaded | `test/qa/redteam_17/` (`typed_run.sh`, `log_typed.txt`; Chromium pane) | medium (the page stops working until reload) | cap the expression's nesting or length before `ast.parse`, and catch the failure in glue.py |
| F9 | 2026-12-24, red team 17 | `site/playground/index.html:189` prints "The line decodes to the text, and core 2 received it unchanged" whenever the flip is off, without comparing: with `ldi r0,'A'` added after `pop r0`, the page shows `AAAAAAAAAAAA` under that verdict; the CLI's report prints no OK line for the same run | `test/qa/redteam_17/req_t_uart_allA.json`, `out_t_uart_allA.json`, `log_t_uart_allA.txt` | medium (the page states a false result) | compare `received` with `decoded_clean` before that verdict |
| F10 | 2026-12-24, red team 17 | For an edited program the page and `playground.py run --source` (`tools/playground.py:294`) report the judge's outcome for the flip without checking that the unflipped copy passes: with flexray's CRC start 0xFEDC changed to 0xFEDD the page says the judge "calls this flip caught"; `tools/faults.py flexray` on that program says `n/a` (the clean copy already fails) | `test/qa/redteam_17/flexray_crcinit.s`, `faults_flexray_crcinit.txt` | low | report "the clean copy fails" when it does |
| F11 | 2026-12-24, red team 17 | Lesser differences: max72xx runs at 60 MHz (flip at cycle 24962 for 600) where `tools/faults.py max72xx` and faults.md run it at the judge's 12 MHz (5042 for 120), because `playground.py:155` calls `rtl_case()` at its default clock (outcome still silent); a decimal literal of more than 4,300 digits assembles under Python 3.9 (the README's minimum) and fails under 3.11 and later, the page included; "the instruction set" links to `fw`'s isa.md ("version 0.3 (draft)") and faults.md to `fw`; the status line calls Pyodide 314.0.8 "Python 314.0.8" | `test/qa/redteam_17/faults_max72xx*.txt`, `pg_max72xx.txt`, `log_t_bigdec_*.txt` | low | pass the judge's clock; limit literal length in keyerasm; link master; show `sys.version` |
| F12 to F19 | 2026-12-26 (Q-010 item 1) | The bench checks that pass damaged recordings: see "F12 to F19 and F23 to F25 as first found" below | there | high to low, in that order | there |
| F20 | 2026-12-26 (Q-010 item 2) | `docs/bench_1225.md` and BENCH 8.9 (row 20:55), `docs/bench_marathon.md` 4.2 and FACTORY_LOG say the first filmed sweep stopped "with 32 of 60 protocols run (30 pass; aud and dsi fail)". The kept file has 33 rows: 31 pass, 2 fail. Row 33, mlx90614, was recorded before the Mac slept (21:29:37) and judged after it woke (`"seconds": 880.7`) | `wc -l captures/bench_1225/sweep_20261225_205552_film/results_interrupted.jsonl; tail -1` of the same | low (understates) | say 33 (31 pass), or say why the last is left out |
| F21 | 2026-12-26 (Q-010 item 2) | 11 of the 76 log links in `docs/bench_1225.md` point at files that are only in the firmware worktree, not in git, so they are dead on GitHub: 8_5-delay 174359, lines 173521, 173957, 174338, 174445, 191944, 214637, ready 181459, 214632, 214857, 235843 (three of them film rows). The page also says "BENCH.md 8.9 has the same runs": 16 unfilmed runs are missing there and lines 171525 is there twice; `marathon_20261225_203611_practice.log` has no row on either | `git ls-tree -r --name-only origin/fw captures` against the page's links | low | commit the 11 logs; say "8.9 has the filmed runs and the first runs" or fill it |
| F22 | 2026-12-26 (Q-010 item 2) | `docs/bench_marathon.md` 4.4 quotes board runs that nothing kept shows: aud 23:36, dsi 23:37 ("first start edge 5.833 ms"), seven_segment 23:52 ("8 of 8 runs on the board pass; 2 of those 8 recordings fail without" the settling rule). The only kept record of that half hour is the 23:37 to 23:38 practice sweep, seven_segment **fail**. The third filmed take supports the first two (aud passes; dsi's first edge 5.834 ms after its mark) and seven_segment passes there; the 8 of 8 rests on the text alone | no log or recording under `captures/` with those times | low | keep the recordings, or say they were not kept |

### F12 to F19 and F23 to F25 as first found (Q-010, 2026-12-26, fw 0caa98c)

History: all closed but F15's remainder; verdicts in "F1 to F25 re-checked" below.

Every check of video 1 and of the 60-row sweep was run on last night's own
recordings, undamaged (all pass) and then damaged: lines stuck, wires
swapped, one bit inverted, another rate, cut short, another row's file, an
empty file. **These still pass. Worst first.** None of them hid
a fault in last night's film: its LIN and MIDI flips read as the model's,
its 62 CAN frames are the 62 the board sent, its delay runs have all 12
edges, and its wire checks are clean from end to end.

Run the commands in the `fw` worktree. `B=captures/bench_1225`. They write
only `/tmp/bad.csv` and the tools' own `captures/bench/*.json`.

| Id | What still passes | Command that shows it | Closes when |
|---|---|---|---|
| **F12** | **8.5-lin and 8.5-midi pass while printing "NOT as the model's prediction".** `bench_faults.py` prints the comparison and does not use it: the exit code is 0, so `bench` says pass. Nor is the flip's place or length compared. With AD3 DIO 5 on uo5 (no flip on it at all) 8.5-lin reads "differ once, for 1.0 us ... masked ... NOT as the model's prediction (caught)", exit 0. In 8.5-midi a flip of another bit, 576 us after the first edge instead of 1216, reads "as the model's prediction (silent)", exit 0. **The chip's own capture is not judged against the model either** (found 2026-12-26, round 2): `capture_verdict` prints "NOT equal to the model's capture" and returns ok; 10 of 16 damaged captures pass for lin (one of them, an idle entry twice, rightly) and 10 of 16 for midi (an entry gone, half the entries, an edge 40 cycles early). It asks only for one span of about the right length. So both runs pass whenever some flip is seen, wherever it lands and whatever sigrok makes of it. 8.5-song's version refuses 16 of 16. Last night's filmed runs do read "equal to the model's, entry for entry" and "as the model's prediction" | `awk -F, -v OFS=, '/^-?[0-9]/{$12=$11}1' $B/8_5-lin_20261225_181525_film/captures/wf/fault_lin.csv > /tmp/bad.csv; .venv/bin/python tools/bench_faults.py lin --csv /tmp/bad.csv; echo exit $?` and `awk -F, -v OFS=, '/^-?[0-9]/{n++; $12=$14; if(n>6789348 && n<=6789380) $12=1-$12}1' $B/8_5-midi_20261225_181710_film/captures/wf/fault_midi.csv > /tmp/bad.csv; .venv/bin/python tools/bench_faults.py midi --csv /tmp/bad.csv; echo exit $?`; `python3 test/qa/bench/chip_capture.py FW_COPY` on branch `qa` | until fixed: read **three** lines of each run's log before using the take: "equal to the model's, entry for entry", "as the model's prediction", and the AD3 line, whose two pairs of numbers must agree (lin 52.1 us at 2137.6 us). The first two alone are not enough (round 4): with DIO 5 upside down lin prints "the copies differ once, for 7020454.0 us ... (model: 52.1 us at 2137.6 us)", then "as the model's prediction (caught)", exit 0. Fix: `capture_verdict` returns `ok and same`; the exit code needs the outcome equal to the model's, and the one span within 2 samples of the model's place and length (`midi_judge_recording` already does this) |
| **F13** | **8.8 passes with the CAN bus silent for most of the run.** The check wants at least one ACK, both identifiers and no warning; it never counts frames. DIO 5 held high from 10 s on: 8 frames of 62, pass. The first 3 frames alone: pass. (A line that falls *low*, as in FB-045, now fails.) **It also passes on an earlier run's CAN**: `run_8_8` does not look at the exit code of the CSV to VCD step, and the old `captures/wf/n3_mine.vcd` is never deleted. On a recording with no DIO 5 at all the step fails (exit 1), sigrok reads last night's file, and 8.8 returns pass with "62 frames ACKed ... 0 warnings" | `awk -F, -v OFS=, '/^-?[0-9]/{n++; if(n>5000000) $12=1}1' $B/8_8_20261225_182319_film/captures/wf/n3_mine.csv > /tmp/bad.csv`, then evening.py's own two lines: `.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('/tmp/bad.csv'); a.write_vcd('/tmp/bad.vcd', t, {5: a.signal(s,'5')})"; sigrok-cli -i /tmp/bad.vcd -P can:can_rx=dio5:nominal_bitrate=250000:sample_point=87.5 -A can=id:data:ack-slot:warnings > /tmp/bad.txt; grep -c "ACK slot: ACK" /tmp/bad.txt; grep -ciE "warning\|must be\|error" /tmp/bad.txt; grep -o "0x24[0-9]" /tmp/bad.txt \| sort \| uniq -c` (about 5 min) ; the old file: `python3 test/qa/bench/stale_vcd_8_8.py FW_COPY FILM_CSV FILM_PLAN` on branch `qa` (evening.py's own `run_8_8`; 25 min here on a busy Mac) | until fixed: `rm -f captures/wf/n3_mine.vcd` before each 8.8. Fix: delete it first and fail on a failed step; the ACK count equals the frames `bench_multi.py` says it sent (62), and the data bytes equal those sent |
| **F23** | **A sweep passes on rows from an earlier run.** `bench sweep` skips every row that `captures/bench/marathon.jsonl` already has, whatever its date, build or take, and judges only the rows it ran. With 59 rows of another day and another build in the file, a filmed sweep that ran one protocol returns **pass**, prints "all rows: 60 of 60 run, 60 pass", and the page and section 5 say the same. A `bench sweep practice` before the film fills the same file | `python3 test/qa/bench/stale_sweep.py FW_COPY WF_DIR TMP` on branch `qa` (bench_marathon's own `run`, evening.py's own verdict; board and AD3 replaced by one kept recording) | a film take starts from an empty file (the old one moved aside), and the verdict needs all 60 rows with this take's build and a date after its start |
| **F14** | **The wire check passes a wire that is dropping out.** It takes a line's median gap and 4 edges. This needs no damage: in the failed check of 17:06, nine lines it called ok had dropped out while the connector was loose (DIO 12 was dead from 1.51 s of 3; DIO 3 had 23,837 edges of about 30,000); at 16:16 it called DIO 7 ok with 11 of 36 gaps wrong. DIO 5 dead after 0.3 s of 3: "lines OK". The three filmed checks and every other pass of the evening are clean from end to end | `.venv/bin/python tools/bench_lines.py --csv $B/lines_20261225_170646/captures/wf/lines.csv` (DIO 12 "ok") and `awk -F, -v OFS=, '/^-?[0-9]/{n++; if(n>300000) $12=0}1' $B/lines_20261225_235848_film/captures/wf/lines.csv > /tmp/bad.csv; .venv/bin/python tools/bench_lines.py --csv /tmp/bad.csv; echo exit $?` | every gap within 2 samples of the line's own, the first edge within one gap of the start and the last within one of the end. All 27 passing checks of the evening meet that |
| **F15** | **8.5-delay passes with 3 of its 4 recordings flat**, or with one line flat in 3 of 4: it pools the edges it finds and does not count them. 3 edges are enough; the film has 12 | `for i in 1 2 3; do awk -F, -v OFS=, '/^-?[0-9]/{$11=$12=$14=1}1' $B/8_5-delay_20261225_182259_film/captures/wf/flip_delay_$i.csv > /tmp/bad$i.csv; done; .venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import bench_faults as b; p={3:[],5:[]}; [p[d].extend(b.midi_delays(f)[0][d]) for f in sys.argv[1:] for d in p]; ok,l,_=b.delay_verdict(p,10.0,50000000); print(*l,ok,sep='\n')" /tmp/bad1.csv /tmp/bad2.csv /tmp/bad3.csv $B/8_5-delay_20261225_182259_film/captures/wf/flip_delay_4.csv` | each recording has as many pairs on DIO 3 and on DIO 5 as DIO 6 has edges, and at least 3 |
| **F16** | **8.2 and 8.3 cannot fail.** A display that never ACKs, or a "n" to every question, is a pass with the note "last step shown: none". They were skipped in last night's film (7 tests) but are in `VIDEO1` | `python3 test/qa/bench/rates_cannot_fail.py FW_COPY` on branch `qa` (calls evening.py's `run_8_2` and `run_8_3` with a display that NACKs, then with every answer "n"): all four pass | the first step (94 kHz; T0H 400, T1H 800 ns) must be seen right |
| **F17** | **8.8's buzzer is judged against nothing.** The plan made from `final2_45.mid` has 0 tones, so the board plays none and DIO 1 is flat for the whole filmed run ("buzzer: 0 of 0 edges"); any level on DIO 1 passes. The page says song.py judged "the MIDI and the buzzer". The MIDI half is real: 712 of 712 messages. 8.5-song's buzzer line is the same (0 of 0) | `grep buzzer $B/8_8_20261225_182319_film.log` | the page and any narration say MIDI only, or a song with a top line is played |
| **F18** | **Sweep rows that pass with a chip output stuck.** `flexray` with TxEN (DIO 7) stuck low, or with TXD and TxEN swapped, also in 8.6; `ad5626` with LDAC (DIO 10) stuck either way or carrying any other line; `spi_master`, `mrf24j40`, `ssi32` and `st7735` with chip select stuck low | `awk -F, -v OFS=, '/^-?[0-9]/{$10=0}1' $B/8_6_20261225_183304_film/captures/wf/cat_flexray.csv > /tmp/bad.csv; .venv/bin/python tools/bench_catalogue.py flexray --csv /tmp/bad.csv` and `awk -F, -v OFS=, '/^-?[0-9]/{$7=0}1' captures/wf/cat_ad5626.csv > /tmp/bad.csv; .venv/bin/python tools/bench_catalogue.py ad5626 --csv /tmp/bad.csv` | those `rtl_case` checks also ask for TxEN's, LDAC's and CS's edges; until then the claim is "decoded right", not "every line right" |
| **F24** | **8.4's "sigrok: the two recordings are the same" holds for two flat recordings** (0 transfers each), so a loose SCL or SDA wire at the AD3 passes that half; the display question is then the whole test. 8.4 is not in `VIDEO1` | `.venv/bin/python tools/bench_replay.py compare A.csv A.csv` with any recording whose DIO 3 and DIO 4 are flat: "0 transfers; ... 0 transfers; the same", exit 0 | the transfers must be non-empty and equal to the text written |
| **F25** | **`jtag_master` passes when a scan goes to the wrong register.** Its check compares the bits sent and drops sigrok's "IR" or "DR" in front of them. One wrong TMS level (DIO 0, 106.5 to 140.9 us) turns the 32-bit data scan of 0x12345678 into an instruction scan, and the row passes. `jtag_master` is one of the filmed 60; its filmed recording has the right scan | `awk -F, -v OFS=, '/^-?[0-9]/{if(!s++)a=$1; t=($1-a)*1e6; if(t>=106.5&&t<140.9)$17=1-$17}1' captures/wf/cat_jtag_master.csv > /tmp/bad.csv; .venv/bin/python JUDGE_ROW . jtag_master /tmp/bad.csv` (JUDGE_ROW: `test/qa/bench/judge_row.py` on branch `qa`, the sweep's own judging of one row) | `tools/fault_cases/case_jtag_master.py` keeps the text with its IR or DR |
| **F19** | **The sweep does not judge the bit rate of 28 rows**: the recording at half speed passes, and for 23 of them at double speed too (listed in `test/qa/bench/README.md`). Most are clocked buses, where any rate decodes. `lfast`, `sipi`, `ook`, `ook_oregon` and `seven_segment` are in the list too | `awk -F, -v OFS=, '/^-?[0-9]/{$1=$1*2}1' captures/wf/cat_lfast.csv > /tmp/bad.csv; .venv/bin/python tools/bench_catalogue.py lfast --csv /tmp/bad.csv` | a "decoded" claim for them does not say "at the right speed", or the row's check compares the shortest pulse with the plan's |

**Not a false pass, but it will stop the film:** `bench sweep film` skips
every row that has a result, and all 60 have one, so tomorrow it will fail
at once with "nothing run: every protocol already has a result" (as at
20:45 last night). Move the third take's file away first, and again after
any practice sweep (F23):
`mv captures/bench/marathon.jsonl captures/bench/marathon_take3.jsonl`.

**What held.** An empty file, a header with no rows, one row and half a file
fail every check. A stale **recording** cannot be read (stale rows can, F23, and 8.8's stale VCD, F13): both capture scripts delete
the old CSV before they start and return an error when WaveForms writes
none, and all 274 recordings kept from the evening carry a time inside
their own run. No sweep row passes on another row's recording (180 tries)
or on a flat recording. 8.5-song catches every damage to DIO 3 and DIO 5.
8.11 catches every stuck line. The numbers behind this and what was tried:
`test/qa/bench/README.md`.

### F1 to F25 re-checked with new damage (2026-12-28, master 620cba2)

**22 closed; F10, F15 and F20 still open, all low.** Each was tried with its
first reproduction where that can run without the board, then with damage its
fix and tests had not seen. F1 to F11 and F20 to F22 were done by a helper in
a clone (report and scripts: `test/qa/recheck_f/`); QA ran every open and new
case again itself. The rest: `round5.py`, `round5_old.py`, `round5_clock.py`,
`round5_video1.py` in `test/qa/bench/`.

| Id | Verdict | New damage | Result |
|---|---|---|---|
| F1 | closed | bytes 81h, 35h, 7Fh in SPI modes 0 to 3 | as the corrected page says |
| F2 | closed | bare venvs on Python 3.9, 3.13, 3.14 | the playground builds |
| F3 | closed | every link in the repository | none to a side branch outside QA's files |
| F4 | closed | random pulse trains with ps widths, tile 1, 50 MHz | 0 trains miss at the stated limit, 40 of 40 just below it |
| F5 | closed | the wording, on every page | corrected |
| F6 | closed | the filmed delays recomputed from the four VCDs | 24 of 24 are 40 ns |
| F7 | closed | the workflow's log, and the chip's configuration run by QA | NCORES=3, MEM512=1; 4 of 4 pass |
| F8 | closed | 25 nested or failing expressions, 1 GB shifts, in Pyodide | the page answers and runs on |
| F9 | closed | two new edited programs | "Not the text" each time |
| **F10** | **open, low** | edited `uart` programs with the flip on | **only the `uart` entry still never looks at the unflipped copy.** Sending `k` for `K` with the flip on bit 5 reads "MASKED: the flip changed nothing"; sending every stop bit low reads "CAUGHT" although the unflipped run already has framing errors. `playground.py run uart --source test/qa/recheck_f/uart_k.s --flip --bit 5`, and `uart_lowstop.s`. Closes when `uart_verdict()` judges the clean copy first, as the other entries do |
| F11 | closed | 34 of 54 flips against faults.md 6.3 | 0 differ |
| F12 | closed | the flip half as long, 5 samples late, a second flip, both copies wrong, copies swapped, a copy upside down; in the chip's capture an entry one cycle long, two swapped, one missing, sent twice, a third line's bit wrong | lin 6 of 6 and midi 6 of 6 refused; captures 12 of 12 refused; the undamaged ones pass |
| F13 | closed | a frame missing, twice, out of order, NACKed, one byte wrong, a foreign frame, more reported than sent; the old file | 7 of 7 refused; the old VCD and CSV are deleted first. `can_verdict` alone passes "0 sent, 0 seen", but `n3 OK` cannot hold then, so the run fails |
| F14 | closed | one edge lost, a 3-sample runt, dead for the last 1 %, two lines crossed, a line carrying its neighbour, a 1 ms recording | 12 of 12 refused. A line upside down passes: on this square-wave test that is the same signal half a period later |
| **F15** | **open, low** | a recording flat, an edge missing, 3 samples late, lines crossed, no delay at all; an extra pulse on DIO 3 | 5 of 5 refused, but **a pulse on DIO 3 that uo5 did not make passes**: each edge of uo5 is looked up on DIO 3 and 5, never the reverse. The film has none. Also `--delay-csv` accepts one file, or one file four times; the bench command always makes four. Closes when DIO 3 and DIO 5 must have as many edges as uo5 |
| F16 | closed | a display that never ACKs; "n" to every question | all four fail now |
| F17 | closed | the wording | BENCH says the buzzer was not judged |
| F18 | closed | on six rows, every line stuck low, stuck high | all refused |
| F19 | closed | all lines 0.8 % fast and slow, on every row | refused on all but ten rows; see the note below |
| **F20** | **open, low** | the raw file counted again | BENCH.md:1873 says 33 rows, then "the 32 results" of the same file (33 lines, 31 pass) |
| F21 | closed | all 91 log links and results | 0 dead, 91 agree |
| F22 | closed | the 8 kept recordings judged with and without the bus rule | as the page says |
| F23 | closed | 59 rows of another build and day in the file | refused: "59 listed rows have no result of this run" |
| F24 | closed | both lack the last write, both have one more, the same wrong byte in both, nothing written | 4 of 4 refused |
| F25 | closed | every line of `jtag_master` stuck, one level inverted | all refused |

**The sweep's check, all 60 recordings of the fourth filmed take: 1,044 damaged
copies, 990 refused, 54 pass** (`round5.txt`).
None of the 54 is a gap against the page's stated rules: 28 are a row's only
line moved whole by 8 samples (the same signal), 7 an edge moved by 2 samples
or less, 18 a clock 0.8 % off on ten short rows, 1 a one-sample pulse on
`seven_segment`, which is read by the settling rule. No missing pulse, lost
period, early stop, late start, upside-down line or swap passes.

Note, low (F33): `docs/bench_marathon.md` says the sweep does not show "a speed
error under 0.5 %". On short rows the 2 samples weigh more: `caliper` passes
up to 1.9 % off, `graycode` 1.4 %, `max72xx`, `dmx512` and `ltc242x` 0.8 to 0.9 %.
The page's own test (all rows fail at 2 %) is right.

New while re-checking, low:

| Id | Finding |
|---|---|
| F34 | BENCH.md:1814 cites `8_8_20261225_152109_practice.log`; git has only the `.log.gz` |
| F35 | 12 bench checks (`ready` and `lines`) of 2026-12-25, 14:45 to 15:10, six of them fails, are on neither bench page and not in git; `bench_1225.md` says "practice runs, repeats and fails included" |
| F36 | `.equ ZZ, 1/0` in a program gives a raw Python traceback on the command line (the page reports it cleanly) |

### Bench records of 2026-12-26 and 12-27 against their logs (2026-12-28)

8.4 and 8.12 to 8.17 on `docs/BENCH.md`, `docs/bench_1225.md` and
FACTORY_LOG at fw 965e43a, and the sentences about them on the summary
pages. Key figures were recomputed from the recordings with scripts of QA's
own (`test/qa/bench_1227/`), not the project's judges.

**The measurements hold.** 8.4: 106 equal transfers in each recording.
8.12: 11 buffers, all CRCs good. 8.13 and 8.16: 64 bytes, FCS right; the
tcpdump file has the 5 frames as staged. 8.14: 116 clock periods, all 2640
ns. 8.15: outbox, result and time of the 21 rows; 10 of them decoded again.
8.17: 16.0002316 ms from pulse to pulse, 54 buffers without a hole.
**Every run in the ledger, the three fails included (8.4 at 16:44 on 12-26,
8.12 at 00:51 and 8.15 at 01:41 on 12-27), is on both bench pages.**

| Id | Severity | Finding | Where |
|---|---|---|---|
| F26 | medium | Two sentences say a run has not been made that has: 8.4 "Status, 2026-12-26: not run yet" (it failed at 16:44 and passed at 18:13), and "the run into a real network port has not been made" in bold (8.16 passed at 15:58). Both contradict the same page | BENCH.md:1234, :940 (also on fwmerge2) |
| F27 | medium | "Every run, practice and fails included, is in docs/BENCH.md section 8" is not true of trials outside the ledger: 8.4's steps on the board between its fail and its pass, where `compare` twice had not ended after 10 minutes, and 8.16's link pulse and frame without the cable. FACTORY_LOG has both. 8.16's "pass on the first attempt" is the first into the port, not the first on the board | README.md:260, SUBMISSION.md:246; FACTORY_LOG FB-062 and F-029; bench_1225.md:101 |
| F28 | medium | "21 of 21" receive rows without the selection: they are the 21 of 51 rows that the AD3 can play, 30 were not played. `docs/bench_rx.md` says so; the summary pages do not | README.md:256, SUBMISSION.md:243, EVIDENCE.md:105 |
| F29 | low | 8.13 reads "the core clock is 59.9925 MHz ... (125 ppm slow)" from one frame. One 10 ns sample over that frame is 174 ppm, so the recording cannot show 125 ppm; 8.17 finds 2 ppm on the same build | BENCH.md:2282 |
| F30 | low | The USB keyboard line in VERIFICATION leaves out its fail (EVIDENCE has it) | VERIFICATION.md:1136 |
| F31 | low | Small slips: "fixed in the harness, not yet shown by a run on the board", with that run on the next line; "89 writes" and "89 recordings" in 8.4's steps where the run had 106; 8.17's first trial at 19:05 on one page and from 19:06 on the other; "one computer's Ethernet port" is a dock's, in a single run | bench_1225.md:93, :102; BENCH.md:1251, :1260, :2691; README.md:257, SUBMISSION.md:244 |
| F32 | low | 8.14's log does not show which bitstream was loaded: its `build:` line is a fixed label, and the last load logged before it is `keyer_usb.fs`. `src/` is the same in both builds | log of 8.14, 2026-12-27 01:18 |

Not checkable from the files: what was seen on the display and in TextEdit,
the wiring, `en10`'s own link state, and the trials, which left no
recording.

## Outside core: nandland's SPI_Slave (Q-009 item 2)

The claim (`docs/outside_cores.md`, pair 6, under "Against the prediction"):
the core's MISO is wrong in mode 0 because it "updates its MISO bit on the
rising edge", so a rising-edge master "reads each bit one bit late", with
the first bit twice (0xE4 read as 0xF2), the whole bit stream shifting across a
multi-byte frame, and a master that samples just before the falling edge
(`fw/spi_ser_master.s`) reading correctly.

QA's check: `test/qa/outside/nandland_spi_slave/run.sh` (QA's own Icarus
tests, not the firmware session's harness; about 5 s). It fetches the
project's current master, which on 2026-12-24 is e12af34, the commit the
claim pinned (no change since 2022-01-31).

**The symptom holds exactly as written.**
- In mode 0, a master that samples MISO just before each rising edge reads
  0xE4 as **0xF2**.
- Over a two-byte frame of A5h A5h it reads **D2h D2h**: bit 7 is sent
  twice, and the first byte's bit 0 becomes the second byte's bit 7.
- A master that samples just before each falling edge reads E4h and A5h
  A5h correctly.
- Every MISO change inside a frame is at a rising SCK edge (15 of 15).
- The block's closing comment says negedge (`SPI_Slave.v:170`), and the
  core's own header says that with CPHA = 0 the "out" side changes on the
  trailing edge (`:63`).

**The cause, as written, is half right.** In a zero-delay simulation the
one-bit-late read does not come from the edge. It comes from the TX bit
counter:
- On CS_n high the counter restarts at 7 (`:158`), while the preload
  (`:192`) already drives bit 7 until the first edge. That first edge then
  loads bit 7 again.
- Moving the MISO block to negedge, as the comment says (`:154`), still
  reads F2h in mode 0.
- Restarting the counter at 6 alone gives the right byte in modes 0, 1 and
  2.

The rising edge is a second, separate defect, which only matters in
hardware. The core changes MISO at the edge the master samples on, so
whether the master sees the old or the new bit depends on hold time. No
zero-delay simulation shows that.

**The defect is also wider than written.**
- Modes 1 and 2 read F2h 72h as well.
- Mode 3 reads correctly.
- `w_CPOL` is computed (`:60`) and never used; the clock is chosen from
  CPHA alone (`:69`).
- The project's own testbench (`Verilog/sim/SPI_Slave_TB.sv`) runs mode 1
  only, in loopback through nandland's separate SPI_Master, and checks
  nothing.

For the firmware session (the owner of `docs/outside_cores.md`): finding
F1 below. Nothing was posted.

## Questions for Ahan

None open. Answered by Ahan on 2026-12-22 (QA_LOG Q-008): questions 1 to
4 (freeze 2026-12-27 with the 12-25 cutoff, the chained farm, `[skip ci]`
on every push, the farm's four jobs plus coverage's three) on their
defaults; question 5 (red team 6's serializer wording) goes to the
hardware session as wording notes for its docs pass, with red team 9's,
below under "Bugs for the hardware session".

## Red team

One fresh subagent at a time, given only SEMANTICS, isa.md and the RTL.
A finding counts only with a test that fails on the current tree.

| # | Date | Target | Result |
|---|---|---|---|
| 1 | 2026-12-21 | open-drain pads (pin unit of both tile kinds, replay and serializer pin writes, PINMODE, the crossbar's tables, pass-through), then the crossbar, reset, the host port | **S2** (16.4 vs 18, spec). Nothing in open-drain: `uio_out & od_mask = 0` holds by construction in both pin units; the serializer's abort and tail writes match 15.1, 15.3, 15.8. Re-measured H1 independently (IRQEN at e + 4, the other writes at e + 5). Tests left, passing: `test_redteam_01_od.py` (22,000 cycles of all three tiles mixing every pin instruction with random PINMODE, OWN, PASS and inputs, checking the open-drain invariant per tile and the crossbar table at the pads every cycle; host write timing of PINMODE, OWN, PASS, inbox, FIFOCLR, CR_CTRL at e + 5). |
| 2 | 2026-12-21 | reset and the host port (10.1 to 10.5, 16.2, 18) | **H2** (reads past data byte 255). Reset: a Yosys pass over the flattened hybrid (`test/qa/redteam_02/noreset.ys`) finds every non-memory flop sync-reset or reset in its source; the only non-zero reset values are `csn_s`, `sel`, `own` (as the spec says) and the core's one-hot thread selects; not reset: FIFO storage (8 leaves it unspecified) and the SRAM output register (never read before a request). Host port: write and read byte timing, outbox pop at e + 4, MISO zeroing including the CS_n-high cycle, the IMEM_DATA pair phase across a transaction end, PC and IMEM_ADDR byte 1, CAP_BUF and REP_BUF byte writes, `sel` copied only while CS_n is high: no other mismatch. Test left, passing: `test_redteam_02_reset_one_cycle` (one cycle of reset from the all-X power-up state gives the reset pads for 64 cycles and a working host port on every tile and the front end). Not done: a two-copy formal check of reset from an arbitrary state. |
| 3 | 2026-12-21 | the crossbar's ownership rule (OWN, 16, 18), then PASS and LOOP against it | **S3** (16.1: pin 10 in an unselected tile, spec). Nothing in the RTL: OWN, PASS, LOOP bytes land at e + 5 (front end `done2`), bytes past the register's length ignored, reads past them 0 (the front end's count saturates at 15, harmless); CORESEL copied when the front end acts on CS_n high; register resets; 0x70 to 0x77 decode in both tile hosts (read 0, writes ignored); the 16.3 and 18.2 tables including owner bit `b` with no, one and several owners; LOOP is `uo` of the same cycle, no combinational loop; `xs` 0 in cycles 0 and 1; CTRL start timing equal in both host kinds. Tests left, passing: `test_redteam_03_loop_and_coresel_timing` (LOOP at e + 5 then same-cycle; `sel` at pad rise + 3; a 16-byte OWN write and read), `test_redteam_03_own_moves_while_driving` (uio 4 driven push-pull, open-drain low and released by the three tiles while OWN steps through all eight values: pad = 16.3 table every cycle, every tile's `level[4]` = pad two cycles earlier). |
| 4 | 2026-12-21 | open drain under replay and the serializer (14, 15, 15.8, 15.9), stuck states, memory port arbitration (10.5), capture and replay registers | **S4** (IMEM_DATA bytes read at the word's request, not per byte), **S5** (one-byte CAP_CFG write ignored), both spec. Nothing in the RTL: the pin unit's writer order (core, replay, serializer, PINMODE) and od gating, including OD and PP in the same cycle; replay's open-drain rule and group 4 and 5 masks; NRZI release writes oe only; serializer abort idle for modes 1 to 3, every mode-3 rule, tails and stuffing, receiver windows, drop rule, group-7 events; capture and replay ARM/DISARM/START/STOP precedence, length 0 and 511, overflow, prefetch, underrun, group 7; memory port host against engine in adjacent cycles; no stuck state found. Tests left, passing: `test_redteam_04_capture_replay_wrap` (capture across the end of 512 words, replay of length 0 across the wrap with its spacing, a 511-entry replay one cycle apart without underrun), `test_redteam_04_replay_on_od_pins` (replay on group 1 with PINMODE changing mid-replay: `uio_out & od_mask` = 0 and the oe rule every cycle). |
| 5 | 2026-12-21 | the IRQ pin, IRQSRC and host-visible status (11, 16), then the core against the ISA (2 to 9, 19) | **H3** (host PC write racing `START`, RTL). Nothing else: IRQ logic and its eight sources, `uo[1]` the OR of the tiles, IRQSRC sampled then 0; STAT, CTRL, LEVELS read patterns; outbox pop at e + 4; IMEM_DATA pair dropped while running; DELAY 0 and 1 and its count on STOP, RUN = 0, soft reset; HALT, START, STOP against a host RUN write; soft reset against a same-cycle commit; WAITD, SETD, SETT, the tick rule and timeout forms; CALL and LR, JMPR on `rs[8:0]`, branch targets mod 512. Test left, passing: `test_redteam_05_irq_or_and_irqsrc` (tiles 0 and 1 started by one CTRL write; each IRQ rises one cycle after its HALT or PUSH; `uo[1]` their OR every cycle; IRQSRC 0x03 then 0x02). |
| 6 | 2026-12-21 | stage 3b (15.9 a, b, c) and serializer mode 3, the SPI master (15.8), on tile 0; 17 constraints 6 and 7 | **Nothing.** Five probes pass (`test_redteam_06.py`): the 15.9 firmware recipe end to end at T = 3 (a 24-byte frame with CRC-32 received on pin 11 into memory through capture group 7, status 0x0050, then sent back behind the preamble by replay group 7 with the Manchester waveform exact cycle by cycle, no gap); mode 3 fed by replay group 7 with capture group 7 recording MISO in all eight cpol, cpha, msb combinations at T = 1, 2, 3 (bytes exact, SCK half-period exactly T, no gap between bytes); capture disarmed and a 4-entry buffer (the rest to `rx_hold`); group-7 underrun in modes 2 and 3; back-to-back frames, the first with a bad FCS. Wording notes, no failing test possible: (a) 15.2 says SERCFG overrides "every engine update of 15.3 to 15.6" and does not name 15.8's MISO capture, so its "an instruction and the engine never write different values to one register in one cycle" is false when SERCFG meets `rx_pipe`; the RTL lets SERCFG win. QA then swept a SERCFG from the other thread across every slot of a mode-3 frame (T = 1 to 3, all cpol and cpha, 1,080 runs, `redteam_06/sercfg_sweep.py`): model and RTL agree in every run. (b) 15.8 "the last bit's capture with cpha = 1 falls at rule 4's tick": only the pad sample does, the capture lands two cycles later, when the transmitter is idle. (c) a replay-fed SPI frame: `SERWT` right after CAPC START completes before the first apply, so "raises CS_n after SERWT" needs RDS bit 8 clear first. Worth a sentence each in 15.2 and 15.8 (Questions 5). |
| 7 | 2026-12-21 | tiles 1 and 2 (256 words) against keyer-s0's own spec (tag `keyer-s0`, which 19 applies), read through 16, 18, 19 | **S6** (bit 3 of the CAP_CFG and REP_CFG group bytes reads 0, both tile kinds, spec). Nothing else: pin unit 5.1 to 5.3, host 10.1 to 10.4 on tile 1, core wraps at 256, capture and replay 14, serializer modes 1 and 2, crossbar and CS_n gating for an s0 tile. Tests left, passing: `test_redteam_07_s0_host_layout` (ID, PC0, IMEM_ADDR, CAP_BUF, REP_BUF, CR_COUNT read periods; IMEM_DATA wrap from word 255 to 0; tile 0 untouched), `test_redteam_07_s0_pc_wrap_jmpr` (JMPR uses `rs[7:0]`, fall-through from word 255 to 0), `test_redteam_07_s0_capture_replay_wrap` (capture at base 254 across the wrap, replay of length 0 across it with exact spacing). Noted, not counted: a word fetched in the cycle of a replay restart is dropped (14.6 read literally would keep it). |
| 8 | 2026-12-21 | the chip as a whole: open-drain buses shared by several tiles (16.3, 18), `ena`, reset at awkward times, several tiles selected, CORESEL 0, IRQSRC with three tiles | **Nothing.** Four probes pass (`test_redteam_08.py`): `od_bus_stretch` (uio 0 held low open-drain by tile 1, driven push-pull by tile 2, waited on by tile 0: pad = 16.3 table every cycle, tile 0's `SET` at the earliest slot 5.2 and 7.2 allow after the release); `ena_ignored` (`ena` toggled at random gives the same pads every cycle as `ena` held 1; the spec defines nothing for `ena`, the RTL drops it in `_unused`); `reset_mid_activity` (reset during pin traffic on all tiles, an armed capture, PASS and LOOP on, mid IMEM_DATA pair: every pad 0 or released from the second reset cycle, every register at its reset value after, program memory kept); `multi_select_and_irqsrc` (writes with CORESEL 7 reach all tiles, reads OR, CORESEL 0 reaches none, IRQSRC 7, 5, 0, 7, `uo[1]` their OR). Noted, not counted: reset is synchronous, so the pads keep their values in the first cycle of `rst_n` low (3.1 read as taking effect at that edge). |
| 9 | 2026-12-21 | SEMANTICS and isa.md read end to end for statements that cannot both hold | **S7** (9 against 2.1, START timing), **S8** (14.2 against 14.4, ARM with length 0), both spec; the RTL follows one sentence of each. Wording only, no behavioural difference (one line each, for whoever edits the spec): 4 cites "sections 7.4 and 8.3" (no 8.3); isa.md 1 "Every blocking instruction has a timeout form" (WAITD, DELAY, SERI, SERIC have none) and its list of blocking instructions omits the serializer waits; isa.md's pin table says pins 16-23 read the "driven value" where SEMANTICS 5.2 says 16 and 17 read 0 (the RTL reads 0); 16.1 "`ui[3..7]` reach every tile unchanged" and 16.3's input property predate LOOP (18.3, 18.4 supersede them); 7.6 calls a soft reset a stop where 3.2 leaves `running` unchanged; isa.md 5a still gives the pair `uio[2k]`, `uio[2k+1]` for Manchester receive (15.9 a: pin 11 + k). Elsewhere consistent: crossbar, front end, pin unit order and open-drain rules, host register layouts, 15.8 and 15.9 cycle claims, the worked examples of 6.3 and 15.3. |
| 10 | 2026-12-22 | open-drain pads with the crossbar under 0.12.3 (5.3, 16.1-16.3, 18.2-18.4), recovery without a hard reset | nothing. `test_redteam_10_crossbar_model`: all three tiles run firmware on both threads (~34,000 cycles; uio 3 toggling OD/PP, OUTB/OUTOE on every uio pin, uo 18-23 from looped inputs, outbox pushes) while the host makes 40 random OWN, PASS, LOOP, PINMODE, IRQEN, CORESEL and read operations; every cycle the pads, MISO, IRQ, each tile's inputs and levels are checked against a checker written from the spec, with `uio_out & od_mask == 0` in every tile and every uio pad driven high passed or owned push-pull. A mutant checker (synchroniser read at c - 1) gives 22,965 mismatches, so the checker is live. `test_redteam_10_sync_start_tile_kinds`: one program in tile 0 (512 words) and tiles 1 and 2 (keyer-s0), started and stopped with all three selected, gives identical pads in every cycle (16.2, 19). Read and ruled out: shared and unowned pass-through, XOR on an OD-owned pin, LOOP combinational paths, the front end's byte saturation at 15, write order within a cycle, recovery of every reached state over the host port. Re-run here: 2 of 2 pass. |
| 11 | 2026-12-22 | stage 3a's CRC unit (15.10, D-093) on `s3a` (SEMANTICS 0.13), tile 0, and its absence in tiles 1 and 2 | **Nothing in the RTL.** 18 probes pass (`test/qa/stage3a/test_redteam_11.py`, kept apart because `qa`'s RTL, h3, has no CRC unit yet): CRCB and CRC1 against a bit-by-bit step written from 15.10 (random polynomials, 0xFFFFFFFF, 0x80000001, 1), half writes, Z and C rules, the timeout bit, one slot each (also with the serializer's holding register full), both threads in adjacent slots, state kept through SERCFG, HALT, START, STOP, host RUN and soft reset (also in the same cycle), cleared by rst_n, the serializer's own CRC-16 frame unchanged cycle by cycle, the engines running beside it, codes 14 and 15, codes 6 to 13 a no-op in the 256-word tiles, ID 5 / 3 / 3, and 15.10's "Use" recipes against a shift-left CRC. A per-cycle monitor checks that crc_r and crc_p change only where 15.10 says. Four deliberate one-line bugs in a scratch copy of src/ were each caught (`redteam_11/mutant_m*.log`). Four wording notes (11 to 14 above). |
| 12 | 2026-12-22 | the H3 fix on `h3` (SEMANTICS 0.14: 9, 10.3, 2.1, 14, 19), both tile kinds | **Nothing in the RTL.** 13 probes pass (`test_redteam_12.py`, 13 of 13 on qa at 16e8d61 and later): PC0 and PC1 racing START at S - 2 to S + 2, byte 0 alone, byte 1 alone (1, 0xFF, 0xFE), bit 8 set and cleared, a third byte; writes for a running thread, after STOP, for the starter itself; no disturbance when no START commits (pads equal, cycle by cycle, to a run writing an unused register, with replay running); an engine taking the START cycle's fetch; host RUN, soft reset and halted threads; IMEM access around PC writes; HALT, DELAY and WAITD around the race; threads starting each other; CALL as the first word (LR); three tiles selected at once. Three broken fixes were each caught (`redteam_12/mutant_m*.log`: no bypass 6 of 12 fail, bypass while running 3 of 12, bit 8 dropped 2 of 13). **S10** (spec, low) and wording notes 15 and 16. |
| 13 | 2026-12-24 | the timing proofs (`formal/timing`, `docs/PROOFS.md`, D-109) on rtl-freeze, both tile kinds: can a wrong chip pass them | **A gap in the proofs, not in the chip (P1).** 18 planted bugs of its own: the suite catches 8 (every core-level bug that breaks the theorem's text); 10 pass it. Each of the 10 fails a check that passes on the frozen RTL (`test/qa/redteam_13/`: `tile_G`, `pins_X`, `core_R`; five also fail a whole-tile simulation). The worst: a register between the core's pin command and the pin unit makes every thread's pin edge one cycle late, and `tile_F` proves PASS on both tile kinds (QA re-ran it: `tile_F` PASS, `tile_G` counterexample at frame 38, simulation 104 of 104 checks fail). The theorem is stated for the tile, but slots and waits are proved on the core alone, the pin unit only as "no change without a write", and the tile only for its fetch rule. |
| 14 | 2026-12-24 | the netlist equivalence check (`formal/lec`, D-104 1) on gds run 51012864700 | **Seven planted wrong designs pass the full check (P2)**: a second driver shorting a flop's output (`qa_short_q`) or data net (`qa_short_d`); a cell model the netlist file defines itself, hidden from `cells.py`'s regex (`qa_own_model`); RTL with an undriven wire (`qa_rtl_undriven`), simulation-only code (`qa_rtl_simonly`), an incomplete sensitivity list (`qa_rtl_sens`), a `VERILOG_DEFINES` entry (`qa_rtl_define`, counts only if LibreLane honours it: unverified). Each shown different in Icarus (the MCID read); in the full check (`qa_fuzz` run 51537713942, master's formal/lec on gds run 51012864700) all seven print `EQUIVALENT`, "proven 15312 of 15312", and the control passes (`test/qa/redteam_14/ci_51537713942/`). Holds: combinational loops, floating tristates, pad shorts, redefinition of an emitted cell, missing macro pins, netlist-side x, wrong pairings |
| 15 | 2026-12-24 | the gate-level and SDF runs' controls (gl_full, gl_catalogue, docs/GATELEVEL.md, docs/GL_SDF.md) | **Six gaps (P3)**. G1: gl_full's delays step pipes `sdf_delays.py` into `tee` under the default `bash -e` (no pipefail; gl_full.yaml:104-109), so its FAIL (slow corner x1.2, or every IOPATH unmatched) leaves the step green and the delay netlist written (QA read the step: no `shell:`, confirmed). G2: `sdf_delays.py` never checks that IOPATH entries matched an instance: with the 4,952 flops' entries renamed (no clock-to-Q) it exits 0 at all corners and passes GL_SDF's "delays present" control. G3: the catalogue harness skips IRQ when the netlist shows X or Z (`test_catalogue_pads.py:161-163`): a floating IRQ passes, gl_full fails it at cycle 0 (latent: 0 X cycles in 109 real logs). G4: both catalogue controls change only the model's side; gl_full has no negative control in the run. G5: `gl_report.py --expect-all` passes a skipped test, counts an `<error>` as passed, and has no completeness check on the timing groups (a renamed test drops out green). G6: `test_catalogue_pads.py:210` runs at 20 ns under `GL_TIMING`, not 16.667. Holds: the netlist simulated is the hardened one with no RTL beside it; real SDF fully matched; timing jobs ran at 16.666 ns; test discovery complete; the GL_SDF draw reproduces (`test/qa/redteam_15/`) |
| 16 | 2026-12-24 | every number in `docs/LATENCY.md`, measured on the RTL (NCORES=3, MEM512=1) with QA's own testbench over SPI, edges swept every 7 ps (9,528 runs a path), the project's harness read only afterwards | **Every number holds; one claim fails (F4)**. Pass-through 2 cycles in every run, flip off and on (exactly 2T minus the edge's phase); answer 5 or 6 cycles by the slot rule; all 16 input pins to all 14 outputs (432 cases) and tiles 1 and 2 follow the same rules; the table's 16 statistics and 4 cycle counts reproduce exactly from the harness's seeds; the cycle formulas match SEMANTICS 18.1, 18.2, 5.2, 7.2, 2.1, 5.3. F4: "each edge of `ui[7]` is answered" holds only for pulses at least 4 cycles high and 6 low; closer edges are missed, not answered late (QA re-ran: 3 high gives 4 or 5 of 8 answered). F5-F7 below (`test/qa/redteam_16/`) |
| 17 | 2026-12-24 | the playground page against the command line (site/playground, tools/playground.py, tools/quickstart.py): real Pyodide 314.0.8 under Deno and the real page in the app's browser pane | **Ordinary use matches; six differences (F8-F11)**. Identical: all 26 non-UART catalogue programs, flip off and on (52 of 52) against `playground.py run --json`; UART over every bit choice and many texts (27 of 27, Python 3.9 and 3.13); the page's UART report equals `quickstart.py` and `flip`, and a VCD rebuilt from the page's waveforms has the CLI's sha256; the 12 files in `py/` and the 27 programs equal the repository's; 25 of 26 flip positions equal faults.md 6.3. Different: a deeply nested expression kills the page's Python until reload (F8); the no-flip verdict says "unchanged" when the bytes differ (F9); an edited program's outcome is unchecked (F10); max72xx at 60 MHz against faults' 12 MHz, a Python-3.9-only literal, and fw-branch links (F11) (`test/qa/redteam_17/`) |
| 18 | 2026-12-26 | master's strengthened timing proofs (D-110 P1): 38 new bugs, both tile kinds | **25 not caught, 19 of them inside or beside the claim** (P1b); 12 caught, 1 no verdict; none is in the chip | `test/qa/redteam_18/report.md` |
| 19 | 2026-12-26 | master's repaired netlist equivalence check (D-110 P2): 33 new designs, 30 wrong | **18 of 30 wrong designs accepted, 14 not disclosed** (P2b); the frozen netlist and RTL hold none of the forms | `test/qa/redteam_19/report.md` |
| 20 | 2026-12-28 | the 43 timing tasks of branch `proof2` (P1b): QA's 18 old bugs, then 60 new ones | 18 of 18 caught; **30 of 60 new ones pass every task**, in five places (P1c to P1g); the frozen chip has none of them | `test/qa/recheck_proof2/` |

## Coverage

Run `qa_coverage` 50917673877 (2026-12-21/22, qa at the s3b 00a4941 tree,
Verilator 5.055 with `--coverage-line --coverage-toggle`): the whole
cocotb suite (`test/Makefile`'s 19 modules, 102 tests, none failed) in the
three builds `check_all.sh` runs (NCORES = 2; NCORES = 3; the hybrid), and
a 60-minute fuzz shard on a coverage build of the hybrid (`fuzz` job: the
farm's generator, the harness, the same Verilator, so the points merge).
Only the chip's own instances are counted. Full lists, with every
uncovered line's source text and every signal with an untoggled bit:
`test/qa/coverage/coverage_hybrid.md` (suite), `coverage_hybrid_fuzz.md`
(suite + fuzz), `coverage_fuzz.md` (fuzz alone), `coverage_all.md` (suite,
all three builds: line 946/1142, 82.8%; toggle 80.9%). The first run,
50903812089 (suite only), gave 938/1142 on the hybrid.

Branches: Verilator 5.055 counts each arm of an `if`, `else` and `case`
as its own line point (the lists label them `if`, `elsif`, `case`), so
the line column is the branch coverage too; it writes no separate branch
points.

The chip (hybrid):

| Module | Line, suite | Toggle, suite | Line, suite + fuzz | Toggle, suite + fuzz | Uncovered lines (suite + fuzz) |
|---|---|---|---|---|---|
| keyer_capture | 77/77 (100.0%) | 1086/1134 (95.8%) | 77/77 (100.0%) | 1128/1134 (99.5%) |  |
| keyer_core | 199/203 (98.0%) | 2740/3022 (90.7%) | 200/203 (98.5%) | 2906/3022 (96.2%) | 3 |
| keyer_fifo | 10/10 (100.0%) | 336/336 (100.0%) | 10/10 (100.0%) | 336/336 (100.0%) |  |
| keyer_front | 70/70 (100.0%) | 959/960 (99.9%) | 70/70 (100.0%) | 960/960 (100.0%) |  |
| keyer_host | 128/128 (100.0%) | 952/968 (98.3%) | 128/128 (100.0%) | 962/968 (99.4%) |  |
| keyer_imem | - | 86/86 (100.0%) | - | 86/86 (100.0%) |  |
| keyer_pins | 37/38 (97.4%) | 622/660 (94.2%) | 37/38 (97.4%) | 646/660 (97.9%) | 1 |
| keyer_s0_capture | 31/63 (49.2%) | 240/1064 (22.6%) | 63/63 (100.0%) | 1058/1064 (99.4%) |  |
| keyer_s0_core | 151/203 (74.4%) | 2443/2988 (81.8%) | 200/203 (98.5%) | 2872/2988 (96.1%) | 3 |
| keyer_s0_fifo | 10/10 (100.0%) | 150/336 (44.6%) | 10/10 (100.0%) | 336/336 (100.0%) |  |
| keyer_s0_host | 87/121 (71.9%) | 751/974 (77.1%) | 119/121 (98.3%) | 968/974 (99.4%) | 2 |
| keyer_s0_imem | - | 84/84 (100.0%) | - | 84/84 (100.0%) |  |
| keyer_s0_pins | 31/38 (81.6%) | 490/656 (74.7%) | 37/38 (97.4%) | 642/656 (97.9%) | 1 |
| keyer_s0_ser | 12/78 (15.4%) | 321/1286 (25.0%) | 78/78 (100.0%) | 1173/1286 (91.2%) |  |
| keyer_s0_tile | 3/3 (100.0%) | 820/1246 (65.8%) | 3/3 (100.0%) | 1219/1246 (97.8%) |  |
| keyer_ser | 94/94 (100.0%) | 1193/1380 (86.4%) | 94/94 (100.0%) | 1267/1380 (91.8%) |  |
| keyer_tile | 3/3 (100.0%) | 1221/1292 (94.5%) | 3/3 (100.0%) | 1265/1292 (97.9%) |  |
| keyer_xbar | 3/3 (100.0%) | 1490/1494 (99.7%) | 3/3 (100.0%) | 1494/1494 (100.0%) |  |
| tt_um_ahan17x_keyer | - | 677/680 (99.6%) | - | 679/680 (99.9%) |  |
| **all** | 946/1142 (82.8%) | 16661/20646 (80.7%) | 1132/1142 (99.1%) | 20081/20646 (97.3%) | 10 |

Every uncovered point, with a test that reaches it or the reason it cannot
be reached:

| Point | What | Reached by, or why not |
|---|---|---|
| `keyer_core.v:410` | `default` of the BCC condition case | unreachable: the eight `KEYER_COND_*` name all eight values of `ir[11:9]`. Formal cover `bcc_default` fails |
| `keyer_core.v:482` | `default` of the XFER function case | unreachable: sixteen functions name all sixteen values of `ir[8:5]`. Cover `xfer_default` fails |
| `keyer_core.v:512` | `default` of the major case | unreachable: sixteen majors. Cover `maj_default` fails |
| `keyer_pins.v:159` | `default` of `case (cmd_op)` | unreachable: the core never sends pin op 7, from any state and any word. Cover `pinop7` fails (control `control`, pin op 6, is reached) |
| `keyer_s0_core.v:406`, `:478`, `:508` | the same three defaults in the 256-word core | unreachable, as above. Covers `s0_bcc_default`, `s0_xfer_default`, `s0_maj_default` fail |
| `keyer_s0_pins.v:156` | `default` of `case (cmd_op)` | unreachable. Cover `s0_pinop7` fails (control `s0_control` is reached) |
| `keyer_s0_host.v:268`, `:272` | the `else` arms of FIFOCLR and REP_CFG (data bytes after byte 0) | reachable: no test wrote more data bytes than a register lists. Reached by `test/qa/repro/cov_extra_bytes.json` (over-long FIFOCLR and REP_CFG writes to tiles 1 and 2, then tile 0; replayed 2026-12-22 on a local coverage build of the harness: the two `else` points hit 4 and 2 times in the s0 hosts, once each in tile 0's; model and RTL agree, 1,712 cycles compared). `qa_coverage`'s fuzz job now replays `test/qa/repro/cov_*.json`, and the generator sends extra bytes on 4% of fixed-length register writes (`fuzz.py` `Gen.FIXED_LEN`). The spec is silent there: S9 |

The covers: `test/qa/formal/run_defaults.sh` (`defaults.sby`, ten tasks;
`defaults_props.sv` wraps `keyer_core`, `defaults_s0_props.sv`
`keyer_s0_core`, each with every input and its initial state free, so a
cover unreached at step 0 is unreached in every reachable state). Run
2026-12-22: both controls PASS (reached), all eight others FAIL
(unreached), as expected.

Reading it: the suite alone leaves the 256-word tiles at 15 to 74% line
(it drives tiles 1 and 2 only through the IDs and a few lockstep cases,
because they are keyer-s0's tile, proved equivalent to it, SEMANTICS 19);
the fuzz farm drives them to 97 to 100%. `keyer_core.v:408` (`BFNE`
taken), the one point the suite missed in tile 0, the farm reaches. The
toggle gaps left are mostly constant bits: configuration and timer words
whose upper bits no program sets (`tid16`, `lvl32`, the serializer's
`poly_m` and `init_m`), `ena` (tied high), and the two unused bits of the
group bytes (S6).

## Timing checker against the model (Q-008 item 5)

`tools/qa/timing_fuzz.py` generates random programs with `SETT`, `SETD`,
`WAITD`, `DELAY`, branches over known and unknown registers, loops with
`DJNZ`, `CALL`/`RET`, and a second thread, then runs each through
`keyerasm --check-timing` and on the golden model. The oracle is the
checker's own definition of on time: a `WAITD` first evaluated in cycle c
is late iff its target was already reached at the thread's previous slot.
Every observed anchor-to-`WAITD` slot count is also checked against the
checker's count for that pair. A program the checker passes (exit 0) that
is late on the model is a BUG (Ahan: a bug for the hardware session).

| Run | Programs | Checker passes | Agree (pass) | Agree (fail) | Checker pessimistic | Late, accepted by its rules (MARGIN, `SETD 0`/`WAITD 1`, "period?") | BUG |
|---|---|---|---|---|---|---|---|
| default generator, seeds 1000 to 3999 | 3,000 | 1,458 | 1,286 | 1,019 | 523 (WAITS 334, LATE 128, UNBOUNDED 26, mixed 35) | 172 | **0** |
| `--jtab` (computed jump tables) | 200 | | | | | | 8 (T1) |
| `--fallentry` (a thread entry fallen into) | 200 | | | | | | 30 (T2) |

- Tight cases: 759 passing programs at 0 slack at their tightest `WAITD`,
  103 at -1 (MARGIN); 507 of them ran their worst path at exactly 0 slack
  (57,884 evaluations), none late.
- The checker's constant folding (`keytiming.step`) agrees with the model
  on 100,000 random single instructions.
- The LATE verdicts the model did not reproduce are all odd k·P, where
  the unlucky tick phase did not come up: pessimism, as designed.
- Shipped firmware: neither hole changes a verdict (T1: 30 unchecked pairs
  in `seven_segment.s`, all on time when checked; T2: 14 files with
  fallen-into labels, no change). Checked on qa's `fw/` (scratch patches
  of the checker, not committed).
- `python3 -m pytest test/qa/timing` (about 15 s): the batch and the
  folding test pass; the two reproducers are strict expected failures
  while T1 and T2 are open.

## Race sweep (Q-008 item 3)

`tools/qa/race.py`: each pair is a host-writable register against an
instruction or engine on the same state. The host write is swept across
every cycle offset from -32 to +32 around the action (offset = the cycle
the write's deciding data byte lands, e + 4, less the cycle the action's
instruction executes; measured on the model, checked linear in the gap),
one run per offset, on the 512-word tile and on a keyer-s0 tile where the
pair applies (tile-1 runs give tile 1 every output pin with OWN). Each
run is compared model against RTL on every pad in every cycle with the
farm's harness and masks, then reads the affected state back through the
host port.

A zero proves something only if the pair's outcome changes inside the
window, so `race.py outcomes` runs the model alone and counts distinct
outcomes (the non-MISO pads with their cycles inside the window, then
every pad aligned to the write). The first sweep (26.0 M cycles, 0
divergences) had 11 pair-tiles with a single outcome: the deciding byte
of IMEM_DATA (its high byte), OWN and PASS (byte 8) was not the one
timed, tile 1's pins did not reach the pads, and the outcome check lost
the bytes read back. Fixed and rerun:

**56 pair-tiles (30 pairs), 3,640 runs, 28,935,616 compared cycles, 0
divergences** (local, 2026-12-22, qa at 4752b62, src tree 926914b9, model
SEMANTICS 0.12.3). 54 of 56 change outcome in the window; the two that do
not are `capbuf_capture_end`, where a CAP_BUF write while the capture runs
is undefined (so every defined offset ends alike; the sweep checks where
the undefined window starts and ends). Sensitivity: with the old IRQEN
timing patched into the model (`--allow h2_sat,irqen_e3`), `irqen_push`
diverges at all 32 offsets where IRQEN lands after the PUSH and at none
before; 0 of 65 without it.

`pc_start` is H3's pair: 0 divergences because 0.12.3 states what the
RTL does. When the fix branch lands with the restored text and model, the
same sweep is the check on the fix (offsets 0 and +1 are the race).

The serializer's configuration has no host register (`SERCFG` only);
the host reaches the serializer through PINMODE (its pin writes obey
`od_mask'`, 15.1) and CTRL (a soft reset, RUN write or STOP must not touch
it, 15): `pinmode_ser` and `stop_ser`, added after the first draft of this
section, sweep both against a frame in flight. Not swept: an IMEM_DATA
read while a thread runs (unspecified, 10.4).

Reproduce: `python3 tools/qa/race.py sweep -j 2 --out DIR` (about 18 min
on two cores), `python3 tools/qa/race.py outcomes -j 2`.

| Pair | State | Host write | Firmware or engine action | Tile | Offsets | Runs | Compared cycles | Not compared (undefined) | Divergences | Model outcomes (offsets where it changes, sampled -8..+8 and ±32) |
|---|---|---|---|---|---|---|---|---|---|---|
| pc_start | PC[1] | PC1 | START by thread 0 (H3) | 0 (512 words) | -32..+32 | 65 | 910,260 | 0 | 0 | 4 (+0, +1, +4) |
| pc_start | PC[1] | PC1 | START by thread 0 (H3) | 1 (keyer-s0) | -32..+32 | 65 | 973,700 | 0 | 0 | 4 (+0, +1, +4) |
| pc_halt | PC[0] | PC0 | HALT of thread 0 | 0 (512 words) | -32..+32 | 65 | 1,052,220 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_halt | PC[0] | PC0 | HALT of thread 0 | 1 (keyer-s0) | -32..+32 | 65 | 1,115,660 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_stop | PC[0] | PC0 | STOP of thread 0 by thread 1 | 0 (512 words) | -32..+32 | 65 | 1,326,715 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_stop | PC[0] | PC0 | STOP of thread 0 by thread 1 | 1 (keyer-s0) | -32..+32 | 65 | 1,390,155 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| run_halt | running[0] | CTRL run | HALT | 0 (512 words) | -32..+32 | 65 | 243,620 | 0 | 0 | 7 (+0, +2, +4, +6, +8, +32) |
| run_halt | running[0] | CTRL run | HALT | 1 (keyer-s0) | -32..+32 | 65 | 307,060 | 0 | 0 | 7 (+0, +2, +4, +6, +8, +32) |
| stop_start | running[1] | CTRL stop | START | 0 (512 words) | -32..+32 | 65 | 1,300,260 | 0 | 0 | 12 (-2, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| stop_start | running[1] | CTRL stop | START | 1 (keyer-s0) | -32..+32 | 65 | 1,363,700 | 0 | 0 | 12 (-2, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| softreset_start | thread 1 | CTRL soft reset 1 | START of thread 1 | 0 (512 words) | -32..+32 | 65 | 1,300,260 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| softreset_start | thread 1 | CTRL soft reset 1 | START of thread 1 | 1 (keyer-s0) | -32..+32 | 65 | 1,363,700 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| stop_delay_end | DELAY[0] | CTRL stop | DELAY expiring | 0 (512 words) | -32..+32 | 65 | 251,160 | 0 | 0 | 7 (-7, -6, -5, -4, -3, -2, -1, +0, +2, +3, +4, +5, +6, +7, +8) |
| stop_delay_end | DELAY[0] | CTRL stop | DELAY expiring | 1 (keyer-s0) | -32..+32 | 65 | 314,600 | 0 | 0 | 6 (-7, -6, -5, -4, -3, -2, -1, +0, +2) |
| inbox_popnb | inbox 0 | INBOX0 push | POPNB (empty) | 0 (512 words) | -32..+32 | 65 | 269,620 | 0 | 0 | 2 (+0) |
| inbox_popnb | inbox 0 | INBOX0 push | POPNB (empty) | 1 (keyer-s0) | -32..+32 | 65 | 333,060 | 0 | 0 | 2 (+0) |
| inbox_bfe | inbox 0 | INBOX0 push | BFE | 0 (512 words) | -32..+32 | 65 | 243,620 | 0 | 0 | 2 (+0) |
| inbox_bfe | inbox 0 | INBOX0 push | BFE | 1 (keyer-s0) | -32..+32 | 65 | 307,060 | 0 | 0 | 2 (+0) |
| inbox_full_popnb | inbox 0 | INBOX0 push (full) | POPNB | 0 (512 words) | -32..+32 | 65 | 329,940 | 0 | 0 | 2 (+1) |
| inbox_full_popnb | inbox 0 | INBOX0 push (full) | POPNB | 1 (keyer-s0) | -32..+32 | 65 | 393,380 | 0 | 0 | 2 (+1) |
| outbox_pop_pushnb | outbox 0 | OUTBOX0 read (pop, full) | PUSHNB | 0 (512 words) | -32..+32 | 65 | 289,640 | 0 | 0 | 2 (+0) |
| outbox_pop_pushnb | outbox 0 | OUTBOX0 read (pop, full) | PUSHNB | 1 (keyer-s0) | -32..+32 | 65 | 353,080 | 0 | 0 | 2 (+0) |
| fifoclr_popnb | inbox 0 | FIFOCLR inbox 0 | POPNB | 0 (512 words) | -32..+32 | 65 | 283,140 | 0 | 0 | 2 (+0) |
| fifoclr_popnb | inbox 0 | FIFOCLR inbox 0 | POPNB | 1 (keyer-s0) | -32..+32 | 65 | 346,580 | 0 | 0 | 2 (+0) |
| fifoclr_pushnb | outbox 0 | FIFOCLR outbox 0 | PUSHNB | 0 (512 words) | -32..+32 | 65 | 269,750 | 0 | 0 | 2 (+0) |
| fifoclr_pushnb | outbox 0 | FIFOCLR outbox 0 | PUSHNB | 1 (keyer-s0) | -32..+32 | 65 | 333,190 | 0 | 0 | 2 (+0) |
| pinmode_set | uio 0 | PINMODE | SET/CLR on a driven pin | 0 (512 words) | -32..+32 | 65 | 269,750 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_set | uio 0 | PINMODE | SET/CLR on a driven pin | 1 (keyer-s0) | -32..+32 | 65 | 333,190 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_outoe | uio 4-7 | PINMODE | OUTOE, OUTB | 0 (512 words) | -32..+32 | 65 | 269,880 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_outoe | uio 4-7 | PINMODE | OUTOE, OUTB | 1 (keyer-s0) | -32..+32 | 65 | 333,320 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_pp | od_mask[3] | PINMODE | PP, OEN, SET | 0 (512 words) | -32..+32 | 65 | 261,300 | 0 | 0 | 9 (+0, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_pp | od_mask[3] | PINMODE | PP, OEN, SET | 1 (keyer-s0) | -32..+32 | 65 | 324,740 | 0 | 0 | 9 (+0, +3, +4, +5, +6, +7, +8, +32) |
| irqen_push | IRQ | IRQEN | PUSH (outbox non-empty) | 0 (512 words) | -32..+32 | 65 | 262,535 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_push | IRQ | IRQEN | PUSH (outbox non-empty) | 1 (keyer-s0) | -32..+32 | 65 | 325,975 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_halt | IRQ | IRQEN | HALT (halted) | 0 (512 words) | -32..+32 | 65 | 236,405 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_halt | IRQ | IRQEN | HALT (halted) | 1 (keyer-s0) | -32..+32 | 65 | 299,845 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| arm_disarm | cap_armed | CR_CTRL ARM | CAPC DISARM | 0 (512 words) | -32..+32 | 65 | 333,190 | 0 | 0 | 2 (+0) |
| arm_disarm | cap_armed | CR_CTRL ARM | CAPC DISARM | 1 (keyer-s0) | -32..+32 | 65 | 396,630 | 0 | 0 | 2 (+0) |
| repstart_repstop | rep_active | CR_CTRL START replay | CAPC STOP replay | 0 (512 words) | -32..+32 | 65 | 375,830 | 0 | 0 | 14 (-8, -6, -4, -2, +0, +2, +3, +4, +5, +6, +7, +8, +32) |
| repstart_repstop | rep_active | CR_CTRL START replay | CAPC STOP replay | 1 (keyer-s0) | -32..+32 | 65 | 375,830 | 0 | 0 | 4 (-8, -6, -2, +0) |
| arm_trigger | cap_trig | CR_CTRL ARM | pin change that triggers | 0 (512 words) | -32..+32 | 65 | 358,280 | 0 | 0 | 3 (+3, +7) |
| arm_trigger | cap_trig | CR_CTRL ARM | pin change that triggers | 1 (keyer-s0) | -32..+32 | 65 | 421,720 | 0 | 0 | 3 (+3, +7) |
| capbuf_capture_end | cap_base, cap_len | CAP_BUF | the capture's last entry | 0 (512 words) | -32..+32 | 65 | 260,216 | 106,514 | 0 | 1 (none) |
| capbuf_capture_end | cap_base, cap_len | CAP_BUF | the capture's last entry | 1 (keyer-s0) | -32..+32 | 65 | 430,170 | 0 | 0 | 1 (none) |
| run_engine_fetch | running[0], fetch | CTRL run | capture write (fetch used) | 0 (512 words) | -32..+32 | 65 | 1,432,405 | 0 | 0 | 12 (-8, -7, -5, -3, -1, +1, +3, +4, +6, +8, +32) |
| run_engine_fetch | running[0], fetch | CTRL run | capture write (fetch used) | 1 (keyer-s0) | -32..+32 | 65 | 1,495,845 | 0 | 0 | 12 (-8, -7, -5, -3, -1, +1, +3, +4, +6, +8, +32) |
| imem_write_halt | IMEM | IMEM_DATA pair | HALT (both stopped) | 0 (512 words) | -32..+32 | 65 | 305,500 | 0 | 0 | 2 (+2) |
| imem_write_halt | IMEM | IMEM_DATA pair | HALT (both stopped) | 1 (keyer-s0) | -32..+32 | 65 | 368,940 | 0 | 0 | 2 (+2) |
| pinmode_ser | serializer pins 0, 1 | PINMODE | SERI frame in flight | 0 (512 words) | -32..+32 | 65 | 295,100 | 0 | 0 | 5 (+6, +7, +8, +32) |
| pinmode_ser | serializer pins 0, 1 | PINMODE | SERI frame in flight | 1 (keyer-s0) | -32..+32 | 65 | 358,540 | 0 | 0 | 5 (+6, +7, +8, +32) |
| stop_ser | serializer | CTRL stop + soft reset 0 | SERI frame in flight | 0 (512 words) | -32..+32 | 65 | 285,740 | 0 | 0 | 7 (-2, +0, +4, +5, +8, +32) |
| stop_ser | serializer | CTRL stop + soft reset 0 | SERI frame in flight | 1 (keyer-s0) | -32..+32 | 65 | 349,180 | 0 | 0 | 7 (-2, +0, +4, +5, +8, +32) |
| own_pin | uo pin 18 | OWN | CLR 18 in the old owner | 0 (512 words) | -32..+32 | 65 | 362,050 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pass_pin | uo pin 18 | PASS | CLR/SET 18 | 0 (512 words) | -32..+32 | 65 | 285,090 | 0 | 0 | 17 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +3, +4, +5, +6, +7, +8, +32) |
| loop_sample | tile input pin 11 | LOOP | RDC 11 | 0 (512 words) | -32..+32 | 65 | 277,030 | 0 | 0 | 3 (-2, +4) |
| coresel_cs | cs_k of tile 1 | CORESEL | RDC 10 in tile 1 | 0 (512 words) | -32..+32 | 65 | 286,260 | 0 | 0 | 7 (-8, -6, -5, -1, +2, +3) |
| **total** | | | | 56 pair-tiles | | 3640 | 28,935,616 | | 0 | 54 of 56 change |

**On the H3 fix** (h3, src 11695fed, SEMANTICS 0.14; Verilator harness
rebuilt on qa after the merge of h3): the whole sweep again, 3,640 runs,
28,935,616 compared cycles, **0 divergences**
(`test/qa/race/h3/sweep.md`). The fix changes the fetch address, which
the thread-control and engine pairs depend on; on the 0.14 model they
still change outcome inside the window: `pc_start` 3 outcomes in both
tile kinds (changes at offsets 1 and 4), `pc_halt` and `pc_stop` 4,
`stop_start` 12, `run_engine_fetch` 12, `softreset_start` 19
(`race.py outcomes`).

## Farm sensitivity to mutants (Q-008 item 4)

`tools/qa/mutsens.py`, run as `qa_fuzz.yaml -f mode=mutsens`: a stratified
sample of the hardware session's mutants (`tools/mutate.py`'s list, less
the equivalents it records and the 3 under `KEYER_IMEM_FLOPS`; 2,174
eligible), each built into the farm's harness and fuzzed with the farm's
own generator on a fixed seed list until the pads diverge or 50 M cycles;
every catch is re-checked with `fuzz.check`. The mutated files are tile 0's
(the 512-word tile); tiles 1 and 2 are keyer-s0's files and carry none of
them.

Run 50977847844 (qa at eea8167, src tree 926914b9, model 0.12.3): **60
mutants, 56 caught, 4 missed: 93 % of the sample, 95 % weighted to the
eligible population**; after the re-check below, 58 of 60 caught or equivalent. Cycles to the first divergence: median 597 k, 90th
percentile 4.6 M, max 12.7 M; 36 caught within 1 M cycles, 54 within 10 M.
Report: `test/qa/mutsens/cloud_50977847844.md`. Checked here: the catch
of `core-d4c6494e` (reset stuck) replays as a divergence on the rebuilt
mutant and agrees on the unmutated design.

| Missed | Line | Why the farm missed it | Done |
|---|---|---|---|
| `top-c3aabb30` | `tt_um_ahan17x_keyer.v:70` `NCORES > K` to `>=` | instantiates a fourth tile that no pad, `own` bit or MISO term reaches with NCORES = 3: equivalent at the pins (an area or netlist check sees it, the farm cannot) | none needed |
| `core-c5d1de32` | `keyer_core.v:649`, STOP leaves `delay = 1` | shows only when firmware STOPs a thread in DELAY and STARTs it again with no host CTRL write between; random programs have STOP and START as 2 % single words | `stopstart_scenario` added: **caught at 2.09 M cycles** on the re-check |
| `core-eb0259aa` | `keyer_core.v:601`, prescale reloaded with 1 after `SETT` with A = 0 | needs `SETT` with a zero register and a deadline read after it; a random register is rarely 0 | `timer_scenario` added; still missed at 40.9 M cycles, and on reading the RTL **equivalent at the pins**: every read of `prescale` is gated by `period != 0` (`keyer_core.v:566`, `:595`), and `period` becomes nonzero only through `SETT`, which writes `prescale` too (`:600`); the core's own formal property (`:812`) does see it |
| `pins-bae6017d` | `keyer_pins.v:110`, replay group 4 drives `uo[4]` | needs a replay running on tile 0 in group 4; REP_CFG was a random byte, rarely followed by a valid START | `replay_scenario` added: **caught at 1.19 M cycles** on the re-check |

The earlier local trial's blind spot (status bit 10 never reached a pad)
was fixed before this run; its mutant (`ser-22ee0534`) is caught here at
317 k cycles. The three new scenarios (about 1 % of steps each) were
checked on 40 runs made only of them: 2.49 M compared cycles, no
divergence. Re-check of the four misses with the new generator, run
locally (`mutsens.py sample --ids ...`): 2 caught, 2 equivalent at the
pins. **The farm, with the three new scenarios, catches every
non-equivalent mutant of the sample: 58 of 58** (56 in the cloud run,
2 more on the re-check). (A cloud re-check would wait behind the farm in the shared
concurrency group, where the farm's next chained run would cancel it.)

### The full campaign's ten new host survivors (rtl-freeze, run 51237699989)

For the hardware session's review (HANDOFF: "10 survived (host reset lines
252-257, new since 12-11)"). The campaign's other survivors in that run are
already in `tools/mutate_equivalents.md`. QA ran the ten through the farm
in `qa_fuzz` run 51323795740 (mode mutsens, `ms_ids`, `src/` 11695fed): 198
run seeds per mutant, 47,200,910 compared cycles each, the unmutated design
agreeing with the model on every seed. **The farm missed all ten.** That is
evidence, not proof. Every farm run starts from a hard reset and compares
from cycle 0, so each mutant's first cycle after reset was exercised 198
times. Report and results: `test/qa/mutsens/campaign_host_survivors_51323795740.*`.
The RTL says why none of them can show (`src/keyer_host.v`, reset branch
251-257; the strobes are set at 275-304):

| Mutant | Reset value mutated | Why it cannot reach a pad |
|---|---|---|
| `host-22b5c8d5` | `run_we` 1 | one run-bits write after reset with `run_val` = 00: both threads stay stopped, as reset left them |
| `host-10f29c80` | `run_val` 01 | read only with `run_we`, which is 0 after reset and is set together with `run_val` (`:275`) |
| `host-a5bc710a` | `rst_pulse` 01 | one soft reset of thread 0 in the cycle after the hard reset: the thread is already in its reset state |
| `host-071ac845` | `pc_we` 01 | one write of PC0 <= {`pc_hi`, `wdata_q`} = 0 (both reset to 0), its reset value; the H3 fetch bypass (`fetch_hw`) fetches word 0, as reset does |
| `host-63c4ca61` | `pc_hi` 1 | read only with `pc_we`, and set in the same cycle as every `pc_we` (`:278`, `:279`) |
| `host-d81089a2` | `imem_re` 1 | one program-memory read of word 0 into `imem_rd_q` while no thread runs; a host IMEM_DATA read issues its own `imem_re` first (`:301`, `:304`), and `imem_rd_q`'s own reset value is already documented as equivalent (`host-07c66559`) |
| `host-43363609` | `imem_lo` 1 | written at byte 0 of every IMEM_DATA and CAP_CFG write (`:272`) before `imem_we` or `cap_cfg_we` can read it |
| `host-e9389d44` | `rep_cfg_we` 1 | one REP_CFG write of `wdata_q` = 0: `rep_group`, `rep_mask` <= 0, their reset values (`keyer_capture.v:115`; the s0 capture `:83`) |
| `host-21b26bcf` | `rep_buf_we` 1 | one REP_BUF write with `buf_idx` = 0 of `wdata_q` = 0: `rep_base` <= 0, its reset value (`keyer_capture.v:116`-`:119`; the s0 capture `:84` also sets `rep_len` <= 0, its reset value) |
| `host-d5b69466` | `buf_idx` 1 | read only with `cap_buf_we` or `rep_buf_we`, which set it in the same cycle (`:292`, `:294`) |

QA's view: all ten are equivalent at the pins. It is the hardware
session's call whether each one goes into `mutate_equivalents.md` with a
written reason or a miter proof. None of them is a gap in the suite.

