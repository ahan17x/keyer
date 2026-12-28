# P1, second red team: does the strengthened timing-proof suite reject new wrong designs?

Clone of master at 62eb9d0; RTL read by `run.py` from tag `keyer-s5` (ff7279b), src/ identical.
Property files unchanged. None of these bugs is in the chip: every check below passes on the frozen RTL.

**Answer: no. P1 is still open.** 38 new bugs (37 on both tile kinds, one where only the
512-word tile has the code; 75 planted designs). 12 are caught, on both kinds. 25 are not caught by any task that
contains the edited file: 19 inside or beside what PROOFS.md claims (findings A to I), 4 disclosed gaps, 2 outside
the claim but listed nowhere. 1 (`h02`, a disclosed gap anyway) has no verdict.
The fixes do catch near neighbours of the ten bugs they were made for (`p08`, `p09`, `t07`, `t08`); they miss the
same faults through another writer, another pin mode or another wire.

## The undamaged suite

`python3 formal/timing/run.py`: 20 of 20 PASS, each "proved for every depth" or k-induction base case and
step (`logs/baseline.log`).

## Method

`./run_all.sh CLONE WORKDIR LOGDIR` does everything. `mutants.py` holds the edits (`mutants.diff` the same as
diffs, both kinds), `rt.py` plants them with the project's own `run.build` and runs the tasks whose model
contains the edited file; it stops at the first task that does not pass, so for a caught bug the other tasks
were not run. Two differences from `run.py`: the five PDR tasks of a core (`old`, `S`, `C`, `H`, `R`) were
proved as one model holding all their assertions (it passes iff the five do); bmc3 is tried for 3 s (30 s for
the task expected to catch the bug) before PDR. Tasks whose model does not contain the file cannot see the bug
and were not run. `sim.py` runs a directed Icarus check, written from SEMANTICS, on the frozen RTL and on the
mutant for each bug not caught (`logs/sim.log`): OK on the frozen file, VIOLATION on the mutant.
`extra.py` runs the red team's own two property files (`props/`) on the frozen RTL and on mutants
(`logs/extra.log`).

## Bugs

Kind columns: 512 = `keyer_*`, 256 = `keyer_s0_*`.

