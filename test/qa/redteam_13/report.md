# rt13: red team of the timing theorem's proof suite (formal/timing, frozen RTL keyer-s5)

Scope read: `docs/PROOFS.md`, `formal/timing/*`, `docs/SEMANTICS.md` (1-10, 14.1), `docs/isa.md`
(encodings via `src/keyer_isa.vh`), `src/` at `keyer-s5` (identical to the qa worktree's `src/`:
`git diff --quiet keyer-s5 HEAD -- src`), and the theorem paragraphs of `README.md` (39-56, 176-186)
and `docs/EVIDENCE.md` (14-28). No golden model, no `tools/qa`, `test/qa`, `docs/QA*`.
Nothing in the qa worktree was edited; everything is under
`/private/tmp/claude-501/s/609764861418/scratchpad/rt13/`.

Tools: native Yosys 0.71+post, yosys-abc, yosys-smtbmc + z3, Icarus Verilog; every proof run
under `nice -n 19`, one at a time, TMO = 600 s.

**Summary.** 18 mutants planted (each on both tile kinds), 8 caught by the suite, 10 not
caught, every one of the 10 shown wrong by a test that is proved on the frozen RTL and fails on
the mutant (formal; 5 also by an Icarus simulation of the whole tile with a real program). Most
important gap: the theorem is stated for the tile, but S/C/W/H are proved on the core with
free inputs and P on the pin unit in one direction only. Nothing checks the tile wiring between
them, or that a committed pin instruction actually changes the pin. A register stage on the
core's pin command (t_pin_pipe) moves every thread-driven pin edge one cycle late and passes
every task.

## 1. The theorem, restated

Per tile (`keyer_tile`, 512 words; `keyer_s0_tile`, 256 words), for every program word stream,
every input-pin behaviour and every host SPI behaviour, after reset:

- **S (slots).** Cycle c belongs to thread c mod 2. A thread executes only in its own cycle, and
  then iff it is running and the fetch is valid. A cycle whose owner does not execute emits no
  strobe (pin, FIFO, serializer, CAPC). A thread's registers / LR / flags / PC change only at the
  end of one of its own committing slots (PC also by a host write while stopped; LR/flags also by
  soft reset).
- **C (commit rule).** An executed word completes in its slot unless it is one of the listed waits;
  each wait completes iff its stated condition holds during that slot (WAITD: reached(NOW,
  DEADLINE+k); WT0/WT1 on the synchronised level; WTR/WTF on level and `level2` = level two cycles
  earlier; PUSH/POP on the thread's own outbox/inbox; SER waits on the three serializer flags;
  timeout forms: base or reached(NOW, DEADLINE); DELAY n: the (n+1)-th consecutive slot). A
  non-completing instruction changes nothing and emits nothing.
- **W (WAITD exact).** NOW moves only by +1 one cycle after its prescaler wraps (every `period`
  cycles, running or not) or to 0 by SETT / soft reset; DEADLINE only by SETD, SETT, completed
  WAITD (+k), soft reset. With C and H, WAITD k completes in exactly the first slot where the
  deadline is reached.
- **H (nothing else holds a thread).** H1: `running` falls only by own HALT, other's STOP, host
  RUN=0; rises only by host RUN=1 or other's START. H2: a thread running in c-1 and c executes
  at its slot c; host/engine port use invalidates exactly the next fetch, and they use the port
  only when the next slot's owner is not running (host: only when both are stopped), so only the
  first slot after a start can be lost. H3: completion depends only on the word and the named
  quantities.
- **P (pins).** The tile's drive registers change only at the end of a cycle with a core pin
  command, a replay write, a serializer write or a host PINMODE write; "so a pin written by a
  thread changes at the end of exactly that slot".

Assumed: reset in the first cycle only; one clock; RTL as Yosys reads it. Not claimed: values,
when a waited-for condition becomes true (synchroniser, FIFO, serializer timing), pin changes
not made by a thread, crossbar/pads, the SRAM macro, liveness, the composition (argued by hand),
silicon.

