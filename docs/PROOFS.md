# Keyer: the timing theorem and its proofs

The proofs read the frozen RTL, tag `keyer-s5` (the same commit as `rtl-freeze`; the chip; nothing under
`src/`, `info.yaml` or `macro/` was changed to prove it), and run in CI on
every push that touches `src/` or `formal/` (workflow `timing_proof`).
They were written by a separate session that changes neither the RTL nor
the model. The figures below are from its own clean run; the rerun before
the merge is under "Rerun, 2026-12-23".

## Status, 2026-12-28: from the program's word to the chip's pads (D-119)

**No discrepancy between the frozen RTL and SEMANTICS was found.** Every
property below was proved on `keyer-s5` as it is.

QA's re-check of the same day (P1b, `docs/QA.md` on branch `qa`) showed that
the 26 tasks then in place pass a tile whose output pins are a cycle late or
crossed, whose input pins are a cycle late, and which loses strobes between
the core and the serializer or the capture unit. Reproduced here first: 14
of QA's 18 bugs passed (`formal/timing/results/p1b_before.txt`). With the 17
tasks added since, 43 in all, a task fails on each of the 18.

### Proved by machine, for every depth, on both tile kinds (`chip_T`: the chip)

Each link is one or more tasks. The links meet at ports of the frozen
modules, and each states what is at its port in every cycle.