| Id | File (512 name) | Edit in words | SEMANTICS | Both kinds? | 512 | 256 | Verdict |
|---|---|---|---|---|---|---|---|
| c01_wait_twice | keyer_core.v | a wait that blocked at least once does not advance the PC when it completes: it is executed a second time | 2.2 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING A |
| c02_rst_pc | keyer_core.v | an instruction that commits in the cycle of its thread's soft reset is executed again | 3.2, 2.2 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING A |
| c03_halt_starts | keyer_core.v | HALT also starts the other thread | 2.3, 9 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING B |
| c05_bp_level2 | keyer_core.v | BP0/BP1 read level2: a poll loop sees a pin two cycles late | 5.2 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING A |
| c06_bdr_late | keyer_core.v | BDR branches one tick after the deadline | 6.2 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING A |
| c07_reset_run1 | keyer_core.v | thread 1 comes out of reset running, with no RUN write and no START | 3.1, 2.3 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | not listed; finding I (minor) |
| c08_reset_vals | keyer_core.v | after reset CYC is 2, not 0, and NOW is 0xFFFF, so the deadline does not count as reached | 3.1, 1, 6.2 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | FINDING I (minor) |
| c15_push1_lost | keyer_core.v | a PUSH of thread 1 completes and pushes nothing | 7.3 | yes | **not caught**; passes old,S,C,H,R core_D tile_F tile_G | **not caught**; passes s0old,S,C,H,R s0core_D s0tile_F s0tile_G | outside the claim, not listed |
| c10_serrx_end | keyer_core.v | SERRX does not complete on a frame end | 15.2 | yes | core_C FAIL, 1.9 s: BMC counterexample in frame 1 | s0core_C FAIL, 1.8 s: BMC counterexample in frame 1 | caught |
| c11_wtf_pin23 | keyer_core.v | WTF on pin 23 only completes on a low level, no edge needed | 7.2 | yes | core_C FAIL, 1.8 s: BMC counterexample in frame 1 | s0core_C FAIL, 2.0 s: BMC counterexample in frame 1 | caught |
| c12_delay_200 | keyer_core.v | DELAY n is one slot short when n >= 200 | 7.6 | yes | core_D FAIL, 8.8 s: k-induction base case: counterexample in cycle 5 (core_props.sv:193) | s0core_D FAIL, 12.0 s: k-induction base case: counterexample in cycle 5 (core_props.sv:193) | caught |
| c13_tick_run | keyer_core.v | a tick due in the cycle of a host RUN write is lost | 6.1 | yes | core_old FAIL, 2.2 s: BMC counterexample in frame 7 | s0core_old FAIL, 2.1 s: BMC counterexample in frame 7 | caught |
| c14_wrap_8000 | keyer_core.v | NOW - DEADLINE = 0x8000 counts as reached | 1, 6.2 | yes | core_C UNKNOWN, 216.8 s: PDR undecided | s0core_C UNKNOWN, 100.4 s: PDR undecided | caught (cannot pass; no counterexample) |
| c16_start_pcwe | keyer_core.v | START is lost when a host PC write for that thread lands in the same cycle | 9 | yes | core_old FAIL, 1.9 s: BMC counterexample in frame 4 | s0core_old FAIL, 1.8 s: BMC counterexample in frame 4 | caught |
| p01_pinmode_drop | keyer_pins.v | a host PINMODE write drops the core's SET/CLR of the same cycle on every pin 0-7, also pins it does not name | 5.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | FINDING C |
| p02_ser_sel_drop | keyer_pins.v | a serializer write of one pin of its pair (SPI master, ser_sel) drops the core's write of the other pin | 5.3, 15.8 | 512 only | **not caught**; passes pins_P pins_X tile_F tile_G | n/a (no such code) | FINDING C |
| p03_ser_wout_drop | keyer_pins.v | a serializer release (wout = 0, writes uio_oe only) drops the core's uio_out write of the same cycle | 5.3, 15.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | FINDING C |
| p04_od_defer | keyer_pins.v | SET/CLR on an open-drain pin reaches the pad only at the next pin command, whenever that is | 5.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | FINDING D |
| p05_set_releases | keyer_pins.v | SET on a push-pull pin 0-7 also clears its output enable: the pad is released, not driven high | 5.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | FINDING E (weakest) |
| p06_uo16 | keyer_pins.v | SET 16 / SET 17 write, and pins 16, 17 read back 1 | 5.2, 5.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | disclosed (not covered: values) |
| p07_pin24 | keyer_pins.v | SET/CLR of the reserved pins 26-31 write pins 18-23 | 5.1 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | disclosed (not covered: values) |
| p08_level2_15 | keyer_pins.v | level2 of pin 15 only is one cycle old | 5.2 | yes | pins_X FAIL, 1.4 s: BMC counterexample in frame 5 | s0pins_X FAIL, 0.6 s: BMC counterexample in frame 5 | caught |
| p09_rep_uio | keyer_pins.v | a replay write drops the core's write of the same cycle to another pin 0-7 | 5.3, 14.7 | yes | pins_X FAIL, 3.1 s: BMC counterexample in frame 3 | s0pins_X FAIL, 1.3 s: BMC counterexample in frame 3 | caught |
| p10_reset_oe | keyer_pins.v | all bidirectional pins are driven low after reset | 3.1 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | not listed; finding I (minor) |
| p11_outb_prev | keyer_pins.v | OUTB writes the byte of the OUTB before it: the pins show a byte one OUTB late | 5.3 | yes | **not caught**; passes pins_P pins_X tile_F tile_G | **not caught**; passes s0pins_P s0pins_X s0tile_F s0tile_G | disclosed gap (Still not proved, bullet 1) |
| t01_run_swap | keyer_tile.v | the host's RUN bits reach the other thread | 10.3, 2.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING G |
| t02_rst_swap | keyer_tile.v | the host's soft reset clears the other thread's timer, DELAY count, LR and flags | 3.2, 10.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING G |
| t03_pcwe_swap | keyer_tile.v | a PC0 write moves thread 1's PC and the reverse | 10.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING G |
| t04_push_swap | keyer_tile.v | PUSH appends to the other thread's outbox | 7.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | outside the claim, not listed |
| t07_inempty1 | keyer_tile.v | thread 1's POP waits on inbox 0 | 7.3 | yes | tile_G FAIL, 92.0 s: PDR counterexample in frame 72 | s0tile_G FAIL, 101.0 s: PDR counterexample in frame 68 | caught |
| t08_cmd_run | keyer_tile.v | a pin command in the cycle of a host RUN write is lost | 5.3 | yes | tile_G FAIL, 55.1 s: BMC counterexample in frame 69 | s0tile_G FAIL, 50.2 s: BMC counterexample in frame 69 | caught |
| t09_cmd_rep | keyer_tile.v | at the tile a replay apply drops the core's pin command of the same cycle, whatever pins the two name | 5.3, 14.7 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING F |
| t10_cmd_ser | keyer_tile.v | at the tile a serializer write drops the core's command to any pin 0-7 of the same cycle | 5.3, 15.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING F |
| t11_fetch_re | keyer_tile.v | a replay read does not invalidate the next fetch | 2.1, 14.1 | yes | tile_F FAIL, 162.4 s: PDR counterexample in frame 86 | s0tile_F FAIL, 46.5 s: BMC counterexample in frame 86 | caught |
| h01_clr_then_rst | keyer_host.v | a FIFOCLR write soft-resets the thread one cycle after it clears the FIFO | 10.3, 3.2 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | FINDING H |
| h02_ctrl_again | keyer_host.v | the third byte of a CTRL write is obeyed again (it can stop or reset a thread) | 10.3 | yes | no verdict: passes tile_F; tile_G stopped | not run | disclosed gap (Still not proved, host decoding) |
| f01_full15 | keyer_fifo.v | a FIFO is full at 15 entries: PUSH blocks one byte early | 8, 7.3 | yes | **not caught**; passes tile_F tile_G | **not caught**; passes s0tile_F s0tile_G | disclosed (not covered: when a FIFO has room, left to formal/fifo.sby) |
| k01_cap_steal | keyer_capture.v | capture takes a running thread's fetch, only when its two-entry queue is full | 14.1, 2.1 | yes | tile_F UNKNOWN, 264.6 s: PDR undecided | s0tile_F FAIL, 44.4 s: PDR counterexample in frame 268 | caught |