**What the tasks actually prove** (run.py): S, C, W, H1, DELAY on `keyer_core` /
`keyer_s0_core` **alone with every input free**; H2 (only) on the tile (`tile_props.sv`); P on
`keyer_pins` / `keyer_s0_pins` **alone**, in one direction (no change without a write).

## 2. Gaps (file:line evidence)

**G1. The tile's glue is not proved; the theorem is stated for the tile.** PROOFS.md "The
theorem exactly" says "For keyer_tile and for keyer_s0_tile ... the tile's input pins and the
host's SPI pins". But S/C/W/H are proved on the core with `level`, `level2`, FIFO flags,
serializer flags and host strobes as free inputs (run.py:19-21, core tasks), P on the pin unit
alone (run.py:26-27, pins_props.sv:23-35), and the only tile-level property is the fetch
(tile_props.sv:25-31: F1, F2, engine rule). The wiring that makes the core's free inputs the
tile's real signals is in no task: `keyer_tile.v:69-79` (core pin command to the pin unit),
`:128-150` (level/level2, FIFO flags, serializer flags, host strobes into the core), the same in
`keyer_s0_tile.v`. Mutants t_pin_pipe, t_level_swap, t_outbox_flip pass `tile_F` (and every core
and pins task, which do not read the tile) while breaking P and C at the tile.