| Link | What is proved | Task | SEMANTICS |
|---|---|---|---|
| program memory to core | every word executed is the last one written to that address, and the address is the PC of the thread that executes; host, capture, replay and fetch use the port in that order (the SRAM macro's own behaviour is assumed) | `tile_U` | 2.1, 10.3, 10.5, 14.1 |
| inside the core | when each instruction completes and which PC follows (`core_C`, `core_E`); the value of every register, flag and timer after it (`core_V`) | `core_*` | 2, 3, 4, 6, 7, 9, 11, 12 |
| core to the tile's output pins | `uio_out`, `uio_oe` and `uo_out[7:2]` of the tile in cycle c + 1 are what 5.3 makes of cycle c: the executing instruction with its registers, the replay, the serializer, PINMODE. Every bit, its own pin | `tile_P` | 5.1, 5.3 |
| the tile's input pins to the program | every instruction that reads a pin sees the tile's own input of two cycles earlier, or its own `uo_out` of that cycle; an edge wait compares it with the level two cycles before that | `tile_P` | 5.2, 7.2, 7.4 |
| tile to the chip's pads, both ways | every pad is, in the same cycle, what the ownership, pass-through and loop-back tables make of the tiles' ports, and every tile input is its pad in the same cycle (pass-through: two cycles) | `chip_T` | 16, 18 |
| core to serializer, capture and replay | `SERCFG`, `SERTX` to `SERIC`, `SERRX`, `SERST` and `CAPC` arrive in the slot that executes them, with their value and thread; each thread's period and tick are its own; a strobe arrives at no other time | `tile_U` | 14.2, 14.5, 15.1, 15.2 |
| what the unit does with the strobe | its registers change at the end of that slot | `tile_R` | 14, 15 |
| inside the serializer | every register, every status bit and every pin write, in every cycle | `ser_X` | 15 |
| inside capture and replay | every register, every memory access and every replayed pin write, in every cycle | `cap_X` | 14, 15.9 c |
| FIFOs | the count; every byte comes out once, in order, unchanged | `tile_W`, `fifo_X` | 8 |
| host to the units | every write strobe and its value from the tile's SPI pins (`tile_H`), and its arrival at the core, the FIFOs, the pin unit, the capture and the memory (`tile_U`, `tile_R`, `tile_P`) | as named | 10.2, 10.3 |
| units to the host | every bit of every host read on MISO, and the IRQ | `tile_M`, `tile_U` | 10.1, 10.2, 10.4, 11 |

### Still a written argument

- **Joining the links.** No single proof runs from pad to pad. That the
  links add up is read off the table: where two meet, one proves what is at
  the port and the other takes the port as any value, or, in the four cases
  below, assumes something the other proves.
- **Assumptions of one task that another proves:** the host never reads and
  writes program memory in one cycle (`tile_U` assumes, `tile_H` proves);
  the host and the engines never use the memory port together (`tile_U`,
  `tile_R`); `SERTX` and the replay write only an empty holding register,
  and `SERRX` acknowledges only when there is something to take (`ser_X`,
  proved in `tile_U` and `tile_R`); the host sends byte numbers 0, 1 and 2
  only (`cap_X`, `tile_H`). There is no circle: `tile_H` and `tile_R` assume
  nothing but the reset, and `tile_U` only the first two. `tile_U`
  also leaves out a cycle in which `SERTX` and the replay both write the
  holding register; `tile_R` proves that there is none.
- **From the parts to the theorem** below, as before.

### Not proved

- **The SRAM macro.** `sram_track.v` states its behaviour (a read shows the
  last word written, one cycle later). That is the vendor's model, tested
  at gate level and not proved.
- **A host outside 10.1's rules**, at the chip's pads: `chip_T` assumes
  half periods of at least 4 cycles, SCK low when CS_n moves, and CS_n high
  for 4 cycles between transactions and during reset. The tile tasks do not
  assume it.
- **Another chip.** `chip_T` is for three tiles, tile 0 with 512 words
  (`NCORES` = 3, `MEM512` = 1, as in `src/config.json`), and no other count.
- **SEMANTICS itself.** The proofs compare the RTL with that text. They do
  not show that the text is what a protocol needs. The session that wrote
  the references had also read the RTL, so a sentence misread the same way
  in both would not show.
- **`DELAY`** when the word in front of the thread changes during the count
  (capture can write program memory under a running thread).
- **That a wait ever ends**, the netlist and the layout, and anything
  shorter than a clock cycle: see "What is not covered".

### The attack rounds

After QA's bugs, this session planted its own: 20 a round, of kinds not
tried before, anywhere from a pad to the logic behind it, each on both tile
kinds where the code is there (`formal/timing/bugs_rounds.py`, run with
`attack.py`). "Caught" is against the suite as it stood when the round began.

| Round | Kinds | Planted | Caught | Passed | Added |
|---|---|---|---|---|---|
| 1 | late enables, crossed buses, a missing synchroniser flop, swapped configuration bytes, chip wiring, wrong lengths inside the engines | 20 | 17 | `miso_cap_late`, `tx_se0_short`, `cap_dt_long` | `ser_X` and `cap_X`, the serializer and the capture unit register by register |
| 2 | FIFO data, wrap-around and overflow, carries, flags on ties, state not cleared, several owners of a pin | 20 | 18 | `fifo_overwrite`, `fifo_head_next` | `fifo_X`, one byte followed through a FIFO |
| 3 | one value in 65,536, faults tens of thousands of cycles deep, same-cycle races, a filter in the synchroniser, reset values, the memory's write mask, tile inputs crossed at the top | 20 | 20 | none | none |

The rounds ended there. All 60 are now in `run.py --bugs`, and a task fails
on each. Three things to know about these numbers:

- Two of the 60 are **refused, not shown**: `deadline_carry` (about 3,800
  cycles deep) and `cyc_short` (65,534). The proof's induction step fails on
  them, so the suite is red, but no trace from the reset is produced.
- Round 1's first list held an edit that changes nothing: the engine's
  address put before the host's at the memory port. `tile_R` proves that the
  two never meet. `mem_entry_live` was planted in its place.
- The attacker was the session that wrote the properties. Round 3 says less
  than a red team of QA's would.

### For QA: a new red team, please

Against branch `proof2`, with bugs of QA's own, at any place between a pad
of the chip and the logic behind it. `python3 formal/timing/run.py` runs the
43 tasks and `run.py --list` names the bugs already tried. The re-check's
`plant.py` plants with this runner, but its lists `CORE` and `TILE` name the
old tasks only; `attack.py` picks every task whose model holds the edited
file. A new verdict exists, REFUSED (see the rounds above). The places this session would look
first: the four assumptions above, the stand-ins (`free_stub`) and the names
that reach into a unit (`hier()` in `run.py`), `sram_track.v`, and the
sentences of this section against what the property files assert. P1b's four
sentences in this file are changed below; whether the row closes is QA's to
say.

## Status, 2026-12-26: after QA's red teams 13 and 18 (D-110, D-112)

QA planted its own bugs in the frozen tiles twice. None is in the chip:
each of QA's checks passes on the frozen RTL. They showed that the proofs
covered less than this file said.

| | Bugs | Got past the tasks of that day | Added since |
|---|---|---|---|
| Red team 13, 2026-12-24 | 18 | 10 of 18 past the 14 tasks of D-109; the worst makes every pin edge one cycle late | `tile_G`, `pins_X`, `core_R` |
| Red team 18, 2026-12-26 | 38 | 25 of 38 past those 20 tasks, 19 of them inside or beside what this file claimed; one more had no verdict | `core_E`, `tile_W`, `tile_H`; `pins_X` made complete |

Every one of those 36 is now a planted bug that a task catches, on each
tile kind that has the code. What the newer tasks prove, on both kinds:

- `tile_G`: at the tile, with every unit the frozen one, a thread commits
  only in a slot in which it executes; the base-form pin waits, `PUSH`,
  `POP`, `SERI`, `SERIC` and the serializer waits complete exactly when
  their condition holds on the tile's own pin unit, FIFOs and serializer;
  the host's memory requests come only after a cycle with both threads
  stopped.
- `core_R`: after a host RUN write, `running` is the written value, also
  against a `HALT`, `START` or `STOP` of the same cycle (SEMANTICS 2.3).
- `core_E`: the next PC of every instruction (each branch with its
  condition, `DJNZ`, `JMP`, `CALL`, `JMPR`, `RET`, and PC + 1 for the
  rest) and of a host PC write; a thread starts only by a host RUN bit or
  by the other thread's `START`, decoded from the word; the pin command,
  FIFO, serializer and capture strobes each instruction sends, with their
  values, and none from any other; LR; what the soft reset clears; every
  register of the core is 0 after a reset.
- `pins_X`: in every cycle the four drive registers are what SEMANTICS 5.3
  makes of the cycle before: every command, both pin modes, the four
  writers in their order, whichever pins they name; 0 after a reset.
  `level2` is `level` two cycles earlier, `level` the pads two cycles
  earlier (5.2).
- `tile_W`: the same at the tile, from the instruction word: a committed
  `SET`, `CLR`, `WRC`, `OUTR`, `OUTB`, `OUTOE`, `OEN`, `OEF`, `OD` or `PP`
  changes its pins at the end of exactly its slot, and a writer of the
  same cycle overrides it only on the pins that writer names. The host's
  RUN bits, soft resets, PC writes and FIFO clears, and `HALT`, `START`
  and `STOP`, act on the thread or FIFO they name and on no other; a FIFO
  is full at 16 entries and empty at 0.
- `tile_H`: every write strobe of the host interface, and the outbox pop,
  comes in the cycle, for the thread and with the value SEMANTICS 10.2 and
  10.3 give, and at no other time, against a reference receiver on the
  tile's three SPI pads. So a soft reset comes only from a CTRL write's
  first byte.

`tile_W` and `tile_H` keep some units and replace the others by stand-ins
with the same ports and a free value on every output in every cycle
(`free_stub` in `run.py`). Whatever the frozen unit could send is among
those values, so what is proved holds with the frozen unit in place.
`tile_W` keeps the core, the pin unit and the FIFOs; `tile_H` keeps the
host interface. The two meet at the tile's own wires, which have the same
names in both.

What that day's tasks did not prove was listed here: the memory path, the
host's reads and `IRQEN`, the data on the tile's wires. Those are proved
since 2026-12-28; the status above has the current list.

## How it was done

The work, in order: read `formal/` and SEMANTICS and fix the method; write
the properties and the runner (`formal/timing/`: `core_props.sv`,
`tile_props.sv`, `pins_props.sv`, `sram_free.v`, `run.py`); prove each
part on both tile kinds, every part for every depth, none bounded; plant a
bug per part and show the proof fails (11 bugs, each on both tile kinds,
every one caught); one clean timed run of every task; then the
per-program trial of the last section (`formal/timing/prog.py`,
`trial.sh`).

Defaults taken (the task was run hands-off; each is a choice made without
asking):

1. The theorem is stated for one tile, at the tile's own pin registers.
   The chip has three tiles (one `keyer_tile`, two `keyer_s0_tile`). Since
   2026-12-28 `tile_P` takes it from the pin registers to the tile's ports,
   and `chip_T` from there through the crossbar to the pads.
2. "The program text" is taken as the word the program memory returns at
   each fetch. In every proof that word is a free input, a new arbitrary
   value in every cycle, so the result holds for every program and also for
   a memory whose contents change (capture writes into the same memory).
3. The frozen RTL is read with `git show keyer-s5:src/...`. Where a property
   needs a module's internal signals, the proof uses a copy that differs
   from the frozen file by one `` `include `` line before its final
   `endmodule` (the runner checks that removing the line gives back the
   frozen text). The included files only add wires, registers that nothing
   but the assertions reads, and assertions.
4. Engine: abc's PDR where it finishes in seconds; k-induction (k = 6, the
   depth `formal/core.sby` uses) for the DELAY part, where PDR needed 598 s
   on `keyer_core` and k-induction needs 4 s.
5. The models are built by native Yosys 0.71 with the script that sby
   generates (copied from a `yowasp-sby -f core_pdr.sby` run), not by
   `yowasp-sby` itself: on this Mac today `yowasp-yosys` was killed by the
   system at start (return code 137).
6. For the last section the catalogue is `fw/` as it stood on c622f4d
   (129 programs); the tag's own `fw/` is an older copy of it. The three
   trial programs are the same in this repository's `fw/`.
7. "Late" for a `WAITD` is defined in the last section; the task did not
   define it. It agrees with `tools/keytiming.py` on the two control
   programs.

## The theorem in plain words

Take one tile, any program, any behaviour of the pins and of the host.

- Time is cut into clock cycles, and the cycles belong to the two threads
  in turn: thread 0 has the even cycles, thread 1 the odd ones. A thread
  does something only in a cycle of its own (a "slot"), and in each slot it
  looks at exactly one instruction, the one at its program counter.
- That instruction finishes in the same slot, unless it is one of a short
  list of instructions that are allowed to wait. Each of those waits for
  one stated thing and finishes in the first slot in which that thing is
  true: a deadline on the thread's timer, a pin level or edge, room in a
  FIFO or a word in one, the serializer being ready, or a count of slots.
- `WAITD` is the one that sets the rhythm: it finishes in exactly the first
  slot of its thread in which the timer has reached the deadline, and the
  timer counts clock cycles on its own, whatever the threads do.
- Nothing else can hold a thread back. The other thread can only start or
  stop it by an instruction of its own. The host can only stop it, reset
  it, or (while it is stopped) move its program counter or rewrite the
  program. Capture and replay cannot take a slot from it, except that a
  thread can lose the very first slot after it is started. What they and
  the serializer can do is decide when a serializer wait's condition
  becomes true: replay group 7 fills the serializer's holding register,
  which `SERTX` and `SERWT` wait on.
- A pin driven by a thread changes at the end of the slot in which the
  thread's pin instruction finishes, and at no other time, unless the
  replay, the serializer or the host's PINMODE write names that same pin
  in that same cycle: those are applied after the thread's command.

So if you know the program and the cycle in which each waited-for thing
happens, you know the cycle of every pin change the program makes. Each link
from the program's word to the pad is proved; that the links add up to this
sentence is an argument, and the SRAM macro is assumed (Status above). There
is no hidden state (no cache, no pipeline, no arbitration between the
threads) that could move it.

## The theorem exactly

Notation, per tile. Cycles are numbered by the core's counter `cyc`, which
is 0 in the cycle after reset is released. `t = c mod 2` is the owner of
cycle c. `w(c)` is the word on the program memory's read port during c.
Thread t **executes** at c, and its instruction **completes** (commits) at
c, as defined in SEMANTICS 2.1 and 2.2. `reached(a, b)` is "a - b, as a
signed 16-bit number, is not negative" (SEMANTICS 6.2).

**Theorem** (stated for the tile; proved within the limits in Status above). For `keyer_tile` and for `keyer_s0_tile`, for every sequence of
values of `w`, of the tile's input pins and of the host's SPI pins, in
every cycle c after the reset:

**S (slots).** `cyc` increases by one every cycle. Thread t executes at c if
and only if `t = c mod 2`, `running[t]` is 1 during c and the fetch is
valid during c; no other thread executes at c. In a cycle whose owner does
not execute, the core sends no pin command, no FIFO pop or push, no
serializer strobe and no capture-control strobe. The registers of a thread
change only at the end of a slot in which that thread completes an
instruction; its PC only then or by a host PC write while it is not
running; its LR and flags only then or by the host's soft reset.

**C (the commit rule).** If thread t executes the word w at slot c, the
instruction completes at c unless w is one of the waits below, and a wait
completes at c if and only if its condition holds during c:

| Wait | Completes at slot c if and only if |
|---|---|
| `WAITD k` | reached(NOW[t], DEADLINE[t] + k) |
| `WT0 p` / `WT1 p` | pin p's synchronised level is 0 / 1 |
| `WTR p` / `WTF p` | pin p's level is 1 and was 0 two cycles earlier (`level2`) / is 0 and was 1 |
| `PUSH` / `POP` | thread t's outbox is not full / its inbox is not empty |
| `SERTX`, `SERTXC`, `SERI n`, `SERIC n` | the serializer's holding register is not full |
| `SERRX` | the serializer has a received unit, or its frame has ended |
| `SERWT` | the serializer is idle and its holding register is not full |
| the timeout forms `WT0T WT1T WTRT WTFT PUSHT POPT SERTXT SERTXCT SERRXT SERWTT` | the condition of the base form holds, or reached(NOW[t], DEADLINE[t]) |
| `DELAY n` | it is the (n + 1)-th consecutive slot in which t executes this `DELAY` (while the word does not change during the count) |

Every other word, undefined encodings included, completes in the slot in
which it is executed. An instruction that executes and does not complete
leaves the thread's PC, registers, flags and LR as they were and sends
nothing out of the core; it is executed again at the thread's next slot.

**W (`WAITD` is exact).** NOW[t] changes only by +1, in the cycle after the
thread's prescaler reaches 0 (every `period` clock cycles, counted in every
cycle whether or not any thread runs), or to 0 by the thread's own `SETT`
or the host's soft reset. DEADLINE[t] changes only by the thread's own
`SETD`, `SETT`, a completed `WAITD k` (by exactly + k) or the soft reset.
Together with C and H: a thread that stays running completes `WAITD k` in
exactly the first of its slots in which reached(NOW[t], DEADLINE[t] + k)
holds, never earlier and never later.

**H (nothing else holds a thread).**

1. `running[t]` falls only at the end of a cycle in which t completes
   `HALT`, the other thread completes `STOP`, or the host writes RUN with
   t's bit 0. It rises only by a host RUN write with t's bit 1 or the other
   thread's `START`. (The host's bits: from the SPI pads, `tile_H`, to the
   thread, `tile_W`.)
2. If t is running during cycle c - 1 and during its slot c, the fetch at c
   is valid: t executes. The fetch at c is invalid exactly when the host or
   the capture or replay engine used the memory port in c - 1, and they
   take the port only in a cycle whose fetch would serve a thread that is
   not running; so the only slot a thread can lose is the first one after
   it is started.
3. Whether the executed instruction completes depends on nothing but the
   word w(c) and the quantities named in the table of C: thread t's own
   NOW, DEADLINE and DELAY count, the two synchronised pin levels, thread
   t's own FIFO flags and the three serializer flags.

So the complete list of what can change when a thread's instructions
execute is: the waits of C; `HALT`; the other thread's `START` and `STOP`;
the host's RUN write, soft reset (which zeroes NOW, DEADLINE, the timer
period, the DELAY count, LR and the flags), PC write to a stopped thread
and program-memory write while both threads are stopped; and the loss of
the first slot after a start.

**P (pins).** A tile's drive registers `uio_out`, `uio_oe`, `uo_out` and its
open-drain mask change only at the end of a cycle in which one of four
ports writes: the core's pin command, the replay engine, the serializer,
the host's PINMODE write. With S and C, the core's pin command is sent only
in a slot in which the owner completes an instruction, so a pin written by
a thread changes at the end of exactly that slot, for every pin-writing
instruction and both pin modes, unless a later writer of SEMANTICS 5.3
names the same pin in the same cycle (`pins_X`, `tile_W`).

## What is assumed

- Reset (`rst_n` low) in the first cycle of every trace; after that `rst_n`
  is free (a later reset is allowed; the properties are checked in cycles
  where reset is not asserted in this cycle or the one before).
- One clock; every register in the proof is clocked by its rising edge.
  The proofs are on the RTL as Yosys reads it, not on the gate-level
  netlist or the layout.
- In `tile_U`, `ser_X`, `cap_X` and `chip_T`, the assumptions listed in
  Status above, and in no other task. In the core tasks every input of the core is free in every
  cycle: the instruction word, fetch validity, pin levels, FIFO flags,
  serializer flags and all host strobes. In the tile tasks every pin of
  the tile is free, the host interface, capture and replay, serializer,
  FIFOs and pin unit are the frozen modules, and the program memory's read
  data is free; in `tile_W` and `tile_H` the units that are not kept have
  free outputs instead. The properties that hold in the cycle after a
  reset (`core_E`, `pins_X`, `tile_W`) are checked in that cycle.

## What is not covered

- **Values.** The theorem is about when, not what. The values are proved
  beside it since 2026-12-28 (`core_V`, `tile_P`, `tile_U`, `fifo_X`); they
  are not part of the theorem's text.
- **The cycle in which a waited-for thing becomes true.** When a pin level
  changes is up to the outside world (plus the two-cycle synchroniser,
  `pins_X`, and `tile_P` from the tile's own pins); when a FIFO has room is
  up to the host. When the serializer is ready follows from its registers
  (`ser_X`) and from the timer of the thread that configured it (`tile_U`).
  The theorem says the thread reacts in the first slot after, not when that
  is.
- **Pin changes not made by a thread.** The serializer and the replay
  engine write pins on their own timing. P proves only that nothing else
  does; their timing is in `ser_X` and `cap_X`, beside the theorem.
- **The SRAM macro.** `tile_U` proves what reaches its pins and that the
  word executed is the last one written, given the macro's one-cycle read,
  which is the vendor's model and the gate-level tests. In the other tile
  tasks the read data is free.
- **Liveness.** That a wait ever ends is not claimed.
- **The step from the parts to the theorem.** Each part is machine-proved;
  that the parts add up to the theorem is the argument written in this
  file, read by a person.
- **Silicon.** Setup and hold (the layout's timing reports), clock and
  reset quality, metastability at the input synchronisers.

## Rerun, 2026-12-28 (P1b and the attack rounds)

On this Mac, Yosys 0.71 native, in parallel parts:
`python3 formal/timing/run.py`: 43 of 43 tasks PASS, every one "proved for
every depth" (407 s of build and engine time added up; `core_V` is the
longest at 30 s). `run.py --bugs`: 125 bugs (47, QA's 18, 60 of the rounds),
255 runs: 251 counterexamples and 4 refusals (`deadline_carry` and
`cyc_short`, both tile kinds), none passed. Output:
`formal/timing/results/proof2_tasks.txt` and `proof2_bugs.txt`.

On GitHub, `timing_proof` run 52242200175 (73d839b, Yosys 0.72+141), the
same: 43 of 43 tasks proved, 255 bug runs with 251 counterexamples and 4
refusals, in 11 minutes.

## Rerun, 2026-12-26 (red team 18's tasks)

On this Mac, the same tools, now four tasks at a time (`JOBS`):
`python3 formal/timing/run.py`: 26 of 26 tasks PASS, every one "proved for
every depth", 54 s; `run.py --bugs`: 47 bugs, 95 runs, every one a
counterexample, 108 s. The new tasks passed on the frozen RTL as first
written; no property was weakened to make one pass.

On GitHub, `timing_proof` run 51937453946 (00fc6eb, Yosys 0.72+120), the
same: 26 of 26 tasks proved for every depth, 95 of 95 bug runs caught, in
5 minutes. The push's own run, 51935347799, stopped while installing the
tools (BUGS 203).

## Rerun, 2026-12-24 (the six tasks of QA's red team 13)

On this Mac, the same tools: `python3 formal/timing/run.py`: 20 of 20
tasks PASS, every one "proved for every depth", 86 s; `run.py --bugs`: 21
bugs, 44 runs, every one a counterexample ("planted bugs: every one is
caught"), 135 s. The first 14 tasks give the verdicts recorded below; the
includes now name absolute paths (QA's G11: Yosys looked in the current
directory first).

## Rerun, 2026-12-23

Before the merge onto the submission branch, on this Mac (Yosys 0.71
native, `yosys-abc`, `yosys-smtbmc`, z3), from the merged tree:
`python3 formal/timing/run.py`: 14 of 14 tasks PASS, every one "proved for
every depth", 70 s; `run.py --bugs`: 24 runs, every one a counterexample in
the frame of the table below ("planted bugs: every one is caught"), 98 s;
`bash formal/timing/trial.sh`: the two controls on time (k = 8) and late
(frame 19), `midi` proved at k = 12 (2.6 s), `tca6408a` at k = 24 (46.1 s),
`microwire` at k = 18 (44.9 s). Every verdict, depth and frame is the
one recorded below.

## The proofs

One command runs everything: `python3 formal/timing/run.py` (needs `yosys`,
`yosys-abc`, `yosys-smtbmc` and `z3` on the path; no other tool). One task:
`python3 formal/timing/run.py core_C`. A model in which Yosys reports a wire
with two drivers, or a name of the wrong width, is refused. A task passes only with an
unbounded verdict: PDR's "Property proved", or k-induction's base case and
step both passing.

"Old" means the property is in the frozen core's own `` `ifdef FORMAL ``
block, which `formal/core.sby` and `formal/run_core_pdr.sh` prove on
`keyer_core`. `keyer_s0_core` carries the same block, but no script in the
repo runs it (`scripts/check_all.sh` runs `run_core_pdr.sh`, which names
`keyer_core` only); `s0core_old` is its first run.

| Task | Module | Part | Properties | Old or new | Engine | Result | Time (build + engine) |
|---|---|---|---|---|---|---|---|
| `core_old` | `keyer_core` | S, C, W, H | S1, P6 (slot rotation); P3, P7 (PC); T1 (`WAITD`, pin waits, `PUSH`/`POP` rules); T2-T5, T7 (timer, deadline); T8, T9 (a blocked instruction changes nothing); P4, P5, P8 (start, `START`/`STOP` targets); D1; F1 (fetch address) | old | PDR | proved | 0.7 + 6.2 s |
| `s0core_old` | `keyer_s0_core` | S, C, W, H | the same block | old text, first run | PDR | proved | 0.6 + 4.2 s |
| `core_S`, `s0core_S` | both cores | S | executes iff owner running and fetch valid; no strobe without execution; FIFO strobes are the owner's; `cyc` + 1; registers, LR and `blocked` change only as stated | new | PDR | proved | 1.3 + 8.0 s, 0.7 + 7.7 s |
| `core_C`, `s0core_C` | both cores | C, H3 | `done` equals the table of C for every word, in every cycle; a word not on the list completes; PC holds when blocked and moves only on a commit or a host write to a stopped thread | new for the serializer waits, `SERI`/`SERIC`, `DELAY` and "everything else completes"; restates T1 for the rest | PDR | proved | 0.7 + 6.6 s, 1.1 + 5.0 s |
| `core_D`, `s0core_D` | both cores | C (`DELAY`) | `DELAY n` completes at the (n + 1)-th slot, against a reference counter that does not read the core's | new | k-induction, k = 6 | proved | 0.3 + 3.4 s, 0.3 + 3.8 s |
| `core_H`, `s0core_H` | both cores | H1 | `running` falls only by `HALT`, `STOP`, host RUN = 0; and those do stop it | new (P4 old covers the rise) | PDR | proved | 0.7 + 6.1 s, 0.7 + 4.3 s |
| `tile_F`, `s0tile_F` | both tiles, real host, capture, replay, serializer; free memory | H2 | a thread running in c - 1 and c executes at its slot c; the fetch is invalid exactly after a host or engine access; an engine access never takes a running thread's fetch | new | PDR | proved | 1.0 + 0.1 s, 0.9 + 0.1 s |
| `pins_P`, `s0pins_P` | both pin units | P | drive registers change only when one of the four ports writes | new | PDR | proved | 0.1 + 0.1 s each |
| `core_R`, `s0core_R` | both cores | H1 | a host RUN write sets `running` to the written value, against a same-cycle `HALT`, `START` or `STOP` too | QA red team 13 | PDR | proved | 1.7 + 11.4 s, 1.4 + 9.0 s |
| `tile_G`, `s0tile_G` | both tiles, as `tile_F` | S, C, P, H at the tile | commit only when executing; base-form pin, FIFO and serializer waits on the tile's own units; drive registers change only after a committed pin-writing instruction or another writer; a committed `SET`/`CLR` changes its pin at the end of that slot; host memory requests only while both threads are stopped; no soft reset from a FIFO clear | QA red team 13 | PDR | proved | 2.0 + 6.8 s, 1.8 + 2.5 s |
| `pins_X`, `s0pins_X` | both pin units | P, C (pin levels) | the drive registers are in every cycle what SEMANTICS 5.3 makes of the cycle before (every command, writer, pin and pin mode; `pin_ref.sv`), 0 after a reset; `level2` = `level` two cycles earlier; `level` = the pads two cycles earlier | QA red teams 13 and 18 | PDR | proved | 0.3 + 0.2 s each |
| `core_E`, `s0core_E` | both cores | C, H1, P | the next PC of every instruction and host PC write; what starts a thread; the pin command and strobes each instruction sends; LR, soft reset and hard reset values | QA red team 18 | PDR | proved | 1.3 + 12.1 s, 1.3 + 13.6 s |
| `tile_W`, `s0tile_W` | both tiles: frozen core, pin unit, FIFOs; other units with free outputs | P, H at the tile | the drive registers from the instruction word and the other three writers, exactly; RUN, soft reset, PC write, FIFO clear, `HALT`, `START`, `STOP`, push and pop act on the one they name; FIFO occupancy and flags | QA red team 18 | PDR | proved | 1.5 + 11.5 s, 1.6 + 9.8 s |
| `tile_H`, `s0tile_H` | both tiles: frozen host interface; other units with free outputs | H at the pads | every write strobe and outbox pop: cycle, thread and value, against a reference SPI receiver | QA red team 18 | PDR | proved | 0.3 + 10.6 s, 0.2 + 7.7 s |

| `tile_P`, `s0tile_P` | both tiles: frozen core, pin unit, FIFOs; other units with free outputs | P, C at the tile's ports | from the program's word to `uio_out`, `uio_oe`, `uo_out` of the tile; from its inputs to every instruction that reads a pin | QA P1b, 2026-12-28 | PDR | proved | 2.7 + 5.4 s, 2.0 + 4.9 s |
| `tile_U`, `s0tile_U` | both tiles: frozen core, pin unit, FIFOs, memory wrapper; other units with free outputs | C, H at the units' ports | every input port of the serializer, capture, core, FIFOs, host interface and memory, in every cycle; one tracked word of memory | QA P1b | PDR | proved | 2.5 + 7.2 s, 1.9 + 8.2 s |
| `tile_R`, `s0tile_R` | both tiles: frozen core, serializer, capture; other units with free outputs | C | what the serializer's and the capture unit's registers do with each strobe; one user of the memory port a cycle | QA P1b | PDR | proved | 3.4 + 1.5 s, 2.4 + 1.0 s |
| `tile_M`, `s0tile_M` | both tiles: frozen host interface; other units with free outputs | host reads, IRQ | every bit of MISO, `IMEM_ADDR`, the memory requests, the eight interrupt conditions and `IRQEN` | QA P1b | PDR | proved | 0.5 + 1.6 s, 0.7 + 2.1 s |
| `chip_T` | the frozen top, front end and crossbar; tiles with free outputs | P at the pads | pads to tile ports and back; `CORESEL`, `OWN`, `PASS`, `LOOP`; the front end's reads | QA P1b | PDR | proved | 1.1 + 8.8 s |
| `core_V`, `s0core_V` | both cores | values | registers, flags, timers after every instruction, against a reference that computes them from SEMANTICS | QA P1b | k-induction, k = 2 | proved | 3.3 + 27.1 s, 2.7 + 25.0 s |
| `ser_X`, `s0ser_X` | both serializers | the serializer | every register, output and pin write against a reference of 15 | attack round 1 | PDR | proved | 2.0 + 1.8 s, 1.2 + 1.0 s |
| `cap_X`, `s0cap_X` | both capture units | capture and replay | the same against 14 | attack round 1 | PDR | proved | 0.8 + 1.9 s, 0.6 + 1.6 s |
| `fifo_X`, `s0fifo_X` | both FIFOs | FIFO data | the count, and one freely chosen byte from the tail to the head | attack round 2 | k-induction, k = 2 | proved | 0.3 + 0.2 s, 0.3 + 0.2 s |

No part needed strengthening beyond the invariants written with it, and no
part is recorded as bounded. One engine note: the first run of `core_D`
used PDR, which proved it but took 598 s; the invariant that ties the
reference counter to the core's count is arithmetic, which PDR finds
slowly and induction checks at once. The task now uses k-induction.

Times are from one clean run of the first 14 tasks on this Mac (65 s in all, one
core): the first figure is Yosys building the model, the second the
engine.

## Planted bugs

`python3 formal/timing/run.py --bugs` plants each bug in a scratch copy of
the frozen file and runs the task that must catch it, on both tile kinds.
`python3 formal/timing/run.py --list` shows the exact edits.

This section's table is that of 2026-12-26. Since then QA's 18 bugs of P1b
(`bugs_p1b.py`) and the 60 of the attack rounds (`bugs_rounds.py`) are run
with them: the figures are in "Rerun, 2026-12-28", the output in
`formal/timing/results/proof2_bugs.txt`.

Every one is caught on both tile kinds (`rt18_p02` is in code only the
512-word tile has): 47 bugs, 95 runs, each a counterexample, 108 s in all,
four at a time. A bug run looks for the counterexample by bounded model checking
first (abc `bmc3`), since that is what is wanted from it; the `DELAY` tasks
use their k-induction base case.

| Bug | Planted in | What it does | Part | Task that fails | Counterexample, cycle (both tile kinds) |
|---|---|---|---|---|---|
| `slot_regs` | core | the register file's write enable forgets the slot owner | S | `core_S` | 4 |
| `slot_strobe` | core | a pin command leaves the core in a slot whose owner does not execute | S | `core_S` | 1 |
| `commit_serwt` | core | `SERWT` ignores a full holding register | C | `core_C` | 1 |
| `commit_setc` | core | `SETC`, not on the list, blocks while the outbox is full | C | `core_C` | 1 |
| `delay_long` | core | `DELAY n` occupies n + 2 slots | C (`DELAY`) | `core_D` | 3 |
| `delay_stop` | core | `STOP` leaves the stopped thread's DELAY count | C (`DELAY`) | `core_D` | 4 |
| `waitd_early` | core | `WAITD k` completes when DEADLINE, not DEADLINE + k, is reached | W | `core_old` and `core_C` | 3 and 1 |
| `stop_softreset` | core | a host soft reset also stops the thread | H1 | `core_H` | 4 |
| `fetch_engine` | capture | capture and replay take the memory port from a running thread | H2 | `tile_F` | 87 |
| `fetch_host` | tile | the host reads and writes program memory while a thread runs | H2 | `tile_F` | 53 |
| `pins_glitch` | pin unit | an output register follows an input pad with no write | P | `pins_P` | 5 |
| `rt13_pin_pipe` | tile | a register between the core's pin command and the pin unit: every pin edge one cycle late | P | `tile_G` | 38 |
| `rt13_level_swap` | tile | the core's `level` and `level2` swapped: `WT0`/`WT1` two cycles late | C | `tile_G` | 36 |
| `rt13_outbox_flip` | tile | `PUSH` waits on the other thread's outbox | C | `tile_G` | 67 |
| `rt13_mem_owner` | tile | the host uses program memory whenever the thread whose fetch it takes is stopped | H | `tile_G` | 52 |
| `rt13_fifoclr_rst` | host | a FIFOCLR write also soft-resets the thread | H, W | `tile_G` | 35 |
| `rt13_rep_drops_core` | pin unit | a replay write of `uo` drops the core's write of the same cycle | P | `pins_X` | 3 |
| `rt13_level2_uo` | pin unit | `level2` of the output pins is one cycle old | C (`WTR`/`WTF`) | `pins_X` | 4 |
| `rt13_sync3` | pin unit | a third synchroniser flop | C (pin waits) | `pins_X` | 4 |
| `rt13_run_order` | core | the core's `HALT`/`START`/`STOP` win over a host RUN write of the same cycle | H1 (2.3) | `core_R` | 4 |
| `rt13_host_nostop` | core | a host RUN write of 0 does not stop a running thread | H1 (10.3) | `core_R` | 4 |
| `rt18_c01_wait_twice` | core | a wait that blocked at least once does not advance the PC when it completes: it is executed a second time | C | `core_E` | 6 |
| `rt18_c02_rst_pc` | core | an instruction that commits in the cycle of its thread's soft reset is executed again | C | `core_E` | 4 |
| `rt18_c03_halt_starts` | core | HALT also starts the other thread | H1 | `core_E` | 4 |
| `rt18_c05_bp_level2` | core | BP0/BP1 read level2: a poll loop sees a pin two cycles late | C | `core_E` | 4 |
| `rt18_c06_bdr_late` | core | BDR branches one tick after the deadline | C | `core_E` | 4 |
| `rt18_c07_reset_run1` | core | thread 1 comes out of reset running, with no RUN write and no START | H1 | `core_E` | 2 |
| `rt18_c08_reset_vals` | core | after reset CYC is 2, not 0, and NOW is 0xFFFF, so the deadline does not count as reached | S, W | `core_E` | 2 |
| `rt18_c15_push1_lost` | core | a PUSH of thread 1 completes and pushes nothing | C | `core_E` | 2 |
| `rt18_p01_pinmode_drop` | pin unit | a host PINMODE write drops the core's SET/CLR of the same cycle on every pin 0-7, also pins it does not name | P | `pins_X` | 3 |
| `rt18_p02_ser_sel_drop` | pin unit | a serializer write of one pin of its pair (SPI master, ser_sel) drops the core's write of the other pin (512-word tile only) | P | `pins_X` | 3 |
| `rt18_p03_ser_wout_drop` | pin unit | a serializer release (wout = 0, writes uio_oe only) drops the core's uio_out write of the same cycle | P | `pins_X` | 3 |
| `rt18_p04_od_defer` | pin unit | SET/CLR on an open-drain pin reaches the pad only at the next pin command, whenever that is | P | `pins_X` | 4 |
| `rt18_p05_set_releases` | pin unit | SET on a push-pull pin 0-7 also clears its output enable: the pad is released, not driven high | P | `pins_X` | 4 |
| `rt18_p06_uo16` | pin unit | SET 16 / SET 17 write, and pins 16, 17 read back 1 | P | `pins_X` | 3 |
| `rt18_p07_pin24` | pin unit | SET/CLR of the reserved pins 26-31 write pins 18-23 | P | `pins_X` | 3 |
| `rt18_p10_reset_oe` | pin unit | all bidirectional pins are driven low after reset | P | `pins_X` | 2 |
| `rt18_p11_outb_prev` | pin unit | OUTB writes the byte of the OUTB before it: the pins show a byte one OUTB late | P | `pins_X` | 3 |
| `rt18_t01_run_swap` | tile | the host's RUN bits reach the other thread | H1 | `tile_W` | 3 |
| `rt18_t02_rst_swap` | tile | the host's soft reset clears the other thread's timer, DELAY count, LR and flags | H | `tile_W` | 6 |
| `rt18_t03_pcwe_swap` | tile | a PC0 write moves thread 1's PC and the reverse | H | `tile_W` | 3 |
| `rt18_t04_push_swap` | tile | PUSH appends to the other thread's outbox | C | `tile_W` | 4 |
| `rt18_t09_cmd_rep` | tile | at the tile a replay apply drops the core's pin command of the same cycle, whatever pins the two name | P | `tile_W` | 4 |
| `rt18_t10_cmd_ser` | tile | at the tile a serializer write drops the core's command to any pin 0-7 of the same cycle | P | `tile_W` | 4 |
| `rt18_h01_clr_then_rst` | host | a FIFOCLR write soft-resets the thread one cycle after it clears the FIFO | H, W | `tile_H` | 36 |
| `rt18_h02_ctrl_again` | host | the third byte of a CTRL write is obeyed again (it can stop or reset a thread) | H1 | `tile_H` | 67 |
| `rt18_f01_full15` | FIFO | a FIFO is full at 15 entries: PUSH blocks one byte early | C | `tile_W` | 16 |

The ten `rt13_` bugs are QA's red team 13's (2026-12-24), which the
first 14 tasks did not catch. The 26 `rt18_` bugs are its red team 18's
(2026-12-26): the 25 that passed the 20 tasks of that day, and `h02`,
which had no verdict then.

The two `tile_F` counterexamples are 53 and 87 cycles long because the
host has to shift a whole command in over SPI before it can start a thread
or touch the memory: the proof is exercising the real host interface, not
passing for lack of reachable behaviour.

One thing learned on the way: with `fetch_host` planted in the 256-word
tile, PDR found the counterexample in 1 s on one run and had not found it
after 8 minutes on another (the property file had gained one assertion in
between). PDR's time to a counterexample is not dependable; the bounded
check finds the same one in 0.9 s.

## Proving each program in `fw/` never reaches a `WAITD` late

Not done for the catalogue: this is the assessment and a trial on three
programs, to show the method. It claims nothing about the other programs.

**What "late" means.** A `WAITD k` is late if, at the first slot in which
its thread executes it, the deadline had already been reached at the
thread's previous slot: it completes at once, and the edge it was to time
comes later than the tick grid says. Arriving in the very slot the deadline
is reached is on time.

**How.** The theorem turns lateness into a property of the program text:
every instruction between two deadline instructions costs exactly one slot
(S, C), and the timer counts clock cycles on its own (W).
`tools/keytiming.py` (`keyerasm.py --check-timing`) already counts slots
that way, but it is 1,113 lines of Python whose answer is trusted, not
checked. A proof puts the question to the frozen RTL instead:
`formal/timing/prog.py` builds the frozen `keyer_core` with the assembled
program in a ROM behind the one-cycle read, a host that writes RUN once and
is then silent, and the pin levels, FIFO flags and serializer flags free in
every cycle, and asks for "no first evaluation of a `WAITD` is late" for
every depth. k-induction is the engine that works, and for a reason that
fits these programs: any window of k cycles that ends in a `WAITD` contains
the deadline instruction before it, if k is a little more than twice the
longest path between the two, so the timer arithmetic never has to be
carried across the window. What the window cannot carry is whatever was
set long before: the timer period, a register that holds it, a return
address. Those have to be handed to the solver as invariants, which it
proves with the property (it does not assume them).

**Trial** (`bash formal/timing/trial.sh`; programs from `fw/`, as at
c622f4d; abc on one core of the shared Mac, 300 s limit per attempt):

| Program | Words | `WAITD`s | Plain k-induction (period only) | With invariants | PDR | Bounded check |
|---|---|---|---|---|---|---|
| `midi` | 29 | 3 | **proved**, inductive at k = 12, 2.8 s | not needed | no verdict in 300 s | 83 cycles in 300 s |
| `tca6408a` | 83 | 19 | not inductive at any k up to 54 (300 s) | **proved**, k = 24, 44.1 s, with 2 invariants: thread 1 never runs; r7 holds the period on words 4 to 0x52 | no verdict in 300 s | 90 cycles in 300 s |
| `microwire` | 199 | 20 | not inductive at any k up to 51 (300 s) | **proved** at the third attempt, k = 18, 43.1 s, with 4 invariants: thread 1 never runs; LR is 0 or one of 12 return addresses; inside `shift8` and inside `build` it is one of that routine's own (the second attempt, with 2 invariants, was not inductive up to k = 40) | no verdict in 300 s | 70 cycles in 300 s |

Two control programs check that the tool can say no: a two-instruction loop
on a 4-cycle period with `WAITD 1` (2 slots allowed) is proved on time in
1.1 s; with one `NOP` more it is late, and the base case finds it in frame
19 (2.7 s). The static checker gives the same two verdicts.

What the trial shows. All three are proved for every depth, each in under
a minute, but only the smallest without help. The help is
mechanical: every invariant above is a fact `keytiming.py`'s own analysis
already computes (register constants per address, return addresses per
routine), so a generator could write them, and because the solver proves
them a wrong one costs a failed proof, not a wrong result. PDR is no use
here (it has to discover the timer arithmetic), and the bounded check
is worse than it looks: 83 cycles is less than one tick of `midi`'s
1,920-cycle period. The solver's cost rises steeply with k (frame 23 of
`tca6408a` alone took 45 s), so the method wants the longest path between
two deadline instructions to stay under about 16 slots.