## Findings (uncaught, violates SEMANTICS, and inside what PROOFS.md claims)

**A. No task asserts that a completed instruction advances the PC** (`c01`, `c02`; with `c05`, `c06` for the
branch conditions). Theorem part C says an instruction "completes (commits) at c, as defined in SEMANTICS 2.1
and 2.2"; 2.2 includes `PC <= next`. The tasks assert only the reverse (the PC moves *only* on a commit or a
host write). With `c01` every wait that blocked runs twice: in simulation `WT1` completes in cycle 10 and the
`SET` after it lands in cycle 14, not 12; a `WAITD k` would by the same path advance DEADLINE twice (not simulated). `c02` runs a `SET` twice when a soft
reset lands in its slot. `c05` makes a `BP0`/`BP1` poll loop see the pin two cycles late, `c06` makes `BDR` branch
one tick late. The conclusion "if you know the program and the cycle in which each waited-for thing happens, you
know the cycle of every pin change" needs all four; neither "Still not proved" nor "What is not covered" names
the PC or the branches ("Values" gives `ADD` and pin levels as its examples).

**B. "It rises only by a host RUN write with t's bit 1 or the other thread's `START`" (H1) is not proved**
(`c03`). The frozen core's P4 tests the core's own `do_start` signal, not a decoded `START`, so any instruction
that raises `do_start` satisfies it. With `c03`, `HALT` also starts the other thread and every task passes.