**G2. P is proved in one direction only; its "so" does not follow.** pins_props.sv:40-44 prove
"no write => no change" (P1) and "uo changes only by core/replay" (P2). Nothing proves that a
core pin command changes the pin, nor SEMANTICS 5.3's writer order ("each on the result of the
one before"). On the core side, core_props.sv:100-101 and the core's T9 (keyer_core.v:774-776)
prove "no strobe without a commit", never "a committed pin instruction sends its strobe". PROOFS
P: "With S and C, the core's pin command is sent only in a slot in which the owner completes an
instruction, so a pin written by a thread changes at the end of exactly that slot." Only-if plus
no-change-without-write does not give "changes at that slot". Mutant p_rep_drops_core (a
same-cycle replay write discards the core's uo write) passes `pins_P`.

**G3. `level2` and the synchroniser are part of C's statement but of no timing task.** C's table:
"WTR p ... pin p's level is 1 and was 0 two cycles earlier (level2)". In the core tasks level and
level2 are free and unrelated (core_props.sv:59-62); in `pins_P` they are explicitly unused
(pins_props.sv:47, 49: `wire _unused = &{1'b0, level, level2}`). PROOFS defers the synchroniser
to `formal/pins.sby` under "not covered" (which I did not read or run), but "level2 = level two
cycles earlier" is inside the theorem's own table. Mutants p_level2_uo and p_sync3 pass `pins_P`.

**G4. The memory path is abstracted away entirely, not just the macro.** sram_free.v:13, 22
return `$anyseq` and ignore A_ADDR, A_MEN, A_REN, A_WEN. So the tile's address mux
(keyer_tile.v:49) and the wrapper's controls (keyer_imem.v:33-51, A_MEN/A_REN/A_ADDR) are
unconstrained by any task. S's "it looks at exactly one instruction, the one at its program
counter" rests on core F1 (keyer_core.v:870, the address the core presented), plus this
unproved mux and wrapper. PROOFS "not covered: The memory" names only the vendor macro's
one-cycle read.

**G5. F2 restates the tile's RTL.** tile_props.sv:27 `fetch_ok == !($past(host_access) ||
$past(cr_access))` is literally keyer_tile.v:41-44 (`fetch_ok <= ~(host_access | cr_access)`);
it can only fail if that line is edited (t_fetchok_rd). Whether `host_access`/`cr_access` are
the signals that actually steer the address mux is not checked (G4).

**G6. "The host uses the port only while both threads are stopped" is not asserted.**
tile_props.sv:28-29 comment: "the host never while a thread runs", but the only assertion is for
the engines (tile_props.sv:30, `$past(cr_access)` only). Host accesses are caught only when they
take a running thread's fetch (F1). The theorem's H list ("program-memory write while both
threads are stopped") and SEMANTICS 10.3/10.5 (D-099) are therefore not proved. Mutant
h_mem_owner (host traffic allowed whenever the thread whose fetch it would take is stopped)
passes `s0tile_F` (PDR proof) and leaves `tile_F` undecided after 600 s, while the host
rewrites the program of a running thread.

**G7. Host strobes are free inputs; their origin is not proved.** H's list ("the host's RUN
write, soft reset, PC write") is a list of core input pulses. Nothing ties `rst_pulse`,
`run_we`, `pc_we` to the SPI commands of SEMANTICS 10.3 (keyer_host.v:270-295 is in no task;
README:182 says the host interface has no formal proof, consistent, but README:41-42 states the
theorem "whatever ... the host do[es]"). Mutant h_fifoclr_rst (a FIFOCLR write also soft-resets
the thread, stopping its timer) passes `tile_F`; the sim shows a running WAITD loop freezing.

**G8. H1 is necessary-only; the same-cycle rule of SEMANTICS 2.3 and "host RUN=0 stops" are
unproved.** core_props.sv:206-209 says "falls only by ..."; the converse at :211-213 is guarded
by `!$past(host_run_we)`; the core's P8 is guarded the same way (keyer_core.v:852); P4 is
"rises only by". No property states that a host RUN write sets `running` to the written value
(SEMANTICS 2.3: "running takes the host's value for every thread"; 10.3). Mutants c_run_order
and c_host_nostop (results in section 3).

**G9. The DELAY row is wider than what is proved.** The theorem's C row says "it is the (n+1)-th
consecutive slot in which t executes this DELAY". core_D voids its reference when a different
word is shown mid-DELAY (core_props.sv:151-155, 176, 186) and core_C's DELAY row uses the core's
own count (core_props.sv:76, 83-84), so for a DELAY whose word changes mid-count (capture can
write program memory under a running thread, keyer_capture.v:173; the proofs model this as a free
word) nothing is claimed. Minor; a wording caveat.

**G10. Tautologies and parse checks.** core_props.sv:94 `assert(tid == cyc[TW-1:0])` is the
definition (keyer_core.v:157); the content is in S1 (the one-hot copies). run.py's PASS does mean
"Property proved" (PDR, run.py:280) or both k-induction checks passing (run.py:219-224); a
counterexample or timeout is never reported as PASS. The copy check (run.py:112-117) compares
the copy minus the include line with the text it was built from; for the suite tasks that is
`git show REF:` (REF default keyer-s5), so the copies are faithful. k = 6 for core_D is a full
proof (base and step both at 6), not a bound.

**G11. Include resolution depends on the working directory (robustness).** Yosys resolved
`` `include "tile_glue.sv" `` from the current directory before the copy's own directory (my first
s0 run picked up the unconverted file from the cwd). run.py writes the `s0name`-converted
`core_props.sv` into the build directory but includes it by bare name, so `cd formal/timing &&
python3 run.py s0core_S` would include the unconverted `formal/timing/core_props.sv`. That gives
a build error (undefined `KEYER_` macros), not a false PASS; CI runs from the repository root.
Worth an absolute include path.

## 3. Planted bugs

All edits are in `mutants.diff` (unified diffs against `src/`, both tile kinds). "Suite tasks"
are run.py's own tasks that should catch the part broken, run with run.py's model scripts
(BMC `-F 300 -T 120` first, then PDR `-T 600`, as `--bug` does). "New test" is a property
I wrote from SEMANTICS (section 4), proved on the frozen RTL by PDR. Verdicts are for
keyer / keyer_s0.