**Estimate.** The catalogue at c622f4d has 129 programs. Classified by
the static checker's verdicts (`keyerasm.py --check-timing` on each; no
solver run):

| Class | Programs | Can it be fully proven? |
|---|---|---|
| No `WAITD` at all | 26 | nothing to prove |
| Every `WAITD` on time, constant period, no waiver | 61 | yes in principle; see below |
| Period not a constant in the program (`period?`) | 6 | only for an assumed smallest period |
| At least one `WAITD` waived: a pin, FIFO or serializer wait lies on its path (34 programs), it is late by design (`can`), or a computed jump before it is not bounded (1) | 36 | no: for those `WAITD`s "never late" is false without a promise about the outside world; their other `WAITD`s could be proven one by one |

Of the 61: 54 keep every path to 16 slots or fewer; 45 have none of the
features the trial did not exercise (more than one period: 8; `START` or
`STOP`: 3; data words or `.org`: 4; `JMPR`: 3; a loop with no deadline
instruction on a worst path: 1); about 29 also use thread 1, which the
tool supports (`--pc1`, `--run`) but the trial did not try. My estimate is that
**about 45 of the 61 would be fully proven** (40 to 54) once the invariant
generator exists, which is perhaps a week of work on top of `prog.py`; with
no generator, by plain induction as for `midi`, perhaps 15 to 25. Counting
the 26 programs with no `WAITD`, that is about 70 of 129 never late for
every input, 6 more for a stated smallest period, and 36 that can only be
proven with assumptions about their partner device or host. Every such
proof would hold for a host that starts the program once and then leaves
RUN, the PCs and the soft reset alone: a stop and restart in mid-program
makes the next `WAITD` late by design (H1, W).