**C. `pins_X` exempts more than "a later writer ... writes the same pin"** (`p01`, `p02`, `p03`). The assertion
is off for pins 0-7 in every cycle with a host PINMODE write whatever pins it names (`!host_mode_we`), and with
a serializer write anywhere in the pin's pair (`ser_k == cmd_pin[2:1]`), ignoring `ser_sel` and `ser_wout`. So a
PINMODE write that names pin 7 can drop a `SET 3` of the same cycle; an SPI-master write of SCK can drop a `SET` of
the other pin of the pair; a serializer release (which leaves `uio_out` alone) can drop a `SET`. These are
neighbours of `rt13_rep_drops_core` on the two other writers.

**D. `SET`/`CLR` on an open-drain pin are not covered at all** (`p04`). `tile_G` and `pins_X` both require
`!od_mask[pin]`. With `p04` a `CLR` of an open-drain pin (I2C) reaches the pad only at the next pin command: not in
50 cycles in the simulation. Part P says "Proved at the tile: ... the second for `SET` and `CLR`", and "Still not
proved" lists only instructions "other than `SET` and `CLR`".

**E. A committed `SET` may release the pin** (`p05`). The assertions look at `uio_out` only, never at `uio_oe`:
a `SET` that also clears the output enable leaves the pad undriven and passes "a committed `SET` or `CLR`
changes its pin at the end of exactly that slot". (Weakest of the list: one can call it a value.)