| id | file:line (keyer / s0) | edit | part | suite tasks: verdict | caught by suite | new test: frozen / mutant |
|---|---|---|---|---|---|---|
| c_tick_long | keyer_core.v:604 / s0:598 | `prescale <= ((prescale==0) ? period : prescale) - 1` -> `(prescale==0) ? period : prescale - 1` | W | core_old FAIL f7 / FAIL f7; core_C FAIL f7 / FAIL f7 | yes | - |
| c_sett_stopped | keyer_core.v:608 / s0:602 | `if (x_tm[tt] & do_sett)` -> `if (sel_tm[tt] & do_sett)` | W, S | core_old FAIL f6 / f6; core_S FAIL f6 / f6 | yes | - |
| c_serrx_noend | keyer_core.v:482 / s0:476 | SERRX `wait_base = ser_rx_valid \| ser_rx_end` -> `ser_rx_valid` | C | core_C FAIL f1 / f1 | yes | - |
| c_delay_runwe | keyer_core.v:656 / s0:650 | host RUN=1 also `delay[tp] <= 0` | C (DELAY) | core_D FAIL (base, cycle 3) / same | yes | - |
| c_run_order | keyer_core.v:647-661 / s0:641-655 | host RUN block moved before the HALT/START/STOP block (core wins same-cycle conflicts) | H1 / SEMANTICS 2.3 | core_old **PASS** (PDR) / **PASS**; core_S **PASS** / **PASS**; core_H **PASS** / **PASS**; core_C **PASS** / **PASS** | **no** | core_R: PASS (PDR) / FAIL f4 (both kinds) |
| c_host_nostop | keyer_core.v:658 / s0:652 | host RUN=0 branch drops `running[tp] <= 1'b0` | H1 / 10.3 | core_old **PASS** (PDR) / **PASS**; core_H **PASS** / **PASS**; core_D **UNKNOWN** / **UNKNOWN** (base case passes; the induction step fails at k = 6 on the old P5, keyer_core.v:839 / s0:831, which core_old's PDR proves holds) | **no** (core_D would turn CI red, but by an inconclusive induction, not a counterexample) | core_R: PASS / FAIL f4 (both kinds) |
| p_cmd_late | keyer_pins.v:98-176 / s0 | core command registered one cycle before it is applied | P | pins_P FAIL f4 / f4 | yes | pins_X FAIL f3 / f3 |
| p_rep_drops_core | keyer_pins.v:167 / s0:164 | `n_uo = (n_uo & ~rep_uo) \| ...` -> `n_uo = rep_valid ? ((uo_out & ~rep_uo) \| ...) : n_uo` | P (5.3 order) | pins_P **PASS** (PDR) / **PASS** | **no** | pins_X: PASS / FAIL f3 (both kinds) |
| p_level2_uo | keyer_pins.v:96 / s0:93 | `level2 = {uo_d2, lvl_d2}` -> `{uo_d1, lvl_d2}` | C (WTR/WTF on 16-23) | pins_P **PASS** / **PASS** | **no** | pins_X: PASS / FAIL f4 |
| p_sync3 | keyer_pins.v:95 / s0:92 | `level = {uo_out, sync2}` -> `{uo_out, lvl_d1}` (3 flops) | C (pin waits) | pins_P **PASS** / **PASS** | **no** | pins_X: PASS / FAIL f4 |
| t_pin_pipe | keyer_tile.v:63, 73 / s0:63, 73 | register stage `pq_*` between core pin command and `u_pins` | P | tile_F **PASS** (PDR) / **PASS** | **no** | tile_G: PASS / FAIL f38; sim TEST_PIN: PASS / FAIL 104 of 104 |
| t_level_swap | keyer_tile.v:131 / s0:129 | core `.level (level), .level2 (level2)` -> `.level (level2), .level2 (level)` | C (pin waits) | tile_F **PASS** / **PASS** | **no** | tile_G: PASS / FAIL f36; sim TEST_WT: PASS / FAIL 31 of 159 |
| t_outbox_flip | keyer_tile.v:136 / s0:134 | `.outbox_full (outbox_full)` -> `({outbox_full[0], outbox_full[1]})` | C (PUSH) | tile_F **PASS** / **PASS** | **no** | tile_G: PASS / FAIL f67; sim TEST_PUSH: PASS / FAIL 88 of 104 |
| t_host_allowed | keyer_tile.v:216 / s0:197 | `imem_allowed (~running[0] & ~running[1])` -> `~(running[0] & running[1])` | H2 | tile_F FAIL f53 / f53 | yes | sim TEST_HMEM: PASS / FAIL |
| t_fetchok_rd | keyer_tile.v:43 / s0:43 | `fetch_ok <= ~(host_access \| cr_access)` -> `~(host_access \| cr_mem_we)` | H2 | tile_F FAIL f86 / f86 | yes | - |
| cap_parity | keyer_capture.v:132 / s0:96 | `free = ~host_busy & ~(tid ? running[0] : running[1])` -> `running[1] : running[0]` | H2 | tile_F FAIL f87 / f87 | yes | - |
| h_mem_owner | keyer_tile.v:216 / s0:197 | `imem_allowed` -> `~(dbg_tid ? running[1] : running[0])` | H (host writes only while both stopped; 10.5) | tile_F **UNKNOWN** (no CE in BMC 120 s, PDR undecided 600 s) / s0tile_F **PASS** (PDR, 33 s) | **no** | tile_G: PASS / FAIL f52 (G4); sim TEST_HMEM: PASS / FAIL 8 of 8 |
| h_fifoclr_rst | keyer_host.v:289 / s0:268 | FIFOCLR write also pulses `rst_pulse` | H, W (soft reset only by CTRL; 10.3) | tile_F **PASS** / **PASS** | **no** | tile_G: PASS / FAIL f35 (G5); sim TEST_FCLR: PASS (40 toggles) / FAIL (0 toggles) |

`f<n>` = counterexample frame (abc bmc3); tile counterexamples are long because the host must
shift an SPI command in first.

Count: **18 mutants planted** (36 runs per verdict column, both tile kinds). **8 caught** by the
suite with a counterexample (c_tick_long, c_sett_stopped, c_serrx_noend, c_delay_runwe,
p_cmd_late, t_host_allowed, t_fetchok_rd, cap_parity). **10 not caught**, each with a test that
fails on the mutant and passes (is proved) on the frozen RTL: p_rep_drops_core, p_level2_uo,
p_sync3, t_pin_pipe, t_level_swap, t_outbox_flip, h_mem_owner, h_fifoclr_rst, c_run_order,
c_host_nostop. How real each is, against the theorem as written:

- Break the theorem's own text: t_pin_pipe (P: the pin changes one cycle after the slot),
  t_level_swap (C: WT0/WT1 complete on level2, two cycles late; WTR/WTF inverted),
  t_outbox_flip (C: PUSH completes with its own outbox full), p_rep_drops_core (P: the thread's
  write never shows), p_level2_uo (C row of WTR/WTF: "was 0 two cycles earlier"), h_mem_owner
  (H: "program-memory write while both threads are stopped"), h_fifoclr_rst (H/W: a FIFOCLR
  write zeroes NOW, DEADLINE and period of a running thread, which the H list does not allow
  for anything but the soft reset).
- Break the SEMANTICS rule the theorem stands for, while the theorem's necessary-only H1 is
  silent: c_run_order (2.3 same-cycle precedence), c_host_nostop (10.3: RUN = 0 stops).
- p_sync3 breaks SEMANTICS 5.2 (two flops, no more and no less); PROOFS explicitly leaves the
  synchroniser to `formal/pins.sby`, which I did not read or run, so this one may be caught
  outside the timing suite. The same may hold for p_level2_uo.
- h_fifoclr_rst, h_mem_owner and c_host_nostop are host-decoding or host-gating bugs; README:182
  says the host interface has no formal proof, so they are gaps of the theorem's "whatever the
  host does" wording rather than of a proof the authors claim.

## 4. The failing tests (uncaught, real)

All tests pass on the frozen RTL and fail on the mutant, on both tile kinds.

**Formal (new tasks; same model scripts and engines as run.py):**

- `harness/formal/timing/tile_glue.sv` (task `tile_G` / `s0tile_G`): C and P restated at the
  tile from SEMANTICS 2.1, 5.3, 7.2, 7.3, 15.2, 10.3, 10.5, using only tile wires (`dbg_retire`,
  `dbg_ir`, `dbg_tid`, `running`, `fetch_ok`, the pin unit's `level`/`level2` and drive
  registers, FIFO and serializer flags, `rep_valid`, `ser_pin_valid`, `pinmode_we`, the host's
  `host_access`, `rst_pulse`, `fifo_clr`): G0 commit only when executing; G1 base-form pin,
  FIFO and serializer waits complete iff their condition on the tile's own units; G2 drive
  registers change only after a committed pin instruction or another writer; G3 a committed
  SET/CLR changes its pin (uo 18-23; uio 0-7 push-pull, no other writer that cycle) at the end of
  exactly that slot; G4 host memory requests only after a cycle with both threads stopped; G5 no
  host byte is both a soft reset and a FIFO clear. Frozen: PDR proves it (keyer 4.7 s, s0 2.1 s).
- `harness/formal/timing/pins_exact.sv` (task `pins_X` / `s0pins_X`): X1/X2 a core pinwrite
  changes its pin in the next cycle unless a later writer of that cycle writes the same pin
  (5.3); X3 `level2(c) = level(c-2)`; X4 `level(c)[15:0] = pad(c-2)`, `level[23:16] = uo_out`
  (5.2). Frozen: PDR proves it (0.1 s each).
- `core_props.sv` (my copy) block `Q_R` (task `core_R` / `s0core_R`): after a host RUN write,
  `running[t]` equals the written bit (SEMANTICS 2.3, 10.3). Frozen: PDR proves it (10.9 s,
  9.8 s). The suite's original blocks in that copy are unchanged.

Run (from any directory except `harness/formal/timing`, see G11):

```sh
cd /private/tmp/claude-501/s/609764861418/scratchpad/rt13/work
H=../harness/formal/timing
nice -n 19 python3 $H/rt.py --frozen tile_G s0tile_G pins_X s0pins_X core_R s0core_R   # PASS
nice -n 19 python3 $H/rt.py --mut t_pin_pipe tile_F tile_G      # tile_F PASS (suite blind), tile_G FAIL
nice -n 19 python3 $H/rt.py --mut p_rep_drops_core pins_P pins_X
bash ../harness/runall.sh                                       # every mutant (about 25 min)
```

**Simulation (Icarus, `sim/`):** `tb.v` instantiates the whole tile with the in-repo behavioural
memory (`KEYER_IMEM_FLOPS`), preloads an assembled program (`tools/keyerasm.py`), starts thread
0 by a real SPI CTRL write, and checks one SEMANTICS rule per test. `sim/gen.py` writes the
frozen or mutated sources of one tile kind.

```sh
cd /private/tmp/claude-501/s/609764861418/scratchpad/rt13/sim
bash simtest.sh TEST_PIN  pin.hex  frozen t_pin_pipe        # SET/CLR 18 -> uo_out[2] next cycle (5.3)
bash simtest.sh TEST_WT   wt.hex   frozen t_level_swap      # WT0/WT1 11 complete iff level[11] (7.2)
bash simtest.sh TEST_PUSH push.hex frozen t_outbox_flip     # PUSH completes iff own outbox not full (7.3)
bash simtest.sh TEST_HMEM pin.hex  frozen h_mem_owner       # host IMEM write while running is dropped (10.3)
bash simtest.sh TEST_FCLR tick.hex frozen h_fifoclr_rst     # FIFOCLR leaves the timer alone (10.3, 3.2)
```

Observed (both tile kinds alike):
- TEST_PIN frozen PASS 104 checks; t_pin_pipe FAIL 104 of 104 ("SET/CLR 18 committed in cycle
  212, uo_out[2] = 0, expected 1"): every pin change one cycle late.
- TEST_WT frozen PASS 159; t_level_swap FAIL 31 of 159 (WT1 11 with level[11] = 1 does not
  complete; it completes two cycles late).
- TEST_PUSH frozen PASS 191; t_outbox_flip FAIL 88 of 104 (PUSH completes with its own outbox
  full; the byte is dropped and the thread never blocks).
- TEST_HMEM frozen PASS; h_mem_owner FAIL 8 of 8 words written while thread 0 runs (also
  t_host_allowed).
- TEST_FCLR frozen 40 toggles of pin 18 in 200 cycles after FIFOCLR; h_fifoclr_rst 0 (the soft
  reset zeroed `period`, so `WAITD 1` blocks forever).

## 5. Wording notes (claims wider than what is proved)

1. PROOFS "The theorem exactly": "For keyer_tile and for keyer_s0_tile, for every sequence of
   ... the tile's input pins and of the host's SPI pins". Proved: S/C/W/H for the cores with free
   inputs, H2 for the tiles, P for the pin units. Suggest: state S/C/W/H1/H3 for the cores and
   list the tile wiring (core <-> pin unit, FIFOs, serializer, host) under "What is not covered",
   or add a tile task like `tile_G`.
2. PROOFS P: "so a pin written by a thread changes at the end of exactly that slot" does not
   follow from the proved "only if" statements (G2). Proved: a drive register changes only at
   the end of a cycle in which a port writes.
3. PROOFS C table, WTR/WTF: "was 0 two cycles earlier (level2)" is a property of the pin unit
   no timing task proves (G3); say "level2 as the pin unit supplies it (formal/pins.sby)".
4. PROOFS H list / plain words: "The host can only stop it, reset it, or (while it is stopped)
   move its PC or rewrite the program" and "program-memory write while both threads are
   stopped": the latter is not proved (G6), and the host's strobes are free (G7).
5. PROOFS plain words: "Capture, replay and the serializer cannot delay it at all": replay
   group 7 writes the serializer's holding register (keyer_tile.v:194, `tx_we (ser_tx_we |
   rep_tx_we)`), so replay can hold SERTX/SERWT through `ser_tx_full`; the exact statement
   (H list, C table) is right, the plain-words sentence is not.
6. PROOFS "What is not covered: The memory" names the macro only; the abstraction also removes
   the tile's address mux and `keyer_imem`'s controls (G4).
7. README:41-50 "In each core, whatever the program and whatever the pins and the host do ... so
   the program and the cycles in which its waits' conditions come true fix the cycle of every pin
   change it makes. Each part of this is machine-proved ... on both tile kinds": the pin-change
   part is not machine-proved (G1, G2), and only H2 is proved on the tiles.
8. EVIDENCE.md:17-18 "pins change when written" is machine-proved: what is proved is "pins do
   not change unless written".
9. PROOFS C, DELAY row: add "while the word does not change" (G9).
10. PROOFS H1 is "falls only / rises only"; the same-cycle precedence of SEMANTICS 2.3 and the
    sufficiency of a host RUN write are not stated or proved (G8).

## 6. Files

- `report.md` (this), `mutants.diff` (all 18 mutants, both kinds), `mkdiff.py`.
- `harness/formal/timing/rt.py` (mutants and driver; imports a copy of run.py whose only change
  is `ROOT` from `KROOT`, default the qa worktree), `tile_glue.sv`, `pins_exact.sv`,
  `core_props.sv` (suite file + appended `Q_R` block), `harness/runall.sh`.
- `runall.log` and the other logs; `work/` (build directories, counterexample logs `bmc.log`).
- `sim/tb.v`, `sim/gen.py`, `sim/simtest.sh`, `sim/*.s` and `*.hex`.