**F. At the tile, a replay or serializer write may drop an unrelated core pin command** (`t09`, `t10`). `tile_G`
is off for every pin in any cycle with a replay write, and for pins 0-7 in any with a serializer or PINMODE
write; `pins_X` sees only the pin unit, not the tile's wiring to it. `t09`: with replay on pins 0-3, `SET 20` is
lost when the two coincide (seen in the simulation; 10 of its 162 pin writes coincided). PROOFS.md's Status bullet for `tile_G` states the
restriction; the theorem, `docs/EVIDENCE.md` ("no other writer on that pin") and README ("when no other writer
writes that pin") do not.

**G. H1 and the host's strobes are proved at the core's ports only** (`t01`, `t02`, `t03`). The theorem is
"stated for the tile". Swapping the two bits of the host's RUN value, soft reset or PC write between host and
core passes everything: `CTRL = 0x01` then starts thread 1. "Still not proved" names the host's *decoding*
(which strobe a command makes), and here every strobe is right; the wiring from strobe to core is not named.

**H. "A FIFO clear is never a soft reset" / "no host byte is both a soft reset and a FIFO clear"** (`h01`). The
assertion only forbids both strobes in the *same cycle*. With `h01` every FIFOCLR write soft-resets the thread
one cycle later and all tasks pass.

**I. The reset state** (`c07`, `c08`, `p10`; minor). Apart from the DELAY count and the thread-select copies, the
assertions are guarded by `$past(rst_n)`, so the values reset leaves behind are never checked. PROOFS.md
says `cyc` "is 0 in the cycle after reset is released": no task checks it (`c08`). Thread 1 running out of reset
(`c07`) or all of pins 0-7 driven low (`p10`) also pass; the document does not list the reset state as unproved
("the properties are checked in cycles where reset is not asserted in this cycle or the one before" is the
nearest it comes).

## Wording: sentences that say more than the assertions

| Where | Quote | What is asserted |
|---|---|---|
| PROOFS Status, `pins_X`; table row `pins_X`; EVIDENCE "a core write lands in the next cycle" | "a core pin write changes its pin in the next cycle unless a later writer of SEMANTICS 5.3 writes the same pin" | only `cmd_op = 0`; not for open-drain pins; not in any PINMODE cycle; not if the serializer writes anything in the pair (C, D) |
| PROOFS part P | "(Proved at the tile: the first sentence, and the second for `SET` and `CLR` (`tile_G`)" | push-pull pins only, `uio_out` only, and no replay (any pin) in that cycle (D, E, F) |
| EVIDENCE; README | "(no other writer on that pin)"; "when no other writer writes that pin" | no replay write on *any* pin; for pins 0-7 no serializer or PINMODE write on any pin (F) |
| PROOFS Status | "no host byte is both a soft reset and a FIFO clear"; "a FIFO clear is never a soft reset" | the two strobes are never high in the same cycle (H) |
| PROOFS H1 | "It rises only by a host RUN write with t's bit 1 or the other thread's `START`" | or whenever the core's internal `do_start` is high (B) |
| PROOFS "The theorem exactly" | "`cyc`, which is 0 in the cycle after reset is released" | nothing about its reset value (I) |
| PROOFS part C / closing sentence of the plain words | "completes (commits) at c, as defined in SEMANTICS 2.1 and 2.2"; "you know the cycle of every pin change the program makes" | no assertion on the next PC (A) |
| PROOFS Status, `tile_G` | "the serializer waits complete exactly when their condition holds" at the tile | `SERTX`, `SERTXC`, `SERRX`, `SERWT`; `SERI` and `SERIC` are not in `tile_glue.sv` (they are in `core_C`; found by reading, no bug planted) |

## Not findings

- Disclosed: `p11` (`OUTB` one byte late: bullet 1 of "Still not proved"), `h02` (host decoding; no verdict), `f01` (FIFO
  flags are left to `formal/fifo.sby`), `p06`, `p07` (which level or pin a command writes: "Values").
- Outside the claim but not listed either: `c15` and `t04` (a `PUSH` completes and its byte is lost, or lands in
  the other thread's outbox). Worth a line in "What is not covered": no task says a completed `PUSH`, `POP` or
  `SERTX` has its effect.

## What would close it

`props/` has two short property files, written from SEMANTICS. Results in `logs/extra.log`:


| Design | Task | Result |
|---|---|---|
| frozen | tile_G | PASS 57.0 s PDR proved |
| t10_cmd_ser | tile_G | FAIL 5.1 s BMC counterexample in frame 44 |
| frozen | core_E | PASS 19.3 s PDR proved |
| frozen | s0tile_G | PASS 8.2 s PDR proved |
| t10_cmd_ser | s0tile_G | FAIL 4.7 s BMC counterexample in frame 44 |
| frozen | s0core_E | PASS 15.9 s PDR proved |
| t09_cmd_rep | tile_G | UNKNOWN 237.5 s PDR stopped by hand, no verdict (deep: a replay must be set up over SPI); see sim.log |
| c01_wait_twice | core_E | FAIL 2.0 s BMC counterexample in frame 6 |
| c02_rst_pc | core_E | FAIL 3.5 s BMC counterexample in frame 4 |
| c03_halt_starts | core_E | FAIL 2.0 s BMC counterexample in frame 4 |
| c05_bp_level2 | core_E | FAIL 1.9 s BMC counterexample in frame 4 |
| c06_bdr_late | core_E | FAIL 1.8 s BMC counterexample in frame 4 |
| c07_reset_run1 | core_E | FAIL 1.9 s BMC counterexample in frame 2 |
| c08_reset_vals | core_E | FAIL 1.8 s BMC counterexample in frame 2 |

## Not checked

- `h02`: `tile_F` passes on the 512-word tile; PDR on `tile_G` gave no verdict in 12 and in 5 minutes and was
  stopped; the 256-word kind was not run. The simulation shows the violation.
- "Caught" for `c14` (both kinds) and `k01` (512) means only that the task did not pass: PDR was stopped by hand
  after 100 to 265 s with no verdict and no counterexample (a longer bmc on `k01` is clean to 135 frames). `k01` on
  the 256-word tile has a real counterexample (frame 268). `c14` needs NOW to run 32,768 ticks, so no bounded check
  reaches it; the assertion is false on the mutant, so a sound engine cannot pass it.
- For a caught bug, the tasks after the first that failed were not run.
- `c01` and `c03` were also run through the 8 tasks one by one (`logs/official.log`), same result; the other
  uncaught core bugs only through the combined core model.
- `t10` has no simulation; it violates the red team's own tile property, which the frozen tile satisfies.
  `props/tile_glue.sv` on `t09` had no verdict (the simulation shows it); it was not run on the `p` bugs.
- `run.py --bugs` was not rerun. `c15`, `f01`, `t04` were not run against the other proofs in `formal/`, and no
  bug was run against the lockstep tests, which may well catch most of them: the question was what the proofs show.
- `mutants_first_partial.log` is a first start of `c01` with a longer bmc, stopped to save time.

